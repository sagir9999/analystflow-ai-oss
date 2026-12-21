"""Deterministic CSV/XLSX security validation, sheet inspection, and Parquet materialization."""

from __future__ import annotations

import csv
import json
import os
import re
import tempfile
import uuid
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import ParseError

import defusedxml.ElementTree as DefusedET
import duckdb
import openpyxl
import pandas as pd
from defusedxml import DefusedXmlException

from analystflow.core.errors import DatasetValidationError, UnsupportedDatasetMediaError
from analystflow.domain.dataset_ingestion import ColumnSchemaRead, WorksheetInfo
from analystflow.domain.storage_metadata import DatasetSourceFormat

_DISALLOWED_EXTENSIONS = frozenset(
    {
        ".xlsm",
        ".xls",
        ".xlsb",
        ".xltm",
        ".xlam",
        ".exe",
        ".dll",
        ".bat",
        ".cmd",
        ".ps1",
        ".sh",
        ".js",
        ".html",
        ".htm",
        ".xml",
        ".zip",
        ".json",
        ".parquet",
    }
)
_ALLOWED_CSV_CONTENT_TYPES = frozenset(
    {
        "text/csv",
        "application/csv",
        "text/plain",
        "application/vnd.ms-excel",
        "application/octet-stream",
    }
)
_ALLOWED_XLSX_CONTENT_TYPES = frozenset(
    {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/octet-stream",
        "application/zip",
    }
)
_BINARY_MAGIC_PREFIXES: tuple[bytes, ...] = (
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"%PDF-",
    b"\x7fELF",
    b"MZ",
    b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",  # OLE2 legacy .xls / compound binary
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"PAR1",
)
_ZIP_LOCAL_MAGIC = b"PK\x03\x04"

_MAX_ZIP_ENTRIES = 2000
_MAX_ZIP_MEMBER_UNCOMPRESSED_BYTES = 100 * 1024 * 1024  # 100 MiB
_MAX_ZIP_TOTAL_UNCOMPRESSED_BYTES = 150 * 1024 * 1024  # 150 MiB
_MAX_ZIP_COMPRESSION_RATIO = 100
_MAX_XML_PART_READ_BYTES = 50 * 1024 * 1024  # 50 MiB bounded stream per XML/rels entry
_PARQUET_PATH_SAFE_RE = re.compile(r"^[A-Za-z0-9_.:/\\-]+$")


def validate_upload_filename_and_media_type(
    *, filename: str | None, content_type: str | None
) -> tuple[str, DatasetSourceFormat]:
    """Validate uploaded filename extension and declared media type fail-closed."""
    if not filename or not filename.strip():
        raise UnsupportedDatasetMediaError("Uploaded file must include a non-empty filename.")
    cleaned = filename.strip()
    if "\x00" in cleaned or "/" in cleaned or "\\" in cleaned:
        raise UnsupportedDatasetMediaError("Uploaded filename contains forbidden path characters.")

    lower = cleaned.lower()
    suffix = Path(lower).suffix
    if suffix in _DISALLOWED_EXTENSIONS or (suffix not in (".csv", ".xlsx")):
        raise UnsupportedDatasetMediaError(
            "Only '.csv' and '.xlsx' dataset formats are supported in Core MVP."
        )

    source_format = DatasetSourceFormat.CSV if suffix == ".csv" else DatasetSourceFormat.XLSX
    media_type = (content_type or "").split(";", 1)[0].strip().lower()
    if media_type:
        allowed = (
            _ALLOWED_CSV_CONTENT_TYPES
            if source_format == DatasetSourceFormat.CSV
            else _ALLOWED_XLSX_CONTENT_TYPES
        )
        if media_type not in allowed:
            raise UnsupportedDatasetMediaError(
                "Declared Content-Type does not match supported CSV/XLSX dataset formats."
            )

    return cleaned, source_format


def _normalize_column_names(raw_headers: list[Any], *, max_columns: int) -> list[str]:
    trimmed = list(raw_headers)
    while trimmed and (trimmed[-1] is None or str(trimmed[-1]).strip() == ""):
        trimmed.pop()
    if not trimmed:
        raise DatasetValidationError(
            "Dataset header row contains no non-empty columns.",
            code="DATASET_EMPTY",
        )
    if len(trimmed) > max_columns:
        raise DatasetValidationError(
            f"Dataset exceeds configured maximum column count ({max_columns}).",
            code="DATASET_DIMENSION_LIMIT_EXCEEDED",
        )

    seen: dict[str, int] = {}
    normalized: list[str] = []
    for idx, cell in enumerate(trimmed):
        base = str(cell).strip() if cell is not None else ""
        if not base:
            base = f"column_{idx + 1}"
        if len(base) > 128:
            base = base[:128]
        count = seen.get(base, 0) + 1
        seen[base] = count
        col_name = base if count == 1 else f"{base}__{count}"
        normalized.append(col_name)
    return normalized


def _normalize_cell_value(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, Decimal):
        if not val.is_finite():
            raise DatasetValidationError(
                "Dataset contains non-finite decimal values.",
                code="VALIDATION_ERROR",
            )
        return float(val)
    if isinstance(val, bytes | bytearray):
        return bytes(val).decode("utf-8", errors="replace")
    return val


def _dataframe_to_parquet_bytes(
    df: pd.DataFrame,
) -> tuple[bytes, list[ColumnSchemaRead], int, int]:
    """Serialize a validated tabular DataFrame to immutable Parquet bytes via DuckDB."""
    row_count, column_count = int(df.shape[0]), int(df.shape[1])
    with tempfile.TemporaryDirectory(prefix="af_parquet_") as tmp_dir:
        out_path = Path(tmp_dir) / f"{uuid.uuid4().hex}.parquet"
        posix_out = out_path.as_posix()
        if not _PARQUET_PATH_SAFE_RE.match(posix_out):
            raise DatasetValidationError("Internal Parquet staging path rejected.")

        con = duckdb.connect(":memory:")
        try:
            con.register("v1_input", df)
            described = con.execute("DESCRIBE v1_input").fetchall()
            con.execute(f"COPY v1_input TO '{posix_out}' (FORMAT PARQUET)")
        finally:
            con.close()

        parquet_bytes = out_path.read_bytes()
        if not parquet_bytes.startswith(b"PAR1"):
            raise DatasetValidationError("Materialized Parquet artifact failed header check.")

    columns: list[ColumnSchemaRead] = []
    for row in described:
        col_name = str(row[0])
        col_type = str(row[1])
        has_nulls = bool(df[col_name].isna().any()) if col_name in df.columns else True
        columns.append(ColumnSchemaRead(name=col_name, dtype=col_type, nullable=has_nulls))

    return parquet_bytes, columns, row_count, column_count


def validate_and_parse_csv_to_parquet(
    csv_path: Path,
    *,
    max_rows: int,
    max_columns: int,
) -> tuple[bytes, list[ColumnSchemaRead], int, int]:
    """Validate staged CSV bytes strictly and materialize validated V1 Parquet bytes."""
    with open(csv_path, "rb") as handle:
        head = handle.read(16)
    if not head:
        raise DatasetValidationError("Uploaded CSV file is empty.", code="DATASET_EMPTY")
    for sig in _BINARY_MAGIC_PREFIXES:
        if head.startswith(sig):
            raise DatasetValidationError(
                "Uploaded CSV payload contains disallowed binary signature.",
                code="UNSUPPORTED_DATASET_FORMAT",
            )

    total_rows = 0
    headers: list[str] = []
    parsed_rows: list[list[Any]] = []

    try:
        with open(csv_path, "rb") as raw_bin:
            while True:
                chunk = raw_bin.read(65536)
                if not chunk:
                    break
                if b"\x00" in chunk:
                    raise DatasetValidationError(
                        "Uploaded CSV contains NUL bytes.",
                        code="DATASET_MALICIOUS_CONTENT",
                    )

        with open(csv_path, encoding="utf-8-sig", errors="strict", newline="") as text_fh:
            reader = csv.reader(text_fh)
            try:
                raw_header = next(reader)
            except StopIteration as exc:
                raise DatasetValidationError(
                    "Uploaded CSV file contains no header row.", code="DATASET_EMPTY"
                ) from exc

            headers = _normalize_column_names(list(raw_header), max_columns=max_columns)
            expected_cols = len(headers)

            for raw_row in reader:
                if len(raw_row) > max_columns or len(raw_row) > expected_cols:
                    extra_cells = raw_row[expected_cols:]
                    if any(str(c).strip() != "" for c in extra_cells):
                        raise DatasetValidationError(
                            "CSV row width exceeds header column count or maximum column limit.",
                            code="DATASET_DIMENSION_LIMIT_EXCEEDED",
                        )
                total_rows += 1
                if total_rows > max_rows:
                    raise DatasetValidationError(
                        f"Dataset exceeds configured maximum row count ({max_rows}).",
                        code="DATASET_DIMENSION_LIMIT_EXCEEDED",
                    )
                padded = list(raw_row[:expected_cols])
                if len(padded) < expected_cols:
                    padded.extend([""] * (expected_cols - len(padded)))
                parsed_rows.append([c if c != "" else None for c in padded])
    except UnicodeDecodeError as exc:
        raise DatasetValidationError(
            "Uploaded CSV file must use valid UTF-8 encoding.",
            code="UNSUPPORTED_DATASET_FORMAT",
        ) from exc
    except csv.Error as exc:
        raise DatasetValidationError(
            "Uploaded CSV file is malformed and cannot be parsed.",
            code="UNSUPPORTED_DATASET_FORMAT",
        ) from exc

    if total_rows == 0:
        raise DatasetValidationError(
            "Uploaded CSV file must contain at least one data row.",
            code="DATASET_EMPTY",
        )

    df = pd.DataFrame(parsed_rows, columns=headers)
    # Coerce numeric/boolean columns deterministically via string parsing when appropriate.
    for col in df.columns:
        series = df[col]
        if series.dropna().empty:
            continue
        numeric = pd.to_numeric(series, errors="coerce")
        if isinstance(numeric, pd.Series) and bool(numeric.notna().equals(series.notna())):
            df[col] = numeric

    return _dataframe_to_parquet_bytes(df)


def _read_bounded_zip_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo, max_bytes: int) -> bytes:
    """Read compressed zip stream incrementally respecting actual decompressed byte limit."""
    chunks: list[bytes] = []
    read_total = 0
    with zf.open(info, "r") as stream:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            read_total += len(chunk)
            if read_total > max_bytes:
                raise DatasetValidationError(
                    "XLSX archive member exceeds safe decompression limits.",
                    code="DATASET_MALICIOUS_CONTENT",
                )
            if read_total > 65536 and (
                info.compress_size <= 0
                or read_total / info.compress_size > _MAX_ZIP_COMPRESSION_RATIO
            ):
                raise DatasetValidationError(
                    "XLSX archive decompressed ratio exceeds zip-bomb safety threshold.",
                    code="DATASET_MALICIOUS_CONTENT",
                )
            chunks.append(chunk)
    return b"".join(chunks)


def validate_xlsx_archive_security(xlsx_path: Path) -> list[WorksheetInfo]:
    """Validate XLSX ZIP/XML structure against bombs, XXE, macros, and traversal safely."""
    with open(xlsx_path, "rb") as handle:
        head = handle.read(4)
    if head != _ZIP_LOCAL_MAGIC:
        raise DatasetValidationError(
            "Uploaded XLSX file does not match valid ZIP/OOXML signature.",
            code="UNSUPPORTED_DATASET_FORMAT",
        )

    try:
        with zipfile.ZipFile(xlsx_path, "r") as zf:
            infos = zf.infolist()
            if not infos:
                raise DatasetValidationError(
                    "Uploaded XLSX archive is empty.", code="DATASET_EMPTY"
                )
            if len(infos) > _MAX_ZIP_ENTRIES:
                raise DatasetValidationError(
                    "Uploaded XLSX archive exceeds maximum allowed internal entry count.",
                    code="DATASET_MALICIOUS_CONTENT",
                )

            declared_total_uncompressed = 0
            actual_xml_total = 0
            has_workbook_xml = False

            for info in infos:
                if info.flag_bits & 0x1:
                    raise DatasetValidationError(
                        "Encrypted or password-protected XLSX files are not supported.",
                        code="UNSUPPORTED_DATASET_FORMAT",
                    )

                member_norm = info.filename.replace("\\", "/")
                parts = [p for p in member_norm.split("/") if p]
                if (
                    member_norm.startswith("/")
                    or "\\" in info.filename
                    or ".." in parts
                    or ":" in member_norm
                ):
                    raise DatasetValidationError(
                        "XLSX archive contains forbidden member path segments.",
                        code="DATASET_MALICIOUS_CONTENT",
                    )

                lower_member = member_norm.lower()
                if (
                    "vbaproject" in lower_member
                    or lower_member.endswith(".bin")
                    or "externallinks" in lower_member
                ):
                    raise DatasetValidationError(
                        "Macro-enabled or externally linked workbooks are forbidden.",
                        code="DATASET_MALICIOUS_CONTENT",
                    )

                if info.file_size > _MAX_ZIP_MEMBER_UNCOMPRESSED_BYTES:
                    raise DatasetValidationError(
                        "XLSX archive entry exceeds maximum uncompressed size limit.",
                        code="DATASET_MALICIOUS_CONTENT",
                    )
                declared_total_uncompressed += info.file_size
                if declared_total_uncompressed > _MAX_ZIP_TOTAL_UNCOMPRESSED_BYTES:
                    raise DatasetValidationError(
                        "XLSX archive cumulative uncompressed size exceeds safety budget.",
                        code="DATASET_MALICIOUS_CONTENT",
                    )
                if info.file_size > 65536 and (
                    info.compress_size <= 0
                    or info.file_size / info.compress_size > _MAX_ZIP_COMPRESSION_RATIO
                ):
                    raise DatasetValidationError(
                        "XLSX archive compression ratio exceeds zip-bomb safety threshold.",
                        code="DATASET_MALICIOUS_CONTENT",
                    )

                if lower_member == "xl/workbook.xml":
                    has_workbook_xml = True

                if lower_member.endswith(".xml") or lower_member.endswith(".rels"):
                    member_limit = min(
                        _MAX_XML_PART_READ_BYTES,
                        _MAX_ZIP_TOTAL_UNCOMPRESSED_BYTES - actual_xml_total,
                    )
                    xml_bytes = _read_bounded_zip_member(zf, info, member_limit)
                    actual_xml_total += len(xml_bytes)
                    try:
                        DefusedET.fromstring(xml_bytes)
                    except (DefusedXmlException, ParseError) as exc:
                        raise DatasetValidationError(
                            "XLSX XML content failed security/XXE structure validation.",
                            code="DATASET_MALICIOUS_CONTENT",
                        ) from exc

                    if (
                        lower_member == "[content_types].xml"
                        and b"macroenabled" in xml_bytes.lower()
                    ):
                        raise DatasetValidationError(
                            "Macro-enabled workbook content types are forbidden.",
                            code="DATASET_MALICIOUS_CONTENT",
                        )

            if not has_workbook_xml:
                raise DatasetValidationError(
                    "Uploaded ZIP archive is not a valid XLSX workbook.",
                    code="UNSUPPORTED_DATASET_FORMAT",
                )
    except zipfile.BadZipFile as exc:
        raise DatasetValidationError(
            "Uploaded XLSX file is corrupt or not a valid ZIP archive.",
            code="UNSUPPORTED_DATASET_FORMAT",
        ) from exc

    return inspect_xlsx_worksheets(xlsx_path)


def inspect_xlsx_worksheets(xlsx_path: Path) -> list[WorksheetInfo]:
    """Read immutable XLSX worksheet metadata safely without evaluating formulas/macros."""
    try:
        with open(xlsx_path, "rb") as fh:
            wb = openpyxl.load_workbook(fh, read_only=True, data_only=True, keep_links=False)
            try:
                sheets: list[WorksheetInfo] = []
                for idx, name in enumerate(wb.sheetnames):
                    ws = wb[name]
                    est_rows = (
                        ws.max_row if isinstance(ws.max_row, int) and ws.max_row >= 0 else None
                    )
                    est_cols = (
                        ws.max_column
                        if isinstance(ws.max_column, int) and ws.max_column >= 0
                        else None
                    )
                    sheets.append(
                        WorksheetInfo(
                            sheet_name=name,
                            sheet_index=idx,
                            estimated_rows=est_rows,
                            estimated_columns=est_cols,
                        )
                    )
                if not sheets:
                    raise DatasetValidationError(
                        "Workbook contains zero worksheets.", code="DATASET_EMPTY"
                    )
                return sheets
            finally:
                wb.close()
    except DatasetValidationError:
        raise
    except Exception as exc:
        raise DatasetValidationError(
            "Failed reading XLSX workbook structure cleanly.",
            code="UNSUPPORTED_DATASET_FORMAT",
        ) from exc


def parse_xlsx_worksheet_to_parquet(
    xlsx_path: Path,
    *,
    sheet_index: int | None,
    sheet_name: str | None,
    header_row_index: int,
    max_rows: int,
    max_columns: int,
) -> tuple[WorksheetInfo, bytes, list[ColumnSchemaRead], int, int, str]:
    """Extract selected XLSX sheet with header rules into immutable V1 Parquet bytes."""
    try:
        with open(xlsx_path, "rb") as fh:
            wb = openpyxl.load_workbook(fh, read_only=True, data_only=True, keep_links=False)
            try:
                names = list(wb.sheetnames)
                if not names:
                    raise DatasetValidationError(
                        "Workbook contains zero worksheets.", code="DATASET_EMPTY"
                    )

                if sheet_index is not None:
                    if sheet_index < 0 or sheet_index >= len(names):
                        raise DatasetValidationError(
                            "Requested worksheet index does not exist in workbook."
                        )
                    resolved_index = sheet_index
                    resolved_name = names[sheet_index]
                    if sheet_name is not None and sheet_name != resolved_name:
                        raise DatasetValidationError(
                            "Provided sheet_name does not match requested sheet_index."
                        )
                else:
                    if sheet_name is None:
                        raise DatasetValidationError("Provide either sheet_index or sheet_name.")
                    if sheet_name not in names:
                        raise DatasetValidationError(
                            "Requested worksheet name does not exist in workbook."
                        )
                    resolved_name = sheet_name
                    resolved_index = names.index(resolved_name)

                ws = wb[resolved_name]
                row_iter = ws.iter_rows(values_only=True)
                for _ in range(header_row_index):
                    try:
                        next(row_iter)
                    except StopIteration as exc:
                        raise DatasetValidationError(
                            "Configured header_row_index exceeds worksheet rows.",
                            code="DATASET_EMPTY",
                        ) from exc

                try:
                    raw_header = list(next(row_iter))
                except StopIteration as exc:
                    raise DatasetValidationError(
                        "Selected worksheet contains no header row at header_row_index.",
                        code="DATASET_EMPTY",
                    ) from exc

                headers = _normalize_column_names(raw_header, max_columns=max_columns)
                expected_cols = len(headers)

                data_rows: list[list[Any]] = []
                total_rows = 0
                for row_tuple in row_iter:
                    row_vals = list(row_tuple)
                    if all(v is None or (isinstance(v, str) and v.strip() == "") for v in row_vals):
                        continue
                    if len(row_vals) > max_columns or len(row_vals) > expected_cols:
                        extra = row_vals[expected_cols:]
                        if any(v is not None and str(v).strip() != "" for v in extra):
                            raise DatasetValidationError(
                                "Worksheet row width exceeds selected header columns or limit.",
                                code="DATASET_DIMENSION_LIMIT_EXCEEDED",
                            )
                    total_rows += 1
                    if total_rows > max_rows:
                        raise DatasetValidationError(
                            f"Worksheet exceeds configured maximum row count ({max_rows}).",
                            code="DATASET_DIMENSION_LIMIT_EXCEEDED",
                        )
                    bounded = [_normalize_cell_value(v) for v in row_vals[:expected_cols]]
                    if len(bounded) < expected_cols:
                        bounded.extend([None] * (expected_cols - len(bounded)))
                    data_rows.append(bounded)

                if total_rows == 0:
                    raise DatasetValidationError(
                        "Selected worksheet contains no non-empty data rows.",
                        code="DATASET_EMPTY",
                    )

                info = WorksheetInfo(
                    sheet_name=resolved_name,
                    sheet_index=resolved_index,
                    estimated_rows=ws.max_row if isinstance(ws.max_row, int) else total_rows,
                    estimated_columns=expected_cols,
                )
            finally:
                wb.close()
    except DatasetValidationError:
        raise
    except Exception as exc:
        raise DatasetValidationError(
            "Failed parsing selected XLSX worksheet content.",
            code="UNSUPPORTED_DATASET_FORMAT",
        ) from exc

    df = pd.DataFrame(data_rows, columns=headers)
    parquet_bytes, columns, row_count, column_count = _dataframe_to_parquet_bytes(df)
    summary_json = json.dumps(
        {
            "sheet_name": info.sheet_name,
            "sheet_index": info.sheet_index,
            "header_row_index": header_row_index,
            "parsed_rows": row_count,
            "parsed_columns": column_count,
            "os_pid": os.getpid(),
        },
        sort_keys=True,
    )
    return info, parquet_bytes, columns, row_count, column_count, summary_json

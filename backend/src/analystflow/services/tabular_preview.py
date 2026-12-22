"""Read-only, bounded DuckDB Parquet preview reader for FR-DAT-006.

Enforces:
- Strictly bounded LIMIT/OFFSET row slices without loading full datasets into Python memory.
- Deterministic single-threaded insertion-ordered Parquet scanning.
- Zero user-controlled SQL and zero external network/file access beyond validated path.
- Precision-safe JSON cell serialization (no silent rounding of large ints or Decimals).
- Explicit null vs. zero vs. non-finite representation and bounded cell/response sizes.
- Zero logging of actual dataset cell values.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pandas as pd

from analystflow.analytical.numerical import format_utc_timestamp, normalize_decimal
from analystflow.core.errors import ValidationAppError
from analystflow.domain.profiling import (
    PREVIEW_MAX_CELL_CHARS,
    PREVIEW_MAX_LIMIT,
    PREVIEW_MAX_RESPONSE_BYTES,
    PreviewCellValue,
    PreviewRowRead,
)

_JS_MAX_SAFE_INT = 9007199254740991


@dataclass(frozen=True, slots=True)
class ParquetPreviewColumn:
    """Column metadata discovered directly from immutable Parquet schema."""

    name: str
    dtype: str


@dataclass(frozen=True, slots=True)
class ParquetPreviewResult:
    """Bounded in-memory preview slice returned from read-only DuckDB execution."""

    columns: list[ParquetPreviewColumn]
    items: list[PreviewRowRead]
    total_rows: int
    offset: int
    limit: int
    returned_rows: int
    has_more: bool
    truncated_cells_count: int


def _quote_ident(ident: str) -> str:
    """Quote a SQL identifier sourced strictly from Parquet DESCRIBE metadata."""
    return '"' + ident.replace('"', '""') + '"'


def _truncate_text(text: str) -> tuple[str, bool]:
    if len(text) <= PREVIEW_MAX_CELL_CHARS:
        return text, False
    return text[: PREVIEW_MAX_CELL_CHARS - 1] + "…", True


def serialize_preview_cell(value: Any) -> tuple[PreviewCellValue, bool]:
    """Convert a DuckDB cell value into a precision-safe JSON scalar without logging it."""
    if value is None:
        return None, False
    if value is pd.NA or value is pd.NaT:
        return None, False

    if isinstance(value, bool | np.bool_):
        return bool(value), False

    if isinstance(value, int | np.integer):
        int_val = int(value)
        # Preserve exact digits in JavaScript clients that parse JSON numbers as IEEE-754 doubles.
        if abs(int_val) > _JS_MAX_SAFE_INT:
            return _truncate_text(str(int_val))
        return int_val, False

    if isinstance(value, Decimal):
        if not value.is_finite():
            return str(value), False
        return _truncate_text(normalize_decimal(value))

    if isinstance(value, float | np.floating):
        float_val = float(value)
        if math.isnan(float_val):
            return "NaN", False
        if math.isinf(float_val):
            return "Infinity" if float_val > 0 else "-Infinity", False
        if float_val == 0.0:
            return 0.0, False
        return float_val, False

    if isinstance(value, datetime):
        if value.tzinfo is not None and value.utcoffset() is not None:
            return format_utc_timestamp(value), False
        return value.isoformat(), False

    if isinstance(value, date | time):
        return value.isoformat(), False

    if isinstance(value, timedelta):
        return str(value), False

    if isinstance(value, bytes | bytearray | memoryview):
        raw_bytes = bytes(value)
        decoded = raw_bytes.decode("utf-8", errors="replace")
        return _truncate_text(decoded)

    if isinstance(value, str):
        return _truncate_text(value)

    if isinstance(value, list | tuple | dict):
        try:
            rendered = json.dumps(value, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            rendered = str(value)
        return _truncate_text(rendered)

    return _truncate_text(str(value))


def preview_parquet_file(
    parquet_path: Path,
    *,
    offset: int,
    limit: int,
) -> ParquetPreviewResult:
    """Read a strictly bounded, deterministic page of rows from an immutable Parquet file."""
    if offset < 0:
        raise ValidationAppError("Preview offset must be non-negative.")
    if limit < 1 or limit > PREVIEW_MAX_LIMIT:
        raise ValidationAppError(f"Preview limit must be between 1 and {PREVIEW_MAX_LIMIT}.")

    con = duckdb.connect(":memory:")
    try:
        con.execute("SET memory_limit = '256MB'")
        con.execute("SET threads = 1")
        con.execute("SET preserve_insertion_order = true")

        rel = con.read_parquet(parquet_path.as_posix())
        rel.create_view("src")

        desc_rows = con.execute("DESCRIBE src").fetchall()
        columns = [ParquetPreviewColumn(name=str(r[0]), dtype=str(r[1])) for r in desc_rows]
        count_row = con.execute("SELECT COUNT(*) FROM src").fetchone()
        total_rows = int(count_row[0]) if count_row is not None else 0

        if not columns or total_rows == 0 or offset >= total_rows:
            return ParquetPreviewResult(
                columns=columns,
                items=[],
                total_rows=total_rows,
                offset=offset,
                limit=limit,
                returned_rows=0,
                has_more=False,
                truncated_cells_count=0,
            )

        quoted_cols = ", ".join(_quote_ident(col.name) for col in columns)
        raw_rows = con.execute(
            f"SELECT {quoted_cols} FROM src LIMIT ? OFFSET ?",  # noqa: S608
            [limit, offset],
        ).fetchall()
    finally:
        con.close()

    items: list[PreviewRowRead] = []
    truncated_cells_count = 0
    estimated_bytes = 0

    for row_delta, raw_row in enumerate(raw_rows):
        row_values: list[PreviewCellValue] = []
        for raw_cell in raw_row:
            serialized, was_truncated = serialize_preview_cell(raw_cell)
            if was_truncated:
                truncated_cells_count += 1
            row_values.append(serialized)
        row_model = PreviewRowRead(row_index=offset + row_delta, values=row_values)
        estimated_bytes += len(
            json.dumps(row_model.model_dump(), ensure_ascii=False).encode("utf-8")
        )
        if estimated_bytes > PREVIEW_MAX_RESPONSE_BYTES:
            raise ValidationAppError(
                "Requested preview page exceeds maximum response size (3 MiB). "
                "Request fewer rows per page.",
                code="PREVIEW_RESPONSE_TOO_LARGE",
            )
        items.append(row_model)

    returned_rows = len(items)
    has_more = (offset + returned_rows) < total_rows
    return ParquetPreviewResult(
        columns=columns,
        items=items,
        total_rows=total_rows,
        offset=offset,
        limit=limit,
        returned_rows=returned_rows,
        has_more=has_more,
        truncated_cells_count=truncated_cells_count,
    )

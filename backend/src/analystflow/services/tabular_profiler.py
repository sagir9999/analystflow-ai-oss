"""Deterministic DuckDB profiling and data-quality assessment for immutable V1 Parquet."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import duckdb

from analystflow.analytical.numerical import NonFiniteNumberError, sanitize_json_value
from analystflow.domain.profiling import (
    CategoryFrequency,
    ColumnProfileRead,
    LogicalColumnType,
    NumericHistogramBin,
    QualityFlagRead,
    QualityStatus,
)

SENSITIVITY_DISCLAIMER = (
    "Automated sensitivity/PII scanning is heuristic and not infallible; "
    "deny-by-default privacy and external LLM transmission restrictions remain active."
)

_INTEGER_DTYPES = frozenset(
    {
        "TINYINT",
        "SMALLINT",
        "INTEGER",
        "INT",
        "BIGINT",
        "HUGEINT",
        "UTINYINT",
        "USMALLINT",
        "UINTEGER",
        "UBIGINT",
        "INT1",
        "INT2",
        "INT4",
        "INT8",
    }
)
_FLOAT_DTYPES = frozenset({"FLOAT", "REAL", "DOUBLE"})
_TEMPORAL_DTYPES = frozenset(
    {"DATE", "TIME", "TIMESTAMP", "TIMESTAMP WITH TIME ZONE", "TIMESTAMPTZ"}
)

_PII_COLUMN_KEYWORDS: tuple[tuple[str, str], ...] = (
    ("email", "email"),
    ("e_mail", "email"),
    ("phone", "phone"),
    ("mobile", "phone"),
    ("telephone", "phone"),
    ("ssn", "ssn"),
    ("social_security", "ssn"),
    ("credit_card", "payment_card"),
    ("card_number", "payment_card"),
    ("iban", "financial_account"),
    ("passport", "government_id"),
    ("national_id", "government_id"),
    ("ip_address", "ip_address"),
    ("address", "street_address"),
    ("birth_date", "date_of_birth"),
    ("dob", "date_of_birth"),
    ("password", "secret_credential"),
    ("secret", "secret_credential"),
)

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_SSN_RE = re.compile(r"^(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}$")
_PHONE_RE = re.compile(r"^(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]?\d{4}$")
_IPV4_RE = re.compile(r"^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)$")
_CARD_RE = re.compile(r"^(?:\d[ -]*?){13,19}$")


@dataclass(frozen=True, slots=True)
class ComputedDatasetProfile:
    """Deterministic in-memory output prior to persistent DB serialization."""

    row_count: int
    column_count: int
    exact_duplicate_rows: int
    duplicate_row_rate: float
    rows_with_missing_count: int
    total_missing_cells: int
    constant_column_count: int
    empty_column_count: int
    potential_pii_column_count: int
    quality_status: QualityStatus
    columns: list[ColumnProfileRead]
    empty_columns: list[str]
    constant_columns: list[str]
    high_missingness_columns: list[str]
    any_missingness_columns: list[str]
    outlier_iqr_columns: list[str]
    outlier_zscore_columns: list[str]
    type_ambiguity_columns: list[str]
    potential_pii_columns: list[str]
    flags: list[QualityFlagRead]
    sensitivity_disclaimer: str


def _q(ident: str) -> str:
    """Quote a SQL identifier cleanly without introducing unescaped characters."""
    return '"' + ident.replace('"', '""') + '"'


def _classify_duckdb_dtype(dtype: str, non_null_count: int) -> LogicalColumnType:
    if non_null_count == 0:
        return LogicalColumnType.EMPTY
    upper = dtype.upper().split("(", 1)[0].strip()
    if upper in _INTEGER_DTYPES:
        return LogicalColumnType.INTEGER
    if upper in _FLOAT_DTYPES or upper.startswith("DECIMAL"):
        return LogicalColumnType.FLOAT
    if upper in ("BOOLEAN", "BOOL"):
        return LogicalColumnType.BOOLEAN
    if upper in _TEMPORAL_DTYPES:
        return LogicalColumnType.TEMPORAL
    return LogicalColumnType.CATEGORICAL


def _luhn_valid(digits: str) -> bool:
    total = 0
    reverse = digits[::-1]
    for idx, ch in enumerate(reverse):
        n = ord(ch) - 48
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _detect_pii_in_samples(col_name: str, samples: list[str]) -> tuple[list[str], str]:
    col_lower = re.sub(r"[^a-z0-9]+", "_", col_name.lower()).strip("_")
    name_cats: set[str] = set()
    for kw, cat in _PII_COLUMN_KEYWORDS:
        if kw in col_lower:
            name_cats.add(cat)

    val_cats: set[str] = set()
    for raw in samples:
        s = raw.strip()
        if not s:
            continue
        if _EMAIL_RE.match(s):
            val_cats.add("email")
        if _SSN_RE.match(s):
            val_cats.add("ssn")
        if _PHONE_RE.match(s):
            val_cats.add("phone")
        if _IPV4_RE.match(s):
            val_cats.add("ip_address")
        if _CARD_RE.match(s):
            digits = re.sub(r"\D", "", s)
            if 13 <= len(digits) <= 19 and _luhn_valid(digits):
                val_cats.add("payment_card")

    all_cats = sorted(name_cats | val_cats)
    if name_cats and val_cats:
        return all_cats, "both"
    if name_cats:
        return all_cats, "column_name"
    if val_cats:
        return all_cats, "value_pattern"
    return [], "none"


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    f = float(val)
    if math.isnan(f) or math.isinf(f):
        return None
    sanitized = sanitize_json_value(f)
    return float(sanitized) if sanitized is not None else None


def _safe_timestamp_str(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return str(sanitize_json_value(val))
    return str(val)


def _run_sql(con: duckdb.DuckDBPyConnection, sql: str) -> list[tuple[Any, ...]]:
    return con.execute(sql).fetchall()


def _run_sql_one(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[Any, ...]:
    row = con.execute(sql).fetchone()
    if row is None:
        raise RuntimeError("Expected single aggregate row from DuckDB query.")
    return row


def profile_parquet_file(parquet_path: Path) -> ComputedDatasetProfile:
    """Profile an immutable V1 Parquet file strictly read-only via DuckDB."""
    con = duckdb.connect(":memory:")
    try:
        con.execute("SET memory_limit = '512MB'")
        con.execute("SET threads = 2")
        rel = con.read_parquet(parquet_path.as_posix())
        rel.create_view("src")

        desc_rows = _run_sql(con, "DESCRIBE src")
        col_specs: list[tuple[str, str, bool]] = [
            (str(r[0]), str(r[1]), str(r[2]).upper() != "NO") for r in desc_rows
        ]
        column_count = len(col_specs)
        total_row = _run_sql_one(con, "SELECT COUNT(*) FROM src")
        row_count = int(total_row[0])

        if row_count > 0 and column_count > 0:
            distinct_row = _run_sql_one(con, "SELECT COUNT(*) FROM (SELECT DISTINCT * FROM src)")
            distinct_rows_count = int(distinct_row[0])
            exact_duplicate_rows = max(0, row_count - distinct_rows_count)
            duplicate_row_rate = float(sanitize_json_value(exact_duplicate_rows / row_count))

            null_predicates = " OR ".join(f"{_q(name)} IS NULL" for name, _, _ in col_specs)
            # Identifiers are quoted exclusively via _q() from DESCRIBE src schema metadata.
            missing_rows_row = _run_sql_one(
                con,
                "SELECT COUNT(*) FILTER (WHERE " + null_predicates + ") FROM src",  # noqa: S608
            )
            rows_with_missing_count = int(missing_rows_row[0])
        else:
            exact_duplicate_rows = 0
            duplicate_row_rate = 0.0
            rows_with_missing_count = 0

        columns: list[ColumnProfileRead] = []
        empty_columns: list[str] = []
        constant_columns: list[str] = []
        high_missingness_columns: list[str] = []
        any_missingness_columns: list[str] = []
        outlier_iqr_columns: list[str] = []
        outlier_zscore_columns: list[str] = []
        type_ambiguity_columns: list[str] = []
        potential_pii_columns: list[str] = []
        flags: list[QualityFlagRead] = []
        total_missing_cells = 0

        for name, dtype, nullable in col_specs:
            q_col = _q(name)
            base_row = _run_sql_one(
                con,
                f"SELECT COUNT({q_col}), COUNT(*) - COUNT({q_col}), COUNT(DISTINCT {q_col}) "  # noqa: S608
                "FROM src",
            )
            non_null_count = int(base_row[0])
            missing_count = int(base_row[1])
            distinct_count = int(base_row[2])
            total_missing_cells += missing_count

            missing_rate = (
                float(sanitize_json_value(missing_count / row_count)) if row_count > 0 else 0.0
            )
            distinct_ratio = (
                float(sanitize_json_value(distinct_count / non_null_count))
                if non_null_count > 0
                else None
            )

            logical_type = _classify_duckdb_dtype(dtype, non_null_count)
            is_empty = non_null_count == 0
            is_constant = non_null_count > 0 and distinct_count == 1
            is_all_unique = non_null_count > 0 and distinct_count == non_null_count
            is_high_cardinality = False

            if is_empty:
                empty_columns.append(name)
                flags.append(
                    QualityFlagRead(
                        code="EMPTY_COLUMN",
                        severity="high",
                        column=name,
                        detail=f"Column '{name}' contains 100% missing values.",
                    )
                )
            elif is_constant:
                constant_columns.append(name)
                flags.append(
                    QualityFlagRead(
                        code="CONSTANT_COLUMN",
                        severity="warning",
                        column=name,
                        detail=f"Column '{name}' has constant value across non-null rows.",
                    )
                )

            if missing_count > 0:
                any_missingness_columns.append(name)
                if missing_rate >= 0.2 and not is_empty:
                    high_missingness_columns.append(name)
                    flags.append(
                        QualityFlagRead(
                            code="HIGH_MISSINGNESS",
                            severity="high",
                            column=name,
                            detail=(
                                f"Column '{name}' has {missing_count}/{row_count} missing values."
                            ),
                        )
                    )
                elif not is_empty:
                    flags.append(
                        QualityFlagRead(
                            code="MISSING_VALUES",
                            severity="warning",
                            column=name,
                            detail=f"Column '{name}' contains {missing_count} missing value(s).",
                        )
                    )

            undefined_explanations: dict[str, str] = {}
            sum_v: float | None = None
            mean_v: float | None = None
            median_v: float | None = None
            min_v: float | None = None
            max_v: float | None = None
            range_v: float | None = None
            q25_v: float | None = None
            q75_v: float | None = None
            iqr_v: float | None = None
            pop_var_v: float | None = None
            samp_var_v: float | None = None
            pop_sd_v: float | None = None
            samp_sd_v: float | None = None
            skew_v: float | None = None
            outlier_iqr_cnt: int | None = None
            outlier_z_cnt: int | None = None
            histogram: list[NumericHistogramBin] = []
            top_values: list[CategoryFrequency] = []
            top_values_redacted = False
            min_ts: str | None = None
            max_ts: str | None = None
            type_ambiguity_flag = False
            pii_cats: list[str] = []
            pii_basis: str = "none"

            if logical_type in (LogicalColumnType.INTEGER, LogicalColumnType.FLOAT):
                stats_row = _run_sql_one(
                    con,
                    f"SELECT SUM(CAST({q_col} AS DOUBLE)), AVG(CAST({q_col} AS DOUBLE)), "  # noqa: S608
                    f"MEDIAN(CAST({q_col} AS DOUBLE)), "
                    f"QUANTILE_CONT(CAST({q_col} AS DOUBLE), 0.25), "
                    f"QUANTILE_CONT(CAST({q_col} AS DOUBLE), 0.75), "
                    f"MIN(CAST({q_col} AS DOUBLE)), MAX(CAST({q_col} AS DOUBLE)), "
                    f"VAR_POP(CAST({q_col} AS DOUBLE)), VAR_SAMP(CAST({q_col} AS DOUBLE)), "
                    f"STDDEV_POP(CAST({q_col} AS DOUBLE)), STDDEV_SAMP(CAST({q_col} AS DOUBLE)), "
                    f"SKEWNESS(CAST({q_col} AS DOUBLE)) "
                    "FROM src",
                )
                sum_v = _safe_float(stats_row[0])
                mean_v = _safe_float(stats_row[1])
                median_v = _safe_float(stats_row[2])
                q25_v = _safe_float(stats_row[3])
                q75_v = _safe_float(stats_row[4])
                min_v = _safe_float(stats_row[5])
                max_v = _safe_float(stats_row[6])
                pop_var_v = _safe_float(stats_row[7])
                samp_var_v = _safe_float(stats_row[8]) if non_null_count >= 2 else None
                pop_sd_v = _safe_float(stats_row[9])
                samp_sd_v = _safe_float(stats_row[10]) if non_null_count >= 2 else None

                if min_v is not None and max_v is not None:
                    range_v = _safe_float(max_v - min_v)
                if q25_v is not None and q75_v is not None:
                    iqr_v = _safe_float(q75_v - q25_v)

                if non_null_count < 2:
                    undefined_explanations["sample_variance"] = "Requires at least 2 observations."
                    undefined_explanations["sample_std_dev"] = "Requires at least 2 observations."

                if non_null_count < 3 or pop_sd_v is None or pop_sd_v == 0.0:
                    skew_v = None
                    undefined_explanations["skewness"] = (
                        "Undefined for constant values (zero variance) or sample size < 3."
                    )
                else:
                    skew_v = _safe_float(stats_row[11])
                    if skew_v is None:
                        undefined_explanations["skewness"] = "Skewness undefined for sample."

                # Outlier counts (flagging only; never mutated/removed)
                if (
                    non_null_count >= 4
                    and q25_v is not None
                    and q75_v is not None
                    and iqr_v is not None
                    and iqr_v > 0.0
                ):
                    lower_f = q25_v - 1.5 * iqr_v
                    upper_f = q75_v + 1.5 * iqr_v
                    iqr_res = con.execute(
                        f"SELECT COUNT(*) FILTER (WHERE CAST({q_col} AS DOUBLE) < ? "  # noqa: S608
                        f"OR CAST({q_col} AS DOUBLE) > ?) FROM src",
                        [lower_f, upper_f],
                    ).fetchone()
                    outlier_iqr_cnt = int(iqr_res[0]) if iqr_res else 0
                    if outlier_iqr_cnt > 0:
                        outlier_iqr_columns.append(name)
                        flags.append(
                            QualityFlagRead(
                                code="OUTLIERS_IQR",
                                severity="info",
                                column=name,
                                detail=(
                                    f"Flagged {outlier_iqr_cnt} observation(s) outside 1.5*IQR "
                                    "(diagnostic flag only; not automatically treated as errors)."
                                ),
                            )
                        )
                else:
                    outlier_iqr_cnt = 0

                if (
                    non_null_count >= 3
                    and mean_v is not None
                    and samp_sd_v is not None
                    and samp_sd_v > 0.0
                ):
                    z_res = con.execute(
                        f"SELECT COUNT(*) FILTER ("  # noqa: S608
                        f"WHERE ABS((CAST({q_col} AS DOUBLE) - ?) / ?) > 3.0) FROM src",
                        [mean_v, samp_sd_v],
                    ).fetchone()
                    outlier_z_cnt = int(z_res[0]) if z_res else 0
                    if outlier_z_cnt > 0:
                        outlier_zscore_columns.append(name)
                else:
                    outlier_z_cnt = 0

                # Bounded deterministic 10-bin histogram when span > 0
                if min_v is not None and max_v is not None and max_v > min_v:
                    bin_width = (max_v - min_v) / 10.0
                    hist_rows = con.execute(
                        f"SELECT LEAST(9, GREATEST(0, "  # noqa: S608
                        f"CAST(FLOOR((CAST({q_col} AS DOUBLE) - ?) / ?) AS INTEGER))) AS b, "
                        f"COUNT(*) FROM src WHERE {q_col} IS NOT NULL GROUP BY b ORDER BY b",
                        [min_v, bin_width],
                    ).fetchall()
                    counts_by_bin = {int(r[0]): int(r[1]) for r in hist_rows}
                    for b_idx in range(10):
                        b_low = _safe_float(min_v + b_idx * bin_width)
                        b_high = _safe_float(
                            max_v if b_idx == 9 else min_v + (b_idx + 1) * bin_width
                        )
                        if b_low is not None and b_high is not None:
                            histogram.append(
                                NumericHistogramBin(
                                    lower=b_low,
                                    upper=b_high,
                                    count=counts_by_bin.get(b_idx, 0),
                                )
                            )

                # Column-name PII check even on numeric ID/salary columns
                pii_cats, pii_basis = _detect_pii_in_samples(name, [])

            elif logical_type == LogicalColumnType.TEMPORAL:
                ts_row = _run_sql_one(
                    con,
                    f"SELECT MIN({q_col}), MAX({q_col}) FROM src",  # noqa: S608
                )
                min_ts = _safe_timestamp_str(ts_row[0])
                max_ts = _safe_timestamp_str(ts_row[1])
                pii_cats, pii_basis = _detect_pii_in_samples(name, [])

            elif logical_type in (LogicalColumnType.CATEGORICAL, LogicalColumnType.BOOLEAN):
                if (
                    logical_type == LogicalColumnType.CATEGORICAL
                    and distinct_ratio is not None
                    and non_null_count >= 20
                    and distinct_ratio >= 0.8
                ):
                    is_high_cardinality = True
                    logical_type = LogicalColumnType.TEXT

                # Type ambiguity & PII sampling for text/categorical columns
                if logical_type in (LogicalColumnType.CATEGORICAL, LogicalColumnType.TEXT):
                    sample_rows = _run_sql(
                        con,
                        f"SELECT DISTINCT CAST({q_col} AS VARCHAR) FROM src "  # noqa: S608
                        f"WHERE {q_col} IS NOT NULL LIMIT 1000",
                    )
                    samples = [str(r[0]) for r in sample_rows]
                    pii_cats, pii_basis = _detect_pii_in_samples(name, samples)

                    # Type ambiguity: >= 80% non-null values cast cleanly to numeric or timestamp
                    amb_row = _run_sql_one(
                        con,
                        f"SELECT "  # noqa: S608
                        f"COUNT(TRY_CAST(CAST({q_col} AS VARCHAR) AS DOUBLE)), "
                        f"COUNT(TRY_CAST(CAST({q_col} AS VARCHAR) AS TIMESTAMP)) "
                        f"FROM src WHERE {q_col} IS NOT NULL",
                    )
                    num_parse = int(amb_row[0])
                    ts_parse = int(amb_row[1])
                    if non_null_count > 0 and max(num_parse, ts_parse) / non_null_count >= 0.8:
                        type_ambiguity_flag = True
                        type_ambiguity_columns.append(name)
                        flags.append(
                            QualityFlagRead(
                                code="TYPE_AMBIGUITY",
                                severity="info",
                                column=name,
                                detail=(
                                    f"Text column '{name}' appears predominantly numeric or "
                                    "temporal and may require explicit type casting."
                                ),
                            )
                        )
                else:
                    pii_cats, pii_basis = _detect_pii_in_samples(name, [])

                if pii_cats:
                    top_values_redacted = True
                else:
                    top_rows = _run_sql(
                        con,
                        f"SELECT CAST({q_col} AS VARCHAR) AS v, COUNT(*) AS c FROM src "  # noqa: S608
                        f"WHERE {q_col} IS NOT NULL GROUP BY v ORDER BY c DESC, v ASC LIMIT 10",
                    )
                    for val_str, cnt in top_rows:
                        c_int = int(cnt)
                        share = (
                            float(sanitize_json_value(c_int / non_null_count))
                            if non_null_count > 0
                            else 0.0
                        )
                        top_values.append(
                            CategoryFrequency(value=str(val_str), count=c_int, share=share)
                        )

            else:
                pii_cats, pii_basis = _detect_pii_in_samples(name, [])

            potential_pii = bool(pii_cats)
            if potential_pii:
                potential_pii_columns.append(name)
                flags.append(
                    QualityFlagRead(
                        code="POTENTIAL_PII",
                        severity="warning",
                        column=name,
                        detail=(
                            f"Column '{name}' flagged for potential sensitivity/PII "
                            f"({', '.join(pii_cats)}); sample values masked."
                        ),
                    )
                )

            try:
                _ = sanitize_json_value(missing_rate)
            except NonFiniteNumberError as exc:  # pragma: no cover - defensive guard
                raise ValueError("Non-finite profiling rate computed.") from exc

            columns.append(
                ColumnProfileRead(
                    name=name,
                    duckdb_dtype=dtype,
                    logical_type=logical_type,
                    nullable=nullable,
                    non_null_count=non_null_count,
                    missing_count=missing_count,
                    missing_rate=missing_rate,
                    distinct_count=distinct_count,
                    distinct_ratio=distinct_ratio,
                    is_empty=is_empty,
                    is_constant=is_constant,
                    is_all_unique=is_all_unique,
                    is_high_cardinality=is_high_cardinality,
                    type_ambiguity_flag=type_ambiguity_flag,
                    potential_pii=potential_pii,
                    pii_categories=pii_cats,
                    pii_detection_basis=pii_basis,  # type: ignore[arg-type]
                    count=non_null_count,
                    sum=sum_v,
                    mean=mean_v,
                    median=median_v,
                    min_value=min_v,
                    max_value=max_v,
                    range=range_v,
                    q25=q25_v,
                    q75=q75_v,
                    iqr=iqr_v,
                    population_variance=pop_var_v,
                    sample_variance=samp_var_v,
                    population_std_dev=pop_sd_v,
                    sample_std_dev=samp_sd_v,
                    skewness=skew_v,
                    outlier_count_iqr=outlier_iqr_cnt,
                    outlier_count_zscore=outlier_z_cnt,
                    histogram=histogram,
                    top_values=top_values,
                    top_values_redacted=top_values_redacted,
                    min_timestamp=min_ts,
                    max_timestamp=max_ts,
                    undefined_explanations=undefined_explanations,
                )
            )

        if exact_duplicate_rows > 0:
            flags.append(
                QualityFlagRead(
                    code="DUPLICATE_ROWS",
                    severity="warning",
                    column=None,
                    detail=(
                        f"Detected {exact_duplicate_rows} exact duplicate row(s) "
                        "(diagnostic indicator only; rows are not removed automatically)."
                    ),
                )
            )

        if empty_columns or high_missingness_columns:
            quality_status = QualityStatus.ISSUES_DETECTED
        elif flags:
            quality_status = QualityStatus.WARNINGS
        else:
            quality_status = QualityStatus.GOOD

        return ComputedDatasetProfile(
            row_count=row_count,
            column_count=column_count,
            exact_duplicate_rows=exact_duplicate_rows,
            duplicate_row_rate=duplicate_row_rate,
            rows_with_missing_count=rows_with_missing_count,
            total_missing_cells=total_missing_cells,
            constant_column_count=len(constant_columns),
            empty_column_count=len(empty_columns),
            potential_pii_column_count=len(potential_pii_columns),
            quality_status=quality_status,
            columns=columns,
            empty_columns=empty_columns,
            constant_columns=constant_columns,
            high_missingness_columns=high_missingness_columns,
            any_missingness_columns=any_missingness_columns,
            outlier_iqr_columns=outlier_iqr_columns,
            outlier_zscore_columns=outlier_zscore_columns,
            type_ambiguity_columns=type_ambiguity_columns,
            potential_pii_columns=potential_pii_columns,
            flags=flags,
            sensitivity_disclaimer=SENSITIVITY_DISCLAIMER,
        )
    finally:
        con.close()

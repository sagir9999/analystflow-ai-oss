"""Isolated Phase 4.1 analytical engine dependency smoke tests.

Verifies DuckDB, Pandas, NumPy, OpenPyXL, and `defusedxml` behavior on small synthetic
in-memory or temporary-directory datasets without modifying persistent databases or claiming
completion of downstream `BENCH-001`..`BENCH-007` analytical benchmarks.
"""

from __future__ import annotations

import math
from pathlib import Path

import defusedxml.ElementTree as DefusedET
import duckdb
import numpy as np
import openpyxl
import openpyxl.xml
import pandas as pd
import pytest
from defusedxml import EntitiesForbidden

from analystflow.analytical.numerical import sanitize_exact_count, sanitize_json_value

pytestmark = [pytest.mark.unit]


def test_duckdb_in_memory_bounded_smoke() -> None:
    """Verify isolated DuckDB aggregation and bounded external-access/memory pragmas."""
    conn = duckdb.connect(":memory:")
    try:
        conn.execute("SET threads = 1")
        conn.execute("SET memory_limit = '256MB'")
        conn.execute("SET enable_external_access = false")
        conn.execute("SET autoinstall_known_extensions = false")
        conn.execute("SET autoload_known_extensions = false")

        assert conn.execute("SELECT current_setting('threads')").fetchone() == (1,)
        assert conn.execute("SELECT current_setting('enable_external_access')").fetchone() == (
            False,
        )
        assert conn.execute(
            "SELECT current_setting('autoinstall_known_extensions')"
        ).fetchone() == (False,)
        assert conn.execute("SELECT current_setting('autoload_known_extensions')").fetchone() == (
            False,
        )

        conn.execute("CREATE TEMP TABLE sample_metrics (grp VARCHAR, amount DOUBLE)")
        conn.executemany(
            "INSERT INTO sample_metrics VALUES (?, ?)",
            [("east", 10.0), ("east", 20.0), ("west", 15.0), ("west", None)],
        )
        rows = conn.execute(
            """
            SELECT grp, COUNT(amount) AS valid_n, SUM(amount) AS total, AVG(amount) AS mean_val
            FROM sample_metrics
            WHERE grp IN (?, ?)
            GROUP BY grp
            ORDER BY grp
            """,
            ["east", "west"],
        ).fetchall()
        assert rows == [("east", 2, 30.0, 15.0), ("west", 1, 15.0, 15.0)]
    finally:
        conn.close()


def test_pandas_numpy_missing_semantics_and_scalar_unboxing_smoke() -> None:
    """Verify Pandas/NumPy handling of valid numbers, missingness, and JSON unboxing."""
    frame = pd.DataFrame(
        {
            "metric": [12.5, 17.5, np.nan, 30.0],
            "count_col": pd.Series([2, 3, 0, 5], dtype="int64"),
        }
    )
    non_null = frame["metric"].dropna().to_numpy(dtype=np.float64)
    expected_sum = 60.0
    expected_mean = 20.0

    computed_sum = np.sum(non_null)
    computed_mean = np.mean(non_null)
    missing_count = frame["metric"].isna().sum()

    assert math.isclose(float(computed_sum), expected_sum, rel_tol=1e-12, abs_tol=1e-12)
    assert math.isclose(float(computed_mean), expected_mean, rel_tol=1e-12, abs_tol=1e-12)
    assert sanitize_exact_count(missing_count) == 1
    assert sanitize_exact_count(frame["count_col"].iloc[2]) == 0
    assert sanitize_json_value(
        {"mean": computed_mean, "missing": missing_count, "empty": None}
    ) == {
        "mean": 20.0,
        "missing": 1,
        "empty": None,
    }


def test_openpyxl_and_defusedxml_workbook_security_smoke(tmp_path: Path) -> None:
    """Verify isolated XLSX write/read and confirm `defusedxml` blocks entity bombs."""
    assert openpyxl.xml.DEFUSEDXML is True

    workbook_path = tmp_path / "synthetic_smoke.xlsx"
    wb_write = openpyxl.Workbook()
    try:
        sheet = wb_write.active
        assert sheet is not None
        sheet.title = "Metrics"
        sheet.append(["region", "revenue"])
        sheet.append(["north", 125.5])
        sheet.append(["south", 0])
        wb_write.save(workbook_path)
    finally:
        wb_write.close()

    wb_read = openpyxl.load_workbook(workbook_path, read_only=True, data_only=True)
    try:
        assert wb_read.sheetnames == ["Metrics"]
        rows = list(wb_read["Metrics"].iter_rows(values_only=True))
        assert rows == [("region", "revenue"), ("north", 125.5), ("south", 0)]
    finally:
        wb_read.close()

    xml_bomb = (
        '<?xml version="1.0"?>'
        "<!DOCTYPE lolz [<!ENTITY lol 'lol'><!ENTITY lol1 '&lol;&lol;'>]>"
        "<root>&lol1;</root>"
    )
    with pytest.raises(EntitiesForbidden):
        DefusedET.fromstring(xml_bomb)

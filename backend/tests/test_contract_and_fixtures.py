"""Contract, controlled OpenAPI drift, and preparatory benchmark fixture tests.

Traceability: API-CON-01 (NFR-MNT-004, NFR-MNT-006), TST-REG-01 (NFR-MNT-008, DEV-006).
"""

from __future__ import annotations

import copy
import csv
import json
import math
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from statistics import mean, median, pvariance, variance
from typing import Any

import pytest

from analystflow.core.config import get_repo_root


@pytest.mark.contract
@pytest.mark.regression
def test_exported_openapi_snapshot_matches_backend_models() -> None:
    """Verify deterministic OpenAPI export matches committed contracts/openapi.foundation.json."""
    repo_root = get_repo_root()
    snapshot_path = repo_root / "contracts" / "openapi.foundation.json"
    export_script = repo_root / "scripts" / "export_openapi.py"
    assert snapshot_path.is_file()
    assert export_script.is_file()

    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(export_script), "--check"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"OpenAPI contract parity failed: {proc.stdout}\n{proc.stderr}"
    assert "OPENAPI_CONTRACT_PARITY=ok" in proc.stdout


def _mutate_required_field(schema: dict[str, Any]) -> None:
    schema["components"]["schemas"]["ProjectRead"]["required"].append("unexpected_field")


def _mutate_enum_value(schema: dict[str, Any]) -> None:
    schema["components"]["schemas"]["ProjectDomain"]["enum"].append("unauthorized_domain")


def _mutate_nullable_property(schema: dict[str, Any]) -> None:
    # Replace nullable anyOf (string | null) with non-nullable string only
    schema["components"]["schemas"]["ProjectRead"]["properties"]["description"] = {"type": "string"}


def _mutate_field_constraint(schema: dict[str, Any]) -> None:
    schema["components"]["schemas"]["ProjectCreateRequest"]["properties"]["name"]["maxLength"] = 64


def _mutate_route_method(schema: dict[str, Any]) -> None:
    del schema["paths"]["/api/v1/projects"]["post"]


def _mutate_response_schema_ref(schema: dict[str, Any]) -> None:
    post_op = schema["paths"]["/api/v1/projects"]["post"]
    post_op["responses"]["201"]["content"]["application/json"]["schema"]["$ref"] = (
        "#/components/schemas/WorkspaceRead"
    )


@pytest.mark.contract
@pytest.mark.regression
@pytest.mark.parametrize(
    ("drift_kind", "mutator"),
    [
        ("required_field", _mutate_required_field),
        ("enum_change", _mutate_enum_value),
        ("nullable_change", _mutate_nullable_property),
        ("constraint_change", _mutate_field_constraint),
        ("route_method_change", _mutate_route_method),
        ("response_schema_change", _mutate_response_schema_ref),
    ],
)
def test_openapi_drift_detection_catches_meaningful_contract_changes(
    tmp_path: Path,
    drift_kind: str,
    mutator: Callable[[dict[str, Any]], None],
) -> None:
    """Verify export_openapi --check detects schema, enum, nullable, constraint, and route drift."""
    repo_root = get_repo_root()
    snapshot_path = repo_root / "contracts" / "openapi.foundation.json"
    export_script = repo_root / "scripts" / "export_openapi.py"

    baseline = json.loads(snapshot_path.read_text(encoding="utf-8"))
    mutated = copy.deepcopy(baseline)
    mutator(mutated)

    drifted_path = tmp_path / f"openapi.drifted.{drift_kind}.json"
    drifted_path.write_text(json.dumps(mutated, sort_keys=True, indent=2) + "\n", encoding="utf-8")

    proc = subprocess.run(  # noqa: S603
        [sys.executable, str(export_script), "--check", "--snapshot", str(drifted_path)],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1, f"Expected drift failure for {drift_kind}"
    assert "OPENAPI_CONTRACT_DRIFT=detected" in proc.stderr


@pytest.mark.unit
@pytest.mark.regression
def test_synthetic_benchmark_fixtures_and_reference_truths() -> None:
    """Verify preparatory BENCH-001/002 and project fixtures are small, non-PII, and exact."""
    repo_root = get_repo_root()
    bench_001_csv = repo_root / "benchmarks" / "fixtures" / "bench_001_clean_numerical.csv"
    bench_001_ref = repo_root / "benchmarks" / "reference_results" / "bench_001_reference.json"
    bench_002_csv = repo_root / "benchmarks" / "fixtures" / "bench_002_quality_edge_cases.csv"
    projects_seed = repo_root / "benchmarks" / "fixtures" / "projects_seed.json"

    for artifact in (bench_001_csv, bench_001_ref, bench_002_csv, projects_seed):
        assert artifact.is_file()
        assert artifact.stat().st_size < 16 * 1024

    with bench_001_csv.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    metric_x = [float(row["metric_x"]) for row in rows]
    ref = json.loads(bench_001_ref.read_text(encoding="utf-8"))

    assert ref["synthetic_only"] is True
    assert ref["contains_pii"] is False
    assert len(metric_x) == ref["metric_x"]["count"]
    assert sum(metric_x) == pytest.approx(ref["metric_x"]["sum"])
    assert mean(metric_x) == pytest.approx(ref["metric_x"]["mean"])
    assert median(metric_x) == pytest.approx(ref["metric_x"]["median"])
    assert (max(metric_x) - min(metric_x)) == pytest.approx(ref["metric_x"]["range"])
    assert pvariance(metric_x) == pytest.approx(ref["metric_x"]["population_variance"])
    assert variance(metric_x) == pytest.approx(ref["metric_x"]["sample_variance"])
    assert math.sqrt(200.0) == pytest.approx(ref["metric_x"]["population_std_dev"])
    assert math.sqrt(250.0) == pytest.approx(ref["metric_x"]["sample_std_dev"])

    with bench_002_csv.open(encoding="utf-8", newline="") as handle:
        edge_rows = list(csv.DictReader(handle))
    assert any(row["revenue_usd"] == "" for row in edge_rows)
    assert len({tuple(r.items()) for r in edge_rows}) < len(edge_rows)
    assert len({row["constant_flag"] for row in edge_rows}) == 1
    assert any(row["revenue_usd"] == "9800.00" for row in edge_rows)

    seed = json.loads(projects_seed.read_text(encoding="utf-8"))
    assert seed["synthetic_only"] is True
    assert seed["contains_pii"] is False
    assert len(seed["valid_projects"]) >= 2

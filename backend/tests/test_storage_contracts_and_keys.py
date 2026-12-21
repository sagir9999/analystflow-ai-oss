"""Unit and security contract tests for Phase 4.2 storage keys, scopes, and quotas."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from pydantic import ValidationError

from analystflow.core.config import Settings, get_repo_root
from analystflow.storage import (
    ArtifactCategory,
    FinalizedStorageReference,
    InvalidStorageKeyError,
    StorageQuotaConfig,
    StorageRootSecurityError,
    StorageScope,
    StorageScopeError,
    StorageState,
    assert_key_within_scope,
    generate_storage_key,
    parse_and_validate_storage_key,
    resolve_contained_path,
    sanitize_display_filename,
    validate_sha256_digest,
    validate_uuid_segment,
)

pytestmark = [pytest.mark.unit]

_WS_A = "00000000-0000-0000-0000-000000000001"
_PROJ_A = "11111111-1111-1111-1111-111111111111"
_DS_A = "22222222-2222-2222-2222-222222222222"
_WS_B = "99999999-9999-9999-9999-999999999999"


@pytest.mark.parametrize(
    ("category", "needs_dataset", "expected_segment"),
    [
        (ArtifactCategory.ORIGINAL_DATASET, True, "originals"),
        (ArtifactCategory.DATASET_VERSION, True, "versions"),
        (ArtifactCategory.RESULT_ARTIFACT, False, "artifacts/results"),
        (ArtifactCategory.CHART_ARTIFACT, False, "artifacts/charts"),
        (ArtifactCategory.REPORT_ARTIFACT, False, "artifacts/reports"),
        (ArtifactCategory.PASSPORT_ARTIFACT, False, "artifacts/passports"),
    ],
)
def test_generate_and_parse_storage_keys_for_all_categories(
    category: ArtifactCategory,
    needs_dataset: bool,
    expected_segment: str,
) -> None:
    """Server-generated keys preserve namespace layout without leaking user filenames."""
    scope = StorageScope(
        workspace_id=_WS_A,
        project_id=_PROJ_A,
        dataset_id=_DS_A if needs_dataset else None,
    )
    key = generate_storage_key(scope=scope, category=category)
    assert expected_segment in key.raw_key
    assert key.raw_key.startswith(f"workspaces/{_WS_A}/projects/{_PROJ_A}/")
    parsed = parse_and_validate_storage_key(key.raw_key)
    assert parsed == key
    assert_key_within_scope(parsed, scope)


@pytest.mark.security
@pytest.mark.regression
@pytest.mark.parametrize(
    "bad_key",
    [
        "",
        "/workspaces/" + _WS_A + "/projects/" + _PROJ_A + "/artifacts/results/" + _DS_A,
        "workspaces/../projects/11111111-1111-1111-1111-111111111111/artifacts/results/22222222-2222-2222-2222-222222222222",
        r"workspaces\00000000-0000-0000-0000-000000000001\projects\11111111-1111-1111-1111-111111111111\artifacts\results\22222222-2222-2222-2222-222222222222",
        "C:/workspaces/00000000-0000-0000-0000-000000000001/projects/11111111-1111-1111-1111-111111111111/artifacts/results/22222222-2222-2222-2222-222222222222",
        "//fileserver/share/object",
        "workspaces/00000000-0000-0000-0000-000000000001/projects/11111111-1111-1111-1111-111111111111/artifacts/results/22222222-2222-2222-2222-222222222222:ads",
        "workspaces/00000000-0000-0000-0000-000000000001/projects/11111111-1111-1111-1111-111111111111/artifacts/results/CON",
        "workspaces/00000000-0000-0000-0000-000000000001/projects/11111111-1111-1111-1111-111111111111/artifacts/results/NUL",
        "workspaces/00000000-0000-0000-0000-000000000001/projects/11111111-1111-1111-1111-111111111111/artifacts/results/%2e%2e",
        "workspaces/00000000-0000-0000-0000-000000000001/projects/11111111-1111-1111-1111-111111111111/artifacts/results/not-a-uuid",
        "workspaces/00000000-0000-0000-0000-000000000001/projects/11111111-1111-1111-1111-111111111111/artifacts/unknown/22222222-2222-2222-2222-222222222222",
        "workspaces/00000000-0000-0000-0000-000000000001/projects/11111111-1111-1111-1111-111111111111/artifacts/results/22222222-2222-2222-2222-222222222222\x00.csv",
    ],
)
def test_malicious_or_malformed_storage_keys_rejected(bad_key: str) -> None:
    """Reject traversal, UNC, ADS, drive letters, DOS devices, NULs, and invalid categories."""
    with pytest.raises(InvalidStorageKeyError):
        parse_and_validate_storage_key(bad_key)


@pytest.mark.security
def test_cross_scope_storage_key_and_uuid_validation() -> None:
    """Reject cross-workspace/project key resolution and non-canonical UUIDs."""
    scope_a = StorageScope(workspace_id=_WS_A, project_id=_PROJ_A, dataset_id=_DS_A)
    scope_b = StorageScope(workspace_id=_WS_B, project_id=_PROJ_A, dataset_id=_DS_A)
    key_a = generate_storage_key(scope=scope_a, category=ArtifactCategory.ORIGINAL_DATASET)
    with pytest.raises(StorageScopeError):
        assert_key_within_scope(key_a, scope_b)

    compact_uuid = uuid.UUID(_WS_A).hex
    with pytest.raises(InvalidStorageKeyError):
        validate_uuid_segment(compact_uuid, "workspace_id")
    with pytest.raises(InvalidStorageKeyError):
        validate_sha256_digest("not-a-sha256")
    with pytest.raises(InvalidStorageKeyError):
        generate_storage_key(
            scope=StorageScope(workspace_id=_WS_A, project_id=_PROJ_A),
            category=ArtifactCategory.ORIGINAL_DATASET,
        )


def test_display_filename_sanitization_never_leaks_paths() -> None:
    """Display filenames strip path prefixes and reject control/NUL bytes."""
    assert sanitize_display_filename(None) is None
    assert sanitize_display_filename(r"C:\secret\folder\sales_2026.csv") == "sales_2026.csv"
    assert sanitize_display_filename("../uploaded/budget.xlsx") == "budget.xlsx"
    with pytest.raises(InvalidStorageKeyError):
        sanitize_display_filename("bad\x00name.csv")
    with pytest.raises(InvalidStorageKeyError):
        sanitize_display_filename("..")


def test_finalized_storage_reference_restricts_phase_4_2_state_and_quotas() -> None:
    """Phase 4.2 contracts remain FINALIZED (never AVAILABLE) and mirror Settings units."""
    scope = StorageScope(workspace_id=_WS_A, project_id=_PROJ_A)
    key = generate_storage_key(scope=scope, category=ArtifactCategory.REPORT_ARTIFACT)
    with pytest.raises(ValidationError, match="FINALIZED"):
        FinalizedStorageReference(
            storage_key=key,
            category=ArtifactCategory.REPORT_ARTIFACT,
            size_bytes=10,
            sha256="a" * 64,
            state=StorageState.AVAILABLE,
        )

    quotas = StorageQuotaConfig.from_settings(Settings())
    assert quotas.max_upload_bytes == 25 * 1024 * 1024
    assert quotas.project_storage_quota_bytes == 500 * 1024 * 1024
    assert quotas.temporary_storage_budget_bytes == 500 * 1024 * 1024
    assert quotas.runtime_soft_quota_bytes == 4 * 1024 * 1024 * 1024
    assert quotas.runtime_hard_quota_bytes == 5 * 1024 * 1024 * 1024
    assert quotas.min_free_disk_bytes == 10 * 1024 * 1024 * 1024


def test_resolve_contained_path_blocks_repo_relative_root(tmp_path: Path) -> None:
    """Verify containment helper rejects relative roots and invalid segments."""
    with pytest.raises(StorageRootSecurityError):
        resolve_contained_path(
            authorized_root=Path("relative/runtime"),
            relative_parts=("staging", "file"),
        )
    with pytest.raises(InvalidStorageKeyError):
        resolve_contained_path(
            authorized_root=tmp_path,
            relative_parts=("staging", "CON"),
        )
    assert get_repo_root().exists()

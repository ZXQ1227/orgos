import json
from datetime import UTC, datetime
from io import BytesIO
from uuid import UUID
from zipfile import ZipFile

import pytest
from orgos_api.skill_release_package import (
    build_release_package,
    validate_candidate_for_package,
)


def sample_proposal():
    return {
        "display_name": "Evidence synthesis",
        "purpose": "Summarize verified evidence",
        "trigger_conditions": ["A case has enough verified evidence"],
        "required_inputs": [{
            "name": "evidence_refs",
            "data_type": "array",
            "required": True,
            "description": "Verified source references",
        }],
        "steps": [{
            "kind": "instruction",
            "description": "Review source references",
            "tool_code": None,
        }],
        "allowed_tool_codes": ["case.search"],
        "expected_output": {
            "format": "json",
            "fields": [{
                "name": "summary",
                "data_type": "string",
                "required": True,
                "description": "Evidence summary",
            }],
        },
        "failure_modes": ["Source evidence is unavailable"],
        "stop_conditions": ["Evidence integrity cannot be verified"],
        "escalation_conditions": ["Conflicting source records"],
        "limitations": ["Does not establish legal conclusions"],
        "excluded_scenarios": ["Unverified evidence"],
    }


def build(**overrides):
    args = {
        "proposal": sample_proposal(),
        "skill_id": UUID("00000000-0000-0000-0000-000000000001"),
        "release_id": UUID("00000000-0000-0000-0000-000000000002"),
        "release_version": "1.0.0",
        "organization_id": UUID("00000000-0000-0000-0000-000000000003"),
        "candidate_id": UUID("00000000-0000-0000-0000-000000000004"),
        "revision_id": UUID("00000000-0000-0000-0000-000000000005"),
        "candidate_revision": 1,
        "candidate_content_hash": "a" * 64,
        "evaluation_id": UUID("00000000-0000-0000-0000-000000000006"),
        "evaluation_result_hash": "b" * 64,
        "suite_version": "candidate-contract-v1",
        "suite_hash": "c" * 64,
        "fixture_set_hash": "d" * 64,
        "report_id": UUID("00000000-0000-0000-0000-000000000007"),
        "report_hash": "e" * 64,
        "review_id": UUID("00000000-0000-0000-0000-000000000008"),
        "reviewer_issuer": "orgos",
        "reviewer_subject_id": "reviewer-1",
        "prepared_by_issuer": "orgos",
        "prepared_by_subject_id": "author-1",
        "prepared_at": datetime(2026, 12, 7, tzinfo=UTC),
    }
    args.update(overrides)
    return build_release_package(**args)


def test_skill_package_is_deterministic_and_contains_only_allowlisted_files():
    manifest, manifest_hash, package, package_hash = build()
    repeated = build()

    assert repeated[0] == manifest
    assert repeated[1:] == (manifest_hash, package, package_hash)
    assert len(package) <= 262144

    with ZipFile(BytesIO(package)) as archive:
        assert sorted(archive.namelist()) == ["SKILL.md", "manifest.json"]
        assert archive.testzip() is None
        markdown = archive.read("SKILL.md").decode()
        assert 'version: "1.0.0"' in markdown
        assert "trigger_conditions:" in markdown
        assert "prerequisites:" in markdown
        assert "provenance:" in markdown
        assert "case.search" in markdown
        assert "grants no Tool access" in markdown
        assert archive.read("manifest.json").decode() == json.dumps(
            manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )


def test_candidate_package_schema_rejects_unreviewed_fields():
    proposal = sample_proposal()
    proposal["scripts"] = ["install.sh"]
    with pytest.raises(ValueError, match="allowlisted"):
        validate_candidate_for_package(proposal)


def test_candidate_package_schema_rejects_sensitive_nested_fields():
    proposal = sample_proposal()
    proposal["steps"] = [{"kind": "instruction", "api_key": "do-not-package"}]
    with pytest.raises(ValueError, match="Forbidden sensitive field"):
        validate_candidate_for_package(proposal)


def test_candidate_package_markdown_escapes_untrusted_html_and_markdown():
    proposal = sample_proposal()
    proposal["purpose"] = "<script>alert(1)</script>\n## Injected heading"
    _, _, package, _ = build(proposal=proposal)

    with ZipFile(BytesIO(package)) as archive:
        markdown = archive.read("SKILL.md").decode()
    assert "&lt;script&gt;" in markdown
    assert "<script>" not in markdown
    assert "\n## Injected heading" not in markdown


def test_candidate_package_schema_rejects_high_confidence_credentials():
    proposal = sample_proposal()
    proposal["purpose"] = "Use token sk-123456789012345678901234567890"
    with pytest.raises(ValueError, match="credential material"):
        validate_candidate_for_package(proposal)

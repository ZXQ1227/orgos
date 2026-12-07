from orgos_api.models import Experience, ExperienceOccurrence
from sqlalchemy import UniqueConstraint


def test_occurrence_records_run_scoped_observation_identity() -> None:
    table = ExperienceOccurrence.__table__

    assert table.name == "experience_occurrences"
    assert table.columns["fingerprint_version"].default.arg == 1
    assert str(table.columns["fingerprint_version"].server_default.arg) == "1"
    assert {
        "organization_id",
        "experience_id",
        "extraction_job_id",
        "source_run_id",
        "source_agent_id",
        "fingerprint",
        "fingerprint_version",
        "observed_at",
        "created_at",
    } <= set(table.columns.keys())

    unique_constraints = {
        tuple(column.name for column in constraint.columns)
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }
    assert ("experience_id", "source_run_id") in unique_constraints


def test_occurrence_lookup_indexes_are_scoped_to_run_and_job() -> None:
    indexes = {
        index.name: tuple(column.name for column in index.columns)
        for index in ExperienceOccurrence.__table__.indexes
    }

    assert indexes["ix_experience_occurrences_org_run"] == (
        "organization_id",
        "source_run_id",
    )
    assert indexes["uq_experience_occurrences_job_fingerprint"] == (
        "extraction_job_id",
        "fingerprint_version",
        "fingerprint",
    )
    assert next(
        index for index in ExperienceOccurrence.__table__.indexes
        if index.name == "uq_experience_occurrences_job_fingerprint"
    ).unique is True


def test_v2_canonical_identity_has_a_partial_unique_namespace() -> None:
    table = Experience.__table__
    assert "fingerprint_version" in table.columns
    assert table.columns["fingerprint_version"].default.arg == 1
    assert str(table.columns["fingerprint_version"].server_default.arg) == "1"
    index = next(
        item for item in table.indexes
        if item.name == "uq_experiences_canonical_identity_v2"
    )
    assert index.unique is True
    assert tuple(column.name for column in index.columns) == (
        "organization_id",
        "owner_model",
        "owner_issuer",
        "owner_subject_id",
        "owner_actor_type",
        "source_agent_id",
        "experience_type",
        "fingerprint_version",
        "fingerprint",
    )
    assert str(index.dialect_options["postgresql"]["where"]) == "fingerprint_version = 2"

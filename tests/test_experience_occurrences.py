from sqlalchemy import UniqueConstraint

from orgos_api.models import ExperienceOccurrence


def test_occurrence_records_run_scoped_observation_identity() -> None:
    table = ExperienceOccurrence.__table__

    assert table.name == "experience_occurrences"
    assert {
        "organization_id",
        "experience_id",
        "extraction_job_id",
        "source_run_id",
        "source_agent_id",
        "fingerprint",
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
    assert indexes["ix_experience_occurrences_job_fingerprint"] == (
        "extraction_job_id",
        "fingerprint",
    )

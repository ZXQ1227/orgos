"""Add tamper-evident hash chaining to recovery events.

Revision ID: 0014_tool_recovery_event_hash_chain
Revises: 0013_tool_recovery_cases
"""
import hashlib
import json
from datetime import UTC

import sqlalchemy as sa
from alembic import op

revision = "0014_tool_recovery_event_hash_chain"
down_revision = "0013_tool_recovery_cases"
branch_labels = None
depends_on = None


def _hash_event(row: dict, previous_hash: str | None) -> str:
    canonical = {
        "id": str(row["id"]),
        "organization_id": str(row["organization_id"]),
        "case_id": str(row["case_id"]),
        "event_type": row["event_type"],
        "actor_id": row["actor_id"],
        "payload": row["payload"],
        "occurred_at": (
            row["occurred_at"].replace(tzinfo=UTC)
            if row["occurred_at"].tzinfo is None
            else row["occurred_at"].astimezone(UTC)
        ).isoformat(),
        "previous_event_hash": previous_hash,
    }
    encoded = json.dumps(
        canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def upgrade() -> None:
    op.add_column(
        "tool_recovery_events",
        sa.Column("previous_event_hash", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "tool_recovery_events",
        sa.Column("event_hash", sa.String(length=64), nullable=True),
    )
    connection = op.get_bind()
    rows = connection.execute(
        sa.text(
            "SELECT id, organization_id, case_id, event_type, actor_id, payload, occurred_at "
            "FROM tool_recovery_events ORDER BY case_id, occurred_at, id"
        )
    ).mappings()
    previous_by_case: dict[str, str] = {}
    for row in rows:
        case_key = str(row["case_id"])
        previous_hash = previous_by_case.get(case_key)
        event_hash = _hash_event(dict(row), previous_hash)
        connection.execute(
            sa.text(
                "UPDATE tool_recovery_events SET previous_event_hash = :previous_hash, "
                "event_hash = :event_hash WHERE id = :event_id"
            ),
            {
                "previous_hash": previous_hash,
                "event_hash": event_hash,
                "event_id": row["id"],
            },
        )
        previous_by_case[case_key] = event_hash
    op.alter_column("tool_recovery_events", "event_hash", nullable=False)


def downgrade() -> None:
    op.drop_column("tool_recovery_events", "event_hash")
    op.drop_column("tool_recovery_events", "previous_event_hash")

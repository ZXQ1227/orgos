"""Snapshot tool output contracts for verifiable recovery.

Revision ID: 0016_recovery_verification
Revises: 0015_tool_recovery_episode
"""
import hashlib
import json
from datetime import UTC

import sqlalchemy as sa
from alembic import op

revision = "0016_recovery_verification"
down_revision = "0015_tool_recovery_episode"
branch_labels = None
depends_on = None


def _event_hash(row: dict, payload: dict, previous_hash: str | None) -> str:
    occurred_at = row["occurred_at"]
    normalized = (
        occurred_at.replace(tzinfo=UTC)
        if occurred_at.tzinfo is None
        else occurred_at.astimezone(UTC)
    )
    canonical = {
        "id": str(row["id"]),
        "organization_id": str(row["organization_id"]),
        "case_id": str(row["case_id"]),
        "event_type": row["event_type"],
        "actor_id": row["actor_id"],
        "payload": payload,
        "occurred_at": normalized.isoformat(),
        "previous_event_hash": previous_hash,
    }
    encoded = json.dumps(
        canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def upgrade() -> None:
    op.add_column(
        "tool_definitions",
        sa.Column("output_schema", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.add_column(
        "tool_definitions",
        sa.Column("replay_policy", sa.String(length=32), nullable=False, server_default="manual_only"),
    )
    op.add_column(
        "agent_tool_calls",
        sa.Column("output_schema_snapshot", sa.JSON(), nullable=True),
    )
    op.add_column(
        "agent_tool_calls",
        sa.Column(
            "replay_policy_snapshot", sa.String(length=32),
            nullable=False, server_default="manual_only",
        ),
    )
    connection = op.get_bind()
    tool_definitions = sa.table(
        "tool_definitions",
        sa.column("code", sa.String()),
        sa.column("output_schema", sa.JSON()),
    )
    connection.execute(
        tool_definitions.update().where(tool_definitions.c.code == "calculator").values(
            output_schema={
                "type": "object",
                "required": ["value"],
                "properties": {"value": {"type": "number"}},
                "additionalProperties": False,
            }
        )
    )
    connection.execute(
        tool_definitions.update().where(tool_definitions.c.code == "python_sandbox").values(
            output_schema={
                "type": "object",
                "properties": {
                    "stdout": {"type": "string"},
                    "stderr": {"type": "string"},
                    "exit_code": {"type": "integer"},
                },
                "required": ["stdout", "stderr", "exit_code"],
                "additionalProperties": False,
            }
        )
    )
    connection.execute(sa.text(
        "UPDATE agent_tool_calls AS calls "
        "SET output_schema_snapshot = tools.output_schema, "
        "replay_policy_snapshot = tools.replay_policy "
        "FROM tool_definitions AS tools "
        "WHERE calls.tool_code = tools.code AND calls.tool_version = tools.version"
    ))
    op.alter_column("tool_definitions", "output_schema", server_default=None)
    op.alter_column("tool_definitions", "replay_policy", server_default=None)
    op.alter_column("agent_tool_calls", "replay_policy_snapshot", server_default=None)

    # Backfill the identity fields missing from the original Phase 2.4.3 case-open events.
    legacy_openings = connection.execute(sa.text(
        "SELECT events.id, events.organization_id, events.case_id, events.event_type, "
        "events.actor_id, events.payload, events.occurred_at, calls.idempotency_key, "
        "cases.episode FROM tool_recovery_events AS events "
        "JOIN tool_recovery_cases AS cases ON cases.id = events.case_id "
        "JOIN agent_tool_calls AS calls ON calls.id = cases.tool_call_id "
        "WHERE events.event_type IN ('case_opened', 'case_reopened') "
        "ORDER BY events.case_id, events.occurred_at, events.id"
    )).mappings().all()
    recovery_events = sa.table(
        "tool_recovery_events",
        sa.column("id", sa.Uuid()),
        sa.column("payload", sa.JSON()),
        sa.column("previous_event_hash", sa.String(length=64)),
        sa.column("event_hash", sa.String(length=64)),
    )
    for row in legacy_openings:
        payload = dict(row["payload"] or {})
        payload.setdefault("idempotency_key", row["idempotency_key"])
        payload.setdefault(
            "episode", 1 if row["event_type"] == "case_opened" else row["episode"]
        )
        connection.execute(
            recovery_events.update().where(recovery_events.c.id == row["id"]).values(
                payload=payload
            )
        )

    # Rebuild every per-case chain because the legacy opening payloads were upgraded above.
    chain_rows = connection.execute(sa.text(
        "SELECT id, organization_id, case_id, event_type, actor_id, payload, occurred_at "
        "FROM tool_recovery_events ORDER BY case_id, occurred_at, id"
    )).mappings().all()
    previous_by_case: dict[str, str] = {}
    for row in chain_rows:
        case_key = str(row["case_id"])
        previous_hash = previous_by_case.get(case_key)
        digest = _event_hash(dict(row), dict(row["payload"] or {}), previous_hash)
        connection.execute(
            recovery_events.update().where(recovery_events.c.id == row["id"]).values(
                previous_event_hash=previous_hash,
                event_hash=digest,
            )
        )
        previous_by_case[case_key] = digest


def downgrade() -> None:
    op.drop_column("agent_tool_calls", "replay_policy_snapshot")
    op.drop_column("agent_tool_calls", "output_schema_snapshot")
    op.drop_column("tool_definitions", "replay_policy")
    op.drop_column("tool_definitions", "output_schema")

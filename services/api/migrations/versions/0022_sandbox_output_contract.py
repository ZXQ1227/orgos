"""Align Python Sandbox output schema with the actual execution envelope.

Revision ID: 0022_sandbox_output_contract
Revises: 0021_sandbox_invocations
"""
import sqlalchemy as sa
from alembic import op

revision = "0022_sandbox_output_contract"
down_revision = "0021_sandbox_invocations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE tool_definitions
            SET output_schema = CAST(
                '{
                  "type": "object",
                  "properties": {
                    "stdout": {"type": "string"},
                    "stderr": {"type": "string"},
                    "exit_code": {"type": "integer"},
                    "timed_out": {"type": "boolean"}
                  },
                  "required": ["stdout", "stderr", "exit_code", "timed_out"],
                  "additionalProperties": false
                }' AS JSON
            )
            WHERE code = 'python_sandbox'
            """
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE tool_definitions
            SET output_schema = CAST(
                '{
                  "type": "object",
                  "properties": {
                    "stdout": {"type": "string"},
                    "stderr": {"type": "string"},
                    "exit_code": {"type": "integer"}
                  },
                  "required": ["stdout", "stderr", "exit_code"],
                  "additionalProperties": false
                }' AS JSON
            )
            WHERE code = 'python_sandbox'
            """
        )
    )

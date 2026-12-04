"""Track Kafka retries and idempotent order-event consumption.

Revision ID: 0006_kafka_event_workers
Revises: 0005_transactional_outbox
Create Date: 2026-12-04
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_kafka_event_workers"
down_revision: Union[str, None] = "0005_transactional_outbox"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Ajouter la planification des reprises Outbox et la table de déduplication."""
    op.add_column(
        "outbox_events",
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.drop_index("ix_outbox_events_pending_created", table_name="outbox_events")
    op.create_index(
        "ix_outbox_events_pending_created",
        "outbox_events",
        ["published_at", "next_attempt_at", "created_at"],
    )

    op.create_table(
        "order_event_audit",
        sa.Column("event_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=120), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.Column("aggregate_type", sa.String(length=80), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column(
            "consumed_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("event_id"),
    )
    op.create_index(
        "ix_order_event_audit_aggregate",
        "order_event_audit",
        ["aggregate_type", "aggregate_id"],
    )
    op.create_index(
        "ix_order_event_audit_consumed",
        "order_event_audit",
        ["consumed_at"],
    )


def downgrade() -> None:
    """Supprimer la projection et la planification des nouvelles tentatives."""
    op.drop_index("ix_order_event_audit_consumed", table_name="order_event_audit")
    op.drop_index("ix_order_event_audit_aggregate", table_name="order_event_audit")
    op.drop_table("order_event_audit")
    op.drop_index("ix_outbox_events_pending_created", table_name="outbox_events")
    op.create_index(
        "ix_outbox_events_pending_created",
        "outbox_events",
        ["published_at", "created_at"],
    )
    op.drop_column("outbox_events", "next_attempt_at")

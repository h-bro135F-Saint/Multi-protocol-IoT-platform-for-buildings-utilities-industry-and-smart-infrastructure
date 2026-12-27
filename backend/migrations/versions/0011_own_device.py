"""A model of our own may be a prototype."""

from alembic import op

revision = "0011"
down_revision = "0010"


def upgrade() -> None:
    op.execute("""
        ALTER TABLE device_models DROP CONSTRAINT device_models_status_check;
        ALTER TABLE device_models ADD CHECK (status IN ('awaiting_datasheet','simulated','certified','generic','prototype'));
    """)

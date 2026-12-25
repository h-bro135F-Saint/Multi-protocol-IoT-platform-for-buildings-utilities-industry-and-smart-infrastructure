"""Index for the regular clean-up of quarantined messages."""

from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    op.execute("CREATE INDEX quarantined_messages_received_at ON quarantined_messages (received_at)")


def downgrade():
    op.execute("DROP INDEX quarantined_messages_received_at")

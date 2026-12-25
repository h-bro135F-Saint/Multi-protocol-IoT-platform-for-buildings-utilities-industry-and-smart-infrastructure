"""Replaced devices. What is known about a model now comes from adapters/support.yaml, so its note goes."""

from alembic import op

revision = "0008"
down_revision = "0007"


def upgrade():
    op.execute("""
        ALTER TABLE device_models DROP COLUMN note;
        CREATE TABLE device_replacements (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL,
          device_id uuid NOT NULL,
          old_external_id text NOT NULL,
          new_external_id text NOT NULL,
          reason text NOT NULL,
          replaced_by uuid NOT NULL REFERENCES users,
          replaced_at timestamptz NOT NULL DEFAULT now(),
          FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id)
        );
        CREATE INDEX ON device_replacements (device_id, replaced_at);
    """)


def downgrade():
    op.execute("""DROP TABLE device_replacements;
                  ALTER TABLE device_models ADD COLUMN note text NOT NULL DEFAULT ''""")

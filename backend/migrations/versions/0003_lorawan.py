"""LoRaWAN link diagnostics and the command queue."""

from alembic import op

revision = "0003"
down_revision = "0002"


def upgrade():
    op.execute("""
        ALTER TABLE devices ADD COLUMN control_enabled boolean NOT NULL DEFAULT false;

        CREATE TABLE lorawan_links (
          device_id uuid PRIMARY KEY REFERENCES devices ON DELETE CASCADE,
          joined_at timestamptz,
          dev_addr text,
          margin_db int,
          battery_pct double precision,
          external_power boolean,
          status_at timestamptz,
          problem_code text,
          problem text,
          problem_at timestamptz
        );

        CREATE TABLE device_commands (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL,
          device_id uuid NOT NULL,
          kind text NOT NULL,
          channel text NOT NULL DEFAULT '',
          metric text NOT NULL,
          value double precision NOT NULL,
          previous_value double precision,
          reason text NOT NULL,
          f_port int NOT NULL,
          payload bytea NOT NULL,
          requested_by uuid NOT NULL REFERENCES users,
          created_at timestamptz NOT NULL DEFAULT now(),
          expires_at timestamptz NOT NULL,
          queued_at timestamptz,
          sent_at timestamptz,
          finished_at timestamptz,
          status text NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending','sent','acknowledged','failed','expired')),
          error text,
          reported_value double precision,
          reported_at timestamptz,
          FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id)
        );
        CREATE INDEX ON device_commands (device_id, created_at DESC);
        -- Two different targets must never be on their way to the same output at once.
        CREATE UNIQUE INDEX one_open_command ON device_commands (device_id, kind, channel)
          WHERE status IN ('pending','sent');
    """)


def downgrade():
    op.execute("""DROP TABLE device_commands; DROP TABLE lorawan_links;
                  ALTER TABLE devices DROP COLUMN control_enabled""")

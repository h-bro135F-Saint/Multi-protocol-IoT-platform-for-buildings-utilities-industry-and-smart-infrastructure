"""MQTT devices with a login of their own, the equipment behind gateways and converters, and readings sent to a building system."""

from alembic import op

revision = "0006"
down_revision = "0005"


def upgrade():
    op.execute("""
        ALTER TABLE device_models DROP CONSTRAINT device_models_status_check;
        ALTER TABLE device_models ADD CHECK (status IN ('awaiting_datasheet','simulated','certified','generic'));

        CREATE TABLE mqtt_logins (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL,
          device_id uuid NOT NULL,
          username text NOT NULL UNIQUE,
          password_hash text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          revoked_at timestamptz,
          heard_at timestamptz,
          FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id) ON DELETE CASCADE
        );
        CREATE UNIQUE INDEX ON mqtt_logins (device_id) WHERE revoked_at IS NULL;

        -- Equipment that a gateway or converter reports for. `topic` is where its messages begin.
        CREATE TABLE mqtt_children (
          device_id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL,
          parent_id uuid NOT NULL,
          topic text NOT NULL,
          UNIQUE (parent_id, topic),
          FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id) ON DELETE CASCADE,
          FOREIGN KEY (tenant_id, parent_id) REFERENCES devices (tenant_id, id)
        );

        -- The newest message on each topic of a login, so that people can see what there is to map.
        CREATE TABLE mqtt_topics (
          device_id uuid NOT NULL REFERENCES devices ON DELETE CASCADE,
          topic text NOT NULL,
          payload text NOT NULL,
          seen_at timestamptz NOT NULL,
          PRIMARY KEY (device_id, topic)
        );

        -- Readings that a converter shows to a building system.
        CREATE TABLE shared_readings (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL,
          target_id uuid NOT NULL,
          source_id uuid NOT NULL,
          metric text NOT NULL,
          channel text NOT NULL DEFAULT '',
          topic text NOT NULL,
          sent_at timestamptz,
          sent jsonb,
          removed_at timestamptz,
          UNIQUE (target_id, topic),
          FOREIGN KEY (tenant_id, target_id) REFERENCES devices (tenant_id, id) ON DELETE CASCADE,
          FOREIGN KEY (tenant_id, source_id) REFERENCES devices (tenant_id, id)
        );
    """)


def downgrade():
    raise NotImplementedError("Restore a backup instead")

"""Site collectors, their Modbus connections, communication health and commissioning checks."""

from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    op.execute("""
        -- The id is the name in the collector's certificate and in its topics. A replaced one is never used again.
        CREATE TABLE collector_access (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL,
          gateway_device_id uuid NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          expires_at timestamptz,
          revoked_at timestamptz,
          status_at timestamptz,
          version text,
          revision text,
          oldest_waiting_at timestamptz,
          FOREIGN KEY (tenant_id, gateway_device_id) REFERENCES devices (tenant_id, id) ON DELETE CASCADE
        );
        CREATE UNIQUE INDEX one_access_per_gateway ON collector_access (gateway_device_id) WHERE revoked_at IS NULL;

        CREATE TABLE modbus_connections (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL,
          gateway_device_id uuid NOT NULL,
          name text NOT NULL,
          transport text NOT NULL CHECK (transport IN ('tcp','rtu_tcp','serial')),
          host text, port int,
          serial_port text, baud int, parity text CHECK (parity IN ('N','E','O')), stop_bits int,
          timeout_ms int NOT NULL,
          CHECK (CASE transport WHEN 'serial' THEN num_nonnulls(serial_port, baud, parity, stop_bits) = 4
                                ELSE num_nonnulls(host, port) = 2 END),
          UNIQUE (tenant_id, id),
          FOREIGN KEY (tenant_id, gateway_device_id) REFERENCES devices (tenant_id, id) ON DELETE CASCADE
        );

        CREATE TABLE modbus_devices (
          device_id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL,
          connection_id uuid NOT NULL,
          unit_id int NOT NULL CHECK (unit_id BETWEEN 1 AND 255),
          ok_at timestamptz,
          response_ms int,
          problem_code text,
          problem text,
          problem_at timestamptz,
          read_ok bigint NOT NULL DEFAULT 0,
          read_failed bigint NOT NULL DEFAULT 0,
          UNIQUE (connection_id, unit_id),
          FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id) ON DELETE CASCADE,
          FOREIGN KEY (tenant_id, connection_id) REFERENCES modbus_connections (tenant_id, id)
        );

        CREATE TABLE device_checks (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL,
          device_id uuid NOT NULL,
          requested_by uuid NOT NULL REFERENCES users,
          created_at timestamptz NOT NULL DEFAULT now(),
          sent_at timestamptz,
          finished_at timestamptz,
          status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','done','failed')),
          error text,
          detail text,
          blocks jsonb,
          readings jsonb,
          compared_by uuid REFERENCES users,
          compared_at timestamptz,
          note text,
          FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id)
        );
        CREATE INDEX ON device_checks (device_id, created_at DESC);
    """)


def downgrade():
    op.execute("DROP TABLE device_checks, modbus_devices, modbus_connections, collector_access")

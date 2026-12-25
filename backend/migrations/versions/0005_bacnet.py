"""BACnet networks beside Modbus lines, searches for controllers and points, and points that belong to an asset."""

from alembic import op

revision = "0005"
down_revision = "0004"


def upgrade():
    op.execute("""
        ALTER TABLE modbus_connections RENAME TO site_connections;
        ALTER TABLE site_connections ADD network cidr, ADD own_instance int, ADD bbmd text;
        ALTER TABLE site_connections DROP CONSTRAINT modbus_connections_transport_check;
        ALTER TABLE site_connections DROP CONSTRAINT modbus_connections_check;
        ALTER TABLE site_connections ADD CHECK (CASE transport
            WHEN 'serial' THEN num_nonnulls(serial_port, baud, parity, stop_bits) = 4
            WHEN 'bacnet_ip' THEN num_nonnulls(network, port, own_instance) = 3
            ELSE transport IN ('tcp','rtu_tcp') AND num_nonnulls(host, port) = 2 END);

        ALTER TABLE modbus_devices RENAME TO wired_devices;
        -- A Modbus unit number, or a BACnet device number.
        ALTER TABLE wired_devices RENAME unit_id TO address;
        ALTER TABLE wired_devices DROP CONSTRAINT modbus_devices_unit_id_check;
        ALTER TABLE wired_devices ADD CHECK (address BETWEEN 0 AND 4194302);

        ALTER TABLE device_points ADD "offset" double precision NOT NULL DEFAULT 0,
          ADD label text NOT NULL DEFAULT '', ADD tenant_id uuid, ADD asset_id uuid,
          ADD FOREIGN KEY (tenant_id, asset_id) REFERENCES assets (tenant_id, id);
        UPDATE device_points p SET tenant_id = d.tenant_id FROM devices d WHERE d.id = p.device_id;
        ALTER TABLE device_points ALTER tenant_id SET NOT NULL,
          ADD FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id) ON DELETE CASCADE,
          ADD UNIQUE (device_id, metric, channel);

        -- A search for controllers, or for the points of one controller when it names an instance.
        CREATE TABLE site_scans (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL,
          connection_id uuid NOT NULL,
          instance int,
          requested_by uuid NOT NULL REFERENCES users,
          created_at timestamptz NOT NULL DEFAULT now(),
          sent_at timestamptz,
          finished_at timestamptz,
          status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','done','failed')),
          error text,
          detail text,
          result jsonb,
          FOREIGN KEY (tenant_id, connection_id) REFERENCES site_connections (tenant_id, id) ON DELETE CASCADE
        );
        CREATE INDEX ON site_scans (connection_id, created_at DESC);
    """)


def downgrade():
    raise NotImplementedError("Restore a backup instead")

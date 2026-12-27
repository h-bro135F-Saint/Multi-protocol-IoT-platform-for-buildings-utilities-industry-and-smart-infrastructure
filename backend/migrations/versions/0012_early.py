"""Early warnings: what is usual for each reading, and what was found."""

from alembic import op

revision = "0012"
down_revision = "0011"


def upgrade() -> None:
    op.execute("""
        -- One row for each watched reading. The lists hold a value for each hour of a working day, then of a weekend day.
        CREATE TABLE early_usual (
          tenant_id uuid NOT NULL REFERENCES tenants,
          device_id uuid NOT NULL,
          metric text NOT NULL,
          channel text NOT NULL,
          learned_at timestamptz NOT NULL,
          middle double precision[],
          low double precision[],
          high double precision[],
          day double precision,
          flat double precision NOT NULL DEFAULT 1,
          PRIMARY KEY (device_id, metric, channel),
          FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id) ON DELETE CASCADE
        );
        CREATE TABLE early_findings (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL REFERENCES tenants,
          device_id uuid NOT NULL,
          metric text NOT NULL,
          channel text NOT NULL,
          kind text NOT NULL CHECK (kind IN ('unusual','trend','stuck')),
          rising boolean NOT NULL,
          whole_day boolean NOT NULL DEFAULT false,  -- seen in the average of 24 hours, not in single hours
          since timestamptz NOT NULL,
          found_at timestamptz NOT NULL,
          ended_at timestamptz,
          value double precision NOT NULL,
          usual double precision,
          limit_value double precision,
          per_day double precision,
          reaches_at timestamptz,
          soonest_at timestamptz,
          latest_at timestamptz,
          answer text CHECK (answer IN ('no_fault','normal_now')),
          answered_at timestamptz,
          answered_by uuid REFERENCES users,
          quiet_until timestamptz,
          work_order_id uuid,
          UNIQUE (tenant_id, id),
          FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id) ON DELETE CASCADE,
          FOREIGN KEY (tenant_id, work_order_id) REFERENCES work_orders (tenant_id, id)
        );
        CREATE UNIQUE INDEX ON early_findings (device_id, metric, channel, kind) WHERE ended_at IS NULL;
        CREATE INDEX ON early_findings (tenant_id, found_at DESC);
        -- Up to which hour each customer's readings have been looked at.
        CREATE TABLE early_checked (tenant_id uuid PRIMARY KEY REFERENCES tenants, hour timestamptz NOT NULL);
    """)
    mine = "current_setting('app.tenant')::uuid"
    for table in ("early_usual", "early_findings", "early_checked"):
        op.execute(f"""ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
                       CREATE POLICY one_customer ON {table} TO iot_api USING (tenant_id = {mine}) WITH CHECK (tenant_id = {mine});
                       GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO iot_api""")

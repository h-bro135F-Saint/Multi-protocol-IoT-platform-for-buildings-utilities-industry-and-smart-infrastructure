"""Reports, timed programmes, waste collection and planned maintenance."""

from alembic import op

revision = "0009"
down_revision = "0008"


# Good readings per hour. Reports read this instead of every single reading.
HOURLY = """
          SELECT time_bucket('1 hour', observed_at) AS hour, tenant_id, device_id, metric, channel,
            first(value, observed_at) AS first, last(value, observed_at) AS last, min(value) AS min, max(value) AS max,
            avg(value) AS avg, count(*) AS n, min(observed_at) AS first_at, max(observed_at) AS last_at
          FROM telemetry_readings WHERE quality = 'good' AND value IS NOT NULL
          GROUP BY 1, 2, 3, 4, 5"""


def hourly():
    """Some hosted databases have only the open-source part of TimescaleDB, which cannot keep the hours up to date by itself. There they
    are worked out each time, which is right but slow: enough for a demo. As the caller, so that a customer still sees only its own."""
    if op.get_bind().exec_driver_sql("SELECT current_setting('timescaledb.license')").scalar() == "apache":
        op.execute(f"CREATE VIEW telemetry_hourly WITH (security_invoker = true) AS {HOURLY}")
        return
    # No start: a reading that arrives weeks late still corrects its hour. Only changed hours are worked out again.
    op.execute(f"""
        CREATE MATERIALIZED VIEW telemetry_hourly WITH (timescaledb.continuous, timescaledb.materialized_only = false) AS {HOURLY} WITH NO DATA;
        SELECT add_continuous_aggregate_policy('telemetry_hourly', start_offset => NULL, end_offset => INTERVAL '2 hours',
                                               schedule_interval => INTERVAL '30 minutes')""")


def upgrade():
    op.execute("""
        ALTER TABLE sites ADD latitude double precision CHECK (latitude BETWEEN -90 AND 90),
                          ADD longitude double precision CHECK (longitude BETWEEN -180 AND 180),
                          ADD CHECK ((latitude IS NULL) = (longitude IS NULL));
        ALTER TABLE assets ADD latitude double precision CHECK (latitude BETWEEN -90 AND 90),
                           ADD longitude double precision CHECK (longitude BETWEEN -180 AND 180),
                           ADD CHECK ((latitude IS NULL) = (longitude IS NULL));
        -- A meter behind another meter would be counted twice in the site's total.
        ALTER TABLE devices ADD in_site_total boolean NOT NULL DEFAULT true;

    """)
    hourly()
    op.execute("""
        CREATE TABLE prices (
          tenant_id uuid NOT NULL,
          site_id uuid NOT NULL,
          utility text NOT NULL CHECK (utility IN ('electricity','water')),
          valid_from date NOT NULL,
          price numeric NOT NULL CHECK (price >= 0),
          -- Many tariffs charge more per unit above an amount per calendar month.
          step_above numeric CHECK (step_above > 0),
          step_price numeric CHECK (step_price >= 0),
          PRIMARY KEY (site_id, utility, valid_from),
          CHECK ((step_above IS NULL) = (step_price IS NULL)),
          FOREIGN KEY (tenant_id, site_id) REFERENCES sites (tenant_id, id)
        );
        CREATE TABLE air_limits (
          tenant_id uuid NOT NULL,
          site_id uuid NOT NULL,
          metric text NOT NULL,
          low double precision,
          high double precision,
          PRIMARY KEY (site_id, metric),
          FOREIGN KEY (tenant_id, site_id) REFERENCES sites (tenant_id, id)
        );
        CREATE TABLE report_schedules (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL,
          site_id uuid NOT NULL,
          kinds text[] NOT NULL CHECK (cardinality(kinds) > 0),
          period text NOT NULL CHECK (period IN ('day','week','month')),
          send_hour int NOT NULL CHECK (send_hour BETWEEN 0 AND 23),
          recipients uuid[] NOT NULL CHECK (cardinality(recipients) > 0),
          enabled boolean NOT NULL DEFAULT true,
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (tenant_id, id),
          FOREIGN KEY (tenant_id, site_id) REFERENCES sites (tenant_id, id)
        );
        CREATE TABLE report_mails (
          schedule_id uuid NOT NULL REFERENCES report_schedules ON DELETE CASCADE,
          user_id uuid NOT NULL REFERENCES users,
          period_start date NOT NULL,
          status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','failed')),
          attempts int NOT NULL DEFAULT 0,
          next_at timestamptz NOT NULL DEFAULT now(),
          error text,
          sent_at timestamptz,
          PRIMARY KEY (schedule_id, user_id, period_start)
        );
        CREATE INDEX ON report_mails (next_at) WHERE status = 'pending';

        -- Timed programmes: the same setting on a group of devices, by clock or by the sun.
        CREATE TABLE programmes (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL,
          site_id uuid NOT NULL,
          name_en text NOT NULL,
          name_ar text NOT NULL,
          kind text NOT NULL,
          steps jsonb NOT NULL,
          enabled boolean NOT NULL DEFAULT true,
          saved_by uuid NOT NULL REFERENCES users,
          told_due_at timestamptz,        -- the step whose failure was reported, so that it is reported once
          UNIQUE (tenant_id, id),
          FOREIGN KEY (tenant_id, site_id) REFERENCES sites (tenant_id, id)
        );
        CREATE TABLE programme_targets (
          tenant_id uuid NOT NULL,
          programme_id uuid NOT NULL,
          device_id uuid NOT NULL,
          channel text NOT NULL DEFAULT '',
          kind text NOT NULL,
          due_at timestamptz,             -- the step last dealt with
          attempts int NOT NULL DEFAULT 0,
          next_try_at timestamptz,        -- empty when there is nothing left to do for that step
          state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting','sent','done','failed')),
          problem text,
          command_id uuid REFERENCES device_commands ON DELETE SET NULL,
          -- One output follows one programme, or two would fight over it.
          PRIMARY KEY (device_id, channel, kind),
          FOREIGN KEY (tenant_id, programme_id) REFERENCES programmes (tenant_id, id) ON DELETE CASCADE,
          FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id) ON DELETE CASCADE
        );
        CREATE INDEX ON programme_targets (programme_id);
        ALTER TABLE device_commands ADD programme_id uuid REFERENCES programmes ON DELETE SET NULL;

        CREATE TABLE maintenance_plans (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL REFERENCES tenants,
          title_en text NOT NULL,
          title_ar text NOT NULL,
          asset_id uuid,
          device_id uuid,
          every int NOT NULL CHECK (every BETWEEN 1 AND 366),
          unit text NOT NULL CHECK (unit IN ('day','week','month')),
          first_due date NOT NULL,
          next_due date NOT NULL,
          lead_days int NOT NULL DEFAULT 0 CHECK (lead_days BETWEEN 0 AND 90),
          priority text NOT NULL CHECK (priority IN ('low','medium','high')),
          assignee_id uuid REFERENCES users,
          checklist jsonb NOT NULL DEFAULT '[]',
          photo_required boolean NOT NULL DEFAULT false,
          enabled boolean NOT NULL DEFAULT true,
          UNIQUE (tenant_id, id),
          CHECK (num_nonnulls(asset_id, device_id) = 1),
          FOREIGN KEY (tenant_id, asset_id) REFERENCES assets (tenant_id, id),
          FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id)
        );
        ALTER TABLE work_orders
          ADD plan_id uuid, ADD planned_for date, ADD site_id uuid,
          ADD FOREIGN KEY (tenant_id, plan_id) REFERENCES maintenance_plans (tenant_id, id) ON DELETE SET NULL (plan_id),
          ADD FOREIGN KEY (tenant_id, site_id) REFERENCES sites (tenant_id, id);
        CREATE UNIQUE INDEX one_open_planned_job ON work_orders (plan_id) WHERE plan_id IS NOT NULL AND status <> 'closed';
        ALTER TABLE work_order_checks ADD asset_id uuid REFERENCES assets;
    """)


def downgrade():
    op.execute("""
        ALTER TABLE work_order_checks DROP COLUMN asset_id;
        ALTER TABLE work_orders DROP COLUMN plan_id, DROP COLUMN planned_for, DROP COLUMN site_id;
        ALTER TABLE device_commands DROP COLUMN programme_id;
        DROP TABLE maintenance_plans, programme_targets, programmes, report_mails, report_schedules, air_limits, prices;
        DROP MATERIALIZED VIEW telemetry_hourly;
        ALTER TABLE devices DROP COLUMN in_site_total;
        ALTER TABLE assets DROP COLUMN latitude, DROP COLUMN longitude;
        ALTER TABLE sites DROP COLUMN latitude, DROP COLUMN longitude;
    """)

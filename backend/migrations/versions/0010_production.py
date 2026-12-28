"""Sign-in security, a second wall between customers, retired devices and system watching."""

from alembic import op

revision = "0010"
down_revision = "0009"

# Tables of one customer that name it only through another table.
THROUGH = {
    "rule_states": ("rules", "rule_id"),
    "lorawan_links": ("devices", "device_id"),
    "mqtt_topics": ("devices", "device_id"),
    "notification_deliveries": ("notifications", "notification_id"),
    "report_mails": ("report_schedules", "schedule_id"),
}
SHARED = ["device_families", "device_models", "device_profiles", "worker_heartbeat"]


def upgrade():
    op.execute("""
        ALTER TABLE users ADD password_set_at timestamptz DEFAULT now(),  -- empty until an invited person chose one
                          ADD totp_secret text,          -- encrypted
                          ADD totp_waiting text,         -- encrypted; becomes totp_secret once a code from it was right
                          ADD totp_step bigint;          -- the last code used, so that none works twice
        ALTER TABLE tenants ADD two_step_required boolean NOT NULL DEFAULT false;

        CREATE TABLE sessions (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL REFERENCES users (id),
          tenant_id uuid NOT NULL REFERENCES tenants (id),
          created_at timestamptz NOT NULL DEFAULT now(),
          expires_at timestamptz NOT NULL,
          ended_at timestamptz,
          ip text NOT NULL DEFAULT '',
          agent text NOT NULL DEFAULT ''
        );
        CREATE INDEX ON sessions (user_id) WHERE ended_at IS NULL;
        CREATE TABLE sign_in_failures (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          email_hash text NOT NULL,
          ip text NOT NULL,
          kind text NOT NULL CHECK (kind IN ('password','code','forgot')),
          at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ON sign_in_failures (email_hash, at);
        CREATE INDEX ON sign_in_failures (ip, at);
        CREATE TABLE recovery_codes (
          user_id uuid NOT NULL REFERENCES users (id),
          code_hash text NOT NULL,
          used_at timestamptz,
          PRIMARY KEY (user_id, code_hash)
        );
        -- Links that let someone choose a password. Only a fingerprint of each is kept.
        CREATE TABLE account_links (
          token_hash text PRIMARY KEY,
          user_id uuid NOT NULL REFERENCES users (id),
          kind text NOT NULL CHECK (kind IN ('invite','reset')),
          expires_at timestamptz NOT NULL,
          used_at timestamptz
        );
        CREATE TABLE account_mails (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          user_id uuid NOT NULL REFERENCES users (id),
          kind text NOT NULL CHECK (kind IN ('invite','reset','password_changed','two_step_on','two_step_off')),
          created_at timestamptz NOT NULL DEFAULT now(),
          status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','failed')),
          attempts int NOT NULL DEFAULT 0,
          next_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ON account_mails (next_at) WHERE status = 'pending';
        CREATE INDEX ON audit_events (tenant_id, id DESC);

        -- A device taken out of service keeps its history, and its identifier is free for a new start.
        ALTER TABLE devices ADD retired_at timestamptz, ADD retired_by uuid REFERENCES users (id), ADD retire_reason text,
                            DROP CONSTRAINT devices_external_id_key;
        CREATE UNIQUE INDEX devices_external_id_key ON devices (external_id) WHERE retired_at IS NULL;

        -- What is wrong with the platform itself. For the people who run it, not for customers.
        CREATE TABLE system_problems (
          name text PRIMARY KEY,
          detail text NOT NULL,
          since timestamptz NOT NULL DEFAULT now(),
          mailed_at timestamptz
        );
        CREATE TABLE backups (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          kind text NOT NULL CHECK (kind IN ('backup','restore_test')),
          finished_at timestamptz NOT NULL DEFAULT now(),
          ok boolean NOT NULL,
          bytes bigint,
          detail text NOT NULL DEFAULT ''
        );

        -- Requests of signed-in people run as this role. It sees one customer's rows, whatever a query asks for.
        DO $$ BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'iot_api') THEN CREATE ROLE iot_api NOLOGIN; END IF;
        END $$;
        -- On a hosted database our login is not a superuser, and may only act as this role once it is a member.
        DO $$ BEGIN
          IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN GRANT iot_api TO CURRENT_USER; END IF;
        END $$;
        GRANT USAGE ON SCHEMA public TO iot_api;
    """)
    conn = op.get_bind()
    own = [r[0] for r in conn.exec_driver_sql(
        """SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'tenant_id'
           WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r' AND c.relname <> 'sessions'""")]
    mine = "current_setting('app.tenant')::uuid"
    for table in own:
        op.execute(f"""ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
                       CREATE POLICY one_customer ON {table} TO iot_api USING (tenant_id = {mine}) WITH CHECK (tenant_id = {mine});
                       GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO iot_api""")
    for table, (parent, key) in THROUGH.items():
        # The parent's own policy decides.
        op.execute(f"""ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
                       CREATE POLICY one_customer ON {table} TO iot_api
                         USING (EXISTS (SELECT 1 FROM {parent} p WHERE p.id = {table}.{key}));
                       GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO iot_api""")
    op.execute(f"""
        GRANT SELECT ON {', '.join(SHARED)}, telemetry_hourly TO iot_api;
        ALTER TABLE tenants ENABLE ROW LEVEL SECURITY;
        CREATE POLICY one_customer ON tenants TO iot_api USING (id = {mine});
        GRANT SELECT, UPDATE (last_work_order) ON tenants TO iot_api;
        ALTER TABLE users ENABLE ROW LEVEL SECURITY;
        CREATE POLICY one_customer ON users TO iot_api
          USING (EXISTS (SELECT 1 FROM user_tenant_roles r WHERE r.user_id = users.id));
        GRANT SELECT (id, email, name, active) ON users TO iot_api;
        -- Who may do what is changed only by the account pages, and the audit log is only added to.
        REVOKE INSERT, UPDATE, DELETE ON user_tenant_roles FROM iot_api;
        REVOKE UPDATE, DELETE ON audit_events FROM iot_api;
    """)

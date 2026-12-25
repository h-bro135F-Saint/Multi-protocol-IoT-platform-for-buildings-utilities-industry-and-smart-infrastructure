CREATE EXTENSION IF NOT EXISTS timescaledb;

-- Customers and access -------------------------------------------------------
CREATE TABLE tenants (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  slug text NOT NULL UNIQUE,
  name_en text NOT NULL,
  name_ar text NOT NULL,
  last_work_order int NOT NULL DEFAULT 0
);
CREATE TABLE users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email text NOT NULL UNIQUE CHECK (email = lower(email)),
  name text NOT NULL,
  password_hash text NOT NULL,
  active boolean NOT NULL DEFAULT true
);
CREATE TABLE user_tenant_roles (
  user_id uuid NOT NULL REFERENCES users,
  tenant_id uuid NOT NULL REFERENCES tenants,
  role text NOT NULL CHECK (role IN ('admin','manager','operator','technician','viewer')),
  PRIMARY KEY (user_id, tenant_id)
);

-- Sites and assets. Composite keys stop a row pointing at another tenant's parent.
CREATE TABLE sites (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants,
  name_en text NOT NULL,
  name_ar text NOT NULL,
  timezone text NOT NULL DEFAULT 'Asia/Riyadh',
  UNIQUE (tenant_id, id)
);
CREATE TABLE assets (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  site_id uuid NOT NULL,
  parent_id uuid,
  asset_type text NOT NULL,
  name_en text NOT NULL,
  name_ar text NOT NULL,
  UNIQUE (tenant_id, id),
  UNIQUE (site_id, id),
  FOREIGN KEY (tenant_id, site_id) REFERENCES sites (tenant_id, id),
  FOREIGN KEY (site_id, parent_id) REFERENCES assets (site_id, id)
);

-- Device catalogue (shared by all tenants) -----------------------------------
CREATE TABLE device_families (
  key text PRIMARY KEY,
  position int NOT NULL,
  name_en text NOT NULL,
  name_ar text NOT NULL
);
CREATE TABLE device_models (
  key text PRIMARY KEY,
  family_key text NOT NULL REFERENCES device_families,
  position int NOT NULL,
  name_en text NOT NULL,
  name_ar text NOT NULL,
  listed_protocols text[] NOT NULL DEFAULT '{}',
  note text NOT NULL DEFAULT '',
  -- certified is only for a model tested against real hardware and its datasheet
  status text NOT NULL CHECK (status IN ('awaiting_datasheet','simulated','certified'))
);
CREATE TABLE device_profiles (
  model_key text NOT NULL REFERENCES device_models,
  version int NOT NULL,
  protocol text NOT NULL,
  definition jsonb NOT NULL,
  PRIMARY KEY (model_key, version)
);

-- Installed devices ----------------------------------------------------------
CREATE TABLE devices (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  site_id uuid NOT NULL,
  asset_id uuid,
  gateway_device_id uuid,
  external_id text NOT NULL UNIQUE,
  model_key text NOT NULL,
  profile_version int NOT NULL,
  name_en text NOT NULL,
  name_ar text NOT NULL,
  install jsonb NOT NULL DEFAULT '{}',
  expected_interval_s int NOT NULL CHECK (expected_interval_s > 0),
  last_seen_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, site_id) REFERENCES sites (tenant_id, id),
  FOREIGN KEY (site_id, asset_id) REFERENCES assets (site_id, id),
  FOREIGN KEY (tenant_id, gateway_device_id) REFERENCES devices (tenant_id, id),
  FOREIGN KEY (model_key, profile_version) REFERENCES device_profiles (model_key, version)
);
CREATE INDEX ON devices (tenant_id);
CREATE TABLE device_points (
  device_id uuid NOT NULL REFERENCES devices ON DELETE CASCADE,
  ref text NOT NULL,
  metric text NOT NULL,
  channel text NOT NULL DEFAULT '',
  scale double precision NOT NULL DEFAULT 1,
  PRIMARY KEY (device_id, ref)
);

-- Telemetry ------------------------------------------------------------------
CREATE TABLE raw_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id uuid NOT NULL,
  device_id uuid NOT NULL,
  event_id text NOT NULL,
  topic text NOT NULL,
  payload text NOT NULL,
  adapter_version text NOT NULL,
  observed_at timestamptz NOT NULL,
  received_at timestamptz NOT NULL,
  status text NOT NULL CHECK (status IN ('accepted','rejected')),
  error text,
  duplicate_count int NOT NULL DEFAULT 0,
  UNIQUE (device_id, event_id),
  FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id)
);
CREATE INDEX ON raw_events (device_id, received_at DESC);
-- Messages that cannot be tied to a registered device. Not visible to any tenant.
CREATE TABLE quarantined_messages (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  topic text NOT NULL,
  payload text NOT NULL,
  reason text NOT NULL,
  received_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE telemetry_readings (
  observed_at timestamptz NOT NULL,
  received_at timestamptz NOT NULL,
  tenant_id uuid NOT NULL,
  site_id uuid NOT NULL,
  asset_id uuid,
  device_id uuid NOT NULL,
  metric text NOT NULL,
  channel text NOT NULL DEFAULT '',
  value double precision,
  unit text NOT NULL,
  quality text NOT NULL CHECK (quality IN ('good','out_of_range','sensor_fault')),
  raw_event_id bigint NOT NULL
);
SELECT create_hypertable('telemetry_readings', by_range('observed_at', INTERVAL '7 days'));
CREATE INDEX ON telemetry_readings (tenant_id, device_id, metric, observed_at DESC);
CREATE INDEX ON telemetry_readings (asset_id, observed_at DESC);
CREATE TABLE latest_device_state (
  device_id uuid NOT NULL REFERENCES devices ON DELETE CASCADE,
  tenant_id uuid NOT NULL REFERENCES tenants,
  metric text NOT NULL,
  channel text NOT NULL DEFAULT '',
  value double precision,
  unit text NOT NULL,
  quality text NOT NULL,
  observed_at timestamptz NOT NULL,
  PRIMARY KEY (device_id, metric, channel)
);

-- Rules, alarms, work orders -------------------------------------------------
CREATE TABLE rules (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants,
  name_en text NOT NULL,
  name_ar text NOT NULL,
  kind text NOT NULL CHECK (kind IN ('threshold','offline')),
  asset_id uuid,
  device_id uuid,
  metric text,
  comparator text CHECK (comparator IN ('lt','gt')),
  threshold double precision,
  clear_threshold double precision,
  duration_s int NOT NULL DEFAULT 0 CHECK (duration_s >= 0),
  severity text NOT NULL CHECK (severity IN ('info','warning','critical')),
  create_work_order boolean NOT NULL DEFAULT true,
  enabled boolean NOT NULL DEFAULT true,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, asset_id) REFERENCES assets (tenant_id, id),
  FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id),
  CHECK (kind = 'offline' OR (metric IS NOT NULL AND comparator IS NOT NULL AND threshold IS NOT NULL
         AND clear_threshold IS NOT NULL AND (asset_id IS NOT NULL OR device_id IS NOT NULL))),
  CHECK (kind = 'offline' OR (comparator = 'lt' AND clear_threshold >= threshold)
         OR (comparator = 'gt' AND clear_threshold <= threshold))
);
CREATE TABLE rule_states (
  rule_id uuid NOT NULL REFERENCES rules ON DELETE CASCADE,
  device_id uuid NOT NULL REFERENCES devices ON DELETE CASCADE,
  channel text NOT NULL DEFAULT '',
  pending_since timestamptz,
  last_observed_at timestamptz NOT NULL,
  PRIMARY KEY (rule_id, device_id, channel)
);
CREATE TABLE work_orders (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants,
  number int NOT NULL,
  title_en text NOT NULL,
  title_ar text NOT NULL,
  asset_id uuid,
  device_id uuid,
  rule_id uuid,
  channel text NOT NULL DEFAULT '',
  priority text NOT NULL CHECK (priority IN ('low','medium','high')),
  status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','in_progress','on_hold','closed')),
  assignee_id uuid REFERENCES users,
  created_at timestamptz NOT NULL,
  closed_at timestamptz,
  UNIQUE (tenant_id, id),
  UNIQUE (tenant_id, number),
  FOREIGN KEY (tenant_id, asset_id) REFERENCES assets (tenant_id, id),
  FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id),
  FOREIGN KEY (tenant_id, rule_id) REFERENCES rules (tenant_id, id)
);
-- One unfinished job per incident source, enforced here and not only in code.
CREATE UNIQUE INDEX one_open_work_order ON work_orders (rule_id, device_id, channel)
  WHERE rule_id IS NOT NULL AND status <> 'closed';
CREATE TABLE work_order_notes (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id uuid NOT NULL,
  work_order_id uuid NOT NULL,
  author_id uuid REFERENCES users,
  kind text NOT NULL CHECK (kind IN ('note','status','assignment')),
  body text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (tenant_id, work_order_id) REFERENCES work_orders (tenant_id, id)
);
CREATE TABLE alarms (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL REFERENCES tenants,
  rule_id uuid NOT NULL,
  device_id uuid NOT NULL,
  asset_id uuid,
  channel text NOT NULL DEFAULT '',
  severity text NOT NULL,
  status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','acknowledged','cleared')),
  trigger_value double precision,
  opened_at timestamptz NOT NULL,
  cleared_at timestamptz,
  acknowledged_by uuid REFERENCES users,
  work_order_id uuid,
  UNIQUE (tenant_id, id),
  FOREIGN KEY (tenant_id, rule_id) REFERENCES rules (tenant_id, id),
  FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id),
  FOREIGN KEY (tenant_id, asset_id) REFERENCES assets (tenant_id, id),
  FOREIGN KEY (tenant_id, work_order_id) REFERENCES work_orders (tenant_id, id)
);
CREATE UNIQUE INDEX one_active_alarm ON alarms (rule_id, device_id, channel) WHERE status <> 'cleared';
CREATE INDEX ON alarms (tenant_id, opened_at DESC);
CREATE TABLE alarm_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id uuid NOT NULL,
  alarm_id uuid NOT NULL,
  event text NOT NULL CHECK (event IN ('opened','acknowledged','cleared')),
  actor_id uuid REFERENCES users,
  value double precision,
  at timestamptz NOT NULL,
  FOREIGN KEY (tenant_id, alarm_id) REFERENCES alarms (tenant_id, id)
);

-- Operations -----------------------------------------------------------------
CREATE TABLE audit_events (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  tenant_id uuid REFERENCES tenants,
  actor_id uuid REFERENCES users,
  action text NOT NULL,
  subject text NOT NULL DEFAULT '',
  detail jsonb NOT NULL DEFAULT '{}',
  at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON audit_events (tenant_id, at DESC);
CREATE TABLE worker_heartbeat (
  name text PRIMARY KEY,
  beat_at timestamptz NOT NULL,
  broker_connected boolean NOT NULL
);

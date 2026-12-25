"""Rule schedules and extra conditions, maintenance silences, the full work order lifecycle, and notifications."""

from alembic import op

revision = "0007"
down_revision = "0006"


def upgrade():
    op.execute("""
        -- Rules ------------------------------------------------------------------------------------------------
        ALTER TABLE rules
          ADD active_days int[],            -- ISO weekdays, 1 is Monday. Empty means every day
          ADD active_from time,             -- in the site's time zone. An end before the start runs past midnight
          ADD active_to time,
          ADD escalate_after_s int CHECK (escalate_after_s > 0),
          ADD assignee_id uuid REFERENCES users,
          ADD checklist jsonb NOT NULL DEFAULT '[]',
          ADD photo_required boolean NOT NULL DEFAULT false,
          ADD CHECK ((active_from IS NULL) = (active_to IS NULL));

        -- Further readings that must also be over their limit before the rule opens an alarm.
        CREATE TABLE rule_conditions (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL,
          rule_id uuid NOT NULL,
          position int NOT NULL,
          device_id uuid NOT NULL,
          metric text NOT NULL,
          comparator text NOT NULL CHECK (comparator IN ('lt','gt')),
          threshold double precision NOT NULL,
          clear_threshold double precision NOT NULL,
          UNIQUE (rule_id, position),
          FOREIGN KEY (tenant_id, rule_id) REFERENCES rules (tenant_id, id) ON DELETE CASCADE,
          FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id),
          CHECK ((comparator = 'lt' AND clear_threshold >= threshold) OR (comparator = 'gt' AND clear_threshold <= threshold))
        );

        -- Planned maintenance: no new alarms for a device, or for an asset and everything inside it.
        CREATE TABLE silences (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL REFERENCES tenants,
          asset_id uuid,
          device_id uuid,
          reason text NOT NULL,
          created_by uuid NOT NULL REFERENCES users,
          created_at timestamptz NOT NULL DEFAULT now(),
          until timestamptz NOT NULL,
          ended_by uuid REFERENCES users,
          UNIQUE (tenant_id, id),
          CHECK (num_nonnulls(asset_id, device_id) = 1),
          FOREIGN KEY (tenant_id, asset_id) REFERENCES assets (tenant_id, id),
          FOREIGN KEY (tenant_id, device_id) REFERENCES devices (tenant_id, id)
        );
        CREATE INDEX ON silences (tenant_id, until);

        -- Alarms -----------------------------------------------------------------------------------------------
        ALTER TABLE alarms ADD escalate_at timestamptz, ADD escalated_at timestamptz, ADD snoozed_until timestamptz;
        ALTER TABLE alarm_events DROP CONSTRAINT alarm_events_event_check;
        ALTER TABLE alarm_events ADD CHECK (event IN ('opened','acknowledged','cleared','escalated','snoozed'));
        CREATE INDEX ON alarm_events (alarm_id);

        -- Work orders ------------------------------------------------------------------------------------------
        CREATE TABLE job_targets (
          tenant_id uuid NOT NULL REFERENCES tenants,
          priority text NOT NULL CHECK (priority IN ('low','medium','high')),
          respond_s int NOT NULL CHECK (respond_s > 0),
          resolve_s int NOT NULL CHECK (resolve_s >= respond_s),
          PRIMARY KEY (tenant_id, priority)
        );
        ALTER TABLE work_orders DROP CONSTRAINT work_orders_status_check;
        ALTER TABLE work_orders
          ADD CHECK (status IN ('open','accepted','in_progress','on_hold','closed')),
          ADD created_by uuid REFERENCES users,
          ADD photo_required boolean NOT NULL DEFAULT false,
          ADD respond_by timestamptz,
          ADD resolve_by timestamptz,
          ADD accepted_at timestamptz,
          ADD arrived_at timestamptz,
          ADD arrival_scanned boolean NOT NULL DEFAULT false,
          ADD held_since timestamptz,
          ADD respond_late boolean NOT NULL DEFAULT false,
          ADD resolve_late boolean NOT NULL DEFAULT false,
          ADD signed_by text;
        CREATE INDEX ON work_orders (tenant_id, assignee_id) WHERE status <> 'closed';

        CREATE TABLE work_order_checks (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL,
          work_order_id uuid NOT NULL,
          position int NOT NULL,
          text_en text NOT NULL,
          text_ar text NOT NULL,
          done_at timestamptz,
          done_by uuid REFERENCES users,
          UNIQUE (work_order_id, position),
          FOREIGN KEY (tenant_id, work_order_id) REFERENCES work_orders (tenant_id, id)
        );

        -- The picture is kept with its record, so that one backup holds the whole evidence.
        CREATE TABLE work_order_attachments (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL,
          work_order_id uuid NOT NULL,
          kind text NOT NULL CHECK (kind IN ('photo','signature')),
          content_type text NOT NULL,
          size int NOT NULL,
          sha256 text NOT NULL,
          data bytea NOT NULL,
          created_by uuid NOT NULL REFERENCES users,
          taken_at timestamptz NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          UNIQUE (tenant_id, id),
          FOREIGN KEY (tenant_id, work_order_id) REFERENCES work_orders (tenant_id, id)
        );
        ALTER TABLE work_order_attachments ALTER data SET STORAGE EXTERNAL;
        CREATE INDEX ON work_order_attachments (work_order_id);

        ALTER TABLE work_order_notes DROP CONSTRAINT work_order_notes_kind_check;
        ALTER TABLE work_order_notes
          ADD CHECK (kind IN ('note','status','assignment','rejection','check','uncheck','photo','signature','late')),
          ADD done_at timestamptz;          -- when it happened, if a phone without signal sent it later
        UPDATE work_order_notes SET done_at = created_at;
        ALTER TABLE work_order_notes ALTER done_at SET DEFAULT now(), ALTER done_at SET NOT NULL;
        CREATE INDEX ON work_order_notes (work_order_id);

        -- What phones have already sent, so that a repeated action is done once.
        CREATE TABLE work_order_actions (
          id uuid PRIMARY KEY,
          tenant_id uuid NOT NULL,
          work_order_id uuid NOT NULL,
          user_id uuid NOT NULL REFERENCES users,
          at timestamptz NOT NULL DEFAULT now(),
          FOREIGN KEY (tenant_id, work_order_id) REFERENCES work_orders (tenant_id, id)
        );

        -- Notifications ----------------------------------------------------------------------------------------
        CREATE TABLE notifications (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id uuid NOT NULL REFERENCES tenants,
          user_id uuid NOT NULL REFERENCES users,
          kind text NOT NULL,
          severity text NOT NULL CHECK (severity IN ('info','warning','critical')),
          subject_en text NOT NULL,
          subject_ar text NOT NULL,
          alarm_id uuid,
          work_order_id uuid,
          created_at timestamptz NOT NULL DEFAULT now(),
          read_at timestamptz,
          FOREIGN KEY (tenant_id, alarm_id) REFERENCES alarms (tenant_id, id),
          FOREIGN KEY (tenant_id, work_order_id) REFERENCES work_orders (tenant_id, id)
        );
        CREATE INDEX ON notifications (tenant_id, user_id, created_at DESC);
        CREATE TABLE notification_deliveries (
          notification_id uuid NOT NULL REFERENCES notifications ON DELETE CASCADE,
          channel text NOT NULL CHECK (channel IN ('email','push')),
          status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','failed')),
          attempts int NOT NULL DEFAULT 0,
          next_at timestamptz NOT NULL DEFAULT now(),
          error text,
          sent_at timestamptz,
          PRIMARY KEY (notification_id, channel)
        );
        CREATE INDEX ON notification_deliveries (next_at) WHERE status = 'pending';
        CREATE TABLE notification_preferences (
          user_id uuid NOT NULL,
          tenant_id uuid NOT NULL,
          email boolean NOT NULL DEFAULT true,
          push boolean NOT NULL DEFAULT true,
          min_severity text NOT NULL DEFAULT 'warning' CHECK (min_severity IN ('info','warning','critical')),
          lang text NOT NULL DEFAULT 'en' CHECK (lang IN ('en','ar')),
          PRIMARY KEY (user_id, tenant_id),
          FOREIGN KEY (user_id, tenant_id) REFERENCES user_tenant_roles (user_id, tenant_id) ON DELETE CASCADE
        );
        CREATE TABLE push_subscriptions (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          user_id uuid NOT NULL,
          tenant_id uuid NOT NULL,
          endpoint text NOT NULL UNIQUE,
          p256dh text NOT NULL,
          auth text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now(),
          FOREIGN KEY (user_id, tenant_id) REFERENCES user_tenant_roles (user_id, tenant_id) ON DELETE CASCADE
        );
        CREATE INDEX ON push_subscriptions (user_id, tenant_id);
    """)

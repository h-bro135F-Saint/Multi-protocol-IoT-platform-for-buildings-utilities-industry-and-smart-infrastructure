import type { Point } from "./bacnet";

export type Quality = "good" | "out_of_range" | "sensor_fault";
export type Latest = { metric: string; channel: string; value: number | null; unit: string; quality: Quality; observed_at: string };
export type Named<K extends string> = { [P in `${K}_en` | `${K}_ar`]: string };
export type Device = Named<"name"> & Named<"model"> & Named<"site"> & {
  id: string; external_id: string; family_key: string; model_status: ModelStatus; protocol: string; headline: string[];
  asset_en: string | null; asset_ar: string | null; gateway_device_id: string | null; asset_id: string | null;
  timezone: string; online: boolean; last_seen_at: string | null; expected_interval_s: number; profile_version: number;
  latest: Latest[]; site_id: string; model_key: string; capabilities: string[]; joins: boolean; control_enabled: boolean; commands: CommandSpec[]; link: Link | null; wire: Wire | null; mappable: boolean; points: Point[]; collects: boolean; carries: boolean; receives: boolean; connects: boolean; topic: string | null; decoder: string; install: Record<string, number>;
  retired_at: string | null; retire_reason: string | null;
  earlier_units: { external_id: string; until: string; reason: string }[];
};
/** What the LoRaWAN network server knows about a device. */
export type Link = {
  joined_at: string | null; dev_addr: string | null; margin_db: number | null; battery_pct: number | null; external_power: boolean | null;
  status_at: string | null; problem_code: string | null; problem: string | null; problem_at: string | null;
};
/** How a site collector reaches a Modbus or BACnet device, and whether it answers. */
export type Wire = {
  connection_id: string; connection: string; transport: Transport; address: number; ok_at: string | null; response_ms: number | null;
  problem_code: string | null; problem: string | null; problem_at: string | null; read_ok: number; read_failed: number;
};
export type Transport = "tcp" | "rtu_tcp" | "serial" | "bacnet_ip";
export type Connection = {
  id: string; gateway_device_id: string; name: string; transport: Transport; host: string | null; port: number | null; serial_port: string | null;
  baud: number | null; parity: "N" | "E" | "O" | null; stop_bits: number | null; timeout_ms: number; devices?: number;
  network: string | null; own_instance: number | null; bbmd: string | null;
};
export type Collector = {
  access: { created_at: string; expires_at: string | null; status_at: string | null; version: string | null; oldest_waiting_at: string | null; settings_applied: boolean } | null;
  connections: Connection[];
};
export type Check = {
  id: string; created_at: string; finished_at: string | null; status: "pending" | "done" | "failed"; error: string | null; detail: string | null;
  blocks: ({ function: number; start: number; registers: number[] } | { ref: string; value: number; fault: boolean })[] | null;
  readings: { name: string; channel: string; value: number | null; unit: string; quality: Quality; displayed?: number }[] | null;
  note: string | null; compared_at: string | null; compared_by: string | null; requested_by: string;
};
export type CommandSpec = { kind: string; metric: string; channels: string[] | null; options: number[] | null; min: number | null; max: number | null; step: number | null };
export type Command = {
  id: string; kind: string; channel: string; metric: string; value: number; previous_value: number | null; reason: string; requested_by: string;
  status: "pending" | "sent" | "acknowledged" | "failed" | "expired"; error: "too_large" | "not_confirmed" | "no_answer" | null;
  created_at: string; queued_at: string | null; sent_at: string | null; finished_at: string | null; reported_value: number | null; reported_at: string | null;
};
export type Site = Named<"name"> & { id: string; timezone: string };
export type Asset = Named<"name"> & { id: string; site_id: string; parent_id: string | null; asset_type: string; latitude: number | null; longitude: number | null };
export type Family = Named<"name"> & { key: string };
export type ModelStatus = "awaiting_datasheet" | "simulated" | "certified" | "generic" | "prototype";
export type Model = Named<"name"> & { key: string; family_key: string; listed_protocols: string[]; status: ModelStatus; profile_version: number | null; protocol: string | null; needs_join_key: boolean | null; free_format: boolean | null; carries: boolean; install_fields: { required: string[]; optional: string[] } };
export type Bilingual = { en: string; ar: string };
export type ModelDetail = Model & {
  page?: string; missing?: Bilingual[]; questions?: Bilingual[]; checks?: Record<string, "done" | "simulated" | "blocked" | "not_needed">;
  measures?: string[]; mapped?: boolean; commands?: CommandSpec[]; guide?: Record<"install" | "check" | "diagnose" | "replace", Bilingual[]>;
};
export type MetricSpec = { unit: string; kind: "gauge" | "counter" | "state"; en: string; ar: string; states?: Record<string, { en: string; ar: string }> };
export type Overview = {
  devices: { total: number; online: number }; alarms: { open: number; critical: number };
  work_orders: { open: number; unassigned: number };
  messages_24h: { accepted: number; rejected: number; duplicates: number }; ingestion_running: boolean;
};
export type Alarm = Named<"rule"> & Named<"device"> & {
  id: string; device_id: string; asset_en: string | null; asset_ar: string | null; severity: "info" | "warning" | "critical";
  status: "active" | "acknowledged" | "cleared"; metric: string | null; trigger_value: number | null; opened_at: string;
  cleared_at: string | null; timezone: string; work_order_number: number | null; work_order_id: string | null; channel: string;
  escalated_at: string | null; snoozed_until: string | null;
  events: { event: "opened" | "acknowledged" | "cleared" | "escalated" | "snoozed"; at: string; actor: string | null }[];
};
export type JobStatus = "open" | "accepted" | "in_progress" | "on_hold" | "closed";
export type Priority = "low" | "medium" | "high";
export type JobNote = {
  id: number | string; kind: "note" | "status" | "assignment" | "rejection" | "check" | "uncheck" | "photo" | "signature" | "late";
  body: string; author: string | null; done_at: string; created_at: string;
};
export type WorkOrder = Named<"title"> & {
  id: string; number: number; status: JobStatus; priority: Priority; assignee: string | null; assignee_id: string | null;
  asset_id: string | null; asset_en: string | null; asset_ar: string | null; device_id: string | null; device_en: string | null; device_ar: string | null;
  site_en: string | null; site_ar: string | null; timezone: string; created_at: string; created_by_name: string | null;
  closed_at: string | null; accepted_at: string | null; arrived_at: string | null; arrival_scanned: boolean; held_since: string | null;
  respond_by: string | null; resolve_by: string | null; respond_late: boolean; resolve_late: boolean; photo_required: boolean; signed_by: string | null;
  alarms: { opened_at: string; cleared_at: string | null }[];
  checks: { id: string; text_en: string; text_ar: string; done: boolean; latitude?: number | null; longitude?: number | null }[];
  attachments: { id: string; kind: "photo" | "signature"; taken_at: string; blob?: Blob }[];
  notes: JobNote[];
};
export type Condition = { device_id: string; metric: string; comparator: "lt" | "gt"; threshold: number; clear_threshold: number };
export type Silence = {
  id: string; reason: string; until: string; created_by_name: string; timezone: string; device_en: string | null; device_ar: string | null;
  asset_en: string | null; asset_ar: string | null;
};
export type NoticeKind = "alarm_opened" | "alarm_escalated" | "alarm_reminder" | "job_assigned" | "job_rejected" | "job_reopened" | "job_respond_late" | "job_resolve_late" | "programme_failed" | "early_warning" | "test";
export type Notice = Named<"subject"> & {
  id: string; kind: NoticeKind; severity: Alarm["severity"]; alarm_id: string | null; device_id: string | null; work_order_id: string | null;
  created_at: string; read_at: string | null; timezone: string | null;
  deliveries: { channel: "email" | "push"; status: "pending" | "sent" | "failed"; error: string | null }[];
};
export type EarlyWarning = Named<"device"> & Named<"asset"> & {
  id: string; device_id: string; asset_id: string | null; metric: string; channel: string; kind: "unusual" | "trend" | "stuck"; rising: boolean; whole_day: boolean; timezone: string;
  since: string; found_at: string; ended_at: string | null; value: number; usual: number | null;
  limit_value: number | null; per_day: number | null; reaches_at: string | null; soonest_at: string | null; latest_at: string | null;
  answer: "no_fault" | "normal_now" | null; answered_name: string | null; work_order_id: string | null; job_number: number | null;
};
export type EarlyWarnings = { items: EarlyWarning[]; watched: number; ready: number };
export type EarlyChart = { step: "hour" | "day"; points: { at: string; value: number | null; low: number | null; high: number | null; ahead: number | null }[] };
export type Preferences = { email: boolean; push: boolean; min_severity: Alarm["severity"]; lang: "en" | "ar" | null; email_works?: boolean; push_key?: string | null };
export type Rule = Named<"name"> & { id: string; kind: "threshold" | "offline"; severity: Alarm["severity"]; duration_s: number; clear_threshold: number | null; create_work_order: boolean; metric: string | null; comparator: "lt" | "gt" | null; threshold: number | null; asset_id: string | null; device_id: string | null; enabled: boolean;
  also: Condition[]; active_days: number[] | null; active_from: string | null; active_to: string | null; escalate_after_s: number | null; assignee_id: string | null; checklist: { en: string; ar: string }[]; photo_required: boolean };
export type Me = Named<"tenant"> & { id: string; name: string; email: string; two_step: boolean; two_step_needed: boolean; role: "admin" | "manager" | "operator" | "technician" | "viewer" };
export type RawEvent = { id: number; topic: string; payload: string; received_at: string; status: "accepted" | "rejected"; error: string | null; duplicate_count: number };
export type History = { bucket_s: number; start: string; end: string; series: { channel: string; points: { at: string; avg: number | null; min: number | null; max: number | null }[] }[] };

export type Login = { username: string; created_at?: string; heard_at?: string | null; host: string; port: number; send_to: string; listen_to: string };
export type MqttState = {
  login: Login | null;
  behind: { topic: string; device_id: string | null; seen_at: string | null; address?: string; vendor?: string; model?: string; description?: string }[];
};
export type Shared = { id: string; source_id: string; metric: string; channel: string; topic: string; sent_at: string | null; sent: { value: number | null; unit: string; state: "good" | "bad"; time: string | null } | null };

export type ReportKind = "energy" | "water" | "air" | "hvac" | "lighting" | "waste" | "operations";
export type Period = "day" | "week" | "month";
/** What a figure is called and how it is written. The unit is a real one, or text, date, time, share, change or yes. */
export type Figure = Bilingual & { key: string; unit: string; digits: number };
export type Report = Named<"title"> & Named<"site"> & {
  kind: ReportKind; period: Period; first: string; last: string; over: boolean; previous: string; next: string | null; timezone: string;
  summary: (Figure & { value: number })[];
  charts: (Named<"label"> & { unit: string; bars: boolean; limit: number | null; points: { at: string; value: number | null }[] })[];
  tables: (Bilingual & { key: string; columns: Figure[]; rows: Record<string, string | number | boolean | null>[] })[];
  notes: Bilingual[];
};
export type Utility = "electricity" | "water";
export type ReportSettings = {
  latitude: number | null; longitude: number | null;
  prices: { utility: Utility; valid_from: string; price: number; step_above: number | null; step_price: number | null }[];
  limits: (Bilingual & { metric: string; unit: string; low: number | null; high: number | null; over_h: number; own: boolean })[];
  meters: (Named<"name"> & { id: string; place_en: string | null; place_ar: string | null; in_site_total: boolean })[];
};
export type Schedule = Named<"site"> & {
  id: string; site_id: string; kinds: ReportKind[]; period: Period; send_hour: number; recipients: string[]; enabled: boolean; timezone: string;
  last: { at: string | null; failed: number } | null;
};
export type TimedStep = { days: number[]; at: string | null; sun: "sunrise" | "sunset" | null; offset_min: number; value: number };
export type Programme = Named<"name"> & {
  id: string; site_id: string; kind: string; steps: TimedStep[]; enabled: boolean; timezone: string; placed: boolean; saved_by_name: string;
  current: { at: string; value: number } | null; following: { at: string; value: number } | null;
  targets: (Named<"name"> & { device_id: string; channel: string; state: "waiting" | "sent" | "done" | "failed"; problem: string | null; control_enabled: boolean })[];
};
export type Plan = Named<"title"> & {
  id: string; asset_id: string | null; device_id: string | null; asset_en: string | null; asset_ar: string | null; device_en: string | null; device_ar: string | null;
  every: number; unit: Period; first_due: string; next_due: string; lead_days: number; priority: Priority; assignee_id: string | null; assignee: string | null;
  checklist: Bilingual[]; photo_required: boolean; enabled: boolean; timezone: string;
  open_job: { id: string; number: number; planned_for: string } | null; last_done_at: string | null;
};
export type Bin = Named<"name"> & {
  asset_id: string; device_id: string; latitude: number | null; longitude: number | null; fill: number | null; seen_at: string | null; fresh: boolean;
  weight: number | null; full_at: string | null; emptied_at: string | null; job: { id: string; number: number } | null;
};
export type Collection = {
  bins: Bin[]; vehicles: (Named<"name"> & { id: string; latitude: number; longitude: number; observed_at: string })[];
  site: { latitude: number | null; longitude: number | null; timezone: string };
};
export type Route = { asset_ids: string[]; without_place: string[]; start: [number, number] | null; kilometres: number };

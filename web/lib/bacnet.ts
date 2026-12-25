import type { Check, Connection, Device, MetricSpec } from "./types";

/** Units that controllers report, as BACnet names them: the platform's unit, factor and offset. */
const UNITS: Record<string, [unit: string, scale: number, offset: number][]> = {
  "degrees-celsius": [["°C", 1, 0]], "degrees-fahrenheit": [["°C", 5 / 9, -160 / 9]], kelvin: [["°C", 1, -273.15]],
  percent: [["%", 1, 0]], "percent-relative-humidity": [["%", 1, 0]],
  pascals: [["Pa", 1, 0]], hectopascals: [["Pa", 100, 0]], kilopascals: [["Pa", 1000, 0]], bars: [["Pa", 100000, 0]],
  "inches-of-water": [["Pa", 249.089, 0]], "pounds-force-per-square-inch": [["Pa", 6894.757, 0]],
  "cubic-meters-per-hour": [["m³/h", 1, 0]], "cubic-meters-per-second": [["m³/h", 3600, 0]], "liters-per-second": [["m³/h", 3.6, 0]],
  "liters-per-minute": [["m³/h", 0.06, 0]], "cubic-feet-per-minute": [["m³/h", 1.699011, 0]], "us-gallons-per-minute": [["m³/h", 0.2271247, 0]],
  "cubic-meters": [["m³", 1, 0]], liters: [["m³", 0.001, 0]], meters: [["m", 1, 0]], centimeters: [["m", 0.01, 0]], millimeters: [["m", 0.001, 0]],
  "parts-per-million": [["ppm", 1, 0]], "parts-per-billion": [["ppb", 1, 0]], luxes: [["lx", 1, 0]], hertz: [["Hz", 1, 0]],
  watts: [["W", 1, 0], ["kW", 0.001, 0]], kilowatts: [["kW", 1, 0], ["W", 1000, 0]], "kilowatt-hours": [["kWh", 1, 0]], "watt-hours": [["kWh", 0.001, 0]],
  amperes: [["A", 1, 0]], milliamperes: [["A", 0.001, 0]], volts: [["V", 1, 0]], millivolts: [["V", 0.001, 0]], hours: [["h", 1, 0]], seconds: [["s", 1, 0], ["h", 1 / 3600, 0]],
  "micrograms-per-cubic-meter": [["µg/m³", 1, 0]],
};

/** How to get from the controller's unit to the measurement's, or undefined when a person has to say. */
export function conversion(from: string, spec: MetricSpec | undefined): { scale: number; offset: number } | undefined {
  if (!spec) return undefined;
  if (from === spec.unit) return { scale: 1, offset: 0 };
  if (spec.unit === "" && ["", "no-units"].includes(from)) return { scale: 1, offset: 0 };
  const match = UNITS[from]?.find(([unit]) => unit === spec.unit);
  return match && { scale: match[1], offset: match[2] };
}

export type Point = { ref: string; label: string; metric: string; channel: string; scale: number; offset: number; asset_id: string | null };
export type FoundPoint = { ref: string; name: string; description: string; unit: string; value: number | null; fault: boolean; suggest?: string | null };
export type FoundDevice = { instance: number; address: string; name?: string; vendor?: string; model?: string; firmware?: string; error?: string };
export type Scan<R> = { id: string; created_at: string; finished_at: string | null; status: Check["status"]; error: string | null; detail: string | null; result: R | null };

export const isNetwork = (c: Pick<Connection, "transport">) => c.transport === "bacnet_ip";
export const onNetwork = (devices: Device[], connection: string, instance: number) =>
  devices.find((d) => d.wire?.connection_id === connection && d.wire.address === instance);

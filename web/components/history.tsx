"use client";

import { useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Pending } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { Device, History, MetricSpec, Rule } from "@/lib/types";

const RANGES = ["1", "24", "168"] as const;
const TICK_MS = { "1": 600_000, "24": 4 * 3600_000, "168": 86_400_000 };
const COLOURS = ["var(--series-1)", "var(--series-2)"];

/** A reading with no neighbour has no line to sit on, so it needs a dot to be seen at all. */
const lonePoint = (data: Record<string, number | null>[], key: string, colour: string) =>
  function Dot({ cx, cy, index = 0 }: { cx?: number; cy?: number; index?: number }) {
    const alone = data[index]?.[key] != null && data[index - 1]?.[key] == null && data[index + 1]?.[key] == null;
    return alone ? <circle cx={cx} cy={cy} r={3} fill={colour} /> : <g />;
  };

export function HistoryPanel({ device, metrics, rules }: { device: Device; metrics: Record<string, MetricSpec>; rules: Rule[] }) {
  const { t, lang, number, time, day, reading } = useI18n();
  const names = [...new Set(device.latest.map((l) => l.metric))];
  const [chosen, setMetric] = useState<string>();
  // Worked out on every render: a new device has no readings when its page first opens.
  const metric = chosen ?? device.headline.find((h) => names.includes(h)) ?? names[0];
  const [hours, setHours] = useState<(typeof RANGES)[number]>("1");
  const [table, setTable] = useState(false);
  const history = useApi<History>(metric ? `telemetry/query?device_id=${device.id}&metric=${metric}&hours=${hours}` : null, hours === "1" ? ["telemetry"] : []);

  if (!metric) return null;
  const spec = metrics[metric];
  const series = history.data?.series ?? [];
  const rows = new Map<number, Record<string, number | null>>();
  series.forEach((s) => s.points.forEach((p) => {
    const at = Date.parse(p.at);
    rows.set(at, { ...rows.get(at), at, [`avg${s.channel}`]: p.avg, [`min${s.channel}`]: p.min, [`max${s.channel}`]: p.max });
  }));
  const data = [...rows.values()].sort((a, b) => a.at! - b.at!);
  const ticks: number[] = [];
  if (data.length) for (let at = Math.ceil(data[0].at! / TICK_MS[hours]) * TICK_MS[hours]; at <= data.at(-1)!.at!; at += TICK_MS[hours]) ticks.push(at);
  const empty = !series.some((s) => s.points.some((p) => p.avg !== null));
  const stamp = hours === "168" ? day : (iso: string, zone: string) => time(iso, zone, "short");
  const limits = rules.filter((r) => r.enabled && r.metric === metric && (r.device_id === device.id || (r.asset_id && r.asset_id === device.asset_id)));
  const limitName = (r: Rule) => `${r.comparator === "lt" ? t.alarmBelow : t.alarmAbove} ${reading(undefined, { value: r.threshold, unit: spec.unit })}`;
  const show = (v: number | null | undefined) => (v == null ? "" : reading(undefined, { value: v, unit: spec.unit }));

  return (
    <section className="panel">
      <div className="row between">
        <h2>{t.history}</h2>
        <div className="row">
          <select aria-label={t.reading} value={metric} onChange={(e) => setMetric(e.target.value)}>
            {names.map((n) => <option key={n} value={n}>{metrics[n]?.[lang] ?? n}</option>)}
          </select>
          {RANGES.map((r) => <button key={r} aria-pressed={r === hours} onClick={() => setHours(r)}>{t.range[r]}</button>)}
          <button className="plain" onClick={() => setTable(!table)}>{table ? t.showChart : t.showTable}</button>
        </div>
      </div>
      {series.length > 1 && (
        <p className="row small">{series.map((s, i) => <span key={s.channel}><span className="key" style={{ borderColor: COLOURS[i % 2] }} />{t.channel(s.channel)}</span>)}</p>
      )}
      {!history.data ? <Pending error={history.error} /> : empty ? <p className="soft">{t.noHistory}</p> : table ? (
        <div className="scroll" style={{ maxHeight: "19rem" }}><table className="num">
          <thead><tr><th>{t.time}</th>{series.flatMap((s) => [t.average, t.lowest, t.highest].map((h) => <th key={s.channel + h}>{h}{s.channel && `${t.comma}${t.channel(s.channel)}`}</th>))}</tr></thead>
          <tbody>{data.filter((r) => series.some((s) => r[`avg${s.channel}`] != null)).reverse().map((r) => (
            <tr key={r.at}><td><bdi>{day(new Date(r.at!).toISOString(), device.timezone)}</bdi></td>
              {series.flatMap((s) => ["avg", "min", "max"].map((k) => <td key={k + s.channel}><bdi>{show(r[k + s.channel])}</bdi></td>))}</tr>
          ))}</tbody>
        </table></div>
      ) : (
        <div className="chart">
          <ResponsiveContainer>
            <LineChart data={data} margin={{ top: 12, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} stroke="var(--line)" />
              <XAxis dataKey="at" type="number" domain={["dataMin", "dataMax"]} ticks={ticks} tickFormatter={(v) => stamp(new Date(v).toISOString(), device.timezone)}
                tick={{ fill: "var(--ink-soft)", fontSize: 13 }} stroke="var(--line)" minTickGap={48} />
              <YAxis width={62} domain={spec.unit === "%" ? [0, 100] : ["auto", "auto"]} tickFormatter={(v) => number(v)} tick={{ fill: "var(--ink-soft)", fontSize: 13 }} axisLine={false} tickLine={false} />
              <Tooltip isAnimationActive={false} cursor={{ stroke: "var(--ink-soft)" }} content={({ active, payload }) => {
                const row = payload?.[0]?.payload as Record<string, number | null> | undefined;
                if (!active || !row) return null;
                return (
                  <div className="tip" dir={lang === "ar" ? "rtl" : "ltr"}>
                    <div className="soft"><bdi>{day(new Date(row.at!).toISOString(), device.timezone)}</bdi></div>
                    {series.map((s) => <div key={s.channel}>{s.channel && `${t.channel(s.channel)}: `}<strong className="num"><bdi>{show(row[`avg${s.channel}`]) || t.noReading}</bdi></strong></div>)}
                    {limits.map((r) => <div className="soft" key={r.id}>{limitName(r)}</div>)}
                  </div>
                );
              }} />
              {limits.map((r) => <ReferenceLine key={r.id} y={r.threshold!} stroke="var(--ink-soft)" strokeWidth={1.5} strokeDasharray="6 4" ifOverflow="extendDomain"
                label={{ value: limitName(r), position: "insideBottomLeft", fill: "var(--ink-soft)", fontSize: 13 }} />)}
              {series.map((s, i) => <Line key={s.channel} dataKey={`avg${s.channel}`} type={spec.kind === "state" ? "stepAfter" : "linear"} stroke={COLOURS[i % 2]} strokeWidth={2} dot={lonePoint(data, `avg${s.channel}`, COLOURS[i % 2])} activeDot={{ r: 5, stroke: "var(--panel)", strokeWidth: 2 }} connectNulls={false} isAnimationActive={false} />)}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </section>
  );
}

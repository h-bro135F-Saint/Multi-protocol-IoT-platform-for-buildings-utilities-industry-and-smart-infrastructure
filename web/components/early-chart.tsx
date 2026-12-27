"use client";

import { useState } from "react";
import { Area, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Pending } from "@/components/ui";
import { useApi } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import type { EarlyChart, EarlyWarning } from "@/lib/types";

/** What led to a warning: the hours beside their usual range, or the days with a line on to the limit. */
export function EarlyWarningChart({ warning, show }: { warning: EarlyWarning; show: (value: number) => string }) {
  const { t, lang, number, day, dayOnly } = useI18n();
  const chart = useApi<EarlyChart>(`early-warnings/${warning.id}/chart`);
  const [table, setTable] = useState(false);
  if (!chart.data) return <Pending error={chart.error} />;
  const e = t.early;
  const trend = chart.data.step === "day";
  const data = chart.data.points.map((p) => ({ ...p, at: Date.parse(p.at), usual: p.low === null ? null : [p.low, p.high!] }));
  const stamp = (at: number) => (trend ? dayOnly : day)(new Date(at).toISOString(), warning.timezone);
  // One mark for each day: where the local day changes, or at the days themselves.
  const name = (at: number) => dayOnly(new Date(at).toISOString(), warning.timezone);
  const ticks = data.filter((p, i) => i > 0 && name(p.at) !== name(data[i - 1]!.at)).map((p) => p.at);
  const banded = data.some((p) => p.usual);
  const range = (p: { low: number | null; high: number | null }) => `${show(p.low!)} – ${show(p.high!)}`;
  return (
    <div className="stack">
      <div className="row between small">
        <p className="row"><span><span className="key" style={{ borderColor: "var(--series-1)" }} />{trend ? e.dayMiddle : warning.whole_day ? e.dayAverages : e.measured}</span>
          {banded && <span><span className="swatch" />{e.usualRange}</span>}
          {trend && data.some((p) => p.ahead !== null) && <span><span className="key" style={{ borderColor: "var(--series-1)", borderBlockStartStyle: "dashed" }} />{e.ifItGoesOn}</span>}</p>
        <button className="plain" onClick={() => setTable(!table)}>{table ? t.showChart : t.showTable}</button>
      </div>
      {table ? (
        <div className="scroll" style={{ maxHeight: "15rem" }}><table className="num"><thead><tr><th>{t.time}</th><th>{t.value}</th>{banded && <th>{e.usualRange}</th>}</tr></thead>
          <tbody>{data.filter((p) => p.value !== null).reverse().map((p) => <tr key={p.at}><td><bdi>{stamp(p.at)}</bdi></td><td><bdi>{show(p.value!)}</bdi></td>{banded && <td><bdi>{p.usual && range(p)}</bdi></td>}</tr>)}</tbody></table></div>
      ) : (
        <div className="chart low">
          <ResponsiveContainer>
            <ComposedChart data={data} margin={{ top: 12, right: 12, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} stroke="var(--line)" />
              <XAxis dataKey="at" type="number" scale="time" domain={["dataMin", "dataMax"]} ticks={ticks} tickFormatter={name} tick={{ fill: "var(--ink-soft)", fontSize: 13 }} stroke="var(--line)" minTickGap={48} />
              <YAxis width="auto" domain={["auto", "auto"]} tickFormatter={(v) => number(v)} tick={{ fill: "var(--ink-soft)", fontSize: 13 }} axisLine={false} tickLine={false} />
              <Tooltip isAnimationActive={false} cursor={{ stroke: "var(--ink-soft)" }} content={({ active, payload }) => {
                const p = payload?.[0]?.payload as (typeof data)[number] | undefined;
                return active && p ? <div className="tip" dir={lang === "ar" ? "rtl" : "ltr"}><div className="soft"><bdi>{stamp(p.at)}</bdi></div>
                  <strong className="num"><bdi>{p.value !== null ? show(p.value) : p.ahead !== null ? show(p.ahead) : t.noReading}</bdi></strong>
                  {p.usual && <div className="soft">{e.usualRange}: <bdi>{range(p)}</bdi></div>}</div> : null;
              }} />
              {banded && <Area dataKey="usual" type="stepAfter" fill="var(--vessel)" stroke="none" activeDot={false} isAnimationActive={false} />}
              {warning.limit_value !== null && <ReferenceLine y={warning.limit_value} stroke="var(--ink-soft)" strokeWidth={1.5} strokeDasharray="2 4" ifOverflow="extendDomain"
                label={{ value: t.reports.limitAt(show(warning.limit_value)), position: "insideBottomLeft", fill: "var(--ink-soft)", fontSize: 13 }} />}
              <Line dataKey="value" stroke="var(--series-1)" strokeWidth={2} dot={trend ? { r: 2, fill: "var(--series-1)" } : false} activeDot={{ r: 5, stroke: "var(--panel)", strokeWidth: 2 }} isAnimationActive={false} />
              {trend && <Line dataKey="ahead" stroke="var(--series-1)" strokeWidth={2} strokeDasharray="6 5" dot={false} isAnimationActive={false} />}
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}

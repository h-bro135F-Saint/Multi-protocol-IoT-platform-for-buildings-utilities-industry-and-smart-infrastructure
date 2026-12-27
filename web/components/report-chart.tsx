"use client";

import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useI18n } from "@/lib/i18n";
import type { Report } from "@/lib/types";

/** One measurement of one report. Each has its own axis, so nothing is compared that has different units. */
export function ReportChart({ chart, report }: { chart: Report["charts"][number]; report: Report }) {
  const { t, lang, pick, number, time, day, dayOnly } = useI18n();
  const [table, setTable] = useState(false);
  const zone = report.timezone;
  const stamp = (at: string) => (report.period === "day" ? time(at, zone, "short") : dayOnly(at, zone));
  const full = (at: string) => (report.period !== "day" && chart.bars ? dayOnly(at, zone) : day(at, zone));
  const show = (value: number | null) => (value === null ? t.reports.empty : `${number(value, 1)}${chart.unit === "%" ? "%" : chart.unit && `\u00a0${chart.unit}`}`);
  const axes = [
    <CartesianGrid key="grid" vertical={false} stroke="var(--line)" />,
    <XAxis key="x" dataKey="at" tickFormatter={stamp} tick={{ fill: "var(--ink-soft)", fontSize: 13 }} stroke="var(--line)" minTickGap={28} interval="preserveStartEnd" />,
    <YAxis key="y" width="auto" domain={chart.bars ? [0, "auto"] : chart.unit === "%" ? [0, 100] : ["auto", "auto"]} allowDecimals={!!chart.unit} tickFormatter={(v) => number(v)} tick={{ fill: "var(--ink-soft)", fontSize: 13 }} axisLine={false} tickLine={false} />,
    <Tooltip key="tip" isAnimationActive={false} cursor={chart.bars ? { fill: "var(--vessel)", opacity: 0.6 } : { stroke: "var(--ink-soft)" }} content={({ active, payload }) => {
      const point = payload?.[0]?.payload as { at: string; value: number | null } | undefined;
      return active && point ? <div className="tip" dir={lang === "ar" ? "rtl" : "ltr"}><div className="soft"><bdi>{full(point.at)}</bdi></div><strong className="num"><bdi>{show(point.value)}</bdi></strong></div> : null;
    }} />,
    chart.limit !== null && <ReferenceLine key="limit" y={chart.limit} stroke="var(--ink-soft)" strokeWidth={1.5} strokeDasharray="6 4" ifOverflow="extendDomain"
      label={{ value: t.reports.limitAt(show(chart.limit)), position: "insideBottomLeft", fill: "var(--ink-soft)", fontSize: 13 }} />,
  ];
  const margin = { top: 12, right: 12, bottom: 0, left: 0 };
  return (
    <section className="panel whole">
      <div className="row between"><h2>{pick(chart, "label")}{chart.unit && <span className="soft"> <bdi>({chart.unit})</bdi></span>}</h2>
        <button className="plain noprint" onClick={() => setTable(!table)}>{table ? t.showChart : t.showTable}</button></div>
      {table ? (
        <div className="scroll" style={{ maxHeight: "17rem" }}><table className="num"><thead><tr><th>{t.time}</th><th>{t.value}</th></tr></thead>
          <tbody>{chart.points.map((p) => <tr key={p.at}><td><bdi>{full(p.at)}</bdi></td><td><bdi>{show(p.value)}</bdi></td></tr>)}</tbody></table></div>
      ) : (
        <div className="chart low">
          <ResponsiveContainer>
            {chart.bars
              ? <BarChart data={chart.points} margin={margin} barCategoryGap="18%">{axes}<Bar dataKey="value" fill="var(--series-1)" radius={[4, 4, 0, 0]} maxBarSize={36} isAnimationActive={false} /></BarChart>
              : <LineChart data={chart.points} margin={margin}>{axes}<Line dataKey="value" stroke="var(--series-1)" strokeWidth={2} connectNulls={false} isAnimationActive={false}
                dot={({ cx, cy, index = 0 }: { cx?: number; cy?: number; index?: number }) => {
                  const at = (i: number) => chart.points[i]?.value ?? null;
                  return at(index) !== null && at(index - 1) === null && at(index + 1) === null ? <circle key={index} cx={cx} cy={cy} r={3} fill="var(--series-1)" /> : <g key={index} />;
                }} activeDot={{ r: 5, stroke: "var(--panel)", strokeWidth: 2 }} /></LineChart>}
          </ResponsiveContainer>
        </div>
      )}
    </section>
  );
}

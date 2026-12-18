"use client";

import { useState } from "react";
import { ArrowUpRight } from "lucide-react";
import { annualChange, annualValue, chartScale, type AnnualResult, type Trend } from "@/lib/annual-trends";
import { metricValue } from "@/lib/research-intent";
import styles from "./report.module.css";

const trends: Record<Trend, string> = {
  revenue: "Revenue", net_income: "Profit", operating_cash_flow: "Cash flow", net_margin: "Net margin",
};

export function dateLabel(value: string) {
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(value + "T00:00:00Z"));
}

function display(value: number | null, key: Trend) {
  return value === null ? "—" : metricValue({ key, value, unit: key === "net_margin" ? "percent" : "USD" });
}

export function AnnualTrends({ history }: { history: AnnualResult[] }) {
  const [trend, setTrend] = useState<Trend>("revenue");
  const [range, setRange] = useState(0);
  const [selected, setSelected] = useState("");
  const [hover, setHover] = useState("");
  const points = history.slice(-range);
  const active = points.find(point => point.period_end === (hover || selected)) ?? points.at(-1);
  if (!active) return null;
  const values = points.map(point => annualValue(point, trend));
  const { ticks, position } = chartScale(values);
  const change = annualChange(active, history[history.indexOf(active) - 1], trend);
  const label = trend === "revenue" ? active.revenue_label ?? "Revenue" : trend === "operating_cash_flow" ? "Operating cash flow" : trends[trend];
  const ranges = [3, 5].filter(years => years < history.length);
  return <section className={styles.chart} aria-label="Annual financial trends">
    <div className={styles.switches} role="group" aria-label="Annual measure">
      {(Object.keys(trends) as Trend[]).map(key => <button key={key} aria-pressed={key === trend}
        onClick={() => setTrend(key)}>{trends[key]}</button>)}
    </div>
    <div className={styles.readout}>
      <div>
        <p>{label} · FY {active.period_end.slice(0, 4)}</p>
        <div className="flex flex-wrap items-baseline gap-x-3">
          <strong>{display(annualValue(active, trend), trend)}</strong>
          {change !== null && <span className={change < 0 ? styles.loss : styles.gain}>
            {change > 0 ? "+" : ""}{change.toFixed(1)}{trend === "net_margin" ? " pts" : "%"} vs prior year
          </span>}
        </div>
      </div>
      {ranges.length > 0 && <div className={styles.ranges} role="group" aria-label="Years shown">
        {[...ranges, 0].map(years => <button key={years} aria-pressed={years === range}
          onClick={() => { setRange(years); setSelected(""); }}>{years ? years + "Y" : "All"}</button>)}
      </div>}
    </div>
    {values.every(value => value === null) ? <p className={styles.empty}>No {label.toLowerCase()} figures for these years.</p> :
      <div className={styles.plot}>
        {ticks.map(tick => <div key={tick} className={styles.gridline} data-zero={tick === 0} style={{ bottom: position(tick) + "%" }}>
          <span>{tick === 0 ? "0" : display(tick, trend)}</span>
        </div>)}
        <div className={styles.bars} onPointerLeave={() => setHover("")}>
          {points.map((point, index) => {
            const value = values[index];
            const end = point.period_end;
            return <button key={end} aria-pressed={point === active}
              aria-label={label + ", year ended " + dateLabel(end) + ": " + (value === null ? "Not available" : display(value, trend))}
              onPointerEnter={event => { if (event.pointerType === "mouse") setHover(end); }}
              onFocus={() => { setHover(""); setSelected(end); }} onClick={() => setSelected(end)}>
              {value === null ? <span className={styles.missing}>—</span> :
                <span className={styles.bar} data-negative={value < 0} style={{
                  bottom: position(Math.min(value, 0)) + "%", height: Math.abs(position(value) - position(0)) + "%",
                }} />}
              <span className={styles.year}>{end.slice(0, 4)}</span>
            </button>;
          })}
        </div>
      </div>}
    <div className={styles.chartFoot}>
      <span>Year ended {dateLabel(active.period_end)}</span>
      <a href={active.source.url} target="_blank" rel="noreferrer">Annual filing <ArrowUpRight /></a>
    </div>
    {trend === "net_margin" && <p className="mt-2 text-xs text-muted-foreground">Net margin is profit divided by revenue.</p>}
  </section>;
}

export function HistoryTable({ history }: { history: AnnualResult[] }) {
  if (!history.length) return <p className="text-sm">No annual figures are available for this date.</p>;
  return <div className={styles.tableWrap}>
    <table>
      <caption>Annual results in US dollars. Select a year to open the filing.</caption>
      <thead><tr><th scope="col">Year ended</th><th scope="col">Revenue</th><th scope="col">Net profit</th><th scope="col">Net margin</th><th scope="col">Operating cash flow</th></tr></thead>
      <tbody>{history.slice().reverse().map(point => <tr key={point.period_end}>
        <th scope="row"><a href={point.source.url} target="_blank" rel="noreferrer" title={"Filed " + dateLabel(point.source.filed_at)}>
          {dateLabel(point.period_end)} <ArrowUpRight /></a></th>
        <td>{display(point.revenue, "revenue")}{point.revenue_label === "Net revenue" && " (net)"}</td>
        <td>{display(point.net_income, "net_income")}</td>
        <td>{display(annualValue(point, "net_margin"), "net_margin")}</td>
        <td>{display(point.operating_cash_flow, "operating_cash_flow")}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

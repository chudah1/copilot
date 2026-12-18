"use client";

import { useState } from "react";
import { ArrowRight, ArrowUpRight } from "lucide-react";
import { annualChange, annualValue, chartScale, compareYears, isMargin, type AnnualResult, type Trend } from "@/lib/annual-trends";
import { metricValue } from "@/lib/research-intent";
import styles from "./report.module.css";

const trends: Record<Trend, string> = {
  revenue: "Revenue", net_income: "Profit", operating_cash_flow: "Cash flow", net_margin: "Net margin", operating_margin: "Operating margin",
};

function availableTrends(history: AnnualResult[]) {
  return (Object.keys(trends) as Trend[]).filter(key => history.some(point => annualValue(point, key) !== null));
}

export function dateLabel(value: string) {
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }).format(new Date(value + "T00:00:00Z"));
}

function display(value: number | null, key: Trend) {
  return value === null ? "—" : metricValue({ key, value, unit: isMargin(key) ? "percent" : "USD" });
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
    <div className={styles.chartControls} role="group" aria-label="Annual measure">
      {availableTrends(history).map(key => <button key={key} aria-pressed={key === trend}
        onClick={() => setTrend(key)}>{trends[key]}</button>)}
    </div>
    <div className={styles.readout}>
      <div>
        <p>{label} · FY {active.period_end.slice(0, 4)}</p>
        <div className="flex flex-wrap items-baseline gap-x-3">
          <strong>{display(annualValue(active, trend), trend)}</strong>
          {change !== null && <span className={change < 0 ? styles.loss : styles.gain}>
            {change > 0 ? "+" : ""}{change.toFixed(1)}{isMargin(trend) ? " pts" : "%"} vs prior year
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
      {history.length >= 2 && <a href="#history">Compare years <ArrowRight /></a>}
      <a href={active.source.url} target="_blank" rel="noreferrer">Annual filing <ArrowUpRight /></a>
    </div>
    {trend === "net_margin" && <p className="mt-2 text-xs text-muted-foreground">Net margin is profit divided by revenue.</p>}
    {trend === "operating_margin" && <p className="mt-2 text-xs text-muted-foreground">Operating margin is the share of revenue left after running costs, before interest and taxes.</p>}
  </section>;
}

function YearComparison({ history }: { history: AnnualResult[] }) {
  const [from, setFrom] = useState(history.length - 2);
  const [to, setTo] = useState(history.length - 1);
  const earlier = history[from];
  const later = history[to];
  const measures = availableTrends(history);
  const showNoPercentNote = measures.some(key => !isMargin(key) &&
    annualValue(earlier, key) !== null && (annualValue(earlier, key) ?? 0) <= 0);

  return <section className={styles.comparison} aria-label="Compare financial years">
    <div className={styles.compareHeading}>
      <h3>Compare financial years</h3>
      <div className={styles.selectors}>
        <label>From
          <select aria-label="From" value={from} onChange={event => {
            const index = Number(event.target.value);
            setFrom(index);
            if (index >= to) setTo(index + 1);
          }}>
            {history.slice(0, -1).map((point, index) =>
              <option key={point.period_end} value={index}>{dateLabel(point.period_end)}</option>)}
          </select>
        </label>
        <ArrowRight aria-hidden="true" />
        <label>To
          <select aria-label="To" value={to} onChange={event => {
            const index = Number(event.target.value);
            setTo(index);
            if (index <= from) setFrom(index - 1);
          }}>
            {history.map((point, index) => index > 0 &&
              <option key={point.period_end} value={index}>{dateLabel(point.period_end)}</option>)}
          </select>
        </label>
      </div>
    </div>
    <div className={styles.compareBody} aria-live="polite">
      <div className={styles.compareRow}>
        <span>Year ended</span>
        {[earlier, later].map(point => <a key={point.period_end} href={point.source.url} target="_blank" rel="noreferrer"
          title={"Filed " + dateLabel(point.source.filed_at)}>{dateLabel(point.period_end)} <ArrowUpRight /></a>)}
        <span>Total change</span>
      </div>
      {measures.map(key => {
        const { difference, percent, reason } = compareYears(earlier, later, key);
        const values = [annualValue(earlier, key), annualValue(later, key)];
        const low = Math.min(0, ...values.map(value => value ?? 0));
        const high = Math.max(0, ...values.map(value => value ?? 0));
        const span = high - low || 1;
        const label = key === "operating_cash_flow" ? "Operating cash flow" :
          key === "revenue" && earlier.revenue_label === later.revenue_label ? later.revenue_label ?? "Revenue" : trends[key];
        return <div key={key} className={styles.compareRow}>
          <span>{label}</span>
          {values.map((value, index) => <div key={index}>
            <span className="sr-only">{dateLabel((index ? later : earlier).period_end)}: </span>
            {display(value, key)}
            {value !== null && !reason && <div className={styles.track} aria-hidden="true">
              <span data-negative={value < 0} style={{
                left: (Math.min(0, value) - low) / span * 100 + "%",
                width: Math.abs(value) / span * 100 + "%",
              }} />
            </div>}
          </div>)}
          {difference === null ? <span className={styles.noChange}>{reason}</span> :
            <div className={difference < 0 ? styles.loss : styles.gain}>
              {difference > 0 ? "+" : ""}{isMargin(key) ? difference.toFixed(1) + " pts" : display(difference, key)}
              {percent !== null && <small>{percent > 0 ? "+" : ""}{percent.toFixed(1)}%</small>}
            </div>}
        </div>;
      })}
    </div>
    <p>Changes cover the full period. Margin changes are in percentage points.
      {showNoPercentNote && " We skip percentage growth when the starting figure is zero or negative."}</p>
  </section>;
}

export function HistoryTable({ history }: { history: AnnualResult[] }) {
  if (!history.length) return <p className="text-sm">No annual figures are available for this date.</p>;
  const hasOperatingMargin = history.some(point => point.operating_margin != null);
  return <>
  {history.length >= 2 && <YearComparison key={history.map(point => point.period_end).join()} history={history} />}
  <div className={styles.tableWrap}>
    <table>
      <caption>Annual results in US dollars. Select a year to open the filing.</caption>
      <thead><tr><th scope="col">Year ended</th><th scope="col">Revenue</th><th scope="col">Net profit</th><th scope="col">Net margin</th>{hasOperatingMargin && <th scope="col">Operating margin</th>}<th scope="col">Operating cash flow</th></tr></thead>
      <tbody>{history.slice().reverse().map(point => <tr key={point.period_end}>
        <th scope="row"><a href={point.source.url} target="_blank" rel="noreferrer" title={"Filed " + dateLabel(point.source.filed_at)}>
          {dateLabel(point.period_end)} <ArrowUpRight /></a></th>
        <td>{display(point.revenue, "revenue")}{point.revenue_label === "Net revenue" && " (net)"}</td>
        <td>{display(point.net_income, "net_income")}</td>
        <td>{display(annualValue(point, "net_margin"), "net_margin")}</td>
        {hasOperatingMargin && <td>{display(annualValue(point, "operating_margin"), "operating_margin")}</td>}
        <td>{display(point.operating_cash_flow, "operating_cash_flow")}</td>
      </tr>)}</tbody>
    </table>
  </div>
  </>;
}

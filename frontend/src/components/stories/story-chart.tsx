import type { BusinessStory } from "@/lib/business-stories";
import styles from "./stories.module.css";

export function StoryChart({ chart }: Pick<BusinessStory, "chart">) {
  const max = chart.unit === "%" ? 100 : Math.max(...chart.values.map(([, n]) => n));
  return <figure className={styles.chart}>
    <figcaption>{chart.caption}</figcaption>
    {chart.values.map(([name, amount]) => <div key={name}>
      <span>{name}</span>
      <div><div style={{ width: amount / max * 100 + "%" }} /></div>
      <strong>{chart.unit === "%" ? amount + "%" : "$" + amount.toFixed(chart.unit === "m" ? 1 : 2) + chart.unit}</strong>
    </div>)}
  </figure>;
}

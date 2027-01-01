import type { CalculationReceipt, MonitoringEvent } from "@/types";

type Operation = CalculationReceipt["plan"]["steps"][number]["operation"];

function expression(operation: Operation, args: string[]) {
  const [first, second] = args;
  switch (operation) {
    case "rolling_sum":
    case "add": return args.join(" + ");
    case "points":
    case "subtract": return `${first} − ${second}`;
    case "divide": return `${first} ÷ ${second}`;
    case "multiply": return `${first} × ${second}`;
    case "percentage": return `(${first} ÷ ${second}) × 100`;
    case "change": return `Change from ${second} to ${first}`;
    case "rolling_average":
    case "average": return `Average of ${args.join(", ")}`;
  }
}

function amount(value: string, unit: CalculationReceipt["unit"], scaled: boolean) {
  // Show the backend's answer, never evaluate the model's plan in the browser.
  const [whole, fraction] = value.split(".");
  const approximate = (fraction?.length ?? 0) > 4 && !value.includes("E") && Number.isFinite(Number(value));
  const number = approximate
    ? Number(value).toLocaleString("en-GB", { maximumSignificantDigits: scaled ? 10 : 6 })
    : value.includes("E") ? value : whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (fraction ? `.${fraction}` : "");
  const formatted = unit === "%" ? `${number}%` : unit === "points" ? `${number} percentage points`
    : unit === "number" ? number : unit + number;
  return approximate ? `≈ ${formatted}` : formatted;
}

const comparison = { "<": "below", "<=": "at or below", ">": "above", ">=": "at or above", "==": "equal to" };
const resultLabel = { level: "Result", increase: "Increase", decrease: "Decrease" };

export function CalculationDetails({ event }: { event: Pick<MonitoringEvent, "severity" | "calculation"> }) {
  const receipt = event.calculation;
  if (event.severity !== "thesis_breaking" || receipt?.version !== 1) return null;

  const { inputs, results, plan, threshold, operator, unit, kind, basis } = receipt;
  const scale = basis ? basis.toLocaleString("en-GB") : "";
  const terms = new Map(inputs.map((input, i) => {
    const scale = input.quote.match(/\bin (?:thousands|millions|billions) of (?:dollars|euros|pounds)\b/i);
    const raw = input.quantity.replace(/^\+/, "");
    const value = scale && /^-?[\d,.]+$/.test(raw) ? `${raw} (${scale[0]})` : raw;
    return [`r${i + 1}`, value.startsWith("-") ? `(${value})` : value];
  }));
  for (const [i, step] of plan.steps.entries()) {
    const args = step.inputs.map(ref => terms.get(ref) ?? "");
    if (args.some(arg => !arg)) return null;
    const ref = `s${i + 1}`;
    if (kind === "decrease" && step.operation === "points" && plan.outputs.includes(ref)) args.reverse();
    terms.set(ref, `(${expression(step.operation, args)})`);
  }
  if (!results.length || results.length !== plan.outputs.length || plan.outputs.some(ref => !terms.has(ref))) return null;

  return (
    <details className="mt-1 max-w-2xl text-sm [overflow-wrap:anywhere]">
      <summary className="w-fit cursor-pointer py-2 font-medium text-primary">How we calculated this</summary>
      <div className="space-y-3 border-l-2 border-primary/25 pl-3 leading-relaxed">
        <p>{receipt.condition}</p>
        {plan.outputs.map((ref, i) => (
          <div key={ref} className="tabular-nums">
            <p>{basis ? `${terms.get(ref)} × ${scale}` : terms.get(ref)?.replace(/^\((.*)\)$/, "$1")}</p>
            <p className="font-medium">{resultLabel[kind]}: {amount(results[i], unit, !!basis)}{basis ? ` per ${unit}${scale}` : ""} · {comparison[operator]} {threshold}</p>
          </div>
        ))}
        <div className="space-y-1 text-muted-foreground">
          <p className="ui-label">Figures from the source</p>
          {[...new Set(inputs.map(input => input.quote))].map(quote => <blockquote key={quote}>{quote}</blockquote>)}
        </div>
      </div>
    </details>
  );
}

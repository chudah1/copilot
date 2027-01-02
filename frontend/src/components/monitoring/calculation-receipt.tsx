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

function amount(value: string, { unit, unit_label, threshold, basis }: CalculationReceipt) {
  // Match the written unit, but never evaluate the plan or decide the comparison here.
  const bps = (unit === "%" || unit === "points") && /\b(?:bps?|basis points?)\b/i.test(threshold);
  const raw = Number(value);
  const magnitude = bps ? raw * 100 : raw;
  const limit = Number(threshold.replaceAll(",", "").match(/-?\d+(?:\.\d+)?/)?.[0]);
  const prefix = /^[A-Z]{3}$/.test(unit) ? `${unit} ` : unit;
  const suffix = basis ? ` per ${prefix}${basis.toLocaleString("en-GB")}` : unit_label ? ` ${unit_label}` : "";
  const format = (number: string, asBps: boolean) => asBps ? `${number} bps`
    : unit === "%" ? `${number}%` : unit === "points" ? `${number} percentage points`
    : (unit === "number" ? number : prefix + number) + suffix;
  if (magnitude === 0 && /^-?0+(?:\.0+)?(?:E[+-]?\d+)?$/.test(value)) return format("0", bps);
  if (!Number.isFinite(magnitude) || Math.abs(magnitude) > Number.MAX_SAFE_INTEGER || magnitude === 0) {
    return format(value, false);
  }
  // Don't round a narrow miss back to the limit, or a small fee to zero.
  let decimals = Math.max(2, 3 - Math.floor(Math.log10(Math.abs(magnitude))));
  if (Number.isFinite(limit) && magnitude !== limit) {
    decimals = Math.max(decimals, 1 - Math.floor(Math.log10(Math.abs(magnitude - limit))));
  }
  if (decimals > 15) return format(value, false);
  const number = magnitude.toLocaleString("en-GB", { maximumFractionDigits: decimals });
  const rounded = Number(number.replaceAll(",", ""));
  const approximate = Math.abs(rounded - magnitude) > Number.EPSILON * Math.abs(magnitude);
  return (approximate ? "≈ " : "") + format(number, bps);
}

const comparison = { "<": "below", "<=": "at or below", ">": "above", ">=": "at or above", "==": "equal to" };
const resultLabel = { level: "Result", increase: "Increase", decrease: "Decrease" };

export function CalculationDetails({ event }: { event: Pick<MonitoringEvent, "severity" | "calculation"> }) {
  const receipt = event.calculation;
  if (event.severity !== "thesis_breaking" || receipt?.version !== 1) return null;

  const { inputs, results, plan, threshold, operator, kind } = receipt;
  const multiplier = (receipt.scale ?? receipt.basis)?.toLocaleString("en-GB");
  const factors = inputs.filter(input => input.metric === "Written factor");
  const reported = inputs.filter(input => input.metric !== "Written factor");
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
            <p>{multiplier ? `${terms.get(ref)} × ${multiplier}` : terms.get(ref)?.replace(/^\((.*)\)$/, "$1")}</p>
            <p className="font-medium">{resultLabel[kind]}: {amount(results[i], receipt)} · {comparison[operator]} {threshold}</p>
          </div>
        ))}
        {factors.length > 0 && (
          <div className="space-y-1 text-muted-foreground">
            <p className="ui-label">From your written rule</p>
            {factors.map((factor, i) => <blockquote key={i}><strong>{factor.quantity}</strong> · {factor.quote}</blockquote>)}
          </div>
        )}
        {reported.length > 0 && (
          <div className="space-y-1 text-muted-foreground">
            <p className="ui-label">Figures from the source</p>
            {[...new Set(reported.map(input => input.quote))].map(quote => <blockquote key={quote}>{quote}</blockquote>)}
          </div>
        )}
      </div>
    </details>
  );
}

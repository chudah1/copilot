import { coverageNote, sourceStatus, type EvidenceCheckPass } from "@/lib/first-evidence-check";
import { staleCheck } from "@/lib/check-receipt";
import { formatDate } from "@/lib/utils";

const sources: Record<string, string> = {
  qualitative_market_data: "Company and market data",
  earnings_call_transcripts: "Earnings calls",
  edgar_8k: "SEC company filings (8-K)",
  edgar_form4: "SEC insider filings (Form 4)",
  gemini_news: "Company news",
  fallback_news: "Additional news search",
  macro_data: "Economic indicators",
};

export function CheckReceipt({ pass }: { pass: EvidenceCheckPass | null }) {
  if (!pass?.finished_at) return null;
  const note = coverageNote(pass);
  const rows = Object.entries(pass.payload.sources ?? {}).filter(([name]) => Object.hasOwn(sources, name));
  return (
    <div className="mt-3 space-y-2 text-sm leading-relaxed text-muted-foreground">
      {staleCheck(pass.finished_at) && <p>The last check is over two days old. Use Check now for an update.</p>}
      {note && <p>{note}</p>}
      {!!rows.length && (
        <details>
          <summary className="w-fit cursor-pointer text-primary">Sources · {formatDate(pass.finished_at)}</summary>
          <dl className="mt-2 max-w-xl divide-y divide-border/60 text-xs">
            {rows.map(([name, source]) => {
              const status = sourceStatus(source);
              const result = source.details?.unsupported ? "Not supported"
                : source.details?.status === "not_configured" ? "Not set up"
                : status === "unavailable" ? "Unavailable"
                : !source.queried ? "Not checked"
                : status === "partial" ? "Incomplete" : "Checked";
              return <div key={name} className="flex justify-between gap-3 py-2">
                <dt>{sources[name]}</dt><dd className="shrink-0 font-medium text-foreground">{result}</dd>
              </div>;
            })}
          </dl>
        </details>
      )}
    </div>
  );
}

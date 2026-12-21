import { fetcher } from "./api";
import { reportPath, type ResearchSnapshot } from "./research-report";
import { startResearch } from "./research-timing";

// Bridge the click and the report mounting. Only hold the last public request,
// briefly; SWR handles reuse on the report itself.
let pending: { path: string; until: number; result: Promise<ResearchSnapshot> } | undefined;

export function prepareReport(ticker: string) {
  startResearch();
  const path = reportPath(ticker);
  if (pending?.path === path && pending.until > Date.now()) return pending.result;
  const result = fetcher<ResearchSnapshot>(path);
  pending = { path, result, until: Date.now() + 30_000 };
  result.catch(() => { if (pending?.result === result) pending = undefined; });
  return result;
}

export function fetchReport(path: string) {
  if (pending?.path !== path || pending.until <= Date.now()) return fetcher<ResearchSnapshot>(path);
  const { result } = pending;
  pending = undefined;
  return result;
}

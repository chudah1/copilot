import { cases, round } from "@/lib/time-machine";

export function GET(request: Request) {
  const params = new URL(request.url).searchParams;
  const step = params.get("step");
  const key = params.get("case");
  const mystery = params.get("mode") !== "named";
  if (step === "list") {
    return Response.json(cases.map(({ company, ticker, opening }) => ({ company, ticker, year: opening.filed.slice(0, 4) })));
  }
  if (step !== "opening" && step !== "next" && step !== "final") {
    return new Response(null, { status: 400 });
  }
  const pool = cases.filter(c => !params.getAll("skip").includes(c.id));
  const item = step === "opening"
    ? mystery ? pool[Math.floor(Math.random() * pool.length)] : cases.find(c => c.ticker === key)
    : cases.find(c => c.id === key);
  if (!item) return new Response(null, { status: 404 });
  return Response.json(round(item, step, mystery), { headers: { "Cache-Control": "no-store" } });
}

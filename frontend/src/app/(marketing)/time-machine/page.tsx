import { Player } from "./player";
import { cases, featuredOpening } from "@/lib/time-machine";

const title = "Time Machine · penKeep";
const description = "Search for a company or try a mystery business. Read its annual reports, decide if you’d have invested and see what happened three years later.";
export const metadata = {
  title, description, alternates: { canonical: "/time-machine" },
  openGraph: { title, description, url: "/time-machine", type: "website" },
  twitter: { title, description, card: "summary_large_image" },
};

export default async function TimeMachine({ searchParams }: { searchParams: Promise<{ company?: string; case?: string }> }) {
  const { company, case: id } = await searchParams;
  const symbol = typeof company === "string" && /^[a-z0-9][a-z0-9.-]{0,19}$/i.test(company) ? company.toUpperCase() : undefined;
  const opening = symbol ? undefined : featuredOpening(id);
  return <Player key={symbol ?? opening?.id} count={cases.length} initialTicker={symbol} initialCase={opening} />;
}

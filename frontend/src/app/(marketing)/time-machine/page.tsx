import { Player } from "./player";
import { cases } from "@/lib/time-machine";

const title = "Time Machine · penKeep";
const description = "Search for a company or try a mystery business. Read its annual reports, decide if you’d have invested and see what happened three years later.";
export const metadata = {
  title, description, alternates: { canonical: "/time-machine" },
  openGraph: { title, description, url: "/time-machine", type: "website" },
  twitter: { title, description, card: "summary_large_image" },
};

export default async function TimeMachine({ searchParams }: { searchParams: Promise<{ company?: string }> }) {
  const { company } = await searchParams;
  const symbol = typeof company === "string" && /^[a-z0-9][a-z0-9.-]{0,19}$/i.test(company) ? company.toUpperCase() : undefined;
  return <Player key={symbol} count={cases.length} initialTicker={symbol} />;
}

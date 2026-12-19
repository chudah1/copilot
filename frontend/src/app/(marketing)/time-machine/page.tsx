import { Player } from "./player";
import { cases, mysteryOpening } from "@/lib/time-machine";
import { challengeInvite } from "@/lib/time-machine-challenge";
import { socialImageSize } from "@/app/social-card";

const title = "Time Machine · penKeep";
const description = "Search for a company or try a mystery business. Read its annual reports, decide if you’d have invested and see what happened three years later.";
const archiveMetadata = {
  title, description, alternates: { canonical: "/time-machine" },
  openGraph: { title, description, url: "/time-machine", type: "website" },
  twitter: { title, description, card: "summary_large_image" },
};

type Params = { company?: string; case?: string };
type Props = { searchParams: Promise<Params> };

function entry({ company, case: id }: Params) {
  const symbol = typeof company === "string" && /^[a-z0-9][a-z0-9.-]{0,19}$/i.test(company) ? company.toUpperCase() : undefined;
  return { symbol, opening: symbol ? undefined : mysteryOpening(id) };
}

export async function generateMetadata({ searchParams }: Props) {
  const { opening } = entry(await searchParams);
  if (!opening) return archiveMetadata;
  const { path, title, text } = challengeInvite(opening);
  const images = [{ url: "/time-machine/preview/" + opening.id, ...socialImageSize, alt: text }];
  return {
    title, description: text, alternates: { canonical: path },
    openGraph: { title, description: text, url: path, type: "website", siteName: "penKeep", images },
    twitter: { title, description: text, card: "summary_large_image", images },
  };
}

export default async function TimeMachine({ searchParams }: Props) {
  const { symbol, opening } = entry(await searchParams);
  return <Player key={symbol ?? opening?.id} count={cases.length} initialTicker={symbol} initialCase={opening} />;
}

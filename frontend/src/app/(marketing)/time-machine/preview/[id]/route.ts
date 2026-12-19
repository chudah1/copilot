import { renderCard } from "@/app/social-card";
import { cases, mysteryOpening } from "@/lib/time-machine";
import { challengeInvite } from "@/lib/time-machine-challenge";

export function generateStaticParams() {
  return cases.map(({ id }) => ({ id }));
}

export async function GET(_request: Request, { params }: { params: Promise<{ id: string }> }) {
  const opening = mysteryOpening((await params).id);
  if (!opening) return new Response(null, { status: 404 });
  const { year } = challengeInvite(opening);
  return renderCard({
    section: "Time Machine",
    heading: `It’s ${year}.`,
    title: opening.title,
    intro: "Invest, keep watching or pass? Make your call, then see what happened three years later.",
    footer: "Mystery company · No account needed",
  });
}

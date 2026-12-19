import type { Round } from "./time-machine.ts";

export function challengePath(id: string) {
  return "/time-machine?case=" + encodeURIComponent(id);
}

// The same invitation is used for native sharing and link previews.
// Only use the first report, even when sharing from the final reveal.
export function challengeInvite(opening: Pick<Round, "id" | "filed" | "title">) {
  const year = opening.filed.slice(0, 4);
  return {
    year,
    path: challengePath(opening.id),
    title: `Would you have invested in ${year}? · penKeep`,
    text: `It’s ${year}. ${opening.title} Make your call before you see what happened three years later.`,
  };
}

export function safeAuthRedirect(
  candidate: string | null | undefined,
  fallback: string,
): string {
  if (!candidate || !candidate.startsWith("/")) {
    return fallback;
  }

  try {
    const base = new URL("https://penkeep.local");
    const destination = new URL(candidate, base);
    if (destination.origin !== base.origin || destination.pathname.startsWith("//")) return fallback;
    return `${destination.pathname}${destination.search}${destination.hash}`;
  } catch {
    return fallback;
  }
}

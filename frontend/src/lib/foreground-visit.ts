// A single account timestamp suppresses inactivity reminders. No timer, page
// name, device identifier, or analytics permission is needed.
export function watchForeground(apiUrl: string, accessToken: () => string | null) {
  let nextAttempt = 0;
  function markVisit(event?: Event) {
    if (document.visibilityState !== "visible" || Date.now() < nextAttempt) return;
    if (event && event.type !== "visibilitychange" && !event.isTrusted) return;
    const token = accessToken();
    if (!token) return;
    nextAttempt = Date.now() + 30 * 60_000;
    // Never rotate tokens or redirect the user just to suppress an email.
    void fetch(`${apiUrl}/api/auth/foreground`, {
      method: "POST",
      credentials: "include",
      headers: { Authorization: `Bearer ${token}` },
      referrerPolicy: "no-referrer",
    }).then((response) => {
      if (!response.ok) nextAttempt = Date.now() + 60_000;
    }).catch(() => { nextAttempt = Date.now() + 60_000; });
  }
  const events = ["visibilitychange", "keydown", "pointerdown"];
  for (const event of events) document.addEventListener(event, markVisit);
  markVisit();
  return () => {
    for (const event of events) document.removeEventListener(event, markVisit);
  };
}

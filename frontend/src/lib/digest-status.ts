import type { DashboardOpenLoop, Digest, DigestAction, Holding, Thesis } from "@/types";

export type DigestReviewState = {
  openLoops: DashboardOpenLoop[];
  holdings?: Holding[];
  theses?: Thesis[];
};

export function savedDigestActions({ content }: Digest): DigestAction[] {
  if (content.action_queue) return content.action_queue;
  if (content.next_action) return [content.next_action];
  return (content.open_loops ?? []).map(loop => ({
    ...loop,
    action_key: "follow_up:" + loop.loop_key,
    kind: "follow_up",
    carried_forward: loop.age_days >= 7,
  }));
}

// A digest is a snapshot, not a second task list. Never substitute a new
// review on the same company for a decision the reader already made.
export function currentDigestActions(digest: Digest, state: DigestReviewState) {
  const actions: DigestAction[] = [];
  const covered = new Set<string>();
  for (const saved of savedDigestActions(digest)) {
    const loop = state.openLoops.find(item =>
      saved.action_key === "follow_up:" + item.loop_key ||
      (saved.kind === "evidence" && item.loop_type === "claim_review" &&
        saved.cta_href.includes("&event=") && saved.cta_href === item.cta_href),
    );
    if (loop && !covered.has(loop.holding_id)) {
      covered.add(loop.holding_id);
      actions.push({
        ...saved,
        action_key: "follow_up:" + loop.loop_key,
        kind: "follow_up",
        title: loop.title,
        detail: loop.detail,
        cta_href: loop.cta_href,
        cta_label: loop.cta_label,
      });
    } else if (saved.kind === "write" && state.theses) {
      const holding = state.holdings?.find(item =>
        saved.action_key === "write:" + item.id ||
        // Older digests keyed this prompt by ticker, not holding ID.
        (saved.action_key === "write:" + saved.ticker &&
          saved.cta_href === "/dashboard/positions/" + item.ticker),
      );
      if (!holding || covered.has(holding.id) ||
          state.theses.some(item => item.holding_id === holding.id) ||
          state.openLoops.some(item => item.holding_id === holding.id)) continue;
      covered.add(holding.id);
      actions.push({ ...saved, cta_href: "/dashboard/positions/" + encodeURIComponent(holding.ticker) + "?setup=1" });
    }
    if (actions.length === 3) break;
  }
  return actions;
}

export function digestStatusLabel(digest: Digest) {
  if (digest.sent_at || digest.status === "sent") return "Emailed";
  if (digest.content.html) return "Saved in app";
  if (digest.status === "draft" || digest.status === "pending") return "Preparing";
  return "Unavailable";
}

export function digestResearch(content: Digest["content"]) {
  const { idea_count: ideas = 0, following_count: companies = 0, following_updated_count: updated } = content;
  if (!ideas && !companies) return null;
  const onlyIdeas = ideas > 0 && !content.company_count;
  const counts = [];
  if (ideas) counts.push(ideas === 1 ? "1 idea" : `${ideas} ideas`);
  // following_count already deduplicates tickers shared by ideas and company follows.
  if (companies) counts.push(companies === 1 ? "1 company" : `${companies} companies`);
  if (updated) counts.push(`${updated} with updates`);
  return {
    title: onlyIdeas ? "Ideas you follow" : ideas ? "Ideas and companies you follow" : "Companies you follow",
    summary: counts.join(" · "),
    settings: onlyIdeas ? "/settings#idea-emails" : "/settings#following-emails",
  };
}

export function digestStatusTone(digest: Digest) {
  const label = digestStatusLabel(digest);
  if (label === "Emailed" || label === "Saved in app") return "text-emerald-700";
  if (label === "Preparing") return "text-amber-700";
  return "text-muted-foreground";
}

import { stories, topics, type BusinessStory, type Topic } from "./business-stories.ts";

export function knownTopics(value: unknown): Topic[] {
  return Array.isArray(value) ? topics.filter(topic => value.includes(topic)) : [];
}

export function readGuestTopics(raw: string | null) {
  try { return knownTopics(JSON.parse(raw ?? "[]")); } catch { return []; }
}

type Interest = { ticker: string; questions: { key: string }[] };
type PickReason = { story: BusinessStory; reason: string };

// Editorial connections between particular stories, including across topics.
// These explain what to compare, not whether the companies are competitors.
type Ticker = BusinessStory["ticker"];
export const connections: [Ticker, Ticker, string][] = [
  ["NVDA", "AMZN", "Cloud computing"],
  ["NFLX", "SPOT", "Streaming subscriptions"],
  ["COST", "NFLX", "Recurring fees"],
  ["COST", "AMZN", "Retail margins"],
  ["MCD", "SBUX", "Restaurant revenue"],
  ["SBUX", "V", "Card payments"],
  ["AAPL", "SPOT", "Paid digital services"],
  ["UBER", "V", "Transaction fees"],
];

// A ticker alone tells us nothing about an unfamiliar company's industry.
// In that case only match a figure the reader explicitly chose to follow.
export function discoverStories(selected: Topic[], following: Interest[], week: number) {
  const tickers = new Set(following.map(row => row.ticker));
  const familiar = new Map<Ticker, string>();
  for (const story of stories) {
    const name = tickers.has(story.ticker) ? story.company
      : story.compare && tickers.has(story.compare.ticker) ? story.compare.company : null;
    if (name) familiar.set(story.ticker, name);
  }

  const picks: PickReason[] = [];
  function addGroup(group: PickReason[]) {
    if (!group.length) return;
    const offset = ((week % group.length) + group.length) % group.length;
    picks.push(...group.slice(offset), ...group.slice(0, offset));
  }

  const chosen: PickReason[] = [];
  const related: PickReason[] = [];
  const figures: PickReason[] = [];
  for (const story of stories) {
    if (selected.includes(story.topic)) {
      chosen.push({ story, reason: "You chose " + story.topic.toLowerCase() });
    } else if (!familiar.has(story.ticker)) {
      const link = connections.find(([a, b]) =>
        (story.ticker === a && familiar.has(b)) || (story.ticker === b && familiar.has(a)));
      const match = following.find(row => row.questions.some(q => q.key === story.watch.key));
      if (link) {
        const [a, b, angle] = link;
        related.push({ story, reason: angle + " · You follow " + familiar.get(story.ticker === a ? b : a) });
      } else if (match) figures.push({ story, reason: "You track " + story.watch.label.toLowerCase() + " at " + match.ticker });
    }
  }
  addGroup(chosen);
  addGroup(related);
  addGroup(figures);
  return picks;
}

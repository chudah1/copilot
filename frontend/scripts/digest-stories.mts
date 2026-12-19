// The email worker ships without Next.js. Export just the public story index.
import { writeFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { stories } from "../src/lib/business-stories.ts";
import { connections } from "../src/lib/story-discovery.ts";

export const destination = new URL("../../backend/app/services/digest_stories.json", import.meta.url);
export const index = {
  stories: stories.map(({ ticker, company, slug, title, topic, watch, compare }) => ({
    ticker, company, slug, title, topic, metric: watch.key, label: watch.label,
    ...(compare && { compare: { ticker: compare.ticker, company: compare.company } }),
  })),
  connections,
};

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  writeFileSync(destination, JSON.stringify(index, null, 2) + "\n");
}

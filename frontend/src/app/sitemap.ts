import type { MetadataRoute } from "next";
import { stories } from "@/lib/business-stories";

export default function sitemap(): MetadataRoute.Sitemap {
  return [
    "/", "/stories", "/time-machine", "/research", "/research/ideas", "/pricing", "/faq", "/security", "/privacy", "/blog",
    ...stories.map(story => "/stories/" + story.slug),
  ].map(path => ({ url: "https://penkeep.io" + path }));
}

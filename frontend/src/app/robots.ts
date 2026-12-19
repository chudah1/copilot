import type { MetadataRoute } from "next";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: { userAgent: "*", allow: "/", disallow: [
      "/api/", "/dashboard", "/journal", "/settings", "/digests", "/connect", "/onboarding", "/dev-login", "/time-machine/deal",
    ] },
    sitemap: "https://penkeep.io/sitemap.xml",
  };
}

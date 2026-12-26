import type { MetadataRoute } from "next";
import { SITE_URL } from "@/lib/site";

// Le back-office (/admin) n'est jamais indexé.
export default function robots(): MetadataRoute.Robots {
  return {
    rules: [{ userAgent: "*", allow: "/", disallow: ["/admin"] }],
    sitemap: `${SITE_URL}/sitemap.xml`,
  };
}

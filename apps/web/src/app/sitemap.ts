import type { MetadataRoute } from "next";
import { locales } from "@/lib/messages";
import { PUBLIC_PATHS, SITE_URL } from "@/lib/site";


export default function sitemap(): MetadataRoute.Sitemap {
  return PUBLIC_PATHS.flatMap((path) =>
    locales.map((lang) => ({
      url: `${SITE_URL}/${lang}${path}`,
      alternates: { languages: Object.fromEntries(locales.map((l) => [l, `${SITE_URL}/${l}${path}`])) },
    })),
  );
}

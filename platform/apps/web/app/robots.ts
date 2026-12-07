import type { MetadataRoute } from "next";
import { publicSiteUrl, searchIndexingEnabled } from "./seo";
export default function robots(): MetadataRoute.Robots {
  return { rules: { userAgent: "*", allow: "/" },
    ...(searchIndexingEnabled ? { sitemap: `${publicSiteUrl}/sitemap.xml`, host: publicSiteUrl } : {}) };
}

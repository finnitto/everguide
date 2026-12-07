import type { MetadataRoute } from "next";
import { publicSiteUrl, searchIndexingEnabled } from "./seo";
import { localAreas } from "./locations/areas";
export default function sitemap(): MetadataRoute.Sitemap {
  if (!searchIndexingEnabled) return [];
  return ["/", "/guide", "/guide/first-days", "/guide/before-funeral", "/guide/after-funeral", "/grief-support", "/search", "/services", "/locations", ...Object.keys(localAreas).map(area => `/locations/${area}`)].map(path => ({ url: `${publicSiteUrl}${path}` }));
}

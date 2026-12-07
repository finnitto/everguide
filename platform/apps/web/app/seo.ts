/** Search indexing is enabled only for an explicitly configured production build. */
export const publicSiteUrl = "https://waylanta.co.uk";
export const searchIndexingEnabled = process.env.WAYLANTA_SEARCH_INDEXING === "true";
export function canonical(path: string) {
  return searchIndexingEnabled ? { canonical: new URL(path, publicSiteUrl).toString() } : undefined;
}

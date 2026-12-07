import Link from "next/link";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import PublicNav from "../../PublicNav";
import { canonical, searchIndexingEnabled } from "../../seo";

import { localAreas } from "../areas";
type Props = { params: Promise<{ area: string }> };
type Result = { id: number; branch_name: string; town_city: string; postcode: string; distance_miles: number | null };
type Directory = { items: Result[]; total: number; search_location?: { label: string } };
const internalApi = process.env.DIRECTORY_INTERNAL_API_URL || "http://api:8000";
async function findLocations(postcode: string): Promise<Directory | null> {
  try {
    const query = new URLSearchParams({ q: postcode, category: "funeral_director", radius_miles: "10", limit: "12" });
    const response = await fetch(`${internalApi}/api/v1/directory/search?${query}`, { cache: "no-store", signal: AbortSignal.timeout(8000) });
    if (!response.ok) return null;
    return await response.json();
  } catch { return null; }
}
export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { area } = await params; const item = localAreas[area];
  if (!item) return { robots: { index: false, follow: false } };
  const data = await findLocations(item.postcode);
  return { title: `Funeral directors near ${item.name} | Waylanta`,
    description: `Explore funeral directors near ${item.name}, see available details and compare your options at your own pace.`,
    alternates: data?.total ? canonical(`/locations/${area}`) : undefined,
    robots: { index: !!data?.total && searchIndexingEnabled, follow: !!data?.total && searchIndexingEnabled } };
}
export default async function LocalDirectory({ params }: Props) {
  const { area } = await params; const item = localAreas[area]; if (!item) notFound();
  const data = await findLocations(item.postcode);
  return <main className="directory-page"><PublicNav current="directory"/><section className="directory-shell">
    <p className="directory-eyebrow"><span/> LOCAL FUNERAL CARE</p>
    <h1>Funeral directors near {item.name}</h1>
    <p>Explore local options, contact providers and compare their services and available prices. Ask for a written estimate before making a decision.</p>
    <p>Listings are within 10 straight-line miles of the approximate {item.postcode} postcode district centre. The area may include neighbouring towns. Travel distances can be different.</p>
    <p><Link href={`/search?location=${item.postcode}&radius=10`}>See the full search, map and comparison tools →</Link></p>
    {!data ? <p>Local listings are temporarily unavailable. Please try the directory search.</p> : !data.items.length ? <p>No listings are currently available in this search area. Other providers may be available.</p> : <><h2>Local listings</h2><p>Showing {data.items.length} of {data.total} results. Waylanta has not independently recommended these providers; confirm details with them.</p>
      <div className="profile-grid">{data.items.map(result=><article className="listing-card" key={result.id}><h3><Link href={`/provider/${result.id}`}>{result.branch_name}</Link></h3><p>{[result.town_city,result.postcode].filter(Boolean).join(", ")}{result.distance_miles != null ? ` · ${result.distance_miles} miles` : ""}</p><Link href={`/provider/${result.id}`}>View listing →</Link></article>)}</div></>}
    <p><Link href="/locations">Explore other areas</Link></p>
    <p><Link href="/guide/before-funeral">Read guidance about planning a funeral</Link> · <Link href="/grief-support">Find grief support</Link></p>
  </section></main>;
}

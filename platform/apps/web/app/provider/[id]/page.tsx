import type { Metadata } from "next";
import { notFound } from "next/navigation";
import ProfileClient from "./ProfileClient";
import { canonical, searchIndexingEnabled } from "../../seo";

type Props = { params: Promise<{ id: string }> };
type Listing = { branch_name: string; town_city?: string; postcode?: string; provider_name?: string };
const internalApi = process.env.DIRECTORY_INTERNAL_API_URL || "http://api:8000";
async function getListing(id: string): Promise<{ listing: Listing | null; missing: boolean }> {
  if (!/^[1-9]\d*$/.test(id)) return { listing: null, missing: true };
  try {
    const response = await fetch(`${internalApi}/api/v1/directory/branches/${id}`, { cache: "no-store", signal: AbortSignal.timeout(5000) });
    if (response.status === 404) return { listing: null, missing: true };
    if (!response.ok) return { listing: null, missing: false };
    return { listing: await response.json(), missing: false };
  } catch { return { listing: null, missing: false }; }
}
export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { id } = await params;
  const { listing } = await getListing(id);
  if (!listing) return { title: "Funeral director listing | Waylanta", robots: { index: false, follow: false } };
  const place = [listing.town_city, listing.postcode].filter(Boolean).join(", ");
  return { title: `${listing.branch_name}${place ? `, ${place}` : ""} | Waylanta`,
    description: `Contact details and available information for ${listing.branch_name}${place ? ` in ${place}` : ""}. Check services and prices with the provider.`,
    alternates: canonical(`/provider/${id}`), robots: { index: searchIndexingEnabled, follow: searchIndexingEnabled } };
}
export default async function Page({ params }: Props) {
  const { id } = await params;
  const { listing, missing } = await getListing(id);
  if (missing) notFound();
  return <ProfileClient initialBranch={listing as never} />;
}

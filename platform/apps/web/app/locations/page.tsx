import Link from "next/link";
import type { Metadata } from "next";
import PublicNav from "../PublicNav";
import { canonical } from "../seo";
import { localAreas } from "./areas";
import "./locations.css";

export const metadata: Metadata = {
  title: "Find local funeral directors | Waylanta",
  description: "Explore funeral directors near towns and cities in England or search by postcode.",
  alternates: canonical("/locations"),
};
export default function LocationsPage() {
  return <main className="directory-page"><PublicNav current="directory"/><section className="directory-shell local-areas">
    <div className="directory-heading"><div><p className="directory-eyebrow"><span/> LOCAL FUNERAL CARE</p><h1>Explore funeral directors near you</h1><p>Choose an area or search for any town, city or postcode. We’re adding more local pages over time.</p></div></div>
    <p><Link href="/search">Search the full directory →</Link></p>
    <div className="local-area-grid">{Object.entries(localAreas).sort((a,b)=>a[1].name.localeCompare(b[1].name)).map(([id,area])=><Link key={id} className="local-area-link" href={`/locations/${id}`}><span>{area.name}</span><span aria-hidden="true">→</span></Link>)}</div>
    <p>Each local page uses a 10-mile straight-line radius around an approximate postcode district centre, so neighbouring areas can be included. Listings may not cover every provider.</p>
  </section></main>;
}

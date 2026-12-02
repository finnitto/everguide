"use client";

import Link from "next/link";
import { formatPrice, standardServices } from "./ListingPriceSummary";

type ComparedPrice = {
  id: number; service_category: string; service_name: string; fee_type: string;
  amount: string; amount_upper?: string | null; currency: string; price_basis: string;
  verification_label: string; source_url: string; includes?: string[]; excludes?: string[];
};
export type ComparedBranch = {
  id: number; branch_name: string; postcode: string; town_city: string;
  telephone?: string; prices?: ComparedPrice[];
};

export default function ComparePanel({ items, onRemove, returnTo }: { items: ComparedBranch[]; onRemove: (id: number) => void; returnTo: string }) {
  return <section id="compare" className="comparison-panel" aria-labelledby="comparison-title">
    <div className="comparison-heading">
      <p className="directory-eyebrow"><span /> SIDE BY SIDE</p>
      <h2 id="comparison-title">Compare funeral directors</h2>
      <p>{items.length < 2 ? "Select at least one more funeral director to compare." : "Compare the prices recorded for each service. Inclusions and third-party fees can differ."}</p>
    </div>
    <div className="comparison-scroll"><table>
      <thead><tr><th scope="col">Information</th>{items.map(item => <th scope="col" key={item.id}>
        {item.branch_name}<small>{[item.town_city, item.postcode].filter(Boolean).join(", ")}</small>
        <Link href={`/provider/${item.id}?${new URLSearchParams({returnTo})}`}>View profile</Link>
        <button onClick={() => onRemove(item.id)} type="button" aria-label={`Remove ${item.branch_name} from comparison`}>Remove</button>
      </th>)}</tr></thead>
      <tbody>{standardServices.map(service => <tr key={service.category}>
        <th scope="row">{service.label}</th>
        {items.map(item => {
          const rows = (item.prices || []).filter(price => price.service_category === service.category && price.fee_type === "package");
          return <td key={item.id}>{rows.length ? rows.map(row => <div className="comparison-price" key={row.id}>
            <strong>{formatPrice(row)}</strong>
            <small>{row.service_name} · {row.verification_label}</small>
            {!!row.includes?.length && <small>Includes: {row.includes.join(", ")}</small>}
            {!!row.excludes?.length && <small>Excludes: {row.excludes.join(", ")}</small>}
            <a href={row.source_url} target="_blank" rel="noreferrer">View price source ↗</a>
          </div>) : <span className="comparison-missing">Not available</span>}</td>;
        })}
      </tr>)}</tbody>
    </table></div>
    <p className="price-disclaimer">Prices may be unreviewed and may not cover equivalent services or fees. Confirm details and current costs directly with providers.</p>
  </section>;
}

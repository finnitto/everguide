"use client";

import {useEffect, useState} from "react";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
const format = (value: number) => value.toLocaleString("en-GB");
const readable = (value: string) => value.replace(/_/g, " ");

const outcomeKeys = ["auto_approved_published", "enrichment_approved", "exception_review"];
const outcomeLabel: Record<string, string> = {
  auto_approved_published: "Auto-published", enrichment_approved: "Enrichment approved", exception_review: "Exception review",
};
const tone = (key: string) => key === outcomeKeys[0] ? "published" : key === outcomeKeys[1] ? "enriched" : key === outcomeKeys[2] ? "held" : "other";
const reviewable = new Set(["cemetery", "crematorium", "funeral_director_candidate", "direct_cremation_provider", "repatriation_specialist", "woodland_burial"]);
const share = (value: number, total: number) => new Intl.NumberFormat("en-GB", {style: "percent", maximumFractionDigits: 1}).format(total ? value / total : 0);

type Summary = {
  council_venues?: {
    items: {category: string; published: number; draft: number}[];
    totals: {published: number; draft: number};
  };
  items: {category: string; total: number; outcomes: Record<string, number>}[];

};

export default function ServiceCategorySummary({token}: {token: string}) {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    async function refresh() {
      try {
        const response = await fetch(`${API}/api/v1/overture/service-category-summary`, {
          headers: {Authorization: `Bearer ${token}`}, signal: controller.signal,
        });
        if (!response.ok) throw new Error();
        const data = await response.json();
        if (!controller.signal.aborted) {
          setSummary(data);
          setError("");
        }
      } catch {
        if (!controller.signal.aborted) setError("Category counts are unavailable.");
      }
    }
    void refresh();
    const timer = window.setInterval(refresh, 10_000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [token]);

  const total = summary?.items.reduce((sum, row) => sum + row.total, 0) || 0;
  const aggregates = summary?.items.reduce<Record<string, number>>((counts, row) => {
    for (const [key, value] of Object.entries(row.outcomes)) counts[key] = (counts[key] || 0) + value;
    return counts;
  }, {}) || {};

  const council = summary?.council_venues;
  return <>
    {council && <section className="glass-panel exceptions-panel" aria-labelledby="council-venues">
      <div className="section-heading"><div>
        <h2 id="council-venues">Council venue listings</h2>
        <p>Published venues and unpublished drafts. A venue can offer multiple services and counts once in the total.</p>
      </div></div>
      <div className="comparison-scroll"><table className="coverage-outcomes">
        <thead><tr><th>Service</th><th className="coverage-number">Published</th><th className="coverage-number">Unpublished drafts</th></tr></thead>
        <tbody>{council.items.map(row => <tr key={row.category}>
          <th scope="row">{({cemetery: "Cemeteries", crematorium: "Crematoria", woodland_burial: "Natural burial grounds"} as Record<string, string>)[row.category] || readable(row.category)}</th>
          <td className="coverage-number">{format(row.published)}</td><td className="coverage-number">{format(row.draft)}</td>
        </tr>)}</tbody>
        <tfoot><tr><th scope="row">Unique venues</th><td className="coverage-number">{format(council.totals.published)}</td>
          <td className="coverage-number">{format(council.totals.draft)}</td></tr></tfoot>
      </table></div>
    </section>}
    <section className="glass-panel exceptions-panel" aria-labelledby="candidate-categories">
    <div className="section-heading"><div>
      <h2 id="candidate-categories">Overture candidate categories</h2>
      <p>Stored candidate outcomes. Rates use the candidate count for each category.</p>
    </div></div>
    {error && <p role="alert">{error}</p>}
    {!summary && !error && <p role="status">Loading coverage…</p>}
    {summary && <div className="comparison-scroll"><table className="coverage-outcomes">
      <thead><tr><th>Category</th><th className="coverage-number">Candidates</th><th>Stored outcomes</th><th>Review</th></tr></thead>
      <tbody>{summary.items.map(row => {
        const keys = [...outcomeKeys, ...Object.keys(row.outcomes).filter(key => !outcomeKeys.includes(key)).sort()];
        return <tr key={row.category}><th scope="row">{readable(row.category).replace(/\b\w/g, letter => letter.toUpperCase())}</th>
          <td className="coverage-number">{format(row.total)}</td>
          <td><div className="outcome-bar" aria-hidden="true">{keys.filter(key => row.outcomes[key] > 0).map(key =>
            <span key={key} className={tone(key)} style={{flexGrow: row.outcomes[key]}}/>)}</div>
            <ul className="outcome-legend">{keys.filter(key => row.outcomes[key] > 0 || key === outcomeKeys[0]).map(key =>
              <li key={key}><i className={tone(key)} aria-hidden="true"/>{outcomeLabel[key] || readable(key)} {format(row.outcomes[key] || 0)} ({share(row.outcomes[key] || 0, row.total)})</li>)}</ul>
          </td>
          <td>{reviewable.has(row.category) && row.outcomes.exception_review > 0 &&
            <a href={"#exceptions?service=" + row.category}>Open queue</a>}</td>
        </tr>;
      })}</tbody>
      <tfoot><tr><th scope="row">Total</th><td className="coverage-number">{format(total)}</td>
        <td>{outcomeKeys.map(key => <span className="coverage-total" key={key}>{outcomeLabel[key]} {format(aggregates[key] || 0)} ({share(aggregates[key] || 0, total)})</span>)}</td><td/></tr></tfoot>
    </table></div>}
  </section></>;
}

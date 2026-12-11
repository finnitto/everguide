"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import BrandMark from "../../BrandMark";
import "./pricing-modern.css";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

type SourcePermission = {
  id: number;
  provider_id: number;
  provider_name: string;
  source_url: string;
  source_domain: string;
  permission_status: string;
  permission_basis: string;
  permission_reference?: string | null;
  approved_at?: string | null;
};

type WaitingCandidate = {
  candidate_id: number;
  gers_id: string;
  candidate_name: string;
  postcode?: string | null;
  provider_id: number;
  website_url?: string | null;
  last_error?: string | null;
  status: string;
  pages_attempted?: number;
  pages_fetched?: number;
  pages_skipped?: Record<string, number>;
  robots_check_error?: string | null;
  redirects_followed?: number;
  linked_external_pdfs?: number;
  prices_extracted?: number;
  parser_version?: string | null;
  completed_at?: string | null;
};

type PriceEvidence = {
  archive?: {reason:string; actor:string; created_at:string} | null;
  id: number;
  provider_id: number;
  branch_id?: number | null;
  service_category: string;
  service_name: string;
  option_group_id?: string | null;
  option_group_name?: string | null;
  fee_type: string;
  amount: string;
  amount_upper?: string | null;
  currency: string;
  price_basis: string;
  source_name: string;
  source_url: string;
  source_permission_id?: number | null;
  source_retrieved_at: string;
  evidence_sha256: string;
  evidence_excerpt?: string | null;
  review_status: string;
  review_notes?: string | null;
  evidence_payload?: {
    automatic_decision?: { reason?: string; version?: string };
    provenance?: {
      extraction_method?: string;
      verification_status?: string;
      model?: string;
      extraction_confidence?: number;
      parser_version?: string;
      source_format?: string;
      source_page_number?: number | null;
      overture_candidate_id?: number;
      gers_id?: string;
      source_permission_id?: number;
    };
  };
  verification_label?: string;
};

const exceptionReasons: Record<string, string> = {
  source_permission_or_domain: "The price source could not be matched to an approved provider domain.",
  not_a_gbp_package: "This is not a GBP package price covered by the automatic rules.",
  variable_or_zero_price: "This price is variable, a range, or zero.",
  ambiguous_service_or_price: "The service or price needs a closer look.",
  standard_list_not_identified: "The page was not identified as a standardised price list.",
  amount_not_uniquely_supported: "The source quotation does not uniquely support this amount.",
  source_row_not_independently_preserved: "The complete source row could not be independently matched.",
  additional_service_conditions_or_unclear: "The service name is unclear or includes a condition that needs review.",
  additional_service_context_not_confirmed: "The page does not clearly identify this as an additional funeral service.",
  conflicting_service_amounts: "Different amounts or price types were found for this service.",
};

function formatAmount(row: PriceEvidence) {
  const format = (value: string) =>
    new Intl.NumberFormat("en-GB", { style: "currency", currency: row.currency }).format(Number(value));
  if (row.price_basis === "from") return `From ${format(row.amount)}`;
  if (row.price_basis === "range" && row.amount_upper) return `${format(row.amount)}–${format(row.amount_upper)}`;
  return format(row.amount);
}

export default function PricingReviewPage() {
  const [token, setToken] = useState("");
  const [tokenInput, setTokenInput] = useState("");
  const [items, setItems] = useState<PriceEvidence[]>([]);
  const [visibleCount, setVisibleCount] = useState(20);
  const [archiveState, setArchiveState] = useState<"active"|"archived">("active");
  const [selectedPrices, setSelectedPrices] = useState<number[]>([]);
  const [archiveReason, setArchiveReason] = useState("");
  const [archiveBusy, setArchiveBusy] = useState(false);
  const [sourceExpanded, setSourceExpanded] = useState(false);
  const [sources, setSources] = useState<SourcePermission[]>([]);
  const [waitingCandidates, setWaitingCandidates] = useState<WaitingCandidate[]>([]);
  const [recentChecks, setRecentChecks] = useState<WaitingCandidate[]>([]);
  const [sourceProviderId, setSourceProviderId] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [sourceBasis, setSourceBasis] = useState("Provider-owned public website; factual price information only. Review applicable source terms, access restrictions, copyright and database rights before approving extraction and reuse.");
  const [sourceBusy, setSourceBusy] = useState(false);
  const [runningBatch, setRunningBatch] = useState(false);
  const [reprocessingAll, setReprocessingAll] = useState(false);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const apiFetch = useCallback(async (url: string, init: RequestInit = {}) => {
    return fetch(url, {
      ...init,
      headers: {
        ...((init.headers || {}) as Record<string, string>),
        Authorization: `Bearer ${token}`,
      },
    });
  }, [token]);

  const load = useCallback(async () => {
    if (!token) return;
    try {
      const [priceResponse, sourceResponse, queueResponse] = await Promise.all([
        apiFetch(`${API}/api/v1/evidence/pricing?review_status=exceptions&limit=500&archive_state=${archiveState}`),
        apiFetch(`${API}/api/v1/enrichment/sources`),
        apiFetch(`${API}/api/v1/overture/pricing-enrichment/queue?status=awaiting_permission&limit=500`),
      ]);
      const checkResponse = await apiFetch(`${API}/api/v1/overture/pricing-enrichment/queue?status=all&limit=100`);
      const [priceData, sourceData, queueData, checkData] = await Promise.all([
        priceResponse.json(), sourceResponse.json(), queueResponse.json(), checkResponse.json(),
      ]);
      if (!priceResponse.ok) throw new Error(priceData.detail || "Could not load pending price evidence.");
      if (!sourceResponse.ok) throw new Error(sourceData.detail || "Could not load website source permissions.");
      if (!queueResponse.ok) throw new Error(queueData.detail || "Could not load candidates waiting for source approval.");
      if (!checkResponse.ok) throw new Error(checkData.detail || "Could not load recent price checks.");
      setItems(priceData.items || []);
      setSources(sourceData.items || []);
      setWaitingCandidates(queueData.items || []);
      setRecentChecks(checkData.items || []);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load pending price evidence.");
    }
  }, [apiFetch, token, archiveState]);

  useEffect(() => {
    if (token) void load();
  }, [load, token]);

  async function updateArchive() {
    if (!selectedPrices.length || archiveReason.trim().length < 3) return;
    setArchiveBusy(true); setError(""); setNotice("");
    try {
      const response = await apiFetch(`${API}/api/v1/evidence/pricing/archive`, {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({evidence_ids:selectedPrices,action:archiveState==="active"?"archive":"unarchive",reason:archiveReason.trim()})});
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not update the price archive.");
      setNotice(data.message); setSelectedPrices([]); setArchiveReason(""); await load();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not update the price archive."); }
    finally { setArchiveBusy(false); }
  }

  async function decide(row: PriceEvidence, decision: "approved" | "rejected") {
    setBusyId(row.id);
    setError("");
    setNotice("");
    try {
      const response = await apiFetch(`${API}/api/v1/evidence/pricing/${row.id}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          review_status: decision,
          review_notes: decision === "approved"
            ? "Reviewed by a Waylanta reviewer against the cited provider source."
            : "Rule-extracted price was not verified against the cited provider source.",
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not save price decision.");
      setNotice(decision === "approved"
        ? `Price #${row.id} marked verified by Waylanta.`
        : `Price #${row.id} rejected and removed from public display.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save price decision.");
    } finally {
      setBusyId(null);
    }
  }

  async function runNextBatch() {
    setRunningBatch(true);
    setError("");
    setNotice("");
    try {
      const response = await apiFetch(`${API}/api/v1/overture/pricing-enrichment/run-queued?limit=20`, { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Price enrichment is disabled or unavailable.");
      setNotice(data.tasks_dispatched
        ? `Dispatched ${data.tasks_dispatched} price-enrichment tasks. Refresh this page to review results as they complete.`
        : "There are no queued candidates ready for price enrichment.");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not dispatch the next price-enrichment batch.");
    } finally {
      setRunningBatch(false);
    }
  }

  async function reprocessAllEligible() {
    setReprocessingAll(true);
    setError("");
    setNotice("");
    try {
      const response = await apiFetch(`${API}/api/v1/overture/pricing-enrichment/reprocess`, { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not queue eligible candidates for reprocessing.");
      setNotice(data.message || (data.status === "empty"
        ? "No eligible linked Overture candidates need reprocessing."
        : `Tracked reprocessing run #${data.run_id} queued for ${data.candidates_queued} candidates.`));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not queue eligible candidates for reprocessing.");
    } finally {
      setReprocessingAll(false);
    }
  }

  async function registerSource(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSourceBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await apiFetch(`${API}/api/v1/enrichment/sources`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          provider_id: Number(sourceProviderId),
          source_url: sourceUrl.trim(),
          permission_basis: sourceBasis.trim(),
        }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not register the provider source.");
      setNotice(data.message || "Provider source registered for technical screening. Reviewer source approval is still required.");
      setSourceProviderId("");
      setSourceUrl("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not register the provider source.");
    } finally {
      setSourceBusy(false);
    }
  }

  async function approveSource(source: SourcePermission) {
    setSourceBusy(true);
    setError("");
    setNotice("");
    try {
      const response = await apiFetch(`${API}/api/v1/enrichment/sources/${source.id}/approve`, { method: "POST" });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not approve the provider source.");
      setNotice(data.message || "Source approved.");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not approve the provider source.");
    } finally {
      setSourceBusy(false);
    }
  }

  if (!token) {
    return <main className="admin-shell modern-admin login-shell"><div className="login-card glass-panel"><div className="brand-mark"><BrandMark/></div><p className="overline">WAYLANTA / PRICE REVIEW</p><h1>Welcome back.</h1><p>Sign in to review extracted prices and their sources.</p>{error&&<div className="modern-alert error" role="alert">{error}</div>}<form onSubmit={event=>{event.preventDefault();setError("");setToken(tokenInput.trim());}}><label htmlFor="price-review-token">Reviewer token</label><input id="price-review-token" type="password" autoComplete="off" value={tokenInput} onChange={event=>setTokenInput(event.target.value)} placeholder="Enter your reviewer token" required/><button className="modern-btn primary" type="submit">Sign in →</button></form><small>Your token stays in this page’s memory and is cleared when you sign out or reload.</small><Link className="pricing-login-back" href="/admin">← Back to admin</Link></div></main>;
  }

  return (
    <main className="pricing-workspace modern-pricing">
      <aside className="modern-sidebar pricing-sidebar"><Link className="modern-brand" href="/admin"><span className="brand-mark"><BrandMark/></span><span>Waylanta<small>ADMIN WORKSPACE</small></span></Link><span className="nav-label">WORKSPACE</span><nav aria-label="Admin navigation"><Link href="/admin">◫ <span>Overview</span></Link><Link href="/admin#activity">◷ <span>Activity</span></Link><Link href="/admin#exceptions">◇ <span>Review queues</span></Link><Link href="/admin/pricing" className="nav-active">▤ <span>Price review</span></Link></nav><div className="sidebar-footer">Price evidence <small>Directory management</small></div></aside>
      <div className="pricing-main"><div className="pricing-topbar"><span>WORKSPACE <b>/</b> PRICE REVIEW</span><Link href="/admin">← Back to overview</Link></div><div className="pricing-content">
      <header className="admin-header">
        <div>
          <p className="eyebrow">WAYLANTA ADMIN · PRICE EVIDENCE</p>
          <h1>Verify extracted prices</h1>
          <p>Rule extraction is a research aid, not verification. Open the provider source and confirm the service, amount, price basis and any stated inclusions or exclusions before approving.</p>
        </div>
        <div className="provider-actions">
          <button className="primary-button" onClick={() => void reprocessAllEligible()} disabled={reprocessingAll || runningBatch}>
            {reprocessingAll ? "Queueing all eligible candidates…" : "Reprocess all eligible candidates"}
          </button>
          <button className="primary-button" onClick={() => void runNextBatch()} disabled={runningBatch}>
            {runningBatch ? "Queueing batch…" : "Run next price batch (20)"}
          </button>
          <button className="secondary-button" onClick={() => void load()}>Refresh</button>
          <button className="secondary-button" onClick={() => { setToken(""); setTokenInput(""); setItems([]); }}>Sign out</button>
          <Link className="secondary-button" href="/admin">Back to admin</Link>
        </div>
      </header>
      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-success">{notice}</div>}
      <section className="admin-card">
        <div className="card-heading">
          <div>
            <h2>Pending extracted prices</h2>
            <p>These extracts need a closer look. Some may already be visible as unverified; check the provider, service and source before deciding.</p>
          </div>
          <span className="count-chip">{items.length} {archiveState==="active"?"awaiting review":"archived"}</span>
        </div>
        <div className="price-review-view"><label>View <select value={archiveState} onChange={event=>{setArchiveState(event.target.value as "active"|"archived");setSelectedPrices([]);setArchiveReason("");setVisibleCount(20);}}><option value="active">Active prices</option><option value="archived">Archived prices</option></select></label><small>Archiving only hides a price from this review list. It does not approve, reject or change its public visibility.</small></div>
        {items.length === 0 ? (
          <div className="empty-state"><strong>{archiveState==="active"?"No pending prices":"No archived prices"}</strong><p>{archiveState==="active"?"Extracted prices will appear here when eligible candidates complete enrichment.":"Archived price evidence will appear here."}</p></div>
        ) : (
          <><div className="pricing-bulk"><label><input type="checkbox" checked={items.slice(0,visibleCount).every(row=>selectedPrices.includes(row.id))} onChange={event=>setSelectedPrices(event.target.checked?items.slice(0,visibleCount).map(row=>row.id):[])}/> Select all shown</label><span>{selectedPrices.length} selected</span><label className="pricing-sr-only" htmlFor="price-archive-reason">Reason for this action</label><input id="price-archive-reason" value={archiveReason} onChange={event=>setArchiveReason(event.target.value)} placeholder="Reason for this action" maxLength={1000}/><button type="button" className="secondary-button" disabled={archiveBusy||!selectedPrices.length||archiveReason.trim().length<3} onClick={()=>void updateArchive()}>{archiveBusy?"Saving…":archiveState==="active"?"Archive selected":"Restore selected"}</button></div><div className="provider-list">
            {items.slice(0, visibleCount).map((row) => {
              const provenance = row.evidence_payload?.provenance || {};
              return (
                <article className="provider-row price-review-row" key={row.id}>
                  <input type="checkbox" className="price-review-select" aria-label={`Select ${row.service_name} for ${row.source_name}`} checked={selectedPrices.includes(row.id)} onChange={event=>setSelectedPrices(event.target.checked?[...selectedPrices,row.id]:selectedPrices.filter(id=>id!==row.id))}/>
                  <div className="provider-info">
                    <strong>{row.service_name}</strong><span>{row.source_name}</span>
                    {row.archive && <small>Archived by {row.archive.actor}: {row.archive.reason}</small>}
                    {row.option_group_name && <span>Option: {row.option_group_name}</span>}
                    <span>{formatAmount(row)} · {row.service_category.replace(/_/g, " ")} · {row.fee_type.replace(/_/g, " ")}</span>
                    <small>Provider #{row.provider_id} · Branch {row.branch_id ?? "provider-wide"} · Overture candidate #{provenance.overture_candidate_id ?? "not linked"} · GERS {provenance.gers_id ?? "not recorded"}</small>
                    <small>{provenance.extraction_method || "manual capture"} · Parser {provenance.parser_version || "not recorded"} · Confidence {typeof provenance.extraction_confidence === "number" ? `${Math.round(provenance.extraction_confidence * 100)}%` : "not supplied"} · Retrieved {new Date(row.source_retrieved_at).toLocaleString("en-GB")}</small>
                    {provenance.source_format && <small>Source format: {provenance.source_format}{provenance.source_page_number ? ` · PDF page ${provenance.source_page_number}` : ""}</small>}
                    <small>Review needed: {row.review_status === "auto_approved" ? "The automatic check has expired; re-run enrichment to refresh the source." : row.review_notes || exceptionReasons[row.evidence_payload?.automatic_decision?.reason || ""] || "This price has not yet been assessed against the current automatic rules."}</small>
                    <div className="review-note">
                      <strong>Source quotation</strong>
                      <p>“{row.evidence_excerpt || "No quotation supplied"}”</p>
                      <p><strong>Source:</strong> {row.source_name} · permission record #{row.source_permission_id ?? provenance.source_permission_id ?? "not recorded"}</p>
                      <p><strong>Source hash:</strong> {row.evidence_sha256}</p>
                      <a href={row.source_url} target="_blank" rel="noreferrer">Open cited price source ↗</a>
                    </div>
                  </div>
                  <div className="provider-actions price-review-actions">
                    <span className="status-pill status-needs_review">{row.review_status === "requires_update" ? "Source needs updating" : row.review_status === "auto_approved" ? "Automatic check expired" : "Rule-extracted · Not verified"}</span>
                    {archiveState === "active" && <><button className="primary-button" disabled={busyId === row.id} onClick={() => void decide(row, "approved")}>
                      {busyId === row.id ? "Saving…" : "Approve as verified"}
                    </button>
                    <button className="secondary-button" disabled={busyId === row.id} onClick={() => void decide(row, "rejected")}>Reject price</button></>}
                  </div>
                </article>
              );
            })}
            {items.length > 20 && <div className="pricing-pagination"><span>Showing {Math.min(visibleCount, items.length)} of {items.length}</span>{visibleCount < items.length && <button type="button" className="secondary-button" onClick={()=>setVisibleCount(count=>count+20)}>Show more</button>}{visibleCount > 20 && <button type="button" className="secondary-button" onClick={()=>{setVisibleCount(20);setSelectedPrices([]);}}>Show fewer</button>}</div>}
          </div></>
        )}
      </section>
      <section className="admin-card">
        <div className="card-heading">
          <div>
            <h2>Provider website source approvals</h2>
            <p>Rule-based price extraction runs only after an Overture-linked provider website has been technically screened. Overture-supplied first-party URLs are permitted automatically unless explicitly blocked. robots.txt is a crawl instruction, not a licence or permission.</p>
          </div>
          <span className="count-chip">{waitingCandidates.length} waiting for source approval</span>
        </div>
        {waitingCandidates.length > 0 && (
          <div className="provider-list">
            {waitingCandidates.map((candidate) => (
              <article className="provider-row" key={candidate.candidate_id}>
                <div className="provider-info">
                  <strong>{candidate.candidate_name}</strong>
                  <span>Provider #{candidate.provider_id} · Candidate #{candidate.candidate_id} · GERS {candidate.gers_id}</span>
                  <small>{candidate.last_error || "Waiting for a reviewer-approved source."}</small>
                  {candidate.website_url && <a href={candidate.website_url} target="_blank" rel="noreferrer">Open verified provider website ↗</a>}
                </div>
                <button className="secondary-button" disabled={!candidate.website_url || sourceBusy} onClick={() => {
                  setSourceProviderId(String(candidate.provider_id));
                  setSourceUrl(candidate.website_url || "");
                  setSourceExpanded(true);
                }}>Use website for source registration</button>
              </article>
            ))}
          </div>
        )}
        <details className="source-management" open={sourceExpanded} onToggle={event=>setSourceExpanded(event.currentTarget.open)}><summary>Manage website sources <span>{sources.length} registered</span></summary>
        <form className="source-permission-form" onSubmit={(event) => void registerSource(event)}>
          <label>Provider ID
            <input type="number" min="1" required value={sourceProviderId} onChange={(event) => setSourceProviderId(event.target.value)} placeholder="e.g. 123" />
          </label>
          <label>Provider-owned HTTPS website URL
            <input type="url" required value={sourceUrl} onChange={(event) => setSourceUrl(event.target.value)} placeholder="https://www.example-funerals.co.uk" />
          </label>
          <label>Source-use basis for reviewer assessment
            <textarea required value={sourceBasis} onChange={(event) => setSourceBasis(event.target.value)} rows={3} />
          </label>
          <button className="primary-button" type="submit" disabled={sourceBusy || !sourceProviderId || !sourceUrl}>Register and technically screen source</button>
        </form>
        <div className="provider-list">
          {sources.map((source) => (
            <article className="provider-row" key={source.id}>
              <div className="provider-info">
                <strong>{source.provider_name}</strong>
                <span>Provider #{source.provider_id} · {source.source_domain}</span>
                <small>{source.permission_basis}</small>
                <a href={source.source_url} target="_blank" rel="noreferrer">Open registered source ↗</a>
              </div>
              <div className="provider-actions">
                <span className={`status-pill ${source.permission_status === "approved" ? "status-completed" : "status-needs_review"}`}>{source.permission_status.replace(/_/g, " ")}</span>
                {source.permission_status !== "approved" && (
                  <button className="secondary-button" disabled={sourceBusy} onClick={() => void approveSource(source)}>
                    Approve source for price extraction
                  </button>
                )}
              </div>
            </article>
          ))}
          {sources.length === 0 && <p className="empty-state">No provider website sources registered yet.</p>}
        </div>
        </details>
      </section>
      <section className="admin-card">
        <div className="card-heading">
          <div>
            <h2>Recent price checks</h2>
            <p>Fetch results explain whether price pages or PDFs were found, blocked, redirected or parsed. A completed check does not mean its prices are verified.</p>
          </div>
          <span className="count-chip">{recentChecks.length} latest checks</span>
        </div>
        {recentChecks.length === 0 ? (
          <p className="empty-state">No price checks have been recorded yet.</p>
        ) : (
          <div className="provider-list">
            {recentChecks.map((check) => (
              <article className="provider-row" key={check.candidate_id}>
                <div className="provider-info">
                  <strong>{check.candidate_name}</strong>
                  <span>{check.postcode || "Postcode unavailable"} · Candidate #{check.candidate_id}</span>
                  <span>{check.status.replace(/_/g, " ")} · {check.pages_fetched ?? 0} pages fetched of {check.pages_attempted ?? 0} attempted · {check.prices_extracted ?? 0} prices extracted</span>
                  <small>Parser {check.parser_version || "not recorded"} · {check.redirects_followed ?? 0} redirects followed · {check.linked_external_pdfs ?? 0} linked external PDFs checked</small>
                  {Object.keys(check.pages_skipped || {}).length > 0 && (
                    <small>Skipped: {Object.entries(check.pages_skipped || {}).map(([reason, count]) => `${reason.replace(/_/g, " ")} (${count})`).join(" · ")}</small>
                  )}
                  {check.robots_check_error && <small>Robots check: {check.robots_check_error}</small>}
                  {check.last_error && <small>{check.last_error}</small>}
                  {check.completed_at && <small>Checked {new Date(check.completed_at).toLocaleString("en-GB")}</small>}
                </div>
                {check.website_url && <a href={check.website_url} target="_blank" rel="noreferrer">Open source ↗</a>}
              </article>
            ))}
          </div>
        )}
      </section>
      <footer className="admin-footnote">Approval changes only this price evidence record. It does not alter provider identity, branch information or provider publication status.</footer>
      </div></div>
    </main>
  );
}

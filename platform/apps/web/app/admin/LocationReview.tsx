"use client";

import {type FormEvent, useCallback, useEffect, useRef, useState} from "react";
import {useReviewerSession} from "./AdminWorkspace";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
const types = [
  {id: "physical_branch", label: "Physical branch", help: "A location customers can visit."},
  {id: "head_office", label: "Head office", help: "An administrative address."},
  {id: "service_area", label: "Service area", help: "An area served by the business."},
  {id: "unknown", label: "Not confirmed", help: "Evidence does not establish a location type."},
];
type Listing = {id: number; name: string; provider: string; address: string; website?: string;
  review?: {type: string; source_url?: string}};

export default function LocationReview({token, branchId}: {token: string; branchId?: number}) {
  const {rejectToken} = useReviewerSession();
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const pageSize = 12;
  const [page, setPage] = useState(0);
  const [total, setTotal] = useState(0);
  const dialog = useRef<HTMLDialogElement>(null);
  const openNext = useRef(false);
  const [revision, setRevision] = useState(0);
  const [results, setResults] = useState<Listing[]>([]);
  const [selected, setSelected] = useState<Listing>();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const request = useCallback(async (path: string, init?: RequestInit) => {
    const response = await fetch(API + path, {...init, headers: {
      ...init?.headers, Authorization: "Bearer " + token,
    }});
    if (response.status === 401) rejectToken();
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "The request could not be completed.");
    return data;
  }, [token, rejectToken]);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({limit: String(pageSize), offset: String(page * pageSize)});
    if (search) params.set("q", search);
    else if (branchId) params.set("branch_id", String(branchId));
    request("/api/v1/providers/branches/location-worklist?" + params, {signal: controller.signal})
      .then(data => {
        if (controller.signal.aborted) return;
        setTotal(data.count);
        if (!data.items.length && page > 0) {
          setPage(Math.max(0, Math.ceil(data.count / pageSize) - 1));
          return;
        }
        setResults(data.items);
        if (openNext.current || (!search && branchId)) setSelected(data.items[0]);
        openNext.current = false;
      })
      .catch(err => { if (!controller.signal.aborted) setError(err.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [request, branchId, search, page, pageSize, revision]);

  useEffect(() => {
    if (selected && !dialog.current?.open) dialog.current?.showModal();
    if (!selected && dialog.current?.open) dialog.current?.close();
  }, [selected]);

  function changePage(nextPage: number) {
    setSelected(undefined); setError(""); setMessage(""); setLoading(true); setPage(nextPage);
  }

  function find(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (query.trim() === search) return;
    setError(""); setMessage(""); setSelected(undefined); setLoading(true);
    setPage(0);
    setSearch(query.trim());
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected || saving) return;
    const values = new FormData(event.currentTarget);
    const next = (event.nativeEvent as SubmitEvent).submitter?.getAttribute("value") === "next";
    const locationType = String(values.get("location_type"));
    setSaving(true); setMessage(""); setError("");
    try {
      const data = await request("/api/v1/providers/branches/" + selected.id + "/location-review", {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(Object.fromEntries(values)),
      });
      const following = results[results.findIndex(item => item.id === selected.id) + 1];
      setSelected(next ? following : undefined);
      if (next && !following) {
        openNext.current = true;
        if (search || locationType === "unknown") setPage(page + 1);
      }
      setRevision(value => value + 1);
      setMessage(data.message);
    } catch (err) {setError(err instanceof Error ? err.message : "Could not save review.");}
    finally {setSaving(false);}
  }

  return <section className="glass-panel exceptions-panel location-worklist">
    <div className="section-heading"><h2>Review a listing location</h2></div>
    <form className="exception-action" onSubmit={find}>
      <label>Business name or postcode <input type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Search name or postcode" minLength={2} required/></label>
      <button className="modern-btn primary">Find listing</button>
      {search && !branchId && <button type="button" className="modern-btn soft" onClick={() => {
        setQuery(""); setSearch(""); setPage(0); setSelected(undefined); setError(""); setLoading(true);
      }}>Back to worklist</button>}
    </form>
    {message && <p role="status">{message}</p>}{error && <p role="alert">{error}</p>}
    <div>
      <div className="location-review-list">
        <h3>{search ? "Search results" : branchId ? "Linked listing" : "Needs location review"}</h3>
        {loading ? <p role="status">Loading listings…</p> : !results.length ? <p>No listings found.</p> :
          results.map(item => <button key={item.id} type="button" aria-pressed={selected?.id === item.id} disabled={saving}
            onClick={() => {setSelected(item); setMessage(""); setError("");}}>
            <strong>{item.name}</strong><span>{item.address || item.provider}</span>
            <small>{types.find(type => type.id === item.review?.type)?.label || "Not confirmed"}</small>
          </button>)}
      </div>
      {total > pageSize && <nav className="top-actions location-pages" aria-label="Location review pages">
        <button type="button" className="modern-btn soft" onClick={() => changePage(page - 1)} disabled={loading || saving || page === 0}>Previous</button>
        <span role="status">{page * pageSize + 1}–{Math.min(total, (page + 1) * pageSize)} of {total}</span>
        <button type="button" className="modern-btn soft" onClick={() => changePage(page + 1)} disabled={loading || saving || (page + 1) * pageSize >= total}>Next</button>
      </nav>}
      <dialog className="location-evidence-dialog" ref={dialog} aria-labelledby="location-evidence-heading"
        onCancel={event => { event.preventDefault(); if (!saving) setSelected(undefined); }}>
      {selected && <form className="location-evidence-form" key={selected.id} onSubmit={save}>
        <div className="section-heading"><h3 id="location-evidence-heading">{selected.name}</h3>
          <button className="modern-btn soft" type="button" disabled={saving} onClick={() => setSelected(undefined)}>Close</button></div>
        {error && <p role="alert">{error}</p>}
        <p>{selected.provider} · Listing #{selected.id}</p>
        <p>{selected.address || "No directory address recorded."}</p>
        {selected.website && /^https?:\/\//i.test(selected.website) &&
          <a href={selected.website} target="_blank" rel="noreferrer">Open provider website ↗</a>}
        <fieldset><legend>Location type</legend>
          {types.map(type => <label key={type.id}><input type="radio" name="location_type"
            value={type.id} defaultChecked={type.id === (selected.review?.type || "unknown")}/>
            <span>{type.label}<small>{type.help}</small></span></label>)}
        </fieldset>
        <label>Source URL <input type="url" name="source_url" defaultValue={selected.review?.source_url || ""} required/></label>
        <label>Evidence from source <textarea name="evidence_excerpt" minLength={10} rows={2} required/></label>
        <label>Review notes <textarea name="review_notes" minLength={10} rows={2} required/></label>
        <div className="top-actions"><button className="modern-btn primary" disabled={saving}>{saving ? "Saving…" : "Save location review"}</button>
          {!branchId && (results.some((item, index) => item.id === selected.id && index + 1 < results.length) || (page + 1) * pageSize < total) && <button className="modern-btn soft" value="next" disabled={saving}>Save and open next</button>}</div>
      </form>}
      </dialog>
    </div>
  </section>;
}

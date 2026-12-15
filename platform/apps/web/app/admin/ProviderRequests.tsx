"use client";

import { FormEvent, useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
type RequestRow = {id:number; branch_id:number|null; has_account:boolean; is_new_business:boolean; business_name:string; service_category:string; contact_name:string; contact_email:string; contact_telephone:string|null; business_postcode:string|null; business_website:string|null; information:string|null; status:string; created_at:string};

export default function ProviderRequests({ token, initialView = "action" }: { token: string; initialView?: "action" | "all" }) {
  const [rows, setRows] = useState<RequestRow[]>([]);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [view, setView] = useState<string>(initialView);
  const [query, setQuery] = useState("");
  const needsAction = (row: RequestRow) => row.status === "pending" ||
    (row.status === "verified" && row.is_new_business && row.service_category !== "other");
  const filtered = rows.filter(row => (view === "all" || (view === "action" ? needsAction(row) : !needsAction(row))) &&
    [row.business_name, row.business_postcode, row.contact_email].some(value =>
      (value || "").toLowerCase().includes(query.trim().toLowerCase())));

  async function publish(row: RequestRow) {
    setError("");
    try {
      const response = await fetch(`${API}/api/v1/provider-access/requests/${row.id}/publish`, {method:"POST",headers:{Authorization:`Bearer ${token}`}});
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not publish the listing.");
      setRows(current=>current.map(item=>item.id === row.id ? {...item,is_new_business:false,status:"published"} : item));
    } catch(e) {setError(e instanceof Error ? e.message : "Could not publish the listing.");}
  }
  async function verify(event: FormEvent<HTMLFormElement>, row: RequestRow) {
    event.preventDefault(); setError(""); const form = new FormData(event.currentTarget);
    try {
      const online = !row.branch_id && row.service_category === "online_memorial";
      const body = online ? {verification_notes:form.get("verification_notes")} : row.branch_id ? {branch_id:row.branch_id,verification_notes:form.get("verification_notes")} : {address_line_1:form.get("address_line_1"),town_city:form.get("town_city"),postcode:form.get("postcode"),verification_notes:form.get("verification_notes")};
      const response = await fetch(`${API}/api/v1/provider-access/requests/${row.id}/${row.branch_id ? "verify" : online ? "verify-online" : "verify-new"}`, {method:"POST",headers:{"Content-Type":"application/json",Authorization:`Bearer ${token}`},body:JSON.stringify(body)});
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Could not verify request.");
      setRows(current=>current.map(item=>item.id === row.id ? {...item,status:"verified",branch_id:data.branch_id || row.branch_id,is_new_business:!row.branch_id} : item));
    } catch(e) {setError(e instanceof Error ? e.message : "Could not verify request.");}
  }
  useEffect(() => {
    let cancelled = false;
    fetch(`${API}/api/v1/provider-access/requests`, { headers: { Authorization: `Bearer ${token}` } })
      .then(response => { if (!response.ok) throw new Error("Could not load provider requests."); return response.json(); })
      .then(data => { if (!cancelled) { setRows(data.items); setLoaded(true); } })
      .catch(() => { if (!cancelled) setError("Could not load provider requests."); });
    return () => { cancelled = true; };
  }, [token]);
  return <section className="glass-panel exceptions-panel"><div className="section-heading"><div><h2>Registrations and claims</h2><p>Requests do not grant access or publish a listing. Verify the applicant and their connection to the business.</p></div></div>
    <div className="exception-filters">
      <label>Show <select value={view} onChange={event=>setView(event.target.value)}>
        <option value="action">Open requests</option><option value="closed">Other requests</option><option value="all">All requests</option>
      </select></label>
      <label>Search requests <input type="search" value={query} onChange={event=>setQuery(event.target.value)} placeholder="Business, postcode or email"/></label>
    </div>
    {error && <p role="alert">{error}</p>}{!loaded ? (!error && <div role="status" className="modern-empty">Loading requests…</div>) : filtered.length === 0 ? <div className="modern-empty">No requests match this view.</div> : <div className="exception-list">{filtered.map(row => <article className="exception-row" key={row.id}><div className="exception-main"><strong>{row.business_name}</strong><small>{row.service_category.replace(/_/g, " ")} · {row.branch_id ? `Listing ${row.branch_id}` : "New or unlinked business"} · {new Date(row.created_at).toLocaleDateString("en-GB")}</small><p>{row.contact_name} · <a href={`mailto:${row.contact_email}`}>{row.contact_email}</a>{row.contact_telephone ? ` · ${row.contact_telephone}` : ""}</p>{row.business_postcode && <p>{row.business_postcode}</p>}{row.business_website && <p><a href={row.business_website} target="_blank" rel="noreferrer">Business website ↗</a></p>}{row.information && <p>{row.information}</p>}{row.status === "pending" && row.has_account && <form className="exception-action" onSubmit={event=>verify(event,row)}>{!row.branch_id && row.service_category !== "online_memorial" && <><input name="address_line_1" placeholder="Street address" minLength={3} required/><input name="town_city" placeholder="Town or city" minLength={2} required/><input name="postcode" placeholder="Postcode" defaultValue={row.business_postcode || ""} required/></>}<input name="verification_notes" aria-label={`Verification notes for ${row.business_name}`} placeholder="How was authority verified?" minLength={20} required/><button className="modern-btn soft">{row.branch_id ? "Grant branch access" : "Verify and create draft"}</button></form>}{row.status === "verified" && row.is_new_business && row.service_category !== "other" && <button className="modern-btn soft" onClick={()=>publish(row)}>Publish verified listing</button>}</div><span className="modern-status held">{row.status}</span></article>)}</div>}
  </section>;
}

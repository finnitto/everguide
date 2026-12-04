"use client";

import { FormEvent, useState } from "react";
const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
type Branch = {id:number; branch_name:string; town_city:string; postcode:string};
type Provider = {id:number; trading_name:string; branches:Branch[]};

export default function LocationReview({token}:{token:string}) {
  const [query,setQuery]=useState(""); const [results,setResults]=useState<Provider[]>([]); const [message,setMessage]=useState("");
  async function search(event:FormEvent<HTMLFormElement>) {
    event.preventDefault(); setMessage("");
    try {const response=await fetch(`${API}/api/v1/providers?q=${encodeURIComponent(query)}&limit=50`,{headers:{Authorization:`Bearer ${token}`}});if(!response.ok)throw new Error("Could not load listings.");const data=await response.json();setResults(data.items);if(!data.items.length)setMessage("No matching providers found.");}
    catch(e){setMessage(e instanceof Error?e.message:"Could not load listings.");}
  }
  async function save(event:FormEvent<HTMLFormElement>) {
    event.preventDefault();setMessage("");const form=event.currentTarget;const values=new FormData(form);const branch=values.get("branch_id");values.delete("branch_id");
    try {const response=await fetch(`${API}/api/v1/providers/branches/${encodeURIComponent(String(branch))}/location-review`,{method:"POST",headers:{Authorization:`Bearer ${token}`,"Content-Type":"application/json"},body:JSON.stringify(Object.fromEntries(values.entries()))});const data=await response.json();if(!response.ok)throw new Error(typeof data.detail==="string"?data.detail:"Check the review details.");setMessage(data.message);}
    catch(e){setMessage(e instanceof Error?e.message:"Could not save review.");}
  }
  return <section className="glass-panel exceptions-panel"><div className="section-heading"><div><p className="overline">LOCATION ACCURACY</p><h2>Review a listing location</h2><p>Use first-party evidence to distinguish a branch, head office or service area. Unverified locations remain unknown.</p></div></div>
    <form className="exception-action" onSubmit={search}><label>Business name or postcode <input value={query} onChange={e=>setQuery(e.target.value)} minLength={2} required/></label><button className="modern-btn soft">Find listing</button></form>
    {message&&<p role="status">{message}</p>}
    {results.length>0&&<form className="business-form" onSubmit={save}><label>Listing<select name="branch_id" required><option value="">Select a location</option>{results.flatMap(provider=>provider.branches.map(branch=><option key={branch.id} value={branch.id}>{branch.branch_name} · {branch.town_city} {branch.postcode} · #{branch.id}</option>))}</select></label><label>Location type<select name="location_type"><option value="unknown">Not confirmed</option><option value="physical_branch">Physical branch</option><option value="head_office">Head office</option><option value="service_area">Service area</option></select></label><label>Source URL<input type="url" name="source_url" required/></label><label>Evidence from source<input name="evidence_excerpt" minLength={10} required/></label><label>Review notes<input name="review_notes" minLength={10} required/></label><button className="modern-btn soft">Save location review</button></form>}
  </section>;
}

"use client";

import { FormEvent, useEffect, useState } from "react";
import PublicNav from "../../PublicNav";
import "../provider-access.css";
import RecoveryPanel from "./RecoveryPanel";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
type Price = {id:number; service_name:string; service_category:string; fee_type:string; amount:string; status:string};
type Listing = {provider_type:string; id:number; name:string; town:string; postcode:string; status:string; telephone:string|null; email:string|null; website:string|null};

export default function ManageBusiness() {
  const [token, setToken] = useState("");
  const [listings, setListings] = useState<Listing[]>([]);
  const [selected, setSelected] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [prices, setPrices] = useState<Price[]>([]);
  const [category, setCategory] = useState("attended_funeral");
  const [feeType, setFeeType] = useState("package");
  const [reloadPrices, setReloadPrices] = useState(0);
  useEffect(()=>{if(!token || !selected){setPrices([]);return;} let cancelled=false; fetch(`${API}/api/v1/provider-access/my-listings/${encodeURIComponent(selected)}/prices`,{headers:{Authorization:`Bearer ${token}`}}).then(r=>{if(!r.ok)throw new Error();return r.json();}).then(data=>{if(!cancelled)setPrices(data.items);}).catch(()=>{if(!cancelled)setError("Could not load existing prices.");}); return ()=>{cancelled=true;};},[token,selected,reloadPrices]);
  async function signIn(event:FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError("");
    const values = Object.fromEntries(new FormData(event.currentTarget).entries());
    try {
      const response = await fetch(`${API}/api/v1/provider-access/login`, {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(values)});
      if (!response.ok) throw new Error("Sign-in details were not recognised or access has not been approved.");
      const data = await response.json();
      const result = await fetch(`${API}/api/v1/provider-access/my-listings`, {headers:{Authorization:`Bearer ${data.token}`}});
      if (!result.ok) throw new Error("Could not load your listings.");
      const list = await result.json(); setToken(data.token); setListings(list.items); setSelected(String(list.items[0]?.id || "")); setCategory(list.items[0]?.provider_type === "funeral_director" ? "attended_funeral" : "additional_product_service");
    } catch (e) {setError(e instanceof Error ? e.message : "Could not sign in.");}
  }
  async function submit(event:FormEvent<HTMLFormElement>, kind:"contact"|"prices") {
    event.preventDefault(); setError(""); setMessage("");
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form).entries());
    if (kind === "prices" && !values.replaces_price_id) delete values.replaces_price_id;
    try {
      const response = await fetch(`${API}/api/v1/provider-access/my-listings/${encodeURIComponent(selected)}/${kind}`, {method:kind === "contact" ? "PATCH" : "POST",headers:{"Content-Type":"application/json",Authorization:`Bearer ${token}`},body:JSON.stringify(values)});
      const data = await response.json();
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Please check the information and try again.");
      setMessage(data.message); if (kind === "prices") { form.reset(); setCategory(listings.find(row=>String(row.id)===selected)?.provider_type === "funeral_director" ? "attended_funeral" : "additional_product_service"); setFeeType("package"); setReloadPrices(value=>value+1); }
    } catch (e) { setError(e instanceof Error ? e.message : "Could not save the changes."); }
  }
  return <main className="directory-page"><PublicNav current="directory"/><section className="business-shell"><p className="directory-eyebrow">FOR BUSINESSES</p><h1>Manage your listing</h1>
    {error && <p role="alert">{error}</p>}{message && <p role="status">{message}</p>}
    {!token ? <><form className="business-form" onSubmit={signIn}><label>Email<input name="email" type="email" autoComplete="username" required/></label><label>Password<input name="password" type="password" autoComplete="current-password" required/></label><button className="journey-nav-action">Sign in</button></form><RecoveryPanel/></> : <><button onClick={()=>{void fetch(`${API}/api/v1/provider-access/logout`,{method:"POST",headers:{Authorization:`Bearer ${token}`}});setToken("");setListings([]);setSelected("");}}>Sign out</button><label>Listing <select value={selected} onChange={event=>{setSelected(event.target.value);setCategory(listings.find(row=>String(row.id)===event.target.value)?.provider_type === "funeral_director" ? "attended_funeral" : "additional_product_service");}}>{listings.map(row=><option key={row.id} value={row.id}>{row.name} · {row.town} {row.postcode}</option>)}</select></label>{selected && <><h2>Contact information</h2><p>Enter the contact details to display. Leave a field empty to remove it.</p><form key={selected} className="business-form" onSubmit={event=>submit(event,"contact")}><label>Telephone<input name="telephone" type="tel" maxLength={40} defaultValue={listings.find(row=>String(row.id)===selected)?.telephone || ""}/></label><label>Email<input name="email" type="email" maxLength={254} defaultValue={listings.find(row=>String(row.id)===selected)?.email || ""}/></label><label>Website<input name="website" type="url" maxLength={500} defaultValue={listings.find(row=>String(row.id)===selected)?.website || ""}/></label><button className="journey-nav-action">Save contact details</button></form><h2>Submit a price</h2><p>Prices are reviewed before they appear publicly. Include a link to the published price list.</p><form className="business-form" onSubmit={event=>submit(event,"prices")}><label>Service<select name="service_category" value={category} onChange={event=>setCategory(event.target.value)}>{listings.find(row=>String(row.id)===selected)?.provider_type === "funeral_director" && <><option value="attended_funeral">Attended funeral</option><option value="unattended_funeral">Unattended funeral</option><option value="unattended_cremation">Unattended cremation</option><option value="unattended_burial">Unattended burial</option></>}<option value="additional_product_service">Other service</option></select></label><label>Price description<input name="service_name" required maxLength={240}/></label><label>Type<select name="fee_type" value={feeType} onChange={event=>setFeeType(event.target.value)}><option value="package">Package</option><option value="item">Item or service</option><option value="third_party">Third-party fee</option></select></label><label>Replace an existing price (optional)<select name="replaces_price_id" key={`${category}-${feeType}-${selected}`}><option value="">Add a new price</option>{prices.filter(price=>price.service_category===category && price.fee_type===feeType).map(price=><option key={price.id} value={price.id}>{price.service_name} · £{price.amount} · {price.status.replace(/_/g," ")}</option>)}</select></label><label>Amount in pounds<input name="amount" type="number" min="0" step="0.01" required/></label><label className="business-wide">Published price-list URL<input name="source_url" type="url" required/></label><button className="journey-nav-action">Submit for review</button></form></>}</>}
  </section></main>;
}

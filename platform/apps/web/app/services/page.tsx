"use client";

import Link from "next/link";
import ServicePrices, {type ServicePrice} from "./ServicePrices";
import {journeyGroups} from "./journeyGroups";
import "./services.css";
import { FormEvent, useCallback, useEffect, useState } from "react";
import PublicNav from "../PublicNav";
import ResultsMap, {hasCoordinates, type MapPlace} from "../search/ResultsMap";
import LocationType, {type LocationReview} from "../search/LocationType";
import ListingTrust, {type ListingProvenance} from "../search/ListingTrust";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
const importedServiceNotes: Record<string,string> = {
  cemetery: "We may not list every cemetery or burial ground in your area.",
  crematorium: "We may not list every crematorium in your area.",
  woodland_burial: "We may not list every natural burial ground in your area.",
  direct_cremation: "We may not list every direct cremation provider in your area.",
};
type Category = {id:string;label:string};
type Result = MapPlace & {prices?:ServicePrice[];provider_name:string;address_line_1:string;telephone?:string;website?:string;distance_miles?:number|null;location_review?:LocationReview;listing_provenance?:ListingProvenance};

export default function ServicesPage() {
  const [categories,setCategories]=useState<Category[]>([]); const [category,setCategory]=useState("cemetery");
  const [location,setLocation]=useState(""); const [radius,setRadius]=useState("5"); const [items,setItems]=useState<Result[]>([]);
  const [appliedCategory,setAppliedCategory]=useState("cemetery"); const [total,setTotal]=useState(0); const [searched,setSearched]=useState(false); const [busy,setBusy]=useState(false); const [error,setError]=useState(""); const [selected,setSelected]=useState<number|null>(null);
  useEffect(()=>{fetch(`${API}/api/v1/directory/services/categories`).then(r=>{if(!r.ok)throw new Error();return r.json();}).then(data=>setCategories(data.items)).catch(()=>setError("Service categories are temporarily unavailable."));},[]);
  const select=useCallback((id:number)=>{setSelected(id);document.getElementById(`service-${id}`)?.scrollIntoView({behavior:"smooth",block:"nearest"});},[]);
  const runSearch=useCallback(async (place:string,kind:string,distance:string)=>{setBusy(true);setError("");setSearched(true);setAppliedCategory(kind);setSelected(null);try{const params=new URLSearchParams({q:place.trim(),category:kind,radius_miles:distance,limit:"100"});const response=await fetch(kind==="online_memorial" ? `${API}/api/v1/directory/services/online?limit=100` : `${API}/api/v1/directory/search?${params}`);const data=await response.json();if(!response.ok)throw new Error(typeof data.detail==="string"?data.detail:"Could not search for services.");setItems(data.items);setTotal(data.total);}catch(e){setItems([]);setTotal(0);setError(e instanceof Error?e.message:"Could not search for services.");}finally{setBusy(false);}},[]);
  useEffect(()=>{const requested=new URLSearchParams(window.location.search).get("category");const valid=journeyGroups.some(group=>group.choices.some(choice=>choice.id===requested && choice.id!=="funeral_director"));if(valid && requested){setCategory(requested);return;}try{const saved=JSON.parse(sessionStorage.getItem("waylanta-service-search")||"null");if(saved&&typeof saved.location==="string"&&typeof saved.category==="string"&&["2","5","10","25"].includes(saved.radius)){setLocation(saved.location);setCategory(saved.category);setRadius(saved.radius);void runSearch(saved.location,saved.category,saved.radius);}}catch{/* Search remains available without browser storage. */}},[runSearch]);
  function chooseCategory(kind:string, keyboard:boolean){
    setCategory(kind);setError("");setItems([]);setSearched(false);
    window.history.replaceState(null,"",`/services?category=${encodeURIComponent(kind)}#service-search`);
    // Wait until React has rendered the selected category before positioning
    // the form. Do not open the mobile keyboard just by choosing a category.
    window.requestAnimationFrame(()=>window.requestAnimationFrame(()=>{
      const form=document.getElementById("service-search-form");
      if(keyboard){
        const target=document.getElementById(kind==="online_memorial"?"service-category":"service-location");
        target?.focus({preventScroll:true});
      }
      form?.scrollIntoView({behavior:window.matchMedia("(prefers-reduced-motion: reduce)").matches?"auto":"smooth",block:"start"});
    }));
  }
  function search(event:FormEvent<HTMLFormElement>){event.preventDefault();try{sessionStorage.setItem("waylanta-service-search",JSON.stringify({location,category,radius}));}catch{/* Search remains available without browser storage. */}void runSearch(location,category,radius);}
  const label=categories.find(item=>item.id===appliedCategory)?.label || "Local services";
  return <main className="directory-page services-directory"><PublicNav current="services"/><section className="directory-shell"><div className="directory-heading"><div><p className="directory-eyebrow"><span/> LOCAL SUPPORT</p><h1>Find services <em>and places.</em></h1><p>Explore local places and services that may help you arrange a funeral or remember someone. Coverage is developing, so some categories may have few or no listings yet.</p></div></div>
    <section className="service-journeys" aria-labelledby="service-journey-title"><div className="service-journeys-heading"><div><p className="directory-eyebrow"><span/> EXPLORE AT YOUR OWN PACE</p><h2 id="service-journey-title">What are you looking for?</h2></div><p>Choose an area to see the kinds of help available. You can return whenever you need to.</p></div><div className="service-journeys-grid">{journeyGroups.map(group=><article className="service-journey" key={group.id}><span className="service-journey-icon" aria-hidden="true">{group.icon}</span><h3>{group.title}</h3><p>{group.description}</p><div className="service-journey-choices">{group.choices.map(choice=>choice.id==="funeral_director"?<Link href="/search" key={choice.id}>{choice.label} →</Link>:<button type="button" onClick={event=>chooseCategory(choice.id,event.detail===0)} key={choice.id}>{choice.label} →</button>)}</div></article>)}</div></section>
    <section className="service-search-panel" id="service-search" aria-labelledby="service-search-title"><div className="service-search-intro"><div className="service-search-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none"><circle cx="10.75" cy="10.75" r="6.25"/><path d="m15.5 15.5 4 4"/></svg></div><div><p className="service-search-eyebrow">FIND WHAT YOU NEED</p><h2 id="service-search-title">Search services and places</h2><p>{category==="online_memorial"?"Explore online platforms without choosing a location.":"Choose a category and a location to explore your options."}</p></div></div>
    <form id="service-search-form" className="directory-search services-search" onSubmit={search}>{category!=="online_memorial"&&<><label className="sr-only" htmlFor="service-location">Town, city or postcode</label><input id="service-location" placeholder="Town, city or postcode" value={location} onChange={e=>setLocation(e.target.value)} minLength={2} required/></>}{category==="online_memorial"&&<span className="services-search-online-note">Available online · No location needed</span>}<label className="sr-only" htmlFor="service-category">Service category</label><select id="service-category" value={category} onChange={e=>setCategory(e.target.value)}>{categories.map(item=><option key={item.id} value={item.id}>{item.label}</option>)}</select>{category!=="online_memorial"&&<><label className="sr-only" htmlFor="service-radius">Search radius</label><select id="service-radius" value={radius} onChange={e=>setRadius(e.target.value)}><option value="2">Within 2 miles</option><option value="5">Within 5 miles</option><option value="10">Within 10 miles</option><option value="25">Within 25 miles</option></select></>}<button disabled={busy || !categories.length}>{busy?"Searching…":"Find services"} →</button></form>
    <div className="service-search-note"><span aria-hidden="true">i</span><p>{importedServiceNotes[category] || (category==="online_memorial" ? "We show platforms that have joined Waylanta. Other platforms are available." : "We show businesses that have joined Waylanta. Other local options may be available.")}{category!=="online_memorial"&&<> A nearby location does not guarantee that a provider covers your area.</>}</p></div></section>
    {category==="repatriation"&&<p className="service-search-context">Rules and paperwork vary by country. <a href="https://www.gov.uk/guidance/what-to-do-when-someone-dies-abroad" target="_blank" rel="noreferrer">Read GOV.UK guidance on a death abroad ↗<span className="sr-only"> (opens in a new tab)</span></a></p>}
    {category==="memorial_provider"&&<p className="service-search-context">Before ordering a memorial for a grave, check the burial authority’s rules.</p>}
    {category==="online_memorial"&&<p className="service-search-context">Before sharing, check the platform’s costs, privacy and moderation policies, donation arrangements and terms.</p>}
    {error&&<p className="directory-error" role="alert">{error}</p>}{searched&&!error&&<div className="directory-results-heading"><div><h2>{label}</h2><p>{busy?"Searching…":`${total} ${appliedCategory==="online_memorial"?(total===1?"platform":"platforms"):(total===1?"location":"locations")} found`}{total>items.length?` · showing the first ${items.length}`:""}</p><p>Listings depend on available data. Contact the provider to confirm services, access and costs.</p></div></div>}
    {searched&&!busy&&!error&&items.length===0&&<div className="directory-welcome"><h2>No listings found</h2><p>{appliedCategory==="online_memorial"?"There are no online platforms listed yet.":"Try a wider radius or another location. This does not mean there are no services in the area."}</p></div>}
    {items.length>0&&<div className="directory-grid"><div className="directory-list">{items.map(item=><article className="listing-card" id={`service-${item.id}`} key={item.id}><div className="listing-header"><span className="listing-symbol" aria-hidden="true">✳</span><div><p>{label}</p><h3>{item.branch_name}</h3><small>{item.provider_name}</small></div></div>{appliedCategory!=="online_memorial"&&<><div className="listing-address">⌖ {[item.address_line_1,item.town_city,item.postcode].filter(Boolean).join(", ")}{item.distance_miles!=null&&<strong> · {item.distance_miles.toFixed(1)} miles</strong>}</div><LocationType review={item.location_review} branchLabel="Service location"/></>}<ServicePrices prices={item.prices?.slice(0,2)}/><ListingTrust provenance={item.listing_provenance} compact showPriceNote={false}/><div className="listing-actions">{item.telephone&&<a href={`tel:${item.telephone}`}>Call</a>}{item.website&&<a href={item.website} target="_blank" rel="noreferrer">Visit website ↗</a>}<Link href={`/services/${item.id}`}>View details →</Link></div></article>)}</div>{appliedCategory!=="online_memorial"&&<aside className="directory-map-panel"><div className="map-heading"><strong>Explore the area</strong></div>{items.some(hasCoordinates)?<ResultsMap places={items} selected={selected} onSelect={select}/>:<div className="map-empty">No map locations are available.</div>}<p className="map-note">Distances are straight-line estimates. A map point does not confirm visiting arrangements or service coverage.</p></aside>}</div>}
  </section></main>;
}

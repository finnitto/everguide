"use client";

import { FormEvent, useEffect, useState } from "react";
import PublicNav from "../PublicNav";
import Link from "next/link";
import "./provider-access.css";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

export default function BusinessRequestPage() {
  const [state, setState] = useState<"ready" | "sending" | "sent">("ready");
  const [serviceCategory, setServiceCategory] = useState("funeral_director");
  const [error, setError] = useState("");
  const [claim, setClaim] = useState<number | null>(null);
  useEffect(() => { const raw = new URLSearchParams(window.location.search).get("branch"); if (raw && /^\d+$/.test(raw)) setClaim(Number(raw)); }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setState("sending"); setError("");
    const form = new FormData(event.currentTarget);
    try {
      const website = String(form.get("business_website") || "").trim();
      if (website) {
        let parsed: URL;
        try {
          parsed = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(website) ? website : "https://" + website);
          if (!["https:", "http:"].includes(parsed.protocol) || !parsed.hostname.includes(".")
            || parsed.username || parsed.password || /[\s\\]/.test(website) || parsed.href.length > 500) throw new Error();
        } catch {
          throw new Error("Enter a valid business website, such as www.example.com.");
        }
        form.set("business_website", parsed.href);
      } else {
        form.delete("business_website");
      }
      const values = { ...Object.fromEntries(form.entries()), ...(claim ? { branch_id: claim } : {}) };
      const response = await fetch(`${API}/api/v1/provider-access/requests`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(values),
      });
      if (!response.ok) throw new Error(response.status === 429 ? "Too many requests. Please try again later." : "We could not send your request. Please check your details and try again.");
      setState("sent");
    } catch (e) { setError(e instanceof Error ? e.message : "We could not send your request."); setState("ready"); }
  }

  return <main className="directory-page"><PublicNav current="directory"/><section className="business-shell">
    <p className="directory-eyebrow">FOR BUSINESSES</p><h1>Join Waylanta</h1>
    <p>Tell us about your business, whether you are already listed or would like a new listing. We welcome funeral directors and related services.</p><p>Already have an account? <Link href="/business/manage">Sign in to manage your listing</Link>.</p>
    {claim && <p>You are requesting access to listing #{claim}. We will check your connection to the business before granting access.</p>}
    <p>We will use these details to assess your request and contact you about it. Your account will need verification before you can manage a listing; submitting a request does not publish one.</p>
    {state === "sent" ? <div className="business-success" role="status"><h2>Request received</h2><p>Your request has been recorded for review.</p></div> : <form className="business-form" onSubmit={submit}>
      <label>Business name<input name="business_name" maxLength={240} required /></label>
      <label>Type of service<select name="service_category" value={serviceCategory} onChange={e=>setServiceCategory(e.target.value)} required><option value="funeral_director">Funeral director</option><option value="florist">Florist</option><option value="caterer">Caterer</option><option value="memorial_mason">Memorial mason</option><option value="transport">Transport</option><option value="stationery">Printing and stationery</option><option value="musician">Musician</option><option value="audio_visual">Audio, visual and livestreaming</option><option value="hospitality_venue">Hospitality venue</option><option value="repatriation">Repatriation specialist</option><option value="cemetery">Cemetery or burial ground</option><option value="woodland_burial">Woodland or natural burial ground</option><option value="crematorium">Crematorium</option><option value="celebrant">Celebrant</option><option value="online_memorial">Online memorial platform</option><option value="other">Other service</option></select></label>
      <label>Your name<input name="contact_name" maxLength={240} autoComplete="name" required /></label>
      <label>Contact email<input name="contact_email" type="email" maxLength={254} autoComplete="email" required /></label>
      <label className="business-wide">Create a password <span>At least 12 characters</span><input name="password" type="password" minLength={12} maxLength={128} autoComplete="new-password" required /></label>
      <label>Contact telephone <span>Optional</span><input name="contact_telephone" type="tel" maxLength={40} autoComplete="tel" /></label>
      <label>Business postcode <span>Optional</span><input name="business_postcode" maxLength={12} autoComplete="postal-code" /></label>
      <label className="business-wide">Business website <span>{serviceCategory === "online_memorial" ? "Required for online platforms" : "Optional"}</span><input name="business_website" type="text" inputMode="url" autoComplete="url" maxLength={500} placeholder="www.example.com" required={serviceCategory === "online_memorial"} /></label>
      <label className="business-wide">Anything else we should know? <span>Optional</span><textarea name="information" maxLength={2000} rows={4} placeholder="For example, tell us if your business is already listed and which location you would like to claim." /></label>
      {error && <p className="business-wide" role="alert">{error}</p>}
      <button className="journey-nav-action" type="submit" disabled={state === "sending"}>{state === "sending" ? "Sending…" : "Send request"}</button>
    </form>}
  </section></main>;
}

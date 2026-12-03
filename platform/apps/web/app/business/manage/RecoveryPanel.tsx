"use client";

import { FormEvent, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
export default function RecoveryPanel() {
  const [notice, setNotice] = useState("");
  async function submit(event:FormEvent<HTMLFormElement>, endpoint:string) {
    event.preventDefault(); setNotice(""); const form=event.currentTarget;
    try {
      const response=await fetch(`${API}/api/v1/provider-access/${endpoint}`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(Object.fromEntries(new FormData(form).entries()))});
      const data=await response.json();
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Please check the details and try again.");
      setNotice(data.message); form.reset();
    } catch(e) {setNotice(e instanceof Error ? e.message : "Could not complete the request.");}
  }
  return <details><summary>Forgotten your password?</summary><p>Request a recovery code. A reviewer must verify your identity before the code can be shared with you.</p>
    <form className="business-form" onSubmit={event=>submit(event,"recovery-requests")}><label>Account email<input type="email" name="email" required/></label><button className="journey-nav-action">Request recovery</button></form>
    <p>Already have a recovery code? It expires after 30 minutes and can be used once.</p>
    <form className="business-form" onSubmit={event=>submit(event,"recover")}><label>Recovery code<input name="token" autoComplete="off" required minLength={30}/></label><label>New password<input name="password" type="password" autoComplete="new-password" minLength={12} maxLength={128} required/></label><button className="journey-nav-action">Change password</button></form>
    {notice && <p role="status">{notice}</p>}
  </details>;
}

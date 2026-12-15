"use client";
import Link from "next/link";
import {createContext, useCallback, useContext, useState, type ReactNode} from "react";
import BrandMark from "../BrandMark";

const Session = createContext<{token: string; setToken: (value: string) => void; rejectToken: () => void; sessionError: string}>({
  token: "", setToken: () => {}, rejectToken: () => {}, sessionError: "",
});
export function ReviewerSession({children}: {children: ReactNode}) {
  const [token, setToken] = useState("");
  const [sessionError, setSessionError] = useState("");
  const updateToken = useCallback((value: string) => { setSessionError(""); setToken(value); }, []);
  const rejectToken = useCallback(() => { setSessionError("Your reviewer token was rejected or revoked."); setToken(""); }, []);
  return <Session.Provider value={{token, setToken: updateToken, rejectToken, sessionError}}>{children}</Session.Provider>;
}
export const useReviewerSession = () => useContext(Session);

export const adminSections = [
  ["overview", "Overview"], ["exceptions", "Listing review"], ["pricing", "Price review"],
  ["locations", "Location review"], ["provider-requests", "Business access"], ["activity", "Run history"],
  ["jobs", "Jobs"], ["coverage", "Directory coverage"],
] as const;

const navGroups = [
  {label: "Workspace", items: ["overview", "jobs", "activity", "coverage"]},
  {label: "Review", items: ["exceptions", "pricing", "locations", "provider-requests"]},
];

const navIcons: Record<string, string> = {
  overview: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  jobs: "M12 4v10m-4-4 4 4 4-4M5 15v5h14v-5",
  activity: "M3 12h4l3-6 4 12 3-6h4",
  coverage: "M4 20h16M7 16v-4m5 4V5m5 11V9",
  exceptions: "M8 5H5v16h14V5h-3M8 3h8v4H8zM8 12h8m-8 4h5",
  pricing: "M5 3h14v18l-3-2-4 2-4-2-3 2zM9 8h6m-6 4h6m-6 4h3",
  locations: "M20 10c0 6-8 11-8 11S4 16 4 10a8 8 0 1 1 16 0Z M12 8a2 2 0 1 0 0 4 2 2 0 1 0 0-4Z",
  "provider-requests": "M9 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 9v-2a5 5 0 0 1 5-5h4a5 5 0 0 1 5 5v2m2-12 2 2 3-4",
};
export function ReviewerLogin() {
  const [input, setInput] = useState("");
  const {setToken, sessionError} = useReviewerSession();
  return <main className="admin-shell modern-admin login-shell">
    <div className="login-card glass-panel">
      <div className="brand-mark"><BrandMark/></div>
      <h1>Reviewer sign-in</h1>
      <p>Manage listings, price evidence and business access.</p>
      {sessionError && <div className="modern-alert error" role="alert">{sessionError}</div>}
      <form onSubmit={event => {event.preventDefault(); if (input.trim()) setToken(input.trim());}}>
        <label htmlFor="reviewer-token">Reviewer token</label>
        <input id="reviewer-token" type="password" autoComplete="off" required value={input} onChange={event => setInput(event.target.value)}/>
        <button className="modern-btn primary" type="submit">Sign in</button>
      </form>
      <small>Your token stays in memory while you navigate the admin portal. Reloading or signing out clears it.</small>
    </div>
  </main>;
}

export function AdminWorkspace({section, refresh, description, children}: {
  section: string; refresh?: () => void; description?: string; children: ReactNode;
}) {
  const {setToken} = useReviewerSession();
  return <main className="admin-shell modern-admin admin-workspace"><div className="admin-frame">
    <aside className="modern-sidebar">
      <a className="modern-brand" href={section === "pricing" ? "/admin" : "#overview"}><span className="brand-mark"><BrandMark/></span>Waylanta admin</a>
      <nav aria-label="Admin navigation">
        {navGroups.map(group => <div className="workspace-nav-group" key={group.label}>
          <p>{group.label}</p>
          {group.items.map(id => {
            const name = adminSections.find(([key]) => key === id)?.[1];
            const current = id === section;
            const props = {className: current ? "nav-active" : undefined, "aria-current": current ? "page" as const : undefined};
            const content = <><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor"
              strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d={navIcons[id]}/></svg><span>{name}</span></>;
            return id !== "pricing" && section !== "pricing"
              ? <a key={id} href={"#" + id} {...props}>{content}</a>
              : <Link key={id} href={id === "pricing" ? "/admin/pricing" : "/admin#" + id} {...props}>{content}</Link>;
          })}
        </div>)}
      </nav>
    </aside>
    <div className="modern-content">
      <div className="dashboard">
        <header className="workspace-heading">
          <div><h1>{adminSections.find(([id]) => id === section)?.[1]}</h1>
            {description && <p>{description}</p>}</div>
          <div className="top-actions">
            {refresh && <button type="button" className="modern-btn subtle" onClick={refresh}>Refresh</button>}
            <button type="button" className="modern-btn subtle" onClick={() => setToken("")}>Sign out</button>
          </div>
        </header>
        {children}
      </div>
    </div>
  </div></main>;
}

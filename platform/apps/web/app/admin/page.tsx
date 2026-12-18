"use client";
import Link from "next/link";
import {downloadCsv, downloadFile} from "./csv-download";
import ListingEvidenceDrawer from "./ListingEvidenceDrawer";
import CandidatePublicationStatus, {CandidateStageBadges} from "./CandidatePublicationStatus";
import { AdminWorkspace, ReviewerLogin, adminSections, useReviewerSession } from "./AdminWorkspace";
import BrandMark from "../BrandMark";
import ProviderRequests from "./ProviderRequests";
import BusinessRecoveryRequests from "./BusinessRecoveryRequests";
import LocationReview from "./LocationReview";
import ServiceCategorySummary from "./ServiceCategorySummary";
import "../business/provider-access.css";
import "./admin-review.css";

import { useCallback, useEffect, useState } from "react";

import CandidateCorrection, { type CorrectionDecision } from "./CandidateCorrection";
const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
type Candidate = { approved_corrections?:CorrectionDecision|null; correction_available?:boolean; correction_pending?:boolean; correction_values?:Record<string,string|number|null>|null; source_observation_id?:number|null; id:number; provider_id?:number|null; branch_id?:number|null; candidate_name:string; postcode?:string; gers_id:string; outcome:string; listing_status?:"published"|"not_published"; enrichment_approval_action?:{available:boolean;reason?:string|null}; archive?:{reason:string;actor:string;created_at:string}|null; overture_website_url?:string; assessment?:{duplicate_review?:{canonical_candidate_id:number;canonical_gers_id?:string;reason?:string};reasons?:string;publication_gate?:{status?:string;reasons?:string[]}}; first_party_evidence?:{website_url?:string;enrichment_approval?:{status?:string};pricing_enrichment?:{status?:string;last_error?:string;unmatched_prices_skipped?:number};independent_place_identity?:{status?:string;detail?:string;authority?:string;source_url?:string;pages_checked?:number}} };
type Status = { directory_inventory?:{published:number;overture:number;council:number;other:number;drafts:number;publication_holds:number}; feed_schedule_enabled?:boolean; render_jobs_available?:boolean; candidate_count?:number; outcomes?:Record<string,number>; published_providers_from_overture?:number; new_listing_workflow_enabled?:boolean; automatic_enrichment_enabled?:boolean; automatic_publication_enabled?:boolean; council_publication_enabled?:boolean; price_enrichment_enabled?:boolean; feed_enabled?:boolean; feed_schedule?:string; last_feed_check?:{action:string;created_at:string;detail?:{latest_release?:string;release?:string}} };
type Run = { id:number; laptop_run_id?:number; activity_type?:string; first_recorded_at?:string|null; ingestion_method?:string; status:string; created_at?:string|null; started_at?:string|null; completed_at?:string|null; records_received:number; records_processed:number; progress?:{candidates_total?:number;candidates_processed?:number;candidates_percent?:number;prices_queued?:number;prices_terminal?:number;prices_pending?:number;retryable_price_failures?:number;price_outcomes?:Record<string,number>}; outcomes?:(Record<string,number> & {_meta?:{run_type?:string;phase?:string;job_kind?:string;scope?:string};steps?:Record<string,{checked:number;outcomes:Record<string,number>}>}); error_message?:string };

const renderJobLabels = {
 import: "Import Overture data",
 councils: "Discover and publish council venues",
 assessment: "Assess Overture candidates",
 publication: "Run Overture publication checks",
 prices: "Run price enrichment",
 pipeline: "Run the full directory workflow",
};
type RenderJob = keyof typeof renderJobLabels;

const activityDateTime = new Intl.DateTimeFormat("en-GB", {
 day: "numeric",
 month: "short",
 year: "numeric",
 hour: "2-digit",
 minute: "2-digit",
 timeZone: "Europe/London",
 timeZoneName: "short",
});

function ActivityTimestamp({ run }: {run: Run}) {
 function instant(value?: string | null) {
  if (!value) return null;
  const date = new Date(/(?:Z|[+-]\d{2}:\d{2})$/i.test(value) ? value : value + "Z");
  return Number.isNaN(date.getTime()) ? null : date;
 }
 const isRecordedActivity = Boolean(run.activity_type);
 const started = instant(isRecordedActivity ? run.first_recorded_at : run.started_at);
 const finished = instant(isRecordedActivity ? run.created_at : run.completed_at);
 const minutes = started && finished ? Math.floor((finished.getTime() - started.getTime()) / 60_000) : null;
 const duration = minutes == null || minutes < 0 ? null
   : minutes === 0 ? "Under 1 min"
   : minutes < 60 ? minutes + " min"
   : Math.floor(minutes / 60) + "h " + (minutes % 60) + "m";
 if (isRecordedActivity) {
  if (!finished) return null;
  const hasWindow = started && started.getTime() < finished.getTime();
  return <dl className="run-times">
   {hasWindow && <div><dt>First recorded</dt><dd><time dateTime={started.toISOString()}>{activityDateTime.format(started)}</time></dd></div>}
   <div><dt>{hasWindow ? "Last recorded" : "Recorded"}</dt><dd><time dateTime={finished.toISOString()}>{activityDateTime.format(finished)}</time></dd></div>
   {hasWindow && duration && <div><dt>Recorded span</dt><dd>{duration}</dd></div>}
  </dl>;
 }
 return <dl className="run-times">
  <div><dt>Started</dt><dd>{started ? <time dateTime={started.toISOString()}>{activityDateTime.format(started)}</time> : run.status === "queued" ? "Queued" : "Unavailable"}</dd></div>
  <div><dt>Finished</dt><dd>{finished ? <time dateTime={finished.toISOString()}>{activityDateTime.format(finished)}</time> : active(run.status) ? "Pending" : "Unavailable"}</dd></div>
  {duration && <div><dt>Duration</dt><dd>{duration}</dd></div>}
 </dl>;
}

function Icon({name}:{name:string}) {
 const paths:Record<string,React.ReactNode> = {
  grid:<><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></>,
  people:<><circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 12 0v2M16 5a3 3 0 0 1 0 6M17 14a5 5 0 0 1 4 5v1"/></>,
  check:<><circle cx="12" cy="12" r="9"/><path d="m8 12 2.5 2.5L16 9"/></>,
  alert:<><path d="M12 3 2.5 20h19L12 3Z"/><path d="M12 9v5m0 3h.01"/></>,
  clock:<><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
  arrow:<><path d="M5 12h14m-5-5 5 5-5 5"/></>,
  refresh:<><path d="M20 7v5h-5M4 17v-5h5"/><path d="M5 9a8 8 0 0 1 13-3l2 1M19 15a8 8 0 0 1-13 3l-2-1"/></>,
  spark:<><path d="m12 3 1.7 5.3L19 10l-5.3 1.7L12 17l-1.7-5.3L5 10l5.3-1.7L12 3ZM19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16Z"/></>,
  file:<><path d="M6 3h8l4 4v14H6zM14 3v5h5M9 12h6M9 16h6"/></>,
 };
 return <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">{paths[name]||paths.grid}</svg>;
}
const label=(s:string)=>s.replace(/_/g," ");
const locationTypes=[{value:"funeral_director_candidate",label:"Funeral directors"},{value:"direct_cremation_provider",label:"Direct cremation providers"},{value:"repatriation_specialist",label:"Repatriation specialists"},{value:"cemetery",label:"Cemeteries"},{value:"crematorium",label:"Crematoria"},{value:"woodland_burial",label:"Natural burial grounds"}];
const priceStatus=(s?:string)=>s==="completed"?"Check finished · review individual prices":s==="review_required"?"Check finished · source relevance needs review":s==="no_prices_found"?"Check finished · no prices found":label(s||"not requested");
const number=(n?:number)=>new Intl.NumberFormat("en-GB").format(n??0);
const active=(s:string)=>["queued","running","processing","price_enrichment"].includes(s);

export default function AdminPage(){
 const {token} = useReviewerSession();
 return token ? <DirectoryWorkspace/> : <ReviewerLogin/>;
}

function DirectoryWorkspace() {
 const {token, rejectToken} = useReviewerSession();
 const [loadedQueue, setLoadedQueue] = useState(false);
 const [jobSource, setJobSource] = useState<"laptop" | "render">();
 const [renderJob,setRenderJob] = useState<RenderJob>("prices");
 const [renderScope,setRenderScope] = useState<"small"|"england">("small");
 const [historyLimit, setHistoryLimit] = useState(20);
 const [historySource, setHistorySource] = useState<"environment" | "laptop">("environment");
 const [businessListings, setBusinessListings] = useState(false);
 const [section, setSection] = useState("overview");
 const [branchId, setBranchId] = useState<number>();
 useEffect(() => {
  function sync() {
   const [fragment, query] = window.location.hash.slice(1).split("?");
   const params = new URLSearchParams(query);
   setBusinessListings(fragment === "exceptions" && params.get("source") === "business");
   const linkedBranch = Number(params.get("branch"));
   setBranchId(Number.isSafeInteger(linkedBranch) && linkedBranch > 0 ? linkedBranch : undefined);
   const service = params.get("service");
   if (fragment === "exceptions" && locationTypes.some(type => type.value === service)) {
    setServiceTypes([service!]); setQueue("publication"); setArchiveState("active");
    setFilter(""); setReason(""); setReasonMode("include"); setOffset(0); setSelected([]);
   }
   setSection(adminSections.some(([id]) => id === fragment && id !== "pricing") ? fragment : "overview");
  }
  sync();
  window.addEventListener("hashchange", sync);
  return () => window.removeEventListener("hashchange", sync);
 }, []);
 const [status,setStatus]=useState<Status|null>(null); const [runs,setRuns]=useState<Run[]>([]); const [candidates,setCandidates]=useState<Candidate[]>([]);
 const laptopHistory = historySource === "laptop";
 const visibleRuns = runs.filter(run => Boolean(run.laptop_run_id) === laptopHistory);

 const [busy,setBusy]=useState(""); const [error,setError]=useState(""); const [notice,setNotice]=useState(""); const [notes,setNotes]=useState<Record<number,string>>({}); const [duplicateTargets,setDuplicateTargets]=useState<Record<number,string>>({}); const [duplicateReasons,setDuplicateReasons]=useState<Record<number,string>>({});
 const [serviceTypes,setServiceTypes]=useState<string[]>([]); const [queue,setQueue]=useState("enrichment"); const [archiveState,setArchiveState]=useState("active"); const [selected,setSelected]=useState<number[]>([]); const [bulkReason,setBulkReason]=useState(""); const [filter,setFilter]=useState(""); const [reason,setReason]=useState(""); const [reasonMode,setReasonMode]=useState("include"); const [offset,setOffset]=useState(0); const [candidateCount,setCandidateCount]=useState(0);
 const request=useCallback(async(path:string,init:RequestInit={})=>{const response=await fetch(`${API}${path}`,{...init,headers:{...((init.headers||{}) as Record<string,string>),Authorization:`Bearer ${token}`}});if(response.status===401){rejectToken();throw new Error("Your reviewer token was rejected or revoked.");}if(!response.ok){let message="The request could not be completed.";try{const data=await response.json();if(typeof data.detail==="string")message=data.detail;}catch{}throw new Error(message);}return response.json();},[token,rejectToken]);
 const [inspected, setInspected] = useState<Candidate>();
 const selectedRows = candidates.filter(row => selected.includes(row.id));
 useEffect(() => {
  if (section !== "exceptions") setInspected(undefined);
 }, [section]);

 function exportSelected() {
  downloadCsv([
   ["Candidate ID", "Name", "Postcode", "Listing status", "Outcome", "GERS ID", "Source website"],
   ...selectedRows.map(row => [row.id, row.candidate_name, row.postcode, row.listing_status, row.outcome, row.gers_id,
      row.first_party_evidence?.website_url || row.overture_website_url]),
  ], "waylanta-selected-candidates.csv");
 }
 const [exporting, setExporting] = useState(false);
 async function exportQueue() {
  setExporting(true); setError("");
  try {
   const params = new URLSearchParams({queue, q: filter, reason, reason_mode: reasonMode,
    archive_state: archiveState, service_types: serviceTypes.join(","), export_csv: "true"});
   const response = await fetch(API + "/api/v1/overture/candidates?" + params, {
    headers: {Authorization: "Bearer " + token},
   });
   if (response.status === 401) rejectToken();
   if (!response.ok) throw new Error("The listing CSV could not be downloaded.");
   downloadFile(await response.blob(), "waylanta-" + queue + "-" + archiveState + ".csv");
  } catch (error) {
   setError(error instanceof Error ? error.message : "The listing CSV could not be downloaded.");
  } finally {
   setExporting(false);
  }
 }
 const load = useCallback(async (signal?: AbortSignal) => {
  try {
   const reviewPath = "/api/v1/overture/candidates?" + new URLSearchParams({
    queue, limit: "25", offset: String(offset), q: filter, reason, reason_mode: reasonMode,
    archive_state: archiveState, service_types: serviceTypes.join(","),
   });
   const [state, activity, review] = await Promise.all([
    request("/api/v1/overture/status", {signal}),
    request(section === "activity" ? `/api/v1/overture/imports?limit=${historyLimit}&include_activity=true&history_source=${historySource}` : "/api/v1/overture/imports", {signal}),
    section === "exceptions" && !businessListings ? request(reviewPath, {signal}) : null,
   ]);
   if (signal?.aborted) return;
   setStatus(state); setRuns(activity.items || []);
   if (review) { setCandidates(review.items || []); setCandidateCount(review.count || 0); setLoadedQueue(true); }
   setError("");
  } catch (e) {
   if (!signal?.aborted) setError(e instanceof Error ? e.message : "Could not load the workspace.");
  }
 }, [request, section, historyLimit, historySource, businessListings, queue, offset, filter, reason, reasonMode, archiveState, serviceTypes]);
 useEffect(() => {
  const controller = new AbortController();
  const refresh = () => void load(controller.signal);
  refresh();
  const timer = setInterval(refresh, 10_000);
  return () => { controller.abort(); clearInterval(timer); };
 }, [load]);
 async function action(key:string,path:string,body?:object){setBusy(key);setError("");setNotice("");try{const data=await request(path,{method:"POST",...(body?{headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{})});setNotice(data.message||(data.run_id?`Run #${data.run_id} ${data.status}.`:"Request completed."));await load();}catch(e){setError(e instanceof Error?e.message:"Request failed.");}finally{setBusy("");}}
 async function bulkArchive(){if(!selectedRows.length||bulkReason.trim().length<3)return;setBusy("bulk");setError("");setNotice("");try{const data=await request("/api/v1/overture/candidates/archive",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({candidate_ids:selectedRows.map(row=>row.id),queue,action:archiveState==="active"?"archive":"unarchive",reason:bulkReason.trim()})});setNotice(data.message);setSelected([]);setBulkReason("");await load();}catch(e){setError(e instanceof Error?e.message:"The review action failed.");}finally{setBusy("");}}
 function changePage(nextOffset:number) {
   setOffset(nextOffset);
   setSelected([]);
   const queueHeading=document.querySelector<HTMLElement>("#candidate-queue h2");
   queueHeading?.focus({preventScroll:true});
   queueHeading?.scrollIntoView({block:"start"});
 }
 const publication=runs.find(r=>r.ingestion_method==="automatic_publication");
 const enrichment=runs.find(r=>["manual_enrichment_retry","manual_price_retry"].includes(r.ingestion_method||"")&&active(r.status));
 const inventory=status?.directory_inventory;
 const metrics=[
  {title:"Overture candidates",value:status?.candidate_count,icon:"people",hint:"Overture records in this environment",tone:"mint"},
  {title:"Total published listings",value:inventory?.published,icon:"check",tone:"blue",hint:inventory
    ? `${number(inventory.overture)} Overture · ${number(inventory.council)} council${inventory.other ? ` · ${number(inventory.other)} other` : ""}`
    : "Breakdown by listing source"},
  {title:"Unpublished drafts",value:inventory?.drafts,icon:"file",hint:"Locations saved as drafts",tone:"violet"},
  {title:"Publication holds",value:inventory?.publication_holds,icon:"alert",hint:"Overture candidates blocked at publication check. May include drafts.",tone:"amber"},
 ];
 const descriptions: Record<string, string> = {
  overview: "Run directory discovery and open the review tools.",
  exceptions: "Review published listing enrichment or candidates held before publication.",
  locations: "Confirm the type and location of a listing using first-party evidence.",
  "provider-requests": "Review business claims, new registrations and account recovery.",
  jobs: "Start directory jobs and follow their progress in Run history.",
  activity: "Track discovery, enrichment and publication runs.",
  coverage: "Track council venue listings and Overture candidate outcomes.",
 };
 const renderJobsSelected = jobSource === "render" || (jobSource === undefined && Boolean(status?.render_jobs_available));
 return <AdminWorkspace section={section} description={descriptions[section]}
   refresh={["overview","exceptions","activity","jobs"].includes(section) ? () => void load() : undefined}>
   {error&&<div className="modern-alert error" role="alert">{error}</div>}{notice&&<div className="modern-alert success" role="status">{notice}</div>}
   {section === "overview" && <>
   <div className="workspace-shortcuts" aria-label="Common tasks">
     <a href="#exceptions"><strong>Review listings</strong><span>Work through enrichment and publication exceptions</span></a>
     <Link href="/admin/pricing"><strong>Verify prices</strong><span>Check extracts against their source evidence</span></Link>
     <a href="#provider-requests"><strong>Manage business access</strong><span>Review claims, registrations and recovery requests</span></a>
   </div>
   <div className="metric-grid">{metrics.map(m=><article className="metric-card glass-panel" key={m.title}><div className="metric-top"><span>{m.title}</span><span className={`metric-icon ${m.tone}`}><Icon name={m.icon}/></span></div><strong>{m.value == null ? "—" : number(m.value)}</strong><small>{m.hint}</small></article>)}</div>
   <div className="dashboard-grid"><section className="glass-panel workflow-panel"><div className="section-heading"><div><h2>Overture & enrichment</h2><p>Run directory discovery and check automation status.</p></div><span className={`live-badge ${status?.automatic_enrichment_enabled?"on":""}`}><i/> {status?.automatic_enrichment_enabled?"Enrichment on":"Enrichment paused"}</span></div>
    <div className="pipeline-rows"><div><span className="pipeline-icon"><Icon name="refresh"/></span><span><strong>Overture feed</strong><small>{status?.feed_schedule_enabled ? status.feed_schedule : "Scheduling off"}</small></span><span className="pipeline-state">{status?.feed_enabled?"Enabled":"Disabled"}</span></div><div><span className="pipeline-icon"><BrandMark/></span><span><strong>Automatic publication</strong><small>Eligible candidates are assessed before publication</small></span><span className="pipeline-state">{status?.automatic_publication_enabled?"Enabled":"Disabled"}</span></div><div><span className="pipeline-icon"><Icon name="clock"/></span><span><strong>Last feed check</strong><small>{status?.last_feed_check?`${label(status.last_feed_check.action)} · ${new Date(status.last_feed_check.created_at).toLocaleString("en-GB")}`:"No check recorded"}</small></span></div></div>
    <div className="workflow-actions"><a className="modern-btn soft" href="#jobs">Open Jobs</a></div>
   </section></div></>}
   {section === "jobs" && <section className="glass-panel activity-panel directory-jobs">
    <div className="section-heading"><h2>Directory jobs</h2><a className="modern-btn soft" href="#activity">View run history</a></div>
    <div className="history-source" role="group" aria-label="Job execution location">
     <button type="button" className="modern-btn soft" aria-pressed={!renderJobsSelected}
      onClick={() => setJobSource("laptop")}>Laptop workflow</button>
     <button type="button" className="modern-btn soft" aria-pressed={renderJobsSelected}
      onClick={() => setJobSource("render")}>Run on Render</button>
    </div>
    {!renderJobsSelected ?
     <div className="activity-list">
       <article className="activity-row"><span className="activity-icon" aria-hidden="true"><Icon name="refresh"/></span><div className="activity-details"><h3>Import Overture data</h3><small>Check the official England-wide feed and import a new release when one is available.</small></div>
         <button className="modern-btn soft" disabled={!!busy||!status?.feed_enabled} onClick={()=>action("feed","/api/v1/overture/feed/check")}>{busy==="feed"?"Starting…":"Check and import"}</button></article>
       <article className="activity-row"><span className="activity-icon" aria-hidden="true"><Icon name="check"/></span><div className="activity-details"><h3>Publication checks</h3><small>Assess eligible candidates and publish listings that pass.</small></div>
         <button className="modern-btn soft" disabled={!!busy||!status?.automatic_publication_enabled||Boolean(publication&&active(publication.status))} onClick={()=>action("publish","/api/v1/overture/publication/runs")}>{publication&&active(publication.status)?"Checks running":busy==="publish"?"Starting…":"Run publication checks"}</button></article>
       <article className="activity-row"><span className="activity-icon" aria-hidden="true"><Icon name="file"/></span><div className="activity-details"><h3>Enrichment</h3><small>Process waiting candidates and retry eligible records.</small></div>
         <button className="modern-btn soft" disabled={!!busy||!!enrichment||!status?.price_enrichment_enabled} onClick={()=>action("enrich","/api/v1/overture/process")}>{enrichment?"Enrichment running":busy==="enrich"?"Starting…":"Run enrichment"}</button></article>
       {status?.new_listing_workflow_enabled && <article className="activity-row"><span className="activity-icon" aria-hidden="true"><Icon name="refresh"/></span><div className="activity-details"><h3>Find and prepare new listings</h3><small>Run the configured Overture and council discovery workflow.</small></div><button className="modern-btn soft" disabled={!!busy||(!status?.council_publication_enabled&&(!status?.feed_enabled||!status?.automatic_enrichment_enabled))} onClick={()=>action("prepare","/api/v1/overture/feed/prepare-new")}>{busy==="prepare"?"Starting…":"Find and prepare new listings"}</button></article>}
     </div>
    : status?.render_jobs_available ? <form className="activity-row render-job-form" onSubmit={event => {
      event.preventDefault(); void action("render-job","/api/v1/overture/render-jobs",{job:renderJob,scope:renderScope});
    }}>
     <span className="activity-icon" aria-hidden="true"><Icon name="refresh"/></span>
     <div className="activity-details">
      <h3>On-demand directory job</h3>
      <small>Uses this environment’s directory data. Render charges for compute while the job runs.</small>
      <div className="render-job-fields">
     <label>Job <select value={renderJob} onChange={event=>setRenderJob(event.target.value as RenderJob)}>
      {Object.entries(renderJobLabels).map(([value,label])=><option key={value} value={value}>{label}</option>)}
     </select></label>
     <label>Scope <select value={renderScope} onChange={event=>setRenderScope(event.target.value as "small"|"england")}>
      <option value="small">Small batch</option><option value="england">England-wide</option>
     </select></label>
      </div>
     </div>
     <button className="modern-btn soft" type="submit" disabled={!!busy}>{busy==="render-job"?"Starting…":"Start job"}</button>
    </form> : <div className="modern-empty">On-demand Render jobs are unavailable in this environment.</div>}
   </section>}
   {section === "activity" && <section className="glass-panel activity-panel">
    <div className="section-heading"><div>
     <h2>{laptopHistory ? "Laptop processing history" : "Recent activity"}</h2>
     <p>{laptopHistory ? "Imported snapshots of completed laptop runs. Totals describe the laptop database." : "Runs, transfers and publications recorded in this environment."}</p>
    </div><span className="quiet-chip">Auto-refreshes every 10s</span></div>
    <div className="history-source" role="group" aria-label="Run history source">
     <button type="button" className="modern-btn soft" aria-pressed={!laptopHistory}
      onClick={() => {setHistorySource("environment"); setHistoryLimit(20);}}>This environment</button>
     <button type="button" className="modern-btn soft" aria-pressed={laptopHistory}
      onClick={() => {setHistorySource("laptop"); setHistoryLimit(20);}}>Laptop processing history</button>
    </div>
    {visibleRuns.length === 0 ? <div className="modern-empty">{laptopHistory ? "No laptop runs imported yet." : "No activity recorded yet."}</div> :
     <div className="activity-list">{visibleRuns.map(run=>{
   if (run.activity_type) {
    const titles: Record<string,string> = {listing_handoff:"Listing transfers", overture_publication_event:"Overture handoff publications", council_handoff:"Council venue draft transfers", council_publication_event:"Council venue publications"};
    const count = number(run.records_processed);
    const plural = run.records_processed !== 1;
    const isPublication = run.activity_type === "council_publication_event" || run.activity_type === "overture_publication_event";
    const outcome = isPublication
     ? (run.activity_type === "council_publication_event"
       ? (plural ? "council venues published" : "council venue published")
       : (plural ? "Overture listings published" : "Overture listing published"))
     : (run.activity_type === "listing_handoff"
       ? (plural ? "listings transferred" : "listing transferred")
       : (plural ? "drafts transferred" : "draft transferred"));
    return <article className="activity-row" key={`audit-${run.id}`}>
     <span className="activity-icon"><Icon name="check"/></span>
     <div className="activity-details"><strong>{titles[run.activity_type] || "Directory updates"}</strong>
      <ActivityTimestamp run={run}/>
      <small><b>{count} {outcome}</b></small>
     </div>
     <span className="modern-status">Recorded</span>
    </article>;
   }
   if (run.outcomes?._meta?.run_type === "render_job") {
    const metadata=run.outcomes._meta;
    const steps=run.outcomes.steps || {};
    return <article className="activity-row" key={run.id}>
     <span className="activity-icon"><Icon name="refresh"/></span>
     <div className="activity-details">
      <strong>{renderJobLabels[metadata.job_kind as RenderJob] || "Directory job"} <span>· Render #{run.id}</span></strong>
      <ActivityTimestamp run={run}/>
      <small>{metadata.scope === "small" ? "Small batch" : "England-wide"} · {number(run.records_processed)} checked
       {steps.publication && metadata.job_kind === "publication" && <>
        {" · "}<b>{number(steps.publication.outcomes.published)} published</b>
        {" · "}{number(steps.publication.outcomes.held)} held for review
        {steps.publication.outcomes.missing > 0 && ` · ${number(steps.publication.outcomes.missing)} missing`}
       </>}
      </small>
      {metadata.job_kind !== "publication" && Object.entries(steps).map(([step,result])=><small key={step}>{renderJobLabels[step as RenderJob]} · {number(result.checked)} checked
       {Object.entries(result.outcomes).map(([outcome,count])=>` · ${number(count)} ${label(outcome).toLowerCase()}`)}</small>)}
      {run.error_message && <small className="row-error">{run.error_message}</small>}
     </div>
     <span className={`modern-status ${active(run.status)?"running":run.status==="failed"?"failed":""}`}>{label(run.status)}</span>
    </article>;
   }
   const isPilot=run.outcomes?._meta?.run_type==="new_listing_pilot";const isNew=isPilot||run.outcomes?._meta?.run_type==="new_listing_scan";const isPub=run.ingestion_method==="automatic_publication";const isPlace=run.ingestion_method==="council_place_discovery";const isCouncilPublish=run.ingestion_method==="council_venue_publication";const isPrice=run.ingestion_method==="manual_price_retry";const isFull=run.ingestion_method==="manual_enrichment_retry";const title=isCouncilPublish?"Council venue publication":isPlace?"Council place checks":isPilot?"New-listing pilot":isNew?"Find and prepare new listings":isPub?"Publication checks":isPrice?"Price retry":isFull?"Enrichment run":"Overture import";const done=run.progress?.candidates_processed??run.records_processed;const total=run.progress?.candidates_total??run.records_received;const failures=run.progress?.retryable_price_failures??run.progress?.price_outcomes?.failed??0;return <article className="activity-row" key={run.laptop_run_id ? `laptop-${run.id}` : run.id}><span className="activity-icon"><Icon name={isPub?"check":isPrice?"file":"refresh"}/></span><div className="activity-details"><strong>{title} <span>{run.laptop_run_id ? `Laptop #${run.laptop_run_id}` : `#${run.id}`}</span></strong><ActivityTimestamp run={run}/><small>{isNew&&run.outcomes?._meta?.phase?`${label(run.outcomes._meta.phase)} · `:""}{number(done)} / {number(total)} {isCouncilPublish ? "council sources checked" : "candidates checked"}{isPub||isCouncilPublish? <>{(!run.laptop_run_id || run.outcomes?.published != null) && <> · <b>{number(run.outcomes?.published)} published</b></>}{(!run.laptop_run_id || run.outcomes?.held != null) && <> · {number(run.outcomes?.held)} held for review</>}</>:isPlace?` · ${number(run.outcomes?.matched)} matched · ${number(run.outcomes?.unconfirmed)} unconfirmed · ${number(run.outcomes?.check_failed)} unable to check`:""}{(isPrice||isFull||isNew)?` · ${number(run.progress?.prices_terminal)} / ${number(run.progress?.prices_queued)} price checks complete`:""}</small>{run.error_message&&<small className="row-error">{run.error_message}</small>}{!run.laptop_run_id&&(isFull||isPrice)&&failures>0&&<button className="text-action" disabled={!!busy} onClick={()=>action(`retry-${run.id}`,"/api/v1/overture/pricing-enrichment/retry-failed",{source_run_id:run.id,recheck_no_price_sample:false})}>Retry {failures} failed price checks →</button>}{!run.laptop_run_id&&(isFull||isNew)&&(run.progress?.price_outcomes?.no_prices_found??0)>0&&<button className="text-action" disabled={!!busy} onClick={()=>action(`sample-${run.id}`,"/api/v1/overture/pricing-enrichment/retry-failed",{source_run_id:run.id,recheck_no_price_sample:true})}>Recheck sample →</button>}</div>{active(run.status)&&total>0&&<progress aria-label={`${title} progress`} max={total} value={Math.min(done,total)}/>}<span className={`modern-status ${active(run.status)?"running":run.status==="failed"?"failed":run.status==="cancelled"?"cancelled":""}`}>{label(run.status)}</span></article>})}</div>}{historyLimit<100 && visibleRuns.filter(run=>!active(run.status)).length>=historyLimit &&
     <div className="history-more"><button type="button" className="modern-btn soft" onClick={()=>setHistoryLimit(limit=>Math.min(100,limit+20))}>Show older runs</button></div>}</section>
   }
   {section === "exceptions" && <nav className="listing-source-nav" aria-label="Listing sources">
     <a className="modern-btn soft" aria-current={!businessListings ? "page" : undefined} href="#exceptions">Overture candidates</a>
     <a className="modern-btn soft" aria-current={businessListings ? "page" : undefined} href="#exceptions?source=business">Business registrations</a>
   </nav>}
   {section === "exceptions" && businessListings && <ProviderRequests key="listing-registrations" token={token} initialView="all"/>}
   {section === "exceptions" && !businessListings && <section id="candidate-queue" className="glass-panel exceptions-panel"><div className="section-heading"><h2 tabIndex={-1}>Candidate queue</h2><div className="top-actions"><span className="quiet-chip">{number(candidateCount)} {candidateCount === 1 ? "record" : "records"}</span><button className="modern-btn soft" type="button" disabled={exporting} onClick={() => void exportQueue()}>{exporting ? "Preparing CSV…" : "Download filtered CSV"}</button></div></div><div className="exception-filters listing-filters">
    <label>Queue <select value={queue} onChange={e=>{setQueue(e.target.value);setOffset(0);setSelected([]);}}><option value="enrichment">Enrichment review</option><option value="publication">Publication review</option></select></label><div className="location-filter"><span id="location-type-label">Location type</span><details onKeyDown={event=>{
      if(event.key==="Escape" && event.currentTarget.open) {event.currentTarget.open=false;event.currentTarget.querySelector("summary")?.focus();}
    }}><summary aria-labelledby="location-type-label location-type-value"><span id="location-type-value">{serviceTypes.length===0?"All location types":`${serviceTypes.length} selected`}</span></summary><div className="location-filter-options">{locationTypes.map(type=><label key={type.value}><input type="checkbox" checked={serviceTypes.includes(type.value)} onChange={e=>{setServiceTypes(e.target.checked?[...serviceTypes,type.value]:serviceTypes.filter(value=>value!==type.value));setOffset(0);setSelected([]);}}/>{type.label}</label>)}{serviceTypes.length>0&&<button type="button" className="text-action" onClick={()=>{setServiceTypes([]);setOffset(0);setSelected([]);}}>Clear filters</button>}<button type="button" className="modern-btn soft location-filter-done" onClick={event=>{
      const details=event.currentTarget.closest("details");
      if(details){details.open=false;details.querySelector("summary")?.focus();}
    }}>Done</button></div></details></div><label>Reason <select value={reason} onChange={e=>{setReason(e.target.value);setOffset(0);setSelected([]);}}><option value="">All reasons</option><option value="invalid_or_missing_uk_postcode">Invalid or missing postcode</option><option value="overture_first_party_website_unavailable">Website unavailable</option><option value="existing_provider_or_branch_conflict">Possible existing provider or branch</option><option value="place_identity_not_independently_confirmed">Place identity unconfirmed</option></select></label><label>Search <input value={filter} onChange={e=>{setFilter(e.target.value);setOffset(0);setSelected([]);}} placeholder="Name, postcode, ID or reason"/></label>
    <details className="listing-more-filters">
      <summary>More filters{archiveState === "archived" ? " · Archived" : ""}{reason && reasonMode === "exclude" ? " · Excluding reason" : ""}</summary>
      <div><label>View <select value={archiveState} onChange={e=>{setArchiveState(e.target.value);setOffset(0);setSelected([]);}}><option value="active">Active</option><option value="archived">Archived</option></select></label><label>Reason filter <select value={reasonMode} onChange={e=>{setReasonMode(e.target.value);setOffset(0);setSelected([]);}}><option value="include">Show matching</option><option value="exclude">Hide matching</option></select></label></div>
    </details>
   </div>{!loadedQueue?<div className="modern-empty" role="status">{error ? "The queue could not be loaded." : "Loading review queue…"}</div>:candidates.length===0?<div className="modern-empty">No candidates match this view.</div>:<><div className="listing-select-page"><label className="select-all"><input type="checkbox"
     checked={candidates.length > 0 && selectedRows.length === candidates.length}
     onChange={event => setSelected(event.target.checked ? candidates.map(row => row.id) : [])}/>
     Select all on this page</label></div><div className="exception-list">{candidates.map(c=><article className="exception-row" key={c.id}><input className="review-select" type="checkbox" aria-label={`Select ${c.candidate_name}`} checked={selected.includes(c.id)} onChange={e=>setSelected(e.target.checked?[...selected,c.id]:selected.filter(id=>id!==c.id))}/><div className="exception-main"><button type="button" className="candidate-open" aria-haspopup="dialog" onClick={()=>setInspected(c)}>{c.candidate_name}</button><small className="candidate-identity">{c.postcode||"Postcode unavailable"} <span>#{c.id}</span></small>
    {c.listing_status !== "published" && <CandidatePublicationStatus assessment={c.assessment} outcome={c.outcome}/>}
    <details className="candidate-evidence">
      <summary>{c.first_party_evidence?.pricing_enrichment?.status
        ? "Price check " + label(c.first_party_evidence.pricing_enrichment.status) + " · Evidence and IDs"
        : "Evidence and IDs"}</summary>
      <p>GERS <code>{c.gers_id}</code></p>
      {c.listing_status === "published" && c.assessment?.reasons && <p>Enrichment assessment: {label(c.assessment.reasons)}</p>}
      {c.first_party_evidence?.pricing_enrichment?.status && <p>{priceStatus(c.first_party_evidence.pricing_enrichment.status)}{c.first_party_evidence.pricing_enrichment.last_error && " · " + c.first_party_evidence.pricing_enrichment.last_error}</p>}
      {c.archive && <p>Archived by {c.archive.actor}: {c.archive.reason}</p>}
      {c.first_party_evidence?.independent_place_identity && <p>Council evidence: {label(c.first_party_evidence.independent_place_identity.status||"unknown")} · {c.first_party_evidence.independent_place_identity.authority||"Council not confirmed"}{c.first_party_evidence.independent_place_identity.detail && " · " + c.first_party_evidence.independent_place_identity.detail}{c.first_party_evidence.independent_place_identity.source_url && <> · <a href={c.first_party_evidence.independent_place_identity.source_url} target="_blank" rel="noreferrer">View evidence ↗</a></>}</p>}
    </details>
    <div className="candidate-links">
    {c.branch_id && <a className="candidate-location-link" href={"#locations?branch=" + c.branch_id}>Review listing location</a>}
    {(c.first_party_evidence?.website_url||c.overture_website_url)&&<a href={c.first_party_evidence?.website_url||c.overture_website_url} target="_blank" rel="noreferrer">View source website ↗</a>}
    </div>
    {queue==="publication"&&archiveState==="active"&&<CandidateCorrection key={String(c.source_observation_id)+":"+(c.approved_corrections?.revision??0)} candidate={c} busy={!!busy} action={action}/>}{c.enrichment_approval_action?.available&&<div className="exception-action"><input aria-label={`Review notes for ${c.candidate_name}`} placeholder="Add a reason for enrichment approval" value={notes[c.id]||""} onChange={e=>setNotes({...notes,[c.id]:e.target.value})}/><button className="modern-btn soft" disabled={!!busy||!(notes[c.id]||"").trim()} onClick={()=>action(`approve-${c.id}`,`/api/v1/overture/candidates/${c.id}/approve-enrichment`,{review_notes:notes[c.id]})}>Approve enrichment</button></div>}{c.listing_status==="published"&&c.outcome==="exception_review"&&!c.enrichment_approval_action?.available&&c.enrichment_approval_action?.reason&&<p className="review-guidance">{c.enrichment_approval_action.reason}</p>}{c.assessment?.duplicate_review&&<p className="review-guidance">Linked as duplicate of candidate #{c.assessment.duplicate_review.canonical_candidate_id}. {c.assessment.duplicate_review.reason}</p>}{queue==="publication"&&archiveState==="active"&&!c.provider_id&&!c.branch_id&&!c.assessment?.duplicate_review&&<details className="duplicate-review"><summary>Link a confirmed duplicate</summary><p>Keep this candidate’s source record and link it to the candidate that represents the same location. Check the name, address and location first.</p><div className="duplicate-fields"><label>Candidate ID to keep <input type="number" min="1" aria-label={`Candidate ID to keep for ${c.candidate_name}`} value={duplicateTargets[c.id]||""} onChange={e=>setDuplicateTargets({...duplicateTargets,[c.id]:e.target.value})}/></label><label>Reason <input aria-label={`Duplicate reason for ${c.candidate_name}`} value={duplicateReasons[c.id]||""} onChange={e=>setDuplicateReasons({...duplicateReasons,[c.id]:e.target.value})}/></label><button className="modern-btn soft" disabled={!!busy||!duplicateTargets[c.id]||(duplicateReasons[c.id]||"").trim().length<3} onClick={()=>action(`duplicate-${c.id}`,`/api/v1/overture/candidates/${c.id}/resolve-duplicate`,{canonical_candidate_id:Number(duplicateTargets[c.id]),reason:duplicateReasons[c.id]})}>Link duplicate</button></div></details>}</div><CandidateStageBadges assessment={c.assessment} outcome={c.outcome}
      published={c.listing_status==="published"}
      priceCheckStatus={c.first_party_evidence?.pricing_enrichment?.status}
      enrichmentApproved={Boolean(c.first_party_evidence?.enrichment_approval?.status==="auto_approved"
        || c.first_party_evidence?.enrichment_approval?.status==="approved_by_reviewer" || c.outcome==="enrichment_approved")}/></article>)}</div></>}{selectedRows.length > 0 && <form className="listing-bulk-toolbar" aria-label="Selected candidate actions"
      onSubmit={event => {event.preventDefault(); void bulkArchive();}}>
      <span role="status">{selectedRows.length} selected</span>
      <button type="button" disabled={!!busy} className="modern-btn soft" onClick={exportSelected}>Export selected CSV</button>
      <button type="button" disabled={!!busy} className="modern-btn subtle" onClick={() => {setSelected([]); setBulkReason("");}}>Clear selection</button>
      <label>Reason for review action <input value={bulkReason} onChange={event => setBulkReason(event.target.value)}
        placeholder="Required to archive or restore" maxLength={1000}/></label>
      <button type="submit" className="modern-btn soft" disabled={!!busy || bulkReason.trim().length < 3}>
        {archiveState === "active" ? "Archive selected" : "Restore selected"}
      </button>
    </form>}
    <div className="exception-pagination"><button className="modern-btn soft" disabled={offset===0} onClick={()=>changePage(Math.max(0,offset-25))}>Previous</button><span>{candidateCount ? `${offset+1}–${Math.min(offset+25,candidateCount)} of ${candidateCount}` : "No records"}</span><button className="modern-btn soft" disabled={offset+25>=candidateCount} onClick={()=>changePage(offset+25)}>Next</button></div></section>
   }
   {section === "provider-requests" && <><ProviderRequests token={token}/><BusinessRecoveryRequests token={token}/></>}
   {section === "locations" && <LocationReview key={branchId || "worklist"} token={token} branchId={branchId}/>}
   {section === "coverage" && <ServiceCategorySummary token={token}/>}
   {inspected && section === "exceptions" && <ListingEvidenceDrawer key={inspected.id} candidate={inspected}
     request={request} close={() => setInspected(undefined)}/>}
 </AdminWorkspace>;
}

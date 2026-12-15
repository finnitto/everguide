"use client";
import {useEffect, useRef, useState} from "react";
import CandidatePublicationStatus from "./CandidatePublicationStatus";

type Evidence = {
  id: number; candidate_name: string; postcode?: string; gers_id: string;
  outcome: string; listing_status?: string; branch_id?: number | null; overture_website_url?: string;
  first_party_evidence?: {website_url?: string; identity_evidence_status?: string;
  extracted_identity_evidence?: {name?: string; street?: string; town?: string; postcode?: string; telephone?: string}; independent_place_identity?: {
    status?: string; authority?: string; detail?: string; source_url?: string;
  }};
  assessment?: {reasons?: string; publication_gate?: {reasons?: string[]}};
};
type Listing = {name: string; provider: string; address: string; website?: string; review?: {type: string}};
const display = (value?: string) => value?.replace(/_/g, " ") || "Not recorded";

function Source({url, children}: {url?: string; children: string}) {
  return url && /^https?:\/\//i.test(url) ? <a href={url} target="_blank" rel="noreferrer">{children} ↗</a> : null;
}

export default function ListingEvidenceDrawer({candidate, request, close}: {
  candidate: Evidence;
  request: (path: string, init?: RequestInit) => Promise<{items: Listing[]}>;
  close: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [listing, setListing] = useState<Listing>();
  const [pending, setPending] = useState(Boolean(candidate.branch_id));
  const [error, setError] = useState("");

  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);

  useEffect(() => {
    if (!candidate.branch_id) return;
    const controller = new AbortController();
    request("/api/v1/providers/branches/location-worklist?branch_id=" + candidate.branch_id, {signal: controller.signal})
      .then(data => { if (!controller.signal.aborted) setListing(data.items[0]); })
      .catch(() => { if (!controller.signal.aborted) setError("Could not load the linked listing."); })
      .finally(() => { if (!controller.signal.aborted) setPending(false); });
    return () => controller.abort();
  }, [candidate.branch_id, request]);

  const council = candidate.first_party_evidence?.independent_place_identity;
  const extracted = candidate.first_party_evidence?.extracted_identity_evidence;
  const sourceAddress = [extracted?.street, extracted?.town, extracted?.postcode].filter(Boolean).join(", ");
  return <dialog ref={ref} className="listing-drawer" aria-labelledby="evidence-drawer-title"
    onCancel={event => {event.preventDefault(); close();}}>
    <header><div><h2 id="evidence-drawer-title">{candidate.candidate_name}</h2>
      <p>Candidate #{candidate.id}</p></div>
      <button type="button" className="modern-btn soft" autoFocus onClick={close}>Close</button></header>
    <div className="listing-drawer-columns">
      <section><h3>Candidate and source evidence</h3>
        <dl><dt>Candidate postcode</dt><dd>{candidate.postcode || "Not recorded"}</dd>
          <dt>Assessment outcome</dt><dd>{display(candidate.outcome)}</dd>
          <dt>GERS ID</dt><dd><code>{candidate.gers_id}</code></dd></dl>
        {candidate.listing_status === "published"
          ? candidate.assessment?.reasons && <p>{display(candidate.assessment.reasons)}</p>
          : <CandidatePublicationStatus assessment={candidate.assessment} outcome={candidate.outcome}/>}
        <Source url={candidate.first_party_evidence?.website_url || candidate.overture_website_url}>Open source website</Source>
        {extracted && <div className="drawer-council"><h4>Extracted website details</h4>
          <dl><dt>Name</dt><dd>{extracted.name || "Not recorded"}</dd>
            <dt>Address</dt><dd>{sourceAddress || "Not recorded"}</dd>
            <dt>Telephone</dt><dd>{extracted.telephone || "Not recorded"}</dd>
            <dt>Identity check</dt><dd>{display(candidate.first_party_evidence?.identity_evidence_status)}</dd></dl></div>}
        {council && <div className="drawer-council"><h4>Council evidence</h4>
          <p>{display(council.status)}{council.authority && " · " + council.authority}</p>
          {council.detail && <p>{council.detail}</p>}
          <Source url={council.source_url}>Open council evidence</Source></div>}
      </section>
      <section><h3>Linked directory listing</h3>
        {!candidate.branch_id ? <p>No directory listing is linked to this candidate.</p>
          : pending ? <p role="status">Loading listing…</p>
          : error ? <p role="alert">{error}</p>
          : listing ? <><dl><dt>Listing</dt><dd>{listing.name}</dd><dt>Provider</dt><dd>{listing.provider}</dd>
            <dt>Saved address</dt><dd>{listing.address || "Not recorded"}</dd>
            <dt>Location review</dt><dd>{display(listing.review?.type)}</dd></dl>
            <Source url={listing.website}>Open listing website</Source></>
          : <p>The linked listing is unavailable.</p>}
      </section>
    </div>
  </dialog>;
}

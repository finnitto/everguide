type Assessment = {
  reasons?: string;
  duplicate_review?: {canonical_candidate_id: number};
  publication_gate?: {status?: string; reason?: string; reasons?: string[]};
};

const reasonText = (reason: string) => reason.replace(/_/g, " ").trim();

const priceReviewLabels: Record<string, string> = {
  review_required: "Price source needs review",
  failed: "Price check failed",
  blocked: "Price check blocked",
};

export function CandidateStageBadges({assessment, outcome, published, enrichmentApproved, priceCheckStatus}: {
  assessment?: Assessment; outcome: string; published: boolean; enrichmentApproved: boolean; priceCheckStatus?: string;
}) {
  const gate = assessment?.publication_gate;
  const awaitingCheck = gate?.reason === "awaiting_publication_check";
  const duplicate = Boolean(assessment?.duplicate_review);
  const publicationHeld = gate?.status === "held" && !awaitingCheck;
  const assessmentHeld = outcome === "exception_review" && !gate && !published && !duplicate;
  const assessmentLabel = duplicate ? "Duplicate linked" : assessmentHeld ? "Held"
    : outcome === "awaiting_enrichment" ? "Pending"
    : published || enrichmentApproved ? "Assessed" : "Review";
  const listingLabel = published ? "Published" : duplicate ? "Duplicate linked"
    : publicationHeld ? "Held at publication check" : awaitingCheck ? "Awaiting publication check" : "Unpublished";
  const priceReview = published && priceCheckStatus ? priceReviewLabels[priceCheckStatus] : undefined;
  const enrichmentLabel = priceReview || (enrichmentApproved ? "Details approved"
    : assessmentHeld || duplicate ? "Not approved" : "Approval not recorded");

  return <dl className="candidate-statuses" aria-label="Candidate status">
    <dt>Assessment</dt>
    <dd><span className={`modern-status ${assessmentHeld ? "held" : "review-neutral"}`}>{assessmentLabel}</span></dd>
    <dt>Listing</dt>
    <dd><span className={`modern-status ${published ? "published" : publicationHeld ? "held" : "unpublished"}`}>{listingLabel}</span></dd>
    <dt>Enrichment</dt>
    <dd><span className={`modern-status ${priceReview ? "held" : "review-neutral"}`}>{enrichmentLabel}</span></dd>
  </dl>;
}

export default function CandidatePublicationStatus({assessment, outcome}: {
  assessment?: Assessment;
  outcome: string;
}) {
  const gate = assessment?.publication_gate;
  const reasonCodes = (assessment?.reasons || "").split(";").map(reason => reason.trim()).filter(Boolean);
  const reasons = reasonCodes.map(reasonText);
  const blockers = (gate?.reasons?.length ? gate.reasons : [gate?.reason || ""]).map(reasonText).filter(Boolean);
  const duplicate = assessment?.duplicate_review;

  if (duplicate) return <p>Publication outcome: Linked as a duplicate of candidate #{duplicate.canonical_candidate_id}.</p>;
  if (gate?.reason === "awaiting_publication_check") return <p>Awaiting publication check.</p>;
  if (gate?.status === "held") return <p>Held at publication check: {blockers.join("; ") || "reason not recorded"}.</p>;
  if (outcome === "exception_review") return <p>Held at candidate assessment: {reasons.join("; ") || "reason not recorded"}.
    {!gate && " No separate publication check is recorded."}
    {reasonCodes.includes("overture_coordinate_conflict") &&
      " Verify the address and map point against an official source before reassessment."}</p>;
  if (outcome === "awaiting_enrichment") return <p>Awaiting candidate assessment.</p>;
  return <p>{gate?.status ? `Publication check: ${reasonText(gate.status)}.` : "No publication check is recorded."}</p>;
}

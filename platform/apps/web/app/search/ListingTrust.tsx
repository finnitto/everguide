export type ListingProvenance = { listing_source: string; source_release?: string | null; candidate_last_checked_at?: string | null; provider_assessment: string } | null;

export default function ListingTrust({ provenance, compact = false, showPriceNote = true }: { provenance?: ListingProvenance; compact?: boolean; showPriceNote?: boolean }) {
  const assessed = provenance?.candidate_last_checked_at ? new Date(provenance.candidate_last_checked_at) : null;
  const date = assessed && !Number.isNaN(assessed.getTime()) ? assessed.toLocaleDateString("en-GB") : null;
  return <details className={`listing-trust${compact ? " listing-trust-compact" : ""}`}>
    <summary>About this listing</summary>
    <div><p>{provenance?.listing_source === "Overture Places" ? "This listing is based on Overture Places data." : provenance?.listing_source === "Business registration" ? "This listing was submitted by the business. Its map position is approximate, based on its postcode." : "The original listing source is not recorded here."} {provenance?.source_release ? `Overture release: ${provenance.source_release}.` : ""}</p>
      {provenance?.listing_source !== "Business registration" && <p>{date ? `The Overture candidate was last checked on ${date}. This is not a check of every detail.` : "A date for the candidate’s last check is not available."}</p>}
      <p>Waylanta has not independently inspected or recommended this provider. Contact them to confirm their details and services.</p>
      {showPriceNote && <p>Prices may come from the provider’s website or documents. Each price shows its source, retrieval date and review status where available.</p>}
    </div>
  </details>;
}

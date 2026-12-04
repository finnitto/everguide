export type LocationReview = { type: "physical_branch" | "head_office" | "service_area" | "unknown"; source_url?: string | null; reviewed_at?: string | null } | null;

const labels: Record<NonNullable<LocationReview>["type"], string> = {
  physical_branch: "Funeral director branch",
  head_office: "Head office · Check visiting arrangements",
  service_area: "Service-area listing · A local branch is not confirmed",
  unknown: "Location type not confirmed",
};

export default function LocationType({ review, branchLabel }: { review?: LocationReview; branchLabel?: string }) {
  const date = review?.reviewed_at ? new Date(review.reviewed_at) : null;
  return <p className="location-type">{review?.type === "physical_branch" && branchLabel ? branchLabel : labels[review?.type || "unknown"]}{review?.source_url && <> · <a href={review.source_url} target="_blank" rel="noreferrer">Review source ↗</a></>}{date && !Number.isNaN(date.getTime()) && <small> · Checked {date.toLocaleDateString("en-GB")}</small>}</p>;
}

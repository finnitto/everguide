import { useState } from "react";

const fields = [
  { key: "name", label: "Name", maxLength: 240 },
  { key: "address_line_1", label: "Street address", maxLength: 240 },
  { key: "town_city", label: "Town or city", maxLength: 120 },
  { key: "postcode", label: "Postcode", maxLength: 12 },
  { key: "latitude", label: "Latitude", limit: 90 },
  { key: "longitude", label: "Longitude", limit: 180 },
] as const;

type Field = (typeof fields)[number]["key"];
type Values = Partial<Record<Field, string | number | null>>;
export type CorrectionDecision = {
  revision: number;
  fields: Partial<Record<Field, {
    value: string | number;
    original_value: string | number | null;
    source_url: string;
    reason: string;
    reviewer: string;
    reviewed_at: string;
  }>>;
};

export default function CandidateCorrection({ candidate, busy, action }: {
  candidate: {
    id: number;
    source_observation_id?: number | null;
    approved_corrections?: CorrectionDecision | null;
    correction_available?: boolean;
    correction_pending?: boolean;
    correction_values?: Values | null;
  };
  busy: boolean;
  action: (key: string, path: string, body?: object) => Promise<void>;
}) {
  const [values, setValues] = useState<Partial<Record<Field, string>>>({});
  const [source, setSource] = useState("");
  const [reason, setReason] = useState("");
  const decision = candidate.approved_corrections;
  const endpoint = `/api/v1/overture/candidates/${candidate.id}`;

  if (!decision && !candidate.correction_available) return null;

  return <details className="duplicate-review">
    <summary>{decision ? "Source-backed corrections" : "Correct candidate details"}</summary>
    {fields.map(({ key, label }) => {
      const field = decision?.fields[key];
      return field && <p key={key}>
        <strong>{label}</strong> {field.original_value ?? "Missing"} → {field.value}. Reviewed by {field.reviewer} on {field.reviewed_at.slice(0, 10)}. {field.reason}{" "}
        <a href={field.source_url} target="_blank" rel="noreferrer">View evidence</a>
      </p>;
    })}
    {candidate.correction_pending && <button type="button" className="modern-btn soft" disabled={busy}
      onClick={() => action(`reassess-${candidate.id}`, `${endpoint}/reassess-correction`)}>Reassess correction</button>}
    {candidate.correction_available && <form onSubmit={event => {
      event.preventDefault();
      const corrections: Values = {};
      for (const field of fields) {
        const value = values[field.key]?.trim();
        if (value) corrections[field.key] = "limit" in field ? Number(value) : value;
      }
      void action(`correction-${candidate.id}`, `${endpoint}/corrections`, {
        fields: corrections, source_url: source.trim(), reason: reason.trim(), expected_revision: decision?.revision ?? 0,
        expected_source_observation_id: candidate.source_observation_id ?? null,
      });
    }}>
      <p>Enter the changed fields using an official operator or council source. Enter both coordinates to change the map point.</p>
      {fields.map(field => <label key={field.key}>{field.label}
        {candidate.correction_values?.[field.key] != null && <small>Current value {candidate.correction_values[field.key]}</small>}
        <input value={values[field.key] ?? ""} onChange={event => setValues({ ...values, [field.key]: event.target.value })}
          {...("limit" in field ? { type: "number", min: -field.limit, max: field.limit, step: "any" } : { maxLength: field.maxLength })} />
      </label>)}
      <label>Evidence URL <input type="url" value={source} onChange={event => setSource(event.target.value)} required /></label>
      <label>Reason <input value={reason} onChange={event => setReason(event.target.value)} minLength={3} maxLength={1000} required /></label>
      <button className="modern-btn soft" disabled={busy || !Object.values(values).some(value => value.trim())}>Approve correction</button>
    </form>}
  </details>;
}

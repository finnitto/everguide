# Overture classification impact: EC2V investigation

**Snapshot:** 3 December 2026. This is a read-only assessment of the local database at the time of the investigation; counts can change. The earlier two-mile EC2V search returned 34 published funeral-director branches. A narrow read-side safeguard subsequently hid four clearly mismatched results from that search, leaving 30; it did not delete or update the underlying database records.

## Full-candidate classification comparison

The previous classifier at Git `HEAD` and the updated classifier were run against the same raw name, basic category, taxonomy and description inputs used by Overture assessment. Overture URLs were deliberately not used to infer classification. **7,956 candidates** were compared. **Five** had a different service class; their stored assessments matched the previous classifier. All five were linked to branches and providers still marked published as funeral directors at the time of the audit. The directory read-side filter separately hides them from public funeral-director results.

| Candidate | Location | Previous | New rule | Stored outcome at audit |
| --- | --- | --- | --- | --- |
| 6833 Crossbones Graveyard & Garden of Remembrance | SE1 1SD | Funeral director candidate | Cemetery | `auto_approved_published` |
| 6908 Sysoon Incorporated | EC3A 8EP | Funeral director candidate | Directory/comparison | `auto_approved_published` |
| 6979 FuneralExperts.com | E2 8DN | Funeral director candidate | Directory/comparison | `auto_approved_published` |
| 1553 Funeralexperts.com | L2 3YL | Funeral director candidate | Directory/comparison | `auto_approved_published` |
| 6907 Funeral Director Insurance | EC2N 2AT | Funeral director candidate | Insurance service | `auto_approved_published` |

Four occur in the EC2V search; the fifth is the same comparison platform recorded in Liverpool. The classification is based on explicit graveyard or insurance-agency signals and exact, independently checked platform names, not blanket exclusion of all funeral businesses with insurance offerings or links to directories.

Both FuneralExperts branches share provider `423` and each has one linked price-evidence record; the other three affected providers each have one branch and no branch-specific price evidence. None of the five branches had a business-account access grant at the time of the check. These relationships must be checked again before any reconciliation; the read-side safeguard did not remove those records.

This is a **service-class-only simulation**, not a prediction of all outcomes of a full enrichment run. Website availability, robots rules, source evidence, identity/duplicate/location conflicts, settings and the worker version may also affect reassessment. Existing published links do not become safely recategorised or unpublished merely because a candidate's classification changes. The usual all-waiting enrichment endpoint targets awaiting candidates and eligible exceptions, not every published record. Do not run a bulk status mutation on the assumption that it reconciles branch/provider status, shared providers, price evidence and audit history.

The repeatable read-only report is `python -m app.overture_classification_audit` in an API container built from the updated code. It compares stored assessment classes with current rules and reports changes and publication links without updating any records.

## Other location-quality findings

- Integrity Funeral Care's [own contact page](https://www.integrityfuneralcare.co.uk/contact) identifies 71–75 Shelton Street, WC2H 9JQ, as its **head office** and lists branches elsewhere. This is evidence for a head-office classification, not evidence the provider is not a funeral director.
- Eleven Fenix entries appeared in the 30 results after the initial safeguards. Each listed address and linked area page requires separate verification; a service-area page, postcode or central office alone does not establish a walk-in branch. No automated assertion that these entries are incorrect is made.
- Wise Byte, Lastsay, Church Of England Funeral and other ambiguous listings need source-specific review. Similar names or third-party directories alone are insufficient to establish the identity or operating status of a particular branch.

The location-review workflow records a reviewer-labelled `physical_branch`, `head_office`, `service_area` or `unknown` with a source URL, evidence excerpt, notes and audit event. It leaves publication unchanged. Public search and profiles display the assessment and source when present; otherwise location type is explicitly unconfirmed. A reviewer must not classify a location based solely on an Overture category or the presence of coordinates.

## Safe follow-up

1. Review the five changed candidates and any shared branch/provider links, historical evidence and active business claims. Retain their source lineage and avoid changing a provider-wide record because of one branch.
2. Define and test an auditable reconciliation operation that handles candidate, branch, provider, source and price evidence consistently, including reversals and protection against re-publication. Exercise it on a disposable database and review a fresh dry-run before applying it to persistent data.
3. Review location types from verified first-party sources, record the evidence, and retain unknown where evidence is insufficient. Extend exception queues and source refresh as needed; do not equate service coverage or a head office with a staffed local branch.

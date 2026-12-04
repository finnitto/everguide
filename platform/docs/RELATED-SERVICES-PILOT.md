# Related services: initial Overture coverage pilot

The category-aware local-services directory is being introduced separately from funeral-director search. This pilot is **read-only**: no Overture data was imported, no candidate was approved, and no existing listing was changed by the scan.

## Scope and limitations

- Overture Places release `2026-11-18.0`; point bounding box longitude 0.20–0.57, latitude 51.42–51.59, around Thurrock and nearby areas on both sides of the Thames. **This is not the Thurrock administrative boundary.**
- Name and primary-taxonomy keyword signals identify broad **leads**, not verified category matches or suitable funeral-related services. A record may appear in more than one group. Some results are outside Thurrock, and words such as flowers or printing can match unrelated businesses. The category counts are not coverage rates.
- Postcode and website columns mean a syntactically valid UK postcode or a non-empty website field was present; neither was verified. Licence counts indicate known contributor licence values, not proof of accuracy or suitability. Contact details, business identity, duplicates and services have not been reviewed.

| Signal group | Leads | Valid-format UK postcode | Website present | Recognised source licences |
| --- | ---: | ---: | ---: | ---: |
| Florist-related | 207 | 195 | 155 | 207 |
| Printing/stationery-related | 326 | 314 | 270 | 326 |
| Memorial/masonry-related | 22 | 19 | 13 | 22 |
| Cemetery/burial-related | 24 | 20 | 10 | 24 |
| Crematorium-related | 8 | 4 | 4 | 8 |
| Catering/venue-related | 128 | 126 | 83 | 128 |
| Musician/AV-related | 53 | 52 | 41 | 53 |
| Repatriation-related | 1 | 1 | 1 | 1 |

The [raw summary and examples](RELATED-SERVICES-PILOT-2026-11-18.json) includes the exact release, bounds, counts and up to five examples per group. Its example list is not a complete lead list. The name/taxonomy rules and licence check are implemented in `app.related_service_pilot`; run `python -m app.related_service_pilot --release 2026-11-18.0 --bbox 0.20 51.42 0.57 51.59` in an API environment with DuckDB's `httpfs` extension and access to Overture's public S3 data. It does not write to the database.

## Next steps

1. Intersect candidate points with the official Thurrock boundary and measure exact primary/alternate category distributions. Inspect false positives and missed examples before declaring usable counts.
2. The feed now has an **opt-in**, default-disabled expansion for exact primary taxonomy values observed in this pilot: florist, printing service, commercial printer, caterer, musician and two AV categories. It keeps these provider types separate and does not send them through the funeral-price parser. This is not a bounded pilot import: when enabled it expands the next England-wide release intake, subject to the existing workflow and switches. No related-service import has been run. Review the impact below, deduplication and source refresh before enabling it.
3. Extend the model and user journey for national online memorial services, service coverage and non-geographic businesses without inventing an address. Add category-specific price and accessibility information only where evidence supports it.

The exact-taxonomy expansion also changes classification of some **existing** candidates when assessed with the flag enabled. A read-only comparison of 7,956 stored assessments found 62 differences: 30 florist, 9 printing/stationery, 6 musician, 10 catering and 2 AV, plus the five cemetery/directory/insurance differences documented in [the EC2V audit](OVERTURE-CLASSIFICATION-IMPACT-EC2V.md). Eight affected records were linked to published providers and branches; a published link is not the same as current public visibility. This simulation does not change stored data and does not predict the full effect of a website or publication reassessment. Use `python -m app.overture_classification_audit --include-related` for a fresh comparison. The standard audit without that flag evaluates the existing five-record correction only.

## Implementation update

Woodland and natural burial now have a separate directory search. Clearly named woodland burial locations are included without classifying every cemetery as woodland. Online memorial platforms use a national, non-geographic listing and search, without a postcode or map marker. A business can apply to be listed; an administrator must verify its authority and publish the draft separately. These workflows do not imply endorsement.

Businesses in related categories can submit a specific service price with a source; a human review is required before it appears in their profile. The current form supports fixed prices only; coverage areas, accessibility details, starting prices and price ranges need additional evidence and implementation. No related-service records have been imported by this change.

A new `--thurrock` option intersects the bounding-box leads with the official ONS boundary and reports primary-taxonomy distributions. It remains a bounded, read-only signal scan, not a verified provider count.

## ONS-boundary pilot result

A read-only repeat for release `2026-11-18.0` intersected points within the original bounding box with the official ONS Thurrock polygon. This is the intersection of those two areas, not a completeness assessment. Broad name/taxonomy leads were: florists 55, printing/stationery 71, memorial/masonry 5, cemetery/burial 4, crematorium 1, catering/venues 34, musician/AV 11, repatriation 0. These are unverified leads, not publishable counts; categories may overlap.

The result illustrates why more checking is needed: memorial matches include war memorials, and the sole crematorium match is named for a location in Leatherhead despite its mapped point falling inside the boundary. A valid-format postcode or ONS point alone does not prove a business, its category or location. For the florist group, 12 leads have primary taxonomy `florist` and 35 `flowers_and_gifts_store`; for printing, 40 are `printing_service` and 8 `commercial_printer`; for catering, 25 are `caterer`. Taxonomy is still not proof of funeral-specific service. No automatic bulk recategorisation or import was performed.

## Controlled import and publication — 4 December 2026

A bounded, ONS-polygon-checked import of release `2026-11-18.0` created 92 new candidates (run 121) and updated no existing GERS records. The England-wide related-services switch remains disabled. Classification conflicts between explicit funeral-director names and related-service taxonomy are sent to exception review.

| Outcome | Count |
| --- | ---: |
| Published | 2 |
| Approved for enrichment; publication held | 25 |
| Exception review | 65 |

The published listings are Thurrock Florist and Go Print Hub. Publication runs 122 and 123 applied the normal postcode, source, location and duplicate safeguards and additional pilot category-name, website-title and conflicting-area checks. The 25 enrichment-approved candidates held at publication have overlapping reasons: 20 category evidence, 13 website identity, two postcode format, two website-area conflict and one supplier/service conflict. Among the 65 exceptions, 53 had unavailable Overture websites, with other overlapping postcode and identity-conflict reasons. An exception does not prove a business is unsuitable.

The check is conservative and only corroborates a category with the name and source page title; it does not independently inspect or endorse a provider. A post-assessment sample showed a printing-equipment supplier, vehicle-wrap businesses, unrelated website and conflicting area signals among the leads. Those findings make an automatic England-wide expansion premature. Improve category-specific first-party extraction, review held cases, reconcile the 62 pre-existing classification changes and measure coverage before expansion.

The related-service pilot importer prepares a manifest with `python -m app.related_service_import prepare --file PATH` and applies it with `python -m app.related_service_import apply --file PATH`. Both stages check the bounded area and ONS polygon; existing GERS IDs are skipped. Its related-service flag is process-local.

## Website-check improvements and retry — 4 December 2026

Website and price checks now distinguish a confirmed missing robots.txt (HTTP 404 or 410) from access-denied, rate-limit and server failures, which remain blocked. A missing file means no robots rules were found; it is not independent confirmation of ownership or permission. The website check records the HTTP status and whether rules were found.

The checker also captures bounded first-party structured data for explicitly typed related businesses when a name, postcode and same-host URL are present. For the pilot, the website type, candidate name and full postcode must all agree before that structured evidence can satisfy the category and identity gates. Other publication checks still apply. A recheck of 27 approved pilot sites found no qualifying structured evidence, so no listing was released by this new rule.

Six pilot exceptions previously blocked solely at the robots.txt HTTP 404 step were retried under run 127, with audit records. Two became enrichment-approved; four remain exceptions: two redirected to another domain and two returned HTTP 404 for the actual webpage. One of the two newly approved candidates passed the separate publication checks and was published as Excel Caterers (run 128). Run 129 refreshed the remaining publication holds.

Current pilot totals: 3 published, 26 approved for enrichment but held from publication, and 63 exceptions. The related-service England-wide import remains disabled.

## Quality and operational follow-up — 4 December 2026

Related-service pilot candidates now use the related classification rules when individually retried or manually approved for enrichment, even while the England-wide related-services switch remains disabled. This scope derives from the stored, audited pilot import run; it does not enable national ingestion or bypass the separate publication checks. Potential duplicate holds compare normalised postcode as well as normalised business name, so spacing and letter case do not bypass the hold. No existing candidate is merged or deleted by this check.

The website extractor can also use specific service descriptions on a same-host structured business entity with a name and postcode; generic business descriptions and printing-equipment suppliers remain insufficient. A recheck of 26 enrichment-approved pilot sites recorded 26 successful checks and found no qualifying structured entity; no listing was released through this rule. The [classification reconciliation report](CLASSIFICATION-RECONCILIATION-2026-12-04.json) records 62 proposed changes: 54 unlinked candidates for evidence-led reassessment and eight linked listings for individual review. The report is read-only and does not assert that a new classification is correct.

## Reconciliation follow-up

The original 62-record comparison produced 54 unlinked candidates suitable for evidence-led reassessment and eight linked listings requiring individual review. One linked record was reconciled: candidate 786 / provider 187 changed from `memorial_provider` to `musician`, preserving its published status, based on Overture's musician taxonomy and the [provider's own funeral-singer website](https://www.funeralsinger.net/). The provider had one branch, no other linked Overture candidate and no business access grant. Audit events retain the before/after and source. The [follow-up report](CLASSIFICATION-RECONCILIATION-AFTER-2026-12-04.json) has 61 differences remaining: 54 unlinked and seven linked. In particular, a conflicting florist taxonomy on a funeral-director name remains a review signal, not grounds for silently changing the provider.

Two pilot duplicate groups have matching names, postcodes and telephone numbers, but conflicting source coordinates: Sign and Prints candidates 7986/7998, and British Event Catering candidates 8021/8032. The latter also share a website. They remain held until the location evidence is resolved; no GERS record was deleted, merged or selected as a canonical location. The postcode-normalisation safeguard covers spacing and case variations but does not establish that two similarly named businesses are identical.

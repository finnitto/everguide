# Waylanta workflow diagrams

> **Current working-tree note — 11 December 2026:** This document contains historical snapshots. For the current implementation, source policy, local pilot results, outstanding work and milestones use the [technical requirements](TECHNICAL-REQUIREMENTS.md) and [product requirements](PRODUCT-REQUIREMENTS.md). Historical job counts, links, dates and configuration below are not current runtime guarantees.


**Code baseline:** `cce39a2`, 3 December 2026. Diagrams describe implemented paths and their boundaries, not an assurance that an optional runtime switch is enabled or that every provider has complete data. For requirements and future milestones see [Technical requirements](TECHNICAL-REQUIREMENTS.md).

## 1. Family support and checklist

```mermaid
flowchart TD
    A[Family visits Waylanta] --> B{Choose what helps}
    B --> C[Practical guide: first days, funeral, later]
    B --> D[Grief and family support]
    B --> E[Find funeral directors]
    C --> F[Optional checklist]
    F --> G[Tick applicable steps]
    G --> H[(Browser local storage)]
    F --> I[Open related guidance]
    I --> J[Relevant section and highlight]
    J --> K[Return to checklist]
```

Checklist data is specific to the browser and device. The user can clear it; browser storage may be unavailable. Guidance links and national rules require editorial review.

## 2. Search, compare and contact

```mermaid
flowchart TD
    A[Enter postcode, district or place] --> B[Resolve search location]
    B -->|Location found| C[Search published branches by radius]
    B -->|Not resolved| D[Internal text-match fallback]
    C --> E[Results, map and available prices]
    D --> E
    E --> F[Open branch profile]
    F --> G[Return to retained search]
    E --> H[Select up to three branches]
    H --> I[Compare service prices, sources and contact details]
    I --> J[Print or return later in same browser]
    I --> K[Confirm current price and inclusions with provider]
```

The public directory currently serves funeral-director branches. Business-registration map positions use approximate postcode centroids; results and price information depend on available data.

## 3. Overture intake, assessment and publication

```mermaid
flowchart TD
    A[Official Overture release] --> B[Import candidates and provenance]
    B --> C[Assess category, identity, location and duplicates]
    C -->|Missing data or material issue| D[Await enrichment or exception review]
    C -->|Clearly ineligible| E[Excluded]
    C -->|Eligible| F[Candidate approved for enrichment]
    D --> G[Check Overture-supplied URLs and reassess]
    G -->|Issue unresolved| D
    G -->|Eligible| F
    F --> H{Publication enabled and gates passed?}
    H -->|Yes| I[Publish provider and branch]
    H -->|No| J[Hold or remain unpublished]
```

Enrichment approval is not proof that prices were found and does not itself publish a provider. Overture is the automated intake source; verified business registration is the separate path in diagram 5. Companies House is excluded from the current Overture assessment workflow.

## 4. Website and price enrichment

```mermaid
flowchart TD
    A[Eligible URL-bearing Overture candidate] --> B[Validate first-party identity, HTTPS, public network and robots]
    B -->|Unsafe, blocked, unavailable or uncertain| C[Record outcome or exception]
    B -->|Allowed| D[Bounded HTML and linked text-PDF retrieval]
    D --> E[Deterministic extraction and source evidence]
    E --> F{Narrow automatic price rules met?}
    F -->|Yes| G[Auto-approved with expiry and distinct label]
    F -->|No| H[Pending evidence / review]
    H --> I{Evidence type and decision}
    I -->|Rule-extracted and eligible for display| J[Public: unverified label]
    I -->|Reviewer approves| K[Public: reviewed against source]
    I -->|Rejected, withdrawn or expired| L[Hidden]
    G --> M[Subsequent checks and expiry can hide stale prices]
```

No OpenAI calls are required. Scanned PDFs are not OCR'd. Each extraction outcome and retry scope is distinct from candidate or publication status. The admin tracks queued and terminal work; a terminal outcome may be no price, blocked or failed.

## 5. Business registration and existing-listing claim

```mermaid
flowchart TD
    A[Business submits request and account credentials] --> B{Existing published branch?}
    B -->|Claim| C[Claim references that branch]
    B -->|New business| D[Request without Overture match]
    C --> E[Reviewer independently checks business and authority]
    D --> E
    E -->|Unresolved or competing claim| F[Remain pending for investigation]
    E -->|Verified claim| G[Grant account access to that branch]
    E -->|Verified new business| H[Create account access and draft listing]
    H --> I{Supported category and postcode checks pass?}
    I -->|Reviewer publishes eligible England funeral director| J[Public listing with business-registration provenance]
    I -->|Other category or unresolved check| K[Draft / future category workflow]
    G --> L[Sign in and manage granted branch]
    H --> L
```

Verification is a reviewer action, not automatic ownership proof. The account can edit branch contact details; its management scope does not automatically extend to other branches. Claim and registration do not by themselves change public publication status.

## 6. Business price submission and replacement

```mermaid
flowchart TD
    A[Verified business signs in] --> B[Select authorised branch]
    B --> C[Submit fixed GBP price and source URL]
    C --> D[Pending business-submitted evidence; not public]
    D --> E{Reviewer decision}
    E -->|Reject / needs update| F[Not publicly approved]
    E -->|Approve| G[Public reviewed price]
    B --> H[Select existing branch price to replace]
    H --> C
    H --> I[Previous price remains public while replacement pending]
    I -->|Replacement approved| J[Previous evidence superseded and hidden; audit retained]
```

The submitted service category and fee type must match the price being replaced. Provider-wide price records are not replaced through this branch-specific flow. The current form does not cover every price basis or full profile editing.

## 7. Account recovery

```mermaid
flowchart TD
    A[Person requests recovery with account email] --> B[Generic response; no account existence disclosed]
    B --> C[Reviewer independently verifies account holder]
    C --> D[Issue one-time code, valid 30 minutes]
    D --> E[Reviewer shares code through a secure channel]
    E --> F[Person enters code and new password]
    F --> G[Consume code and revoke existing sessions]
    G --> H[Sign in again]
```

Delivery is manual; no automatic email service is configured. Verification and secure delivery procedures are in [Business account operations](BUSINESS-ACCOUNT-OPERATIONS.md).

## 8. Administrative controls and audit

```mermaid
flowchart LR
    A[Reviewer bearer credential] --> B[Admin portal / protected API]
    B --> C[Overture runs and exceptions]
    B --> D[Price evidence review]
    B --> E[Business claims and recovery]
    C --> F[(Audit events and run state)]
    D --> F
    E --> F
    G[Business session] --> H[Granted branch contact and price submission]
    H --> F
```

These are different authentication and authorisation paths. Current reviewer authentication is a single permission tier, not a complete role-based access model.

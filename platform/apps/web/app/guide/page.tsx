import { canonical } from "../seo";
import Link from "next/link";
import type { Metadata } from "next";
import PersonalChecklist from "./PersonalChecklist";
import PublicNav from "../PublicNav";
import LegacyGuideLinks from "./LegacyGuideLinks";
import SituationNavigation from "./SituationNavigation";
import "./guide.css";

export const metadata: Metadata = {
  title: "What to do when someone dies | Waylanta",
  description: "A practical guide to the first days, arranging a funeral and the weeks afterwards.",
  alternates: canonical("/guide"),
};

function External({ href, children }: { href: string; children: React.ReactNode }) {
  return <a href={href} target="_blank" rel="noreferrer">{children} <span aria-hidden="true">↗</span><span className="sr-only"> (opens in a new tab)</span></a>;
}

function SituationIcon({ type }: { type: "home" | "hospital" | "care" | "abroad" }) {
  return <span className="situation-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
    {type === "home" && <><path d="M3 10.5 12 3l9 7.5"/><path d="M5.5 9.5V21h13V9.5M9.5 21v-7h5v7"/></>}
    {type === "hospital" && <><path d="M5 21V4h14v17M3 21h18M9 21v-4h6v4M12 7v6M9 10h6"/></>}
    {type === "care" && <><path d="M12 20s-7-4.4-7-9a4 4 0 0 1 7-2.5A4 4 0 0 1 19 11c0 4.6-7 9-7 9Z"/></>}
    {type === "abroad" && <><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.4 4 5.6 4 9s-1.5 6.6-4 9c-2.5-2.4-4-5.6-4-9s1.5-6.6 4-9Z"/></>}
  </svg></span>;
}

export default function GuidePage() {
  return <main className="directory-page guide-page">
    <SituationNavigation />
    <LegacyGuideLinks />
    <PublicNav current="guide" />
    <div className="guide-shell">
      <section className="guide-hero"><div className="guide-hero-copy">
        <p className="directory-eyebrow"><span /> HERE WHEN YOU NEED US</p>
        <h1>One step at a time, <em>when someone dies.</em></h1>
        <p>Find the practical steps and support you need, in your own time.</p>
        <p className="guide-scope"><span aria-hidden="true">✳</span> UK guidance · Some steps vary by nation</p>
      </div><aside className="guide-hero-aside guide-hero-checklist" aria-label="Your personal checklist">
        <div className="guide-aside-heading"><span aria-hidden="true">✓</span><div><strong>A little help staying organised</strong><small>Your checklist is here when you need it</small></div></div>
        <p>Keep track of what matters, one step at a time.</p>
        <a href="#checklist">Explore your checklist</a>
      </aside>
      </section>

      <nav className="guide-stage-nav" aria-label="Guide stages">
        <Link href="/guide/first-days"><span>01</span><strong>The first few days</strong><small>What to do first</small></Link>
        <Link href="/guide/before-funeral"><span>02</span><strong>Before the funeral</strong><small>Choices and arrangements</small></Link>
        <Link href="/guide/after-funeral"><span>03</span><strong>After the funeral</strong><small>Practical and emotional support</small></Link>
      </nav>
      <div className="guide-journey-layout"><div className="guide-journey-main">

      <Link className="guide-stage guide-stage-link stage-first" href="/guide/first-days"><div className="guide-stage-summary"><div className="guide-stage-title"><span aria-hidden="true">01</span><div><p>THE FIRST FEW DAYS</p><h2>Find your first steps</h2><p>Start with the practical things that may need your attention. You can ask someone to help.</p></div></div><span className="guide-stage-toggle" aria-hidden="true">›</span></div></Link>
      <Link className="guide-stage guide-stage-link stage-before" href="/guide/before-funeral"><div className="guide-stage-summary"><div className="guide-stage-title"><span aria-hidden="true">02</span><div><p>BEFORE THE FUNERAL</p><h2>Planning the funeral</h2><p>Explore the choices, costs and arrangements that feel right for you and your family.</p></div></div><span className="guide-stage-toggle" aria-hidden="true">›</span></div></Link>
      <Link className="guide-stage guide-stage-link stage-after" href="/guide/after-funeral"><div className="guide-stage-summary"><div className="guide-stage-title"><span aria-hidden="true">03</span><div><p>AFTER THE FUNERAL</p><h2>Looking after what comes next</h2><p>Find guidance on the estate, accounts and support. You can explore these whenever you need them.</p></div></div><span className="guide-stage-toggle" aria-hidden="true">›</span></div></Link>
      </div><aside className="guide-journey-sidebar" aria-label="Immediate guidance">
      <section className="guide-now" id="right-now" aria-labelledby="right-now-heading">
        <div className="guide-now-heading"><div><p className="directory-eyebrow"><span /> A PLACE TO BEGIN</p><h2 id="right-now-heading">What should I do now?</h2><p>Choose where the person died to see the first steps for your situation.</p></div></div>
        <div className="guide-situations">
          <div className="guide-situation-column">
          <details><summary><SituationIcon type="home"/><span className="situation-title">At home<small>Expected or unexpected</small></span><span className="situation-toggle" aria-hidden="true">+</span></summary><div>
            <h3>If the death was expected</h3><p>Contact the person’s GP, community nurse or the care team looking after them. A healthcare professional will confirm the death. You can spend time with the person while you wait.</p>
            <p>If the team is unavailable, use the local out-of-hours GP service. In England, Wales and Scotland, you can call <a href="tel:111">111</a>; in Northern Ireland, find your local out-of-hours GP service.</p>
            <h3>If the death was unexpected and has not been confirmed</h3><p>Call <a href="tel:999">999</a> immediately. Follow the call handler’s instructions. The emergency services will explain what happens next.</p>
            <p>Confirming a death and preparing the medical certificate are separate steps. You can ask a funeral director for advice before confirmation, but they will need to know when the person can be moved.</p>
            <div className="guide-links"><External href="https://www.humber.nhs.uk/leaflet-library/palliative-care-end-of-life-information-booklet/">NHS: expected death at home</External><External href="https://www.nidirect.gov.uk/articles/gp-out-hours-service">Northern Ireland out-of-hours GPs</External><External href="https://www.nidirect.gov.uk/articles/when-someone-dies-home">Unexpected death at home · Northern Ireland</External></div>
          </div></details>
          <details><summary><SituationIcon type="hospital"/><span className="situation-title">In hospital<small>Speak to the ward team</small></span><span className="situation-toggle" aria-hidden="true">+</span></summary><div><p>Speak to the ward team or hospital bereavement office. They can explain how the person is being cared for, the paperwork and whom to contact next. Ask them about any urgent cultural or religious wishes.</p><p>The hospital can tell you when your chosen funeral director, if you use one, can arrange to collect the person.</p><External href="https://www.northerncarealliance.nhs.uk/patient-information/patient-leaflets/bereavement-important-information-bereaved-family-and-friends">NHS: information for bereaved families</External></div></details>
          </div><div className="guide-situation-column">
          <details><summary><SituationIcon type="care"/><span className="situation-title">In a care home or hospice<small>Staff can guide you</small></span><span className="situation-toggle" aria-hidden="true">+</span></summary><div><p>Speak to the staff. They will contact the appropriate healthcare professional and explain how the person will be cared for. Tell them about any time-sensitive wishes and ask when arrangements for their care can be made.</p><p>If an unexpected death needs further investigation, the staff and authorities will explain the next steps.</p><External href="https://www.nidirect.gov.uk/articles/when-someone-dies-hospital-or-care-home">Guidance on deaths in a hospital or care home</External></div></details>
          <details id="guide-abroad"><summary><SituationIcon type="abroad"/><span className="situation-title">Outside the UK<small>Guidance for a death abroad</small></span><span className="situation-toggle" aria-hidden="true">+</span></summary><div><p>Contact the relevant local authorities and the person’s travel insurer as soon as you can. The insurer may help with local arrangements or the cost of bringing the person home. The British embassy or consulate can explain what help is available.</p><p>The death must be registered in the country where it happened. Rules and documents vary by country; check official advice before making arrangements. If the person normally lived in England, Scotland or Wales and was abroad temporarily, ask a register office whether Tell Us Once can be used.</p><div className="guide-links"><Link href="/services?category=repatriation#service-search">Find repatriation specialists</Link><External href="https://www.gov.uk/guidance/what-to-do-when-someone-dies-abroad">GOV.UK: when someone dies abroad</External><External href="https://www.gov.uk/government/collections/death-abroad-bereavement-packs">Advice by country</External><External href="https://www.gov.uk/after-a-death/death-abroad">Reporting a death abroad</External></div></div></details>
          </div>
        </div>
      </section>
      </aside><div className="guide-journey-checklist"><PersonalChecklist /></div></div>
      <aside className="guide-help"><div><p className="directory-eyebrow"><span /> WHEN YOU ARE READY</p><h2>Find local funeral care</h2><p>Explore funeral directors, their details and available prices in your area.</p></div><Link href="/search">Search the directory →</Link></aside>
      <section className="guide-access" aria-labelledby="guide-access-heading"><h2 id="guide-access-heading">Information in other formats</h2><p>Ask the hospital, registrar or funeral director about an interpreter or information in a format that works for you. These external resources may also help:</p><div className="guide-links"><External href="https://signhealth.org.uk/videotags/bereavement/">Bereavement videos in British Sign Language</External><External href="https://www.gov.uk/government/publications/tell-us-once-easy-read-guide">Easy-read guide to Tell Us Once</External></div></section>
      <p className="guide-footnote">This guide is general information. Official processes and eligibility can change; use the linked sources or contact the relevant service for your circumstances.</p>
    </div>
    <footer className="directory-footer"><Link href="/">Waylanta</Link><small>Clear information. Considered choices.</small></footer>
  </main>;
}

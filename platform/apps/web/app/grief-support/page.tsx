import Link from "next/link";
import type { Metadata } from "next";
import PublicNav from "../PublicNav";
import ChecklistReturnLink from "../guide/ChecklistReturnLink";
import "../guide/guide.css";
import "./support.css";

export const metadata: Metadata = { title: "Grief support | Waylanta", description: "Find support for yourself and your family after someone dies." };

export default function GriefSupportPage() {
  return <main className="directory-page support-page">
    <PublicNav current="support" />
    <div className="support-shell">
      <ChecklistReturnLink className="support-checklist-back">Back to checklist</ChecklistReturnLink>
      <header className="support-hero">
        <p className="directory-eyebrow"><span /> HERE FOR YOU</p>
        <h1>Support for your grief, <em>when you need it.</em></h1>
        <p>Grief is different for everyone. Whether you want someone to listen or help supporting your family, you can start here.</p>
        <a className="support-primary" href="#support-organisations">Find support organisations</a>
      </header>
      <section className="support-intro" id="support-for-family" aria-labelledby="support-family-heading">
        <div className="support-intro-heading"><p className="directory-eyebrow"><span /> SUPPORT AT ANY STAGE</p><h2 id="support-family-heading">You don’t have to manage alone</h2><p>There are different ways to find support. Choose what feels right for you and your family.</p></div>
        <div className="support-guidance-grid">
          <article id="practical-help"><h3>Ask for practical help</h3><p>It is okay to let someone know what you need. A friend, relative or neighbour could make calls, prepare a meal, look after children or help you organise documents.</p><p>If it helps, ask one person to coordinate offers of help so you do not have to respond to everyone yourself.</p></article>
          <article id="school-support"><h3>Let a school or nursery know</h3><p>If a child has been bereaved, consider telling their school or nursery what has happened. Ask who will support them and what information they need to share with staff.</p><p>You can discuss how the child would like others to be told and keep in touch if their needs change.</p></article>
          <article id="family-support"><h3>Find support for yourself and your family</h3><p>Talk to someone you trust, or ask your GP, local hospice, counsellor or faith community about support. You can also contact a bereavement organisation directly.</p><p>You do not need to have the right words or wait until you feel ready to explain everything. Support is available at any stage.</p><a href="#support-organisations">Explore support organisations</a></article>
          <article id="children-support"><h3>Support children and young people</h3><p>Children and young people may respond to a death in different ways. Give them space to ask questions, listen to what they want to share and let them know they can talk to a trusted adult.</p><p>For more support, <a href="https://www.griefencounter.org.uk/get-support/support-services/how-we-can-support/" target="_blank" rel="noreferrer">explore Grief Encounter’s services<span className="sr-only"> (opens in a new tab)</span></a> for bereaved children and young people.</p></article>
        </div>
      </section>
      <section className="support-services" id="support-organisations" aria-labelledby="support-organisations-heading">
        <div className="support-heading"><div><p className="directory-eyebrow"><span /> A PLACE TO TURN</p><h2 id="support-organisations-heading">Organisations that can help</h2></div><p>Explore the support available and choose what feels right for you.</p></div>
        <div className="support-cards">
          <article><span aria-hidden="true">♡</span><h3>Cruse Bereavement Support</h3><p>Bereavement support, including a helpline and local services.</p><a href="https://www.cruse.org.uk/get-support/" target="_blank" rel="noreferrer">Explore Cruse support <span className="sr-only">(opens in a new tab)</span></a></article>
          <article><span aria-hidden="true">✳</span><h3>Grief Encounter</h3><p>Specialist support for bereaved children and young people.</p><a href="https://www.griefencounter.org.uk/get-support/support-services/how-we-can-support/" target="_blank" rel="noreferrer">Explore Grief Encounter <span className="sr-only">(opens in a new tab)</span></a></article>
          <article><span aria-hidden="true">◇</span><h3>Sue Ryder</h3><p>Online grief support and counselling.</p><a href="https://www.sueryder.org/grief-support/services/" target="_blank" rel="noreferrer">Explore Sue Ryder support <span className="sr-only">(opens in a new tab)</span></a></article>
        </div>
        <p className="support-more"><a href="https://www.gov.uk/after-a-death/bereavement-help-and-support" target="_blank" rel="noreferrer">More bereavement support on GOV.UK <span className="sr-only">(opens in a new tab)</span></a></p>
      </section>
      <aside className="support-next"><div><h2>Need help with practical steps?</h2><p>Our guide and optional checklist can help you find your way at your own pace.</p></div><Link href="/guide">Explore the practical guide</Link></aside>
    </div>
    <footer className="directory-footer"><Link href="/">Waylanta</Link><small>Clear information. Considered choices.</small></footer>
  </main>;
}

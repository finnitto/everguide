import { canonical } from "../seo";
import Link from "next/link";
import type { Metadata } from "next";
import PublicNav from "../PublicNav";
import ChecklistReturnLink from "../guide/ChecklistReturnLink";
import "../guide/guide.css";
import "./support.css";

export const metadata: Metadata = { title: "Grief support | Waylanta", description: "Find bereavement support for adults, children and families, including specialist organisations across the UK.", alternates: canonical("/grief-support") };


const supportGroups = [
  { id: "support-anyone", title: "Support for anyone", description: "Someone to listen, whenever you need support.", organisations: [
    { name: "Cruse Bereavement Support", description: "Bereavement support, including a helpline and local services.", url: "https://www.cruse.org.uk/get-support/" },
    { name: "Sue Ryder", description: "Online grief support and counselling.", url: "https://www.sueryder.org/grief-support/services/" },
    { name: "Marie Curie", description: "Telephone bereavement support and guidance for people affected by terminal illness.", url: "https://www.mariecurie.org.uk/services/bereavement-support-service" },
  ] },
  { id: "support-children", title: "Children, young people and families", description: "Help for grieving children and the adults supporting them.", organisations: [
    { name: "Winston’s Wish", description: "Grief support and resources for children, young people and those caring for them.", url: "https://winstonswish.org/", phone: "08088 020 021", phoneLink: "08088020021" },
    { name: "Child Bereavement UK", description: "Support for grieving children and young people, and families facing the death of a baby or child.", url: "https://www.childbereavementuk.org/current-services", phone: "0800 02 888 40", phoneLink: "08000288840" },
    { name: "Grief Encounter", description: "Specialist support for bereaved children and young people.", url: "https://www.griefencounter.org.uk/get-support/support-services/how-we-can-support/" },
  ] },
  { id: "support-child-loss", title: "Loss of a baby or child", description: "Specialist and peer support for families after a child or pregnancy loss.", organisations: [
    { name: "The Compassionate Friends", description: "Peer support for bereaved parents, adult siblings and grandparents after the death of a child.", url: "https://www.tcf.org.uk/what-we-do/" },
    { name: "Sands", description: "Support for anyone affected by the death of a baby or pregnancy loss.", url: "https://www.sands.org.uk/support-you/how-we-offer-support" },
    { name: "The Lullaby Trust", description: "Specialist support after the sudden and unexpected death of a baby or young child.", url: "https://www.lullabytrust.org.uk/bereavement-support/" },
  ] },
  { id: "support-circumstances", title: "Support for your circumstances", description: "Connect with people who understand a particular kind of loss.", organisations: [
    { name: "WAY Widowed and Young", description: "Peer support for people who were 50 or under when their partner died. Membership has a fee.", url: "https://www.widowedandyoung.org.uk/get-support/faqs" },
    { name: "The Loss Foundation", description: "Support groups and connections for people bereaved by cancer.", url: "https://thelossfoundation.org/how-we-can-help/get-support/" },
  ] },
  { id: "support-local", title: "Find local and practical support", description: "Explore more services and help with practical matters.", organisations: [
    { name: "The Good Grief Trust", description: "Find local support groups and guidance for different types of loss.", url: "https://www.thegoodgrieftrust.org/" },
    { name: "AtaLoss", description: "Search for bereavement services and resources that suit your circumstances.", url: "https://www.ataloss.org/bereavement-services" },
    { name: "National Bereavement Service", description: "Practical information on what to do after a death and managing an estate. Check costs before using any professional services.", url: "https://thenbs.org/practical-support" },
  ] },
] as const;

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
          <article id="children-support"><h3>Support children and young people</h3><p>Children and young people may respond to a death in different ways. Give them space to ask questions, listen to what they want to share and let them know they can talk to a trusted adult.</p><p>Find <a href="#support-children">support for children and young people</a>, including guidance for parents and carers.</p></article>
        </div>
      </section>
      <section className="support-services" id="support-organisations" aria-labelledby="support-organisations-heading">
        <div className="support-heading"><div><p className="directory-eyebrow"><span /> A PLACE TO TURN</p><h2 id="support-organisations-heading">Organisations that can help</h2></div><p>Explore the support available and choose what feels right for you.</p></div>
        <nav className="support-category-nav" aria-label="Types of bereavement support">
          {supportGroups.map(group => <a key={group.id} href={`#${group.id}`}>{group.title}</a>)}
        </nav>
        <p className="support-availability">Support and availability can change. Check each organisation’s website for the latest details.</p>
        {supportGroups.map(group => <section className="support-group" id={group.id} key={group.id} aria-labelledby={`${group.id}-heading`}>
          <div className="support-group-heading"><h3 id={`${group.id}-heading`}>{group.title}</h3><p>{group.description}</p></div>
          <div className="support-cards">{group.organisations.map(organisation => <article key={organisation.name}>
            <span aria-hidden="true">✳</span><h4>{organisation.name}</h4><p>{organisation.description}</p>
            {"phone" in organisation && <p className="support-phone">Helpline: <a href={`tel:${organisation.phoneLink}`}>{organisation.phone}</a></p>}
            <a className="support-card-link" href={organisation.url} target="_blank" rel="noreferrer">Visit {organisation.name} <span aria-hidden="true">↗</span><span className="sr-only"> (opens in a new tab)</span></a>
          </article>)}</div>
        </section>)}
        <p className="support-more"><a href="https://www.gov.uk/after-a-death/bereavement-help-and-support" target="_blank" rel="noreferrer">More bereavement support on GOV.UK <span className="sr-only">(opens in a new tab)</span></a></p>
      </section>
      <aside className="support-next"><div><h2>Need help with practical steps?</h2><p>Our guide and optional checklist can help you find your way at your own pace.</p></div><Link href="/guide">Explore the practical guide</Link></aside>
    </div>
    <footer className="directory-footer"><Link href="/">Waylanta</Link><small>Clear information. Considered choices.</small></footer>
  </main>;
}

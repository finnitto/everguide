import type { Metadata } from "next";
import { canonical, publicSiteUrl, searchIndexingEnabled } from "./seo";
import BrandMark from "./BrandMark";
import PublicNav from "./PublicNav";
import Link from "next/link";
import "@fontsource-variable/newsreader";

export const metadata: Metadata = { alternates: canonical("/") };

export default function Home() {
  return <main className="public-home">
    <PublicNav current="home" />
    {searchIndexingEnabled && <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify({ "@context": "https://schema.org", "@type": "Organization", name: "Waylanta", url: publicSiteUrl }).replace(/</g, "\\u003c") }} />}

    <section className="home-hero"><div className="home-hero-inner">
      <div className="hero-copy">
        <p className="home-kicker"><span/> HERE FOR YOU, ONE STEP AT A TIME</p>
        <h1>When someone dies, <em>you don’t have to find your way alone.</em></h1>
        <p className="hero-description">Practical guidance and caring support, whenever you need it.</p>
        <div className="home-hero-actions">
          <Link className="home-action-primary" href="/guide#right-now">What to do now <span aria-hidden="true">→</span></Link>
          <Link className="home-action-secondary" href="/grief-support">Find grief support <span aria-hidden="true">↗</span></Link>
        </div>
      </div>
      <div className="hero-art" aria-hidden="true"/>
    </div></section>
    <section className="home-local" aria-labelledby="home-local-heading">
      <div className="home-local-copy">
        <h2 id="home-local-heading">Find funeral directors <em>near you</em></h2>
        <p>Compare local options and available prices, and contact providers directly.</p>
      </div>
      <div className="home-local-actions">
        <form className="home-search" action="/search" method="get">
          <div className="search-field"><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m15.5 15.5 4 4"/></svg><label className="sr-only" htmlFor="location">Town, city or postcode</label><input id="location" name="location" placeholder="Town, city or postcode" required minLength={2}/></div>
          <button type="submit">Find funeral directors <span aria-hidden="true">→</span></button>
        </form>
        <p className="search-reassurance">No account needed.</p>
        <nav className="home-local-links" aria-label="More directory options">
          <Link href="/services"><span>Explore other services and places</span><span aria-hidden="true">→</span></Link>
          <Link href="/locations"><span>Browse funeral directors by area</span><span aria-hidden="true">→</span></Link>
        </nav>
      </div>
    </section>

    <section className="home-intro" id="how-it-works">
      <div className="intro-heading"><div><p className="home-kicker"><span/> HERE FOR WHAT MATTERS</p><h2>What would help <em>right now?</em></h2></div><p>Start wherever feels right for you.</p></div>
      <div className="home-cards">
        <article><span className="home-card-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M5 4h14v16H5zM8 8h8M8 12h8M8 16h5"/></svg></span><span className="home-card-number">PRACTICAL GUIDANCE</span><h3>What to do first</h3><p>Find the right first steps for a death at home, in care, in hospital or abroad.</p><Link className="home-card-link home-card-main" href="/guide#right-now">See the first steps <span aria-hidden="true">→</span></Link></article>
        <article><span className="home-card-icon lilac" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M20 10c0 5-8 11-8 11S4 15 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/></svg></span><span className="home-card-number">FUNERAL ARRANGEMENTS</span><h3>Plan a fitting goodbye</h3><p>Explore funeral choices, costs and local funeral directors when you’re ready.</p><Link className="home-card-link home-card-main" href="/guide/before-funeral">Explore arrangements <span aria-hidden="true">→</span></Link></article>
        <article><span className="home-card-icon peach" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5"><path d="M12 20s-8-4.8-8-10a4.5 4.5 0 0 1 8-2.8A4.5 4.5 0 0 1 20 10c0 5.2-8 10-8 10Z"/></svg></span><span className="home-card-number">EMOTIONAL SUPPORT</span><h3>Find support with grief</h3><p>Find trusted organisations and ideas for supporting yourself and your family.</p><Link className="home-card-link home-card-main" href="/grief-support">Find support <span aria-hidden="true">→</span></Link></article>
      </div>

    </section>

    <aside className="home-checklist-link" aria-labelledby="home-checklist-heading">
      <div><h2 id="home-checklist-heading">Your checklist</h2><p>Keep track of practical steps in the Guide, at your own pace.</p></div>
      {/* eslint-disable-next-line @next/next/no-html-link-for-pages -- Native fragment navigation brings the checklist into view. */}
      <a href="/guide#checklist">Open your checklist <span aria-hidden="true">→</span></a>
    </aside>

    <aside className="home-help-band"><div><strong>Looking for someone to talk to?</strong><p>Find independent organisations offering a listening ear, practical advice and support for children and families.</p></div><Link href="/grief-support">Explore support organisations →</Link></aside>

    <section className="home-approach" id="our-approach"><div className="approach-quote"><span aria-hidden="true">“</span><p>You can take things <em>one step at a time.</em></p></div><div><p className="home-kicker"><span/> HERE BEYOND THE FUNERAL</p><h2>Support for the days and months ahead.</h2><p>Grief is different for everyone. You may also have practical questions about accounts, the estate or caring for your family. Find guidance and organisations that can help, whenever you need them.</p><Link href="/guide/after-funeral">Explore support after the funeral <span aria-hidden="true">→</span></Link></div></section>
    <section className="home-sources" id="about-our-information"><div><p className="home-kicker"><span/> ABOUT OUR INFORMATION</p><h2>Clear information, <em>with sources you can check.</em></h2></div><div><p>Our practical guide links to government, NHS and support organisations, so you can check the details for your circumstances.</p><p>Directory details come from Overture Places and provider websites. Price records link to their source and show when they were retrieved where available. Some prices have not been reviewed; check current costs directly with the provider.</p></div></section>
    <footer className="home-footer"><div><Link className="home-brand" href="/"><span className="public-mark"><BrandMark/></span><span>Waylanta</span></Link><p>Clear information. Support when it matters.</p></div><div className="footer-links"><Link href="/guide">Practical guide</Link><Link href="/grief-support">Grief support</Link><Link href="/search">Funeral directors</Link><Link href="/services">Services and places</Link><a href="#about-our-information">Our information</a><Link href="/business">For businesses</Link><Link href="/admin">Administration</Link></div><small>© {new Date().getFullYear()} Waylanta</small></footer>
  </main>;
}

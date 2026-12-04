import BrandMark from "./BrandMark";
import Link from "next/link";

export default function PublicNav({ current }: { current: "home" | "guide" | "support" | "directory" | "provider" | "services" }) {
  return <header className="journey-nav">
    <Link className="journey-brand" href="/" aria-label="Waylanta home">
      <span className="journey-brand-mark" aria-hidden="true"><BrandMark/></span>
      <span>Waylanta</span>
    </Link>
    <nav className="journey-nav-links" aria-label="Main navigation">
      <Link href="/guide" aria-current={current === "guide" ? "page" : undefined}>Practical guide</Link>
      <Link href="/grief-support" aria-current={current === "support" ? "page" : undefined}>Grief support</Link>
      <Link href="/search" aria-current={current === "directory" || current === "provider" ? "page" : undefined}>Funeral directors</Link>
      <Link href="/services" aria-current={current === "services" ? "page" : undefined}>Local services</Link>
      <Link className="journey-nav-action" href="/guide#right-now">Where to start <span aria-hidden="true">↗</span></Link>
      <details className="journey-mobile-menu"><summary>Menu <span aria-hidden="true">☰</span></summary><div><Link href="/">Home</Link><Link href="/guide">Practical guide</Link><Link href="/grief-support">Grief support</Link><Link href="/search">Funeral directors</Link><Link href="/services">Local services</Link><Link href="/guide#right-now">Where to start</Link><Link href="/guide#checklist">Your checklist</Link></div></details>
    </nav>
  </header>;
}

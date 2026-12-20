import BrandMark from "./BrandMark";
import Link from "next/link";

export default function PublicNav({ current }: { current: "home" | "guide" | "support" | "directory" | "provider" | "services" }) {
  const links = [
    {href: "/guide", label: "Practical guide", active: current === "guide"},
    {href: "/grief-support", label: "Grief support", active: current === "support"},
    {href: "/search", label: "Funeral directors", active: current === "directory" || current === "provider"},
    {href: "/services", label: "Local services", active: current === "services"},
  ];

  return <header className="journey-nav">
    <Link className="journey-brand" href="/" aria-label="Waylanta home">
      <span className="journey-brand-mark" aria-hidden="true"><BrandMark/></span>
      <span>Waylanta</span>
    </Link>
    <nav className="journey-nav-links" aria-label="Main navigation">
      {links.map(link => <Link key={link.href} href={link.href} aria-current={link.active ? "page" : undefined}>{link.label}</Link>)}
      <Link className="journey-nav-action" href="/guide#right-now">Where to start <span aria-hidden="true">↓</span></Link>
      <details className="journey-mobile-menu">
        <summary>Menu <span aria-hidden="true">☰</span></summary>
        <div>
          <Link href="/" aria-current={current === "home" ? "page" : undefined}>Home</Link>
          {links.map(link => <Link key={link.href} href={link.href} aria-current={link.active ? "page" : undefined}>{link.label}</Link>)}
          <Link href="/guide#right-now">Where to start</Link>
          <Link href="/guide/checklist">Your checklist</Link>
        </div>
      </details>
    </nav>
  </header>;
}

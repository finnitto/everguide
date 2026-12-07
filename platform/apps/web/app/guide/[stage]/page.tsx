import { canonical } from "../../seo";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { Metadata } from "next";
import PublicNav from "../../PublicNav";
import StageContent from "../StageContent";
import MovedGuidanceLinks from "../MovedGuidanceLinks";
import ChecklistReturnLink from "../ChecklistReturnLink";
import "../guide.css";

const stages = [
  { id: "first-days", number: "01", label: "The first few days", title: "Find your first steps", description: "Start with the practical things that may need your attention. You can ask someone to help." },
  { id: "before-funeral", number: "02", label: "Before the funeral", title: "Planning the funeral", description: "Explore the choices, costs and arrangements that feel right for you and your family." },
  { id: "after-funeral", number: "03", label: "After the funeral", title: "Looking after what comes next", description: "Find guidance on the estate, accounts and support. You can explore these whenever you need them." },
];
type Props = { params: Promise<{ stage: string }> };
export function generateStaticParams() { return stages.map(({ id }) => ({ stage: id })); }
export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { stage } = await params;
  const item = stages.find(entry => entry.id === stage);
  return { title: `${item?.label ?? "Your guide"} | Waylanta`, description: item?.description, alternates: item ? canonical(`/guide/${item.id}`) : undefined };
}
export default async function GuideStagePage({ params }: Props) {
  const { stage } = await params;
  const index = stages.findIndex(item => item.id === stage);
  if (index < 0) notFound();
  const current = stages[index];
  return <main className={`directory-page guide-page stage-page stage-page-${stage}`}>
    <PublicNav current="guide" />
    <MovedGuidanceLinks stage={stage} />
    <div className="guide-shell stage-shell">
      <div className="stage-back-links"><Link className="stage-back" href="/guide">← Back to your guide</Link><ChecklistReturnLink className="stage-back">Back to checklist</ChecklistReturnLink></div>
      <nav className="stage-switcher" aria-label="Journey stages">{stages.map(item => <Link key={item.id} href={`/guide/${item.id}`} aria-current={item.id === stage ? "page" : undefined}><span>{item.number}</span>{item.label}</Link>)}</nav>
      <header className="stage-page-header"><p className="directory-eyebrow"><span /> {current.label.toUpperCase()}</p><h1>{current.title}</h1><p>{current.description}</p></header>
      <StageContent stage={stage}/>
      <nav className="stage-page-navigation" aria-label="Continue your journey">
        {index > 0 && <Link href={`/guide/${stages[index - 1].id}`}>Previous: {stages[index - 1].label}</Link>}
        <ChecklistReturnLink>Your checklist</ChecklistReturnLink>
        {index < stages.length - 1 && <Link href={`/guide/${stages[index + 1].id}`}>Next: {stages[index + 1].label}</Link>}
      </nav>
    </div>
    <footer className="directory-footer"><Link href="/">Waylanta</Link><small>Clear information. Considered choices.</small></footer>
  </main>;
}

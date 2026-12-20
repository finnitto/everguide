import type { Metadata } from "next";
import PublicNav from "../../PublicNav";
import PersonalChecklist from "../PersonalChecklist";
import "../guide.css";

export const metadata: Metadata = {
  title: "Your checklist | Waylanta",
  description: "Keep track of practical steps after someone dies and find guidance for each task.",
};

export default function ChecklistPage() {
  return <main className="guide-page">
    <PublicNav current="guide" />
    <div className="guide-shell">
      <PersonalChecklist />
    </div>
  </main>;
}

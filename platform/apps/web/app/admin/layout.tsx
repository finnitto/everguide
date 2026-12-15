import type { Metadata } from "next";
import { ReviewerSession } from "./AdminWorkspace";
import "./admin-workspace.css";

export const metadata: Metadata = { robots: { index: false, follow: false } };

export default function Layout({ children }: { children: React.ReactNode }) {
  return <ReviewerSession>{children}</ReviewerSession>;
}

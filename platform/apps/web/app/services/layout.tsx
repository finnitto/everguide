import type { Metadata } from "next";
import { canonical } from "../seo";
export const metadata: Metadata = { title: "Find funeral services and places | Waylanta", description: "Explore cemeteries, crematoria, natural burial grounds and funeral services near you.", alternates: canonical("/services") };
export default function Layout({ children }: { children: React.ReactNode }) { return children; }

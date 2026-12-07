import type { Metadata } from "next";
import { canonical } from "../seo";
export const metadata: Metadata = { title: "Find funeral directors near you | Waylanta", description: "Search for local funeral directors, compare listings and explore available prices.", alternates: canonical("/search") };
export default function Layout({ children }: { children: React.ReactNode }) { return children; }

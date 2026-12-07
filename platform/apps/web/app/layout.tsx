import type { Metadata } from "next";
import { publicSiteUrl, searchIndexingEnabled } from "./seo";
import "@fontsource-variable/inter";
import "./globals.css";
import "./modern-refresh.css";
import "leaflet/dist/leaflet.css";
import "./directory-modern.css";
import "./home-refinement.css";
import "./focus-treatment.css";
import "./portal-refresh.css";
import "./glass-surface.css";
import "./interaction-feedback.css";

export const metadata: Metadata = {
  metadataBase: new URL(publicSiteUrl),
  title: "Waylanta | Support after someone dies",
  description: "Practical guidance, funeral information and grief support for families after someone dies.",
  robots: searchIndexingEnabled ? { index: true, follow: true } : { index: false, follow: false },
  openGraph: { type: "website", siteName: "Waylanta", locale: "en_GB" }
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en-GB"><body>{children}</body></html>;
}

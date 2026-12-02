import type { Metadata } from "next";
import "@fontsource-variable/inter";
import "./globals.css";
import "./modern-refresh.css";
import "leaflet/dist/leaflet.css";
import "./directory-modern.css";
import "./home-refinement.css";
import "./focus-treatment.css";

export const metadata: Metadata = {
  title: "Everguide | Find funeral care with confidence",
  description: "A clear, helpful directory of funeral service providers."
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en-GB"><body>{children}</body></html>;
}

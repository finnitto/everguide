"use client";
import { useEffect } from "react";
import { legacyStageHref } from "./guideRoutes";
export default function LegacyGuideLinks() {
  useEffect(() => {
    const redirect = () => {
      let id: string;
      try { id = decodeURIComponent(window.location.hash.slice(1)); } catch { return; }
      const href = legacyStageHref(id);
      if (href) window.location.replace(href);
    };
    redirect();
    window.addEventListener("hashchange", redirect);
    return () => window.removeEventListener("hashchange", redirect);
  }, []);
  return null;
}

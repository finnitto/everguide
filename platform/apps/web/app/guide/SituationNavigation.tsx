"use client";

import { useEffect } from "react";

export default function SituationNavigation() {
  useEffect(() => {
    let scrollTimer: number | undefined;
    function openSituation(hash: string) {
      if (!hash.startsWith("#")) return;
      let id: string;
      try { id = decodeURIComponent(hash.slice(1)); } catch { return; }
      const target = document.getElementById(id);
      const details = target?.closest<HTMLDetailsElement>(".guide-situations details");
      if (!target || !details) return;
      window.clearTimeout(scrollTimer);
      details.open = true;
      requestAnimationFrame(() => target.scrollIntoView({ block: "start", behavior: "instant" }));
      scrollTimer = window.setTimeout(() => {
        if (window.location.hash === hash && details.open) {
          target.scrollIntoView({ block: "start", behavior: "instant" });
        }
      }, 380);
    }
    function onHashChange() { openSituation(window.location.hash); }
    function onClick(event: MouseEvent) {
      const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>("a[href]") : null;
      if (!link) return;
      const destination = new URL(link.href, window.location.href);
      if (destination.origin === window.location.origin && destination.pathname === window.location.pathname) openSituation(destination.hash);
    }
    onHashChange();
    window.addEventListener("hashchange", onHashChange);
    document.addEventListener("click", onClick);
    return () => {
      window.clearTimeout(scrollTimer);
      window.removeEventListener("hashchange", onHashChange);
      document.removeEventListener("click", onClick);
    };
  }, []);
  return null;
}

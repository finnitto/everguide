"use client";

import { useEffect } from "react";

export default function SituationNavigation() {
  useEffect(() => {
    let scrollTimer: number | undefined;
    let situationFrame = 0;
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
      if (!(event.target instanceof Element)) return;
      const summary = event.target.closest<HTMLElement>(".guide-situations details > summary");
      const card = summary?.parentElement;
      if (card instanceof HTMLDetailsElement) {
        cancelAnimationFrame(situationFrame);
        if (!card.open) {
          // Native details opens after the click. Measure the expanded card
          // on the next frame, leaving focus on the original summary.
          situationFrame = requestAnimationFrame(() => {
            const bounds = card.getBoundingClientRect();
            if (card.open && bounds.bottom > window.innerHeight - 16 && bounds.top > 16) {
              card.scrollIntoView({block: "start", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
                ? "instant" : "smooth"});
            }
          });
        }
        return;
      }
      const link = event.target.closest<HTMLAnchorElement>("a[href]");
      if (!link) return;
      const destination = new URL(link.href, window.location.href);
      if (destination.origin === window.location.origin && destination.pathname === window.location.pathname) openSituation(destination.hash);
    }
    onHashChange();
    window.addEventListener("hashchange", onHashChange);
    document.addEventListener("click", onClick);
    return () => {
      window.clearTimeout(scrollTimer);
      cancelAnimationFrame(situationFrame);
      window.removeEventListener("hashchange", onHashChange);
      document.removeEventListener("click", onClick);
    };
  }, []);
  return null;
}

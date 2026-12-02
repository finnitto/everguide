"use client";

import { useEffect, useRef, type ReactNode } from "react";

type JourneySectionProps = {
  id: string;
  number: string;
  label: string;
  title: string;
  description: string;
  children: ReactNode;
};

export default function JourneySection({ id, number, label, title, description, children }: JourneySectionProps) {
  const section = useRef<HTMLDetailsElement>(null);

  useEffect(() => {
    let scrollTimer: number | undefined;
    function openTarget(hash: string) {
      if (!hash.startsWith("#")) return;
      let targetId: string;
      try { targetId = decodeURIComponent(hash.slice(1)); } catch { return; }
      const target = document.getElementById(targetId);
      const container = section.current;
      if (!container || !target || (target !== container && !container.contains(target))) return;
      window.clearTimeout(scrollTimer);
      container.open = true;
      requestAnimationFrame(() => target.scrollIntoView({ block: "start", behavior: "instant" }));
      // A nested target moves while its stage expands. Re-align it after the
      // short disclosure transition; an intervening navigation cancels this.
      if (target !== container) {
        scrollTimer = window.setTimeout(() => {
          if (window.location.hash === hash && container.open) target.scrollIntoView({ block: "start", behavior: "instant" });
        }, 380);
      }
    }
    function onHashChange() { openTarget(window.location.hash); }
    function onClick(event: MouseEvent) {
      const origin = event.target;
      const link = origin instanceof Element ? origin.closest<HTMLAnchorElement>("a[href]") : null;
      if (!link) return;
      const destination = new URL(link.href, window.location.href);
      if (destination.origin === window.location.origin && destination.pathname === window.location.pathname) {
        openTarget(destination.hash);
      }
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

  return <details ref={section} className="guide-stage" id={id}>
    <summary className="guide-stage-summary">
      <div className="guide-stage-title"><span aria-hidden="true">{number}</span><div><p>{label}</p><h2>{title}</h2><p>{description}</p></div></div>
      <span className="guide-stage-toggle" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="m6 9 6 6 6-6"/></svg></span>
    </summary>
    <div className="guide-stage-content">{children}</div>
  </details>;
}

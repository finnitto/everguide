"use client";

import {type ReactNode, useEffect, useRef, useState} from "react";

type Props = {id: string; title: string; subtitle: string; icon: ReactNode; children: ReactNode};

export default function SituationCard({id, title, subtitle, icon, children}: Props) {
  const [enhanced, setEnhanced] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => { setEnhanced(typeof HTMLDialogElement !== "undefined" && typeof HTMLDialogElement.prototype.showModal === "function"); }, []);

  useEffect(() => {
    if (!enhanced) return;
    const hash = "#" + id;

    function openFromHash() {
      if (window.location.hash === hash && !dialog.current?.open) dialog.current?.showModal();
    }

    function openFromLink(event: MouseEvent) {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const link = event.target instanceof Element ? event.target.closest<HTMLAnchorElement>("a[href]") : null;
      if (!link || link.target === "_blank") return;
      const destination = new URL(link.href);
      if (destination.origin === window.location.origin && destination.pathname === window.location.pathname
          && destination.hash === hash && window.location.hash === hash && !dialog.current?.open) {
        event.preventDefault();
        dialog.current?.showModal();
      }
    }

    openFromHash();
    window.addEventListener("hashchange", openFromHash);
    document.addEventListener("click", openFromLink);
    return () => {
      window.removeEventListener("hashchange", openFromHash);
      document.removeEventListener("click", openFromLink);
    };
  }, [enhanced, id]);

  const label = <>{icon}<span className="situation-title">{title}<small>{subtitle}</small></span></>;
  if (!enhanced) return <details id={id}>
    <summary>{label}<span className="situation-toggle" aria-hidden="true">+</span></summary>
    <div>{children}</div>
  </details>;

  return <div className="guide-situation-card" id={id}>
    <button type="button" className="guide-situation-trigger" aria-haspopup="dialog" aria-controls={id + "-dialog"}
      onClick={() => dialog.current?.showModal()}>
      {label}<span className="situation-toggle" aria-hidden="true">›</span>
    </button>
    <dialog className="guide-situation-dialog" id={id + "-dialog"} ref={dialog} aria-labelledby={id + "-heading"}>
      <header className="guide-dialog-heading">
        <h2 id={id + "-heading"}>{title}</h2>
        <button type="button" className="guide-dialog-close" onClick={() => dialog.current?.close()}>Close</button>
      </header>
      <div className="guide-dialog-content">{children}</div>
    </dialog>
  </div>;
}

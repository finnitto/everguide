"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

type Props = { className?: string; children: React.ReactNode };
export default function ChecklistReturnLink({ className, children }: Props) {
  const [href, setHref] = useState("/guide#checklist");
  useEffect(() => {
    try {
      const saved = JSON.parse(window.sessionStorage.getItem("waylanta-checklist-return") || "null");
      const allowedGroups = new Set(["immediate", "registration", "notify", "before", "funeral", "estate", "wellbeing"]);
      if ((saved?.path === "/" || saved?.path === "/guide") && allowedGroups.has(saved.group)) {
        setHref(`${saved.path}?checklist=${encodeURIComponent(saved.group)}#checklist`);
      }
    } catch { /* Use the guide checklist when storage is unavailable. */ }
  }, []);
  return <Link className={className} href={href}>{children}</Link>;
}

"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

type Props = { className?: string; children: React.ReactNode };
export default function ChecklistReturnLink({ className, children }: Props) {
  const [href, setHref] = useState("/guide/checklist");
  useEffect(() => {
    try {
      const saved = JSON.parse(window.sessionStorage.getItem("waylanta-checklist-return") || "null");
      if (saved?.path === "/guide/checklist" && typeof saved.task === "string") {
        setHref(`/guide/checklist?task=${encodeURIComponent(saved.task)}`);
      }
    } catch { /* Use the guide checklist when storage is unavailable. */ }
  }, []);
  return <Link className={className} href={href}>{children}</Link>;
}

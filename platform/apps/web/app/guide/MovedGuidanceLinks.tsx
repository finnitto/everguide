"use client";
import { useEffect } from "react";
const moved: Record<string, string> = {
  "guide-tell-once": "/guide/first-days#guide-tell-once",
  "guide-money": "/guide/first-days#guide-money",
  "guide-benefits": "/guide/first-days#guide-benefits",
};
export default function MovedGuidanceLinks({ stage }: { stage: string }) {
  useEffect(() => {
    function redirect() {
      const id = window.location.hash.slice(1);
      const href = moved[id];
      if (stage !== "first-days" && href) window.location.replace(href);
    }
    redirect();
    window.addEventListener("hashchange", redirect);
    return () => window.removeEventListener("hashchange", redirect);
  }, [stage]);
  return null;
}

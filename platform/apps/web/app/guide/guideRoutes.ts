const stages: Record<string, string> = {
  "first-days": "first-days", "guide-medical": "first-days", "guide-investigation": "first-days", "guide-registration": "first-days", "guide-certificates": "first-days", "guide-home": "first-days", "guide-immediate-support": "first-days", "guide-tell-once": "first-days", "guide-money": "first-days", "guide-benefits": "first-days",
  "before-funeral": "before-funeral", "guide-plans": "before-funeral", "guide-contact-director": "before-funeral", "guide-funeral": "before-funeral", "guide-places": "before-funeral", "guide-personalise": "before-funeral", "guide-direct-cremation": "before-funeral", "guide-cost-help": "before-funeral",
  "after-funeral": "after-funeral", "guide-estate": "after-funeral", "guide-digital": "after-funeral", "guide-remembrance": "after-funeral", "emotional-support": "after-funeral",
};
export function guideHref(id: string): string {
  if (id === "emotional-support") return "/grief-support#support-for-family";
  if (["practical-help", "school-support", "family-support", "children-support"].includes(id)) return `/grief-support#${id}`;
  const stage = stages[id];
  return stage ? `/guide/${stage}${id === stage ? "" : `#${id}`}` : `/guide#${id}`;
}
export function legacyStageHref(id: string): string | null {
  return stages[id] ? guideHref(id) : null;
}

"use client";

import { useEffect, useState } from "react";
import { guideHref } from "./guideRoutes";

const storageKey = "everguide-personal-checklist-v1";

type ChecklistTask = { id: string; label: string; note?: string };
type ChecklistGroup = {
  id: string; title: string; description: string; tasks: ChecklistTask[];
  links: { label: string; href: string }[];
};

const groups: ChecklistGroup[] = [
  {
    id: "immediate", title: "First steps",
    description: "Start with the people and practical matters that need your attention.",
    tasks: [
      { id: "first", label: "Find the first steps for your situation", note: "What to do depends on where the person died and whether the death was expected." },
      { id: "tell-family", label: "Tell close family or friends and ask someone to help if you need it" },
      { id: "dependants", label: "Arrange immediate care for children, other dependants and pets" },
      { id: "home", label: "Consider the home and any pets", note: "Secure the property and check insurance conditions if it will be empty." },
      { id: "urgent-wishes", label: "Tell the relevant team about any urgent religious, cultural or other wishes" },
      { id: "abroad", label: "If the person died abroad, contact local authorities and check travel insurance", note: "Registration and repatriation rules vary by country." },
    ],
    links: [{ label: "First steps for your situation", href: "#right-now" }, { label: "When someone dies abroad · GOV.UK", href: "https://www.gov.uk/guidance/what-to-do-when-someone-dies-abroad" }],
  },
  {
    id: "registration", title: "Medical certificate and registration",
    description: "Ask the care team or registrar when you can register. Timings vary across the UK and may change if there is an investigation.",
    tasks: [
      { id: "medical", label: "Find out who is arranging the medical certificate" },
      { id: "investigation", label: "If there is an investigation, ask the coroner or procurator fiscal what happens next", note: "In England and Wales, ask about an interim death certificate if proof is needed during an inquest." },
      { id: "register", label: "Find out how to register the death", note: "England and Wales: usually within 5 days after confirmation to register; Scotland: within 8 days of the death where possible; Northern Ireland: usually within 5 days." },
      { id: "documents", label: "Gather information and helpful documents if available", note: "These may include birth and marriage certificates, NHS details and proof of address. Ask the registrar what to bring." },
      { id: "registration-details", label: "Check the registration details carefully" },
      { id: "certificates", label: "Consider how many certified death certificates you need" },
      { id: "funeral-authorisation", label: "Ask about the paperwork needed for burial or cremation" },
    ],
    links: [{ label: "Medical certificate and registration", href: "#first-days" }, { label: "Register a death · GOV.UK", href: "https://www.gov.uk/after-a-death/register-the-death" }, { label: "Scotland", href: "https://www.mygov.scot/register-death" }, { label: "Northern Ireland", href: "https://www.nidirect.gov.uk/articles/registering-death-district-registrar" }],
  },
  {
    id: "before", title: "Before you plan the funeral",
    description: "Check the person’s wishes and look into help with costs before making arrangements.",
    tasks: [
      { id: "wishes", label: "Check wishes, plans or insurance", note: "Look for a will, funeral plan or life insurance, and ask family or the person’s employer if appropriate." },
      { id: "coordinator", label: "Decide who will coordinate the arrangements" },
      { id: "director-choice", label: "Choose whether to use a funeral director or make arrangements yourself" },
      { id: "arrangements", label: "Explore funeral arrangements and costs", note: "Consider burial or cremation, location, faith or cultural wishes, and any timing needs." },
      { id: "estimates", label: "Ask for written, itemised estimates", note: "Check what is included, third-party fees and payment terms." },
      { id: "funeral-help", label: "Check whether financial help with funeral costs is available", note: "Schemes have different eligibility rules and deadlines. Funeral Expenses Payment normally has a six-month claim deadline after the funeral." },
    ],
    links: [{ label: "Funeral arrangements and support", href: "#before-funeral" }, { label: "Find funeral directors", href: "/search" }, { label: "Funeral Expenses Payment · GOV.UK", href: "https://www.gov.uk/funeral-payments" }, { label: "Scotland: Funeral Support Payment", href: "https://www.mygov.scot/funeral-support-payment" }, { label: "Northern Ireland: funeral expenses", href: "https://www.nidirect.gov.uk/articles/funeral-expenses-payments" }, { label: "Children’s Funeral Fund for England", href: "https://www.gov.uk/child-funeral-costs" }],
  },
  {
    id: "funeral", title: "Plan the funeral",
    description: "Consider the choices that matter to you. You do not have to decide everything at once.",
    tasks: [
      { id: "venue-date", label: "Arrange a venue and date, subject to the necessary paperwork" },
      { id: "service-leader", label: "Choose who will lead the service, if there is one" },
      { id: "service-details", label: "Consider music, readings, transport, accessibility and other personal details" },
      { id: "invite", label: "Let family and friends know, or decide if the funeral will be private" },
      { id: "receipts", label: "Keep estimates, contracts and receipts for the person managing the estate" },
    ],
    links: [{ label: "Planning the funeral", href: "#before-funeral" }, { label: "Plan the funeral · GOV.UK", href: "https://www.gov.uk/after-a-death/arrange-the-funeral" }],
  },
  {
    id: "notify", title: "Notify organisations and manage money",
    description: "Tell Us Once and the Death Notification Service can help, but you may need to contact some organisations yourself.",
    tasks: [
      { id: "tell-us-once", label: "Use Tell Us Once if eligible", note: "For someone who lived in England, Wales or Scotland, the registrar normally gives a reference. Use it within 28 days; Northern Ireland has a different process." },
      { id: "banks", label: "Contact banks and building societies", note: "The free Death Notification Service can notify participating organisations together." },
      { id: "pensions", label: "Contact pension providers, insurers and the person’s employer" },
      { id: "housing", label: "Contact the landlord or mortgage provider and essential service suppliers" },
      { id: "benefits", label: "Check if you can claim Bereavement Support Payment", note: "If your partner has died, check eligibility and claim as soon as you can. You usually need to claim within 3 months for the full amount." },
      { id: "post", label: "Consider redirecting post and reducing unwanted mail" },
      { id: "digital", label: "Review online and social media accounts when ready" },
    ],
    links: [{ label: "Money and accounts", href: "#after-funeral" }, { label: "Tell Us Once · GOV.UK", href: "https://www.gov.uk/after-a-death/organisations-you-need-to-contact-and-tell-us-once" }, { label: "Death Notification Service", href: "https://www.deathnotificationservice.co.uk/" }, { label: "Bereavement Support Payment · GOV.UK", href: "https://www.gov.uk/bereavement-support-payment/eligibility" }],
  },
  {
    id: "estate", title: "Manage the estate",
    description: "These steps are usually for the executor or someone else legally entitled to manage the estate.",
    tasks: [
      { id: "will-executor", label: "Find the latest valid will and identify who is responsible for the estate" },
      { id: "value-estate", label: "List and value property, money, possessions and debts" },
      { id: "probate", label: "Check whether probate is needed", note: "In Scotland the equivalent court process is called confirmation. Requirements vary by organisation." },
      { id: "inheritance-tax", label: "Check reporting and tax obligations", note: "If Inheritance Tax is due, payment is generally due by the end of the sixth month after death." },
      { id: "settle-estate", label: "Keep records, settle expenses and debts, and distribute the estate when appropriate" },
      { id: "estate-advice", label: "Consider professional advice if the estate or tax position is complex" },
    ],
    links: [{ label: "Probate and the estate", href: "#after-funeral" }, { label: "Applying for probate · GOV.UK", href: "https://www.gov.uk/applying-for-probate" }, { label: "Confirmation in Scotland", href: "https://www.scotcourts.gov.uk/taking-action/dealing-with-a-deceaseds-estate-in-scotland/guide-to-dealing-with-a-deceaseds-estate-in-scotland" }, { label: "Valuing an estate · GOV.UK", href: "https://www.gov.uk/valuing-estate-of-someone-who-died" }],
  },
  {
    id: "wellbeing", title: "Support for you and your family",
    description: "Support is available whenever you need it.",
    tasks: [
      { id: "practical-help", label: "Ask someone for help with calls, meals, documents or other tasks" },
      { id: "school", label: "Tell a child’s school or nursery if that would help them offer support" },
      { id: "support", label: "Find support for you and your family", note: "A GP, hospice, counsellor, faith community or specialist bereavement organisation may be able to help." },
      { id: "support-children", label: "Explore support for children and young people, if needed" },
    ],
    links: [{ label: "Grief support", href: "#emotional-support" }, { label: "Cruse Bereavement Support", href: "https://www.cruse.org.uk/get-support/" }, { label: "Grief Encounter", href: "https://www.griefencounter.org.uk/get-support/support-services/how-we-can-support/" }, { label: "Sue Ryder", href: "https://www.sueryder.org/grief-support/services/" }],
  },
];

const tasks = groups.flatMap(group => group.tasks);
const validIds = new Set(tasks.map(task => task.id));
const guidanceByTask: Record<string, string> = {
  first: "right-now", "tell-family": "guide-immediate-support", dependants: "guide-immediate-support",
  home: "guide-home", "urgent-wishes": "guide-immediate-support", abroad: "guide-abroad",
  medical: "guide-medical", investigation: "guide-investigation", register: "guide-registration",
  documents: "guide-registration", "registration-details": "guide-registration",
  certificates: "guide-registration", "funeral-authorisation": "guide-registration",
  wishes: "guide-plans", coordinator: "guide-plans", "director-choice": "guide-plans",
  arrangements: "guide-funeral", estimates: "guide-plans", "funeral-help": "guide-cost-help",
  "venue-date": "guide-funeral", "service-leader": "guide-funeral", "service-details": "guide-funeral",
  invite: "guide-funeral", receipts: "guide-funeral",
  "tell-us-once": "guide-tell-once", banks: "guide-money", pensions: "guide-money",
  housing: "guide-money", benefits: "guide-benefits", post: "guide-digital", digital: "guide-digital",
  "will-executor": "guide-estate", "value-estate": "guide-estate", probate: "guide-estate",
  "inheritance-tax": "guide-estate", "settle-estate": "guide-estate", "estate-advice": "guide-estate",
  "practical-help": "practical-help", school: "school-support", support: "family-support",
  "support-children": "children-support",
};

const guidanceNames: Record<string, string> = {
  "right-now": "First steps for your situation", "guide-abroad": "When someone dies abroad",
  "guide-medical": "Medical certificate", "guide-investigation": "If a death is being investigated",
  "guide-registration": "Register the death", "guide-home": "Look after the home and pets",
  "guide-immediate-support": "People who need support now", "guide-tell-once": "Use Tell Us Once",
  "guide-plans": "Check plans and choose who helps", "guide-contact-director": "Before contacting a funeral director",
  "guide-funeral": "Prepare for the funeral", "guide-cost-help": "Help with funeral costs",
  "guide-money": "Money and accounts", "guide-benefits": "Bereavement Support Payment",
  "guide-estate": "Probate and the estate", "guide-digital": "Post and digital accounts",
  "emotional-support": "Support for you and your family",
  "practical-help": "Ask for practical help", "school-support": "Let a school or nursery know",
  "family-support": "Support for you and your family", "children-support": "Support children and young people",
};

export default function PersonalChecklist() {
  const [checked, setChecked] = useState<string[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [remainingOnly, setRemainingOnly] = useState(false);
  const [storageAvailable, setStorageAvailable] = useState(true);

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(storageKey);
      const saved: unknown = raw ? JSON.parse(raw) : [];
      if (Array.isArray(saved)) setChecked([...new Set(saved.filter((item): item is string => typeof item === "string" && validIds.has(item)))]);
    } catch {
      setStorageAvailable(false);
    }
    setLoaded(true);
  }, []);

  function update(id: string, selected: boolean) {
    const next = selected ? [...checked.filter(item => item !== id), id] : checked.filter(item => item !== id);
    setChecked(next);
    try {
      window.localStorage.setItem(storageKey, JSON.stringify(next));
      setStorageAvailable(true);
    } catch {
      setStorageAvailable(false);
    }
  }

  function clear() {
    setChecked([]);
    try {
      window.localStorage.removeItem(storageKey);
      setStorageAvailable(true);
    } catch {
      setStorageAvailable(false);
    }
  }

  return <section className="personal-checklist" id="checklist" aria-labelledby="checklist-heading">
    <div className="checklist-heading">
      <div><p className="directory-eyebrow"><span /> YOUR OPTIONAL CHECKLIST</p><h2 id="checklist-heading">Your checklist</h2><p>Open a section and tick off steps as you go. Select the book icon to read related guidance.</p></div>
    </div>
    <div className="checklist-progress-label"><span>Your progress</span><span aria-live="polite">{checked.length} of {tasks.length} marked</span></div>
    <div className="checklist-progress" role="progressbar" aria-label="Checklist progress" aria-valuemin={0} aria-valuemax={tasks.length} aria-valuenow={checked.length}><span style={{width: `${checked.length / tasks.length * 100}%`}} /></div>
    <div className="checklist-tools"><span>Skip any steps that do not apply.</span><button type="button" className="checklist-filter" aria-pressed={remainingOnly} onClick={() => setRemainingOnly(value => !value)}>{remainingOnly ? "Showing unmarked steps" : "Show unmarked steps"}</button></div>

    <div className="checklist-groups">{groups.map(group => {
      const completed = group.tasks.filter(task => checked.includes(task.id)).length;
      return <details className="checklist-group" key={group.id}>
        <summary><span className="checklist-group-title">{group.title}<small>{completed} of {group.tasks.length} marked</small></span><span className="checklist-group-toggle" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="m6 9 6 6 6-6"/></svg></span></summary>
        <div className="checklist-group-content"><p>{group.description}</p>
          <ul>{group.tasks.filter(task => !remainingOnly || !checked.includes(task.id)).map(task => <li key={task.id}><label><input type="checkbox" checked={checked.includes(task.id)} disabled={!loaded} onChange={event => update(task.id, event.currentTarget.checked)}/><span><strong>{task.label}</strong>{task.note && <small>{task.note}</small>}</span></label><a className="checklist-task-link" href={guideHref(guidanceByTask[task.id])} aria-label={`Read guidance on ${guidanceNames[guidanceByTask[task.id]]}: ${task.label}`} data-tooltip={`Read: ${guidanceNames[guidanceByTask[task.id]]}`}><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d="M12 6.2C9.7 4.5 6.7 4.2 3.5 5.1v13c3.2-.9 6.2-.6 8.5 1.1m0-13c2.3-1.7 5.3-2 8.5-1.1v13c-3.2-.9-6.2-.6-8.5 1.1m0-13v13"/></svg></a></li>)}</ul>{remainingOnly && completed === group.tasks.length && <p className="checklist-complete">All steps in this section are marked.</p>}
          <div className="checklist-resources" aria-label={`Helpful links: ${group.title}`}>{group.links.map(link => <a key={link.href} href={link.href.startsWith("#") ? guideHref(link.href.slice(1)) : link.href} {...(link.href.startsWith("https://") ? {target:"_blank", rel:"noreferrer"} : {})}>{link.label}{link.href.startsWith("https://") && <span className="sr-only"> (opens in a new tab)</span>}</a>)}</div>
        </div>
      </details>;
    })}</div>
    <p className="checklist-privacy">{storageAvailable ? "Your ticks are saved in this browser on this device and are not sent to Waylanta. Anyone using this browser can see them. Clearing browser data removes them." : "Your browser could not save your ticks. They will be lost when you close this page."}</p>
    <button type="button" onClick={clear} disabled={!loaded || checked.length === 0}>Clear checklist</button>
  </section>;
}

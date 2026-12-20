"use client";

import {createPortal} from "react-dom";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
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
      { id: "first", label: "Find out what to do when someone dies", note: "The first steps depend on where the person died and whether the death was expected." },
      { id: "tell-family", label: "Tell close family or friends and ask someone to help if you need it" },
      { id: "dependants", label: "Arrange immediate care for children, other dependants and pets" },
      { id: "home", label: "Secure the home and check its insurance", note: "If the property will be empty, check the insurance policy and any conditions." },
      { id: "urgent-wishes", label: "Tell the relevant team about any urgent religious, cultural or other wishes" },
      { id: "abroad", label: "If the person died abroad, contact local authorities and check travel insurance", note: "Registration and repatriation rules vary by country." },
    ],
    links: [{ label: "First steps for your situation", href: "#right-now" }, { label: "When someone dies abroad · GOV.UK", href: "https://www.gov.uk/guidance/what-to-do-when-someone-dies-abroad" }],
  },
  {
    id: "registration", title: "Medical certificate and registration",
    description: "Ask the care team or registrar when you can register. Timings vary across the UK and may change if there is an investigation.",
    tasks: [
      { id: "investigation", label: "If there is an investigation, ask the coroner or procurator fiscal what happens next", note: "In England and Wales, ask about an interim death certificate if proof is needed during an inquest." },
      { id: "register", label: "Register the death with a registrar", note: "The care team or registrar can explain the medical certificate and when you can register. England and Wales: usually within 5 days after confirmation; Scotland: within 8 days of the death where possible; Northern Ireland: usually within 5 days." },
      { id: "documents", label: "Gather information and helpful documents if available", note: "These may include birth and marriage certificates, NHS details and proof of address. Ask the registrar what to bring." },
      { id: "registration-details", label: "Check the registration details carefully" },
      { id: "certificates", label: "Decide how many death certificates to order", note: "List the organisations that may need proof. You can order more certified copies later." },
      { id: "funeral-authorisation", label: "Confirm with the registrar what paperwork is needed for burial or cremation" },
    ],
    links: [{ label: "Medical certificate and registration", href: "#first-days" }, { label: "Register a death · GOV.UK", href: "https://www.gov.uk/after-a-death/register-the-death" }, { label: "Scotland", href: "https://www.mygov.scot/register-death" }, { label: "Northern Ireland", href: "https://www.nidirect.gov.uk/articles/registering-death-district-registrar" }],
  },
  {
    id: "notify", title: "Notify organisations and manage money",
    description: "Some notifications and benefit claims are time-sensitive. You can start these as soon as you are able.",
    tasks: [
      { id: "tell-us-once", label: "Use Tell Us Once if eligible", note: "For someone who lived in England, Wales or Scotland, use the registrar’s reference within 28 days. If registration is delayed by an inquest, ask about an interim death certificate. Northern Ireland has a different process." },
      { id: "banks", label: "Contact banks and building societies", note: "The free Death Notification Service can notify participating organisations together." },
      { id: "pensions", label: "Contact pension providers, insurers and the person’s employer" },
      { id: "housing", label: "Contact the landlord or mortgage provider and essential service suppliers" },
      { id: "benefits", label: "Check if you can claim Bereavement Support Payment", note: "If your partner has died, check eligibility and claim as soon as you can. You usually need to claim within 3 months for the full amount." },
      { id: "post", label: "Consider redirecting post and reducing unwanted mail" },
      { id: "digital", label: "Review online and social media accounts when ready" },
    ],
    links: [{ label: "Money and accounts", href: "#guide-money" }, { label: "Tell Us Once · GOV.UK", href: "https://www.gov.uk/after-a-death/organisations-you-need-to-contact-and-tell-us-once" }, { label: "Who to tell · Northern Ireland", href: "https://www.nidirect.gov.uk/articles/who-tell-about-death" }, { label: "Death Notification Service", href: "https://www.deathnotificationservice.co.uk/" }, { label: "Bereavement Support Payment · GOV.UK", href: "https://www.gov.uk/bereavement-support-payment/eligibility" }],
  },
  {
    id: "before", title: "Before you plan the funeral",
    description: "Check the person’s wishes and look into help with costs before making arrangements.",
    tasks: [
      { id: "wishes", label: "Look for the person’s funeral wishes, plans or insurance", note: "Check for a will, funeral plan or life insurance. Family or the person’s employer may be able to help." },
      { id: "coordinator", label: "Decide who will help organise the funeral" },
      { id: "director-choice", label: "Choose whether to use a funeral director or make arrangements yourself" },
      { id: "arrangements", label: "Consider the type of funeral and likely costs", note: "Consider burial or cremation, location, faith or cultural wishes, and any timing needs." },
      { id: "estimates", label: "Ask funeral providers for written, itemised estimates", note: "Check what is included, third-party fees and payment terms." },
      { id: "funeral-help", label: "Check whether you can get help with funeral costs", note: "Schemes have different eligibility rules and deadlines. Funeral Expenses Payment normally has a six-month claim deadline after the funeral." },
    ],
    links: [{ label: "Funeral arrangements and support", href: "#before-funeral" }, { label: "Find funeral directors", href: "/search" }, { label: "Funeral Expenses Payment · GOV.UK", href: "https://www.gov.uk/funeral-payments" }, { label: "Scotland: Funeral Support Payment", href: "https://www.mygov.scot/funeral-support-payment" }, { label: "Northern Ireland: funeral expenses", href: "https://www.nidirect.gov.uk/articles/funeral-expenses-payments" }, { label: "Children’s Funeral Fund for England", href: "https://www.gov.uk/child-funeral-costs" }],
  },
  {
    id: "funeral", title: "Plan the funeral",
    description: "Consider the choices that matter to you. You do not have to decide everything at once.",
    tasks: [
      { id: "venue-date", label: "Choose a funeral date and venue, subject to the necessary paperwork" },
      { id: "service-leader", label: "Choose who will lead the service, if there is one" },
      { id: "service-details", label: "Consider music, readings, transport, accessibility and other personal details" },
      { id: "invite", label: "Decide whether the funeral will be private and let people know when you are ready" },
      { id: "receipts", label: "Keep estimates, contracts and receipts for the person managing the estate" },
    ],
    links: [{ label: "Planning the funeral", href: "#before-funeral" }, { label: "Find services and places", href: "/services" }, { label: "Plan the funeral · GOV.UK", href: "https://www.gov.uk/after-a-death/arrange-the-funeral" }],
  },
  {
    id: "remembrance", title: "Remembering someone",
    description: "There is no set way or time to remember someone. Choose what feels right for you.",
    tasks: [{ id: "remember", label: "Consider a memorial or a way to share memories, if you wish" }],
    links: [{ label: "Ways to remember someone", href: "#guide-remembrance" }, { label: "Find memorial providers", href: "/services?category=memorial_provider#service-search" }, { label: "Online memorials", href: "/services?category=online_memorial#service-search" }],
  },
  {
    id: "estate", title: "Manage the estate",
    description: "These steps are usually for the executor or someone else legally entitled to manage the estate.",
    tasks: [
      { id: "will-executor", label: "Find the latest valid will and identify who is responsible for the estate" },
      { id: "value-estate", label: "List and value property, money, possessions and debts" },
      { id: "probate", label: "Check whether probate is needed", note: "In Scotland the equivalent court process is called confirmation. Requirements vary by organisation." },
      { id: "inheritance-tax", label: "Check whether the estate needs to report or pay tax", note: "If Inheritance Tax is due, payment is generally due by the end of the sixth month after death." },
      { id: "settle-estate", label: "Keep records, settle expenses and debts, and distribute the estate when appropriate" },
      { id: "estate-advice", label: "Seek professional advice if the estate or tax is complicated" },
    ],
    links: [{ label: "Probate and the estate", href: "#after-funeral" }, { label: "Applying for probate · GOV.UK", href: "https://www.gov.uk/applying-for-probate" }, { label: "Confirmation in Scotland", href: "https://www.scotcourts.gov.uk/taking-action/dealing-with-a-deceaseds-estate-in-scotland/guide-to-dealing-with-a-deceaseds-estate-in-scotland" }, { label: "Valuing an estate · GOV.UK", href: "https://www.gov.uk/valuing-estate-of-someone-who-died" }],
  },
  {
    id: "wellbeing", title: "Support for you and your family",
    description: "Support is available whenever you need it.",
    tasks: [
      { id: "practical-help", label: "Ask someone for help with calls, meals, documents or other tasks" },
      { id: "school", label: "Let the child’s school or nursery know, if appropriate", note: "Staff can help support the child and discuss what to share with others." },
      { id: "support", label: "Find support for you and your family", note: "A GP, hospice, counsellor, faith community or specialist bereavement organisation may be able to help." },
      { id: "support-children", label: "Explore support for children and young people, if needed" },
    ],
    links: [{ label: "Grief support", href: "#emotional-support" }, { label: "Cruse Bereavement Support", href: "https://www.cruse.org.uk/get-support/" }, { label: "Grief Encounter", href: "https://www.griefencounter.org.uk/get-support/support-services/how-we-can-support/" }, { label: "Sue Ryder", href: "https://www.sueryder.org/grief-support/services/" }],
  },
];

const tasks = groups.flatMap(group => group.tasks);
// Keep the retired medical-certificate tick without treating it as proof of registration.
const validIds = new Set([...tasks.map(task => task.id), "medical"]);
const guidanceByTask: Record<string, string> = {
  first: "right-now", "tell-family": "guide-immediate-support", dependants: "guide-immediate-support",
  home: "guide-home", "urgent-wishes": "guide-immediate-support", abroad: "guide-abroad",
  medical: "guide-medical", investigation: "guide-investigation", register: "guide-registration",
  documents: "guide-registration", "registration-details": "guide-registration",
  certificates: "guide-certificates", "funeral-authorisation": "guide-registration",
  wishes: "guide-plans", coordinator: "guide-plans", "director-choice": "guide-plans",
  arrangements: "guide-funeral", estimates: "guide-plans", "funeral-help": "guide-cost-help",
  "venue-date": "guide-places", "service-leader": "guide-personalise", "service-details": "guide-personalise", remember: "guide-remembrance",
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
  "guide-registration": "Register the death", "guide-certificates": "How many death certificates will I need?", "guide-home": "Look after the home and pets",
  "guide-immediate-support": "People who need support now", "guide-tell-once": "Tell government organisations",
  "guide-plans": "Check plans and choose who helps", "guide-contact-director": "Before contacting a funeral director",
  "guide-funeral": "Prepare for the funeral", "guide-places": "Choose a place and arrange a gathering", "guide-personalise": "Make the occasion personal", "guide-remembrance": "Ways to remember someone", "guide-cost-help": "Help with funeral costs",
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
  const [activeId, setActiveId] = useState(tasks[0].id);
  const [showGuidance, setShowGuidance] = useState(false);
  const guidanceHeading = useRef<HTMLHeadingElement>(null);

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

  useEffect(() => {
    try {
      const id = new URLSearchParams(window.location.search).get("task");
      if (!id || !validIds.has(id)) return;
      setActiveId(id);
      setShowGuidance(true);
      const button = document.getElementById(`checklist-task-${id}`);
      const group = button?.closest("details");
      if (group) group.open = true;
    } catch { /* The checklist remains usable without a return target. */ }
  }, []);

  useEffect(() => {
    if (showGuidance) guidanceHeading.current?.focus();
  }, [activeId, showGuidance]);

  function returnToTasks() {
    setShowGuidance(false);
    requestAnimationFrame(() => {
      const button = document.getElementById(`checklist-task-${activeId}`);
      (button ?? document.getElementById("checklist-heading"))?.focus();
    });
  }

  function rememberReturn() {
    try {
      const returnUrl = new URL(window.location.href);
      returnUrl.searchParams.set("task", activeId);
      window.history.replaceState(window.history.state, "", returnUrl);
      window.sessionStorage.setItem("waylanta-checklist-return", JSON.stringify({ path: "/guide/checklist", task: activeId }));
    } catch { /* Navigation still works when storage is unavailable. */ }
  }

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

  const markedCount = tasks.filter(task => checked.includes(task.id)).length;

  const activeTask = tasks.find(task => task.id === activeId) ?? tasks[0];
  const activeGroup = groups.find(group => group.tasks.includes(activeTask));
  const target = guidanceByTask[activeTask.id];

  return <><section className={`personal-checklist focused-checklist${showGuidance ? " showing-guidance" : ""}`} id="checklist" aria-labelledby="checklist-heading">
    <div className="checklist-heading">
      <div><Link href="/guide">← Practical guide</Link><h1 id="checklist-heading" tabIndex={-1}>Your checklist</h1><p>Choose a task to read its guidance. Skip any steps that do not apply.</p></div>
    </div>
    {markedCount > 0 && <>
    <div className="checklist-progress-label"><span>Your progress</span><span aria-live="polite">{markedCount} of {tasks.length} marked</span></div>
    <div className="checklist-progress" role="progressbar" aria-label="Checklist progress" aria-valuemin={0} aria-valuemax={tasks.length} aria-valuenow={markedCount}><span style={{width: `${markedCount / tasks.length * 100}%`}} /></div>
    </>}
    <div className="checklist-tools">
      <p>Skip any steps that do not apply.</p>
      <div className="checklist-actions">
        <button type="button" className="checklist-filter" onClick={() => window.print()}>Print checklist</button>
        <button type="button" className="checklist-filter" aria-pressed={remainingOnly} onClick={() => setRemainingOnly(value => !value)}>
          {remainingOnly ? "Showing unmarked steps" : "Show unmarked steps"}
        </button>
      </div>
    </div>

    <div className="focused-checklist-layout"><div className="focused-checklist-tasks"><div className="checklist-groups">{groups.map(group => {
      const completed = group.tasks.filter(task => checked.includes(task.id)).length;
      return <details className="checklist-group" data-group={group.id} key={group.id} open={group.id === groups[0].id || undefined}>
        <summary><span className="checklist-group-title">{group.title}<small>{completed ? `${completed} of ${group.tasks.length} marked` : `${group.tasks.length} ${group.tasks.length === 1 ? "step" : "steps"}`}</small></span><span className="checklist-group-toggle" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="m6 9 6 6 6-6"/></svg></span></summary>
        <div className="checklist-group-content"><p>{group.description}</p>
          <ul>{group.tasks.filter(task => !remainingOnly || !checked.includes(task.id)).map(task =>
            <li key={task.id}>
              <input type="checkbox" aria-label={`Mark ${task.label} complete`} checked={checked.includes(task.id)} disabled={!loaded}
                onChange={event => update(task.id, event.currentTarget.checked)} />
              <button type="button" id={`checklist-task-${task.id}`} aria-current={activeId === task.id ? "true" : undefined}
                onClick={() => { setActiveId(task.id); setShowGuidance(true); }}>{task.label}</button>
            </li>)}</ul>{remainingOnly && completed === group.tasks.length && <p className="checklist-complete">All steps in this section are marked.</p>}
          <div className="checklist-resources" aria-label={`Helpful links: ${group.title}`}>{group.links.map(link => <a key={link.href} href={link.href.startsWith("#") ? guideHref(link.href.slice(1)) : link.href} {...(link.href.startsWith("https://") ? {target:"_blank", rel:"noreferrer"} : {})}>{link.label}{link.href.startsWith("https://") && <span className="sr-only"> (opens in a new tab)</span>}</a>)}</div>
        </div>
      </details>;
    })}</div></div>
    <article className="focused-checklist-reading" aria-labelledby="checklist-guidance-heading">
      <button type="button" className="checklist-filter checklist-mobile-back" onClick={returnToTasks}>← Back to checklist</button>
      <p>{activeGroup?.title}</p>
      <h2 id="checklist-guidance-heading" ref={guidanceHeading} tabIndex={-1}>{activeTask.label}</h2>
      {activeTask.note && <p>{activeTask.note}</p>}
      <a href={guideHref(target)} onClick={rememberReturn}>Read the guide: {guidanceNames[target]} →</a>
      <div><button type="button" className="checklist-filter" disabled={!loaded}
        onClick={() => update(activeTask.id, !checked.includes(activeTask.id))}>
        {checked.includes(activeTask.id) ? "Mark as incomplete" : "Mark as complete"}
      </button></div>
    </article></div>
    <p className="checklist-privacy">{storageAvailable ? "Your ticks are saved in this browser on this device and are not sent to Waylanta. Anyone using this browser can see them. Clearing browser data removes them." : "Your browser could not save your ticks. They will be lost when you close this page."}</p>
    <button type="button" onClick={clear} disabled={!loaded || checked.length === 0}>Clear checklist</button>
  </section>
  {loaded && createPortal(<section className="guide-print-checklist">
    <h1>Waylanta checklist</h1>
    <p>{markedCount} of {tasks.length} marked. Skip steps that do not apply.</p>
    {groups.map(group => <section key={group.id}>
      <h2>{group.title}</h2>
      <ul>{group.tasks.map(task => <li key={task.id}>{checked.includes(task.id) ? "☑" : "☐"} {task.label}</li>)}</ul>
    </section>)}
  </section>, document.body)}
  </>;
}

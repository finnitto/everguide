"use client";
import {useEffect,useState} from "react";
const API=process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
type Row={category:string;total:number;outcomes:Record<string,number>};
export default function ServiceCategorySummary({token}:{token:string}) {
  const [rows,setRows]=useState<Row[]>([]); const [enabled,setEnabled]=useState(false); const [error,setError]=useState("");
  useEffect(()=>{let cancelled=false;fetch(`${API}/api/v1/overture/service-category-summary`,{headers:{Authorization:`Bearer ${token}`}}).then(r=>{if(!r.ok)throw new Error();return r.json();}).then(data=>{if(!cancelled){setRows(data.items);setEnabled(data.related_feed_enabled);}}).catch(()=>{if(!cancelled)setError("Category counts are unavailable.");});return()=>{cancelled=true;};},[token]);
  return <section className="glass-panel exceptions-panel"><div className="section-heading"><div><p className="overline">OVERTURE CATEGORIES</p><h2>Candidate categories</h2><p>Stored assessment outcomes; these are not counts of public branches. Expanded related-service intake: {enabled?"enabled":"disabled"}.</p></div></div>{error?<p role="alert">{error}</p>:<div className="comparison-scroll"><table><thead><tr><th>Category</th><th>Candidates</th><th>Stored outcomes</th></tr></thead><tbody>{rows.map(row=><tr key={row.category}><td>{row.category.replace(/_/g," ")}</td><td>{row.total.toLocaleString("en-GB")}</td><td>{Object.entries(row.outcomes).map(([name,count])=>`${name.replace(/_/g," ")}: ${count}`).join(" · ")}</td></tr>)}</tbody></table></div>}</section>;
}

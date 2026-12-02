"use client";

type ComparedPrice = {id:number;service_category:string;service_name:string;fee_type:string;amount:string;amount_upper?:string|null;currency:string;price_basis:string;verification_label:string;source_url:string};
export type ComparedBranch = {id:number;branch_name:string;postcode:string;town_city:string;prices?:ComparedPrice[]};
const services = [
  {category:"attended_funeral",label:"Attended funeral"},
  {category:"unattended_cremation",label:"Unattended cremation"},
  {category:"unattended_funeral",label:"Unattended funeral"},
  {category:"burial",label:"Burial"},
];
function amount(row:ComparedPrice){const f=(value:string)=>new Intl.NumberFormat("en-GB",{style:"currency",currency:row.currency}).format(Number(value));return row.price_basis==="from"?`From ${f(row.amount)}`:row.price_basis==="range"&&row.amount_upper?`${f(row.amount)}–${f(row.amount_upper)}`:f(row.amount);}
export default function ComparePanel({items,onRemove}:{items:ComparedBranch[];onRemove:(id:number)=>void}){
 return <section id="compare" className="comparison-panel"><div className="comparison-heading"><div><p className="directory-eyebrow"><span/> SIDE BY SIDE</p><h2>Compare selected providers</h2><p>Prices are shown as recorded, not added together. Inclusions and third-party fees can differ.</p></div></div><div className="comparison-scroll"><table><thead><tr><th scope="col">Information</th>{items.map(item=><th scope="col" key={item.id}>{item.branch_name}<small>{item.town_city}, {item.postcode}</small><button onClick={()=>onRemove(item.id)} type="button" aria-label={`Remove ${item.branch_name} from comparison`}>Remove</button></th>)}</tr></thead><tbody>{services.map(service=><tr key={service.category}><th scope="row">{service.label}</th>{items.map(item=>{const rows=(item.prices||[]).filter(p=>p.service_category===service.category&&p.fee_type==="package");return <td key={item.id}>{rows.length?rows.map(row=><div className="comparison-price" key={row.id}><strong>{amount(row)}</strong><small>{row.service_name} · {row.verification_label}</small><a href={row.source_url} target="_blank" rel="noreferrer">Source ↗</a></div>):<span className="comparison-missing">Not available</span>}</td>})}</tr>)}</tbody></table></div><p className="price-disclaimer">Prices may be unreviewed and may not cover equivalent services or fees. Confirm details and current costs directly with providers.</p></section>;
}

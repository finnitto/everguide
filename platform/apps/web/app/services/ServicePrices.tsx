export type ServicePrice = {id:number; service_name:string; amount:string; amount_upper?:string|null; price_basis:string; source_url?:string|null; source_retrieved_at?:string|null};
export default function ServicePrices({prices}:{prices?:ServicePrice[]}) {
  if (!prices?.length) return null;
  return <div><strong>Prices shared by this provider</strong>{prices.map(price=><p key={price.id}>{price.service_name}: {price.price_basis === "from" ? "From " : ""}£{Number(price.amount).toFixed(2)}{price.amount_upper ? `–£${Number(price.amount_upper).toFixed(2)}` : ""}{price.source_url && <> · <a href={price.source_url} target="_blank" rel="noreferrer">View price source ↗</a></>}{price.source_retrieved_at && <> · Source retrieved {new Date(price.source_retrieved_at).toLocaleDateString("en-GB")}</>}</p>)}<small>Contact the provider to confirm what is included and the current price.</small></div>;
}

type Price = {
  id: number;
  service_category: string;
  service_name: string;
  fee_type: string;
  amount: string;
  amount_upper?: string | null;
  currency: string;
  price_basis: string;
  verification_label: string;
};

export const standardServices = [
  { category: "attended_funeral", label: "Attended funeral" },
  { category: "unattended_funeral", label: "Unattended funeral" },
  { category: "unattended_cremation", label: "Unattended cremation" },
  { category: "unattended_burial", label: "Unattended burial" },
];

export function formatPrice(price: Pick<Price, "amount" | "amount_upper" | "currency" | "price_basis">) {
  const format = (value: string) => new Intl.NumberFormat("en-GB", { style: "currency", currency: price.currency }).format(Number(value));
  if (price.price_basis === "from") return `From ${format(price.amount)}`;
  if (price.price_basis === "range" && price.amount_upper) return `${format(price.amount)}–${format(price.amount_upper)}`;
  return format(price.amount);
}

export default function ListingPriceSummary({ prices = [] }: { prices?: Price[] }) {
  const available = standardServices.map(service => ({
    ...service,
    rows: prices.filter(price => price.service_category === service.category && price.fee_type === "package"),
  })).filter(service => service.rows.length > 0);

  return <section className="listing-price-summary" aria-label="Standard funeral prices">
    <div className="listing-price-heading"><strong>Available package prices</strong><span>From published sources</span></div>
    {available.length ? <div className="listing-price-grid">
      {available.map(service => <div className="listing-price-tile" key={service.category}>
        <span>{service.label}</span>
        {service.rows.length === 1
          ? <><strong>{formatPrice(service.rows[0])}</strong><small>{service.rows[0].verification_label}</small></>
          : <><strong>Multiple prices</strong><small>See price details below</small></>}
      </div>)}
    </div> : <p className="listing-price-unavailable">Standard package prices are not available for this listing.</p>}
    <p className="listing-price-note">These may not cover the same services or third-party fees. Check inclusions and current costs with the provider.</p>
  </section>;
}

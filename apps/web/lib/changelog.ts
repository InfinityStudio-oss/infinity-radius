/**
 * What's New — real Infinity Billing releases only, newest first. Add an
 * entry when a release ships; never announce anything that isn't live.
 */
export interface ChangelogEntry {
  id: string;
  date: string; // YYYY-MM-DD
  category: "feature" | "improvement";
  title: { en: string; sw: string };
  body: { en: string; sw: string };
  href?: string;
}

export const CHANGELOG: ChangelogEntry[] = [
  {
    id: "2026-11-29-language-theme",
    date: "2026-11-29",
    category: "feature",
    title: { en: "English and Kiswahili, light and dark", sw: "Kiingereza na Kiswahili, mwanga na giza" },
    body: {
      en: "Switch language with EN | SW and choose a light, dark or system theme. Your choice follows you to every device.",
      sw: "Badilisha lugha kwa EN | SW na uchague mwonekano wa mwanga, giza au wa kifaa. Chaguo lako linakufuata kwenye kila kifaa.",
    },
    href: "/dashboard/management/settings",
  },
  {
    id: "2026-11-29-search-notifications",
    date: "2026-11-29",
    category: "feature",
    title: { en: "Search everything with Ctrl K", sw: "Tafuta kila kitu kwa Ctrl K" },
    body: {
      en: "Find customers, payments, vouchers, routers and packages from anywhere, and see payment and withdrawal alerts in Notifications.",
      sw: "Tafuta wateja, malipo, vocha, ruta na vifurushi ukiwa popote, na uone arifa za malipo na utoaji wa fedha.",
    },
  },
  {
    id: "2026-11-29-live-lists",
    date: "2026-11-29",
    category: "improvement",
    title: { en: "Live data on every list", sw: "Taarifa halisi kwenye kila orodha" },
    body: {
      en: "Customers, packages, subscriptions, vouchers, sessions, routers and the ledger now show your real data with search and paging.",
      sw: "Wateja, vifurushi, usajili, vocha, vipindi, ruta na daftari la hesabu sasa vinaonyesha taarifa zako halisi pamoja na utafutaji.",
    },
    href: "/dashboard/customers",
  },
  {
    id: "2026-11-29-payment-gateways",
    date: "2026-11-29",
    category: "feature",
    title: { en: "Payment Gateways and unified Payments", sw: "Njia za Malipo na Malipo kwa pamoja" },
    body: {
      en: "Choose how you collect payments, see every payment in one place with filters, and track withdrawals.",
      sw: "Chagua jinsi unavyokusanya malipo, ona malipo yote mahali pamoja pamoja na vichujio, na fuatilia utoaji wa fedha.",
    },
    href: "/dashboard/payments/gateways",
  },
];

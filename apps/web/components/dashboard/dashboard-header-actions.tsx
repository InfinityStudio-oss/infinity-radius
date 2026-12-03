"use client";

import Link from "next/link";
import { Banknote, HandCoins, Receipt, Router as RouterIcon } from "lucide-react";
import { useTranslations } from "next-intl";

const OUTLINED_CLASS =
  "border-outline-variant text-on-surface hover:bg-surface-container-high flex items-center gap-1.5 rounded-lg border h-9 px-3.5 text-sm whitespace-nowrap font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-surface";
const PRIMARY_CLASS =
  "bg-primary text-on-primary flex items-center gap-1.5 rounded-lg h-9 px-3.5 text-sm whitespace-nowrap font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 focus-visible:ring-offset-surface";

/**
 * Quick actions for the dashboard landing page. Each one opens a page where
 * that action really works today (collection dialog, withdrawal dialog,
 * router wizard, payments list) — no shortcut points at a page that cannot
 * perform it.
 */
export function DashboardHeaderActions() {
  const t = useTranslations("dashboard.actions");
  return (
    <>
      <Link href="/dashboard/finance/payments" className={OUTLINED_CLASS}>
        <Receipt size={16} aria-hidden="true" /> {t("viewPayments")}
      </Link>
      <Link href="/dashboard/finance/wallet" className={OUTLINED_CLASS}>
        <Banknote size={16} aria-hidden="true" /> {t("requestWithdrawal")}
      </Link>
      <Link href="/dashboard/network/routers/add" className={OUTLINED_CLASS}>
        <RouterIcon size={16} aria-hidden="true" /> {t("addRouter")}
      </Link>
      <Link href="/dashboard/finance/collections" className={PRIMARY_CLASS}>
        <HandCoins size={16} aria-hidden="true" /> {t("collectPayment")}
      </Link>
    </>
  );
}

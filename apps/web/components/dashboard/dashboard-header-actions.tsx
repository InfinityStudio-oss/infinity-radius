import Link from "next/link";
import { Banknote, HandCoins, Receipt, Router as RouterIcon } from "lucide-react";

const OUTLINED_CLASS =
  "border-outline-variant text-on-surface hover:bg-surface-container-high flex items-center gap-1.5 rounded-lg border px-3.5 py-2 text-sm font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-500";
const PRIMARY_CLASS =
  "bg-primary text-on-primary flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-sm font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-500";

/**
 * Quick actions for the dashboard landing page. Each one opens a page where
 * that action really works today (collection dialog, withdrawal dialog,
 * router wizard, payments list) — no shortcut points at a page that cannot
 * perform it.
 */
export function DashboardHeaderActions() {
  return (
    <>
      <Link href="/dashboard/finance/payments" className={OUTLINED_CLASS}>
        <Receipt size={16} aria-hidden="true" /> View Payments
      </Link>
      <Link href="/dashboard/finance/wallet" className={OUTLINED_CLASS}>
        <Banknote size={16} aria-hidden="true" /> Request Withdrawal
      </Link>
      <Link href="/dashboard/network/routers/add" className={OUTLINED_CLASS}>
        <RouterIcon size={16} aria-hidden="true" /> Add Router
      </Link>
      <Link href="/dashboard/finance/collections" className={PRIMARY_CLASS}>
        <HandCoins size={16} aria-hidden="true" /> Collect Payment
      </Link>
    </>
  );
}

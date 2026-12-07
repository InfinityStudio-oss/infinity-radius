import Link from "next/link";
import { redirect } from "next/navigation";
import { Logo } from "@infinity-radius/ui";
import { getCurrentUserView, getPlatformSubscription, requireUser } from "@/lib/auth";
import { SubscriptionCenter } from "@/components/subscription/subscription-center";
import { SignOutLink } from "@/components/subscription/sign-out-link";
import { SUBSCRIPTION_PAGE_PATH } from "@/lib/platform-subscription";

/**
 * The full-page subscription gate ("Your free trial has ended"). Outside
 * the dashboard layout on purpose, so a blocked tenant can still reach it,
 * pay, and sign out. A tenant with access is sent to the normal
 * Account → Subscription page instead.
 */
export default async function SubscriptionGatePage() {
  await requireUser();
  const view = await getCurrentUserView();
  if (view === null) redirect("/login");
  if (view.roles.includes("SUPER_ADMIN")) redirect("/super-admin");
  if (view.tenant_status !== "ACTIVE") redirect("/dashboard");
  const subscription = await getPlatformSubscription();
  if (subscription === null || !subscription.billing_enabled || subscription.access_allowed) {
    redirect(SUBSCRIPTION_PAGE_PATH);
  }

  return (
    <main className="bg-surface min-h-dvh px-4 py-6 sm:py-10">
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-6">
        <div className="flex items-center justify-between">
          <Link href="/" aria-label="Infinity Billing">
            <Logo />
          </Link>
          <SignOutLink />
        </div>
        <SubscriptionCenter mode="paywall" />
      </div>
    </main>
  );
}

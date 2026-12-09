import { SubscriptionPaymentsAdmin } from "@/components/subscription/admin/subscription-payments-admin";

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<{ tenant?: string }>;
}) {
  const { tenant } = await searchParams;
  return <SubscriptionPaymentsAdmin initialTenantId={tenant ?? ""} />;
}

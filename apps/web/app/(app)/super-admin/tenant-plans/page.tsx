import { redirect } from "next/navigation";

/** Old location of the platform subscriptions overview. */
export default function Page() {
  redirect("/super-admin/subscriptions");
}

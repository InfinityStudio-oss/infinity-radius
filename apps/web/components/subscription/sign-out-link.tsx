"use client";

import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { LogOut } from "lucide-react";
import { clearSignInPreference } from "@/lib/session-persistence";
import { createClient } from "@/lib/supabase/client";

/** Sign out stays available on the subscription gate. */
export function SignOutLink() {
  const t = useTranslations("subscription");
  const router = useRouter();
  async function signOut() {
    clearSignInPreference();
    await createClient().auth.signOut();
    router.replace("/login");
    router.refresh();
  }
  return (
    <button
      type="button"
      onClick={signOut}
      className="text-on-surface-variant hover:text-on-surface flex items-center gap-1.5 text-sm font-semibold"
    >
      <LogOut size={16} aria-hidden="true" /> {t("signOut")}
    </button>
  );
}

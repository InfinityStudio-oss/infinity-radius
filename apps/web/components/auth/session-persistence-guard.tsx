"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { createClient } from "@/lib/supabase/client";
import { clearSignInPreference, shouldEndSession } from "@/lib/session-persistence";

/**
 * Ends the session on the first authenticated page load after the browser
 * was closed, for users who signed in without "Remember me". Renders nothing.
 */
export function SessionPersistenceGuard() {
  const router = useRouter();

  useEffect(() => {
    if (!shouldEndSession()) return;
    clearSignInPreference();
    void createClient()
      .auth.signOut()
      .finally(() => {
        router.replace("/login");
        router.refresh();
      });
  }, [router]);

  return null;
}

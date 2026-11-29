/**
 * "Remember me" for the Supabase session.
 *
 * Supabase keeps the session in persistent cookies. When a user signs in
 * WITHOUT "Remember me", we record that choice in localStorage and set a
 * browser-session cookie (no Max-Age, so the browser drops it when it
 * closes; shared across tabs, unlike sessionStorage). On the next visit to
 * an authenticated area, a missing marker cookie plus the opt-out means the
 * browser was closed since sign-in, so the session is ended.
 *
 * Browser storage can be unavailable (private mode, blocked site data):
 * every access is guarded and failure means "keep the user signed in",
 * the same as today's behaviour.
 */

const REMEMBER_KEY = "ib.auth.remember";
const SESSION_COOKIE = "ib_session_alive";

function setSessionCookie(): void {
  const secure = typeof location !== "undefined" && location.protocol === "https:" ? "; Secure" : "";
  document.cookie = `${SESSION_COOKIE}=1; Path=/; SameSite=Lax${secure}`;
}

function hasSessionCookie(): boolean {
  return document.cookie.split(";").some((part) => part.trim().startsWith(`${SESSION_COOKIE}=`));
}

export function recordSignInPreference(remember: boolean): void {
  try {
    if (remember) {
      localStorage.removeItem(REMEMBER_KEY);
    } else {
      localStorage.setItem(REMEMBER_KEY, "0");
    }
    setSessionCookie();
  } catch {
    // Storage unavailable: fall back to the default persistent session.
  }
}

/** True when the user opted out of "Remember me" and the browser has since been closed. */
export function shouldEndSession(): boolean {
  try {
    return localStorage.getItem(REMEMBER_KEY) === "0" && !hasSessionCookie();
  } catch {
    return false;
  }
}

export function clearSignInPreference(): void {
  try {
    localStorage.removeItem(REMEMBER_KEY);
  } catch {
    // ignore
  }
}

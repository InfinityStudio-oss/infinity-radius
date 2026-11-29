import { beforeEach, describe, expect, it } from "vitest";
import { clearSignInPreference, recordSignInPreference, shouldEndSession } from "./session-persistence";

function closeBrowser() {
  // A browser restart drops session cookies but keeps localStorage.
  document.cookie = "ib_session_alive=; Max-Age=0; Path=/";
}

describe("session persistence (Remember me)", () => {
  beforeEach(() => {
    localStorage.clear();
    closeBrowser();
  });

  it("keeps the session when Remember me was checked, even after a browser restart", () => {
    recordSignInPreference(true);
    closeBrowser();
    expect(shouldEndSession()).toBe(false);
  });

  it("keeps the session within the same browser session when Remember me was unchecked", () => {
    recordSignInPreference(false);
    expect(shouldEndSession()).toBe(false);
  });

  it("ends the session after a browser restart when Remember me was unchecked", () => {
    recordSignInPreference(false);
    closeBrowser();
    expect(shouldEndSession()).toBe(true);
  });

  it("never ends a session with no recorded preference (existing sign-ins)", () => {
    expect(shouldEndSession()).toBe(false);
  });

  it("clearing the preference stops further sign-outs", () => {
    recordSignInPreference(false);
    closeBrowser();
    clearSignInPreference();
    expect(shouldEndSession()).toBe(false);
  });
});

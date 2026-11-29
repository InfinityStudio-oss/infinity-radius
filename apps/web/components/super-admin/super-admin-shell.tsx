"use client";

import type { ReactNode } from "react";
import { WorkspaceShell } from "@/components/workspace/workspace-shell";

/** Super Admin frame — the shared workspace shell in platform mode. */
export function SuperAdminShell({ children }: { children: ReactNode }) {
  return <WorkspaceShell variant="admin">{children}</WorkspaceShell>;
}

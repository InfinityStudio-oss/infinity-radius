"use client";

import type { ReactNode } from "react";
import { WorkspaceShell } from "@/components/workspace/workspace-shell";

/** Tenant dashboard frame — the shared workspace shell in tenant mode. */
export function DashboardShell({ children }: { children: ReactNode }) {
  return <WorkspaceShell variant="tenant">{children}</WorkspaceShell>;
}

"use client";

import { useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { Cable, Copy, Download, Info, Loader2, Plus, RefreshCw, Search, TriangleAlert } from "lucide-react";
import {
  ConfirmationDialog,
  DataTable,
  FilterBar,
  FilterPill,
  PageHeader,
  StatusBadge,
  cn,
} from "@infinity-radius/ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import type { ApiEnvelope, ApiListEnvelope } from "@/lib/api-types";
import { clientEnv } from "@/lib/env";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";
import { queryString } from "@/lib/network";
import { FormField, InfoBanner, Modal, NoticeBar, fieldClass } from "@/components/network/network-ui";

export type PppoeStatus = "PENDING" | "ACTIVE" | "SUSPENDED" | "EXPIRED" | "DISABLED";

export interface PppoeAccount {
  id: string;
  username: string;
  customer_id: string;
  customer_name: string;
  customer_phone: string;
  package_id: string;
  package_name: string;
  router_id: string;
  router_name: string;
  status: PppoeStatus;
  radius_sync_status: "pending" | "synced" | "failed" | "setup_required";
  radius_sync_error: string | null;
  expires_at: string | null;
  suspended_reason: string | null;
  notes: string | null;
  password_changed_at: string | null;
  created_at: string;
}

interface Setup {
  transport: "network_agent" | "direct_database" | "unavailable";
  can_provision: boolean;
  can_query_routers: boolean;
  can_manage: boolean;
}

interface LiveSessions {
  state: "ok" | "setup_required";
  sessions: { account_id: string; username: string; address: string | null; uptime: string | null }[];
  unreachable_routers: string[];
}

interface Option {
  id: string;
  label: string;
}

type Notice = { tone: "success" | "error"; text: string } | null;
type Action = "suspend" | "reactivate" | "renew" | "disable" | "resync" | "disconnect" | "reset-password";

const STATUSES: PppoeStatus[] = ["ACTIVE", "PENDING", "SUSPENDED", "EXPIRED", "DISABLED"];
const STATUS_VARIANT = {
  ACTIVE: "success",
  PENDING: "pending",
  SUSPENDED: "warning",
  EXPIRED: "danger",
  DISABLED: "neutral",
} as const;
const USERNAME = /^[a-z][a-z0-9._-]{2,31}$/;

export function PppoeUsers() {
  const t = useTranslations("pppoe");
  const { token } = useAccessToken();
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<"" | PppoeStatus>("");
  const [notice, setNotice] = useState<Notice>(null);
  const [creating, setCreating] = useState(false);
  const [reveal, setReveal] = useState<{ username: string; password: string } | null>(null);
  const [confirm, setConfirm] = useState<{ account: PppoeAccount; action: Action } | null>(null);
  const [busy, setBusy] = useState(false);
  const [exporting, setExporting] = useState(false);

  const setupQuery = useApiQuery<ApiEnvelope<Setup>>("/api/v1/pppoe/setup");
  const listPath = `/api/v1/pppoe${queryString({ search: search.trim(), status, page_size: 100 })}`;
  const listQuery = useApiQuery<ApiListEnvelope<PppoeAccount>>(listPath);
  const liveQuery = useApiQuery<ApiEnvelope<LiveSessions>>("/api/v1/pppoe/sessions");

  const setup = setupQuery.data?.data ?? null;
  const rows = listQuery.data?.data ?? [];
  const live = liveQuery.data?.data ?? null;
  const online = useMemo(() => new Map((live?.sessions ?? []).map((s) => [s.account_id, s])), [live]);
  const canManage = setup?.can_manage ?? false;

  async function run(account: PppoeAccount, action: Action) {
    setBusy(true);
    setNotice(null);
    try {
      if (action === "reset-password") {
        const result = await apiMutate<ApiEnvelope<{ account: PppoeAccount; password: string }>>(
          `/api/v1/pppoe/${account.id}/reset-password`,
          { accessToken: token, body: {} },
        );
        setReveal({ username: result.data.account.username, password: result.data.password });
      } else if (action === "disconnect") {
        const result = await apiMutate<ApiEnvelope<{ disconnected: boolean; detail: string | null }>>(
          `/api/v1/pppoe/${account.id}/disconnect`,
          { accessToken: token },
        );
        setNotice({
          tone: "success",
          text: result.data.disconnected ? t("disconnected", { username: account.username }) : t("notConnected"),
        });
        liveQuery.refetch();
      } else {
        const result = await apiMutate<ApiEnvelope<PppoeAccount>>(`/api/v1/pppoe/${account.id}/${action}`, {
          accessToken: token,
          body: {},
        });
        const sync = result.data.radius_sync_status;
        setNotice(
          sync === "synced"
            ? { tone: "success", text: t(`done.${action}`, { username: account.username }) }
            : { tone: "error", text: t("syncProblem", { state: t(`sync.${sync}`) }) },
        );
      }
      listQuery.refetch();
    } catch (err) {
      setNotice({ tone: "error", text: err instanceof ApiClientError ? err.message : t("genericError") });
    } finally {
      setBusy(false);
      setConfirm(null);
    }
  }

  async function exportCsv() {
    setExporting(true);
    try {
      // Authenticated fetch, then a local blob: the export never travels via
      // a URL that could be shared or cached without the token.
      const response = await fetch(
        `${clientEnv.NEXT_PUBLIC_API_BASE_URL}/api/v1/pppoe/export.csv${queryString({ search: search.trim(), status })}`,
        { headers: token ? { Authorization: `Bearer ${token}` } : {} },
      );
      if (!response.ok) throw new Error(String(response.status));
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement("a");
      link.href = url;
      link.download = "pppoe-users.csv";
      link.click();
      URL.revokeObjectURL(url);
    } catch {
      setNotice({ tone: "error", text: t("exportFailed") });
    } finally {
      setExporting(false);
    }
  }

  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => void exportCsv()}
              disabled={exporting}
              className="border-outline-variant/60 text-on-surface inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-sm font-semibold disabled:opacity-60"
            >
              {exporting ? <Loader2 size={14} className="animate-spin" aria-hidden="true" /> : <Download size={14} aria-hidden="true" />}
              {t("export")}
            </button>
            {canManage && (
              <button
                type="button"
                onClick={() => setCreating(true)}
                className="bg-primary text-on-primary inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-semibold"
              >
                <Plus size={14} aria-hidden="true" /> {t("create")}
              </button>
            )}
          </div>
        }
      />
      <NoticeBar notice={notice} />

      {setup && !setup.can_provision && (
        <InfoBanner icon={<TriangleAlert size={16} />} tone="warning" title={t("setup.title")}>
          {t("setup.body")}
        </InfoBanner>
      )}
      {setup && setup.can_provision && !setup.can_query_routers && (
        <InfoBanner icon={<Info size={16} />} tone="info">
          {t("setup.noAgent")}
        </InfoBanner>
      )}

      <FilterBar>
        <label className="relative flex min-w-56 flex-1 items-center">
          <Search size={14} className="text-on-surface-variant absolute left-3" aria-hidden="true" />
          <input
            type="search"
            aria-label={t("search")}
            placeholder={t("search")}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className={cn(fieldClass, "pl-8")}
          />
        </label>
        <FilterPill active={status === ""} onClick={() => setStatus("")}>
          {t("all")}
        </FilterPill>
        {STATUSES.map((s) => (
          <FilterPill key={s} active={status === s} onClick={() => setStatus(s)}>
            {t(`status.${s}`)}
          </FilterPill>
        ))}
      </FilterBar>

      <DataTable<PppoeAccount>
        rows={rows}
        state={
          listQuery.state === "loading" && !listQuery.data
            ? "loading"
            : listQuery.state === "error"
              ? "error"
              : rows.length === 0
                ? "empty"
                : "success"
        }
        emptyState={{
          icon: <Cable size={28} />,
          title: t("emptyTitle"),
          description: search || status ? undefined : t("emptyBody"),
        }}
        errorState={{ title: t("loadError"), onRetry: listQuery.refetch }}
        columns={[
          {
            key: "username",
            header: t("columns.username"),
            render: (a) => (
              <span className="flex items-center gap-2">
                <span
                  className={cn("h-2 w-2 shrink-0 rounded-full", online.has(a.id) ? "bg-emerald-500" : "bg-outline-variant")}
                  aria-label={online.has(a.id) ? t("online") : t("offline")}
                  title={online.get(a.id)?.uptime ? `${t("online")} · ${online.get(a.id)?.uptime}` : undefined}
                />
                <span className="font-mono text-xs">{a.username}</span>
              </span>
            ),
          },
          {
            key: "customer",
            header: t("columns.customer"),
            render: (a) => (
              <span className="flex flex-col">
                <span>{a.customer_name}</span>
                <span className="text-on-surface-variant text-xs">{a.customer_phone}</span>
              </span>
            ),
          },
          { key: "package", header: t("columns.package"), render: (a) => a.package_name },
          { key: "router", header: t("columns.router"), render: (a) => a.router_name },
          {
            key: "status",
            header: t("columns.status"),
            render: (a) => (
              <span className="flex flex-col gap-0.5">
                <StatusBadge variant={STATUS_VARIANT[a.status]} label={t(`status.${a.status}`)} />
                {a.radius_sync_status !== "synced" && (
                  <span className="text-[11px] text-amber-700 dark:text-amber-300">{t(`sync.${a.radius_sync_status}`)}</span>
                )}
              </span>
            ),
          },
          {
            key: "expires",
            header: t("columns.expires"),
            render: (a) => (a.expires_at ? formatDateTime(a.expires_at) : t("noExpiry")),
          },
          ...(canManage
            ? [
                {
                  key: "actions",
                  header: t("columns.actions"),
                  render: (a: PppoeAccount) => (
                    <RowActions account={a} onAction={(action) => setConfirm({ account: a, action })} live={setup?.can_query_routers ?? false} />
                  ),
                },
              ]
            : []),
        ]}
      />

      {live && live.unreachable_routers.length > 0 && (
        <p className="text-on-surface-variant text-xs">{t("unreachable", { count: live.unreachable_routers.length })}</p>
      )}

      {creating && (
        <CreateModal
          token={token}
          onClose={() => setCreating(false)}
          onCreated={(account, password) => {
            setCreating(false);
            setReveal({ username: account.username, password });
            setNotice(
              account.radius_sync_status === "synced"
                ? { tone: "success", text: t("created", { username: account.username }) }
                : { tone: "error", text: t("createdNotSynced", { state: t(`sync.${account.radius_sync_status}`) }) },
            );
            listQuery.refetch();
          }}
        />
      )}

      {reveal && <PasswordReveal username={reveal.username} password={reveal.password} onClose={() => setReveal(null)} />}

      <ConfirmationDialog
        open={confirm !== null}
        onOpenChange={(open) => !open && setConfirm(null)}
        title={confirm ? t(`confirm.${confirm.action}.title`, { username: confirm.account.username }) : ""}
        description={confirm ? t(`confirm.${confirm.action}.body`) : undefined}
        confirmLabel={confirm ? t(`actions.${confirm.action}`) : undefined}
        destructive={confirm?.action === "disable" || confirm?.action === "suspend" || confirm?.action === "disconnect"}
        busy={busy}
        onConfirm={() => confirm && void run(confirm.account, confirm.action)}
      />
    </div>
  );
}

function RowActions({ account, onAction, live }: { account: PppoeAccount; onAction: (a: Action) => void; live: boolean }) {
  const t = useTranslations("pppoe");
  const actions: Action[] = [];
  if (account.status === "ACTIVE" || account.status === "PENDING") actions.push("suspend");
  if (account.status === "SUSPENDED") actions.push("reactivate");
  if (account.status !== "DISABLED") actions.push("renew");
  if (account.radius_sync_status !== "synced") actions.push("resync");
  actions.push("reset-password");
  if (live) actions.push("disconnect");
  if (account.status !== "DISABLED") actions.push("disable");
  return (
    <select
      aria-label={t("actionsFor", { username: account.username })}
      className={cn(fieldClass, "w-auto py-1 text-xs")}
      value=""
      onChange={(e) => {
        if (e.target.value) onAction(e.target.value as Action);
      }}
    >
      <option value="">{t("columns.actions")}</option>
      {actions.map((a) => (
        <option key={a} value={a}>
          {t(`actions.${a}`)}
        </option>
      ))}
    </select>
  );
}

function PasswordReveal({ username, password, onClose }: { username: string; password: string; onClose: () => void }) {
  const t = useTranslations("pppoe.reveal");
  const [copied, setCopied] = useState(false);
  return (
    <Modal open title={t("title")} onClose={onClose} closeLabel={t("close")}>
      <div className="flex flex-col gap-4">
        <InfoBanner icon={<TriangleAlert size={16} />} tone="warning">
          {t("once")}
        </InfoBanner>
        <dl className="bg-surface-container-low grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 rounded-xl p-4 text-sm">
          <dt className="text-on-surface-variant">{t("username")}</dt>
          <dd className="font-mono">{username}</dd>
          <dt className="text-on-surface-variant">{t("password")}</dt>
          <dd className="font-mono" data-testid="pppoe-password">
            {password}
          </dd>
        </dl>
        <div className="flex justify-end gap-2">
          <button
            type="button"
            onClick={() => {
              void navigator.clipboard?.writeText(password).then(() => setCopied(true));
            }}
            className="border-outline-variant/60 inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-sm font-semibold"
          >
            <Copy size={14} aria-hidden="true" /> {copied ? t("copied") : t("copy")}
          </button>
          <button type="button" onClick={onClose} className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold">
            {t("done")}
          </button>
        </div>
      </div>
    </Modal>
  );
}

function CreateModal({
  token,
  onClose,
  onCreated,
}: {
  token: string | null;
  onClose: () => void;
  onCreated: (account: PppoeAccount, password: string) => void;
}) {
  const t = useTranslations("pppoe.form");
  const [customerSearch, setCustomerSearch] = useState("");
  const customers = useApiQuery<ApiListEnvelope<{ id: string; first_name: string | null; last_name: string | null; phone: string; customer_number: string }>>(
    `/api/v1/customers${queryString({ search: customerSearch.trim(), page_size: 20 })}`,
  );
  const packages = useApiQuery<ApiListEnvelope<{ id: string; name: string; status: string }>>("/api/v1/packages?page_size=100");
  const routers = useApiQuery<ApiListEnvelope<{ id: string; name: string }>>("/api/v1/routers?page_size=100");
  const [customerId, setCustomerId] = useState("");
  const [packageId, setPackageId] = useState("");
  const [routerId, setRouterId] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [sendSms, setSendSms] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const customerOptions: Option[] = (customers.data?.data ?? []).map((c) => ({
    id: c.id,
    label: `${[c.first_name, c.last_name].filter(Boolean).join(" ") || c.customer_number} · ${c.phone}`,
  }));
  const usernameOk = USERNAME.test(username.trim().toLowerCase());
  const passwordOk = password === "" || (password.length >= 8 && password.length <= 64 && !/\s/.test(password));

  async function submit() {
    setSaving(true);
    setError(null);
    try {
      const result = await apiMutate<ApiEnvelope<{ account: PppoeAccount; password: string }>>("/api/v1/pppoe", {
        accessToken: token,
        body: {
          customer_id: customerId,
          package_id: packageId,
          router_id: routerId,
          username: username.trim().toLowerCase(),
          password: password || null,
          send_sms: sendSms,
        },
      });
      setPassword("");
      onCreated(result.data.account, result.data.password);
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : t("error"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Modal open title={t("title")} onClose={onClose} closeLabel={t("cancel")}>
      <form
        className="flex flex-col gap-4"
        autoComplete="off"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <FormField label={t("customer")}>
          <input
            type="search"
            className={fieldClass}
            placeholder={t("customerSearch")}
            value={customerSearch}
            onChange={(e) => setCustomerSearch(e.target.value)}
          />
          <select className={fieldClass} value={customerId} onChange={(e) => setCustomerId(e.target.value)} aria-label={t("customer")}>
            <option value="">{t("choose")}</option>
            {customerOptions.map((c) => (
              <option key={c.id} value={c.id}>
                {c.label}
              </option>
            ))}
          </select>
        </FormField>
        <FormField label={t("username")} hint={t("usernameHint")}>
          <input
            className={cn(fieldClass, "font-mono")}
            value={username}
            maxLength={32}
            spellCheck={false}
            onChange={(e) => setUsername(e.target.value)}
          />
        </FormField>
        <div className="grid gap-3 sm:grid-cols-2">
          <FormField label={t("package")}>
            <select className={fieldClass} value={packageId} onChange={(e) => setPackageId(e.target.value)}>
              <option value="">{t("choose")}</option>
              {(packages.data?.data ?? [])
                .filter((p) => p.status !== "archived")
                .map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
            </select>
          </FormField>
          <FormField label={t("router")}>
            <select className={fieldClass} value={routerId} onChange={(e) => setRouterId(e.target.value)}>
              <option value="">{t("choose")}</option>
              {(routers.data?.data ?? []).map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name}
                </option>
              ))}
            </select>
          </FormField>
        </div>
        <FormField label={t("password")} hint={t("passwordHint")}>
          <input
            type="password"
            autoComplete="new-password"
            className={cn(fieldClass, "font-mono")}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </FormField>
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-1" checked={sendSms} onChange={(e) => setSendSms(e.target.checked)} />
          <span>
            {t("sendSms")}
            <span className="text-on-surface-variant block text-xs">{t("sendSmsHint")}</span>
          </span>
        </label>
        {error && (
          <p role="alert" className="text-sm text-red-600">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="text-on-surface-variant rounded-lg px-4 py-2 text-sm font-semibold">
            {t("cancel")}
          </button>
          <button
            type="submit"
            disabled={saving || !customerId || !packageId || !routerId || !usernameOk || !passwordOk}
            className="bg-primary text-on-primary inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
          >
            {saving ? <Loader2 size={14} className="animate-spin" aria-hidden="true" /> : <RefreshCw size={14} aria-hidden="true" />}
            {t("submit")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

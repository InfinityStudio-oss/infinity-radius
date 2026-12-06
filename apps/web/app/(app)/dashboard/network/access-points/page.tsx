"use client";

import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { BookOpenCheck, Info, Pencil, Plus, Trash2, Wifi } from "lucide-react";
import {
  ConfirmationDialog,
  DataTable,
  ErrorState,
  FilterBar,
  FilterPill,
  LoadingSkeleton,
  PageHeader,
  SearchInput,
  StatusBadge,
} from "@infinity-radius/ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import type { ApiEnvelope, ApiListEnvelope } from "@/lib/api-types";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { formatDateTime } from "@/lib/payment-gateways";
import {
  ALLOWED_MANAGEMENT,
  queryString,
  type AccessPoint,
  type AccessPointOverview,
  type RouterOverview,
} from "@/lib/network";
import {
  FormField,
  InfoBanner,
  KpiTile,
  Modal,
  NoticeBar,
  fieldClass,
  stateVariant,
} from "@/components/network/network-ui";

type Vendor = AccessPoint["vendor"];
const VENDORS: Vendor[] = ["mikrotik", "tp_link_omada", "other"];
const STATUSES = ["online", "offline", "unknown"] as const;

interface FormState {
  id: string | null;
  name: string;
  vendor: Vendor;
  management_type: AccessPoint["management_type"];
  model: string;
  mac_address: string;
  ip_address: string;
  router_id: string;
  location_id: string;
  notes: string;
}

const EMPTY_FORM: FormState = {
  id: null,
  name: "",
  vendor: "mikrotik",
  management_type: "router_managed",
  model: "",
  mac_address: "",
  ip_address: "",
  router_id: "",
  location_id: "",
  notes: "",
};

export default function AccessPointsPage() {
  const t = useTranslations("network.accessPoints");
  const tn = useTranslations("network");
  const { token } = useAccessToken();
  const router = useRouter();
  const [search, setSearch] = useState("");
  const [vendor, setVendor] = useState<Vendor | "">("");
  const [status, setStatus] = useState<string>("");
  // Arriving from "Add Device" (?add=1, or ?add=tp_link_omada) opens the
  // register form straight away, with the chosen vendor preselected.
  const addParam = useSearchParams().get("add");
  const [form, setForm] = useState<FormState | null>(() => {
    if (!addParam) return null;
    const vendor = (VENDORS as string[]).includes(addParam) ? (addParam as Vendor) : EMPTY_FORM.vendor;
    return { ...EMPTY_FORM, vendor, management_type: ALLOWED_MANAGEMENT[vendor][0] ?? "standalone" };
  });
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState<AccessPoint | null>(null);

  const [notice, setNotice] = useState<{ tone: "success" | "error"; text: string } | null>(null);

  const query = useApiQuery<ApiEnvelope<AccessPointOverview>>(
    `/api/v1/access-points${queryString({ search: search.trim(), vendor, status })}`,
  );
  const routers = useApiQuery<ApiEnvelope<RouterOverview>>(form ? "/api/v1/routers/overview" : null);
  const locations = useApiQuery<ApiListEnvelope<{ id: string; name: string }>>(
    form ? "/api/v1/locations?page_size=100" : null,
  );

  const data = query.data?.data ?? null;

  function openEdit(ap: AccessPoint) {
    setFormError(null);
    setForm({
      id: ap.id,
      name: ap.name,
      vendor: ap.vendor,
      management_type: ap.management_type,
      model: ap.model ?? "",
      mac_address: ap.mac_address ?? "",
      ip_address: ap.ip_address ?? "",
      router_id: ap.router_id ?? "",
      location_id: ap.location_id ?? "",
      notes: ap.notes ?? "",
    });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!form) return;
    setSaving(true);
    setFormError(null);
    const common = {
      name: form.name.trim(),
      model: form.model.trim() || null,
      mac_address: form.mac_address.trim() || null,
      ip_address: form.ip_address.trim() || null,
      router_id: form.router_id || null,
      location_id: form.location_id || null,
      notes: form.notes.trim() || null,
    };
    try {
      if (form.id) {
        await apiMutate(`/api/v1/access-points/${form.id}`, { accessToken: token, method: "PATCH", body: common });
      } else {
        const created = await apiMutate<ApiEnvelope<AccessPoint>>("/api/v1/access-points", {
          accessToken: token,
          body: { ...common, vendor: form.vendor, management_type: form.management_type },
        });
        // Straight to the setup instructions, so nobody has to remember them.
        router.push(`/dashboard/network/access-points/${created.data.id}/setup`);
        return;
      }
      setNotice({ tone: "success", text: t(form.id ? "notices.updated" : "notices.created") });
      setForm(null);
      query.refetch();
    } catch (err) {
      setFormError(err instanceof ApiClientError ? err.message : tn("common.genericError"));
    } finally {
      setSaving(false);
    }
  }

  async function confirmDelete() {
    if (!deleting) return;
    setSaving(true);
    try {
      await apiMutate(`/api/v1/access-points/${deleting.id}`, { accessToken: token, method: "DELETE" });
      setNotice({ tone: "success", text: t("notices.deleted") });
      query.refetch();
    } catch (err) {
      setNotice({ tone: "error", text: err instanceof ApiClientError ? err.message : tn("common.genericError") });
    } finally {
      setSaving(false);
      setDeleting(null);
    }
  }

  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      actions={
        data?.can_manage && (
          <button
            type="button"
            onClick={() => {
              setFormError(null);
              setForm(EMPTY_FORM);
            }}
            className="bg-primary text-on-primary flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm font-semibold"
          >
            <Plus size={16} /> {t("add")}
          </button>
        )
      }
    />
  );

  if (!data) {
    return (
      <div className="flex flex-col gap-5">
        {header}
        {query.state === "error" ? (
          <ErrorState
            title={tn("common.loadError")}
            description={query.error?.status === 403 ? tn("common.noAccess") : query.error?.message}
            onRetry={query.refetch}
          />
        ) : (
          <LoadingSkeleton className="h-72 w-full rounded-2xl" />
        )}
      </div>
    );
  }

  const { summary } = data;
  const filtered = Boolean(search || vendor || status);

  return (
    <div className="flex flex-col gap-5">
      {header}
      <NoticeBar notice={notice} />

      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
        <KpiTile label={t("kpi.total")} value={summary.total} />
        <KpiTile label={t("kpi.online")} value={summary.online} tone="success" />
        <KpiTile label={t("kpi.offline")} value={summary.offline} tone={summary.offline ? "danger" : "default"} />
        <KpiTile label={t("kpi.unknown")} value={summary.unknown} />
        <KpiTile
          label={t("kpi.clients")}
          value={summary.active_clients ?? tn("common.noData")}
          tone={summary.active_clients === null ? "muted" : "default"}
        />
        <KpiTile label={t("kpi.pendingSync")} value={summary.pending_sync} />
      </div>

      <InfoBanner icon={<Info size={16} />}>{t("statusNote")}</InfoBanner>

      <div className="flex flex-col gap-3">
        <SearchInput
          placeholder={t("searchPlaceholder")}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          containerClassName="max-w-md"
        />
        <FilterBar>
          <span className="text-on-surface-variant text-xs font-semibold">{t("filters.vendor")}</span>
          <FilterPill active={vendor === ""} onClick={() => setVendor("")}>
            {tn("common.all")}
          </FilterPill>
          {VENDORS.map((v) => (
            <FilterPill key={v} active={vendor === v} onClick={() => setVendor(v)}>
              {t(`vendors.${v}`)}
            </FilterPill>
          ))}
          <span className="text-on-surface-variant ml-3 text-xs font-semibold">{t("filters.status")}</span>
          <FilterPill active={status === ""} onClick={() => setStatus("")}>
            {tn("common.all")}
          </FilterPill>
          {STATUSES.map((s) => (
            <FilterPill key={s} active={status === s} onClick={() => setStatus(s)}>
              {tn(`state.${s}`)}
            </FilterPill>
          ))}
        </FilterBar>
      </div>

      <DataTable<AccessPoint>
        rows={data.items}
        state={data.items.length === 0 ? "empty" : "success"}
        emptyState={{
          icon: <Wifi size={28} />,
          title: filtered ? t("noMatches") : t("empty"),
          description: filtered ? undefined : t("emptyBody"),
        }}
        columns={[
          {
            key: "name",
            header: t("columns.name"),
            render: (ap) => (
              <div className="min-w-0">
                <p className="text-on-surface font-semibold">{ap.name}</p>
                <p className="text-on-surface-variant font-mono text-xs">
                  {[ap.model, ap.mac_address, ap.ip_address].filter(Boolean).join(" · ") || "—"}
                </p>
              </div>
            ),
          },
          {
            key: "vendor",
            header: t("columns.vendor"),
            render: (ap) => (
              <div className="text-sm">
                <p>{t(`vendors.${ap.vendor}`)}</p>
                <p className="text-on-surface-variant text-xs">{t(`management.${ap.management_type}`)}</p>
              </div>
            ),
          },
          {
            key: "router",
            header: t("columns.router"),
            render: (ap) => (
              <div className="text-sm">
                <p>{ap.router_name ?? "—"}</p>
                <p className="text-on-surface-variant text-xs">{ap.location_name ?? ""}</p>
              </div>
            ),
          },
          {
            key: "radius",
            header: t("columns.radius"),
            render: (ap) => <StatusBadge variant={stateVariant(ap.radius_state)} label={tn(`state.${ap.radius_state}`)} />,
          },
          {
            key: "status",
            header: t("columns.status"),
            render: (ap) => (
              <StatusBadge
                variant={stateVariant(ap.status)}
                label={tn.has(`state.${ap.status}`) ? tn(`state.${ap.status}`) : ap.status}
              />
            ),
          },
          {
            key: "clients",
            header: t("columns.clients"),
            align: "right",
            render: (ap) => (ap.client_count === null ? <span className="text-on-surface-variant">—</span> : ap.client_count),
          },
          {
            key: "last_seen_at",
            header: t("columns.lastSeen"),
            render: (ap) => formatDateTime(ap.last_seen_at, tn("common.never")),
          },
          ...(data.can_manage
            ? [
                {
                  key: "actions",
                  header: "",
                  align: "right" as const,
                  render: (ap: AccessPoint) => (
                    <div className="flex justify-end gap-1">
                      <Link
                        href={`/dashboard/network/access-points/${ap.id}/setup`}
                        aria-label={`${t("setupGuide")} ${ap.name}`}
                        title={t("setupGuide")}
                        className="text-on-surface-variant hover:text-on-surface rounded p-1.5"
                      >
                        <BookOpenCheck size={15} />
                      </Link>
                      <button
                        type="button"
                        onClick={() => openEdit(ap)}
                        aria-label={`${tn("common.edit")} ${ap.name}`}
                        className="text-on-surface-variant hover:text-on-surface rounded p-1.5"
                      >
                        <Pencil size={15} />
                      </button>
                      <button
                        type="button"
                        onClick={() => setDeleting(ap)}
                        aria-label={`${tn("common.delete")} ${ap.name}`}
                        className="text-on-surface-variant rounded p-1.5 hover:text-red-600"
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                  ),
                },
              ]
            : []),
        ]}
      />

      <section className="flex flex-col gap-2">
        <h2 className="text-on-surface text-sm font-bold">{t("support")}</h2>
        <div className="grid gap-3 md:grid-cols-3">
          {data.vendors.map((v) => (
            <div key={v.vendor} className="bg-surface-container-lowest border-outline-variant/30 rounded-xl border p-4">
              <p className="text-on-surface font-semibold">{v.name}</p>
              <dl className="mt-2 flex flex-col gap-1.5 text-sm">
                <div className="flex items-center justify-between gap-2">
                  <dt className="text-on-surface-variant">{t("inventory")}</dt>
                  <dd>
                    <StatusBadge variant={stateVariant(v.inventory)} label={tn(`availability.${v.inventory}`)} />
                  </dd>
                </div>
                <div className="flex items-center justify-between gap-2">
                  <dt className="text-on-surface-variant">{t("liveStatus")}</dt>
                  <dd>
                    <StatusBadge variant={stateVariant(v.live_status)} label={tn(`availability.${v.live_status}`)} />
                  </dd>
                </div>
              </dl>
              <p className="text-on-surface-variant mt-2 text-xs">{v.note}</p>
            </div>
          ))}
        </div>
      </section>

      <Modal
        open={form !== null}
        title={form?.id ? t("form.editTitle") : t("form.addTitle")}
        onClose={() => setForm(null)}
        closeLabel={tn("common.cancel")}
      >
        {form && (
          <form className="flex flex-col gap-3" onSubmit={submit}>
            <FormField label={t("form.name")}>
              <input
                required
                maxLength={80}
                className={fieldClass}
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </FormField>
            <div className="grid gap-3 sm:grid-cols-2">
              <FormField label={t("form.vendor")}>
                <select
                  className={fieldClass}
                  disabled={form.id !== null}
                  value={form.vendor}
                  onChange={(e) => {
                    const next = e.target.value as Vendor;
                    setForm({ ...form, vendor: next, management_type: ALLOWED_MANAGEMENT[next][0] ?? "standalone" });
                  }}
                >
                  {VENDORS.map((v) => (
                    <option key={v} value={v}>
                      {t(`vendors.${v}`)}
                    </option>
                  ))}
                </select>
              </FormField>
              <FormField label={t("form.management")}>
                <select
                  className={fieldClass}
                  disabled={form.id !== null}
                  value={form.management_type}
                  onChange={(e) => setForm({ ...form, management_type: e.target.value as AccessPoint["management_type"] })}
                >
                  {ALLOWED_MANAGEMENT[form.vendor].map((m) => (
                    <option key={m} value={m}>
                      {t(`management.${m}`)}
                    </option>
                  ))}
                </select>
              </FormField>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <FormField label={t("form.model")}>
                <input maxLength={80} className={fieldClass} value={form.model} onChange={(e) => setForm({ ...form, model: e.target.value })} />
              </FormField>
              <FormField label={t("form.mac")}>
                <input
                  maxLength={32}
                  className={`${fieldClass} font-mono`}
                  placeholder="AA:BB:CC:DD:EE:FF"
                  value={form.mac_address}
                  onChange={(e) => setForm({ ...form, mac_address: e.target.value })}
                />
              </FormField>
            </div>
            <FormField label={t("form.ip")}>
              <input
                maxLength={64}
                className={`${fieldClass} font-mono`}
                value={form.ip_address}
                onChange={(e) => setForm({ ...form, ip_address: e.target.value })}
              />
            </FormField>
            <div className="grid gap-3 sm:grid-cols-2">
              <FormField label={t("form.router")}>
                <select className={fieldClass} value={form.router_id} onChange={(e) => setForm({ ...form, router_id: e.target.value })}>
                  <option value="">{t("form.none")}</option>
                  {(routers.data?.data.items ?? []).map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.name}
                    </option>
                  ))}
                </select>
              </FormField>
              <FormField label={t("form.location")}>
                <select className={fieldClass} value={form.location_id} onChange={(e) => setForm({ ...form, location_id: e.target.value })}>
                  <option value="">{t("form.none")}</option>
                  {(locations.data?.data ?? []).map((l) => (
                    <option key={l.id} value={l.id}>
                      {l.name}
                    </option>
                  ))}
                </select>
              </FormField>
            </div>
            <FormField label={t("form.notes")}>
              <textarea rows={2} maxLength={500} className={fieldClass} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
            </FormField>
            <p className="text-on-surface-variant text-xs">{t("form.statusHint")}</p>
            {formError && <p className="text-sm text-red-600">{formError}</p>}
            <div className="flex justify-end gap-2 pt-1">
              <button type="button" onClick={() => setForm(null)} className="text-on-surface-variant rounded-lg px-3 py-2 text-sm font-semibold">
                {tn("common.cancel")}
              </button>
              <button
                type="submit"
                disabled={saving || form.name.trim().length === 0}
                className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-50"
              >
                {tn("common.save")}
              </button>
            </div>
          </form>
        )}
      </Modal>

      <ConfirmationDialog
        open={deleting !== null}
        onOpenChange={(open) => !open && setDeleting(null)}
        title={t("confirmDelete", { name: deleting?.name ?? "" })}
        description={t("confirmDeleteBody")}
        confirmLabel={tn("common.delete")}
        destructive
        busy={saving}
        onConfirm={() => void confirmDelete()}
      />
    </div>
  );
}

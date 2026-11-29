"use client";

import { useEffect, useState, type FormEvent } from "react";
import { Loader2, Plus, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { ErrorState } from "@infinity-radius/ui";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useCurrentUser } from "@/lib/hooks/use-current-user";
import { aiGet, aiSend, type AIStatus } from "@/lib/ai/client";

interface Entry {
  id: string;
  doc_type: string;
  title: string;
  body: string;
  customer_visible: boolean;
  updated_at: string;
}

const TYPES = [
  "operating_hours",
  "support_contact",
  "payment_instructions",
  "package_info",
  "faq",
  "installation",
  "service_area",
  "other",
] as const;
const MANAGERS = ["TENANT_OWNER", "TENANT_ADMIN"];
const INPUT =
  "border-outline bg-surface text-on-surface focus-visible:border-primary w-full rounded-lg border px-3 py-2 text-sm outline-none";

/** Tenant-written knowledge Infinity AI may quote. Shown only when the
 * assistant is enabled; editable by the owner and admins. */
export function AIKnowledgeSettings() {
  const t = useTranslations("ai.knowledge");
  const { token, ready } = useAccessToken();
  const { data: me } = useCurrentUser();
  const canEdit = Boolean(me?.data?.roles?.some((r) => MANAGERS.includes(r)));
  const [enabled, setEnabled] = useState(false);
  const [entries, setEntries] = useState<Entry[] | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [form, setForm] = useState({ doc_type: "operating_hours", title: "", body: "", customer_visible: true });
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!ready || !token) return;
    let cancelled = false;
    aiGet<AIStatus>("/status", token)
      .then(async (status) => {
        if (cancelled || !status.enabled) return;
        setEnabled(true);
        const rows = await aiGet<Entry[]>("/knowledge", token);
        if (!cancelled) setEntries(rows);
      })
      .catch(() => !cancelled && setLoadFailed(true));
    return () => {
      cancelled = true;
    };
  }, [ready, token, attempt]);

  if (!enabled && !loadFailed) return null;

  async function add(event: FormEvent) {
    event.preventDefault();
    if (!token) return;
    setSaving(true);
    setSaveError(false);
    try {
      const created = await aiSend<Entry>("/knowledge", token, form);
      if (created) setEntries((prev) => [created, ...(prev ?? [])]);
      setForm((f) => ({ ...f, title: "", body: "" }));
    } catch {
      setSaveError(true);
    } finally {
      setSaving(false);
    }
  }

  async function remove(id: string) {
    if (!token) return;
    try {
      await aiSend(`/knowledge/${id}`, token, undefined, "DELETE");
      setEntries((prev) => (prev ?? []).filter((e) => e.id !== id));
    } catch {
      setSaveError(true);
    }
  }

  return (
    <section aria-labelledby="ai-knowledge-title" className="bg-surface-container-low border-outline-variant/60 rounded-2xl border p-5">
      <h2 id="ai-knowledge-title" className="text-on-surface font-semibold">
        {t("title")}
      </h2>
      <p className="text-on-surface-variant mt-1 text-sm">{t("description")}</p>

      {loadFailed ? (
        <div className="mt-4">
          <ErrorState
            title={t("loadError")}
            onRetry={() => {
              setLoadFailed(false);
              setAttempt((n) => n + 1);
            }}
          />
        </div>
      ) : (
        <>
          {canEdit ? (
            <form onSubmit={add} className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="flex flex-col gap-1 text-sm">
                <span className="text-on-surface font-medium">{t("type")}</span>
                <select value={form.doc_type} onChange={(e) => setForm({ ...form, doc_type: e.target.value })} className={INPUT}>
                  {TYPES.map((type) => (
                    <option key={type} value={type}>
                      {t(`types.${type}`)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex flex-col gap-1 text-sm">
                <span className="text-on-surface font-medium">{t("entryTitle")}</span>
                <input
                  required
                  maxLength={160}
                  value={form.title}
                  onChange={(e) => setForm({ ...form, title: e.target.value })}
                  className={INPUT}
                />
              </label>
              <label className="flex flex-col gap-1 text-sm sm:col-span-2">
                <span className="text-on-surface font-medium">{t("body")}</span>
                <textarea
                  required
                  rows={3}
                  maxLength={4000}
                  value={form.body}
                  onChange={(e) => setForm({ ...form, body: e.target.value })}
                  className={INPUT}
                />
              </label>
              <label className="text-on-surface flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={form.customer_visible}
                  onChange={(e) => setForm({ ...form, customer_visible: e.target.checked })}
                />
                {t("customerVisible")}
              </label>
              <div className="flex items-center justify-end gap-3">
                {saveError && (
                  <span role="alert" className="text-danger text-xs">
                    {t("saveError")}
                  </span>
                )}
                <button
                  type="submit"
                  disabled={saving}
                  className="bg-primary text-on-primary inline-flex items-center gap-1.5 rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-60"
                >
                  {saving ? <Loader2 size={14} className="animate-spin" aria-hidden="true" /> : <Plus size={14} aria-hidden="true" />}
                  {t("add")}
                </button>
              </div>
            </form>
          ) : (
            <p className="text-on-surface-variant mt-3 text-xs">{t("readOnly")}</p>
          )}

          {entries !== null && entries.length === 0 && (
            <div className="border-outline-variant/60 mt-4 rounded-xl border border-dashed p-4 text-center">
              <p className="text-on-surface text-sm font-medium">{t("empty")}</p>
              <p className="text-on-surface-variant mt-1 text-xs">{t("emptyDescription")}</p>
            </div>
          )}
          {entries && entries.length > 0 && (
            <ul className="mt-4 flex flex-col gap-2">
              {entries.map((entry) => (
                <li key={entry.id} className="border-outline-variant/60 flex items-start gap-3 rounded-xl border p-3">
                  <div className="min-w-0 flex-1">
                    <p className="text-on-surface-variant text-[11px] font-semibold uppercase tracking-wide">
                      {t.has(`types.${entry.doc_type}`) ? t(`types.${entry.doc_type}`) : entry.doc_type}
                    </p>
                    <p className="text-on-surface text-sm font-medium">{entry.title}</p>
                    <p className="text-on-surface-variant mt-0.5 whitespace-pre-wrap text-xs">{entry.body}</p>
                  </div>
                  {canEdit && (
                    <button
                      type="button"
                      onClick={() => void remove(entry.id)}
                      aria-label={`${t("delete")}: ${entry.title}`}
                      className="text-on-surface-variant hover:text-danger p-1"
                    >
                      <Trash2 size={14} aria-hidden="true" />
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}

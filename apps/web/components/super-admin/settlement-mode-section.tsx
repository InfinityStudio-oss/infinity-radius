"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Landmark, Loader2, TriangleAlert, Wallet } from "lucide-react";
import { cn } from "@infinity-radius/ui";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";

export type SettlementMode = "direct_merchant_settlement" | "platform_managed_wallet";
const MODES: SettlementMode[] = ["direct_merchant_settlement", "platform_managed_wallet"];
const ICONS = { direct_merchant_settlement: Landmark, platform_managed_wallet: Wallet } as const;
const MIN_NOTE = 5;

interface SettlementConfig {
  id: string;
  mode: SettlementMode;
  effective_from: string;
  notes: string | null;
}

interface Envelope<T> {
  success: boolean;
  data: T;
}

/**
 * Super Admin control for a tenant's settlement mode (who holds the
 * tenant's money). Uses the existing audited, versioned API —
 * GET/POST /api/v1/tenants/{id}/settlement-config — and never changes
 * anything without an explicit confirmation and a written reason. The
 * server refuses to leave the managed wallet while it holds funds or a
 * withdrawal is in progress; that message is shown as-is.
 */
export function SettlementModeSection({
  tenantId,
  payoutEnabled,
  onChanged,
}: {
  tenantId: string;
  payoutEnabled: boolean;
  onChanged?: () => void;
}) {
  const t = useTranslations("admin.review.settlement");
  const tm = useTranslations("admin.infrastructure.modes");
  const { token } = useAccessToken();
  const path = `/api/v1/tenants/${tenantId}/settlement-config`;
  const { state, data, error, refetch } = useApiQuery<Envelope<SettlementConfig | null>>(path);
  const [target, setTarget] = useState<SettlementMode | null>(null);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  const config = data?.data ?? null;
  const current: SettlementMode = config?.mode ?? "direct_merchant_settlement";

  function cancel() {
    setTarget(null);
    setNote("");
    setSaveError(null);
  }

  async function confirm() {
    if (!target) return;
    setSaving(true);
    setSaveError(null);
    try {
      await apiMutate(path, { accessToken: token, body: { mode: target, notes: note.trim() } });
      cancel();
      refetch();
      onChanged?.();
    } catch (err) {
      setSaveError(err instanceof ApiClientError ? err.message : t("error"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section
      aria-labelledby="settlement-mode-title"
      className="border-outline-variant/40 bg-surface-container-low rounded-lg border p-4"
    >
      <h2 id="settlement-mode-title" className="text-on-surface text-sm font-semibold">
        {t("title")}
      </h2>
      <p className="text-on-surface-variant mt-1 text-xs">{t("body")}</p>

      {state === "error" ? (
        <p role="alert" className="text-error mt-3 text-sm">
          {error?.message ?? t("loadError")}{" "}
          <button type="button" onClick={refetch} className="font-semibold underline">
            {t("retry")}
          </button>
        </p>
      ) : state === "loading" && !data ? (
        <p className="text-on-surface-variant mt-3 text-sm">{t("loading")}</p>
      ) : (
        <>
          <p className="text-on-surface mt-3 text-sm">
            {t("current")}: <strong>{tm(current)}</strong>
            {config ? (
              <span className="text-on-surface-variant">
                {" · "}
                {t("since", { date: new Date(config.effective_from).toLocaleString() })}
              </span>
            ) : (
              <span className="text-on-surface-variant"> · {t("default")}</span>
            )}
          </p>
          {config?.notes && <p className="text-on-surface-variant mt-1 text-xs">“{config.notes}”</p>}

          <div role="radiogroup" aria-label={t("title")} className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
            {MODES.map((mode) => {
              const Icon = ICONS[mode];
              const selected = (target ?? current) === mode;
              return (
                <button
                  key={mode}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  disabled={saving}
                  onClick={() => {
                    setSaveError(null);
                    setTarget(mode === current ? null : mode);
                  }}
                  className={cn(
                    "focus-visible:ring-primary flex items-start gap-3 rounded-xl border p-3 text-left outline-none transition-colors focus-visible:ring-2 disabled:opacity-60",
                    selected
                      ? "border-primary bg-primary/10"
                      : "border-outline-variant/60 hover:border-primary/50 hover:bg-surface-container",
                  )}
                >
                  <Icon size={18} className="text-primary mt-0.5 shrink-0" aria-hidden="true" />
                  <span>
                    <span className="text-on-surface block text-sm font-semibold">
                      {tm(mode)}
                      {mode === current && (
                        <span className="text-on-surface-variant ml-2 text-xs font-medium">({t("currentTag")})</span>
                      )}
                    </span>
                    <span className="text-on-surface-variant block text-xs">{t(`describe.${mode}`)}</span>
                  </span>
                </button>
              );
            })}
          </div>

          {target && (
            <div className="border-warning/40 bg-warning/10 mt-3 rounded-xl border p-3">
              <p className="text-on-surface flex items-start gap-2 text-sm font-semibold">
                <TriangleAlert size={16} className="text-warning mt-0.5 shrink-0" aria-hidden="true" />
                {t("confirmTitle", { from: tm(current), to: tm(target) })}
              </p>
              <p className="text-on-surface-variant mt-1 text-xs">{t(`consequence.${target}`)}</p>
              {target === "platform_managed_wallet" && !payoutEnabled && (
                <p className="text-on-surface-variant mt-1 text-xs">{t("payoutOff")}</p>
              )}
              <label htmlFor="settlement-note" className="text-on-surface mt-3 block text-xs font-medium">
                {t("noteLabel")}
              </label>
              <textarea
                id="settlement-note"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                rows={2}
                maxLength={500}
                placeholder={t("notePlaceholder")}
                className="border-outline-variant bg-surface-container-lowest text-on-surface mt-1 w-full rounded-lg border px-3 py-2 text-sm focus:outline-none focus-visible:ring-2 focus-visible:ring-primary"
              />
              {saveError && (
                <p role="alert" className="text-error mt-2 text-sm">
                  {saveError}
                </p>
              )}
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={saving || note.trim().length < MIN_NOTE}
                  onClick={confirm}
                  className="bg-primary-container text-on-primary-container inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-60"
                >
                  {saving && <Loader2 size={14} className="animate-spin" aria-hidden="true" />}
                  {t("confirm", { mode: tm(target) })}
                </button>
                <button
                  type="button"
                  onClick={cancel}
                  disabled={saving}
                  className="text-on-surface-variant rounded-lg px-4 py-2 text-sm font-semibold hover:underline"
                >
                  {t("cancel")}
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}

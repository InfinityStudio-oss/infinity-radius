"use client";

import { useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import type { ApiListEnvelope } from "@/lib/api-types";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { FormField, Modal, fieldClass } from "@/components/network/network-ui";
import type { PackageRow } from "@/components/billing/package-form-dialog";

export function GenerateVouchersDialog({
  onClose,
  onGenerated,
}: {
  onClose: () => void;
  onGenerated: (batchId: string, count: number) => void;
}) {
  const t = useTranslations("lists.vouchers");
  const tc = useTranslations("common");
  const { token } = useAccessToken();
  const packages = useApiQuery<ApiListEnvelope<PackageRow>>("/api/v1/packages?status=active&page_size=100");
  const eligible = (packages.data?.data ?? []).filter((p) => (p.access_types ?? []).includes("voucher"));
  const [packageId, setPackageId] = useState("");
  const [quantity, setQuantity] = useState("20");
  const [prefix, setPrefix] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const result = await apiMutate<{ data: { id: string; quantity: number } }>("/api/v1/vouchers/batches", {
        accessToken: token,
        body: { package_id: packageId, quantity: Number(quantity), prefix: prefix.trim() || null },
      });
      onGenerated(result.data.id, result.data.quantity);
    } catch (err) {
      setError(err instanceof ApiClientError && err.message ? err.message : t("generateError"));
    } finally {
      setSaving(false);
    }
  }

  const qty = Number(quantity);
  const valid = packageId !== "" && qty >= 1 && qty <= 5000;

  return (
    <Modal open title={t("generateTitle")} onClose={onClose} closeLabel={tc("close")}>
      <form onSubmit={submit} className="flex flex-col gap-4">
        {packages.state === "success" && eligible.length === 0 ? (
          <p className="text-on-surface-variant text-sm">{t("noVoucherPackages")}</p>
        ) : (
          <FormField label={t("packageField")}>
            <select className={fieldClass} value={packageId} onChange={(e) => setPackageId(e.target.value)} required>
              <option value="">{t("choosePackage")}</option>
              {eligible.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
          </FormField>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label={t("quantity")}>
            <input
              className={fieldClass}
              inputMode="numeric"
              value={quantity}
              onChange={(e) => setQuantity(e.target.value.replace(/\D/g, "").slice(0, 4))}
            />
          </FormField>
          <FormField label={t("prefix")} hint={t("prefixHint")}>
            <input
              className={`${fieldClass} font-mono uppercase`}
              value={prefix}
              maxLength={8}
              onChange={(e) => setPrefix(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ""))}
            />
          </FormField>
        </div>
        {error && (
          <p role="alert" className="text-danger text-sm">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className="text-on-surface-variant rounded-lg px-4 py-2 text-sm font-semibold">
            {tc("cancel")}
          </button>
          <button
            type="submit"
            disabled={!valid || saving}
            className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-40"
          >
            {t("generate")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

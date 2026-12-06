"use client";

import { useState, type FormEvent } from "react";
import { useTranslations } from "next-intl";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import {
  ACCESS_TYPES,
  SPEED_UNITS,
  VALIDITY_UNITS,
  dataForForm,
  speedForForm,
  toBytes,
  validityForForm,
  type AccessType,
  type SpeedUnit,
  type ValidityUnit,
} from "@/lib/package-format";
import { FormField, Modal, fieldClass } from "@/components/network/network-ui";

export interface PackageRow {
  id: string;
  name: string;
  description: string | null;
  price_tzs: string;
  duration_minutes: number | null;
  bytes_limit: number | null;
  download_speed_kbps: number | null;
  upload_speed_kbps: number | null;
  simultaneous_sessions: number;
  activation_type: "immediate" | "first_use";
  status: "draft" | "active" | "archived";
  access_types: AccessType[];
}

interface Form {
  name: string;
  description: string;
  price: string;
  validityValue: string;
  validityUnit: ValidityUnit;
  downValue: string;
  downUnit: SpeedUnit;
  upValue: string;
  upUnit: SpeedUnit;
  dataValue: string;
  dataUnit: "mb" | "gb";
  sessions: string;
  activation: PackageRow["activation_type"];
  status: PackageRow["status"];
  access: AccessType[];
}

function toForm(pkg: PackageRow | null): Form {
  const validity = validityForForm(pkg?.duration_minutes);
  const down = speedForForm(pkg?.download_speed_kbps);
  const up = speedForForm(pkg?.upload_speed_kbps);
  const data = dataForForm(pkg?.bytes_limit);
  return {
    name: pkg?.name ?? "",
    description: pkg?.description ?? "",
    price: pkg ? String(Number(pkg.price_tzs)) : "",
    validityValue: validity.value,
    validityUnit: validity.unit,
    downValue: down.value,
    downUnit: down.unit,
    upValue: up.value,
    upUnit: up.unit,
    dataValue: data.value,
    dataUnit: data.unit,
    sessions: String(pkg?.simultaneous_sessions ?? 1),
    activation: pkg?.activation_type ?? "immediate",
    status: pkg?.status ?? "active",
    access: pkg?.access_types ?? [...ACCESS_TYPES],
  };
}

/** Request body: human units go to the server, which normalises them. */
export function packagePayload(form: Form): Record<string, unknown> {
  const num = (v: string) => (v.trim() === "" ? null : Number(v));
  const validity = num(form.validityValue);
  const down = num(form.downValue);
  const up = num(form.upValue);
  const data = num(form.dataValue);
  return {
    name: form.name.trim(),
    description: form.description.trim() || null,
    price_tzs: form.price.trim(),
    ...(validity ? { validity: { value: validity, unit: form.validityUnit } } : { duration_minutes: null }),
    ...(down ? { download_speed: { value: String(down), unit: form.downUnit } } : { download_speed_kbps: null }),
    ...(up ? { upload_speed: { value: String(up), unit: form.upUnit } } : { upload_speed_kbps: null }),
    bytes_limit: data ? toBytes(data, form.dataUnit) : null,
    simultaneous_sessions: Number(form.sessions) || 1,
    activation_type: form.activation,
    status: form.status,
    access_types: form.access,
  };
}

export function PackageFormDialog({
  open,
  pkg,
  onClose,
  onSaved,
}: {
  open: boolean;
  /** null = create. */
  pkg: PackageRow | null;
  onClose: () => void;
  onSaved: (created: boolean) => void;
}) {
  const t = useTranslations("lists.packages");
  const tc = useTranslations("common");
  const { token } = useAccessToken();
  const [form, setForm] = useState<Form>(() => toForm(pkg));
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const set = <K extends keyof Form>(key: K, value: Form[K]) => setForm((f) => ({ ...f, [key]: value }));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (form.access.length === 0) {
      setError(t("noAccessTypes"));
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const body = packagePayload(form);
      // On create, omit nulls the API would treat as "send both".
      const createBody = Object.fromEntries(Object.entries(body).filter(([, v]) => v !== null));
      await apiMutate(pkg ? `/api/v1/packages/${pkg.id}` : "/api/v1/packages", {
        method: pkg ? "PATCH" : "POST",
        accessToken: token,
        body: pkg ? body : createBody,
      });
      onSaved(!pkg);
    } catch (err) {
      setError(err instanceof ApiClientError && err.message ? err.message : t("saveError"));
    } finally {
      setSaving(false);
    }
  }

  const unitSelect = <U extends string>(value: U, units: readonly U[], onChange: (u: U) => void, label: string) => (
    <select
      aria-label={label}
      className={`${fieldClass} w-28 shrink-0`}
      value={value}
      onChange={(e) => onChange(e.target.value as U)}
    >
      {units.map((u) => (
        <option key={u} value={u}>
          {t(`unit.${u as string}` as "unit.days")}
        </option>
      ))}
    </select>
  );

  return (
    <Modal open={open} title={pkg ? t("editTitle") : t("createTitle")} onClose={onClose} closeLabel={tc("close")}>
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <FormField label={t("nameField")}>
          <input className={fieldClass} required maxLength={120} value={form.name} onChange={(e) => set("name", e.target.value)} />
        </FormField>
        <div className="grid gap-4 sm:grid-cols-2">
          <FormField label={t("priceField")}>
            <input
              className={fieldClass}
              required
              inputMode="decimal"
              value={form.price}
              onChange={(e) => set("price", e.target.value.replace(/[^0-9.]/g, ""))}
            />
          </FormField>
          <FormField label={t("validity")} hint={t("validityHint")}>
            <div className="flex gap-2">
              <input
                aria-label={t("validity")}
                className={fieldClass}
                inputMode="numeric"
                value={form.validityValue}
                onChange={(e) => set("validityValue", e.target.value.replace(/\D/g, ""))}
              />
              {unitSelect(form.validityUnit, VALIDITY_UNITS, (u) => set("validityUnit", u), t("unit.days"))}
            </div>
          </FormField>
          <FormField label={t("download")} hint={t("speedHint")}>
            <div className="flex gap-2">
              <input
                aria-label={t("download")}
                className={fieldClass}
                inputMode="decimal"
                value={form.downValue}
                onChange={(e) => set("downValue", e.target.value.replace(/[^0-9.]/g, ""))}
              />
              {unitSelect(form.downUnit, SPEED_UNITS, (u) => set("downUnit", u), `${t("download")} ${t("unit.mbps")}`)}
            </div>
          </FormField>
          <FormField label={t("upload")} hint={t("speedHint")}>
            <div className="flex gap-2">
              <input
                aria-label={t("upload")}
                className={fieldClass}
                inputMode="decimal"
                value={form.upValue}
                onChange={(e) => set("upValue", e.target.value.replace(/[^0-9.]/g, ""))}
              />
              {unitSelect(form.upUnit, SPEED_UNITS, (u) => set("upUnit", u), `${t("upload")} ${t("unit.mbps")}`)}
            </div>
          </FormField>
          <FormField label={t("dataLimit")} hint={t("dataHint")}>
            <div className="flex gap-2">
              <input
                aria-label={t("dataLimit")}
                className={fieldClass}
                inputMode="decimal"
                value={form.dataValue}
                onChange={(e) => set("dataValue", e.target.value.replace(/[^0-9.]/g, ""))}
              />
              {unitSelect(form.dataUnit, ["mb", "gb"] as const, (u) => set("dataUnit", u), `${t("dataLimit")} ${t("unit.gb")}`)}
            </div>
          </FormField>
          <FormField label={t("concurrent")}>
            <input
              className={fieldClass}
              inputMode="numeric"
              value={form.sessions}
              onChange={(e) => set("sessions", e.target.value.replace(/\D/g, ""))}
            />
          </FormField>
          <FormField label={t("startsField")}>
            <select className={fieldClass} value={form.activation} onChange={(e) => set("activation", e.target.value as Form["activation"])}>
              <option value="immediate">{t("immediately")}</option>
              <option value="first_use">{t("onFirstUse")}</option>
            </select>
          </FormField>
          <FormField label={t("statusField")}>
            <select className={fieldClass} value={form.status} onChange={(e) => set("status", e.target.value as Form["status"])}>
              {(["active", "draft", "archived"] as const).map((s) => (
                <option key={s} value={s}>
                  {t(`statusOption.${s}`)}
                </option>
              ))}
            </select>
          </FormField>
        </div>

        <fieldset className="flex flex-col gap-2">
          <legend className="text-on-surface mb-1 text-sm font-semibold">{t("accessTypes")}</legend>
          <p className="text-on-surface-variant -mt-1 text-xs">{t("accessTypesHint")}</p>
          <div className="grid gap-2 sm:grid-cols-3">
            {ACCESS_TYPES.map((type) => {
              const checked = form.access.includes(type);
              return (
                <label
                  key={type}
                  className={`flex cursor-pointer items-start gap-2 rounded-lg border px-3 py-2 text-sm ${
                    checked ? "border-primary bg-primary/5" : "border-outline-variant/50"
                  }`}
                >
                  <input
                    type="checkbox"
                    className="mt-0.5"
                    checked={checked}
                    onChange={() =>
                      set("access", checked ? form.access.filter((a) => a !== type) : [...form.access, type])
                    }
                  />
                  <span className="flex flex-col">
                    <span className="text-on-surface font-semibold">{t(`accessType.${type}`)}</span>
                    <span className="text-on-surface-variant text-xs">{t(`accessTypeHelp.${type}`)}</span>
                  </span>
                </label>
              );
            })}
          </div>
        </fieldset>

        <FormField label={t("descriptionField")}>
          <textarea className={fieldClass} rows={2} value={form.description} onChange={(e) => set("description", e.target.value)} />
        </FormField>

        {pkg && <p className="text-on-surface-variant text-xs">{t("editNote")}</p>}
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
            disabled={saving || !form.name.trim() || !form.price.trim()}
            className="bg-primary text-on-primary rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-40"
          >
            {tc("save")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

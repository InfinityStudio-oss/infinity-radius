"use client";

import { useState, type FormEvent } from "react";
import { Eye, EyeOff, Loader2, Lock } from "lucide-react";
import { useTranslations } from "next-intl";
import { ApiClientError, apiMutate } from "@/lib/api-client";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import type { CredentialFieldDef, ProviderDef, TenantGateway } from "@/lib/payment-gateways";
import { GatewayModal } from "./gateway-modal";

const INPUT =
  "border-outline bg-surface text-on-surface focus-visible:border-primary w-full rounded-lg border px-3 py-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-primary/40";

type Mode =
  | { kind: "connect"; provider: ProviderDef }
  | { kind: "rotate"; gateway: TenantGateway };

interface CredentialsDialogProps {
  mode: Mode | null;
  onClose: () => void;
  onSaved: () => void;
}

export function SecureCredentialField({
  field,
  value,
  onChange,
  currentHint,
}: {
  field: CredentialFieldDef;
  value: string;
  onChange: (value: string) => void;
  currentHint?: string;
}) {
  const t = useTranslations("gateways.credentials");
  const [visible, setVisible] = useState(false);
  const id = `cred-${field.key}`;
  const rotating = currentHint !== undefined;
  const type = field.secret && !visible ? "password" : field.input_type === "url" ? "url" : "text";

  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-on-surface text-sm font-medium">
        {field.label}
        {!field.required && <span className="text-on-surface-variant font-normal">{t("optional")}</span>}
      </label>
      <div className="relative">
        <input
          id={id}
          name={field.key}
          type={type}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          required={!rotating && field.required}
          maxLength={field.max_length}
          // Secrets must never be offered to, or saved by, the browser's
          // password manager under this site's login.
          autoComplete={field.secret ? "new-password" : "off"}
          autoCapitalize="off"
          autoCorrect="off"
          spellCheck={false}
          placeholder={rotating ? (currentHint ? t("currentHint", { hint: currentHint }) : t("notSet")) : ""}
          className={field.secret ? `${INPUT} pr-10` : INPUT}
        />
        {field.secret && (
          <button
            type="button"
            onClick={() => setVisible((v) => !v)}
            aria-label={visible ? t("hide", { field: field.label }) : t("show", { field: field.label })}
            aria-pressed={visible}
            className="text-on-surface-variant absolute inset-y-0 right-0 flex w-10 items-center justify-center rounded-r-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          >
            {visible ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
          </button>
        )}
      </div>
      {field.help_text && <p className="text-on-surface-variant text-xs">{field.help_text}</p>}
      {field.pattern_message && !field.help_text && (
        <p className="text-on-surface-variant text-xs">{field.pattern_message}</p>
      )}
    </div>
  );
}

export function CredentialsDialog({ mode, onClose, onSaved }: CredentialsDialogProps) {
  const t = useTranslations("gateways.credentials");
  const { token } = useAccessToken();
  const [values, setValues] = useState<Record<string, string>>({});
  const [displayName, setDisplayName] = useState("");
  const [environment, setEnvironment] = useState("production");
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  function close() {
    // Never keep typed secrets in memory once the dialog is dismissed.
    setValues({});
    setDisplayName("");
    setError(null);
    onClose();
  }

  if (!mode) return null;

  const fields = mode.kind === "connect" ? mode.provider.credential_fields : mode.gateway.credential_fields;
  const title =
    mode.kind === "connect"
      ? t("connectTitle", { name: mode.provider.name })
      : t("rotateTitle", { name: mode.gateway.display_name });

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!mode) return;
    setError(null);

    const entered = Object.fromEntries(
      Object.entries(values)
        .map(([k, v]) => [k, v.trim()] as const)
        .filter(([, v]) => v.length > 0),
    );
    if (mode.kind === "rotate" && Object.keys(entered).length === 0) {
      setError(t("needOne"));
      return;
    }

    setSaving(true);
    try {
      if (mode.kind === "connect") {
        await apiMutate("/api/v1/payment-gateways", {
          accessToken: token,
          body: {
            provider: mode.provider.key,
            display_name: displayName.trim() || mode.provider.name,
            environment,
            credentials: entered,
          },
        });
      } else {
        await apiMutate(`/api/v1/payment-gateways/${mode.gateway.id}/credentials`, {
          accessToken: token,
          method: "PUT",
          body: { credentials: entered },
        });
      }
      setValues({});
      setDisplayName("");
      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof ApiClientError ? err.message : t("saveError"));
    } finally {
      setSaving(false);
    }
  }

  return (
    <GatewayModal
      open
      title={title}
      description={
        mode.kind === "connect"
          ? mode.provider.description
          : t("rotateDescription")
      }
      onClose={close}
    >
      <form onSubmit={handleSubmit} className="flex flex-col gap-4">
        {mode.kind === "connect" && (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <label htmlFor="gateway-name" className="text-on-surface text-sm font-medium">
                {t("displayName")}
              </label>
              <input
                id="gateway-name"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                maxLength={80}
                placeholder={mode.provider.name}
                className={INPUT}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <label htmlFor="gateway-env" className="text-on-surface text-sm font-medium">
                {t("environment")}
              </label>
              <select
                id="gateway-env"
                value={environment}
                onChange={(e) => setEnvironment(e.target.value)}
                className={INPUT}
              >
                {mode.provider.environments.map((env) => (
                  <option key={env} value={env}>
                    {env === "production" ? t("production") : t("sandbox")}
                  </option>
                ))}
              </select>
            </div>
          </div>
        )}

        {fields.map((field) => (
          <SecureCredentialField
            key={field.key}
            field={field}
            value={values[field.key] ?? ""}
            onChange={(v) => setValues((prev) => ({ ...prev, [field.key]: v }))}
            currentHint={mode.kind === "rotate" ? (mode.gateway.credential_hints[field.key] ?? "") : undefined}
          />
        ))}

        <p className="text-on-surface-variant flex items-start gap-2 text-xs">
          <Lock size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
          {t("encrypted")}
        </p>

        {error && (
          <p role="alert" className="text-danger text-sm">
            {error}
          </p>
        )}

        <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <button
            type="button"
            onClick={close}
            className="border-outline-variant text-on-surface rounded-lg border px-4 py-2 text-sm font-semibold"
          >
            {t("cancel")}
          </button>
          <button
            type="submit"
            disabled={saving}
            className="bg-primary text-on-primary inline-flex items-center justify-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-60"
          >
            {saving && <Loader2 size={15} className="animate-spin" aria-hidden="true" />}
            {mode.kind === "connect" ? t("saveConnect") : t("replace")}
          </button>
        </div>
      </form>
    </GatewayModal>
  );
}

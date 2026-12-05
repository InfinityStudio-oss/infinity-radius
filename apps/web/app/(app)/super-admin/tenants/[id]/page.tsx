"use client";

import { useState } from "react";
import { use as usePromise } from "react";
import { useTranslations } from "next-intl";
import { ErrorState, PageHeader } from "@infinity-radius/ui";
import { useStatusLabel } from "@/lib/use-status-label";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { apiMutate, ApiClientError } from "@/lib/api-client";
import { SettlementModeSection } from "@/components/super-admin/settlement-mode-section";

interface TenantDetail {
  tenant: {
    id: string;
    name: string;
    legal_name: string | null;
    business_type: string | null;
    business_email: string | null;
    business_phone: string | null;
    tin: string | null;
    business_license_number: string | null;
    region: string | null;
    district: string | null;
    ward: string | null;
    street_area: string | null;
    address: string | null;
    status: string;
    created_at: string;
  };
  owner_name: string | null;
  owner_email: string | null;
  owner_phone: string | null;
  owner_missing: boolean;
  authorized_contact_name: string | null;
  email_verified: boolean;
  collection_enabled: boolean;
  payout_enabled: boolean;
  verification: {
    status: string;
    submitted_at: string | null;
    reviewed_at: string | null;
    approved_at: string | null;
    rejected_at: string | null;
    rejection_reason: string | null;
    more_information_message: string | null;
  } | null;
  recent_audit_logs: { action: string; created_at: string; actor_id: string | null }[];
}

interface DetailEnvelope {
  success: boolean;
  data: TenantDetail;
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="border-outline-variant/40 bg-surface-container-low rounded-lg border p-4">
      <h2 className="text-on-surface-variant text-xs font-semibold uppercase tracking-wider">
        {title}
      </h2>
      <div className="mt-3 space-y-1.5 text-sm">{children}</div>
    </div>
  );
}

function Row({ label, value }: { label: string; value: string | null | undefined }) {
  return (
    <div className="flex items-center justify-between gap-4">
      <span className="text-on-surface-variant">{label}</span>
      <span className="text-on-surface font-medium">{value || "—"}</span>
    </div>
  );
}

function FlagToggle({
  label,
  description,
  enabled,
  disabled,
  onToggle,
}: {
  label: string;
  description: string;
  enabled: boolean;
  disabled: boolean;
  onToggle: (next: boolean) => void;
}) {
  return (
    <div className="flex items-center justify-between gap-4 py-2">
      <div>
        <p className="text-on-surface text-sm font-medium">{label}</p>
        <p className="text-on-surface-variant text-xs">{description}</p>
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={enabled}
        disabled={disabled}
        onClick={() => onToggle(!enabled)}
        className={`relative h-6 w-11 shrink-0 rounded-full transition-colors disabled:opacity-60 ${
          enabled ? "bg-success" : "bg-surface-container-high"
        }`}
      >
        <span
          className={`absolute top-0.5 h-5 w-5 rounded-full bg-white transition-transform ${
            enabled ? "translate-x-[22px]" : "translate-x-0.5"
          }`}
        />
      </button>
    </div>
  );
}

export default function TenantReviewPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = usePromise(params);
  const t = useTranslations("admin.review");
  const statusLabel = useStatusLabel();
  const { token } = useAccessToken();
  const { state, data, error, refetch } = useApiQuery<DetailEnvelope>(
    `/api/v1/admin/tenants/${id}`,
  );

  const [pendingAction, setPendingAction] = useState<"reject" | "more-info" | null>(null);
  const [reasonText, setReasonText] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function runAction(path: string, body?: object) {
    setSubmitting(true);
    setActionError(null);
    try {
      await apiMutate(`/api/v1/admin/tenants/${id}${path}`, {
        accessToken: token,
        body: body ?? {},
      });
      setPendingAction(null);
      setReasonText("");
      refetch();
    } catch (err) {
      setActionError(err instanceof ApiClientError ? err.message : t("actionFailed"));
    } finally {
      setSubmitting(false);
    }
  }

  if (state === "error") {
    return (
      <div className="flex flex-col gap-6">
        <PageHeader title={t("title")} />
        <ErrorState title={t("loadError")} description={error?.message} onRetry={refetch} />
      </div>
    );
  }

  if (state === "loading" || !data) {
    return (
      <div className="flex flex-col gap-6">
        <PageHeader title={t("title")} />
        <p className="text-on-surface-variant text-sm">{t("loading")}</p>
      </div>
    );
  }

  const { tenant, verification } = data.data;
  const canReview = tenant.status === "PENDING_VERIFICATION" || tenant.status === "MORE_INFORMATION_REQUIRED";

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title={tenant.name}
        description={t("statusLine", { status: statusLabel("tenant", tenant.status) })}
      />

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Section title={t("business.title")}>
          <Row label={t("business.tradingName")} value={tenant.name} />
          <Row label={t("business.legalName")} value={tenant.legal_name} />
          <Row label={t("business.type")} value={tenant.business_type} />
          <Row label={t("business.email")} value={tenant.business_email} />
          <Row label={t("business.phone")} value={tenant.business_phone} />
        </Section>

        <Section title={t("owner.title")}>
          {data.data.owner_missing ? (
            <p className="text-warning text-sm font-medium">{t("owner.missing")}</p>
          ) : (
            <>
              <Row label={t("owner.name")} value={data.data.owner_name} />
              <Row label={t("owner.email")} value={data.data.owner_email} />
              <Row label={t("owner.phone")} value={data.data.owner_phone} />
            </>
          )}
        </Section>

        <Section title={t("contact.title")}>
          {data.data.owner_missing && !data.data.authorized_contact_name ? (
            <p className="text-warning text-sm font-medium">{t("contact.none")}</p>
          ) : (
            <Row label={t("owner.name")} value={data.data.authorized_contact_name} />
          )}
        </Section>

        <Section title={t("location.title")}>
          <Row label={t("location.region")} value={tenant.region} />
          <Row label={t("location.district")} value={tenant.district} />
          <Row label={t("location.ward")} value={tenant.ward} />
          <Row label={t("location.street")} value={tenant.street_area} />
          <Row label={t("location.address")} value={tenant.address} />
        </Section>

        <Section title={t("licence.title")}>
          <Row label={t("licence.tin")} value={tenant.tin} />
          <Row label={t("licence.number")} value={tenant.business_license_number} />
        </Section>

        <Section title={t("emailStatus.title")}>
          <Row label={t("emailStatus.verified")} value={data.data.email_verified ? t("yes") : t("no")} />
          <Row label={t("emailStatus.signup")} value={new Date(tenant.created_at).toLocaleString()} />
        </Section>

        <Section title={t("timeline.title")}>
          <Row label={t("timeline.submitted")} value={verification?.submitted_at ? new Date(verification.submitted_at).toLocaleString() : null} />
          <Row label={t("timeline.reviewed")} value={verification?.reviewed_at ? new Date(verification.reviewed_at).toLocaleString() : null} />
          <Row label={t("timeline.approved")} value={verification?.approved_at ? new Date(verification.approved_at).toLocaleString() : null} />
          <Row label={t("timeline.rejected")} value={verification?.rejected_at ? new Date(verification.rejected_at).toLocaleString() : null} />
          {verification?.rejection_reason && (
            <Row label={t("timeline.reason")} value={verification.rejection_reason} />
          )}
          {verification?.more_information_message && (
            <Row label={t("timeline.moreInfo")} value={verification.more_information_message} />
          )}
        </Section>

        <Section title={t("audit.title")}>
          {data.data.recent_audit_logs.length === 0 ? (
            <p className="text-on-surface-variant text-sm">{t("audit.none")}</p>
          ) : (
            data.data.recent_audit_logs.map((log, index) => (
              <Row
                key={index}
                label={log.action.replaceAll("_", " ")}
                value={new Date(log.created_at).toLocaleString()}
              />
            ))
          )}
        </Section>
      </div>

      {canReview && (
        <div className="border-outline-variant/40 bg-surface-container-low rounded-lg border p-4">
          <h2 className="text-on-surface text-sm font-semibold">{t("decision.title")}</h2>

          {pendingAction && (
            <div className="mt-3">
              <textarea
                value={reasonText}
                onChange={(event) => setReasonText(event.target.value)}
                placeholder={
                  pendingAction === "reject"
                    ? t("decision.rejectPlaceholder")
                    : t("decision.moreInfoPlaceholder")
                }
                rows={3}
                className="border-outline-variant bg-surface-container-lowest text-on-surface w-full rounded-lg border px-3 py-2 text-sm focus:outline-none"
              />
            </div>
          )}

          {actionError && <p className="text-error mt-2 text-sm">{actionError}</p>}

          <div className="mt-4 flex flex-wrap gap-2">
            {!pendingAction && (
              <>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => runAction("/approve")}
                  className="bg-success/15 text-success rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-60"
                >
                  {t("decision.approve")}
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => setPendingAction("more-info")}
                  className="bg-warning/15 text-warning rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-60"
                >
                  {t("decision.moreInfo")}
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => setPendingAction("reject")}
                  className="bg-error/15 text-error rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-60"
                >
                  {t("decision.reject")}
                </button>
              </>
            )}
            {pendingAction && (
              <>
                <button
                  type="button"
                  disabled={submitting || reasonText.trim().length < 3}
                  onClick={() =>
                    pendingAction === "reject"
                      ? runAction("/reject", { reason: reasonText })
                      : runAction("/request-more-information", { message: reasonText })
                  }
                  className="bg-primary-container text-on-primary-container rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-60"
                >
                  {submitting ? t("decision.submitting") : t("decision.confirm")}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setPendingAction(null);
                    setReasonText("");
                  }}
                  className="text-on-surface-variant rounded-lg px-4 py-2 text-sm font-semibold hover:underline"
                >
                  {t("decision.cancel")}
                </button>
              </>
            )}
          </div>
        </div>
      )}

      <SettlementModeSection tenantId={id} payoutEnabled={data.data.payout_enabled} onChanged={refetch} />

      <div className="border-outline-variant/40 bg-surface-container-low rounded-lg border p-4">
        <h2 className="text-on-surface text-sm font-semibold">{t("access.title")}</h2>
        <p className="text-on-surface-variant mt-1 text-xs">
          {t("access.body")}
        </p>
        <div className="mt-3 divide-y divide-outline-variant/30">
          <FlagToggle
            label={t("access.collection")}
            description={t("access.collectionDescription")}
            enabled={data.data.collection_enabled}
            disabled={submitting}
            onToggle={(next) => runAction("/collection", { enabled: next })}
          />
          <FlagToggle
            label={t("access.payout")}
            description={t("access.payoutDescription")}
            enabled={data.data.payout_enabled}
            disabled={submitting}
            onToggle={(next) => runAction("/payout", { enabled: next })}
          />
        </div>
      </div>

      {tenant.status === "ACTIVE" && (
        <div className="border-outline-variant/40 bg-surface-container-low rounded-lg border p-4">
          <button
            type="button"
            disabled={submitting}
            onClick={() => runAction("/suspend", { reason: null })}
            className="bg-error/15 text-error rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-60"
          >
            {t("suspend")}
          </button>
        </div>
      )}

      {tenant.status === "SUSPENDED" && (
        <div className="border-outline-variant/40 bg-surface-container-low rounded-lg border p-4">
          <button
            type="button"
            disabled={submitting}
            onClick={() => runAction("/reactivate")}
            className="bg-success/15 text-success rounded-lg px-4 py-2 text-sm font-semibold disabled:opacity-60"
          >
            {t("reactivate")}
          </button>
        </div>
      )}
    </div>
  );
}

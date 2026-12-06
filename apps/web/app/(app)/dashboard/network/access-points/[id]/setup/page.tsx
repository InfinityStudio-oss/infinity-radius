"use client";

import { use, type ReactNode } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { ArrowLeft, CheckCircle2, CircleDashed, Info, KeyRound, Printer, Router as RouterIcon, Wrench } from "lucide-react";
import { ErrorState, LoadingSkeleton, PageHeader } from "@infinity-radius/ui";
import type { ApiEnvelope } from "@/lib/api-types";
import { useApiQuery } from "@/lib/hooks/use-api-query";
import { stepSet, type AccessPointSetupGuide } from "@/lib/ap-setup";
import { CopyBlock } from "@/components/dashboard/router-wizard/copy-block";
import { InfoBanner } from "@/components/network/network-ui";

function Section({ title, icon, children }: { title: string; icon?: ReactNode; children: ReactNode }) {
  return (
    <section className="bg-surface-container-lowest border-outline-variant/30 flex flex-col gap-3 rounded-2xl border p-4 break-inside-avoid">
      <h2 className="text-on-surface flex items-center gap-2 text-sm font-bold">
        {icon}
        {title}
      </h2>
      {children}
    </section>
  );
}

function Rows({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="divide-outline-variant/30 flex flex-col divide-y text-sm">
      {rows.map(([label, value]) => (
        <div key={label} className="flex flex-col gap-0.5 py-2 sm:flex-row sm:items-baseline sm:justify-between sm:gap-4">
          <dt className="text-on-surface-variant shrink-0">{label}</dt>
          <dd className="text-on-surface font-medium sm:text-right">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Mono({ children }: { children: ReactNode }) {
  return <span className="font-mono text-[0.8125rem]">{children}</span>;
}

/**
 * Setup instructions for one access point. Every value comes from the API;
 * no secret is ever on this page: the AP bridges clients to the router,
 * and only the router (the NAS) holds the RADIUS shared secret.
 */
export default function AccessPointSetupPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const t = useTranslations("network.apSetup");
  const tn = useTranslations("network");
  const query = useApiQuery<ApiEnvelope<AccessPointSetupGuide>>(
    `/api/v1/access-points/${encodeURIComponent(id)}/setup-guide`,
  );
  const g = query.data?.data ?? null;

  const back = (
    <Link href="/dashboard/network/access-points" className="text-primary inline-flex items-center gap-1 text-sm font-semibold print:hidden">
      <ArrowLeft size={14} aria-hidden /> {t("back")}
    </Link>
  );

  if (!g) {
    return (
      <div className="flex flex-col gap-5">
        <PageHeader title={t("title")} actions={back} />
        {query.state === "error" ? (
          <ErrorState
            title={tn("common.loadError")}
            description={query.error?.status === 403 ? tn("common.noAccess") : query.error?.message}
            onRetry={query.refetch}
          />
        ) : (
          <LoadingSkeleton className="h-96 w-full rounded-2xl" />
        )}
      </div>
    );
  }

  const notSet = <span className="text-warning">{t("field.notSet")}</span>;
  const u = g.uplink;
  const auth = g.authentication;
  const steps = stepSet(g);
  const routerHref = u ? `/dashboard/network/routers/${u.router_id}` : null;

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title={`${t("title")} · ${g.name}`}
        description={t("description", { name: g.name })}
        actions={
          <div className="flex items-center gap-3">
            {back}
            <button
              type="button"
              onClick={() => window.print()}
              className="text-on-surface-variant hover:text-on-surface inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-sm font-semibold print:hidden"
            >
              <Printer size={16} aria-hidden /> {t("printGuide")}
            </button>
          </div>
        }
      />

      <div className="flex flex-wrap items-center gap-2">
        <span
          data-ready={g.ready}
          className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${
            g.ready ? "bg-success/10 text-success" : "bg-warning/10 text-warning"
          }`}
        >
          {g.ready ? <CheckCircle2 size={14} aria-hidden /> : <Wrench size={14} aria-hidden />}
          {g.ready ? t("ready") : t("notReady")}
        </span>
      </div>

      <InfoBanner icon={<Info size={16} />} title={t("howTitle")}>
        {t("howBody")}
      </InfoBanner>

      <div className="grid gap-4 lg:grid-cols-2">
        <Section title={t("checksTitle")}>
          <ul className="flex flex-col gap-2.5">
            {g.checks.map((c) => (
              <li key={c.key} data-check={c.key} data-ok={c.ok} className="flex items-start gap-2.5 text-sm">
                {c.ok ? (
                  <CheckCircle2 size={17} className="text-success mt-0.5 shrink-0" aria-hidden />
                ) : (
                  <CircleDashed size={17} className={`mt-0.5 shrink-0 ${c.blocking ? "text-warning" : "text-on-surface-variant"}`} aria-hidden />
                )}
                <div className="flex flex-col gap-0.5">
                  <span className="text-on-surface font-medium">
                    {t(`check.${c.key}`)}
                    {!c.blocking && <span className="text-on-surface-variant font-normal"> · {t("optional")}</span>}
                  </span>
                  {!c.ok && (
                    <span className="text-on-surface-variant text-xs">
                      {t(`fix.${c.key}`)}
                      {routerHref && (c.key === "router_hotspot" || c.key === "router_radius") && (
                        <>
                          {" "}
                          <Link href={routerHref} className="text-primary font-semibold print:hidden">
                            {t("openRouter")}
                          </Link>
                        </>
                      )}
                    </span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </Section>

        <Section title={t("networkTitle")} icon={<RouterIcon size={16} className="text-primary" aria-hidden />}>
          <Rows
            rows={[
              [t("field.uplink"), u ? t("field.uplinkValue", { router: u.router_name, bridge: u.bridge_interface }) : notSet],
              [t("field.mode"), t("field.modeValue")],
              [t("field.dhcp"), t("field.dhcpValue")],
              [t("field.clientNetwork"), u?.client_network ? <Mono>{u.client_network}</Mono> : notSet],
              [t("field.gateway"), u?.gateway_ip ? <Mono>{u.gateway_ip}</Mono> : notSet],
              [t("field.dns"), u?.dns_servers ? <Mono>{u.dns_servers}</Mono> : notSet],
              [t("field.management"), t("field.managementValue")],
              [t("field.ssidSecurity"), t("field.ssidSecurityValue")],
            ]}
          />
        </Section>

        <Section title={t("authTitle")} icon={<KeyRound size={16} className="text-primary" aria-hidden />}>
          <Rows
            rows={[
              [t("auth.mode"), t("auth.modeValue")],
              [t("auth.nas"), auth.nas_router_name ?? notSet],
              [t("auth.nasAddress"), auth.nas_address ? <Mono>{auth.nas_address}</Mono> : notSet],
              [t("auth.authPort"), <Mono key="a">{auth.auth_port}</Mono>],
              [t("auth.acctPort"), <Mono key="b">{auth.accounting_port}</Mono>],
              [
                t("auth.secret"),
                auth.shared_secret === "configured" ? (
                  <span className="text-success">{t("auth.secretConfigured")}</span>
                ) : (
                  <span className="text-warning">{t("auth.secretMissing")}</span>
                ),
              ],
            ]}
          />
          <p className="text-on-surface-variant text-xs">{t("auth.secretNote")}</p>
        </Section>

        <Section title={t("portalTitle")}>
          {g.captive_portal_url ? (
            <Rows
              rows={[
                [t("portal.url"), <Mono key="u">{g.captive_portal_url}</Mono>],
                [t("portal.allowed"), <Mono key="w">{g.walled_garden_domains.join(", ")}</Mono>],
              ]}
            />
          ) : (
            <p className="text-warning text-sm">{t("portal.notConfigured")}</p>
          )}
          <p className="text-on-surface-variant text-xs">{t("portal.note")}</p>
        </Section>
      </div>

      <Section title={t("commandTitle")}>
        <p className="text-on-surface-variant text-sm">{t("commandBody")}</p>
        {g.router_commands ? (
          <CopyBlock label={t("commandLabel")} code={g.router_commands} filename={`ap-bypass-${g.access_point_id.slice(0, 8)}.rsc`} />
        ) : (
          <p className="text-warning text-sm">{g.mac_address ? t("commandMissingRouter") : t("commandMissingMac")}</p>
        )}
      </Section>

      <Section title={t("stepsTitle")}>
        <ol className="flex flex-col gap-2 text-sm">
          {Array.from({ length: steps.count }, (_, i) => `s${i + 1}`).map((s, i) => (
            <li key={s} className="flex items-start gap-2.5">
              <span className="bg-primary/10 text-primary flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[0.65rem] font-bold">
                {i + 1}
              </span>
              <span className="text-on-surface">{t(`steps.${steps.key}.${s}` as "steps.other.s1")}</span>
            </li>
          ))}
          <li className="flex items-start gap-2.5">
            <CheckCircle2 size={18} className="text-success shrink-0" aria-hidden />
            <span className="text-on-surface">{t("steps.verify")}</span>
          </li>
        </ol>
      </Section>
    </div>
  );
}

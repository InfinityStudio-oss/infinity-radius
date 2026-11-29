"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { Check, ChevronRight, Loader2 } from "lucide-react";
import { PageHeader } from "@infinity-radius/ui";
import { apiFetch, apiMutate, ApiClientError } from "@/lib/api-client";
import { useAccessToken } from "@/lib/hooks/use-access-token";
import { CopyBlock } from "@/components/dashboard/router-wizard/copy-block";
import type {
  ApiEnvelope,
  HotspotConfigResult,
  Location,
  NetworkConfigRead,
  PublicRouterTokenResult,
  RadiusConfigResult,
  RouterRead,
  TestConnectionResult,
  WalledGardenResult,
  WireGuardConfigResult,
} from "@/components/dashboard/router-wizard/types";

const STEP_KEYS = [
  "identity",
  "site",
  "network",
  "wireguard",
  "radius",
  "hotspot",
  "walledGarden",
  "test",
  "save",
] as const;

const inputClass =
  "bg-surface-container-low text-on-surface placeholder:text-on-surface-variant/60 focus:ring-primary rounded-lg px-3 py-2 text-sm focus:outline-none focus:ring-1";
const labelClass = "text-on-surface-variant text-xs font-semibold uppercase tracking-wide";
const primaryButtonClass =
  "bg-primary text-on-primary flex items-center justify-center gap-2 rounded-lg px-4 py-2.5 text-sm font-semibold transition-opacity disabled:cursor-not-allowed disabled:opacity-40";
const secondaryButtonClass =
  "text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface rounded-lg px-4 py-2.5 text-sm font-semibold transition-colors";

export default function AddRouterWizardPage() {
  const router = useRouter();
  const t = useTranslations("lists.routerWizard");
  const { token, ready } = useAccessToken();

  const [step, setStep] = useState(1);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Step 1
  const [name, setName] = useState("");
  const [model, setModel] = useState("");
  const [managementIp, setManagementIp] = useState("");
  const [macAddress, setMacAddress] = useState("");

  // Step 2
  const [locations, setLocations] = useState<Location[]>([]);
  const [locationId, setLocationId] = useState<string>("");

  // Created once step 1+2 are submitted together.
  const [routerId, setRouterId] = useState<string | null>(null);
  const [router_, setRouterData] = useState<RouterRead | null>(null);

  // Step 3
  const [networkCidr, setNetworkCidr] = useState("10.5.50.0/24");
  const [gatewayIp, setGatewayIp] = useState("10.5.50.1");
  const [dnsServers, setDnsServers] = useState("1.1.1.1, 8.8.8.8");
  const [networkConfig, setNetworkConfig] = useState<NetworkConfigRead | null>(null);

  // Steps 4-7 results
  const [wireguard, setWireguard] = useState<WireGuardConfigResult | null>(null);
  const [radius, setRadius] = useState<RadiusConfigResult | null>(null);
  const [hotspot, setHotspot] = useState<HotspotConfigResult | null>(null);
  const [walledGarden, setWalledGarden] = useState<WalledGardenResult | null>(null);
  const [publicToken, setPublicToken] = useState<PublicRouterTokenResult | null>(null);

  // Step 8
  const [testResult, setTestResult] = useState<TestConnectionResult | null>(null);

  useEffect(() => {
    if (!ready || !token) return;
    apiFetch<ApiEnvelope<Location[]>>("/api/v1/locations?page_size=100", { accessToken: token })
      .then((res) => setLocations(res.data))
      .catch(() => setLocations([]));
  }, [ready, token]);

  function handleError(err: unknown) {
    setError(err instanceof ApiClientError ? err.message : t("errors.generic"));
  }

  async function submitIdentityAndLocation() {
    if (!name.trim()) {
      setError(t("errors.nameRequired"));
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const res = await apiMutate<ApiEnvelope<RouterRead>>("/api/v1/routers", {
        accessToken: token,
        body: {
          name: name.trim(),
          location_id: locationId || null,
          model: model.trim() || null,
          management_ip: managementIp.trim() || null,
          mac_address: macAddress.trim() || null,
        },
      });
      setRouterId(res.data.id);
      setRouterData(res.data);
      setStep(3);
    } catch (err) {
      handleError(err);
    } finally {
      setSubmitting(false);
    }
  }

  async function submitNetworkConfig() {
    if (!routerId) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await apiMutate<ApiEnvelope<NetworkConfigRead>>(
        `/api/v1/routers/${routerId}/provisioning/network-config`,
        {
          accessToken: token,
          method: "PUT",
          body: {
            network_cidr: networkCidr.trim(),
            gateway_ip: gatewayIp.trim(),
            dns_servers: dnsServers
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean),
          },
        },
      );
      setNetworkConfig(res.data);
      setStep(4);
    } catch (err) {
      handleError(err);
    } finally {
      setSubmitting(false);
    }
  }

  async function generateWireguard() {
    if (!routerId) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await apiMutate<ApiEnvelope<WireGuardConfigResult>>(
        `/api/v1/routers/${routerId}/provisioning/wireguard`,
        { accessToken: token },
      );
      setWireguard(res.data);
    } catch (err) {
      handleError(err);
    } finally {
      setSubmitting(false);
    }
  }

  async function generateRadius() {
    if (!routerId) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await apiMutate<ApiEnvelope<RadiusConfigResult>>(
        `/api/v1/routers/${routerId}/provisioning/radius`,
        { accessToken: token },
      );
      setRadius(res.data);
    } catch (err) {
      handleError(err);
    } finally {
      setSubmitting(false);
    }
  }

  async function generateHotspot() {
    if (!routerId) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await apiMutate<ApiEnvelope<HotspotConfigResult>>(
        `/api/v1/routers/${routerId}/provisioning/hotspot`,
        { accessToken: token },
      );
      setHotspot(res.data);
    } catch (err) {
      handleError(err);
    } finally {
      setSubmitting(false);
    }
  }

  async function generateWalledGarden() {
    if (!routerId) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await apiMutate<ApiEnvelope<WalledGardenResult>>(
        `/api/v1/routers/${routerId}/provisioning/walled-garden`,
        { accessToken: token },
      );
      setWalledGarden(res.data);
      const tokenRes = await apiFetch<ApiEnvelope<PublicRouterTokenResult>>(
        `/api/v1/routers/${routerId}/provisioning/public-token`,
        { accessToken: token },
      );
      setPublicToken(tokenRes.data);
    } catch (err) {
      handleError(err);
    } finally {
      setSubmitting(false);
    }
  }

  async function runConnectivityTest() {
    if (!routerId) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await apiMutate<ApiEnvelope<TestConnectionResult>>(
        `/api/v1/routers/${routerId}/test-connection`,
        { accessToken: token },
      );
      setTestResult(res.data);
    } catch (err) {
      handleError(err);
    } finally {
      setSubmitting(false);
    }
  }

  async function completeProvisioning() {
    if (!routerId) return;
    setSubmitting(true);
    setError(null);
    try {
      await apiMutate<ApiEnvelope<RouterRead>>(
        `/api/v1/routers/${routerId}/provisioning/complete`,
        { accessToken: token },
      );
      router.push("/dashboard/network/routers");
    } catch (err) {
      handleError(err);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
      />

      <ol className="flex flex-wrap gap-2">
        {STEP_KEYS.map((stepKey, index) => {
          const stepNumber = index + 1;
          const isDone = stepNumber < step;
          const isCurrent = stepNumber === step;
          return (
            <li
              key={stepKey}
              className={`flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold ${
                isCurrent
                  ? "bg-primary text-on-primary"
                  : isDone
                    ? "bg-secondary-container text-on-secondary-container"
                    : "bg-surface-container-high text-on-surface-variant"
              }`}
            >
              {isDone ? <Check size={12} /> : stepNumber}
              {t(`steps.${stepKey}`)}
            </li>
          );
        })}
      </ol>

      {error && (
        <div className="bg-error-container text-on-error-container rounded-lg px-4 py-3 text-sm">
          {error}
        </div>
      )}

      <div className="bg-surface-container-lowest flex flex-col gap-4 rounded-xl p-6 shadow-sm">
        {step === 1 && (
          <div className="flex flex-col gap-4">
            <h2 className="text-on-surface text-lg font-semibold">{t("identity.heading")}</h2>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="flex flex-col gap-1">
                <span className={labelClass}>{t("identity.name")}</span>
                <input
                  className={inputClass}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder={t("identity.namePlaceholder")}
                />
              </label>
              <label className="flex flex-col gap-1">
                <span className={labelClass}>{t("identity.model")}</span>
                <input
                  className={inputClass}
                  value={model}
                  onChange={(e) => setModel(e.target.value)}
                  placeholder="RB750Gr3"
                />
              </label>
              <label className="flex flex-col gap-1">
                <span className={labelClass}>{t("identity.managementIp")}</span>
                <input
                  className={inputClass}
                  value={managementIp}
                  onChange={(e) => setManagementIp(e.target.value)}
                  placeholder="192.168.88.1"
                />
              </label>
              <label className="flex flex-col gap-1">
                <span className={labelClass}>{t("identity.mac")}</span>
                <input
                  className={inputClass}
                  value={macAddress}
                  onChange={(e) => setMacAddress(e.target.value)}
                  placeholder="AA:BB:CC:DD:EE:FF"
                />
              </label>
            </div>
            <button
              type="button"
              className={`${primaryButtonClass} self-end`}
              onClick={() => setStep(2)}
              disabled={!name.trim()}
            >
              {t("next")} <ChevronRight size={16} />
            </button>
          </div>
        )}

        {step === 2 && (
          <div className="flex flex-col gap-4">
            <h2 className="text-on-surface text-lg font-semibold">{t("site.heading")}</h2>
            <label className="flex flex-col gap-1">
              <span className={labelClass}>{t("site.location")}</span>
              <select
                className={inputClass}
                value={locationId}
                onChange={(e) => setLocationId(e.target.value)}
              >
                <option value="">{t("site.none")}</option>
                {locations.map((location) => (
                  <option key={location.id} value={location.id}>
                    {location.name}
                    {location.city ? ` — ${location.city}` : ""}
                  </option>
                ))}
              </select>
            </label>
            <p className="text-on-surface-variant text-xs">
              {t("site.hint")}
            </p>
            <div className="flex justify-between">
              <button type="button" className={secondaryButtonClass} onClick={() => setStep(1)}>
                {t("back")}
              </button>
              <button
                type="button"
                className={primaryButtonClass}
                onClick={submitIdentityAndLocation}
                disabled={submitting}
              >
                {submitting && <Loader2 size={16} className="animate-spin" />}
                {t("site.create")} <ChevronRight size={16} />
              </button>
            </div>
          </div>
        )}

        {step === 3 && (
          <div className="flex flex-col gap-4">
            <h2 className="text-on-surface text-lg font-semibold">{t("network.heading")}</h2>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="flex flex-col gap-1">
                <span className={labelClass}>{t("network.cidr")}</span>
                <input
                  className={inputClass}
                  value={networkCidr}
                  onChange={(e) => setNetworkCidr(e.target.value)}
                />
              </label>
              <label className="flex flex-col gap-1">
                <span className={labelClass}>{t("network.gateway")}</span>
                <input
                  className={inputClass}
                  value={gatewayIp}
                  onChange={(e) => setGatewayIp(e.target.value)}
                />
              </label>
              <label className="flex flex-col gap-1 sm:col-span-2">
                <span className={labelClass}>{t("network.dns")}</span>
                <input
                  className={inputClass}
                  value={dnsServers}
                  onChange={(e) => setDnsServers(e.target.value)}
                />
              </label>
            </div>
            <button
              type="button"
              className={`${primaryButtonClass} self-end`}
              onClick={submitNetworkConfig}
              disabled={submitting}
            >
              {submitting && <Loader2 size={16} className="animate-spin" />}
              {t("next")} <ChevronRight size={16} />
            </button>
          </div>
        )}

        {step === 4 && (
          <div className="flex flex-col gap-4">
            <h2 className="text-on-surface text-lg font-semibold">{t("wireguard.heading")}</h2>
            {!wireguard ? (
              <button
                type="button"
                className={primaryButtonClass}
                onClick={generateWireguard}
                disabled={submitting}
              >
                {submitting && <Loader2 size={16} className="animate-spin" />}
                {t("wireguard.generate")}
              </button>
            ) : (
              <>
                <CopyBlock
                  label={t("pasteTerminal")}
                  code={wireguard.router_config_script}
                  filename="wireguard-router.rsc"
                  warning={t("wireguard.warning")}
                />
                <CopyBlock
                  label={t("wireguard.serverPeer")}
                  code={wireguard.server_peer_block}
                  filename="wg0-peer-block.conf"
                />
                <button
                  type="button"
                  className={`${primaryButtonClass} self-end`}
                  onClick={() => setStep(5)}
                >
                  {t("next")} <ChevronRight size={16} />
                </button>
              </>
            )}
          </div>
        )}

        {step === 5 && (
          <div className="flex flex-col gap-4">
            <h2 className="text-on-surface text-lg font-semibold">{t("radius.heading")}</h2>
            {!radius ? (
              <button
                type="button"
                className={primaryButtonClass}
                onClick={generateRadius}
                disabled={submitting}
              >
                {submitting && <Loader2 size={16} className="animate-spin" />}
                {t("radius.generate")}
              </button>
            ) : (
              <>
                <CopyBlock
                  label={t("pasteTerminal")}
                  code={radius.router_config_script}
                  filename="radius-router.rsc"
                  warning={t("radius.warning")}
                />
                <CopyBlock
                  label={t("radius.nasClient")}
                  code={radius.nas_client_block}
                  filename="nas-client.conf"
                />
                <button
                  type="button"
                  className={`${primaryButtonClass} self-end`}
                  onClick={() => setStep(6)}
                >
                  {t("next")} <ChevronRight size={16} />
                </button>
              </>
            )}
          </div>
        )}

        {step === 6 && (
          <div className="flex flex-col gap-4">
            <h2 className="text-on-surface text-lg font-semibold">
              {t("hotspot.heading")}
            </h2>
            {!hotspot ? (
              <button
                type="button"
                className={primaryButtonClass}
                onClick={generateHotspot}
                disabled={submitting}
              >
                {submitting && <Loader2 size={16} className="animate-spin" />}
                {t("hotspot.generate")}
              </button>
            ) : (
              <>
                <CopyBlock
                  label={t("pasteTerminal")}
                  code={hotspot.router_config_script}
                  filename="hotspot-router.rsc"
                />
                <button
                  type="button"
                  className={`${primaryButtonClass} self-end`}
                  onClick={() => setStep(7)}
                >
                  {t("next")} <ChevronRight size={16} />
                </button>
              </>
            )}
          </div>
        )}

        {step === 7 && (
          <div className="flex flex-col gap-4">
            <h2 className="text-on-surface text-lg font-semibold">{t("walledGarden.heading")}</h2>
            {!walledGarden ? (
              <button
                type="button"
                className={primaryButtonClass}
                onClick={generateWalledGarden}
                disabled={submitting}
              >
                {submitting && <Loader2 size={16} className="animate-spin" />}
                {t("walledGarden.generate")}
              </button>
            ) : (
              <>
                <p className="text-on-surface-variant text-xs">
                  {t("walledGarden.domainsHint")}
                </p>
                <ul className="text-on-surface flex flex-wrap gap-2 text-sm">
                  {walledGarden.domains.map((domain) => (
                    <li
                      key={domain}
                      className="bg-surface-container-high rounded-full px-3 py-1 font-mono text-xs"
                    >
                      {domain}
                    </li>
                  ))}
                </ul>
                <CopyBlock
                  label={t("pasteTerminal")}
                  code={walledGarden.router_config_script}
                  filename="walled-garden.rsc"
                />
                {publicToken && (
                  <CopyBlock
                    label={t("walledGarden.redirect")}
                    code={publicToken.example_redirect_url}
                  />
                )}
                <button
                  type="button"
                  className={`${primaryButtonClass} self-end`}
                  onClick={() => setStep(8)}
                >
                  {t("next")} <ChevronRight size={16} />
                </button>
              </>
            )}
          </div>
        )}

        {step === 8 && (
          <div className="flex flex-col gap-4">
            <h2 className="text-on-surface text-lg font-semibold">{t("test.heading")}</h2>
            <p className="text-on-surface-variant text-xs">
              {t("test.hint")}
            </p>
            <button
              type="button"
              className={primaryButtonClass}
              onClick={runConnectivityTest}
              disabled={submitting}
            >
              {submitting && <Loader2 size={16} className="animate-spin" />}
              {t("test.run")}
            </button>
            {testResult && (
              <div
                className={`rounded-lg px-4 py-3 text-sm ${
                  testResult.reachable
                    ? "bg-secondary-container text-on-secondary-container"
                    : "bg-error-container text-on-error-container"
                }`}
              >
                {testResult.reachable
                  ? t("test.reachable", { latency: String(testResult.latency_ms ?? "?") })
                  : testResult.detail
                    ? t("test.unreachableDetail", { detail: testResult.detail })
                    : t("test.unreachable")}
              </div>
            )}
            <button
              type="button"
              className={`${primaryButtonClass} self-end`}
              onClick={() => setStep(9)}
            >
              {t("next")} <ChevronRight size={16} />
            </button>
          </div>
        )}

        {step === 9 && (
          <div className="flex flex-col gap-4">
            <h2 className="text-on-surface text-lg font-semibold">{t("save.heading")}</h2>
            <p className="text-on-surface-variant text-sm">
              {t("save.body", { name: router_?.name ?? t("save.thisRouter") })}
            </p>
            <button
              type="button"
              className={`${primaryButtonClass} self-end`}
              onClick={completeProvisioning}
              disabled={submitting}
            >
              {submitting && <Loader2 size={16} className="animate-spin" />}
              {t("finish")}
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

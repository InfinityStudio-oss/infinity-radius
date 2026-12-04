"use client";

/**
 * Studio preview: renders the real PortalView at a true device width and
 * scales it down to fit. PortalView lays out by its own container width,
 * so a 390px frame shows exactly the mobile layout customers get.
 */

import { useEffect, useRef, useState } from "react";
import { PortalView, type PortalOutcome } from "@/components/captive-portal/portal-view";
import type { PublicPortalConfig } from "@/lib/captive-portal/portal-config";
import { visiblePackages } from "@/lib/captive-portal/portal-config";
import type { PortalPackage } from "@/lib/captive-portal/plans";
import type { PortalLanguage } from "@/lib/captive-portal/portal-i18n";

export type PreviewDevice = "mobile" | "tablet" | "desktop";
export type PreviewScreen = "plans" | "checkout" | "voucher" | "waiting" | "review" | "connected" | "failed";

export const DEVICE_SIZE: Record<PreviewDevice, { width: number; height: number }> = {
  mobile: { width: 390, height: 780 },
  tablet: { width: 768, height: 960 },
  desktop: { width: 1280, height: 800 },
};

const noop = () => undefined;

export function previewStateFor(
  screen: PreviewScreen,
  config: PublicPortalConfig,
  packages: readonly PortalPackage[],
): { entry: "plans" | "voucher"; selectedId: string | null; outcome: PortalOutcome | null; phone: string } {
  const first = visiblePackages(packages, config.packages)[0] ?? null;
  // A fixed example expiry so the preview never depends on the clock.
  const exampleExpiry = "2026-01-15T18:00:00Z";
  switch (screen) {
    case "checkout":
      return { entry: "plans", selectedId: first?.id ?? null, outcome: null, phone: "0712 345 678" };
    case "voucher":
      return { entry: "voucher", selectedId: null, outcome: null, phone: "" };
    case "waiting":
      return { entry: "plans", selectedId: first?.id ?? null, outcome: { kind: "waiting" }, phone: "" };
    case "review":
      return { entry: "plans", selectedId: first?.id ?? null, outcome: { kind: "under-review" }, phone: "" };
    case "connected":
      return {
        entry: "plans",
        selectedId: first?.id ?? null,
        outcome: { kind: "connected", expiresAt: exampleExpiry, receipt: null, canStartBrowsing: true },
        phone: "",
      };
    case "failed":
      return { entry: "plans", selectedId: first?.id ?? null, outcome: { kind: "failed" }, phone: "" };
    default:
      return { entry: "plans", selectedId: null, outcome: null, phone: "" };
  }
}

export function PortalPreview({
  config,
  packages,
  device,
  screen,
  language,
  onLanguageChange,
  className,
}: {
  config: PublicPortalConfig;
  packages: readonly PortalPackage[];
  device: PreviewDevice;
  screen: PreviewScreen;
  language: PortalLanguage;
  onLanguageChange?: (language: PortalLanguage) => void;
  className?: string;
}) {
  const hostRef = useRef<HTMLDivElement>(null);
  const [available, setAvailable] = useState<number>(0);
  const size = DEVICE_SIZE[device];

  useEffect(() => {
    const host = hostRef.current;
    if (!host || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setAvailable(entry.contentRect.width);
    });
    observer.observe(host);
    return () => observer.disconnect();
  }, []);

  const scale = available > 0 ? Math.min(1, available / size.width) : 1;
  const state = previewStateFor(screen, config, packages);
  const selected = packages.find((p) => p.id === state.selectedId) ?? null;

  return (
    <div ref={hostRef} className={className}>
      <div
        className="border-outline-variant/40 mx-auto overflow-hidden rounded-[1.25rem] border shadow-lg"
        style={{ width: size.width * scale, height: size.height * scale }}
        data-testid="portal-preview"
        data-device={device}
      >
        <div
          // inert: the preview is for looking, never for submitting anything.
          inert
          className="overflow-y-auto"
          style={{
            width: size.width,
            height: size.height,
            transform: `scale(${scale})`,
            transformOrigin: "top left",
          }}
        >
          <PortalView
            preview
            config={config}
            packages={packages}
            language={language}
            onLanguageChange={onLanguageChange}
            siteName="Main Hall"
            entry={state.entry}
            onEntryChange={noop}
            selectedId={state.selectedId}
            onSelect={noop}
            phone={state.phone}
            onPhoneChange={noop}
            voucherCode=""
            onVoucherCodeChange={noop}
            onPay={noop}
            onRedeem={noop}
            outcome={state.outcome}
            outcomeSummary={
              state.outcome && selected
                ? { packageName: selected.name, amount: selected.price_tzs, phoneMasked: "2557****678" }
                : null
            }
            onRetry={noop}
            onStartBrowsing={noop}
          />
        </div>
      </div>
    </div>
  );
}

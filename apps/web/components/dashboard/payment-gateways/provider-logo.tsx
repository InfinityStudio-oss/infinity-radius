"use client";

import { useState } from "react";
import { cn } from "@infinity-radius/ui";
import type { ProviderDef } from "@/lib/payment-gateways";

/**
 * Official provider marks, served from /public/providers (never hotlinked).
 * Each was taken from the provider's own website and only cropped to its
 * square mark and re-encoded:
 *   selcom      selcom.net site icon
 *   infinitypay infinitypay.me site icon
 *   dalipay     dalipay.co.tz header logo (DP badge)
 *   sonicpesa   sonicpesa.com logo (circular mark)
 *   clickpesa   clickpesa.com header logo (mark)
 * AzamPay publishes only a white-on-transparent logo and a 16px favicon, so
 * it uses the initials badge; Snippe has no mark taken yet, so it does too. A provider missing here, or an image that
 * fails to load, falls back to the same badge.
 */
export const PROVIDER_LOGOS: Record<string, string> = {
  SELCOM_BYO: "/providers/selcom.png",
  INFINITYPAY: "/providers/infinitypay.png",
  DALIPAY: "/providers/dalipay.png",
  SONICPESA: "/providers/sonicpesa.png",
  CLICKPESA: "/providers/clickpesa.png",
};

const SIZES = { sm: "h-8 w-8 rounded-lg text-xs", md: "h-10 w-10 rounded-xl text-sm", lg: "h-12 w-12 rounded-xl text-base" };

export function ProviderLogo({
  provider,
  size = "md",
}: {
  provider: Pick<ProviderDef, "key" | "name"> & { monogram?: string };
  size?: keyof typeof SIZES;
}) {
  const [failed, setFailed] = useState(false);
  const src = PROVIDER_LOGOS[provider.key];

  if (!src || failed) {
    return (
      <span
        aria-hidden="true"
        data-testid="provider-logo-fallback"
        className={cn(
          "bg-primary/10 text-primary flex shrink-0 items-center justify-center font-bold tracking-tight",
          SIZES[size],
        )}
      >
        {provider.monogram || provider.name.slice(0, 2).toUpperCase()}
      </span>
    );
  }

  // A white tile in every theme: the marks are designed for light
  // backgrounds and must stay legible in Dark.
  return (
    <span
      className={cn(
        "flex shrink-0 items-center justify-center overflow-hidden bg-white p-0.5 ring-1 ring-black/10",
        SIZES[size],
      )}
    >
      {/* eslint-disable-next-line @next/next/no-img-element -- tiny local asset, fixed size */}
      <img
        src={src}
        alt=""
        aria-hidden="true"
        width={160}
        height={160}
        loading="lazy"
        decoding="async"
        onError={() => setFailed(true)}
        className="h-full w-full object-contain"
      />
    </span>
  );
}

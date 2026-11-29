import Image from "next/image";
import { cn } from "@infinity-radius/ui";

export interface PublicLogoProps {
  className?: string;
  /** "full" = shield + wordmark (header, footer brand column). "mark" =
   * shield only, for tight spaces. */
  variant?: "full" | "mark";
  priority?: boolean;
  /** "light" renders the wordmark in white for dark backgrounds. */
  tone?: "default" | "light";
}

const MARK_ASPECT = 413 / 464;

/**
 * Infinity Billing brand: the shield mark (apps/web/public/brand/, no
 * baked-in text) plus a live-text wordmark. The old full-lockup PNG has
 * the previous "Infinity Billing" name rendered into the image, so it is no
 * longer used on the site (kept on disk only because already-sent emails
 * reference it).
 */
function BrandMark({ priority, className }: { priority?: boolean; className?: string }) {
  return (
    <span className={cn("relative inline-block h-9 w-auto", className)} style={{ aspectRatio: MARK_ASPECT }}>
      <Image
        src="/brand/infinity-billing-mark.png"
        alt="Infinity Billing"
        fill
        priority={priority}
        className="object-contain"
        sizes="36px"
      />
    </span>
  );
}

export function PublicLogo({ className, variant = "full", priority, tone = "default" }: PublicLogoProps) {
  if (variant === "mark") {
    return <BrandMark priority={priority} className={className} />;
  }

  return (
    <span className={cn("inline-flex h-10 items-center gap-2", className)}>
      <BrandMark priority={priority} className="h-full" />
      <span
        className={cn(
          "text-lg font-bold leading-none tracking-tight",
          tone === "light" ? "text-white" : "text-blue-700",
        )}
      >
        Infinity Billing
      </span>
    </span>
  );
}

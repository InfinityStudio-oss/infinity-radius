import type { Metadata } from "next";

// page.tsx is a Client Component and cannot export metadata itself.
export const metadata: Metadata = {
  title: "Get Started",
  description:
    "Create your Infinity Billing account to set up ISP billing, hotspot packages, vouchers and customer payments.",
  alternates: { canonical: "/get-started" },
};

export default function GetStartedLayout({ children }: { children: React.ReactNode }) {
  return children;
}

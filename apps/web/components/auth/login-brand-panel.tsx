import { Activity, CreditCard, Router, UsersRound } from "lucide-react";
import { PublicLogo } from "@/components/public/public-logo";

const BENEFITS = [
  { icon: UsersRound, text: "Manage customers and packages" },
  { icon: CreditCard, text: "Automate billing and collections" },
  { icon: Router, text: "Monitor routers and network operations" },
  { icon: Activity, text: "Control your ISP from one dashboard" },
] as const;

/** Decorative network/billing artwork. Purely visual — hidden from screen readers. */
function NetworkArtwork() {
  const nodes = [
    [70, 90],
    [210, 60],
    [330, 150],
    [150, 200],
    [280, 270],
    [90, 320],
    [380, 330],
  ] as const;
  const links = [
    [0, 1],
    [1, 2],
    [0, 3],
    [3, 2],
    [3, 4],
    [2, 4],
    [3, 5],
    [4, 6],
    [5, 4],
  ] as const;

  return (
    <svg
      aria-hidden="true"
      focusable="false"
      viewBox="0 0 440 400"
      className="pointer-events-none absolute inset-0 h-full w-full"
      preserveAspectRatio="xMidYMid slice"
    >
      <defs>
        <pattern id="ib-grid" width="28" height="28" patternUnits="userSpaceOnUse">
          <path d="M28 0H0V28" fill="none" stroke="rgb(148 163 184 / 0.08)" strokeWidth="1" />
        </pattern>
        <radialGradient id="ib-glow" cx="70%" cy="30%" r="70%">
          <stop offset="0%" stopColor="rgb(34 211 238 / 0.22)" />
          <stop offset="60%" stopColor="rgb(37 99 235 / 0.08)" />
          <stop offset="100%" stopColor="transparent" />
        </radialGradient>
        <linearGradient id="ib-link" x1="0" x2="1" y1="0" y2="1">
          <stop offset="0%" stopColor="rgb(34 211 238 / 0.55)" />
          <stop offset="100%" stopColor="rgb(16 185 129 / 0.35)" />
        </linearGradient>
      </defs>
      <rect width="440" height="400" fill="url(#ib-grid)" />
      <rect width="440" height="400" fill="url(#ib-glow)" />
      {links.map(([a, b]) => (
        <line
          key={`${a}-${b}`}
          x1={nodes[a][0]}
          y1={nodes[a][1]}
          x2={nodes[b][0]}
          y2={nodes[b][1]}
          stroke="url(#ib-link)"
          strokeWidth="1.2"
        />
      ))}
      {nodes.map(([x, y], i) => (
        <g key={i}>
          <circle cx={x} cy={y} r="9" fill="rgb(34 211 238 / 0.10)" />
          <circle cx={x} cy={y} r="3.5" fill={i % 3 === 0 ? "rgb(16 185 129)" : "rgb(34 211 238)"} />
        </g>
      ))}
      {/* WiFi signal arcs radiating from the central node */}
      {[22, 36, 50].map((r) => (
        <path
          key={r}
          d={`M ${330 - r} ${150 - r * 0.15} A ${r} ${r} 0 0 1 ${330 + r} ${150 - r * 0.15}`}
          fill="none"
          stroke="rgb(34 211 238 / 0.35)"
          strokeWidth="1.5"
          strokeLinecap="round"
        />
      ))}
    </svg>
  );
}

export function LoginBrandPanel() {
  return (
    <section
      aria-label="About Infinity Billing"
      className="relative hidden overflow-hidden bg-[#070b17] lg:flex lg:w-[52%] lg:flex-col lg:justify-between lg:p-12 xl:p-16"
    >
      <NetworkArtwork />

      <div className="relative">
        <PublicLogo variant="full" tone="light" priority className="h-11" />
      </div>

      <div className="relative max-w-lg">
        <h2 className="text-4xl font-bold leading-tight tracking-tight text-white xl:text-5xl">
          Smarter billing for <span className="text-cyan-300">modern ISPs</span>
        </h2>
        <p className="mt-5 text-base leading-relaxed text-slate-300 xl:text-lg">
          Manage customers, subscriptions, payments, vouchers, routers and network operations
          from one powerful platform.
        </p>

        <ul className="mt-10 grid gap-4">
          {BENEFITS.map(({ icon: Icon, text }) => (
            <li key={text} className="flex items-center gap-3 text-sm text-slate-200 xl:text-base">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-cyan-400/20 bg-cyan-400/10 text-cyan-300">
                <Icon size={18} aria-hidden="true" />
              </span>
              {text}
            </li>
          ))}
        </ul>
      </div>

      <p className="relative text-xs text-slate-500">
        Built for ISPs, WISPs and WiFi operators in Tanzania.
      </p>
    </section>
  );
}

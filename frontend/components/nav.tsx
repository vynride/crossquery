"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "@/lib/utils";

const LINKS = [
  { href: "/", label: "Ask" },
  { href: "/plan", label: "Plan" },
  { href: "/catalog", label: "Catalog" },
  { href: "/connections", label: "Connections" },
  { href: "/evaluation", label: "Evaluation" },
];

export function Nav() {
  const pathname = usePathname();
  return (
    <header className="sticky top-0 z-40 border-b border-hairline-soft bg-canvas/95 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-6">
        <Link href="/" className="flex items-baseline gap-2.5">
          <span className="font-display text-2xl leading-none text-ink">
            CrossQuery
          </span>
          <span className="hidden text-[11px] font-semibold uppercase tracking-[1px] text-stone sm:inline">
            natural-language federation
          </span>
        </Link>
        <nav className="flex items-center gap-1">
          {LINKS.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              className={cn(
                "rounded-md px-3 py-2 text-sm font-medium transition-colors",
                pathname === link.href
                  ? "bg-ink text-on-dark"
                  : "text-steel hover:bg-surface hover:text-ink",
              )}
            >
              {link.label}
            </Link>
          ))}
        </nav>
      </div>
      <div className="sunset-stripe h-1 w-full" />
    </header>
  );
}

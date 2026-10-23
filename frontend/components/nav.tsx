"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { Logo } from "@/components/logo";
import { cn } from "@/lib/utils";

const LINKS = [
  { href: "/", label: "Ask" },
  { href: "/multimodal", label: "Multimodal" },
  { href: "/plan", label: "Plan" },
  { href: "/catalog", label: "Catalog" },
  { href: "/connections", label: "Connections" },
  { href: "/evaluation", label: "Evaluation" },
];

export function Nav() {
  const pathname = usePathname();
  return (
    <header className="sticky top-0 z-40 border-b border-hairline-soft bg-canvas/95 backdrop-blur">
      <div className="mx-auto flex min-h-16 max-w-6xl flex-wrap items-center justify-between gap-2 px-6 py-2 lg:flex-nowrap">
        <Link href="/" className="flex items-center gap-2.5">
          <Logo />
          <span className="hidden text-[11px] font-semibold uppercase tracking-[1px] text-stone xl:inline">
            natural-language federation
          </span>
        </Link>
        <nav
          className="flex w-full items-center gap-1 overflow-x-auto lg:w-auto"
          aria-label="Main navigation"
        >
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

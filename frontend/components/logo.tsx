"use client";

import { useId } from "react";

import { cn } from "@/lib/utils";

export function LogoMark({ className }: { className?: string }) {
  const raw = useId();
  const uid = raw.replace(/[^a-zA-Z0-9]/g, "");
  const gradient = `cq-sunset-${uid}`;

  return (
    <svg
      viewBox="0 0 32 32"
      fill="none"
      role="img"
      aria-label="CrossQuery"
      className={cn("h-7 w-7", className)}
    >
      <defs>
        <linearGradient
          id={gradient}
          x1="8"
          y1="24"
          x2="24"
          y2="8"
          gradientUnits="userSpaceOnUse"
        >
          <stop offset="0" stopColor="#fa520f" />
          <stop offset="0.45" stopColor="#ffa110" />
          <stop offset="0.75" stopColor="#ffb83e" />
          <stop offset="1" stopColor="#ffd900" />
        </linearGradient>
      </defs>
      <ellipse
        cx="16"
        cy="16"
        rx="12.8"
        ry="5.4"
        transform="rotate(45 16 16)"
        className="stroke-ink"
        strokeWidth="1.8"
      />
      <ellipse
        cx="16"
        cy="16"
        rx="12.8"
        ry="5.4"
        transform="rotate(-45 16 16)"
        className="stroke-ink"
        strokeWidth="1.8"
      />
      <circle cx="16" cy="16" r="5.4" fill={`url(#${gradient})`} />
    </svg>
  );
}

export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn("flex items-center gap-2", className)}>
      <LogoMark />
      <span className="font-display text-2xl leading-none text-ink">
        CrossQuery
      </span>
    </span>
  );
}

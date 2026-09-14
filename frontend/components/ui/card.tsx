import * as React from "react";

import { cn } from "@/lib/utils";

export function Card({
  className,
  variant = "base",
  ...props
}: React.HTMLAttributes<HTMLDivElement> & {
  variant?: "base" | "cream" | "code";
}) {
  return (
    <div
      className={cn(
        "rounded-lg border",
        variant === "base" && "border-hairline-soft bg-canvas",
        variant === "cream" && "border-beige-deep bg-cream",
        variant === "code" && "border-white/10 bg-surface-code text-on-dark",
        className,
      )}
      {...props}
    />
  );
}

export function CardHeader({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("px-6 pt-5 pb-3", className)} {...props} />;
}

export function CardTitle({
  className,
  ...props
}: React.HTMLAttributes<HTMLHeadingElement>) {
  return (
    <h3 className={cn("text-base font-medium text-ink", className)} {...props} />
  );
}

export function CardDescription({
  className,
  ...props
}: React.HTMLAttributes<HTMLParagraphElement>) {
  return <p className={cn("text-sm text-steel", className)} {...props} />;
}

export function CardContent({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("px-6 pb-6", className)} {...props} />;
}

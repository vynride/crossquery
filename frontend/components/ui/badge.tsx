import { cva, type VariantProps } from "class-variance-authority";
import * as React from "react";

import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold",
  {
    variants: {
      variant: {
        orange: "bg-primary text-on-primary",
        cream: "bg-cream-deeper text-ink",
        dark: "bg-ink text-on-dark",
        outline: "border border-hairline-strong text-steel",
        done: "bg-done/10 text-done",
        failed: "bg-failed/10 text-failed",
        running: "bg-running/15 text-primary-deep",
        pending: "bg-hairline text-steel",
      },
    },
    defaultVariants: { variant: "cream" },
  },
);

export function Badge({
  className,
  variant,
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}

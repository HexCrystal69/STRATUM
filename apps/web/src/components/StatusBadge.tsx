import React from "react";

type Variant = "ok" | "warn" | "err" | "neutral";

interface StatusBadgeProps {
  variant: Variant;
  children: React.ReactNode;
}

export function StatusBadge({ variant, children }: StatusBadgeProps) {
  return <span className={`badge badge-${variant}`}>{children}</span>;
}

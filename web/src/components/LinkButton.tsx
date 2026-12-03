// What: a button that navigates inside the app (a Next <Link> styled as a Mantine Button).
// Why: server components cannot pass `component={Link}` to a Mantine Button themselves.

"use client";

import { Button, type ButtonProps } from "@mantine/core";
import Link from "next/link";
import type { ReactNode } from "react";

export interface LinkButtonProps extends Omit<ButtonProps, "component"> {
  href: string;
  children: ReactNode;
  "aria-label"?: string;
}

export function LinkButton({ href, children, ...props }: LinkButtonProps) {
  return (
    <Button component={Link} href={href} {...props}>
      {children}
    </Button>
  );
}

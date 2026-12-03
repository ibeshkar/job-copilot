// What: wraps running text (help, explanations, letters) at a readable measure (~70 characters).
// Why: lines longer than that are tiring to read; pages should not each pick a width.

import type { ComponentPropsWithoutRef } from "react";

import classes from "./Prose.module.css";

export type ProseProps = ComponentPropsWithoutRef<"div">;

export function Prose({ className, ...props }: ProseProps) {
  return <div className={[classes.prose, className].filter(Boolean).join(" ")} {...props} />;
}

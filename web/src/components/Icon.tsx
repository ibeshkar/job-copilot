// What: the one way to draw an icon — a Tabler outline icon at stroke 1.8, in one of four
//       sizes: 14 (inside a badge or chip), 16 (next to metadata), 20 (in controls), 22 (in
//       the sidebar).
// Why: stroke and size stay consistent across the app. Icons are decorative by default
//      (hidden from screen readers, because a text label is next to them); pass `label` only
//      when the icon is the sole content of something and must be announced.
// Note: until each page is redesigned (P2–P6), older code still renders Tabler icons
//       directly; globals.css gives every Tabler icon the same 1.8 stroke meanwhile.

import type { TablerIcon } from "@tabler/icons-react";

export type IconSize = 14 | 16 | 20 | 22;

export const ICON_STROKE = 1.8;

export interface IconProps {
  /** The Tabler outline icon, e.g. `IconBriefcase`. */
  icon: TablerIcon;
  /** 14 inside a badge or chip, 16 next to metadata, 20 in controls (default), 22 in the sidebar. */
  size?: IconSize;
  /** Accessible name; leave out when a visible text label is next to the icon. */
  label?: string;
  className?: string;
}

export function Icon({ icon: Glyph, size = 20, label, className }: IconProps) {
  return (
    <Glyph
      size={size}
      stroke={ICON_STROKE}
      className={className}
      focusable="false"
      {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}
    />
  );
}

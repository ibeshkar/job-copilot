// What: a list and the detail of its selected item, side by side (39% / 61% unless the caller
//       chooses another share). Under 960 px only one of them shows: the list, or the
//       selected item's detail with a "Back" button.
// Why: Find jobs (and later Inbox, Chat and Help) read one item at a time from a long list.
//      Side by side on a wide screen the list keeps its place while the detail changes; on a
//      narrow screen the detail gets the whole width. Switching keeps the list mounted, so its
//      state survives, and going back restores the scroll position and puts the focus on the
//      item that was open.
// Used by: src/features/discovery/ListingsSplit.tsx (Find jobs), src/features/gmail/InboxView.tsx.
//
// The list marks each item's focus target with `data-split-key="<key>"`; `selectedKey` names
// the open one. Which item is open (and so whether the detail shows on a narrow screen) is
// the caller's state, e.g. `?listing=ID` in the address.

"use client";

import { Button } from "@mantine/core";
import { useMediaQuery } from "@mantine/hooks";
import { IconArrowLeft } from "@tabler/icons-react";
import { useEffect, useLayoutEffect, useRef, type CSSProperties, type ReactNode } from "react";

import { Icon } from "./Icon";
import classes from "./SplitView.module.css";

/** The width under which only one pane shows (Mantine's `md`, the sidebar's breakpoint). */
export const SPLIT_VIEW_QUERY = "(min-width: 60em)";

export interface SplitViewProps {
  /** The list pane: a heading, controls and the items. */
  list: ReactNode;
  /** The open item's detail; null when nothing is open. */
  detail: ReactNode | null;
  /** The open item's key (its `data-split-key` in the list); null when nothing is open. */
  selectedKey: string | null;
  /** Close the detail (narrow screens: back to the list). */
  onBack: () => void;
  /** The back button's text, e.g. "Back to results". */
  backLabel?: string;
  /** Accessible names of the two regions. */
  listLabel: string;
  detailLabel: string;
  /** Shown in the detail pane on a wide screen when nothing is open. */
  emptyDetail?: ReactNode;
  /** The list's share of the width on a wide screen, in percent (default 39). */
  listShare?: number;
  className?: string;
}

const useIsomorphicLayoutEffect = typeof window === "undefined" ? useEffect : useLayoutEffect;

export function SplitView({
  list,
  detail,
  selectedKey,
  onBack,
  backLabel = "Back to the list",
  listLabel,
  detailLabel,
  emptyDetail = null,
  listShare = 39,
  className,
}: SplitViewProps) {
  const wide = useMediaQuery(SPLIT_VIEW_QUERY, true, { getInitialValueInEffect: false });
  const listRef = useRef<HTMLDivElement>(null);
  const detailRef = useRef<HTMLDivElement>(null);
  const savedScroll = useRef<number | null>(null);
  const lastKey = useRef<string | null>(selectedKey);
  const showDetail = selectedKey !== null && detail !== null;
  const mode = wide ? "both" : showDetail ? "detail" : "list";

  // Narrow screens: leaving the list remembers where it was; coming back restores it and
  // focuses the item that was open.
  useIsomorphicLayoutEffect(() => {
    if (wide) {
      savedScroll.current = null;
      lastKey.current = selectedKey;
      return;
    }
    if (mode === "detail") {
      if (savedScroll.current === null) savedScroll.current = window.scrollY;
      window.scrollTo({ top: 0 });
      detailRef.current?.focus({ preventScroll: true });
    } else if (savedScroll.current !== null) {
      window.scrollTo({ top: savedScroll.current });
      savedScroll.current = null;
      const key = lastKey.current;
      if (key !== null) {
        const item = listRef.current?.querySelector<HTMLElement>(
          `[data-split-key="${CSS.escape(key)}"]`,
        );
        item?.focus({ preventScroll: true });
      }
    }
    if (selectedKey !== null) lastKey.current = selectedKey;
  }, [mode, wide, selectedKey]);

  return (
    <div
      className={`${classes.split} ${className ?? ""}`}
      data-mode={mode}
      style={
        {
          "--split-list": `${listShare}fr`,
          "--split-detail": `${100 - listShare}fr`,
        } as CSSProperties
      }
    >
      <section
        className={classes.list}
        aria-label={listLabel}
        ref={listRef}
        hidden={mode === "detail" || undefined}
      >
        {list}
      </section>
      <section
        className={classes.detail}
        aria-label={detailLabel}
        ref={detailRef}
        tabIndex={-1}
        hidden={mode === "list" || undefined}
      >
        {!wide && showDetail ? (
          <Button
            variant="subtle"
            className={classes.back}
            leftSection={<Icon icon={IconArrowLeft} size={20} />}
            onClick={onBack}
          >
            {backLabel}
          </Button>
        ) : null}
        {showDetail ? detail : emptyDetail}
      </section>
    </div>
  );
}

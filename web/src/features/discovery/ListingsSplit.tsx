// What: the result list of Find jobs beside the open role's detail (SplitView), with the open
//       role in the address (`?listing=ID`).
// Why: the search results and the saved/imported listings are read the same way: scan the
//      list, read one role in full. Keeping the open role in the address means a reload, the
//      back button or a shared link shows the same role. On a wide screen the first role is
//      open until another is chosen; on a narrow one nothing is open until the user picks one.
// Used by: SearchView.tsx, SavedListingsView.tsx.

"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, type ReactNode } from "react";

import { SPLIT_VIEW_QUERY, SplitView } from "@/components";
import { useMatchMedia } from "@/lib/media";

import { useListingDetail } from "./api";
import { ListingCard } from "./ListingCard";
import { ResultCard } from "./ResultCard";
import classes from "./results.module.css";
import type { Listing } from "./types";
import { useNow } from "./useNow";

export interface SplitItem {
  listing: Listing;
  /** Search results: why it matched and which filtered details it does not state. */
  match?: { matched: string[]; unknown: string[] };
  /** A job new to the user in this saved search (the "New" badge). */
  isNew?: boolean;
}

export interface ListingsSplitProps {
  items: readonly SplitItem[];
  /** The list's heading row: "24 jobs" and its controls (sort, filters). */
  head: ReactNode;
  /** Shown instead of the cards when there are none. */
  empty?: ReactNode;
  /** Under the cards, e.g. pagination. */
  footer?: ReactNode;
  /** Offer "Remove listing" in the detail (the saved/imported view). */
  allowDelete?: boolean;
  listLabel: string;
  backLabel?: string;
}

/** Reads `?listing=ID`; anything else is "nothing chosen". */
export function parseListingParam(value: string | null): number | null {
  if (!value || !/^\d{1,12}$/.test(value)) return null;
  const id = Number(value);
  return id > 0 ? id : null;
}

/** The address with `listing` set (or removed), keeping every other parameter. */
export function listingHref(
  pathname: string,
  params: URLSearchParams | Readonly<URLSearchParams>,
  listingId: number | null,
): string {
  const next = new URLSearchParams(params.toString());
  if (listingId === null) next.delete("listing");
  else next.set("listing", String(listingId));
  const query = next.toString();
  return query ? `${pathname}?${query}` : pathname;
}

export function ListingsSplit({
  items,
  head,
  empty = null,
  footer = null,
  allowDelete = false,
  listLabel,
  backLabel = "Back to results",
}: ListingsSplitProps) {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const wide = useMatchMedia(SPLIT_VIEW_QUERY, true);
  const now = useNow(60_000);

  const chosen = parseListingParam(params.get("listing"));
  const firstId = items[0]?.listing.id ?? null;
  const openId = chosen ?? (wide ? firstId : null);
  const inList = items.find((item) => item.listing.id === openId) ?? null;
  // A role chosen in the address but not in this list (e.g. from a link) is read on its own.
  const alone = useListingDetail(openId ?? 0, openId !== null && inList === null);
  const open: SplitItem | null = inList ?? (alone.data ? { listing: alone.data } : null);

  const choose = useCallback(
    (listingId: number | null): void => {
      router.replace(listingHref(pathname, params, listingId), { scroll: false });
    },
    [router, pathname, params],
  );

  const afterHidden = (listingId: number): void => {
    if (openId !== listingId) return;
    const index = items.findIndex((item) => item.listing.id === listingId);
    const next = items[index + 1] ?? items[index - 1] ?? null;
    choose(wide ? (next?.listing.id ?? null) : null);
  };

  const list = (
    <>
      <div className={classes.listHead}>{head}</div>
      {items.length === 0 ? (
        empty
      ) : (
        <ul className={classes.resultList} data-testid="results">
          {items.map((item) => (
            <li key={item.listing.id}>
              <ResultCard
                listing={item.listing}
                selected={item.listing.id === openId}
                href={listingHref(pathname, params, item.listing.id)}
                onSelect={choose}
                nowMs={now}
                onHidden={afterHidden}
                isNew={item.isNew}
              />
            </li>
          ))}
        </ul>
      )}
      {footer}
    </>
  );

  return (
    <SplitView
      list={list}
      listLabel={listLabel}
      detailLabel="Selected role"
      selectedKey={open ? String(open.listing.id) : null}
      onBack={() => choose(null)}
      backLabel={backLabel}
      detail={
        open ? (
          <ListingCard
            key={open.listing.id}
            listing={open.listing}
            match={open.match}
            allowDelete={allowDelete}
            onDeleted={() => afterHidden(open.listing.id)}
          />
        ) : null
      }
      emptyDetail={
        items.length > 0 ? (
          <p className={classes.listEmpty}>Choose a role to read it here.</p>
        ) : null
      }
    />
  );
}

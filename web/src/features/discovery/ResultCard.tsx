// What: one role in the Find jobs list: logo, role, company, "Berlin · Hybrid", where it came
//       from and how old it is, and a "…" menu (open the posting, hide it, ungroup it).
// Why: the list is for scanning; everything else (applying, saving, the skills check, the
//      description) lives in the detail pane next to it. The whole card selects the role; its
//      title is a real link (`?listing=ID`) so it works with the keyboard, in a new tab and for
//      screen readers, and it is the focus target when the narrow view returns to the list.
//      Text from the source is rendered as plain text.
// Used by: ListingsSplit.tsx.

"use client";

import { ActionIcon, Menu } from "@mantine/core";
import {
  IconDots,
  IconExternalLink,
  IconEyeOff,
  IconMapPin,
  IconRss,
  IconUnlink,
} from "@tabler/icons-react";
import Link from "next/link";
import { useId, useState, type MouseEvent } from "react";

import { CompanyLogo, ConfirmDialog, ErrorAlert, Icon, UntrustedText } from "@/components";
import { sanitizeUntrustedText } from "@/lib/untrusted";

import { useListingActions } from "./api";
import { deriveCardState } from "./cardState";
import { ageLabel, formatDate, resultSourceLabel, workModeLabel } from "./labels";
import { openPendingTab } from "./openLink";
import classes from "./results.module.css";
import type { Listing } from "./types";

export interface ResultCardProps {
  listing: Listing;
  selected: boolean;
  /** The address that opens this role (`/jobs?listing=ID`, keeping the other parameters). */
  href: string;
  onSelect: (listingId: number) => void;
  /** Now, for the age ("2h ago"); from `useNow`. */
  nowMs: number;
  /** The role was hidden: the caller moves the selection on. */
  onHidden?: (listingId: number) => void;
  /** New to the user since they last opened this saved search. */
  isNew?: boolean;
}

export function ResultCard({
  listing,
  selected,
  href,
  onSelect,
  nowMs,
  onHidden,
  isNew = false,
}: ResultCardProps) {
  const titleId = useId();
  const actions = useListingActions(listing.id);
  const state = deriveCardState(listing);
  const [confirmHide, setConfirmHide] = useState(false);

  const title = sanitizeUntrustedText(listing.title) || "Untitled role";
  const company = sanitizeUntrustedText(listing.company);
  const subject = company ? `${title} at ${company}` : title;
  const place = sanitizeUntrustedText(listing.location);
  const mode = workModeLabel(listing.remote);
  const when = listing.posted_at ?? listing.first_seen_at;
  const age = ageLabel(when, nowMs);

  const select = (event: MouseEvent): void => {
    // A modified click opens the link in a new tab, as links do.
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
    event.preventDefault();
    onSelect(listing.id);
  };

  const openPosting = (): void => {
    const tab = openPendingTab();
    actions.open.mutate(undefined, {
      onSuccess: (answer) => {
        tab.navigate(answer.url);
      },
      onError: () => tab.close(),
    });
  };

  return (
    <article
      className={classes.resultCard}
      aria-labelledby={titleId}
      data-selected={selected || undefined}
      data-testid="result-card"
      data-listing-id={listing.id}
      data-new={isNew || undefined}
      onClick={(event) => {
        // Clicks on the menu or a link inside it are theirs.
        if ((event.target as HTMLElement).closest("a, button, [role='menu']")) return;
        onSelect(listing.id);
      }}
    >
      <CompanyLogo name={company || null} domain={listing.company_domain} size={40} />
      <div className={classes.resultText}>
        <h3 className={classes.resultTitle} id={titleId}>
          <Link
            href={href}
            onClick={select}
            className={classes.resultLink}
            aria-current={selected ? "true" : undefined}
            data-split-key={String(listing.id)}
          >
            <UntrustedText as="span" text={title} preserveLineBreaks={false} />
          </Link>
          {isNew ? (
            <span className={classes.newBadge} data-testid="new-badge">
              {" "}
              New
            </span>
          ) : null}
        </h3>
        <p className={classes.resultCompany}>
          {company ? (
            <UntrustedText as="span" text={company} preserveLineBreaks={false} />
          ) : (
            <span className={classes.missing}>Employer not provided</span>
          )}
        </p>
        {place || mode ? (
          <p className={classes.resultMeta}>
            <Icon icon={IconMapPin} size={16} />
            <span>
              {place ? <UntrustedText as="span" text={place} preserveLineBreaks={false} /> : null}
              {place && mode ? " · " : null}
              {mode}
            </span>
          </p>
        ) : null}
        <p className={classes.resultMeta}>
          <Icon icon={IconRss} size={16} />
          <span>
            {resultSourceLabel(listing)}
            {age ? (
              <>
                {" · "}
                <time dateTime={when} title={formatDate(when) ?? undefined}>
                  {age}
                </time>
              </>
            ) : null}
          </span>
        </p>
      </div>

      <Menu position="bottom-end" withinPortal shadow="md" width={240}>
        <Menu.Target>
          <ActionIcon
            variant="subtle"
            color="gray"
            size="md"
            className={classes.resultMenu}
            aria-label={`More actions: ${subject}`}
          >
            <Icon icon={IconDots} size={20} />
          </ActionIcon>
        </Menu.Target>
        <Menu.Dropdown>
          {state.canOpenOriginal ? (
            <Menu.Item
              leftSection={<Icon icon={IconExternalLink} size={16} />}
              onClick={openPosting}
            >
              Open posting (new tab)
            </Menu.Item>
          ) : null}
          <Menu.Item
            leftSection={<Icon icon={IconEyeOff} size={16} />}
            onClick={() => setConfirmHide(true)}
          >
            Hide from results
          </Menu.Item>
          {listing.group_size > 1 ? (
            <Menu.Item
              leftSection={<Icon icon={IconUnlink} size={16} />}
              onClick={() => actions.ungroup.mutate(listing.id)}
            >
              Not the same role: ungroup
            </Menu.Item>
          ) : null}
        </Menu.Dropdown>
      </Menu>

      {actions.open.error || actions.ungroup.error ? (
        <div className={classes.resultError}>
          <ErrorAlert error={actions.open.error} title="Couldn't open the posting" />
          <ErrorAlert error={actions.ungroup.error} title="Couldn't ungroup the listing" />
        </div>
      ) : null}

      <ConfirmDialog
        opened={confirmHide}
        onClose={() => {
          setConfirmHide(false);
          actions.remove.reset();
        }}
        onConfirm={() =>
          actions.remove.mutate(undefined, {
            onSuccess: () => {
              setConfirmHide(false);
              onHidden?.(listing.id);
            },
          })
        }
        title="Hide this role?"
        confirmLabel="Hide role"
        loading={actions.remove.isPending}
        error={actions.remove.error}
      >
        <p>
          <strong>{subject}</strong> is removed from your results and discovered roles.
          {state.onBoard ? " Its card stays on your board." : ""} A later search or alert import can
          find it again.
        </p>
      </ConfirmDialog>
    </article>
  );
}

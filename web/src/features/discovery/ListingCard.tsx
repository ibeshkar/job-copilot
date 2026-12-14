// What: one role as a card — in the search results and in the saved/imported listings.
// Why: the card must be honest about three things:
//      1. where the role came from (live search / imported alert / manual entry, live or
//         fixture data, which provider) and what the source did not say ("Not provided");
//      2. that every link is opened by the user's own click, never by the app — a link the
//         server could not validate is explained, not rendered;
//      3. that opening the application link is NOT applying. Only "I submitted my application"
//         (behind a confirmation) moves the board card to Applied.
//      Text from the source (title, employer, description) is rendered as plain text.
// Used by: SearchView.tsx, SavedListingsView.tsx.

"use client";

import { Badge, Button, Loader, Title } from "@mantine/core";
import {
  IconCheck,
  IconExternalLink,
  IconFileSearch,
  IconMail,
  IconPencil,
  IconPin,
  IconSearch,
  IconSend,
  IconTrash,
} from "@tabler/icons-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useId, useState, type ReactNode } from "react";

import {
  CompanyLogo,
  ConfirmDialog,
  ErrorAlert,
  ExternalLink,
  LinkButton,
  NEW_TAB_LABEL,
  StatusBadge,
  UntrustedText,
} from "@/components";
import badgeClasses from "@/components/StatusBadge.module.css";
import { sanitizeUntrustedText } from "@/lib/untrusted";
import { boardStageStyles } from "@/theme/status";

import { useListingActions, useListingDetail } from "./api";
import { cvReviewHref, deriveCardState } from "./cardState";
import classes from "./discovery.module.css";
import {
  formatDate,
  formatDateTime,
  isNotProvided,
  languageLabel,
  linkProblem,
  NOT_PROVIDED,
  seniorityLabel,
  SOURCE_KIND_LABELS,
  workModeLabel,
} from "./labels";
import { openPendingTab } from "./openLink";
import type { Listing, SourceKind } from "./types";

const KIND_ICONS: Record<SourceKind, ReactNode> = {
  live_search: <IconSearch size={12} aria-hidden="true" />,
  imported_alert: <IconMail size={12} aria-hidden="true" />,
  manual_entry: <IconPencil size={12} aria-hidden="true" />,
};

/** "Live search" / "Imported alert" / "Manual entry": where a result came from. */
export function SourceKindBadge({ kind }: { kind: SourceKind }) {
  const { label, description } = SOURCE_KIND_LABELS[kind];
  return (
    <Badge
      className={badgeClasses.badge}
      leftSection={KIND_ICONS[kind]}
      title={description}
      data-kind="source"
      data-value={kind}
      data-tone="neutral"
    >
      {label}
    </Badge>
  );
}

function Missing({ children = NOT_PROVIDED }: { children?: ReactNode }) {
  return (
    <span className={classes.missing} data-missing="true">
      {children}
    </span>
  );
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div>
      <dt>{term}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function DateValue({ iso, withTime = false }: { iso: string | null; withTime?: boolean }) {
  const text = withTime ? formatDateTime(iso) : formatDate(iso);
  if (!iso || !text) return <Missing />;
  return <time dateTime={iso}>{text}</time>;
}

/** What the last action did, said in the card (and announced to screen readers). */
type Feedback =
  | { kind: "opened"; url: string; host: string | null; note: string; inNewTab: boolean }
  | {
      kind: "apply";
      url: string;
      host: string | null;
      note: string;
      inNewTab: boolean;
      isPostingPage: boolean;
    }
  | { kind: "saved"; created: boolean; hasPostingText: boolean }
  | { kind: "applied"; moved: boolean; reason: string }
  | { kind: "split"; providerName: string };

export interface ListingCardProps {
  listing: Listing;
  /** Search results only: why it matched and which filtered details it does not state. */
  match?: { matched: string[]; unknown: string[] };
  /** Offer "Remove listing" (the saved/imported view). */
  allowDelete?: boolean;
  onDeleted?: () => void;
  headingLevel?: 2 | 3 | 4;
}

export function ListingCard({
  listing,
  match,
  allowDelete = false,
  onDeleted,
  headingLevel = 3,
}: ListingCardProps) {
  const router = useRouter();
  const titleId = useId();
  const descriptionId = useId();
  const actions = useListingActions(listing.id);
  const state = deriveCardState(listing);

  const [expanded, setExpanded] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [confirming, setConfirming] = useState<"applied" | "delete" | null>(null);
  const detail = useListingDetail(listing.id, expanded && listing.has_description);

  const title = sanitizeUntrustedText(listing.title) || "Untitled role";
  const company = sanitizeUntrustedText(listing.company);
  // Every button names its role, so a list of buttons makes sense out of context.
  const subject = company ? `${title} at ${company}` : title;
  const named = (action: string): string => `${action}: ${subject}`;

  const workMode = workModeLabel(listing.remote);
  const seniority = seniorityLabel(listing.seniority);
  const language = languageLabel(listing.language);
  const problem = linkProblem(listing.link_status);
  const busy =
    actions.open.isPending ||
    actions.applyLink.isPending ||
    actions.save.isPending ||
    actions.confirmApplied.isPending;

  const openOriginal = (): void => {
    const tab = openPendingTab();
    actions.open.mutate(undefined, {
      onSuccess: (answer) =>
        setFeedback({
          kind: "opened",
          url: answer.url,
          host: answer.host,
          note: answer.note,
          inNewTab: tab.navigate(answer.url),
        }),
      onError: () => {
        tab.close();
        setFeedback(null);
      },
    });
  };

  // Opens the link the server hands out. It records the click and nothing else: the board
  // card stays where it is.
  const openApplyLink = (): void => {
    const tab = openPendingTab();
    actions.applyLink.mutate(undefined, {
      onSuccess: (answer) =>
        setFeedback({
          kind: "apply",
          url: answer.url,
          host: answer.host,
          note: answer.note,
          inNewTab: tab.navigate(answer.url),
          isPostingPage: answer.is_posting_page,
        }),
      onError: () => {
        tab.close();
        setFeedback(null);
      },
    });
  };

  const save = (then?: (jobId: number) => void): void => {
    actions.save.mutate(undefined, {
      onSuccess: (answer) => {
        setFeedback({
          kind: "saved",
          created: answer.created,
          hasPostingText: answer.has_posting_text,
        });
        then?.(answer.job_id);
      },
      onError: () => setFeedback(null),
    });
  };

  const confirmApplied = (): void => {
    actions.confirmApplied.mutate(undefined, {
      onSuccess: (answer) => {
        setConfirming(null);
        setFeedback({ kind: "applied", moved: answer.moved, reason: answer.reason });
      },
    });
  };

  const splitOff = (memberId: number, providerName: string): void => {
    actions.ungroup.mutate(memberId, {
      onSuccess: () => setFeedback({ kind: "split", providerName }),
      onError: () => setFeedback(null),
    });
  };

  const remove = (): void => {
    actions.remove.mutate(undefined, {
      onSuccess: () => {
        setConfirming(null);
        onDeleted?.();
      },
    });
  };

  return (
    <article
      className={classes.card}
      aria-labelledby={titleId}
      data-testid="listing-card"
      data-listing-id={listing.id}
      data-source-kind={listing.source_kind}
      data-board-status={listing.actions.board_status ?? "none"}
    >
      <header className={classes.cardHead}>
        <CompanyLogo name={company || null} domain={listing.company_domain} size={40} />
        <div className={classes.cardHeadText}>
          <Title order={headingLevel} size="h3" id={titleId} className={classes.cardTitle}>
            <UntrustedText as="span" text={title} preserveLineBreaks={false} />
          </Title>
          <p className={classes.cardSub}>
            {company ? (
              <UntrustedText as="span" text={company} preserveLineBreaks={false} />
            ) : (
              <Missing>Employer not provided</Missing>
            )}
            {" · "}
            {listing.location ? (
              <UntrustedText as="span" text={listing.location} preserveLineBreaks={false} />
            ) : (
              <Missing>Location not provided</Missing>
            )}
          </p>
        </div>
      </header>

      <div className={classes.inline}>
        <SourceKindBadge kind={listing.source_kind} />
        <StatusBadge kind="origin" value={listing.data_origin} />
        <span className={classes.muted}>
          from <UntrustedText as="span" text={listing.provider_name} preserveLineBreaks={false} />
        </span>
      </div>

      <dl className={classes.facts}>
        <Fact term="Work mode">{workMode ?? <Missing />}</Fact>
        <Fact term="Seniority">{seniority ?? <Missing />}</Fact>
        <Fact term="Language">
          {language ? (
            <>
              {language}
              {listing.language_source === "detected" ? " (detected from the text)" : null}
            </>
          ) : (
            <Missing />
          )}
        </Fact>
        <Fact term="Posted">
          {isNotProvided(listing, "posted_at") ? (
            <Missing />
          ) : (
            <DateValue iso={listing.posted_at} />
          )}
        </Fact>
        <Fact term="First seen here">
          <DateValue iso={listing.first_seen_at} />
        </Fact>
        <Fact term="Last seen">
          <DateValue iso={listing.last_seen_at} />
        </Fact>
      </dl>

      <div className={classes.description} id={descriptionId}>
        {listing.has_description ? (
          expanded && detail.data ? (
            <UntrustedText
              as="div"
              text={detail.data.description}
              className={classes.descriptionFull}
              lang={listing.language ?? undefined}
            />
          ) : (
            <UntrustedText
              text={listing.description_excerpt}
              lineClamp={expanded ? undefined : 3}
              preserveLineBreaks={false}
              lang={listing.language ?? undefined}
            />
          )
        ) : (
          <p className={classes.muted}>
            <Missing>Description not provided by this source.</Missing>
          </p>
        )}
        {listing.has_description ? (
          <div className={classes.inline}>
            <Button
              variant="subtle"
              size="compact-sm"
              onClick={() => setExpanded((value) => !value)}
              aria-expanded={expanded}
              aria-controls={descriptionId}
              aria-label={named(expanded ? "Show less" : "Show full description")}
            >
              {expanded ? "Show less" : "Show full description"}
            </Button>
            {expanded && detail.isLoading ? (
              <span role="status" className={classes.inline}>
                <Loader size="xs" aria-hidden="true" />
                <span className={classes.muted}>Loading the full text…</span>
              </span>
            ) : null}
          </div>
        ) : null}
        {expanded ? (
          <ErrorAlert
            error={detail.error}
            title="Couldn't load the full description"
            onRetry={() => void detail.refetch()}
            retrying={detail.isFetching}
          />
        ) : null}
      </div>

      {listing.tags.length > 0 ? (
        <p className={classes.muted}>
          Tags from the source:{" "}
          <UntrustedText as="span" text={listing.tags.join(", ")} preserveLineBreaks={false} />
        </p>
      ) : null}

      {match && (match.matched.length > 0 || match.unknown.length > 0) ? (
        <p className={classes.muted} data-testid="match-info">
          {match.matched.length > 0 ? <>Matched: {match.matched.join(", ")}. </> : null}
          {match.unknown.length > 0 ? (
            <>Not stated by this listing: {match.unknown.join(", ")}.</>
          ) : null}
        </p>
      ) : null}

      {listing.coverage_note ? (
        <p className={classes.muted} data-testid="coverage-note">
          Company-specific source: {listing.coverage_note}
        </p>
      ) : null}

      {listing.other_sources.length > 0 ? (
        <div className={classes.group} data-testid="other-sources">
          <p>
            <strong>One role, {listing.group_size} sources.</strong> Also on:
          </p>
          <ul className={classes.plainList}>
            {listing.other_sources.map((member) => (
              <li key={member.listing_id} className={classes.groupItem}>
                <span>
                  <strong>{member.provider_name}</strong> (
                  {SOURCE_KIND_LABELS[member.source_kind].label.toLowerCase()}
                  {member.data_origin === "fixture" ? ", fixture data" : ""}), last seen{" "}
                  <DateValue iso={member.last_seen_at} />
                </span>
                {member.original_url ? (
                  <ExternalLink href={member.original_url}>
                    Posting on {member.provider_name}
                  </ExternalLink>
                ) : (
                  <Missing>no link</Missing>
                )}
                <Button
                  variant="subtle"
                  size="compact-xs"
                  onClick={() => splitOff(member.listing_id, member.provider_name)}
                  loading={
                    actions.ungroup.isPending && actions.ungroup.variables === member.listing_id
                  }
                  disabled={actions.ungroup.isPending}
                  aria-label={`Not the same role: split the ${member.provider_name} listing off ${subject}`}
                >
                  Not the same role
                </Button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {state.onBoard ? (
        <p className={classes.inline} data-testid="board-status">
          <IconPin size={16} aria-hidden="true" />
          <span>On your board</span>
          {state.stage ? (
            <StatusBadge kind="stage" value={state.stage} />
          ) : (
            <span>({listing.actions.board_status})</span>
          )}
          <Link className={classes.link} href="/board" aria-label={named("Open the board to see")}>
            Open the board
          </Link>
        </p>
      ) : null}

      {state.applyStep === "link_opened" ? (
        <p className={classes.notice} data-tone="amber" data-testid="apply-note">
          Application link opened on{" "}
          <DateValue iso={listing.actions.apply_link_opened_at ?? null} withTime /> —{" "}
          <strong>not marked as applied</strong>. Opening a link is not an application. When you
          have sent it, choose “I submitted my application”.
        </p>
      ) : null}
      {state.applyStep === "applied" ? (
        <p className={classes.notice} data-tone="blue" data-testid="apply-note">
          {listing.actions.applied_confirmed_at ? (
            <>
              You confirmed this application on{" "}
              <DateValue iso={listing.actions.applied_confirmed_at} withTime />.
            </>
          ) : (
            <>
              The board card is in “{state.stage ? boardStageStyles[state.stage].label : "Applied"}
              ”.
            </>
          )}
        </p>
      ) : null}

      {!state.canOpenOriginal && problem ? (
        <p className={classes.notice} data-testid="link-problem">
          No link to the posting. {problem}
          {state.canOpenApplyLink ? null : " Search for the role on the source's website instead."}
        </p>
      ) : null}

      <div className={classes.actions}>
        {state.canOpenOriginal ? (
          <Button
            variant="default"
            leftSection={<IconExternalLink size={16} aria-hidden="true" />}
            onClick={openOriginal}
            loading={actions.open.isPending}
            disabled={busy}
            aria-label={`${named("Open original posting")} (${NEW_TAB_LABEL})`}
            title={
              listing.original_host ? `Opens ${listing.original_host} in a new tab` : undefined
            }
          >
            Open original posting
          </Button>
        ) : null}
        {!state.onBoard ? (
          <Button
            variant="default"
            leftSection={<IconPin size={16} aria-hidden="true" />}
            onClick={() => save()}
            loading={actions.save.isPending}
            disabled={busy}
            aria-label={named("Save to board")}
          >
            Save to board
          </Button>
        ) : null}
        {state.jobId !== null ? (
          <LinkButton
            href={cvReviewHref(listing.id, state.jobId)}
            variant="default"
            leftSection={<IconFileSearch size={16} aria-hidden="true" />}
            aria-label={named("Review my CV against it")}
          >
            Review my CV against it
          </LinkButton>
        ) : (
          <Button
            variant="default"
            leftSection={<IconFileSearch size={16} aria-hidden="true" />}
            onClick={() => save((jobId) => router.push(cvReviewHref(listing.id, jobId)))}
            disabled={busy}
            aria-label={named("Review my CV against it (saves it to your board first)")}
            title="The CV review works on a saved role, so this saves it to your board first."
          >
            Review my CV against it
          </Button>
        )}
        {state.canOpenApplyLink ? (
          <Button
            variant="default"
            leftSection={<IconSend size={16} aria-hidden="true" />}
            onClick={openApplyLink}
            loading={actions.applyLink.isPending}
            disabled={busy}
            aria-label={`${named("Open application link")} (${NEW_TAB_LABEL})`}
            title="Opens the link in a new tab. This does not mark the role as applied."
          >
            Open application link
          </Button>
        ) : null}
        {state.canConfirmApplied ? (
          <Button
            variant="default"
            leftSection={<IconCheck size={16} aria-hidden="true" />}
            onClick={() => setConfirming("applied")}
            disabled={busy}
            aria-label={named("I submitted my application")}
          >
            I submitted my application
          </Button>
        ) : null}
        {allowDelete ? (
          <Button
            variant="subtle"
            leftSection={<IconTrash size={16} aria-hidden="true" />}
            onClick={() => setConfirming("delete")}
            aria-label={named("Remove listing")}
          >
            Remove listing
          </Button>
        ) : null}
      </div>
      <div
        className={classes.feedback}
        role="status"
        aria-live="polite"
        data-testid="card-feedback"
      >
        {feedback?.kind === "opened" || feedback?.kind === "apply" ? (
          <>
            <p>
              {feedback.inNewTab
                ? `Opened ${feedback.host ?? "the link"} in a new tab.`
                : "Your browser did not open a new tab. Use this link:"}{" "}
              <ExternalLink href={feedback.url}>
                {feedback.kind === "apply" ? "Application link" : "Original posting"}
              </ExternalLink>
            </p>
            {feedback.kind === "apply" ? (
              <p>
                <strong>Application link opened — not marked as applied.</strong>{" "}
                {feedback.isPostingPage
                  ? "This source has no separate application link, so this is the posting page. "
                  : null}
                {feedback.note}
              </p>
            ) : (
              <p>{feedback.note}</p>
            )}
          </>
        ) : null}
        {feedback?.kind === "saved" ? (
          <p>
            {feedback.created ? "Saved to your board." : "This role was already on your board."}
            {feedback.hasPostingText
              ? null
              : " This source gave no job text: paste the posting's text on the job's page before analysing your fit."}
          </p>
        ) : null}
        {feedback?.kind === "applied" ? (
          <p>{feedback.moved ? "Marked as applied on your board." : feedback.reason}</p>
        ) : null}
        {feedback?.kind === "split" ? (
          <p>
            The {feedback.providerName} listing is now its own card under “Saved and imported”.
            Search again to see it in these results.
          </p>
        ) : null}
      </div>

      <ErrorAlert error={actions.open.error} title="Couldn't open the posting" />
      <ErrorAlert error={actions.applyLink.error} title="Couldn't open the application link" />
      <ErrorAlert
        error={actions.save.error}
        title="Couldn't save this role"
        onRetry={() => save()}
        retrying={actions.save.isPending}
      />
      <ErrorAlert error={actions.ungroup.error} title="Couldn't split the listing off" />

      <p className={classes.attribution}>
        <UntrustedText as="span" text={listing.attribution.text} preserveLineBreaks={false} />
        {listing.attribution.url ? (
          <>
            {" "}
            <ExternalLink href={listing.attribution.url}>{listing.attribution.name}</ExternalLink>
          </>
        ) : null}
        {listing.fetched_at ? (
          <>
            {" · "}Fetched <DateValue iso={listing.fetched_at} withTime />
          </>
        ) : null}
      </p>

      <ConfirmDialog
        opened={confirming === "applied"}
        onClose={() => {
          setConfirming(null);
          actions.confirmApplied.reset();
        }}
        onConfirm={confirmApplied}
        title="Did you submit this application?"
        confirmLabel="Yes, mark as applied"
        cancelLabel="Not yet"
        loading={actions.confirmApplied.isPending}
        error={actions.confirmApplied.error}
      >
        <p>
          Confirm only when your application for <strong>{subject}</strong> has been sent. The card
          moves to “Applied” on your board
          {state.onBoard ? "" : " (the role is saved to the board first)"}. You can undo the move on
          the board.
        </p>
      </ConfirmDialog>
      <ConfirmDialog
        opened={confirming === "delete"}
        onClose={() => {
          setConfirming(null);
          actions.remove.reset();
        }}
        onConfirm={remove}
        title="Remove this listing?"
        confirmLabel="Remove listing"
        danger
        loading={actions.remove.isPending}
        error={actions.remove.error}
      >
        <p>
          <strong>{subject}</strong> is removed from your discovered roles.
          {state.onBoard ? " Its card stays on your board." : ""} A later search or alert import can
          find it again.
        </p>
      </ConfirmDialog>
    </article>
  );
}

// What: one role in full — the detail pane of Find jobs: logo, title, company · place, the
//       known facts as chips, "Apply on company site" and "Save", the Quick skills check,
//       "About the role", and where the listing came from.
// Why: the pane must be honest about three things:
//      1. where the role came from (live search / imported alert / manual entry, live or
//         fixture data, which provider) and what the source did not say ("Not provided");
//         chips show only facts the source gave (never an invented employment type);
//      2. that every link is opened by the user's own click, never by the app — a link the
//         server could not validate is explained, not rendered;
//      3. that opening the application link is NOT applying. Afterwards a non-blocking "Did
//         you apply?" asks; only the user's "Yes" (or "I submitted my application", behind a
//         confirmation) moves the board card to Applied.
//      Text from the source (title, employer, description) is rendered as plain text.
// Used by: ListingsSplit.tsx (search results and the saved/imported listings).

"use client";

import { Button, Loader, Title } from "@mantine/core";
import {
  IconBookmark,
  IconBookmarkFilled,
  IconBriefcase,
  IconCalendar,
  IconCheck,
  IconExternalLink,
  IconLanguage,
  IconMail,
  IconPencil,
  IconSearch,
  IconTrash,
} from "@tabler/icons-react";
import { useRouter } from "next/navigation";
import { useId, useState, type ReactNode } from "react";

import {
  CompanyLogo,
  ConfirmDialog,
  ErrorAlert,
  ExternalLink,
  Icon,
  LinkButton,
  NEW_TAB_LABEL,
  StageChip,
  StatusBadge,
  UntrustedText,
} from "@/components";
import badgeClasses from "@/components/StatusBadge.module.css";
import { randomId } from "@/lib/ids";
import { sanitizeUntrustedText } from "@/lib/untrusted";
import { boardStageStyles } from "@/theme/status";

import { startFitAnalysis, useListingActions, useListingDetail } from "./api";
import { cvTailorHref, deriveCardState } from "./cardState";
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
import results from "./results.module.css";
import { SkillsCheckPanel } from "./SkillsCheckPanel";
import type { Listing, SourceKind } from "./types";

const KIND_ICONS: Record<SourceKind, ReactNode> = {
  live_search: <Icon icon={IconSearch} size={16} />,
  imported_alert: <Icon icon={IconMail} size={16} />,
  manual_entry: <Icon icon={IconPencil} size={16} />,
};

/** "Live search" / "Imported alert" / "Manual entry": where a result came from. */
export function SourceKindBadge({ kind }: { kind: SourceKind }) {
  const { label, description } = SOURCE_KIND_LABELS[kind];
  return (
    <span
      className={badgeClasses.badge}
      title={description}
      data-kind="source"
      data-value={kind}
      data-tone="neutral"
    >
      {KIND_ICONS[kind]}
      {label}
    </span>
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

/** A fact the source gave, as a chip beside the title. */
function FactChip({ icon, children }: { icon: typeof IconBriefcase; children: ReactNode }) {
  return (
    <span className={results.factChip}>
      <Icon icon={icon} size={16} />
      {children}
    </span>
  );
}

/** What the last action did, said in the pane (and announced to screen readers). */
type Feedback =
  | { kind: "opened"; url: string; host: string | null; note: string; inNewTab: boolean }
  | {
      kind: "apply";
      url: string;
      host: string | null;
      note: string;
      inNewTab: boolean;
      isPostingPage: boolean;
      /** "Did you apply?" is still open (answered or dismissed: false). */
      asking: boolean;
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
  headingLevel = 2,
}: ListingCardProps) {
  const router = useRouter();
  const titleId = useId();
  const aboutId = useId();
  const detailsId = useId();
  const actions = useListingActions(listing.id);
  const state = deriveCardState(listing);

  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const [confirming, setConfirming] = useState<"applied" | "delete" | null>(null);
  const [fit, setFit] = useState<{ running: boolean; error: unknown }>({
    running: false,
    error: null,
  });
  const [tailoring, setTailoring] = useState(false);
  const detail = useListingDetail(listing.id, listing.has_description);

  const title = sanitizeUntrustedText(listing.title) || "Untitled role";
  const company = sanitizeUntrustedText(listing.company);
  // Every button names its role, so a list of buttons makes sense out of context.
  const subject = company ? `${title} at ${company}` : title;
  const named = (action: string): string => `${action}: ${subject}`;

  const workMode = workModeLabel(listing.remote);
  const seniority = seniorityLabel(listing.seniority);
  const language = languageLabel(listing.language);
  const posted = isNotProvided(listing, "posted_at") ? null : formatDate(listing.posted_at);
  const problem = linkProblem(listing.link_status);
  const busy =
    actions.open.isPending ||
    actions.applyLink.isPending ||
    actions.save.isPending ||
    actions.confirmApplied.isPending ||
    fit.running ||
    tailoring;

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
  // card stays where it is. Then "Did you apply?" asks, without blocking anything.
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
          asking: deriveCardState(answer.listing).canConfirmApplied,
        }),
      onError: () => {
        tab.close();
        setFeedback(null);
      },
    });
  };

  const save = (then?: (jobId: number) => void, onFail?: () => void): void => {
    actions.save.mutate(undefined, {
      onSuccess: (answer) => {
        setFeedback({
          kind: "saved",
          created: answer.created,
          hasPostingText: answer.has_posting_text,
        });
        then?.(answer.job_id);
      },
      onError: () => {
        setFeedback(null);
        onFail?.();
      },
    });
  };

  /** The saved card's id, saving the role first when it is not on the board yet. */
  const withJob = (then: (jobId: number) => void, onFail: () => void): void => {
    if (state.jobId !== null) then(state.jobId);
    else save(then, onFail);
  };

  const confirmApplied = (): void => {
    actions.confirmApplied.mutate(undefined, {
      onSuccess: (answer) => {
        setConfirming(null);
        setFeedback({ kind: "applied", moved: answer.moved, reason: answer.reason });
      },
    });
  };

  // The existing, evidence-based fit analysis: it starts on the saved card and its progress
  // is shown on the job's page.
  const runFit = (): void => {
    setFit({ running: true, error: null });
    withJob(
      (jobId) => {
        startFitAnalysis(jobId, randomId())
          .then(() => router.push(`/board/${jobId}`))
          .catch((error: unknown) => setFit({ running: false, error }));
      },
      () => setFit({ running: false, error: null }),
    );
  };

  const tailor = (): void => {
    setTailoring(true);
    withJob(
      (jobId) => router.push(cvTailorHref(listing.id, jobId)),
      () => setTailoring(false),
    );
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

  const asking = feedback?.kind === "apply" && feedback.asking && state.canConfirmApplied;

  return (
    <article
      className={results.detailPane}
      aria-labelledby={titleId}
      data-testid="listing-card"
      data-listing-id={listing.id}
      data-source-kind={listing.source_kind}
      data-board-status={listing.actions.board_status ?? "none"}
    >
      <header className={results.detailHead}>
        <CompanyLogo name={company || null} domain={listing.company_domain} size={48} />
        <div className={results.detailHeadText}>
          <Title order={headingLevel} id={titleId} className={results.detailTitle}>
            <UntrustedText as="span" text={title} preserveLineBreaks={false} />
          </Title>
          <p className={results.detailSub}>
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
        {workMode || language || posted ? (
          <ul className={results.factChips} aria-label="Facts from the source">
            {workMode ? (
              <li>
                <FactChip icon={IconBriefcase}>{workMode}</FactChip>
              </li>
            ) : null}
            {language ? (
              <li>
                <FactChip icon={IconLanguage}>{language}</FactChip>
              </li>
            ) : null}
            {posted ? (
              <li>
                <FactChip icon={IconCalendar}>Posted {posted}</FactChip>
              </li>
            ) : null}
          </ul>
        ) : null}
      </header>

      <div className={results.detailActions}>
        {state.canOpenApplyLink ? (
          <Button
            rightSection={<Icon icon={IconExternalLink} size={20} />}
            onClick={openApplyLink}
            loading={actions.applyLink.isPending}
            disabled={busy}
            aria-label={`${named("Apply on company site")} (${NEW_TAB_LABEL})`}
            title="Opens the application link in a new tab. This does not mark the role as applied."
          >
            Apply on company site
          </Button>
        ) : null}
        {state.onBoard && state.jobId !== null ? (
          <LinkButton
            href={`/board/${state.jobId}`}
            variant="default"
            leftSection={<Icon icon={IconBookmarkFilled} size={20} />}
            aria-label={named("Saved, open it on your board")}
          >
            Saved
          </LinkButton>
        ) : !state.onBoard ? (
          <Button
            variant="default"
            leftSection={<Icon icon={IconBookmark} size={20} />}
            onClick={() => save()}
            loading={actions.save.isPending}
            disabled={busy}
            aria-label={named("Save to board")}
          >
            Save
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

      {asking ? (
        <div className={results.askApplied} data-testid="did-you-apply">
          <p>
            <strong>Did you apply?</strong> Tell us once your application is sent, and the card
            moves to Applied on your board.
          </p>
          <div className={results.askActions}>
            <Button
              size="compact-md"
              leftSection={<Icon icon={IconCheck} size={16} />}
              onClick={confirmApplied}
              loading={actions.confirmApplied.isPending}
              aria-label={named("Yes, I applied")}
            >
              Yes, I applied
            </Button>
            <Button
              size="compact-md"
              variant="default"
              onClick={() =>
                setFeedback((current) =>
                  current?.kind === "apply" ? { ...current, asking: false } : current,
                )
              }
            >
              Not yet
            </Button>
          </div>
          <ErrorAlert error={actions.confirmApplied.error} title="Couldn't mark it as applied" />
        </div>
      ) : null}

      {state.applyStep === "link_opened" && !asking ? (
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

      <ErrorAlert error={actions.open.error} title="Couldn't open the posting" />
      <ErrorAlert error={actions.applyLink.error} title="Couldn't open the application link" />
      <ErrorAlert
        error={actions.save.error}
        title="Couldn't save this role"
        onRetry={() => save()}
        retrying={actions.save.isPending}
      />
      <ErrorAlert error={fit.error} title="Couldn't start the fit analysis" />
      <ErrorAlert error={actions.ungroup.error} title="Couldn't split the listing off" />

      <SkillsCheckPanel
        listingId={listing.id}
        onRunFit={runFit}
        runningFit={fit.running}
        onTailor={tailor}
        tailoring={tailoring}
        busy={busy}
      />

      <section aria-labelledby={aboutId} className={results.about}>
        <h3 className={results.sectionTitle} id={aboutId}>
          About the role
        </h3>
        {listing.has_description ? (
          detail.data ? (
            <UntrustedText
              as="div"
              text={detail.data.description}
              className={results.description}
              lang={listing.language ?? undefined}
            />
          ) : (
            <>
              <UntrustedText
                text={listing.description_excerpt}
                className={results.description}
                preserveLineBreaks={false}
                lang={listing.language ?? undefined}
              />
              {detail.isLoading ? (
                <span role="status" className={classes.inline}>
                  <Loader size="xs" aria-hidden="true" />
                  <span className={classes.muted}>Loading the full text…</span>
                </span>
              ) : null}
            </>
          )
        ) : (
          <p className={classes.muted}>
            <Missing>Description not provided by this source.</Missing>
          </p>
        )}
        <ErrorAlert
          error={detail.error}
          title="Couldn't load the full description"
          onRetry={() => void detail.refetch()}
          retrying={detail.isFetching}
        />
      </section>

      <section aria-labelledby={detailsId} className={results.sourceDetails}>
        <h3 className={results.sectionTitle} id={detailsId}>
          Where this listing comes from
        </h3>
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
            <span>On your board</span>
            {state.stage ? (
              <StageChip stage={state.stage} />
            ) : (
              <span>({listing.actions.board_status})</span>
            )}
          </p>
        ) : null}

        {!state.canOpenOriginal && problem ? (
          <p className={classes.notice} data-testid="link-problem">
            No link to the posting. {problem}
            {state.canOpenApplyLink
              ? null
              : " Search for the role on the source's website instead."}
          </p>
        ) : null}

        <div className={classes.actions}>
          {state.canOpenOriginal ? (
            <Button
              variant="default"
              leftSection={<Icon icon={IconExternalLink} size={20} />}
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
          {state.canConfirmApplied ? (
            <Button
              variant="default"
              leftSection={<Icon icon={IconCheck} size={20} />}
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
              leftSection={<Icon icon={IconTrash} size={20} />}
              onClick={() => setConfirming("delete")}
              aria-label={named("Remove listing")}
            >
              Remove listing
            </Button>
          ) : null}
        </div>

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
      </section>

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

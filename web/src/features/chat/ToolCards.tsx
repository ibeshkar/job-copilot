// What: the cards an answer shows for what its tools computed: the salary estimate (range,
//       its basis, how many figures from how many sources, when; the sources folded away) and
//       the company research (logo, "Company · City", short facts with their source links).
// Why: the numbers on screen must be the tool's own, with their source in view, not the
//      model's retelling (RULES: every factual claim shows its source). With too little data
//      the salary card says so and shows no range: the tool does not guess, so neither does
//      the page. Titles and snippets come from the web: they are shown as text, and links go
//      through <ExternalLink> (http(s) only, new tab).
// Used by: MessageList.

import { IconInfoCircle } from "@tabler/icons-react";

import { CompanyLogo, ExternalLink, Icon, UntrustedText } from "@/components";
import { sanitizeUntrustedText } from "@/lib/untrusted";

import type { CompanyCard as CompanyCardData, SalaryCard as SalaryCardData, ToolUse } from "./api";
import classes from "./chat.module.css";

type Card = SalaryCardData | CompanyCardData;

/** The cards of an answer's tools, the newest per subject (a tool asked twice shows once). */
export function answerCards(tools: ToolUse[]): Card[] {
  const byKey = new Map<string, Card>();
  for (const tool of tools) {
    const card = tool.card;
    if (!card) continue;
    const key = card.kind === "salary" ? `salary-${card.job_id}` : `company-${card.name}`;
    byKey.delete(key);
    byKey.set(key, card);
  }
  return [...byKey.values()];
}

export function formatMoney(amount: number, currency: string): string {
  try {
    return new Intl.NumberFormat("en-GB", {
      style: "currency",
      currency,
      maximumFractionDigits: 0,
    }).format(amount);
  } catch {
    return `${amount.toLocaleString("en-GB")} ${currency}`;
  }
}

function shortDate(value: string): string {
  const date = new Date(value.length === 10 ? `${value}T12:00:00Z` : value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
}

function plural(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

function title(parts: (string | null | undefined)[]): string {
  return parts
    .map((part) => sanitizeUntrustedText(part, { maxChars: 80 }).trim())
    .filter(Boolean)
    .join(" · ");
}

/** "Annual gross salary, EUR · based on 7 figures from 4 sources · updated 12 Dec". */
export function salaryBasis(card: SalaryCardData): string {
  const kind =
    card.pay_basis === "base" ? "base salary" : card.pay_basis === "total" ? "total pay" : "salary";
  const what = `Annual ${card.gross ? "gross " : ""}${kind}, ${card.currency}`;
  const sources =
    (card.source_count ?? 0) > 0
      ? ` from ${plural(card.source_count ?? 0, "source", "sources")}`
      : "";
  const posting = card.from_posting ? " (one is the posting's own)" : "";
  return [
    what,
    `based on ${plural(card.figures, "figure", "figures")}${sources}${posting}`,
    `updated ${shortDate(card.updated_at)}`,
  ].join(" · ");
}

function Sources({ card }: { card: SalaryCardData }) {
  const sources = card.sources ?? [];
  if (sources.length === 0) return null;
  return (
    <details className={classes.cardSources}>
      <summary>Sources ({sources.length})</summary>
      <ul>
        {sources.map((source) => (
          <li key={source.url}>
            <ExternalLink href={source.url}>
              {sanitizeUntrustedText(source.title, { maxChars: 120 }) || "Source"}
            </ExternalLink>
            <span className={classes.cardMuted}> · read {shortDate(source.retrieved)}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

export function SalaryCardView({ card }: { card: SalaryCardData }) {
  const heading = title([card.role, card.location]) || "Salary estimate";
  const enough = card.enough_data && typeof card.low === "number" && typeof card.high === "number";
  return (
    <section
      className={classes.salaryCard}
      aria-label={`Salary estimate: ${heading}`}
      data-testid="salary-card"
      data-enough={enough ? "true" : "false"}
    >
      <p className={classes.cardTitle}>{heading}</p>
      {enough ? (
        <>
          <p className={classes.salaryRange} data-testid="salary-range">
            {formatMoney(card.low as number, card.currency)} –{" "}
            {formatMoney(card.high as number, card.currency)}
          </p>
          <p className={classes.cardMuted} data-testid="salary-basis">
            {salaryBasis(card)}
          </p>
        </>
      ) : (
        <div className={classes.salaryMissing} data-testid="salary-not-enough">
          <Icon icon={IconInfoCircle} size={20} />
          <div>
            <p className={classes.salaryMissingTitle}>Not enough salary data</p>
            <p className={classes.cardMuted}>
              {card.figures === 0
                ? "No usable salary figure was found"
                : `Only ${plural(card.figures, "usable figure was", "usable figures were")} found`}
              , so no range is shown. The recruiter or the Entgeltatlas can give the band.
            </p>
          </div>
        </div>
      )}
      <Sources card={card} />
    </section>
  );
}

export function CompanyCardView({ card }: { card: CompanyCardData }) {
  const heading = title([card.name, card.location]);
  const facts = card.facts ?? [];
  return (
    <section
      className={classes.companyCard}
      aria-label={`Company: ${heading}`}
      data-testid="company-card"
    >
      <div className={classes.companyHead}>
        <CompanyLogo name={card.name} domain={card.domain} size={32} />
        <p className={classes.companyTitle}>{heading}</p>
      </div>
      {facts.length > 0 ? (
        <ul className={classes.factList}>
          {facts.slice(0, 4).map((fact) => (
            <li key={fact.url}>
              <UntrustedText text={fact.text} as="span" preserveLineBreaks={false} />{" "}
              <span className={classes.factSource}>
                <ExternalLink href={fact.url}>
                  {sanitizeUntrustedText(fact.title, { maxChars: 80 }) || "Source"}
                </ExternalLink>
                {fact.published ? ` · ${shortDate(fact.published)}` : null}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className={classes.cardMuted}>The search found nothing to quote.</p>
      )}
    </section>
  );
}

export function ToolCards({ tools }: { tools: ToolUse[] }) {
  const cards = answerCards(tools);
  if (cards.length === 0) return null;
  return (
    <div className={classes.cards}>
      {cards.map((card) =>
        card.kind === "salary" ? (
          <SalaryCardView key={`salary-${card.job_id}`} card={card} />
        ) : (
          <CompanyCardView key={`company-${card.name}`} card={card} />
        ),
      )}
    </div>
  );
}

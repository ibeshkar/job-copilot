// What: the practice card of each guided tutorial: the app's real components (the search bar,
//       a board card with its "…" menu, a suggested fix side by side, a stage change, the chat
//       composer, the company and salary cards) fed with sample data held in this component.
//       "Get new jobs every day" uses plain buttons and a switch: the real daily controls talk
//       to the server, which practice must never do.
// Why: trying the real control teaches more than a picture of it, and nothing here can change
//      the user's data: every component used here only reports clicks to its parent, and the
//      parent changes local state. No API call is made (e2e/help.spec.ts checks that no write
//      request leaves the page). The control to use is ringed; the instruction and its result
//      are read out by the live region in TutorialPlayer.tsx (`onDone`).
// Used by: TutorialPlayer.tsx.

"use client";

import { Button, Select, Switch } from "@mantine/core";
import {
  IconBookmark,
  IconBookmarkFilled,
  IconDeviceFloppy,
  IconDownload,
  IconMapPin,
  IconSparkles,
} from "@tabler/icons-react";
import { useState, type ReactNode } from "react";

import { CompanyLogo, Icon, SideBySideDiff, StageDot, type DiffDecision } from "@/components";
import type { JobCard } from "@/features/board/api";
import { JobCardItem } from "@/features/board/JobCardItem";
import { RubricEntry } from "@/features/ats/Rubric";
import type { AtsRubricCheck } from "@/features/ats/types";
import { Composer } from "@/features/chat/Composer";
import type { CompanyCard, SalaryCard } from "@/features/chat/api";
import { CompanyCardView, SalaryCardView } from "@/features/chat/ToolCards";
import { EMPTY_FORM, type SearchFormValues } from "@/features/discovery/criteria";
import { SearchBar } from "@/features/discovery/SearchBar";
import { groupSignals } from "@/features/gmail/inbox";
import { StageChange } from "@/features/gmail/StageChange";
import type { BoardStage } from "@/theme";

import classes from "./help.module.css";
import type { TutorialId } from "./tutorials";

export interface PracticeProps {
  step: number;
  /** The practice action of `step` was done. */
  onDone: (step: number) => void;
}

/** Rings the control to use now. */
function Target({ active, children }: { active: boolean; children: ReactNode }) {
  return (
    <div
      className={classes.target}
      data-active={active || undefined}
      data-testid={active ? "practice-target" : undefined}
    >
      {children}
    </div>
  );
}

// ---------------------------------------------------------------- sample data

const SAMPLE_CARD: JobCard = {
  id: -1,
  title: "Senior Android Engineer",
  company: "Nordlicht Robotics",
  company_known: true,
  status: "saved",
  stage: "not_started",
  waiting_for_you: false,
  fit_score: null,
  fit_band: null,
  review_action: null,
  next_action: null,
  next_action_date: null,
  next_action_at: null,
  notes: "",
  salary: null,
  location: "Berlin",
  work_mode: "hybrid",
  company_domain: null,
  url: null,
  listing_id: null,
  cv_revision_id: null,
  status_source: "manual",
  status_changed_at: null,
  applied_at: null,
  created_at: null,
  updated_at: null,
};

function withStatus(card: JobCard, status: BoardStage, source = "manual"): JobCard {
  return { ...card, status, status_source: source };
}

function Column({ stage, children }: { stage: BoardStage; children: ReactNode }) {
  return (
    <div className={classes.practiceColumn} data-testid={`practice-column-${stage}`}>
      <StageDot stage={stage} size="sm" count={1} />
      {children}
    </div>
  );
}

// ---------------------------------------------------------------- Save your first job

function SaveJobPractice({ step, onDone }: PracticeProps) {
  const [values, setValues] = useState<SearchFormValues>(EMPTY_FORM);
  const [searched, setSearched] = useState(false);
  const [saved, setSaved] = useState(false);
  const showResult = searched || step > 0;

  if (step === 2) {
    return (
      <Column stage="saved">
        <Target active>
          <JobCardItem
            card={SAMPLE_CARD}
            practice
            onMove={() => undefined}
            onDetails={() => onDone(2)}
          />
        </Target>
      </Column>
    );
  }
  return (
    <div className={classes.practiceStack}>
      {step === 0 ? (
        <Target active={!searched}>
          <SearchBar
            values={values}
            errors={{}}
            onChange={setValues}
            onSubmit={() => {
              setSearched(true);
              onDone(0);
            }}
            onFiltersClosed={() => undefined}
            onUseExample={() =>
              setValues({ ...EMPTY_FORM, role: "Android Engineer", locations: "Berlin" })
            }
            onClear={() => setValues(EMPTY_FORM)}
            sources={[]}
            hiddenSources={[]}
            onHiddenSourcesChange={() => undefined}
          />
        </Target>
      ) : null}
      {showResult ? (
        <article className={classes.practiceListing} aria-label="Sample role">
          <CompanyLogo name={SAMPLE_CARD.company} domain={null} size={48} />
          <div className={classes.practiceListingText}>
            <h4 className={classes.practiceListingTitle}>{SAMPLE_CARD.title}</h4>
            <p className={classes.practiceMeta}>
              <Icon icon={IconMapPin} size={16} />
              {SAMPLE_CARD.company} · Berlin · Hybrid
            </p>
          </div>
          <Target active={step === 1 && !saved}>
            <Button
              variant="default"
              leftSection={<Icon icon={saved ? IconBookmarkFilled : IconBookmark} size={20} />}
              aria-pressed={saved}
              onClick={() => {
                if (step !== 1) return;
                setSaved(true);
                onDone(1);
              }}
            >
              {saved ? "Saved" : "Save"}
            </Button>
          </Target>
        </article>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------- Review your CV

const FINDINGS: AtsRubricCheck[] = [
  {
    id: "practice-skills",
    kind: "tailoring",
    title: "Skills the posting asks for",
    measures: "Which skills named in the job posting also appear in your CV, written the same way.",
    impact: "A recruiter's search for “Kotlin” does not find “Android development”.",
    fix: "Name the skill where you used it, in the posting's words, if you have it.",
    note: "A match only means the words appear; it says nothing about how well you know the skill.",
    sources: [],
  },
  {
    id: "practice-title",
    kind: "tailoring",
    title: "The job title",
    measures: "Whether your CV names the role you are applying for, or a close variant.",
    impact: "Searches often start with the job title.",
    fix: "Use the title in your summary if it describes you honestly.",
    note: "",
    sources: [],
  },
];

function ReviewCvPractice({ step, onDone }: PracticeProps) {
  const [open, setOpen] = useState<string | null>(null);
  const [decision, setDecision] = useState<DiffDecision | null>(null);
  const [exported, setExported] = useState(false);

  if (step === 0) {
    return (
      <ul className={classes.practiceFindings} aria-label="Sample findings">
        {FINDINGS.map((finding, index) => (
          <li key={finding.id}>
            <Target active={open === null && index === 0}>
              <details
                className={classes.practiceFinding}
                open={open === finding.id}
                onToggle={(event) => {
                  if (event.currentTarget.open) {
                    setOpen(finding.id);
                    onDone(0);
                  } else if (open === finding.id) {
                    setOpen(null);
                  }
                }}
              >
                <summary>{finding.title}</summary>
                <RubricEntry check={finding} />
              </details>
            </Target>
          </li>
        ))}
      </ul>
    );
  }
  if (step === 1) {
    return (
      <Target active={decision === null}>
        <SideBySideDiff
          subject="Experience, first line"
          original="Responsible for app development in a team of four."
          proposed="Developed Android apps in Kotlin in a team of four."
          decision={decision}
          onAccept={() => {
            setDecision("accepted");
            onDone(1);
          }}
          onReject={() => setDecision("rejected")}
        />
      </Target>
    );
  }
  return (
    <div className={classes.practiceRow}>
      <p className={classes.practiceMeta}>
        {decision === "rejected"
          ? "Version 1 · your original wording"
          : "Version 2 · 1 fix accepted"}
      </p>
      <Target active={!exported}>
        <Button
          leftSection={<Icon icon={IconDownload} size={20} />}
          onClick={() => {
            setExported(true);
            onDone(2);
          }}
        >
          {exported ? "Exported (practice)" : "Export as Word"}
        </Button>
      </Target>
    </div>
  );
}

// ---------------------------------------------------------------- Track an application

function TrackPractice({ step, onDone }: PracticeProps) {
  const [moved, setMoved] = useState<BoardStage | null>(null);
  const [undone, setUndone] = useState(false);
  const [action, setAction] = useState("");
  const [planned, setPlanned] = useState<string | null>(null);

  // A skipped step still leaves the card where that step would have.
  const target = moved ?? "applied";
  const status: BoardStage = step === 0 ? (moved ?? "saved") : undone ? "saved" : target;
  const tomorrow = new Date();
  tomorrow.setDate(tomorrow.getDate() + 1);
  const card: JobCard = {
    ...withStatus(SAMPLE_CARD, status),
    next_action: planned,
    next_action_date: planned ? tomorrow.toISOString().slice(0, 10) : null,
  };

  return (
    <div className={classes.practiceStack}>
      {step === 1 ? (
        <div className={classes.practiceNotice} role="group" aria-label="Move notice">
          <span>
            {undone
              ? "Move undone."
              : `Moved ${SAMPLE_CARD.title} to ${target === "applied" ? "Applied" : target}.`}
          </span>
          {!undone ? (
            <Target active>
              <Button
                size="xs"
                variant="default"
                onClick={() => {
                  setUndone(true);
                  onDone(1);
                }}
              >
                Undo
              </Button>
            </Target>
          ) : null}
        </div>
      ) : null}
      <Column stage={status}>
        <Target active={step === 0 && moved === null}>
          <JobCardItem
            card={card}
            practice
            onMove={(_card, to) => {
              if (step !== 0) return;
              setMoved(to);
              if (to === "applied") onDone(0);
            }}
            onDetails={() => undefined}
          />
        </Target>
      </Column>
      {step === 2 ? (
        <form
          className={classes.practiceRow}
          aria-label="Next action"
          onSubmit={(event) => {
            event.preventDefault();
            if (!action.trim()) return;
            setPlanned(action.trim());
            onDone(2);
          }}
        >
          <label className={classes.practiceField}>
            <span>Next action</span>
            <input
              className={classes.practiceInput}
              value={action}
              placeholder="e.g. Follow up with the recruiter"
              onChange={(event) => setAction(event.currentTarget.value)}
            />
          </label>
          <Target active={!planned}>
            <Button type="submit">Save next action</Button>
          </Target>
        </form>
      ) : null}
    </div>
  );
}

// ---------------------------------------------------------------- Connect Gmail

const DETECTED = groupSignals([
  "subject: einladung … vorstellungsgespräch",
  "body: invite you to … interview",
]);

function GmailPractice({ step, onDone }: PracticeProps) {
  const [label, setLabel] = useState<string | null>(null);
  const [accepted, setAccepted] = useState(false);
  const [undone, setUndone] = useState(false);
  const moved = step === 2 ? !undone : accepted;
  const card = withStatus(SAMPLE_CARD, moved ? "interview" : "applied", moved ? "gmail" : "manual");

  if (step === 0) {
    return (
      <Target active={label === null}>
        <Select
          label="Gmail label the app may read"
          description="Messages without this label are never read."
          placeholder="Choose a label"
          data={["Job applications", "Recruiters", "Receipts"]}
          value={label}
          onChange={(value) => {
            setLabel(value);
            if (value) onDone(0);
          }}
          comboboxProps={{ withinPortal: false }}
        />
      </Target>
    );
  }
  return (
    <div className={classes.practiceStack}>
      <div className={classes.practiceEmail}>
        <p className={classes.practiceListingTitle}>{SAMPLE_CARD.company}</p>
        <p className={classes.practiceMeta}>Interview invitation · {SAMPLE_CARD.title}</p>
        <ul className={classes.practiceDetected} aria-label="What was detected">
          {DETECTED.map((group) => (
            <li key={group.label}>
              {group.label}: {group.phrases.map((phrase) => `“${phrase}”`).join(", ")}
            </li>
          ))}
        </ul>
        <StageChange from="applied" to="interview" undone={step === 2 && undone} />
        <div className={classes.practiceRow}>
          {step === 1 ? (
            <Target active={!accepted}>
              <Button
                size="sm"
                disabled={accepted}
                onClick={() => {
                  setAccepted(true);
                  onDone(1);
                }}
              >
                {accepted ? "Move accepted" : "Accept the move"}
              </Button>
            </Target>
          ) : (
            <Target active={!undone}>
              <Button
                size="sm"
                variant="default"
                disabled={undone}
                onClick={() => {
                  setUndone(true);
                  onDone(2);
                }}
              >
                {undone ? "Undone" : "Undo"}
              </Button>
            </Target>
          )}
        </div>
      </div>
      <Column stage={card.status as BoardStage}>
        <JobCardItem card={card} practice onMove={() => undefined} onDetails={() => undefined} />
      </Column>
    </div>
  );
}

// ---------------------------------------------------------------- Research a company

const COMPANY: CompanyCard = {
  kind: "company",
  name: "Nordlicht Robotics",
  location: "Berlin",
  domain: null,
  job_id: null,
  facts: [
    {
      text: "Builds warehouse robots and the Android apps that steer them; about 400 employees.",
      title: "About us – Nordlicht Robotics (sample)",
      url: "https://example.org/nordlicht/about",
      published: "2026-10-02",
    },
    {
      text: "Opened a second engineering office in Leipzig this year.",
      title: "Press release (sample)",
      url: "https://example.org/nordlicht/press",
      published: "2026-06-18",
    },
  ],
};

const SALARY: SalaryCard = {
  kind: "salary",
  role: "Senior Android Engineer",
  company: "Nordlicht Robotics",
  location: "Berlin",
  job_id: -1,
  currency: "EUR",
  period: "yearly",
  gross: true,
  pay_basis: "base",
  low: 72_000,
  high: 88_000,
  typical: 80_000,
  enough_data: true,
  figures: 6,
  source_count: 3,
  from_posting: false,
  confidence: "medium",
  seniority: "senior",
  posting_salary: null,
  sources: [],
  updated_at: "2026-12-01T10:00:00Z",
};

function ResearchPractice({ step, onDone }: PracticeProps) {
  const [text, setText] = useState("");
  const [sent, setSent] = useState<string | null>(null);

  if (step === 1) return <CompanyCardView card={COMPANY} />;
  if (step === 2) return <SalaryCardView card={SALARY} />;
  return (
    <div className={classes.practiceStack}>
      {sent ? (
        <div className={classes.practiceChat}>
          <p className={classes.practiceQuestion}>{sent}</p>
          <p className={classes.practiceMeta}>
            Practice answer: in the real chat, the company research tool runs and its card appears
            here with sources. Next shows that card.
          </p>
        </div>
      ) : null}
      <Target active={!sent}>
        <Composer
          value={text}
          onChange={setText}
          placeholder="e.g. What does Nordlicht Robotics do?"
          onSend={(message) => {
            setSent(message);
            setText("");
            onDone(0);
          }}
        />
      </Target>
    </div>
  );
}

// ---------------------------------------------------------------- Get new jobs every day

const DAILY_JOBS = [
  { title: "Senior Android Engineer", company: "Nordlicht Robotics", isNew: true },
  { title: "Android Developer (Kotlin)", company: "Hafenblick Mobility", isNew: true },
  { title: "Mobile Engineer", company: "Spreewerk Labs", isNew: false },
] as const;

function DailyJobsPractice({ step, onDone }: PracticeProps) {
  const [saved, setSaved] = useState(false);
  const [daily, setDaily] = useState(false);
  const [newOnly, setNewOnly] = useState(false);

  if (step === 0) {
    return (
      <div className={classes.practiceStack}>
        <p className={classes.practiceMeta}>Android Engineer · Berlin · Kotlin</p>
        <Target active={!saved}>
          <Button
            variant="default"
            leftSection={<Icon icon={IconDeviceFloppy} size={20} />}
            onClick={() => {
              setSaved(true);
              onDone(0);
            }}
          >
            {saved ? "Saved" : "Save search"}
          </Button>
        </Target>
      </div>
    );
  }
  if (step === 1) {
    return (
      <div className={classes.practiceStack}>
        <p className={classes.practiceListingTitle}>Android Engineer · Berlin</p>
        <Target active={!daily}>
          <Switch
            label="Check daily"
            description="At 07:00, Europe/Berlin time"
            checked={daily}
            onChange={(event) => {
              setDaily(event.currentTarget.checked);
              if (event.currentTarget.checked) onDone(1);
            }}
          />
        </Target>
      </div>
    );
  }
  const shown = DAILY_JOBS.filter((job) => !newOnly || job.isNew);
  return (
    <div className={classes.practiceStack}>
      <Target active={!newOnly}>
        <Button
          variant="default"
          aria-pressed={newOnly}
          leftSection={<Icon icon={IconSparkles} size={20} />}
          onClick={() => {
            if (newOnly) return;
            setNewOnly(true);
            onDone(2);
          }}
        >
          New 2
        </Button>
      </Target>
      <ul className={classes.practiceList} aria-label="Sample results">
        {shown.map((job) => (
          <li key={job.title} className={classes.practiceListing}>
            <CompanyLogo name={job.company} domain={null} size={40} />
            <div className={classes.practiceListingText}>
              <h4 className={classes.practiceListingTitle}>{job.title}</h4>
              <p className={classes.practiceMeta}>{job.company} · Berlin</p>
            </div>
            {job.isNew ? <span className={classes.practiceNew}>New</span> : <span />}
          </li>
        ))}
      </ul>
    </div>
  );
}

const SCENES: Record<TutorialId, (props: PracticeProps) => ReactNode> = {
  "save-job": SaveJobPractice,
  "review-cv": ReviewCvPractice,
  "track-application": TrackPractice,
  "connect-gmail": GmailPractice,
  "research-company": ResearchPractice,
  "daily-jobs": DailyJobsPractice,
};

export function Practice({ tutorial, ...props }: PracticeProps & { tutorial: TutorialId }) {
  const Scene = SCENES[tutorial];
  return <Scene {...props} />;
}

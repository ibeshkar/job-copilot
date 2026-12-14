// What: the routes of the app with the mockup fixture's data (which job, document, chat and
//       Inbox update each nested page opens), shared by the two screenshot specs.
// Why: the redesign's comparison screenshots (design-baseline.spec.ts) and the visual
//      regression baselines (visual.spec.ts) must cover the same pages.
// Used by: e2e/design-baseline.spec.ts, e2e/visual.spec.ts.

import { expect, type Page } from "@playwright/test";

export interface Route {
  name: string; // file name part, e.g. "board-job"
  path: string | ((ids: Ids) => string);
  signedIn: boolean;
  /** Only at these sizes ("1585x992"); default: every size in DESIGN_SIZES. */
  sizes?: string[];
  /** A test id to scroll to the top of its pane before the capture (e.g. an answer card). */
  scrollTo?: string;
  /** Opens an overlay before the capture (P7: the search palette, the bell; P9: the Saved
   *  searches panel of Find jobs). */
  overlay?: "search" | "notifications" | "saved-searches";
}

export interface Ids {
  jobId: number;
  documentId: number;
  threadId: string;
  /** The saved chat with the company research card. */
  companyThreadId: string;
  /** The Inbox update of the interview invitation that moved a card (as in the mockup). */
  updateId: string;
}

// Every web/src/app/**/page.tsx. "/" only redirects (to /overview since P6), but it is a route too.
export const ROUTES: Route[] = [
  { name: "login", path: "/login", signedIn: false },
  { name: "register", path: "/register", signedIn: false },
  { name: "root", path: "/", signedIn: true },
  { name: "welcome", path: "/welcome", signedIn: true },
  { name: "overview", path: "/overview", signedIn: true },
  { name: "board", path: "/board", signedIn: true },
  { name: "board-list", path: "/board?view=list", signedIn: true },
  { name: "board-job", path: (ids) => `/board/${ids.jobId}`, signedIn: true },
  { name: "board-job-interview", path: (ids) => `/board/${ids.jobId}/interview`, signedIn: true },
  { name: "interview", path: "/interview", signedIn: true },
  { name: "jobs", path: "/jobs", signedIn: true },
  // P9: the daily saved search filtered to its New jobs, and the Saved searches panel open.
  { name: "jobs-new", path: "/jobs?new=1", signedIn: true },
  { name: "jobs-saved-searches", path: "/jobs", signedIn: true, overlay: "saved-searches" },
  { name: "jobs-sources", path: "/jobs/sources", signedIn: true },
  { name: "cv", path: "/cv", signedIn: true },
  { name: "cv-document", path: (ids) => `/cv/${ids.documentId}`, signedIn: true },
  { name: "cv-tailor", path: (ids) => `/cv/${ids.documentId}?tab=tailor`, signedIn: true },
  { name: "cv-versions", path: (ids) => `/cv/${ids.documentId}?tab=versions`, signedIn: true },
  { name: "gmail", path: "/gmail", signedIn: true },
  { name: "gmail-update", path: (ids) => `/gmail?update=${ids.updateId}`, signedIn: true },
  { name: "gmail-review", path: "/gmail?tab=review", signedIn: true },
  { name: "gmail-alerts", path: "/gmail?tab=alerts", signedIn: true },
  { name: "gmail-settings", path: "/gmail?view=settings", signedIn: true },
  { name: "chat", path: "/chat", signedIn: true },
  // The same route with a saved chat open (the salary estimate, as in the chat mockup).
  { name: "chat-thread", path: (ids) => `/chat?thread=${ids.threadId}`, signedIn: true },
  // The same chats scrolled to their answer cards (the salary card, the company card).
  {
    name: "chat-thread-card",
    path: (ids) => `/chat?thread=${ids.threadId}`,
    signedIn: true,
    sizes: ["1585x992"],
    scrollTo: "salary-card",
  },
  {
    name: "chat-thread-card-company",
    path: (ids) => `/chat?thread=${ids.companyThreadId}`,
    signedIn: true,
    sizes: ["1585x992"],
    scrollTo: "company-card",
  },
  // The header's search palette with a query, and the notification bell open (P7).
  { name: "overview-search", path: "/overview", signedIn: true, overlay: "search" },
  {
    name: "overview-notifications",
    path: "/overview",
    signedIn: true,
    overlay: "notifications",
  },
  { name: "memory", path: "/memory", signedIn: true },
  { name: "help", path: "/help", signedIn: true },
  { name: "settings", path: "/settings", signedIn: true },
];

/** Signs in with the mockup fixture's account (app/offline/seed_mockup.py). */
export async function signInAs(page: Page, email: string, password: string): Promise<void> {
  await page.goto("/login");
  await page.getByRole("textbox", { name: "Email" }).fill(email);
  await page.getByRole("textbox", { name: "Password", exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).not.toHaveURL(/\/login$/);
}

export async function lookUpIds(page: Page): Promise<Ids> {
  const jobs = (await (await page.request.get("/api/v1/jobs")).json()) as {
    id: number;
    company: string;
    status: string;
  }[];
  // The card the mockup mailbox moved to Interview: it has a history and Gmail evidence.
  const job =
    jobs.find((j) => j.company.startsWith("Nordlicht Mobility")) ??
    jobs.find((j) => j.status === "interview") ??
    jobs[0];
  const documents = (await (await page.request.get("/api/v1/ats/documents")).json()) as {
    id: number;
  }[];
  const threads = (await (await page.request.get("/api/v1/chat/threads")).json()) as {
    id: string;
    title: string;
  }[];
  const thread = threads.find((t) => t.title.startsWith("What salary")) ?? threads[0];
  const companyThread = threads.find((t) => t.title.startsWith("Tell me about")) ?? threads[0];
  const document = documents[0];
  const updates = (await (await page.request.get("/api/v1/gmail/updates?limit=100")).json()) as {
    items: { id: string; state: string }[];
  };
  const update = updates.items.find((u) => u.state === "board_updated") ?? updates.items[0];
  if (!job || !document || !thread || !companyThread || !update) {
    throw new Error(
      "The mockup fixture is not loaded: run sh scripts/design_baseline.sh or scripts/visual_baselines.sh",
    );
  }
  return {
    jobId: job.id,
    documentId: document.id,
    threadId: thread.id,
    companyThreadId: companyThread.id,
    updateId: update.id,
  };
}

import { notifications } from "@mantine/notifications";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { draftKey } from "@/hooks";
import { UserContext } from "@/hooks/useSession";
import { apiError } from "@/test/fixtures";
import { createTestQueryClient, renderWithProviders } from "@/test/render";

import { useWorkflowQuery } from "./api";
import { DraftPanel, type DraftPanelProps } from "./DraftPanel";
import { LEARNED_TITLE, UNDONE_MESSAGE } from "./LearnedRules";
import { PREVIEW_DEBOUNCE_MS } from "./LetterPreview";
import { editorValueOf } from "./model";
import {
  callsTo,
  JOB_ID,
  letterPreviewOf,
  PATHS,
  renderSignedIn,
  REVISIONS,
  serveApi,
  STAGES,
  TEST_USER,
  workspaceRoutes,
  type FakeCall,
} from "./testing";
import type { DraftReviewRequest, Snapshot } from "./types";
import { NO_ACTIONS } from "./types";

function show(snapshot: Snapshot, extra = {}, overrides: Partial<DraftPanelProps> = {}) {
  const calls = serveApi(workspaceRoutes(snapshot, extra));
  const onDraftReview = vi.fn<(request: DraftReviewRequest) => void>();
  renderSignedIn(
    <DraftPanel
      jobId={JOB_ID}
      snapshot={snapshot}
      jobStatus={snapshot.status}
      busy={false}
      onDraftReview={onDraftReview}
      reviewing={false}
      reviewError={null}
      {...overrides}
    />,
  );
  return { calls, onDraftReview };
}

function letterText(): HTMLElement {
  return screen.getByRole("textbox", { name: "Letter text" });
}

function storageKey(revisionId: string): string {
  return draftKey({ userId: TEST_USER.id, resource: `job:${JOB_ID}:drafts`, revision: revisionId });
}

const savedRevision = (version: number, approval: Snapshot["approval"]) => ({
  saved: true,
  revision: { ...REVISIONS.second, revision_id: `rev-${version}`, version },
  approval,
  learn_run: null,
});

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("DraftPanel — fact check", () => {
  it("lists every statement the fact check flagged, with its sentence and reason", () => {
    show(STAGES.draftIssues());
    const notice = screen.getByTestId("fact-check");
    expect(notice).toHaveAttribute("data-status", "issues");
    const list = within(notice).getByRole("list", { name: "Statements to review" });
    expect(list).toHaveTextContent("I led the migration to Kubernetes.");
    expect(list).toHaveTextContent("No approved claim mentions Kubernetes.");
  });

  it("never shows a draft that could not be checked as checked", () => {
    show(STAGES.draftNotFactChecked());
    const notice = screen.getByTestId("fact-check");
    expect(notice).toHaveAttribute("data-status", "unavailable");
    expect(within(notice).getByText("Not fact-checked — needs your review")).toBeInTheDocument();
    expect(notice).toHaveTextContent("The fact check could not run.");
    expect(within(notice).queryByText("Fact-checked")).not.toBeInTheDocument();
  });

  it("says that the user's own edits are not covered by the check", () => {
    show(STAGES.approved());
    expect(screen.getByTestId("fact-check")).toHaveTextContent(
      "Your own edits after it are not checked.",
    );
  });
});

describe("DraftPanel — the revision on screen", () => {
  it("names the revision, who wrote it and its provenance", () => {
    show(STAGES.draftChecked());
    const line = screen.getByTestId("current-revision");
    expect(line).toHaveTextContent("Revision 1");
    expect(line).toHaveTextContent("Model: offline/stand-in");
    expect(line).toHaveTextContent("Prompts: 2026-12-01.2");
    expect(letterText()).toHaveValue(editorValueOf(REVISIONS.first).body);
    expect(screen.getByTestId("draft-status")).toHaveTextContent(
      "The editor shows revision 1 exactly as saved.",
    );
  });

  it("shows the approved claims the draft is written from, with their evidence", () => {
    show(STAGES.draftChecked());
    const claims = screen.getByTestId("draft-claims");
    expect(claims).toHaveTextContent("The 2 claims this draft is written from");
    expect(claims).toHaveTextContent("Three years of professional Python experience.");
    expect(claims).toHaveTextContent("Mentored two junior engineers on Python code reviews.");
    expect(claims).not.toHaveTextContent("Built DocuMind");
    expect(claims).toHaveTextContent("Your own wording — confirmed by you, not by a document.");
  });
});

describe("DraftPanel — editing and saving", () => {
  it("restores unsaved edits after a refresh and says so", () => {
    const edited = { ...editorValueOf(REVISIONS.first), body: "My restored paragraph." };
    window.localStorage.setItem(
      storageKey("rev-1"),
      JSON.stringify({ savedAt: "2026-12-02T08:30:00Z", value: edited }),
    );
    show(STAGES.draftChecked());
    expect(screen.getByTestId("draft-restored")).toHaveTextContent("Unsaved changes restored");
    expect(letterText()).toHaveValue("My restored paragraph.");
    expect(screen.getByTestId("draft-status")).toHaveTextContent(
      "You have unsaved edits on top of revision 1.",
    );
    // An approval is always for a saved revision.
    expect(screen.getByRole("button", { name: "Approve revision 1" })).toBeDisabled();
    expect(
      screen.getByText("Save your edits first: an approval is always for a saved revision."),
    ).toBeInTheDocument();
  });

  it("discarding restored edits brings back the saved revision and forgets them", async () => {
    const user = userEvent.setup();
    const edited = { ...editorValueOf(REVISIONS.first), body: "My restored paragraph." };
    window.localStorage.setItem(
      storageKey("rev-1"),
      JSON.stringify({ savedAt: "2026-12-02T08:30:00Z", value: edited }),
    );
    show(STAGES.draftChecked());
    await user.click(
      within(screen.getByTestId("draft-restored")).getByRole("button", {
        name: "Discard my edits",
      }),
    );
    expect(letterText()).toHaveValue(editorValueOf(REVISIONS.first).body);
    expect(screen.queryByTestId("draft-restored")).not.toBeInTheDocument();
    expect(window.localStorage.getItem(storageKey("rev-1"))).toBeNull();
  });

  it("saves the edit as a new revision based on the one on screen", async () => {
    const user = userEvent.setup();
    const { calls } = show(STAGES.draftChecked(), {
      [`POST ${PATHS.drafts}`]: () => savedRevision(2, { status: "none" }),
    });
    expect(screen.getByRole("button", { name: "Save as new revision" })).toBeDisabled();
    await user.clear(letterText());
    await user.type(letterText(), "A shorter letter.");
    await user.click(screen.getByRole("button", { name: "Save as new revision" }));

    const [saved] = callsTo(calls, "POST", PATHS.drafts);
    const body = saved?.body as Record<string, unknown>;
    expect(body.base_revision_id).toBe("rev-1");
    expect(body.cover_letter).toMatchObject({ body_paragraphs: ["A shorter letter."] });
    expect(body.cv_bullets).toEqual(REVISIONS.first.cv_bullets);
    expect(await screen.findByTestId("draft-notice")).toHaveTextContent("Saved as revision 2.");
  });

  it("after saving on top of an approval, says the old revision is still the approved one", async () => {
    const user = userEvent.setup();
    show(STAGES.approved(), {
      [`POST ${PATHS.drafts}`]: () =>
        savedRevision(3, {
          status: "needs_review",
          approved_revision_id: "rev-2",
          approved_version: 2,
          current_revision_id: "rev-3",
        }),
    });
    await user.type(letterText(), " Edited.");
    // Unsaved edits on top of the approved revision: what relies on the approval waits.
    expect(screen.queryByRole("button", { name: /Download final/ })).not.toBeInTheDocument();
    expect(screen.getByTestId("final-unavailable")).toHaveTextContent(
      "Save or discard your unsaved edits to use the approved revision.",
    );
    await user.click(screen.getByRole("button", { name: "Save as new revision" }));
    expect(await screen.findByTestId("draft-notice")).toHaveTextContent(
      "Saved as revision 3. It needs your review: revision 2 is still the approved one.",
    );
  });

  it("a save refused because a newer revision exists keeps the text and offers to load it", async () => {
    const user = userEvent.setup();
    show(STAGES.draftChecked(), {
      [`POST ${PATHS.drafts}`]: () => {
        throw apiError(409, {
          code: "stale_revision",
          message: "A newer revision was saved in the meantime.",
        });
      },
    });
    await user.type(letterText(), " More.");
    await user.click(screen.getByRole("button", { name: "Save as new revision" }));
    const alert = await screen.findByText("A newer revision exists");
    expect(alert.closest("[role=alert]")).toHaveTextContent(
      "A newer revision was saved in the meantime.",
    );
    expect(letterText()).toHaveValue(`${editorValueOf(REVISIONS.first).body} More.`);
    expect(screen.getByRole("button", { name: "Load the newest revision" })).toBeInTheDocument();
  });
});

describe("DraftPanel — approval bound to a revision", () => {
  it("at the draft review, approving accepts that revision through the workflow", async () => {
    const user = userEvent.setup();
    const { onDraftReview, calls } = show(STAGES.draftChecked());
    expect(screen.getByTestId("approval-badge")).toHaveTextContent("Not approved yet");
    await user.click(screen.getByRole("button", { name: "Approve revision 1" }));
    expect(onDraftReview).toHaveBeenCalledExactlyOnceWith({
      action: "accept",
      revision_id: "rev-1",
    });
    expect(callsTo(calls, "POST", PATHS.approve)).toHaveLength(0);
  });

  it("after the review, approving a later revision calls the approval endpoint", async () => {
    const user = userEvent.setup();
    const { calls, onDraftReview } = show(STAGES.editedAfterApproval(), {
      [`POST ${PATHS.approve}`]: () => ({
        status: "approved",
        approved_revision_id: "rev-3",
        approved_version: 3,
        current_revision_id: "rev-3",
      }),
    });
    await user.click(screen.getByRole("button", { name: "Approve revision 3" }));
    const [approved] = callsTo(calls, "POST", PATHS.approve);
    expect(approved?.params?.path).toEqual({ job_id: JOB_ID, revision_id: "rev-3" });
    expect(onDraftReview).not.toHaveBeenCalled();
    expect(await screen.findByTestId("draft-notice")).toHaveTextContent("Revision 3 is approved.");
  });

  it("withdraws an approval", async () => {
    const user = userEvent.setup();
    const { calls } = show(STAGES.approved(), {
      [`DELETE ${PATHS.approval}`]: () => ({ status: "none" }),
    });
    await user.click(screen.getByRole("button", { name: "Withdraw approval" }));
    expect(callsTo(calls, "DELETE", PATHS.approval)).toHaveLength(1);
    expect(await screen.findByTestId("draft-notice")).toHaveTextContent(
      "The approval was withdrawn. No revision is approved.",
    );
  });

  it("marks the job as applied with the approved revision", async () => {
    const user = userEvent.setup();
    const { calls } = show(STAGES.approved(), {
      [`POST ${PATHS.apply}`]: () => ({
        applied: true,
        job_id: JOB_ID,
        from_status: "saved",
        to_status: "applied",
        reason: "",
        event_id: 1,
      }),
    });
    await user.click(screen.getByRole("button", { name: "Mark as applied with this letter" }));
    const [applied] = callsTo(calls, "POST", PATHS.apply);
    expect(applied?.body).toEqual({ revision_id: "rev-2" });
    expect(await screen.findByTestId("draft-notice")).toHaveTextContent(
      "Marked as applied with revision 2. The card moved to Applied.",
    );
  });

  it("shows the server's refusal plainly when the approval no longer fits", async () => {
    const user = userEvent.setup();
    const { calls } = show(STAGES.approved(), {
      [`POST ${PATHS.apply}`]: () => {
        throw apiError(409, {
          code: "approval_required",
          message: "Approve the newest revision first.",
        });
      },
    });
    await user.click(screen.getByRole("button", { name: "Mark as applied with this letter" }));
    expect(await screen.findByText("This needs an approved revision")).toBeInTheDocument();
    expect(screen.getByText("Approve the newest revision first.")).toBeInTheDocument();
    expect(callsTo(calls, "POST", PATHS.apply)).toHaveLength(1);
  });

  it("once applied, offers the final files but not applying again", () => {
    const snapshot = { ...STAGES.approved(), status: "applied" };
    show(snapshot);
    expect(
      screen.queryByRole("button", { name: "Mark as applied with this letter" }),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Download final PDF" })).toBeInTheDocument();
  });
});

describe("DraftPanel — export", () => {
  let created: Blob[];
  beforeEach(() => {
    created = [];
    vi.spyOn(URL, "createObjectURL").mockImplementation((blob) => {
      created.push(blob as Blob);
      return "blob:test";
    });
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => undefined);
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
  });

  it.each([
    ["Download final PDF", "pdf", "%PDF-1.4"],
    ["Download final Word file", "docx", "PK"],
  ] as const)("%s exports the approved revision as final", async (button, format, bytes) => {
    const user = userEvent.setup();
    const { calls } = show(STAGES.approved(), {
      [`GET ${PATHS.export}`]: () => new Blob([bytes]),
    });
    await user.click(screen.getByRole("button", { name: button }));
    await waitFor(() => expect(created).toHaveLength(1));
    const [exported] = callsTo(calls, "GET", PATHS.export) as [FakeCall];
    expect(exported.params?.path).toEqual({ job_id: JOB_ID, revision_id: "rev-2" });
    expect(exported.params?.query).toEqual({ format, final: true });
    expect(await screen.findByTestId("draft-notice")).toHaveTextContent(
      "Revision 2 was downloaded.",
    );
  });

  it("explains a refused final export", async () => {
    const user = userEvent.setup();
    show(STAGES.approved(), {
      [`GET ${PATHS.export}`]: () => {
        throw apiError(409, {
          code: "approval_required",
          message: "Revision 2 is no longer the newest.",
        });
      },
    });
    await user.click(screen.getByRole("button", { name: "Download final PDF" }));
    expect(
      await screen.findByText("The final letter needs an approved revision"),
    ).toBeInTheDocument();
    expect(created).toHaveLength(0);
  });
});

describe("DraftPanel — rewriting a section", () => {
  it("sends the section, the instruction and unsaved edits to the other section", async () => {
    const user = userEvent.setup();
    const { onDraftReview } = show(STAGES.draftChecked());
    await user.type(
      screen.getByRole("textbox", { name: "Bullets tailored to this job" }),
      "\nShipped a FastAPI service.",
    );
    await user.selectOptions(screen.getByRole("combobox", { name: "Section to rewrite" }), [
      "cover_letter",
    ]);
    await user.click(screen.getByRole("button", { name: "Shorter" }));
    await user.click(screen.getByRole("button", { name: "Rewrite this section" }));
    expect(onDraftReview).toHaveBeenCalledTimes(1);
    const request = onDraftReview.mock.calls[0]?.[0];
    expect(request).toMatchObject({
      action: "regenerate",
      revision_id: "rev-1",
      section: "cover_letter",
      instruction: "Shorter",
    });
    expect(request?.edited?.cv_bullets).toEqual([
      ...REVISIONS.first.cv_bullets,
      "Shipped a FastAPI service.",
    ]);
  });

  it("is not offered once the drafts were accepted", () => {
    show(STAGES.approved());
    expect(screen.queryByTestId("regenerate")).not.toBeInTheDocument();
  });

  it("locks the editor's actions while a run works on the job", () => {
    show(STAGES.draftChecked(), {}, { busy: true });
    expect(screen.getByRole("button", { name: "Rewrite this section" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Approve revision 1" })).toBeDisabled();
  });
});

describe("DraftPanel — learned style rules", () => {
  const RULE = { key: "rule-1", rule: "Never use the word “passionate”." };
  const UNDO = "/api/v1/insights/style-rules/{key}/undo";

  /** The panel drawn from the workflow query, as on the page. */
  function Harness() {
    const workflow = useWorkflowQuery(JOB_ID);
    if (!workflow.data) return null;
    return (
      <DraftPanel
        jobId={JOB_ID}
        snapshot={workflow.data}
        jobStatus={workflow.data.status}
        busy={false}
        onDraftReview={() => undefined}
        reviewing={false}
        reviewError={null}
      />
    );
  }

  it("lists the rules with Undo; Undo forgets the rule and refreshes the job and memory", async () => {
    const user = userEvent.setup();
    const show = vi.spyOn(notifications, "show").mockReturnValue("id");
    let rules = [RULE, { key: "rule-2", rule: "Keep letters under 300 words." }];
    const calls = serveApi(
      workspaceRoutes(() => ({ ...STAGES.draftChecked(), learned_rules: rules }), {
        [`POST ${UNDO}`]: (call) => {
          rules = rules.filter((rule) => rule.key !== call.params?.path?.key);
          return undefined;
        },
      }),
    );
    const queryClient = createTestQueryClient();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    renderSignedIn(<Harness />, { queryClient });

    const box = await screen.findByTestId("learned-rules");
    expect(within(box).getAllByTestId("learned-rule")).toHaveLength(2);
    const reads = callsTo(calls, "GET", PATHS.workflow).length;
    await user.click(
      within(box).getByRole("button", {
        name: "Undo learned rule: Never use the word “passionate”.",
      }),
    );

    expect(callsTo(calls, "POST", UNDO)[0]?.params?.path).toEqual({ key: "rule-1" });
    await waitFor(() => expect(within(box).getAllByTestId("learned-rule")).toHaveLength(1));
    expect(box).not.toHaveTextContent("passionate”. Undo");
    expect(within(box).getByTestId("learned-rule-status")).toHaveTextContent(
      "Undone: “Never use the word “passionate”.” is forgotten and no longer applied.",
    );
    expect(show).toHaveBeenCalledWith({ message: UNDONE_MESSAGE });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["jobs", JOB_ID] });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ["insights", "memory"] });
    await waitFor(() =>
      expect(callsTo(calls, "GET", PATHS.workflow).length).toBeGreaterThan(reads),
    );
    // A rule learned while the page was open would be announced; an undo announces nothing new.
    expect(show).not.toHaveBeenCalledWith(expect.objectContaining({ title: LEARNED_TITLE }));
  });

  it("shows the server's answer when the rule could not be undone", async () => {
    const user = userEvent.setup();
    show(
      { ...STAGES.draftChecked(), learned_rules: [RULE] },
      {
        [`POST ${UNDO}`]: () => {
          throw apiError(404, { message: "Style rule rule-1 not found" });
        },
      },
    );
    await user.click(screen.getByRole("button", { name: /Undo learned rule/ }));
    expect(await screen.findByText("The rule was not undone")).toBeInTheDocument();
    expect(screen.getByText("Style rule rule-1 not found")).toBeInTheDocument();
  });

  it("announces a rule learned while the page is open, once, but not the ones already there", () => {
    const showNotification = vi.spyOn(notifications, "show").mockReturnValue("id");
    serveApi(workspaceRoutes(STAGES.draftChecked()));
    const panel = (rules: { key: string; rule: string }[]) => (
      <UserContext.Provider value={TEST_USER}>
        <DraftPanel
          jobId={JOB_ID}
          snapshot={{ ...STAGES.draftChecked(), learned_rules: rules }}
          jobStatus="saved"
          busy={false}
          onDraftReview={() => undefined}
          reviewing={false}
          reviewError={null}
        />
      </UserContext.Provider>
    );
    const { rerender } = renderWithProviders(panel([RULE]));
    expect(showNotification).not.toHaveBeenCalled();

    const learned = { key: "rule-9", rule: "Open with the company's product." };
    rerender(panel([RULE, learned]));
    expect(showNotification).toHaveBeenCalledTimes(1);
    expect(showNotification).toHaveBeenCalledWith(
      expect.objectContaining({
        title: LEARNED_TITLE,
        message: expect.stringContaining("Open with the company's product."),
      }),
    );
    rerender(panel([RULE, learned]));
    expect(showNotification).toHaveBeenCalledTimes(1);
  });
});

describe("DraftPanel — live letter preview", () => {
  function previewCalls(calls: FakeCall[]): FakeCall[] {
    return callsTo(calls, "POST", PATHS.preview);
  }

  function previewedBody(call: FakeCall | undefined): string[] {
    return (call?.body as { cover_letter: { body_paragraphs: string[] } }).cover_letter
      .body_paragraphs;
  }

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
  });

  it("lays the letter out beside the editor in a polite live region", async () => {
    const { calls } = show(STAGES.draftChecked());
    const preview = await screen.findByTestId("letter-preview");
    expect(preview).toHaveAttribute("aria-live", "polite");
    expect(await within(preview).findByText("Dear Hiring Team,")).toBeInTheDocument();
    expect(previewCalls(calls)).toHaveLength(1);
    expect(screen.getByTestId("letter-preview-pane").parentElement).toBe(
      letterText().closest("fieldset")?.parentElement?.parentElement,
    );
  });

  it("follows the edits once typing pauses, with one request, without moving focus", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const { calls } = show(STAGES.draftChecked());
    await screen.findByText("Dear Hiring Team,");

    await user.clear(letterText());
    await user.type(letterText(), "A new opening.");
    expect(previewCalls(calls)).toHaveLength(1); // nothing per keystroke
    expect(screen.getByTestId("letter-preview-state")).toHaveTextContent("Updating as you type…");

    await act(() => vi.advanceTimersByTimeAsync(PREVIEW_DEBOUNCE_MS));
    await waitFor(() => expect(previewCalls(calls)).toHaveLength(2));
    expect(previewedBody(previewCalls(calls)[1])).toEqual(["A new opening."]);
    expect(
      await within(screen.getByTestId("letter-preview")).findByText("A new opening."),
    ).toBeInTheDocument();
    expect(letterText()).toHaveFocus();
  });

  it("asks nothing when the letter did not change", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const { calls } = show(STAGES.draftChecked());
    await screen.findByText("Dear Hiring Team,");

    // A CV-bullet edit and trailing spaces leave the letter as it is.
    await user.type(
      screen.getByRole("textbox", { name: "Bullets tailored to this job" }),
      "\nShipped a FastAPI service.",
    );
    await user.type(screen.getByRole("textbox", { name: "Subject" }), "   ");
    await act(() => vi.advanceTimersByTimeAsync(PREVIEW_DEBOUNCE_MS * 2));
    expect(previewCalls(calls)).toHaveLength(1);
  });

  it("never shows an answer that arrives after a newer one", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const pending: { body: string[]; resolve: () => void }[] = [];
    const { calls } = show(STAGES.draftChecked(), {
      [`POST ${PATHS.preview}`]: (call: FakeCall) =>
        new Promise((resolve) => {
          pending.push({
            body: previewedBody(call),
            resolve: () => resolve(letterPreviewOf(call)),
          });
        }),
    });
    await waitFor(() => expect(pending).toHaveLength(1));
    pending[0]?.resolve();
    await screen.findByText("Dear Hiring Team,");

    await user.clear(letterText());
    await user.type(letterText(), "Slow answer.");
    await act(() => vi.advanceTimersByTimeAsync(PREVIEW_DEBOUNCE_MS));
    await waitFor(() => expect(pending).toHaveLength(2));
    await user.clear(letterText());
    await user.type(letterText(), "Fast answer.");
    await act(() => vi.advanceTimersByTimeAsync(PREVIEW_DEBOUNCE_MS));
    await waitFor(() => expect(pending).toHaveLength(3));

    pending[2]?.resolve();
    const preview = screen.getByTestId("letter-preview");
    expect(await within(preview).findByText("Fast answer.")).toBeInTheDocument();
    pending[1]?.resolve();
    await act(() => vi.advanceTimersByTimeAsync(50));
    expect(within(preview).queryByText("Slow answer.")).not.toBeInTheDocument();
    expect(within(preview).getByText("Fast answer.")).toBeInTheDocument();
    expect(previewCalls(calls)).toHaveLength(3);
  });

  it("Refresh asks again at once, also when nothing changed", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const { calls } = show(STAGES.draftChecked());
    await screen.findByText("Dear Hiring Team,");
    await user.click(screen.getByRole("button", { name: "Refresh the preview" }));
    await waitFor(() => expect(previewCalls(calls)).toHaveLength(2));

    // With an edit still waiting for the pause, Refresh sends it straight away.
    await user.clear(letterText());
    await user.type(letterText(), "Right now.");
    await user.click(screen.getByRole("button", { name: "Refresh the preview" }));
    await waitFor(() => expect(previewCalls(calls)).toHaveLength(3));
    expect(previewedBody(previewCalls(calls)[2])).toEqual(["Right now."]);
  });

  it("is not shown when the drafts can't be edited", () => {
    const { calls } = show({ ...STAGES.approved(), can: { ...NO_ACTIONS, export_final: true } });
    expect(screen.queryByTestId("letter-preview")).not.toBeInTheDocument();
    expect(previewCalls(calls)).toHaveLength(0);
  });
});

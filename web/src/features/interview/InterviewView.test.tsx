import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import {
  callsTo,
  renderSignedIn,
  serveApi,
  TEST_USER,
  type FakeCall,
} from "@/features/chat/testing";
import { DRAFT_PREFIX } from "@/hooks/useDraftAutosave";
import { IDEMPOTENCY_HEADER, type RunOut } from "@/lib/api";
import { apiError } from "@/test/fixtures";

import type { Interview } from "./api";
import { InterviewView } from "./InterviewView";
import { textFingerprint } from "./model";
import {
  atQuestion,
  finishedInterview,
  interviewRun,
  JOB_ID,
  makeInterview,
  makeQuestion,
  makeTurn,
} from "./testing";

const BASE = "/api/v1/jobs/{job_id}/interview";

interface World {
  interview: Interview;
  runs: Record<string, RunOut>;
  calls: FakeCall[];
}

function serve(
  interview: Interview,
  routes: (world: World) => Record<string, (call: FakeCall) => unknown> = () => ({}),
): World {
  const world: World = { interview, runs: {}, calls: [] };
  if (interview.latest_run) world.runs[interview.latest_run.id] = interview.latest_run;
  world.calls = serveApi({
    [`GET ${BASE}`]: () => world.interview,
    "GET /api/v1/jobs/{job_id}": () => ({
      id: JOB_ID,
      title: "Junior AI Engineer",
      company: "Lumen Health",
      company_known: true,
      status: "saved",
      stage: "fit_review",
      waiting_for_you: true,
    }),
    "GET /api/v1/interview/sessions": () => [],
    "GET /api/v1/runs/{run_id}": (call) => {
      const run = world.runs[String(call.params?.path?.run_id)];
      if (!run) throw apiError(404);
      return run;
    },
    ...routes(world),
  });
  return world;
}

/** The server finishes a step: the interview changes and names the finished run. */
function finishStep(
  world: World,
  run: RunOut,
  next: Interview,
  status: RunOut["status"] = "succeeded",
): RunOut {
  const finished: RunOut = { ...run, status };
  world.runs[finished.id] = finished;
  world.interview = { ...next, latest_run: finished };
  return { ...run, status: "running" };
}

const answerBox = () => screen.getByRole("textbox", { name: "Your answer" });
const ANSWER = "At DocuMind I built a RAG chatbot with LangChain and measured quality weekly.";

describe("InterviewView", () => {
  it("unavailable: explains what is missing and links to the job", async () => {
    serve(
      makeInterview({ stage: "unavailable", message: "Finish this job's fit analysis first." }),
    );
    renderSignedIn(<InterviewView jobId={JOB_ID} />);

    expect(
      await screen.findByRole("heading", { name: "Finish the fit analysis first" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Finish this job's fit analysis first.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the job" })).toHaveAttribute("href", "/board/3");
    expect(screen.queryByRole("button", { name: /Start/ })).toBeNull();
  });

  it("not started: starts a practice interview as a run and shows question 1", async () => {
    const user = userEvent.setup();
    const world = serve(makeInterview(), (w) => ({
      [`POST ${BASE}/start`]: () =>
        finishStep(w, interviewRun({ id: "run-start", kind: "interview_start" }), atQuestion(1)),
    }));
    renderSignedIn(<InterviewView jobId={JOB_ID} />);
    expect(
      await screen.findByRole("heading", { level: 1, name: "Interview practice" }),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(document.body).toHaveTextContent(/For Junior AI Engineer at Lumen Health/),
    );

    await user.click(await screen.findByRole("button", { name: "Start practice interview" }));

    const heading = await screen.findByRole("heading", { name: "Question 1 of 5" });
    await waitFor(() => expect(heading).toHaveFocus());
    expect(screen.getByText(/^Question 1: tell me about a project/)).toBeInTheDocument();
    expect(screen.getByText("Behavioural question")).toBeInTheDocument();
    expect(
      screen.getByRole("progressbar", { name: "0 of 5 questions answered" }),
    ).toBeInTheDocument();
    const started = callsTo(world.calls, "POST", `${BASE}/start`);
    expect(started).toHaveLength(1);
    expect(String(started[0]?.params?.header?.[IDEMPOTENCY_HEADER])).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("question → feedback → next question", async () => {
    const user = userEvent.setup();
    const world = serve(atQuestion(1), (w) => ({
      [`POST ${BASE}/answer`]: () => finishStep(w, interviewRun({ id: "run-a1" }), atQuestion(2)),
    }));
    renderSignedIn(<InterviewView jobId={JOB_ID} />);
    await screen.findByRole("heading", { name: "Question 1 of 5" });
    expect(screen.getByRole("button", { name: "Submit answer" })).toBeDisabled(); // nothing typed

    await user.type(answerBox(), ANSWER);
    await user.click(screen.getByRole("button", { name: "Submit answer" }));

    const feedback = await screen.findByRole("region", { name: "Feedback on question 1 of 5" });
    await waitFor(() =>
      expect(
        within(feedback).getByRole("heading", { name: "Feedback on question 1 of 5" }),
      ).toHaveFocus(),
    );
    expect(within(feedback).getByRole("status")).toHaveTextContent("Your answer was scored 4 / 5.");
    expect(within(feedback).getByTestId("feedback-score")).toHaveTextContent("Score: 4 / 5");
    expect(feedback).toHaveTextContent("Say what the result was, with a number.");
    expect(feedback).toHaveTextContent("cut answer time by 40%");
    const star = within(feedback).getByRole("list", { name: "Parts of a complete answer (STAR)" });
    expect(
      within(star)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["situationincluded", "taskmissing", "actionincluded", "resultmissing"]);
    // Only the passages the coach used are quoted.
    const evidence = within(feedback).getByRole("list", { name: "Passages from your documents" });
    expect(within(evidence).getAllByRole("listitem")).toHaveLength(1);
    expect(evidence).toHaveTextContent("synthetic_cv.md");
    // One primary action in this state.
    expect(
      within(feedback)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Next question"]);

    const sent = callsTo(world.calls, "POST", `${BASE}/answer`);
    expect(sent).toHaveLength(1);
    expect(sent[0]?.body).toEqual({ text: ANSWER, question_number: 1 });
    expect(String(sent[0]?.params?.header?.[IDEMPOTENCY_HEADER])).toMatch(/^[0-9a-f-]{36}$/);

    await user.click(within(feedback).getByRole("button", { name: "Next question" }));

    const next = await screen.findByRole("heading", { name: "Question 2 of 5" });
    await waitFor(() => expect(next).toHaveFocus());
    expect(answerBox()).toHaveValue("");
    expect(
      screen.getByRole("progressbar", { name: "1 of 5 questions answered" }),
    ).toBeInTheDocument();
  });

  it("submits with Ctrl+Enter", async () => {
    const user = userEvent.setup();
    const world = serve(atQuestion(1), (w) => ({
      [`POST ${BASE}/answer`]: () => finishStep(w, interviewRun({ id: "run-a1" }), atQuestion(2)),
    }));
    renderSignedIn(<InterviewView jobId={JOB_ID} />);
    await screen.findByRole("heading", { name: "Question 1 of 5" });

    await user.type(answerBox(), `${ANSWER}{Enter}more{Control>}{Enter}{/Control}`);

    await screen.findByRole("region", { name: "Feedback on question 1 of 5" });
    expect(callsTo(world.calls, "POST", `${BASE}/answer`)[0]?.body).toEqual({
      text: `${ANSWER}\nmore`,
      question_number: 1,
    });
  });

  it("resumed: a reload shows the same open question, restores the typed answer and sends nothing", async () => {
    const question = makeQuestion(3);
    window.localStorage.setItem(
      `${DRAFT_PREFIX}u${TEST_USER.id}:job:${JOB_ID}:interview:q3:r${textFingerprint(question.question)}`,
      JSON.stringify({ savedAt: "2026-01-05T09:00:00.000Z", value: "Half an answer" }),
    );
    const world = serve(
      atQuestion(3, {
        latest_run: interviewRun({ id: "run-a2", status: "succeeded" }),
      }),
    );
    renderSignedIn(<InterviewView jobId={JOB_ID} />);

    expect(await screen.findByRole("heading", { name: "Question 3 of 5" })).toBeInTheDocument();
    expect(screen.getByTestId("interview")).toHaveAttribute("data-screen", "question");
    await waitFor(() => expect(answerBox()).toHaveValue("Half an answer"));
    expect(screen.queryByRole("region", { name: /Feedback on question/ })).toBeNull();
    expect(
      screen.getByRole("progressbar", { name: "2 of 5 questions answered" }),
    ).toBeInTheDocument();
    expect(world.calls.filter((call) => call.method === "POST")).toHaveLength(0);
  });

  it("resumed mid-step: a run that is still scoring is followed, not started again", async () => {
    const world = serve(
      atQuestion(1, {
        latest_run: interviewRun({
          id: "run-live",
          status: "running",
          progress: ["Scoring your answer…"],
        }),
      }),
    );
    renderSignedIn(<InterviewView jobId={JOB_ID} />);

    const progress = await screen.findByRole("region", { name: "Scoring your answer" });
    expect(progress).toHaveAttribute("data-run-id", "run-live");
    expect(answerBox()).toBeDisabled();
    expect(screen.getByRole("button", { name: "Submit answer" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "End interview now" })).toBeDisabled();
    expect(world.calls.filter((call) => call.method === "POST")).toHaveLength(0);
  });

  it("keeps the answer and shows the reason when the server refuses it", async () => {
    const user = userEvent.setup();
    serve(atQuestion(1), () => ({
      [`POST ${BASE}/answer`]: () => {
        throw apiError(422, {
          code: "invalid_input",
          message: "Some of the details aren't valid.",
          fields: { text: "Please write at least a sentence or two." },
        });
      },
    }));
    renderSignedIn(<InterviewView jobId={JOB_ID} />);
    await screen.findByRole("heading", { name: "Question 1 of 5" });

    await user.type(answerBox(), "short");
    await user.click(screen.getByRole("button", { name: "Submit answer" }));

    expect(await screen.findByText("Please write at least a sentence or two.")).toBeInTheDocument();
    expect(answerBox()).toHaveValue("short");
    expect(answerBox()).toBeEnabled();
  });

  it("shows where the interview really stands when an answer is for an old question", async () => {
    const user = userEvent.setup();
    serve(atQuestion(1), (w) => ({
      [`POST ${BASE}/answer`]: () => {
        w.interview = atQuestion(2);
        throw apiError(409, {
          code: "conflict",
          message:
            "This answer belongs to a question that was already answered. Please reload the interview.",
        });
      },
    }));
    renderSignedIn(<InterviewView jobId={JOB_ID} />);
    await screen.findByRole("heading", { name: "Question 1 of 5" });

    await user.type(answerBox(), ANSWER);
    await user.click(screen.getByRole("button", { name: "Submit answer" }));

    expect(await screen.findByRole("heading", { name: "Question 2 of 5" })).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("already answered");
  });

  it("failed: an interrupted step says what is kept and continues with Retry", async () => {
    const user = userEvent.setup();
    const failedRun = interviewRun({
      id: "run-failed",
      status: "failed",
      progress: ["Scoring your answer…"],
      error_code: "ai_service_unavailable",
      error_message: "The AI service is busy, please retry.",
      retryable: true,
    });
    const world = serve(
      makeInterview({
        stage: "interrupted",
        turns: [makeTurn(1, false)],
        answered: 0,
        latest_run: failedRun,
      }),
      (w) => ({
        [`POST ${BASE}/retry`]: () =>
          finishStep(w, interviewRun({ id: "run-retry", kind: "interview_retry" }), atQuestion(2)),
      }),
    );
    renderSignedIn(<InterviewView jobId={JOB_ID} />);

    const panel = await screen.findByRole("region", { name: "A step didn't finish" });
    expect(panel).toHaveTextContent("Your answers are saved");
    const progress = screen.getByRole("region", { name: "Scoring your answer" });
    expect(progress).toHaveAttribute("data-run-status", "failed");
    expect(progress).toHaveTextContent("The AI service is busy, please retry.");
    // One way to continue, and it is the server's retry.
    expect(screen.getAllByRole("button", { name: /Continue|Retry/ })).toHaveLength(1);

    await user.click(within(panel).getByRole("button", { name: "Continue the interview" }));

    expect(
      await screen.findByRole("region", { name: "Feedback on question 1 of 5" }),
    ).toBeInTheDocument();
    expect(callsTo(world.calls, "POST", `${BASE}/retry`)).toHaveLength(1);
    expect(callsTo(world.calls, "POST", `${BASE}/answer`)).toHaveLength(0); // nothing is re-sent
  });

  it("ends the interview after confirmation and shows the summary", async () => {
    const user = userEvent.setup();
    const world = serve(atQuestion(3), (w) => ({
      [`POST ${BASE}/end`]: () =>
        finishStep(w, interviewRun({ id: "run-end", kind: "interview_end" }), finishedInterview()),
    }));
    renderSignedIn(<InterviewView jobId={JOB_ID} />);
    await screen.findByRole("heading", { name: "Question 3 of 5" });

    await user.click(screen.getByRole("button", { name: "End interview now" }));
    const dialog = await screen.findByRole("dialog", { name: "End the interview now?" });
    expect(callsTo(world.calls, "POST", `${BASE}/end`)).toHaveLength(0);
    await user.click(within(dialog).getByRole("button", { name: "End interview" }));

    const summary = await screen.findByRole("region", { name: "Interview summary" });
    expect(within(summary).getByTestId("summary-score")).toHaveTextContent(
      "Average score: 4 / 5 over 2 answers (ended early)",
    );
    expect(summary).toHaveTextContent("Python");
    expect(summary).toHaveTextContent("Quantifying results");
    expect(summary).toHaveTextContent("Prepare two stories with numbers");
    expect(callsTo(world.calls, "POST", `${BASE}/end`)).toHaveLength(1);
  });

  it("summary: rates the feedback and lists the finished interview with its transcript", async () => {
    const user = userEvent.setup();
    const world = serve(finishedInterview(), () => ({
      [`POST ${BASE}/rating`]: () => undefined,
      [`GET ${BASE}/sessions/{session_id}`]: () => ({
        id: 11,
        job_id: JOB_ID,
        created_at: "2026-01-06T10:00:00Z",
        overall_score: 4,
        answered: 2,
        turns: [makeTurn(1), makeTurn(2)],
      }),
    }));
    renderSignedIn(<InterviewView jobId={JOB_ID} />);
    const summary = await screen.findByRole("region", { name: "Interview summary" });

    await user.click(within(summary).getByRole("button", { name: "Useful" }));

    await waitFor(() =>
      expect(within(summary).getByTestId("rating-status")).toHaveTextContent(
        "Saved: you rated this feedback “useful”.",
      ),
    );
    expect(within(summary).getByRole("button", { name: "Useful" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(callsTo(world.calls, "POST", `${BASE}/rating`)[0]?.body).toEqual({ rating: 1 });

    const past = screen.getByRole("region", { name: "Earlier practice interviews for this job" });
    const row = within(past).getByTestId("past-session");
    expect(row).toHaveTextContent("2 answers · average 4 / 5");
    await user.click(within(row).getByRole("button", { name: /^Show the transcript/ }));
    const transcript = await within(row).findByRole("list", { name: /^Interview from/ });
    expect(within(transcript).getAllByText(/^Question \d$/)).toHaveLength(2);
    expect(callsTo(world.calls, "GET", `${BASE}/sessions/{session_id}`)[0]?.params?.path).toEqual({
      job_id: JOB_ID,
      session_id: 11,
    });
    // One primary action: start again.
    expect(
      within(summary).getByRole("button", { name: "Start a new practice interview" }),
    ).toBeEnabled();
  });

  it("says when the interview was ended before any answer", async () => {
    serve(makeInterview({ stage: "finished", ended_early: true }));
    renderSignedIn(<InterviewView jobId={JOB_ID} />);
    const summary = await screen.findByRole("region", { name: "Interview summary" });
    expect(summary).toHaveTextContent("You ended the interview before answering a question");
    expect(within(summary).queryByRole("button", { name: "Useful" })).toBeNull();
  });

  it("lists practice for other jobs, resumable ones as such", async () => {
    serve(makeInterview(), () => ({
      "GET /api/v1/interview/sessions": () => [
        {
          job_id: 8,
          title: "Data Engineer",
          company: "Kranich GmbH",
          stage: "question",
          number: 2,
          total: 5,
          answered: 1,
          can_resume: true,
          finished_count: 0,
          last_score: null,
          last_finished_at: null,
        },
        {
          job_id: JOB_ID,
          title: "Junior AI Engineer",
          company: "Lumen Health",
          stage: "not_started",
          number: 0,
          total: 5,
          answered: 0,
          can_resume: false,
          finished_count: 0,
          last_score: null,
          last_finished_at: null,
        },
      ],
    }));
    renderSignedIn(<InterviewView jobId={JOB_ID} />);
    const others = await screen.findByRole("region", { name: "Practice for your other jobs" });
    const link = within(others).getByRole("link");
    expect(link).toHaveAttribute("href", "/board/8/interview");
    // The role is the link; the company sits under it beside its logo (since P6).
    expect(link).toHaveTextContent("Data Engineer: resume");
    expect(others).toHaveTextContent("Kranich GmbH");
    expect(others).toHaveTextContent("Resume");
    expect(others).toHaveTextContent("Question 2 of 5 is open");
    expect(within(others).getAllByRole("listitem")).toHaveLength(1); // not this job
  });

  it("says when the job is gone or the address holds no job number", async () => {
    serveApi({});
    const { unmount } = renderSignedIn(<InterviewView jobId={JOB_ID} />);
    expect(
      await screen.findByRole("heading", { name: "This job doesn't exist any more" }),
    ).toBeInTheDocument();
    unmount();
    renderSignedIn(<InterviewView jobId={null} />);
    expect(screen.getByRole("link", { name: "Go to the board" })).toHaveAttribute("href", "/board");
  });
});

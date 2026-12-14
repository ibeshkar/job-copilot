import { screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { Board } from "@/features/board/api";
import { makeBoard, makeCard, mockApi } from "@/features/gmail/test-utils";
import { fakeNavigation } from "@/test/navigation";
import { renderWithProviders } from "@/test/render";

import type { InterviewOverview } from "./api";
import { InterviewPrepView } from "./InterviewPrepView";
import { otherPractice, practiceAction, prepRows } from "./prep";

vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationModule);
beforeEach(() => fakeNavigation.reset("/interview"));

function practice(overrides: Partial<InterviewOverview> = {}): InterviewOverview {
  return {
    job_id: 1,
    title: "Machine Learning Engineer",
    company: "Nordlicht Robotics",
    company_domain: null,
    stage: "not_started",
    number: 0,
    total: 5,
    answered: 0,
    can_resume: false,
    finished_count: 0,
    last_score: null,
    last_finished_at: null,
    ...overrides,
  };
}

const BOARD = makeBoard([
  makeCard({ id: 1 }),
  makeCard({
    id: 2,
    title: "Android Engineer",
    company: "Kontor Bank",
    next_action: "Interview",
    next_action_at: "2026-12-16T09:00:00Z",
  }),
  makeCard({ id: 3, title: "Data Engineer", status: "applied" }),
  makeCard({ id: 4, title: "QA Engineer", status: "applied" }),
]) as Board;

const PRACTICE = [
  practice({
    job_id: 2,
    title: "Android Engineer",
    stage: "question",
    number: 2,
    can_resume: true,
  }),
  practice({
    job_id: 1,
    finished_count: 2,
    last_score: 3.8,
    last_finished_at: "2026-12-10T10:00:00Z",
    stage: "finished",
  }),
  practice({ job_id: 3, title: "Data Engineer", finished_count: 1, last_score: 4 }),
  practice({ job_id: 4, title: "QA Engineer" }),
];

describe("prepRows", () => {
  it("lists Interview-stage jobs, planned ones first, with their practice", () => {
    const rows = prepRows(BOARD, PRACTICE);
    expect(rows.map((row) => [row.jobId, row.interviewAt, row.timed])).toEqual([
      [2, "2026-12-16T09:00:00Z", true],
      [1, null, false],
    ]);
    expect(rows[1]?.practice?.last_score).toBe(3.8);
    expect(practiceAction(rows[0]!.practice)).toBe("Continue");
    expect(practiceAction(rows[1]!.practice)).toBe("Start practice");
    expect(practiceAction(null)).toBe("Start practice");
  });

  it("keeps other jobs only when they have practice", () => {
    expect(otherPractice(BOARD, PRACTICE).map((row) => row.job_id)).toEqual([3]);
  });
});

describe("<InterviewPrepView>", () => {
  it("shows each interview with its date, last score and the practice link", async () => {
    mockApi({
      GET: { "/api/v1/jobs/board": BOARD, "/api/v1/interview/sessions": PRACTICE },
    });
    renderWithProviders(<InterviewPrepView />);
    const rows = await screen.findAllByTestId("prep-row");
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("Android Engineer");
    expect(rows[0]).toHaveTextContent("Question 2 of 5 is open");
    expect(
      within(rows[0]!).getByRole("link", { name: "Continue: Android Engineer" }),
    ).toHaveAttribute("href", "/board/2/interview");
    expect(rows[1]).toHaveTextContent("No interview date yet");
    expect(rows[1]).toHaveTextContent("3.8 / 5");
    expect(
      within(rows[1]!).getByRole("link", { name: "Start practice: Machine Learning Engineer" }),
    ).toHaveAttribute("href", "/board/1/interview");
    expect(screen.getByRole("heading", { name: "Practice for other applications" })).toBeVisible();
    expect(rows[2]).toHaveTextContent("Data Engineer");
  });

  it("says what belongs here when nothing is in the Interview stage", async () => {
    mockApi({
      GET: {
        "/api/v1/jobs/board": makeBoard([makeCard({ status: "applied" })]),
        "/api/v1/interview/sessions": [],
      },
    });
    renderWithProviders(<InterviewPrepView />);
    expect(
      await screen.findByRole("heading", { name: "No application is in the Interview stage" }),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "Go to Applications" })).toHaveAttribute(
      "href",
      "/board",
    );
  });
});

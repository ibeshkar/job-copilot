import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { apiError } from "@/test/fixtures";

import { AddJobForm } from "./AddJobForm";
import { callsTo, makeCard, renderSignedIn, serveApi, type FakeHandler } from "./testing";

const POSTING = "Senior Data Analyst at Lumen Health in Berlin. ".repeat(8);
const SAMPLE = { label: "Good fit: Junior AI Engineer", text: `# Junior AI Engineer\n${POSTING}` };

function setup(routes: Record<string, FakeHandler> = {}) {
  const onCreated = vi.fn();
  const calls = serveApi({
    "GET /api/v1/jobs/samples": () => [SAMPLE],
    "POST /api/v1/jobs": () => ({ ...makeCard({ id: 12 }), raw_text: POSTING, posting: null }),
    ...routes,
  });
  renderSignedIn(<AddJobForm draftResource="test:add-job" onCreated={onCreated} />);
  return { calls, onCreated };
}

describe("AddJobForm", () => {
  it("explains a too short text under the field and sends nothing", async () => {
    const { calls, onCreated } = setup();
    await userEvent.type(screen.getByRole("textbox", { name: /Job posting text/ }), "Analyst");
    await userEvent.click(screen.getByRole("button", { name: "Add job" }));

    expect(
      await screen.findByText(/too short to be a job posting \(7 of at least 200/),
    ).toBeInTheDocument();
    expect(callsTo(calls, "POST", "/api/v1/jobs")).toHaveLength(0);
    expect(onCreated).not.toHaveBeenCalled();
  });

  it("adds a pasted posting: no link is needed and the new job is handed on", async () => {
    const { calls, onCreated } = setup();
    const text = screen.getByRole("textbox", { name: /Job posting text/ });
    await userEvent.click(text);
    await userEvent.paste(POSTING);
    await userEvent.type(screen.getByRole("textbox", { name: /Role/ }), "Data Analyst");
    await userEvent.click(screen.getByRole("button", { name: "Add job" }));

    await waitFor(() => expect(onCreated).toHaveBeenCalledTimes(1));
    expect(onCreated.mock.calls[0]?.[0]).toMatchObject({ id: 12 });
    expect(callsTo(calls, "POST", "/api/v1/jobs")[0]?.body).toEqual({
      text: POSTING.trim(),
      url: null,
      title: "Data Analyst",
      company: "",
      // Without a stage picker (/welcome) a job always starts in Saved.
      stage: "saved",
      applied_at: null,
    });
  });

  it("in link mode sends only the link and says when it will be downloaded", async () => {
    const { calls, onCreated } = setup();
    await userEvent.click(screen.getByRole("radio", { name: "Use a link" }));
    expect(screen.queryByRole("textbox", { name: /Job posting text/ })).not.toBeInTheDocument();
    expect(screen.getByText(/Nothing is downloaded now/)).toBeInTheDocument();

    await userEvent.type(
      screen.getByRole("textbox", { name: /Link to the job posting/ }),
      "https://example.com/jobs/42",
    );
    await userEvent.click(screen.getByRole("button", { name: "Add job" }));

    await waitFor(() => expect(onCreated).toHaveBeenCalled());
    expect(callsTo(calls, "POST", "/api/v1/jobs")[0]?.body).toEqual({
      text: null,
      url: "https://example.com/jobs/42",
      title: "",
      company: "",
      stage: "saved",
      applied_at: null,
    });
  });

  it("puts the server's message under the field it is about", async () => {
    const { onCreated } = setup({
      "POST /api/v1/jobs": () => {
        throw apiError(422, {
          code: "invalid_input",
          message: "That doesn't look like a job posting.",
          fields: { text: "That doesn't look like a job posting." },
        });
      },
    });
    await userEvent.click(screen.getByRole("textbox", { name: /Job posting text/ }));
    await userEvent.paste(POSTING);
    await userEvent.click(screen.getByRole("button", { name: "Add job" }));

    const field = screen.getByRole("textbox", { name: /Job posting text/ });
    await waitFor(() => expect(field).toBeInvalid());
    expect(screen.getByText("That doesn't look like a job posting.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(onCreated).not.toHaveBeenCalled();
  });

  it("shows a failure that is not about a field in the form, with the text kept", async () => {
    setup({
      "POST /api/v1/jobs": () => {
        throw apiError(503, { code: "api_unreachable", message: "The server can't be reached." });
      },
    });
    await userEvent.click(screen.getByRole("textbox", { name: /Job posting text/ }));
    await userEvent.paste(POSTING);
    await userEvent.click(screen.getByRole("button", { name: "Add job" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Couldn't add the job");
    expect(alert).toHaveTextContent("The server can't be reached.");
    expect(screen.getByRole("textbox", { name: /Job posting text/ })).toHaveValue(POSTING);
  });

  it("fills in a sample posting and labels it as sample data", async () => {
    setup();
    const select = await screen.findByRole("combobox", { name: /Try a sample posting/ });
    await userEvent.selectOptions(select, SAMPLE.label);
    expect(screen.getByRole("textbox", { name: /Job posting text/ })).toHaveValue(SAMPLE.text);
    expect(screen.getByText("Sample data")).toBeInTheDocument();
  });
});

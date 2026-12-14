import { Button } from "@mantine/core";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import {
  CompanyLogo,
  companyInitials,
  companyTone,
  EmptyState,
  ErrorAlert,
  EvidenceList,
  ExternalLink,
  FilterMenu,
  PageHeader,
  SideBySideDiff,
  SortMenu,
  SplitView,
  StatusBadge,
  UntrustedText,
} from "@/components";
import { ApiError } from "@/lib/api";
import { renderWithProviders } from "@/test/render";

describe("UntrustedText", () => {
  it("shows markup as text: no element, no link, no script", () => {
    const hostile =
      '<img src=x onerror="alert(1)"><script>alert(2)</script> see https://evil.example and [x](javascript:alert(3))';
    const { container } = renderWithProviders(<UntrustedText text={hostile} />);
    const element = container.querySelector("[data-untrusted]");
    expect(element?.textContent).toBe(hostile);
    expect(container.querySelector("img, script, a, iframe")).toBeNull();
    expect(element?.children).toHaveLength(0);
  });

  it("strips characters that reorder or hide text", () => {
    renderWithProviders(<UntrustedText text={"invoice‮fdp.exe\u0000"} />);
    expect(screen.getByText("invoicefdp.exe")).toBeInTheDocument();
  });

  it("renders the fallback for empty text and can cut long text", () => {
    renderWithProviders(
      <>
        <UntrustedText text="" fallback={<span>No description</span>} />
        <UntrustedText text="abcdefghij" maxChars={4} as="span" />
      </>,
    );
    expect(screen.getByText("No description")).toBeInTheDocument();
    expect(screen.getByText("abcd…").tagName).toBe("SPAN");
  });
});

describe("ExternalLink", () => {
  it("opens http(s) in a new tab, without opener or referrer, and says so", () => {
    renderWithProviders(
      <ExternalLink href="https://jobs.example.com/1">View posting</ExternalLink>,
    );
    const link = screen.getByRole("link", { name: /View posting.*opens in new tab/ });
    expect(link).toHaveAttribute("href", "https://jobs.example.com/1");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it.each([
    "javascript:alert(1)",
    "data:text/html,<script>alert(1)</script>",
    "vbscript:msgbox(1)",
    "file:///etc/passwd",
    "//evil.example",
    "https://bank.example@evil.example/",
    "",
  ])("renders %j as plain text, not a link", (href) => {
    renderWithProviders(<ExternalLink href={href}>View posting</ExternalLink>);
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("View posting").tagName).toBe("SPAN");
  });

  it("uses the host as link text when none is given", () => {
    renderWithProviders(<ExternalLink href="https://www.example.com/a/b" />);
    expect(screen.getByRole("link", { name: /example\.com/ })).toBeInTheDocument();
  });
});

describe("EvidenceList", () => {
  it("shows each quote with its document and passage id, as text", () => {
    renderWithProviders(
      <EvidenceList
        items={[
          {
            id: "cv#4",
            source: "cv_2026.pdf",
            snippet: "Led <b>five</b> engineers",
            relevance: 0.82,
          },
          { id: "cv#9", source: "cv_2026.pdf", snippet: "Kotlin, 6 years" },
        ]}
      />,
    );
    const list = screen.getByRole("list", { name: "Evidence" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(2);
    expect(within(items[0]!).getByText("Led <b>five</b> engineers")).toBeInTheDocument();
    expect(items[0]).toHaveTextContent("cv_2026.pdf");
    expect(items[0]).toHaveTextContent("cv#4");
    expect(items[0]).toHaveTextContent("82% match");
    expect(list.querySelector("b")).toBeNull();
  });

  it("says so when there is no evidence", () => {
    renderWithProviders(<EvidenceList items={[]} emptyText="Nothing in your CV supports this." />);
    expect(screen.getByText("Nothing in your CV supports this.")).toBeInTheDocument();
    expect(screen.queryByRole("list")).toBeNull();
  });
});

describe("ErrorAlert", () => {
  const retryable = new ApiError({
    code: "llm_timeout",
    message: "The model took too long.",
    status: 504,
    retryable: true,
  });
  const invalid = new ApiError({
    code: "invalid_input",
    message: "Please check the form.",
    status: 422,
    fields: { email: "Enter a valid email address." },
  });

  it("renders nothing without an error", () => {
    const { container } = renderWithProviders(<ErrorAlert error={null} />);
    expect(container.querySelector("[role=alert]")).toBeNull();
  });

  it("shows the message and Retry when retrying can help", async () => {
    const onRetry = vi.fn();
    renderWithProviders(<ErrorAlert error={retryable} onRetry={onRetry} />);
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("The model took too long.");
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("shows field errors with their labels and no Retry when retrying cannot help", () => {
    renderWithProviders(
      <ErrorAlert error={invalid} onRetry={() => {}} fieldLabels={{ email: "Email" }} />,
    );
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Email: Enter a valid email address.");
    expect(within(alert).queryByRole("button")).toBeNull();
  });

  it("never shows the text of an unexpected exception", () => {
    renderWithProviders(
      <ErrorAlert error={new Error("TypeError: x is undefined at chunk-3.js:1")} />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Something went wrong. Please try again.");
    expect(screen.getByRole("alert")).not.toHaveTextContent("chunk-3");
  });
});

describe("EmptyState and PageHeader", () => {
  it("give a page one h1, an explanation and one primary action", () => {
    renderWithProviders(
      <>
        <PageHeader title="Board" description="Every application and where it stands." />
        <EmptyState
          title="No applications yet"
          description="Save a role and it appears here."
          action={<Button>Find jobs</Button>}
        />
      </>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Board" })).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 2, name: "No applications yet" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Save a role and it appears here.")).toBeInTheDocument();
    expect(screen.getAllByRole("button")).toHaveLength(1);
  });
});

describe("StatusBadge", () => {
  it("uses one label per board stage, workflow state and data origin", () => {
    renderWithProviders(
      <>
        <StatusBadge kind="stage" value="saved" />
        <StatusBadge kind="stage" value="applied" />
        <StatusBadge kind="stage" value="interview" />
        <StatusBadge kind="stage" value="offer" />
        <StatusBadge kind="stage" value="rejected" />
        <StatusBadge kind="workflow" value="needs_review" />
        <StatusBadge kind="workflow" value="running" />
        <StatusBadge kind="workflow" value="failed" />
        <StatusBadge kind="workflow" value="done" />
        <StatusBadge kind="origin" value="fixture" />
        <StatusBadge kind="origin" value="live" />
      </>,
    );
    for (const label of [
      "Saved",
      "Applied",
      "Interview",
      "Offer",
      "Rejected",
      "Needs your review",
      "Running",
      "Failed",
      "Done",
      "Fixture data",
      "Live",
    ]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
  });
});

describe("SideBySideDiff", () => {
  it("marks removed and added words and names its buttons after the subject", async () => {
    const onAccept = vi.fn();
    const onReject = vi.fn();
    const { container } = renderWithProviders(
      <SideBySideDiff
        subject="Summary"
        original="Led a team of five"
        proposed="Led a team of eight"
        onAccept={onAccept}
        onReject={onReject}
      />,
    );
    expect(screen.getByRole("region", { name: "Proposed change to Summary" })).toBeInTheDocument();
    expect(container.querySelector("del")?.textContent).toBe("five");
    expect(container.querySelector("ins")?.textContent).toBe("eight");
    expect(screen.getByText("1 word removed, 1 word added")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Accept change to Summary" }));
    await userEvent.click(screen.getByRole("button", { name: "Reject change to Summary" }));
    expect(onAccept).toHaveBeenCalledTimes(1);
    expect(onReject).toHaveBeenCalledTimes(1);
  });

  it("shows the decision and renders hostile text as text", () => {
    const { container } = renderWithProviders(
      <SideBySideDiff
        subject="bullet 2"
        original="<script>alert(1)</script>"
        proposed="<script>alert(1)</script> safe"
        decision="accepted"
        onAccept={() => {}}
        onReject={() => {}}
      />,
    );
    expect(container.querySelector("script")).toBeNull();
    expect(screen.getByRole("button", { name: "Accept change to bullet 2" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: "Reject change to bullet 2" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(screen.getByText("Accepted")).toBeInTheDocument();
  });

  it("cannot accept a proposal that changes nothing", () => {
    renderWithProviders(
      <SideBySideDiff subject="Summary" original="same" proposed="same" onAccept={() => {}} />,
    );
    expect(screen.getByRole("button", { name: "Accept change to Summary" })).toBeDisabled();
    expect(screen.getByText("No changes")).toBeInTheDocument();
  });
});

describe("CompanyLogo", () => {
  it("takes the first letters of the name, skipping legal forms", () => {
    expect(companyInitials("Kontor Bank AG")).toBe("KB");
    expect(companyInitials("Wellenreiter Mode SE")).toBe("WM");
    expect(companyInitials("Tidewater Labs")).toBe("TL");
    expect(companyInitials("Nordlicht")).toBe("N");
    expect(companyInitials("Brückenbau Systems GmbH")).toBe("BS");
    expect(companyInitials("(Ölwerk) GmbH & Co. KG")).toBe("Ö");
    expect(companyInitials("")).toBe("?");
    expect(companyInitials(null)).toBe("?");
  });

  it("tints the same name the same way and keeps neutral for an unknown employer", () => {
    expect(companyTone("Kontor Bank AG")).toBe(companyTone("kontor bank ag"));
    expect(companyTone(null)).toBe("neutral");
    expect(companyTone("Tidewater Labs")).not.toBe("neutral");
  });

  it("is decorative: the name is written next to it", () => {
    const { container } = renderWithProviders(<CompanyLogo name="Tidewater Labs" />);
    const logo = container.querySelector("[data-testid='company-logo']");
    expect(logo).toHaveAttribute("aria-hidden", "true");
    expect(logo?.querySelector("[data-initials]")).toHaveAttribute("data-initials", "TL");
  });
});

describe("FilterMenu and SortMenu", () => {
  it("opens a labelled filter panel, shows the active count and clears", async () => {
    const onClear = vi.fn();
    renderWithProviders(
      <FilterMenu title="Filter applications" activeCount={1} onClear={onClear}>
        <input type="checkbox" aria-label="Only waiting" defaultChecked />
      </FilterMenu>,
    );
    const chip = screen.getByRole("button", { name: "Filter, 1 active" });
    await userEvent.click(chip);
    const panel = await screen.findByRole("dialog", { name: "Filter applications" });
    expect(within(panel).getByRole("checkbox", { name: "Only waiting" })).toBeChecked();
    await userEvent.click(within(panel).getByRole("button", { name: "Clear filters" }));
    expect(onClear).toHaveBeenCalledTimes(1);
  });

  it("offers the sort choices as radio buttons and names the current one", async () => {
    const onChange = vi.fn();
    renderWithProviders(
      <SortMenu
        options={[
          { value: "date", label: "Newest first" },
          { value: "company", label: "Company (A to Z)" },
        ]}
        value="date"
        onChange={onChange}
      />,
    );
    await userEvent.click(screen.getByRole("button", { name: "Sort: Newest first" }));
    const panel = await screen.findByRole("dialog", { name: "Sort by" });
    expect(within(panel).getByRole("radio", { name: "Newest first" })).toBeChecked();
    await userEvent.click(within(panel).getByRole("radio", { name: "Company (A to Z)" }));
    expect(onChange).toHaveBeenCalledWith("company");
  });
});

describe("SplitView", () => {
  // The test window is narrow (matchMedia answers false): one pane at a time.
  it("on a narrow screen shows the detail alone, and Back returns to the list item", async () => {
    const onBack = vi.fn();
    const { rerender } = renderWithProviders(
      <SplitView
        listLabel="Results"
        detailLabel="Selected"
        selectedKey={null}
        onBack={onBack}
        list={
          <button type="button" data-split-key="a">
            Item A
          </button>
        }
        detail={null}
      />,
    );
    const list = screen.getByRole("region", { name: "Results" });
    expect(list).toBeVisible();
    // A hidden pane has no role to find; it is there, and hidden.
    expect(document.querySelector('section[aria-label="Selected"]')).not.toBeVisible();

    rerender(
      <SplitView
        listLabel="Results"
        detailLabel="Selected"
        selectedKey="a"
        onBack={onBack}
        list={
          <button type="button" data-split-key="a">
            Item A
          </button>
        }
        detail={<p>Details of A</p>}
      />,
    );
    const detail = screen.getByRole("region", { name: "Selected" });
    expect(detail).toHaveTextContent("Details of A");
    expect(detail).toHaveFocus();
    expect(list).not.toBeVisible();
    await userEvent.click(within(detail).getByRole("button", { name: "Back to the list" }));
    expect(onBack).toHaveBeenCalledTimes(1);

    rerender(
      <SplitView
        listLabel="Results"
        detailLabel="Selected"
        selectedKey={null}
        onBack={onBack}
        list={
          <button type="button" data-split-key="a">
            Item A
          </button>
        }
        detail={null}
      />,
    );
    expect(screen.getByRole("button", { name: "Item A" })).toHaveFocus();
  });
});

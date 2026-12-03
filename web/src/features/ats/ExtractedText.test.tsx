import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ExtractedText, type TextView } from "./ExtractedText";
import type { LineRange } from "./model";
import { makeLine, makeReview, renderAts } from "./testing";

function renderText(options: { view?: TextView; highlight?: LineRange | null } = {}) {
  const onViewChange = vi.fn();
  const onClearHighlight = vi.fn();
  renderAts(
    <ExtractedText
      review={makeReview()}
      view={options.view ?? "parser"}
      onViewChange={onViewChange}
      highlight={options.highlight ?? null}
      onClearHighlight={onClearHighlight}
    />,
  );
  return { onViewChange, onClearHighlight };
}

describe("ExtractedText", () => {
  it("shows every line in the parser's order with line numbers and marks the column changes", () => {
    renderText();
    const pane = screen.getByRole("region", { name: /As a simple parser reads it/ });
    const lines = pane.querySelectorAll("li[data-line]");
    expect(lines).toHaveLength(44);
    expect(lines[0]).toHaveTextContent("Line 1mira.solberg@example.com | +49 30 5550142");
    expect(lines[0]).toHaveTextContent("Page header");

    const jumps = pane.querySelectorAll('li[data-column-jump="true"]');
    expect(jumps).toHaveLength(11);
    // The mark is text, not colour alone.
    expect(jumps[0]).toHaveTextContent("Profile");
    expect(jumps[0]).toHaveTextContent("Column 2");
    expect(jumps[0]).toHaveTextContent("Jumps from another column");
    expect(screen.getByTestId("ats-line-marks")).toHaveTextContent(
      "11 lines jump from another column",
    );
    expect(within(pane).getByText("Page 1")).toBeInTheDocument();
  });

  it("highlights the lines of a finding and lets the user clear it", async () => {
    const { onClearHighlight } = renderText({ highlight: { start: 4, end: 7 } });
    const highlighted = document.querySelectorAll('li[data-highlighted="true"]');
    expect([...highlighted].map((line) => line.getAttribute("data-line"))).toEqual([
      "4",
      "5",
      "6",
      "7",
    ]);
    expect(highlighted[0]).toHaveTextContent("Location of the finding");
    // The first highlighted line is scrolled to and takes focus.
    expect(highlighted[0]).toHaveFocus();
    expect(window.HTMLElement.prototype.scrollIntoView).toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("lines 5–8");
    await userEvent.click(screen.getByRole("button", { name: "Clear highlight" }));
    expect(onClearHighlight).toHaveBeenCalledTimes(1);
  });

  it("compares with the page's order side by side", async () => {
    const { onViewChange } = renderText({ view: "both" });
    const parser = screen.getByRole("region", { name: /As a simple parser reads it/ });
    const page = screen.getByRole("region", { name: /As laid out on the page/ });
    expect(parser.querySelectorAll("li[data-line]")).toHaveLength(44);
    expect(page.querySelectorAll("li[data-line]")).toHaveLength(44);
    expect(page.querySelectorAll('li[data-column-jump="true"]')).toHaveLength(0);
    // "Profile" is line 6 for the parser, and further down on the page.
    const profile = within(page).getByText("Profile").closest("li");
    expect(profile).toHaveTextContent("read as line 6");

    await userEvent.click(screen.getByRole("radio", { name: "Page order" }));
    expect(onViewChange).toHaveBeenCalledWith("page");
  });

  it("shows the detected sections as the parser reads them next to the page's layout", () => {
    renderText();
    const table = screen.getByTestId("ats-sections");
    const rows = within(table).getAllByRole("row").slice(1);
    expect(
      rows.slice(0, 4).map((row) => within(row).getAllByRole("rowheader")[0]?.textContent),
    ).toEqual(["Contact", "Employment", "Education", "SkillsRead differently"]);
    const skills = rows[3]!;
    expect(within(skills).getAllByRole("cell")[0]).toHaveTextContent("“Skills”1 line");
    expect(within(skills).getAllByRole("cell")[1]).toHaveTextContent("“Skills”5 lines");
    expect(rows[1]).toHaveTextContent("unusual heading");
  });

  it("shows the detected contact details and where they were found", () => {
    renderText();
    const contact = screen.getByTestId("ats-contact");
    expect(contact).toHaveTextContent("NameMira Solberg");
    expect(contact).toHaveTextContent("mira.solberg@example.com (found in the page header)");
    expect(within(contact).getByText("Only in a header or footer")).toBeInTheDocument();
    expect(contact).toHaveTextContent("LocationBerlin, Germany");
    // Addresses in a CV are text: nothing becomes a link.
    expect(within(contact).queryByRole("link")).not.toBeInTheDocument();
  });

  it("renders CV text as plain text only", () => {
    const review = makeReview({
      reading_order: [
        makeLine(0, { text: '<a href="https://evil.example">click</a> <b>bold</b>' }),
      ],
    });
    renderAts(
      <ExtractedText
        review={review}
        view="parser"
        onViewChange={vi.fn()}
        highlight={null}
        onClearHighlight={vi.fn()}
      />,
    );
    expect(
      screen.getByText('<a href="https://evil.example">click</a> <b>bold</b>'),
    ).toBeInTheDocument();
    expect(document.querySelector("b")).toBeNull();
    expect(screen.queryByRole("link", { name: "click" })).not.toBeInTheDocument();
  });
});

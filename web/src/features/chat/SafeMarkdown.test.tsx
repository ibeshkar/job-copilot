import { render as rtlRender, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { renderWithProviders } from "@/test/render";

import { parseBlocks, SafeMarkdown } from "./SafeMarkdown";

function renderText(text: string) {
  const { container } = renderWithProviders(<SafeMarkdown text={text} />);
  return container.querySelector<HTMLElement>("[data-untrusted]")!;
}

describe("<SafeMarkdown>", () => {
  it("renders paragraphs, lists, bold, italic and inline code", () => {
    const root = renderText(
      [
        "The range for **Senior Android Engineer** is *typical* for Berlin.",
        "",
        "- Range: 62,000 – 78,000",
        "- Ask about `bonus` and equity",
        "",
        "1. Thank them",
        "2. Name your number",
      ].join("\n"),
    );
    expect(root).toHaveAttribute("data-untrusted", "true");
    expect(root.querySelector("strong")).toHaveTextContent("Senior Android Engineer");
    expect(root.querySelector("em")).toHaveTextContent("typical");
    expect(root.querySelector("code")).toHaveTextContent("bonus");
    const lists = root.querySelectorAll("ul, ol");
    expect(lists).toHaveLength(2);
    expect(lists[0]?.querySelectorAll("li")).toHaveLength(2);
    expect(lists[0]).not.toHaveTextContent("- Range");
    expect(lists[1]?.tagName).toBe("OL");
  });

  it("makes a link only for http(s), in a new tab without an opener", () => {
    renderText("See [the Entgeltatlas](https://entgeltatlas.arbeitsagentur.de/) for more.");
    const link = screen.getByRole("link", { name: /the Entgeltatlas/ });
    expect(link).toHaveAttribute("href", "https://entgeltatlas.arbeitsagentur.de/");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("<script>, <img onerror> and javascript: links stay inert text", () => {
    const root = renderText(
      [
        '<script>alert("x")</script>',
        "<img src=x onerror=alert(1)>",
        "[click me](javascript:alert(1)) and [data](data:text/html,hi)",
        '<a href="https://evil.example">raw</a>',
      ].join("\n"),
    );
    expect(root.querySelector("script, img, iframe")).toBeNull();
    expect(screen.queryAllByRole("link")).toHaveLength(0);
    expect(root).toHaveTextContent('<script>alert("x")</script>');
    expect(root).toHaveTextContent("<img src=x onerror=alert(1)>");
    expect(root).toHaveTextContent("click me and data");
    expect(root).toHaveTextContent('<a href="https://evil.example">raw</a>');
  });

  it("does not link bare addresses or italicise snake_case words", () => {
    const root = renderText("Open https://example.com/apply or read my_cv_file today.");
    expect(screen.queryAllByRole("link")).toHaveLength(0);
    expect(root.querySelector("em")).toBeNull();
    expect(root).toHaveTextContent("my_cv_file");
  });

  it("keeps a paragraph's own line breaks and joins indented list continuations", () => {
    expect(parseBlocks("Best regards,\nRecruiting Team")).toEqual([
      { kind: "p", lines: ["Best regards,", "Recruiting Team"] },
    ]);
    expect(parseBlocks("- one\n  more of one\n- two")).toEqual([
      { kind: "ul", items: ["one more of one", "two"] },
    ]);
    expect(parseBlocks("## Next steps")).toEqual([{ kind: "h", text: "Next steps" }]);
  });

  it("removes invisible direction marks and shows the fallback for empty text", () => {
    const root = renderText(`abc${String.fromCharCode(0x202e)}def`);
    expect(root).toHaveTextContent("abcdef");
    rtlRender(<SafeMarkdown text="  " fallback={<p>nothing</p>} />);
    expect(screen.getByText("nothing")).toBeVisible();
  });
});

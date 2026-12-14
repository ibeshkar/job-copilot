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

  it("links a bare http(s) address by its site name, without the sentence's punctuation", () => {
    const root = renderText(
      "Open https://www.example.com/apply, or see (https://gehalt.example/senior-android). " +
        "Also HTTPS://Jobs.Example/x. Read my_cv_file today.",
    );
    const links = screen.getAllByRole("link");
    expect(links.map((link) => link.getAttribute("href"))).toEqual([
      "https://www.example.com/apply",
      "https://gehalt.example/senior-android",
      "https://jobs.example/x",
    ]);
    expect(links[0]).toHaveTextContent(/^example\.com/);
    expect(links[1]).toHaveTextContent(/^gehalt\.example/);
    expect(links[2]).toHaveTextContent(/^jobs\.example/);
    for (const link of links) {
      expect(link).toHaveAttribute("target", "_blank");
      expect(link).toHaveAttribute("rel", "noopener noreferrer");
    }
    // The sentence keeps its own punctuation and brackets; the full address is not shown.
    expect(root).toHaveTextContent("Open example.com");
    expect(root).toHaveTextContent(/\(gehalt\.example.*\)\./);
    expect(root).not.toHaveTextContent("/senior-android");
    expect(root.querySelector("em")).toBeNull();
    expect(root).toHaveTextContent("my_cv_file");
  });

  it("never nests links and keeps an address with a user name as text", () => {
    const root = renderText(
      "[https://a.example/one](https://b.example/two) and https://bank.example@evil.example/login",
    );
    const links = screen.getAllByRole("link");
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", "https://b.example/two");
    expect(root.querySelectorAll("a a")).toHaveLength(0);
    expect(root).toHaveTextContent("https://bank.example@evil.example/login");
  });

  it.each([
    ["mixed-case javascript:", "[click](JaVaScRiPt:alert(1))", "JaVaScRiPt:alert(1)"],
    ["javascript: with spaces", "[click]( javascript:alert(1))", null],
    ["data:", "[click](data:text/html;base64,PHNjcmlwdD4=)", "data:text/html;base64,PHNjcmlwdD4="],
    ["vbscript:", "[click](VBScript:msgbox(1))", "VBScript:msgbox(1)"],
    ["protocol-relative //", "[click](//evil.example/x)", "//evil.example/x"],
  ])("a %s link is inert text", (_name, markdown, bare) => {
    const root = renderText(`${markdown} and ${bare ?? "nothing"} as a bare word`);
    expect(screen.queryAllByRole("link")).toHaveLength(0);
    expect(root.querySelector("a, script, iframe, img")).toBeNull();
    expect(root).toHaveTextContent("click");
    if (bare) expect(root).toHaveTextContent(bare);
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

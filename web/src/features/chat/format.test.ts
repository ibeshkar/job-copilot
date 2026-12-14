import { describe, expect, it } from "vitest";

import {
  argEntries,
  argSummary,
  readableArgEntries,
  asBoardStage,
  asJobId,
  describeToolResult,
  describeUrl,
  explainFailure,
  splitUrl,
  summaryWithoutUrl,
} from "./format";

describe("splitUrl", () => {
  it.each([
    [
      "https://jobs.example.com/postings/42?ref=mail",
      "https://",
      "jobs.example.com",
      "/postings/42?ref=mail",
    ],
    ["http://example.com", "http://", "example.com", ""],
    ["https://example.com:8443/a#b", "https://", "example.com", ":8443/a#b"],
    ["https://bank.example@evil.example/login", "https://bank.example@", "evil.example", "/login"],
    ["https://user:pw@evil.example:99/x", "https://user:pw@", "evil.example", ":99/x"],
    ["https://[2001:db8::1]:8080/x", "https://", "[2001:db8::1]", ":8080/x"],
    ["HTTPS://Example.COM/Path", "HTTPS://", "Example.COM", "/Path"],
    ["not a url", "not a url", "", ""],
  ])("splits %s by position without changing it", (url, before, host, after) => {
    const parts = splitUrl(url);
    expect(parts).toEqual({ before, host, after });
    expect(parts.before + parts.host + parts.after).toBe(url);
  });
});

describe("describeUrl", () => {
  it("shows an ordinary https address exactly, with no cautions", () => {
    const url = "https://jobs.example.com/postings/42?ref=mail&utm=model";
    const shown = describeUrl(url);
    expect(shown.text).toBe(url);
    expect(shown.host).toBe("jobs.example.com");
    expect(shown.cautions).toEqual([]);
  });

  it("warns about http, a user-name part, numeric hosts and encoded names", () => {
    expect(describeUrl("http://example.com/").cautions.join(" ")).toMatch(/not encrypted/);
    const spoof = describeUrl("https://bank.example@evil.example/login");
    expect(spoof.host).toBe("evil.example");
    expect(spoof.cautions.join(" ")).toMatch(/The site is evil\.example/);
    expect(describeUrl("https://192.168.1.10/admin").cautions.join(" ")).toMatch(/numeric address/);
    expect(describeUrl("https://xn--pple-43d.com/").cautions.join(" ")).toMatch(/encoded letters/);
    expect(describeUrl("jobs.example.com/1").cautions.join(" ")).toMatch(/complete web address/);
  });

  it("writes hidden characters out instead of dropping them", () => {
    const shown = describeUrl("https://example.com/a\u202Eb\u200Bc");
    expect(shown.text).toBe("https://example.com/a⟦U+202E⟧b⟦U+200B⟧c");
    expect(shown.cautions.join(" ")).toMatch(/cannot normally see/);
  });
});

describe("summaryWithoutUrl", () => {
  it("removes the address from the end of the server's summary", () => {
    const url = "https://jobs.example.com/1";
    expect(summaryWithoutUrl(`Open this link and read the job posting: ${url}`, url)).toBe(
      "Open this link and read the job posting",
    );
    expect(summaryWithoutUrl("Open a link", url)).toBe("Open a link");
    expect(summaryWithoutUrl("Open a link", "")).toBe("Open a link");
  });
});

describe("tool arguments", () => {
  it("lists arguments as plain text and leaves empty ones out", () => {
    const args = { company: "Lumen Health", k: 5, remote_only: true, focus: null, note: "" };
    expect(argEntries(args)).toEqual([
      { name: "company", value: "Lumen Health" },
      { name: "k", value: "5" },
      { name: "remote only", value: "true" },
    ]);
    expect(argSummary(args)).toBe("company: Lumen Health · k: 5 · remote only: true");
    expect(argSummary({})).toBe("");
    expect(argEntries({ filter: { a: 1 } })).toEqual([{ name: "filter", value: '{"a":1}' }]);
  });

  it("keeps only the words a tool was asked for: no ids, switches, numbers or objects", () => {
    expect(
      readableArgEntries({
        job_id: "6",
        thread_ids: "a,b",
        refresh: false,
        k: 5,
        filter: { a: 1 },
        company: "Lumen Health",
        city_or_region: "Berlin",
        idea: "kept: ends in id only as a word part",
      }),
    ).toEqual([
      { name: "company", value: "Lumen Health" },
      { name: "city or region", value: "Berlin" },
      { name: "idea", value: "kept: ends in id only as a word part" },
    ]);
    expect(readableArgEntries(null)).toEqual([]);
  });

  it("cuts a very long value", () => {
    const [entry] = argEntries({ text: "x".repeat(1000) });
    expect(entry?.value.length).toBeLessThanOrEqual(301);
    expect(entry?.value.endsWith("…")).toBe(true);
  });
});

describe("describeToolResult", () => {
  it("reads a result as done", () => {
    expect(describeToolResult("[1] Lumen Health builds AI for clinics.")).toEqual({
      outcome: "done",
      status: "Done",
      text: "[1] Lumen Health builds AI for clinics.",
    });
  });

  it("reads a refusal or failure with its reason", () => {
    const view = describeToolResult(
      "Tool error: I won't open that link: it contains personal details or free text.",
    );
    expect(view.outcome).toBe("not_done");
    expect(view.status).toBe("Not carried out");
    expect(view.text).toBe("I won't open that link: it contains personal details or free text.");
  });

  it("reads a declined action and an action skipped with it", () => {
    for (const text of [
      "The user declined this action. Don't try it again unless they ask.",
      "Not run, because the user declined an action in the same step.",
    ]) {
      expect(describeToolResult(text).outcome).toBe("declined");
    }
  });

  it("explains a missing result from the state of the turn", () => {
    expect(describeToolResult("", { awaitingApproval: true }).outcome).toBe("waiting");
    expect(describeToolResult("", { running: true }).outcome).toBe("running");
    expect(describeToolResult(null).outcome).toBe("no_result");
  });
});

describe("board values from tool arguments", () => {
  it("accepts only known stages and positive whole job numbers", () => {
    expect(asBoardStage("Applied")).toBe("applied");
    expect(asBoardStage("hired")).toBeNull();
    expect(asBoardStage(3)).toBeNull();
    expect(asJobId(3)).toBe(3);
    expect(asJobId("12")).toBe(12);
    expect(asJobId(-1)).toBeNull();
    expect(asJobId("3; drop")).toBeNull();
    expect(asJobId(1.5)).toBeNull();
  });
});

describe("explainFailure", () => {
  it("explains known codes and falls back for unknown ones", () => {
    expect(explainFailure("budget_exceeded").what).toMatch(/limit for one answer/);
    expect(explainFailure("deadline_exceeded").what).toMatch(/longer than allowed/);
    expect(explainFailure("ai_service_unavailable").what).toMatch(/did not answer/);
    expect(explainFailure("something_new").what).toBe("The answer did not finish.");
    expect(explainFailure(null).otherwise).toBe("Send the message again.");
  });
});

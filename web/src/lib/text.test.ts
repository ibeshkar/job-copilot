// Tests for the small text helpers: URLs, untrusted text, diff, upload rules, ids.
import { describe, expect, it } from "vitest";

import { describeDiff, wordDiff } from "./diff";
import {
  ACCEPT_CV,
  ACCEPT_DOCUMENTS,
  MAX_DOCUMENT_BYTES,
  describeAccept,
  describeLimits,
  formatBytes,
  rejectionMessage,
} from "./files";
import { randomId } from "./ids";
import { sanitizeUntrustedText } from "./untrusted";
import { parseHttpUrl } from "./url";

describe("parseHttpUrl", () => {
  it("accepts http and https", () => {
    expect(parseHttpUrl("https://www.example.com/jobs/1?a=b")).toEqual({
      href: "https://www.example.com/jobs/1?a=b",
      host: "example.com",
    });
    expect(parseHttpUrl("  http://example.com  ")?.href).toBe("http://example.com/");
  });

  it.each([
    ["javascript:", "javascript:alert(1)"],
    ["javascript: with whitespace", " java\nscript:alert(1)"],
    ["data:", "data:text/html,<script>alert(1)</script>"],
    ["file:", "file:///etc/passwd"],
    ["mailto:", "mailto:a@example.com"],
    ["protocol-relative", "//example.com"],
    ["relative path", "/board"],
    ["credentials in the URL", "https://bank.example@evil.example/"],
    ["user and password", "https://user:pw@example.com/"],
    ["no host", "https://"],
    ["empty", ""],
    ["null", null],
  ])("refuses %s", (_name, value) => {
    expect(parseHttpUrl(value)).toBeNull();
  });
});

describe("sanitizeUntrustedText", () => {
  it("keeps markup as plain characters (escaping is React's job)", () => {
    const html = '<img src=x onerror="alert(1)"> [link](javascript:alert(1))';
    expect(sanitizeUntrustedText(html)).toBe(html);
  });

  it("removes control and bidi override characters, keeps tabs and new lines", () => {
    const text = "safe‮evil⁦x⁩\u0000\u0007\u009F\tend\r\nnext\rlast";
    expect(sanitizeUntrustedText(text)).toBe("safeevilx\tend\nnext\nlast");
  });

  it("cuts by characters, not by UTF-16 units", () => {
    expect(sanitizeUntrustedText("😀😀😀😀", { maxChars: 2 })).toBe("😀😀…");
    expect(sanitizeUntrustedText("short", { maxChars: 10 })).toBe("short");
  });

  it("returns an empty string for nothing", () => {
    expect(sanitizeUntrustedText(null)).toBe("");
    expect(sanitizeUntrustedText(undefined)).toBe("");
  });
});

describe("wordDiff", () => {
  it("splits a change into what each side shows", () => {
    const diff = wordDiff("Led a team of five", "Led a team of eight engineers");
    expect(diff.original.map((s) => s.text).join("")).toBe("Led a team of five");
    expect(diff.proposed.map((s) => s.text).join("")).toBe("Led a team of eight engineers");
    expect(diff.original.filter((s) => s.kind === "removed").map((s) => s.text.trim())).toEqual([
      "five",
    ]);
    expect(diff.proposed.some((s) => s.kind === "added" && s.text.includes("eight"))).toBe(true);
    expect(diff.removedWords).toBe(1);
    expect(diff.addedWords).toBe(2);
    expect(describeDiff(diff)).toBe("1 word removed, 2 words added");
  });

  it("reports identical texts", () => {
    const diff = wordDiff("same", "same");
    expect(diff.identical).toBe(true);
    expect(describeDiff(diff)).toBe("No changes");
  });
});

describe("upload rules", () => {
  const limits = { accept: ACCEPT_CV, maxSizeBytes: MAX_DOCUMENT_BYTES, maxFiles: 1 };

  it("describes what may be uploaded", () => {
    expect(describeAccept(ACCEPT_DOCUMENTS)).toBe("PDF, DOCX, MD, TXT");
    expect(describeLimits(limits)).toBe("PDF or DOCX, up to 5 MB.");
    expect(describeLimits({ ...limits, maxFiles: 10 })).toBe(
      "PDF or DOCX, up to 5 MB each, at most 10 files.",
    );
  });

  it("formats sizes for people", () => {
    expect(formatBytes(1)).toBe("1 byte");
    expect(formatBytes(640 * 1024)).toBe("640 KB");
    expect(formatBytes(1.5 * 1024 * 1024)).toBe("1.5 MB");
  });

  it("explains each refusal in plain words", () => {
    expect(rejectionMessage("file-too-large", limits)).toBe("Too large. The limit is 5 MB.");
    expect(rejectionMessage("file-invalid-type", limits)).toBe(
      "Not a supported type. Use PDF or DOCX.",
    );
    expect(rejectionMessage("too-many-files", limits)).toBe("Only one file can be added here.");
    expect(rejectionMessage("something-new", limits)).toBe("This file can't be used.");
  });
});

describe("randomId", () => {
  it("returns distinct version 4 UUIDs", () => {
    const pattern = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
    const a = randomId();
    const b = randomId();
    expect(a).toMatch(pattern);
    expect(a).not.toBe(b);
  });

  it("works without crypto.randomUUID (plain-http LAN install)", () => {
    const original = globalThis.crypto.randomUUID;
    Object.defineProperty(globalThis.crypto, "randomUUID", {
      value: undefined,
      configurable: true,
    });
    try {
      expect(randomId()).toMatch(
        /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
      );
    } finally {
      Object.defineProperty(globalThis.crypto, "randomUUID", {
        value: original,
        configurable: true,
      });
    }
  });
});

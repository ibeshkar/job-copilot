// The board's sideways scroll hint: which edges hide columns, and how far one press scrolls.
import { describe, expect, it } from "vitest";

import { scrollEdges, scrollStep } from "./BoardColumns";

describe("scrollEdges", () => {
  it("shows nothing when every column fits", () => {
    expect(scrollEdges({ scrollLeft: 0, clientWidth: 1200, scrollWidth: 1200 })).toEqual({
      before: false,
      after: false,
    });
  });

  it("marks the right edge at the start of a row that overflows", () => {
    expect(scrollEdges({ scrollLeft: 0, clientWidth: 952, scrollWidth: 1208 })).toEqual({
      before: false,
      after: true,
    });
  });

  it("marks both edges in the middle and only the left one at the end", () => {
    expect(scrollEdges({ scrollLeft: 100, clientWidth: 952, scrollWidth: 1208 })).toEqual({
      before: true,
      after: true,
    });
    expect(scrollEdges({ scrollLeft: 256, clientWidth: 952, scrollWidth: 1208 })).toEqual({
      before: true,
      after: false,
    });
  });

  it("ignores sub-pixel rounding at either end", () => {
    expect(scrollEdges({ scrollLeft: 0.5, clientWidth: 952, scrollWidth: 952.6 })).toEqual({
      before: false,
      after: false,
    });
  });
});

describe("scrollStep", () => {
  it("scrolls the visible width less one column, at least one column", () => {
    expect(scrollStep(952)).toBe(664);
    expect(scrollStep(400)).toBe(288);
  });
});

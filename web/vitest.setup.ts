// Test environment for component tests: jest-dom matchers and the browser APIs that jsdom
// lacks but Mantine needs.
import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(() => {
  // Tests marked `@vitest-environment node` (server code) have no window.
  if (typeof window === "undefined") return;
  cleanup();
  window.sessionStorage.clear();
  window.localStorage.clear();
});

if (typeof window !== "undefined") {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    }),
  });

  class ResizeObserverStub {
    observe(): void {}
    unobserve(): void {}
    disconnect(): void {}
  }
  window.ResizeObserver = window.ResizeObserver ?? ResizeObserverStub;
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
}

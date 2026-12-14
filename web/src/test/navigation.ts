// What: a fake of Next's `next/navigation` for component tests whose state lives in the
//       address (`?search=…&listing=…`): `router.replace` / `push` change the search params
//       and re-render every component that reads them.
// Why: Find jobs keeps the open search and role in the URL; its tests must see a click change
//      the address and the screen follow, without a real Next router.
// Use:
//   vi.mock("next/navigation", async () => (await import("@/test/navigation")).navigationModule);
//   beforeEach(() => fakeNavigation.reset("/jobs"));

import { useSyncExternalStore } from "react";
import { vi } from "vitest";

type Listener = () => void;

function createFakeNavigation() {
  let pathname = "/";
  let params = new URLSearchParams();
  const listeners = new Set<Listener>();
  const notify = (): void => listeners.forEach((listener) => listener());

  const go = (href: string): void => {
    const url = new URL(href, "http://test.local");
    pathname = url.pathname;
    params = new URLSearchParams(url.search);
    notify();
  };

  const router = {
    push: vi.fn((href: string) => go(href)),
    replace: vi.fn((href: string) => go(href)),
    refresh: vi.fn(),
    back: vi.fn(),
    prefetch: vi.fn(),
  };

  const subscribe = (listener: Listener): (() => void) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  };

  return {
    router,
    /** Start a test at this address. */
    reset(href = "/"): void {
      router.push.mockClear();
      router.replace.mockClear();
      const url = new URL(href, "http://test.local");
      pathname = url.pathname;
      params = new URLSearchParams(url.search);
      notify();
    },
    /** The current address, e.g. "/jobs?search=5&listing=51". */
    href(): string {
      const query = params.toString();
      return query ? `${pathname}?${query}` : pathname;
    },
    navigationModule: {
      useRouter: () => router,
      usePathname: () => useSyncExternalStore(subscribe, () => pathname),
      useSearchParams: () => useSyncExternalStore(subscribe, () => params),
      redirect: vi.fn(),
      notFound: vi.fn(),
    },
  };
}

export const fakeNavigation = createFakeNavigation();
export const navigationModule = fakeNavigation.navigationModule;

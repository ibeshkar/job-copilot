// What: opens a new browser tab for a link that the server has to hand out first.
// Why: "open the posting" and "open the application link" ask the API for the validated link
//      (and the API records the click). Browsers only allow a new tab as the direct result of
//      a click, so the tab is opened at once, empty, and pointed at the link when the answer
//      arrives. The new tab gets no handle on this app (`opener = null`), like
//      `rel="noopener"`, and only an http(s) link is ever opened.
//      If the browser refuses the tab, the card shows the link for a second click instead.
// Used by: ListingCard.tsx.

import { parseHttpUrl } from "@/lib/url";

export interface PendingTab {
  /** Points the tab at `url`. Returns false when there is no tab or the link is not http(s). */
  navigate: (url: string) => boolean;
  /** Closes the still-empty tab (the request failed). */
  close: () => void;
}

export function openPendingTab(): PendingTab {
  let tab: Window | null = null;
  try {
    tab = window.open("about:blank", "_blank");
  } catch {
    tab = null;
  }
  const close = (): void => {
    try {
      tab?.close();
    } catch {
      // the tab is gone already
    }
  };
  return {
    navigate(url) {
      const safe = parseHttpUrl(url);
      if (safe === null || tab === null || tab.closed) {
        close();
        return false;
      }
      try {
        tab.opener = null;
        tab.location.replace(safe.href);
        return true;
      } catch {
        close();
        return false;
      }
    },
    close,
  };
}

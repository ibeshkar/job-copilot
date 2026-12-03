// What: the API's own statement of what a review is and is not, shown as it was sent.
// Why: the screen reports measurements of one file. It must never look like a score, a
//      match percentage or a promise — the wording comes from the server so the web app
//      cannot drift from it.

import { Notice } from "./Notice";

export interface DisclaimerProps {
  text: string | null | undefined;
}

export function Disclaimer({ text }: DisclaimerProps) {
  if (!text) return null;
  return (
    <Notice title="What this review is" data-testid="ats-disclaimer">
      {text}
    </Notice>
  );
}

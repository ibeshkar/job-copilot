// The review of one uploaded CV. The address carries the document id (and, as query
// parameters, the open view), so a refresh shows the same state: everything else is read
// from the API in the browser.

import type { Metadata } from "next";
import { Suspense } from "react";

import { ReviewView } from "@/features/ats/ReviewView";

export const metadata: Metadata = { title: "ATS CV review" };

type Params = Promise<{ documentId: string }>;

export default async function CvReviewDocumentPage({ params }: { params: Params }) {
  const { documentId } = await params;
  return (
    // ReviewView reads the query string (which view is open); Next needs a boundary for that.
    <Suspense fallback={null}>
      <ReviewView documentId={documentId} />
    </Suspense>
  );
}

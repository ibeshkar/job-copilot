// Interview prep: the applications in the Interview stage and their practice interviews.
// Content: src/features/interview/InterviewPrepView.tsx.

import type { Metadata } from "next";

import { InterviewPrepView } from "@/features/interview/InterviewPrepView";

export const metadata: Metadata = { title: "Interview prep" };

export default function InterviewPrepPage() {
  return <InterviewPrepView />;
}

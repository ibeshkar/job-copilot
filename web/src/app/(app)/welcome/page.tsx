// The first-run sequence: profile, CV and documents, writing preferences, first job.
// The content is a client component (src/features/onboarding/WelcomeView.tsx); it reads the
// step from `?step=`, so it sits in a Suspense boundary.

import type { Metadata } from "next";
import { Suspense } from "react";

import { WelcomeView } from "@/features/onboarding/WelcomeView";

export const metadata: Metadata = { title: "Get started" };

export default function WelcomePage() {
  return (
    <Suspense fallback={null}>
      <WelcomeView />
    </Suspense>
  );
}

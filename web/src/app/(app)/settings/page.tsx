// Settings: account, theme, what the server has set up, the model in use and the copilot's
// tool switches. Content: src/features/settings/SettingsView.tsx.

import type { Metadata } from "next";

import { SettingsView } from "@/features/settings/SettingsView";

export const metadata: Metadata = { title: "Settings" };

export default function SettingsPage() {
  return <SettingsView />;
}

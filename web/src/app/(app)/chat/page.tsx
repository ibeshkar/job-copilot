// The Copilot chat page. The content is a client component (src/features/chat): the session
// lives in the browser's cookie and all data comes through the typed API client.

import type { Metadata } from "next";
import { Suspense } from "react";

import { ChatView } from "@/features/chat/ChatView";

export const metadata: Metadata = { title: "Copilot chat" };

export default function ChatPage() {
  return (
    // useSearchParams (the open chat is in the address) needs a Suspense boundary.
    <Suspense fallback={null}>
      <ChatView />
    </Suspense>
  );
}

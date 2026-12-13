// What: the static help texts: how the app works in four steps, the FAQ and the privacy note.
// Why: the API serves only the help bot and the user guide's headings (GET /help); these
//      texts live with the page. They agree with docs/USER_GUIDE.md, which describes this web
//      app.
// Used by: HelpView.tsx.

export interface HelpStep {
  title: string;
  text: string;
  /** Where this step happens. */
  href: string;
  linkLabel: string;
}

export const HOW_IT_WORKS: readonly HelpStep[] = [
  {
    title: "Tell it about you",
    text: "Add your profile, your CV and other documents about your work, and how you like your letters written. In a demo you can use the sample profile instead.",
    href: "/welcome",
    linkLabel: "Get started",
  },
  {
    title: "Check the fit",
    text: "Add a job to the board by pasting its posting. You get a score from 0 to 100, red flags, and for every requirement the passage from your own documents that supports it, or a note that nothing does.",
    href: "/board",
    linkLabel: "Applications",
  },
  {
    title: "Apply honestly",
    text: "Approve, edit or reject each claim about you. The drafts use only what you approved, and a fact check looks for anything else. You edit the drafts and approve the version you send.",
    href: "/board",
    linkLabel: "Applications",
  },
  {
    title: "Practise and track",
    text: "Practise with a mock interview of five questions with feedback, research the company, move the card along the board, and ask the copilot chat about your jobs.",
    href: "/chat",
    linkLabel: "Copilot Chat",
  },
];

export interface FaqItem {
  question: string;
  answer: string;
}

export const FAQ: readonly FaqItem[] = [
  {
    question: "Will the app invent experience I don't have?",
    answer:
      "No. Every statement about you must come from a claim you approved at the claim check. A second AI call checks the drafts, and plain code checks that removed claims and words banned by your writing rules don't appear.",
  },
  {
    question: "Why is my fit score low?",
    answer:
      "Open the job and look at the requirement list: each requirement marked as missing shows that your documents don't mention it. A blocking red flag, for example a required language, caps the score at 40. If you do have the experience, add context at the fit review and check again.",
  },
  {
    question: "How does the app learn my style?",
    answer:
      "When you edit a draft and save it, the app compares the two versions and may learn a rule such as “Avoid the word ‘passionate’”. You can undo it right away on the job's page, or later under Writing rules in Memory.",
  },
  {
    question: "What does the tone setting change?",
    answer:
      "How the app writes for you: new cover letters, chat answers, interview feedback and the help bot. Formal, friendly or concise. Change it under Writing preferences in Memory.",
  },
  {
    question: "Can I continue later?",
    answer:
      "Yes. Every step is saved on the server. Refreshing the page, signing in on another device or a restart of the server brings you back to the same review or interview question, without paying for the same AI step twice.",
  },
  {
    question: "Why can't the app read the link to a job posting?",
    answer:
      "Many job sites block automatic reading. Paste the posting's text instead. A link you add is downloaded only once, from exactly the address you typed, when you start the analysis.",
  },
  {
    question: "How do I move a card without dragging?",
    answer:
      "Every card on the board has a “Move to…” button. It opens a menu of stages and works with the keyboard and on touch screens. After a move you can undo it; the card's details list every move with who made it and why.",
  },
];

export const PRIVACY: readonly string[] = [
  "Your profile, documents, jobs, drafts, chats, interviews and what the app remembers are stored on the server that runs this Job-Copilot, under your account. Other accounts can't see them.",
  "Texts are sent to the AI service, and to the web search service for company research and salary estimates, only while such a step runs. In offline demo mode nothing is sent out: answers come from built-in sample data.",
  "Company logos, if this server has them set up, are loaded by your browser from Logo.dev: it learns your IP address and the employer's web domain, nothing else. They are never loaded in offline demo mode, and you can turn them off in Settings → Appearance; then initials are shown.",
  "Unsaved edits are kept in this browser until you save them, and are removed when you sign out.",
  "Memory (“What I know about you”) shows everything that is stored. You can change or delete each item there, and “Delete all my data” removes everything but the account itself.",
];

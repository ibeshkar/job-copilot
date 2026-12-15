# User guide

Job-Copilot helps you find out whether you really fit a job, prove it with evidence from your
own documents, write an honest application, practise the interview, and keep track of every
application. This guide is also what the help bot on the **Help** page answers from.

> Screenshots show invented demo people (such as Alex Novak) in offline demo mode.

## Starting the app

See the README. The quickest way is the offline demo:
`docker compose -f compose.yaml -f compose.offline.yaml up -d --build`, then open
https://localhost and accept the local certificate once. The README also covers running without
Docker and the real setup with your own keys.

## Accounts

- **Sign in** with your email and password. **Create an account** asks for your name (optional,
  it signs your letters), email and a password of at least 10 characters.
- The first account on a server can always register, and it owns the installation: anything
  stored before accounts existed becomes its data. Later accounts can register only if the
  server allows it (`ALLOW_REGISTRATION=true`); otherwise you see "Registration is closed" and
  the administrator creates your account.
- Your data is private to your account. The account menu (your name, top right) has
  **Settings** and **Sign out**. The moon or sun button next to it switches light and dark.

## Getting around

The menu on the left (on a phone: the menu button, top left) has **Overview**, **Find jobs**,
**Applications**, **CV Studio**, **Interview prep**, **Inbox**, **Copilot Chat**, **Memory**,
**Help** and **Settings**. After signing in you land on the **Overview**. If the server has no
AI key, or the AI service rejects it, every page shows the banner "AI features aren't available
right now". You can still browse and edit your saved jobs; **Settings → AI model and key** shows
what is wrong.

**Search** (top of every page, or ⌘K on a Mac, Ctrl+K elsewhere) finds your applications,
saved job listings, companies, chats, saved searches and CV files by name; accents and capitals
don't matter. Use the arrow keys and Enter to open a result, Escape to close. Without typing it
offers five quick actions: **Add job**, **Upload CV**, **Sync Gmail**, **New chat** and
**Find jobs**. The **bell** next to it shows what changed since you last looked: stage moves
made by Gmail or job discovery, emails waiting for your decision, interviews in the next 48
hours, AI steps that failed, and new results of pinned saved searches. Opening it marks them as
seen; **View all** opens **Recent changes** on the Overview.

### Overview

One tile per stage with its number of applications (a tile opens the board filtered to that
stage), then **Needs your attention** (Gmail updates to confirm, AI steps that failed, next
actions that are overdue), **Recent changes** (stage moves with their source; the latest move
of a card has **Undo**), **Upcoming interviews** (the next 7 days), **Next actions** and, for
pinned saved searches, how many new results the last run found. A sixth tile, **New jobs
today**, counts the new jobs your daily searches found today that you haven't opened yet. The numbers are the same as on
the board. While setup is incomplete, **Get started in three steps** comes first: add your CV,
find a job, connect Gmail.

## Getting started

**Get started** (`/welcome`) has four steps. Each is saved on its own, so you can stop and
continue later.

1. **Your profile**: name, email, target roles, seniority, locations, work authorisation,
   languages with a level (for example "German A2"), expected salary, city, phone, LinkedIn.
   The app uses them to judge a posting and to put your contact details on letters. **Fill in
   the sample profile** fills in an invented person; **Save and continue** saves.
2. **Your CV and documents**: your CV and anything else that shows your work (PDF, DOCX, MD or
   TXT, up to 5 MB each, at most 10 files). **Add the sample documents** adds invented ones.
3. **Writing preferences** (optional): tone, cover letter length, language of letters ("Same as
   the job posting" by default) and deal-breakers such as "No relocation". **Keep the
   defaults** skips it.
4. **Your first job**: paste a posting. It becomes a card on your board.

**Just looking around?** **Use the sample profile and documents** sets up the invented job
seeker Alex Novak in one click. A profile you already saved is kept. Until your profile and at
least one document exist, **Applications** shows **Get started** or **Continue setup**, and a job
can't be analysed.

![Get started, step 1: your profile, with the sample persona offer above it](assets/get-started.png)

## Use case 1: "Is this job a fit for me?"

1. On **Applications**, click **Add application**. Choose **Paste the posting text** (most
   reliable) or **Use a link**; with text you can also **Try a sample posting**. Click **Add
   application**: the card is saved and the job's page opens.
2. A link is downloaded once, from exactly that address, only when you start the analysis. Many
   job sites block that; then paste the text instead.
3. Click **Check my fit**. A progress panel shows each step. You can leave the page; finished
   steps are saved.
4. The **Fit review** shows:
   - a **score from 0 to 100** (Strong, Partial or Weak match) and **Why this score**,
   - red flags: **Blocking for this job** (for example a required language) and **Worth
     checking**,
   - **Requirements and evidence**, gaps first: each one **Met**, **Partly met** or **Gap**,
     **Must-have** or **Nice-to-have**, with the **Evidence from your documents** (the quoted
     passage and its file). Filter with **All** or **Gaps only**.
   - for a gap: **An honest way to address it**, and **Tell us about it**.
5. Under **Your decision**, choose:
   - **Continue to claim review** to write the application,
   - **Add information and re-check** if you have experience your documents don't mention, then
     **Re-check with this information**. Only add what is true; it is remembered.
   - **Stop — not a fit**. The job stays on your board; no drafts are written.

**How is the score calculated?** In code, not by the AI's opinion. A must-have counts three
times as much as a nice-to-have; met gives full points, partly met half, not found none. A
blocking red flag caps the score at 40.

![The fit review: score, a gap with an honest way to address it, and a met requirement with evidence](assets/fit-review.png)

## Use case 2: "Write my application honestly"

1. **Your claims** lists what your application may say about you, each **Backed by your
   documents** (with the passage) or **No evidence found**.
2. Choose **Approve**, **Edit** or **Reject** for each. Claims without evidence start as
   rejected: approve one only if it is true. Your own wording, and unbacked claims you approve,
   are remembered as confirmed facts. **Approve all backed claims** and **Reject all claims
   without evidence** set many at once. Then click **Write my drafts from N claims**.

![Your claims: approve, edit or reject each statement, with its evidence](assets/claim-review.png)

3. **Your drafts** has the cover letter (subject, salutation, letter text, closing, **Recipient
   lines**) and the **CV bullets**, one per line. Edit them directly. The **Preview** shows the
   letter as the PDF and Word files will look, with your contact details from your profile.
4. The **fact check** compares each statement with your approved claims: **Fact-checked**,
   **Fact check: N statements need your attention** (edit or remove them), or **Partly
   fact-checked — needs your review** / **Not fact-checked — needs your review** (read it
   yourself). **Sentence by sentence** lists each sentence as Backed, Partly backed, Not
   backed, Not checked or No fact to check. Your own edits after the check are not checked.
5. **Save as new revision** saves your edits (unsaved edits stay in this browser). A saved
   revision never changes. **Discard my edits** throws edits away.
6. **Approve revision N** approves the text you want to send. A revision saved after that shows
   **This revision needs your review** until you approve it.
7. With an approved revision: **Download final PDF**, **Download final Word file**, **Mark as
   applied with this letter** (the card moves to Applied) and **Withdraw approval**. **Copy
   revision N as text** copies the plain text.
8. **Ask for a rewrite**: pick **Cover letter** or **CV bullets**, give instructions (or click
   **Shorter**, **Longer**, **More formal**, **Warmer and more personal**), then **Rewrite this
   section**. It becomes a new revision; the other section, with your edits, is kept.
9. **Revisions** lists every revision with **PDF** and **Word** working copies and **Compare
   two revisions**. **Rate revision N**: thumbs up or down for the letter and the bullets; after
   a thumbs down you can say what is wrong and **Send feedback**.

![An approved revision: fact-checked, editor and preview, final downloads and revisions](assets/drafts-approved.png)

## Learning your writing style

The app learns from your edits. If you delete "passionate" from a letter and save it as a new
revision, it may learn the rule "Avoid the word 'passionate'".

- New rules appear on the job's page under **Style rules I learned from this job**, each with
  an **Undo** button: "Okay, I forgot that rule. New drafts no longer follow it."
- Rules go into every new letter, and words banned by a rule are checked in new drafts.
- It only learns general style (word choice, sentence length, tone), not facts about one job.
- A reason you give with a thumbs down that comes up more than once becomes a rule too.
- All rules are on **Memory → Writing rules**: **Edit**, **Delete** or **Undo**
  them, or write your own under **New writing rule** and click **Add rule**.

## Use case 3: "Prepare me for the interview"

**Interview prep** in the menu lists the applications in the Interview stage with the interview
date, the last practice and its score, and **Start practice** or **Continue**. Below it,
practice for other applications.

1. On the job's page (or from **Interview prep**), click **Interview practice**. It needs a
   finished fit analysis.
2. Click **Start practice interview**. You get **5 questions**, one at a time: behavioural,
   technical, and one about a gap the fit analysis found.
3. Write **Your answer** and click **Submit answer** (or Ctrl+Enter, ⌘+Enter on a Mac). You get
   a **score from 1 to 5**, which **STAR** parts it had (situation, task, action, result),
   **Does it answer the question?**, **Is it specific?**, **The most useful improvement**, and
   **A stronger version of your answer** built from your answer and your documents.
4. **End interview now** stops early and summarises the answers so far.
5. The **Interview summary** shows your **Average score**, **What went well**, **Practise most**
   and **Before the real interview**. Rate it **Useful** or **Not useful**. **Start a new
   practice interview** begins again; earlier ones have **Show transcript**. A refresh keeps
   your place.

![Feedback on one answer: score, STAR parts, coaching and a stronger version](assets/interview-feedback.png)

## Use case 4: "Keep me organised"

- **Applications** shows your jobs as a **Board** or a **List** (the choice stays in the address,
  so a refresh or a bookmark keeps it). The board has the columns **Saved**, **Applied**,
  **Interview** and **Offer**, and a **Closed** column for rejected applications, folded to a
  narrow strip until you open it (the browser remembers that). Cards show the employer, the
  role, the place and work mode ("Berlin · Hybrid"), the fit score, "Needs your review", the next
  step and the day the card reached its stage ("Applied Dec 9"). An interview with a planned
  date shows that date and time in a blue row; a small Gmail mark means Gmail tracking made the
  move; an offer says **Offer received**.
- **Filter** has **Search applications** and **Only jobs waiting for my review**. **Sort** orders
  the cards by stage date, company or the date they were added. In the **List**, click a column
  heading (**Company**, **Role**, **Stage**, **Location**, **Last change**, **Next action**) to
  sort by it; click it again to reverse the order.
- **+ Add** at the bottom of a column adds an application that starts in that column. Applied,
  Interview and Offer ask for the **Date you applied**: opening a job's link never counts as
  applying.
- Move a card with its **…** menu (works with the keyboard and on touch screens) or drag it to
  another column. After a move, a notice at the bottom offers **Undo**.
- Click a card (or **Details and history** in its **…** menu) to see the posting's facts, the
  salary estimate if there is one, **Next step and notes** (next step, due date, notes, **Save
  notes**), **Applied?** (which approved letter you sent), the **History** of every move with who
  made it and why, with **Undo**, and **Delete job**.
- The job's page has the tabs **Application**, **Company**, **Salary**, **Details & notes** and
  **History**. In **Details & notes** you rename the job (**Job title**, **Company**), edit
  notes, next action and due date (**Save details**), change the **Board column**, or **Delete
  this job**. If the posting names no company, set it here.
- **Company** researches the employer on the web (optional **Focus**, then **Research this
  company**): products and services, technology, culture, honest things to mention, recent news
  and sources.

![Applications as a board: one column per stage; each card shows the company, the role, the next step and the date](assets/board-columns.png)

## Use case 5: "What salary should I ask for?"

1. Open a job's **Salary** tab and click **Estimate the salary**. The app searches the web for
   salary figures for this role and place.
2. You see the **range** (25th to 75th percentile, yearly gross, in euros), the **Typical**
   value (the median), **Confidence**, **Data points**, what the posting says (**In the
   posting**) and whether **Your expectation** is below, within or above the range. Set your
   expected salary in your profile.
3. Then **What pushes the range up**, **What pushes the range down**, **For the negotiation**,
   and the **Figures the range is built from** and **Figures that were left out**, with sources.
4. With too few figures you see **Not enough data for an estimate** instead of a guess. Try
   **Refresh the estimate** later, check the Entgeltatlas of the Federal Employment Agency, or
   ask the recruiter for the salary band.
5. The estimate is saved, and the card shows "Estimated salary about €…". You can also ask the
   copilot chat "What salary should I ask for at …?". It's an estimate, not financial advice.

## Copilot Chat

- **Copilot Chat** answers questions about your applications and experience. It can read job
  postings, search your documents, research companies, search job ads (Arbeitnow), estimate
  salaries, and read and update your board.
- **New chat** starts a thread; earlier chats are listed beside it (on a phone: **Chats**). The
  bin icon deletes a chat; changes it made to your board stay.
- Before it **changes your board**, it asks: **Approve this change** or **Decline**. Before it
  **opens a link you didn't paste**, it shows the exact address: **Approve and open this link**
  or **Decline**. Several at once: **Approve all N** or **Decline all**.
- **Tools the copilot may use** (below the chat) and **Settings → Tools** switch tools
  on or off. Switching a tool on never skips its approval.
- An answer that hits its limit (model calls, tokens, cost or time) stops and says so. **Continue
  the answer** picks it up from its last saved step.

![The copilot asks for approval before moving a card to Applied](assets/chat-approval.png)

## Finding jobs

- **Find jobs → Search**: type a role or keywords and a place in the search bar, then
  **Search**. The menus under it narrow the search: **Remote & hybrid**, **Experience**,
  **Date posted** and **More filters** (keywords, posting language, keeping listings that do
  not state a detail, the example search). A menu you changed searches again when you close
  it. **All sources** only narrows the results on screen.
- Results are listed on the left (**Best match** or **Newest**), the open role on the right;
  on a phone one at a time, with **Back to results**. Each result says where it came from
  (**LinkedIn alert**, **Arbeitnow**, **Greenhouse**, **Manual**, …), and the role says whether
  it is **Live** or **Fixture data**. Duplicates from several sources are merged; **Not the
  same role** splits one off.
- **Saved searches** (beside the title): save the search on screen under a name, open a saved
  or recent search again (its results and criteria come back, nothing is searched), rename,
  unsave or delete.
- **Check daily** (in Saved searches, under each saved search): the app searches your sources
  again every day at the time you pick, in your timezone, also when the app is closed. Up to
  five searches can be checked daily. The panel shows the next check, the last run and how
  many jobs were new; **Run now** searches again at once. You get one notification per daily
  run that found something new.
- **New**: jobs a saved search found that you hadn't seen get a **New** badge. The **New** chip
  under the search bar lists only those, and a message says "12 new jobs since yesterday ·
  **Show them**". A job found by several sources counts once. Opening the search marks them as
  seen for next time. **Overview → New jobs today** opens the search with the most new jobs.
- On the open role: **Apply on company site** opens the application link and then asks **Did
  you apply?**. Opening the link does not count as applying; only **Yes, I applied** (or **I
  submitted my application**, then **Yes, mark as applied**) does. **Save** puts it on your
  board.
- **Quick skills check** shows each skill the listing names and whether your documents in
  Memory mention it (with the document and the line), or "not found in your documents". It is
  a word match, not an assessment: **Run full fit analysis** saves the role and starts the
  full analysis; **Tailor my CV** opens CV Studio with this job.
- **Saved and imported** lists stored listings, and has **Add a role by hand**.
- **Job sources** (top right) opens the source setup: **Search Arbeitnow**, **Search Adzuna**
  (works once the person running the server has added an Adzuna key; the card says "Not
  configured" until then, and shows the calls used this month), **Search the Bundesagentur's
  Jobsuche** (off until you switch it on: it has no official API, and the card quotes the
  agency's terms of use so you can decide), and company boards on Greenhouse (**Greenhouse board
  token**, **Add board**).
- **Daily alerts from job portals**: LinkedIn, Stepstone, XING and Indeed are not searched
  live. Set up a daily job alert on the portal (each card has the steps and a link to the
  portal's help or alert settings), then switch on **Import … job-alert emails**: the alert
  emails are read through Gmail and become listings. Each card shows when the last alert email
  arrived. Without Gmail connected nothing is imported, and the page says so.

![Jobs: search criteria, the search summary and a result with its origin](assets/jobs-search.png)

## CV Studio (ATS CV review)

1. **CV Studio → Upload your CV** (PDF or DOCX) shows what an applicant tracking system
   reads from it. Earlier reviews have **Open review**. In an open review, **Upload CV** reviews
   another file, and **…** has **All reviews** and **Delete this review**.
2. **ATS review**: your CV on the left (a PDF is shown as its pages, with **Zoom in**, **Zoom
   out** and the page arrows; a Word file as its text in the order a parser reads it), and
   **ATS readability** on the right: how many checks passed and how many issues were found.
   Open an issue to see its impact, what was **Extracted** and the **Suggested fix**; its place
   is highlighted on the page when the exact text was found there. **Apply fix** makes a new
   revision (your original is kept); **Dismiss** leaves the CV as it is. **Details and
   sources** shows where it is, what was measured and the vendor page behind the check.
   **View extracted text** opens the text in reading order.
3. **Versions**: every edit side by side; decide one at a time with **Accept** or **Reject**.
   Under **Your own wording** you can reword a line (**Check and add as an edit**). Then
   **Approve revision N** and **Export approved revision N**: a single-column DOCX and a
   text-based PDF, read back and checked again, to download. **Export CV** at the top gives the
   approved revision's PDF or Word file directly.
4. **Tailor to job** (optional): pick a job from your board, **Compare with this job**, and
   answer **Yes, I have experience with …** or **No, leave … out** for missing skills. **Tailor
   my CV** on a job in Find jobs opens this tab with that job chosen.

![A proposed CV edit, side by side with the current text](assets/cv-review-edit.png)

## Inbox (Gmail tracking)

- The **Inbox** moves cards from application emails. Access is **read-only**: the app
  can't send, delete or change mail.
- The page first explains what is read, what is stored and what never happens. Choose the
  period, tick the box and click **Connect Gmail**.
- **Preview matches** shows what would change. **Import and start syncing** applies it (with
  **Create cards for past applications** if you want). New mail is then checked regularly and
  when you click **Sync now**.
- Cards move only on clear evidence. **What happened** lists each change with its email and
  **Undo this move**. The **Review queue** holds unclear messages: **Link message to card**,
  **Create card and link message** or **Dismiss message**.
- **Disconnect Gmail** stops the sync and removes the access. **Delete imported data** removes
  what was kept about your mail; cards stay unless you choose otherwise.

![The review queue: a message that could belong to two cards](assets/gmail-review-queue.png)

## Tone

The tone sets how the app writes for you: **Formal** (polite, no contractions, no exclamation
marks), **Friendly** (warm and natural; the default) or **Concise** (direct, short sentences, no
filler). It applies to new drafts, the copilot chat, interview feedback and this help bot. Change it in
**Writing preferences** (step 3 of **Get started**, or **Memory → Edit
preferences**).

## What the app remembers, and privacy

**Memory** ("What I know about you") shows everything stored about you, and you can change or delete any of
it: **Profile**, **Writing preferences**, **Documents**, **Confirmed facts**, **Writing rules**,
**Usage and cost**, **Delete all my data**.

- **Delete all my data** (type DELETE, then **Delete everything**) removes your profile,
  documents, jobs, drafts, chats, interviews, usage, Gmail data, CV reviews and job searches.
  Your account stays.
- Your data is stored on the server that runs Job-Copilot. Texts go to the AI service
  (OpenRouter), and to web search for company research and salaries, only while such a step
  runs. Unsaved edits stay in your browser and are removed when you sign out.

![Memory: profile, preferences, documents, facts, rules, usage and delete](assets/what-i-know-about-you.png)

## Usage and costs

**Memory → Usage and cost** (also linked from **Settings**) shows tokens sent and
received, **Estimated cost**, the all-time cost and the last AI action for a **Period**, with
tables by action, model and workflow. Costs are estimates from list prices in US dollars. A
**Token budget** warning appears when one session uses a lot.

## Settings

Six sections, listed on the left: **Account** (who is signed in, **Sign out**, the theme: light,
dark or as your device, and **Timezone for daily searches**: taken from your browser when you
first sign in, Europe/Berlin otherwise), **AI model and key** (offline mode, whether the AI model and web search
are set up, **Key check** for the server's key, the model in use and the prices of the models
the administrator can choose; read-only), **Tools** (the same switches as in the chat, with
**Reset to defaults**), **Company logos** (on or off, and what Logo.dev learns), **Gmail**
(whether it is set up, token encryption, **Gmail connection**) and **Data and privacy**
(tracing, **What is stored about me**, usage and cost, job sources, deleting all your data).
Keys are never shown here.

## Help page

**Help** has six short tutorials (the sixth, **Get new jobs every day**, shows saving a
search, **Check daily** and the **New** chip): search them with **Search guides…**, pick one on the left, and
follow it step by step on the right (**Step N of M**, **Back**, **Next**, **Done**). Each step
runs in **practice mode** on the app's real parts with made-up data: practice changes never
affect your board and nothing is saved on the server. Your progress is remembered in this
browser; **Restart** starts a tutorial again, and **Open {page} ↗** takes you to the real page.
Below: questions and answers, what happens to your data, and **Ask the help bot** (type a
question and click **Ask**; answers come from this guide only).

## Offline demo mode

With `JOBCOPILOT_OFFLINE=true` on the server, AI answers, search results and mail come from
built-in sample data. Nothing is sent out and nothing costs money. The header shows **Offline
demo data**, results are labelled **Fixture data**, and the AI-key banner never appears.

## Troubleshooting

- **"AI features aren't available right now"**: the server's AI key is missing or rejected. Ask
  whoever runs the server to check `OPENROUTER_API_KEY`; see **Settings → This server**.
- **A step failed** (for example "The AI service wasn't available"): finished steps are saved.
  Click **Continue from this step** or **Resume**; nothing runs twice.
- **"The posting's page couldn't be read"**: paste the posting text instead of the link.
- **"Your profile or documents are missing"**: click **Add your profile and documents**.
- **"The evidence may be incomplete"** (every requirement is a gap): check that your CV is
  uploaded and readable, or add information at the fit review.
- **"Web search isn't set up on this server"**: company research and salary estimates need a
  web search key (`TAVILY_API_KEY`) on the server.

## FAQ

**Will the app invent experience?** No. Drafts may only use claims you approved, and the fact
check looks for anything else.

**Does it apply to jobs or email recruiters for me?** No. It prepares your application; you send
it. Opening an application link doesn't count as applying.

**Can I write letters in German?** Set **Language of letters** in your writing preferences, or
leave "Same as the job posting".

**Where do I change the AI model?** It's a server setting in `.env` (`DEFAULT_MODEL` and the
other model settings), chosen by whoever runs the server. **Settings → AI model** shows it
read-only. There is no developer settings page any more.

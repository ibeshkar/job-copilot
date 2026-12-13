# Job-Copilot web

The production web app: Next.js (App Router), React, TypeScript (strict), Mantine. It talks to
the FastAPI backend (`app/api/`, repository root) only through `/api/...` on its **own origin**.

- No analytics or telemetry (Next telemetry is switched off in every npm script).
- No external fonts, CDNs or third-party requests at run time: the app works on a host without
  internet. The end-to-end tests fail on any request to another origin.
- No `NEXT_PUBLIC_*` variables and no secrets in the browser bundle (ESLint forbids the former).

Design decisions are in [DESIGN.md](./DESIGN.md).

## Requirements

Node 24 (`.nvmrc`), npm 11. For the end-to-end tests also `uv` (to start the API) and Chromium
(`npm run e2e:install`, once).

## Commands

Run everything from `web/`.

| Command                           | What it does                                                                                 |
| --------------------------------- | -------------------------------------------------------------------------------------------- |
| `npm ci`                          | Install the exact dependency versions from `package-lock.json`.                              |
| `npm run dev`                     | Development server on http://localhost:3000 (needs the API, see below).                      |
| `npm run build`                   | Production build (`output: "standalone"`).                                                   |
| `npm run start -- -p 3010`        | Serve the production build with `next start`.                                                |
| `npm run start:standalone`        | Serve it the way the container does (`node .next/standalone/server.js`; `PORT`, `HOSTNAME`). |
| `npm run lint`                    | ESLint, zero warnings allowed.                                                               |
| `npm run typecheck`               | `tsc --noEmit`.                                                                              |
| `npm run format` / `format:check` | Prettier.                                                                                    |
| `npm run test` / `test:watch`     | Unit and component tests (Vitest + React Testing Library).                                   |
| `npm run e2e`                     | Playwright end-to-end tests (see "End-to-end tests").                                        |
| `npm run gen:api`                 | Regenerate `src/lib/api/schema.d.ts` from `openapi.json`.                                    |

Before handing work over: `npm run lint && npm run typecheck && npm run test && npm run build`.

### Run the app locally

Port 8000 is often taken on development machines; pick any free port and tell the web server.

```sh
# terminal 1, repository root: the API with a throwaway data directory and no paid calls
RUNTIME_DIR=$(mktemp -d) JOBCOPILOT_OFFLINE=true COOKIE_SECURE=false LANGSMITH_TRACING=false \
  uv run uvicorn app.api.main:app --port 8010

# terminal 2, web/
API_ORIGIN=http://127.0.0.1:8010 npm run dev            # or: npm run build && npm run start
```

`RUNTIME_DIR` matters: without it the API opens the owner's real database in `data/runtime/`.
`COOKIE_SECURE=false` is only for plain-http local use.

Environment variables are listed in [.env.example](./.env.example). All are server-side.

## Structure

```
web/
  next.config.ts          standalone output, fixed security headers
  playwright.config.ts    e2e: against a running stack (E2E_BASE_URL) or boots one
  openapi.json            the API schema the types are generated from (committed)
  e2e/                    Playwright tests and helpers (screenshots go to test-results/)
  public/robots.txt
  src/
    proxy.ts              runs before every page: session-cookie check, CSP with a nonce
    server/               server-only code: api-proxy.ts (the /api route), csp.ts
    app/
      layout.tsx, providers.tsx   <html>, fonts, Mantine, TanStack Query, 401 handling
      (auth)/login, (auth)/register   public pages
      (app)/layout.tsx            session check + app shell for every signed-in page
      (app)/<route>/page.tsx      board, jobs, cv, chat, gmail, memory, help, settings
      api/[...path]/route.ts      the same-origin API route
      dev/components/             component gallery (development only)
    components/           reusable building blocks (import from "@/components")
      auth/, shell/       sign-in forms, auth guard; header, navigation, user menu
    hooks/                useTrackedRun, useStartRun, useRun, useDraftAutosave, useUser, …
    lib/
      api/                typed client, ApiError, query defaults, upload/download helpers,
                          schema.d.ts (generated — never edit by hand)
      routes.ts           navigation list, public paths, safe "next" redirect targets
      runs/steps.ts       progress messages -> step list
      untrusted.ts, url.ts, diff.ts, files.ts, ids.ts, browser-storage.ts
    theme/                tokens (colours), Mantine theme, status vocabulary, fonts
    test/                 render helpers and fixtures for tests
```

## How the same-origin API route works

The browser only ever requests `/api/...` from the web app's origin. `src/app/api/[...path]/route.ts`
hands each request to `forwardToApi` (`src/server/api-proxy.ts`), which sends it to
`API_ORIGIN` and streams the answer back.

- `API_ORIGIN` is read on the server when a request arrives. It is not in `next.config.ts`
  `rewrites()` on purpose: Next freezes rewrites into the build, and one build must run on any
  host. The value never reaches client code.
- It is not an open proxy: the target host is always `API_ORIGIN`, and the path must still
  start with `/api/` after URL normalisation (`/api/../x` is refused with 404 without
  contacting the backend). Redirects from the backend are passed to the browser, never followed
  by the server.
- Cookies pass through unchanged in both directions (each `Set-Cookie` separately), so the
  session cookie `jc_session` (HttpOnly, SameSite=Lax) is first-party. No CORS is involved.
- Hop-by-hop headers, `Host`, `Content-Length`/`Content-Encoding` and Next-internal headers
  are not forwarded. `X-Forwarded-Host`/`-Proto` are set if absent. The reverse proxy in front
  must overwrite `X-Forwarded-*` from clients; the backend must not use them for access decisions.
- Request bodies are streamed (`duplex: "half"`): an upload is not buffered in the web server.
  Streamed answers (`text/event-stream`) are passed through unbuffered.
- If the backend cannot be reached the route answers 502 (`api_unreachable`), if it does not
  start answering within `API_PROXY_TIMEOUT_SECONDS` 504 (`api_timeout`), both in the API's
  error shape with `retryable: true`. The URL is never logged.
- An answer the browser would render as a document (HTML, SVG, XML — e.g. `/api/v1/docs`) gets
  `Content-Security-Policy: default-src 'none'; sandbox`, so it cannot run script with the
  site's cookies. Every answer gets `X-Content-Type-Options: nosniff`.

A reverse proxy may also route `/api` straight to the backend; then this route is simply not
reached. Do that for very large uploads if needed.

### Security headers

- Fixed headers for every response (`next.config.ts`): `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: same-origin`, `X-Frame-Options: DENY`, `Cross-Origin-Opener-Policy`,
  `Permissions-Policy`.
- Content-Security-Policy per page response (`src/proxy.ts` + `src/server/csp.ts`):
  `script-src 'self' 'nonce-…' 'strict-dynamic'` with a fresh nonce per request (Next puts it
  on its own inline scripts; that is why every page is rendered per request),
  `frame-ancestors 'none'`, `object-src 'none'`, `base-uri 'self'`, `form-action 'self'`,
  no other origin anywhere. Styles allow `'unsafe-inline'` because Mantine sets CSS variables
  in `style` attributes. HTTPS and HSTS belong to the reverse proxy.
- Consequence for pages: **no inline `<script>`, no inline event-handler strings, no `eval`,
  no resources from other origins** (images, fonts, iframes, fetches). They are blocked.

### Sign-in flow

- `src/proxy.ts` redirects a visitor without the `jc_session` cookie to
  `/login?next=<path>`. The cookie is HttpOnly, so only its presence is checked here.
- `(app)/layout.tsx` wraps pages in `<AuthGuard>`, which asks `GET /api/v1/auth/me`. Pages
  render only after it answered; `useUser()` then returns the user.
- Any API call answering 401 sends the browser to `/login?next=<current page>` (once, and
  never from the sign-in pages themselves, so there is no loop).
- `next` is validated by `safeNextPath` (`src/lib/routes.ts`) on the server before the form
  receives it: only a path on this site; never a full or protocol-relative URL, a backslash
  form, `/login`, `/register`, `/api/...`. Use `safeNextPath`/`loginUrl` for any redirect
  target that comes from a URL.

## Regenerate the API types

Whenever the backend's endpoints or models change:

```sh
# repository root
RUNTIME_DIR=$(mktemp -d) JOBCOPILOT_OFFLINE=true LANGSMITH_TRACING=false \
  uv run python -m app.api.dump_openapi web/openapi.json
# web/
npm run gen:api && npm run typecheck
```

Commit `openapi.json` and `src/lib/api/schema.d.ts` together. A type error after regenerating
is the point: it shows which page uses something that changed.

## Conventions for page engineers

### Where things go

- A signed-in page is `src/app/(app)/<route>/page.tsx` (sub-pages: `<route>/[id]/page.tsx`).
  It renders inside the shell's `<main>`. Each route currently holds a placeholder: keep its
  `metadata` export and `<PageHeader>`, replace the `<EmptyState>` body.
- Keep `page.tsx` a server component that exports `metadata` (`{ title: "Jobs" }` becomes
  "Jobs · Job-Copilot") and renders a client component with the real content. Put that
  component and its helpers next to the page (`<route>/JobsView.tsx`, `<route>/*.module.css`).
  Do not fetch API data in server components: the session lives in the browser's cookie and
  all data access goes through the typed client.
- A new top-level destination is one entry in `NAV_ITEMS` (`src/lib/routes.ts`). Public pages
  (no session) are listed in `PUBLIC_PATHS` there; there should be no reason to add one.
- Shared building blocks live in `src/components` and `src/hooks`. If two pages need the same
  thing, move it there and export it from the `index.ts`; add a test and a gallery entry.
- Start every page with `<PageHeader title=…>` (the page's only `<h1>`; same text as the
  navigation label) and give it **at most one** filled button (`action`). Everything else is
  `variant="default"` or `"subtle"`.

### Call the API

Always through the shared client — importing `openapi-fetch` directly is a lint error.

```tsx
import { useQuery } from "@tanstack/react-query";
import { api, toApiError, unwrap, type ApiError, type Schemas } from "@/lib/api";

type Workflow = Schemas["WorkflowSnapshotOut"];

const workflow = useQuery<Workflow, ApiError>({
  queryKey: ["jobs", jobId, "workflow"],
  queryFn: async ({ signal }) => {
    try {
      return unwrap(
        await api.GET("/api/v1/jobs/{job_id}/workflow", {
          params: { path: { job_id: jobId } },
          signal,
        }),
      );
    } catch (error) {
      throw toApiError(error);
    }
  },
});
```

- `api` sends the session cookie (`credentials: "same-origin"`) and the CSRF header
  (`X-Requested-With: jobcopilot`) on every request. Never set them yourself, never use
  `fetch` directly.
- A failed call **throws** an `ApiError` (`code`, `message`, `status`, `fields`, `retryable`);
  `unwrap()` returns the typed body of a successful one. Wrap the call in
  `try { … } catch (e) { throw toApiError(e) }` inside `queryFn`/`mutationFn` so the query's
  `error` is always an `ApiError`.
- Types: `Schemas["Name"]` for any schema; paths, parameters and bodies are checked by the
  client. No `any`, no hand-written copies of API types.
- Query keys: `["<area>", id?, "<what>"]`, e.g. `["jobs", 3, "workflow"]`. After a mutation
  invalidate the keys it changed. Defaults (`src/lib/api/query.ts`): no retry on 4xx, two
  retries for network errors/5xx, mutations are never retried automatically.
- The server decides who the user is. Never send a user id; another user's resource answers 404.

### Start, follow and resume a run

Every long or paid action answers at once with a run (`RunOut`, HTTP 202) and is followed by
polling `GET /api/v1/runs/{id}`. Three pieces, always used together:

```tsx
const queryClient = useQueryClient();
const queryKey = ["jobs", jobId, "workflow"] as const;

// 1. Which run belongs to this subject? (a stable string per thing that can be running)
const tracked = useTrackedRun(`job:${jobId}`, {
  initialRun: workflow.data?.latest_run,   // the run the server reports with the page data
  onFinished: () => void queryClient.invalidateQueries({ queryKey }),
});

// 2. Start one — one Idempotency-Key per click, reused when the request is repeated.
const starter = useStartRun<{ restart: boolean }>({
  start: async ({ restart }, context) =>
    unwrap(
      await api.POST("/api/v1/jobs/{job_id}/workflow/start", {
        params: { path: { job_id: jobId }, header: context.headers },
        body: { restart },
      }),
    ),
  onStarted: tracked.track,
});

// 3. Show it.
<Button onClick={() => starter.start({ restart: false })}
        loading={starter.isStarting} disabled={tracked.isActive}>Analyse fit</Button>
<ErrorAlert error={starter.error} title="Couldn't start the analysis" />
<RunProgress run={tracked.run} title="Analysing fit" pollError={tracked.pollError}
             onRetry={() => starter.start({ restart: false })} retrying={starter.isStarting}
             hideWhenSucceeded />
```

Rules:

- **Always pass `context.headers`** to the start endpoint (`params.header`). The key is created
  per click; if the request is repeated automatically (network drop, 502/503/504 — at most
  twice) the same key is sent, and the server answers with the run it already started. A second
  click while the request is in flight is ignored. A later click is a new intent with a new key.
- **Always pass the server's run as `initialRun`** when the page data carries one
  (`latest_run`, `run`, …). Which run is shown: the one just started here → a run the server
  reports as active → the id remembered in `sessionStorage` for the subject (same tab, survives
  reload) → the server's latest finished run. So a reload, a new tab or another device shows
  the run that is already working instead of starting (and paying for) it again.
- Disable the start button while `tracked.isActive`. Never start a run in an effect on mount.
- Polling is 1 s while the run is `queued`/`running` and stops when it has `succeeded`,
  `failed` or was `interrupted`, or when the server no longer knows it (404). Window focus
  does not trigger extra requests. While polling fails the last known state stays on screen.
- Use `onFinished` to refresh the page's own data; read the outcome from the page data or
  from `tracked.run.result` (type it: `useTrackedRun<MyResult>(…)`). It fires once per run:
  when the run is seen going from active to finished, and also for a run started in this
  component (`track`) that was already over at its first poll. An old finished run that a
  reopened page shows does not fire it.
- Progress text comes from the backend: a message ending in "…" is the step in progress, any
  other message is a finished step; a finished message with the same text before `": "`
  replaces the earlier one. `<RunProgress>` keeps finished steps after a failure and shows the
  error and Retry **inside the step that failed**; Retry appears only when the run is
  `retryable` and `onRetry` is given.
- `tracked.clear()` forgets the run (e.g. after "Dismiss").

### Files

```tsx
// Upload: multipart, streamed through the same-origin route. Field names are type-checked.
const upload = useStartRun<File[]>({
  start: async (files, context) =>
    unwrap(
      await api.POST("/api/v1/documents", {
        ...uploadBody({ files }),
        params: { header: context.headers },
      }),
    ),
  onStarted: tracked.track,
});
<FileDropzone
  label="Add documents"
  accept={ACCEPT_DOCUMENTS}
  maxSizeBytes={MAX_DOCUMENT_BYTES}
  maxFiles={MAX_DOCUMENT_FILES}
  onFiles={upload.start}
  loading={upload.isStarting || tracked.isActive}
  fileErrors={/* per-file errors from the run result */ undefined}
/>;

// Download: fetch as a blob, save under the server's file name.
saveDownload(
  await api.GET("/api/v1/jobs/{job_id}/drafts/{revision_id}/export", {
    params: { path: { job_id: jobId, revision_id: revisionId }, query: { format: "pdf" } },
    parseAs: "blob",
  }),
  "cover-letter.pdf",
);
```

The browser-side accept/size check is for a fast, specific message; the server checks again.

### Errors

- Anything that failed: `<ErrorAlert error={error} onRetry={…} />`. It shows the server's
  user-facing message, lists `fields`, and shows Retry only when `error.retryable` and
  `onRetry` are set. Put it **where the failed thing is** (in the form, above the list that
  did not load), not in a toast. It renders nothing for `null`.
- Forms: show `error.fields` under the inputs (`form.setErrors(error.fields)` with
  `@mantine/form`) and pass `hideFields` to the alert, or let the alert list them with
  `fieldLabels`. See `src/components/auth/LoginForm.tsx`.
- Never show `error.stack`, raw exception text or status codes. `toApiError` turns unknown
  errors into a generic sentence.
- A run that failed is not an `ApiError`: `<RunProgress>` shows it.
- Notifications (`@mantine/notifications`) are for confirmations of something that worked
  ("Saved"), not for errors the user must act on.
- A page that throws while rendering is caught by `(app)/error.tsx`; the shell stays.

### Empty and loading states

- Nothing to show yet: `<EmptyState title description action>` — what belongs here, how to
  get it, one primary action. Use it for an empty list, not only for an empty page.
- First load: Mantine `Skeleton` in the shape of the content, or `Loader` with a text in a
  `role="status"` element. Never a blank area. Keep stale data on screen while refetching.
- Distinguish "nothing yet" (EmptyState), "nothing matches your filter" (say so, offer
  "Clear filters") and "couldn't load" (ErrorAlert with retry).

### Text from outside is data

Job postings, emails, search results, imported listings and text extracted from uploads are
untrusted.

- Render them with `<UntrustedText text={…} />` (plain text; no HTML, no Markdown, URLs are
  not turned into links; invisible control characters are removed). `dangerouslySetInnerHTML`
  is a lint error.
- A link to another site is always `<ExternalLink href={…}>label</ExternalLink>`: only
  `http`/`https` without credentials becomes a link (anything else renders as text), it opens
  in a new tab with `rel="noopener noreferrer"` and says so. Never navigate to, fetch or embed
  a URL because it appeared in such text; following a link is the user's click.
- Label data that is not live: `<StatusBadge kind="origin" value={item.data_origin} />`.

### Unsaved edits

```tsx
const user = useUser();
const draft = useDraftAutosave(
  draftKey({ userId: user.id, resource: `job:${jobId}:cover-letter`, revision }),
  text,
  { onRestore: (value) => setText(value) },
);
// after a successful save:  draft.clear();
// to tell the user:         draft.hasDraft, draft.savedAt
```

`revision` is the saved revision the edit started from, so an old edit is never laid over a
newer saved text. Drafts are per user and removed on sign-out. They live in this browser only
(`localStorage`) — do not put secrets in them.

### Status vocabulary

Use `<StatusBadge>`; never choose a badge colour in a page.

| kind       | values → label                                                                                                   |
| ---------- | ---------------------------------------------------------------------------------------------------------------- |
| `stage`    | `saved` Saved · `applied` Applied · `interview` Interview · `offer` Offer · `rejected` Rejected                  |
| `workflow` | `needs_review` Needs your review · `running` Running · `failed` Failed · `interrupted` Interrupted · `done` Done |
| `origin`   | `fixture` Fixture data · `live` Live · `upload` Your upload                                                      |

`workflowStateForRun(run.status)` and `workflowStateForStage(stage)` (`@/theme`) map API values.

### Styling

- Compose Mantine components; layout with `Stack`, `Group`, `SimpleGrid`, `Grid`.
- Own styles go in a CSS module next to the component, using the variables from the theme:
  `--jc-color-*` (page, surface, sunken, border, border-strong, text, text-muted, accent,
  danger, focus), `--jc-tone-<tone>-bg/-fg`, `--mantine-spacing-*`, `--mantine-font-size-*`,
  `--mantine-radius-*`. **No hex colours** outside `src/theme/tokens.ts` (every text pair there
  is contrast-tested in both schemes).
- Breakpoints in CSS modules: `@media (max-width: $mantine-breakpoint-sm)`. Mobile first:
  check 390 px wide; nothing may scroll sideways.
- Running text goes in `<Prose>` (≈70 characters per line).
- Icons: `@tabler/icons-react`, always `aria-hidden="true"` next to a text label, or inside a
  control with an `aria-label`.

### Accessibility checklist (every page, before review)

1. One `<h1>` (from `PageHeader`), headings in order without skipping levels.
2. Everything works with the keyboard alone: Tab order follows the visual order, no trap, the
   focus ring is visible (do not remove outlines), Escape closes overlays and focus returns to
   the control that opened them.
3. Every input has a visible `<label>` (Mantine `label` prop); placeholders are not labels.
   Errors are text under the field, not colour alone.
4. Every button and link has a name that makes sense out of context ("Delete job", not
   "Delete" five times — add `aria-label` or visually hidden text). Icon-only buttons have an
   `aria-label`.
5. Status is never colour alone: text label + icon (`StatusBadge`).
6. Things that change without a page load are announced: `role="status"` for progress and
   confirmations, `role="alert"` for errors (`ErrorAlert`, `RunProgress` do this).
7. Destructive actions ask first with `<ConfirmDialog>` and say what will be removed.
8. Contrast AA in the light **and** the dark scheme (toggle in the header) — guaranteed when
   only theme variables are used.
9. Works at 390 px wide and at 200 % zoom; touch targets at least 24×24 px; text can wrap.
10. Tables have `<th scope>`; lists are lists; a drag-and-drop action has a keyboard/menu
    alternative (the board's "Move to…").
11. Respect `prefers-reduced-motion` (global CSS does it; do not add essential animation).
12. Set `lang` on text known to be in another language (`<UntrustedText lang="de">`).

### Tests

- Unit/component tests sit next to the code as `*.test.ts(x)`. Render with
  `renderWithProviders` / `renderHookWithProviders` from `@/test/render` (the app's theme and a
  fresh query client); build API objects with `@/test/fixtures`.
- Mock the API at the client: `vi.spyOn(api, "GET").mockImplementation(...)`, or build a
  client with `createApiClient({ baseUrl, fetch })`. No network, no real timers for waiting
  (`vi.useFakeTimers()`).
- Server-only code (`src/server`, `src/proxy.ts`) tests start with `// @vitest-environment node`.
- Query by role and accessible name (`getByRole("button", { name: "Accept change to Summary" })`);
  that tests the accessibility of the component at the same time.
- Look at components in `http://localhost:3000/dev/components` (development server only; the
  production build answers 404 there).

## End-to-end tests

`e2e/auth.spec.ts` (register → board → reload stays signed in → sign out; wrong credentials;
safe return after sign-in) and `e2e/shell.spec.ts` (security headers and CSP nonce, keyboard
navigation at 1280×800, drawer navigation at 390×844, screenshots into `test-results/screenshots/`).
Every test fails on a console error, a CSP violation or a request to another origin.

```sh
npm run e2e:install        # once: Chromium

# A) against a stack that is already running — nothing is started or stopped
E2E_BASE_URL=http://127.0.0.1:3010 npm run e2e

# B) let Playwright boot the stack: API (fresh temp RUNTIME_DIR, offline mode) on :8010
#    and `next start` on :3010; needs `npm run build` first
npm run build && npm run e2e

# C) against the Docker Compose offline demo (HTTPS with Caddy's local certificate)
E2E_BASE_URL=https://localhost:8443 E2E_IGNORE_HTTPS_ERRORS=1 npm run e2e
```

Variables: `E2E_BASE_URL`, `E2E_API_PORT` (8010), `E2E_WEB_PORT` (3010), `E2E_SKIP_API=1`
(boot only the web server; set `API_ORIGIN`), `E2E_API_COMMAND`, `E2E_WEB_COMMAND`,
`E2E_EMAIL`, `E2E_PASSWORD`, `E2E_IGNORE_HTTPS_ERRORS=1` (only for the local certificate of the
Compose demo), `E2E_CHAT_BUDGET_CALLS=4` (runs the chat budget-stop journey; the API needs
`WORKFLOW_BUDGETS='{"chat":{"max_model_calls":4}}'`). The default ports avoid 8000 on purpose.

The tests need one account. On a fresh stack the first test registers it; when registration is
closed (the account exists from an earlier run) they sign in with `E2E_EMAIL`/`E2E_PASSWORD`.
While registration is open, journeys that need an empty board (`auth`, `discovery`, `core`)
register their own account (`ownAccount()` in `e2e/helpers.ts`), so the whole suite passes in one
run against one stack.
Against a long-lived stack, create that account first or set the two variables to an existing
one. Add page journeys as new `e2e/<area>.spec.ts` files using `ensureSignedIn(page)` and
`watchPage(page, baseURL)` from `e2e/helpers.ts`; tests run one after another against one
backend, so do not assume an empty database beyond what your own test created.

## Deployment notes

- `npm run build` produces `.next/standalone` (a self-contained Node server). The container
  needs `.next/standalone/`, `.next/static/` copied to `.next/standalone/.next/static/`, and
  `public/` copied to `.next/standalone/public/`; start with `node server.js`
  (`npm run start:standalone` does exactly this locally). Set `API_ORIGIN`, `PORT`,
  `HOSTNAME=0.0.0.0`.
- Pages are rendered per request (the CSP nonce), so there is nothing to pre-render and no
  build-time access to the API.
- Health: `GET /login` answers 200 without a session; `GET /api/health` checks the route to
  the API as well.
- Terminate TLS in a reverse proxy in front, set `COOKIE_SECURE=true` on the API, and let the
  proxy overwrite `X-Forwarded-*`.

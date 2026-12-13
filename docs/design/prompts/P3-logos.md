# P3 · Company logos

Read `docs/design/prompts/RULES.md`, `docs/design/REDESIGN_PLAN.md` (section "Company logos")
and `docs/design/PROGRESS.md` first. You are doing **Phase P3 only**. P2 must be approved
(check PROGRESS.md).

## Goal

Show the real employer's logo next to every company name, with stable initials whenever the
employer's domain is uncertain or the image fails, and with no new privacy surprises.

## Backend

1. Add `company_domain` (nullable) and `company_domain_source`
   (`user | posting | greenhouse | gmail | name-lookup`) to `Job` and `JobListing`, with a
   migration and an upgrade test on a populated database.
2. Write a resolver module (for example `app/companies/domain.py`), pure and unit-tested,
   that checks in this order:
   1. a domain the user entered (always wins, never overwritten);
   2. the posting or apply URL host, reduced to its registrable domain with a public-suffix
      list (`tldextract` with its bundled snapshot and **no network fetch**, or an equivalent
      already in `uv.lock`; ask before adding a dependency) **unless** the host is a job
      platform (greenhouse.io, lever.co, personio.de/.com, myworkdayjobs.com, workday.com,
      smartrecruiters.com, join.com, recruitee.com, ashbyhq.com, teamtailor.com, arbeitnow.com,
      linkedin.com, stepstone.de, xing.com, indeed.com, softgarden.io, …);
   3. Greenhouse `absolute_url` when it's on the company's own domain;
   4. a Gmail match's sender domain, with the platform list and mail services (gmail.com,
      googlemail.com, outlook.com, hotmail.com, mailgun.org, sendgrid.net, amazonses.com, …)
      excluded;
   5. otherwise empty. **No guessing from the company name on the server.**
3. Run the resolver when a job or listing is created or updated, and backfill existing rows in
   a migration step or an idempotent startup task. User-entered domains are kept.
4. `PATCH /jobs/{id}` accepts `company_domain` (validated as a bare registrable domain; an empty
   value clears it). Return `company_domain` everywhere a company is shown (board, job, listings,
   Gmail evidence, interview sessions).
5. Tests: known employer URL, Greenhouse-hosted posting (employer domain, never greenhouse.io),
   Workday URL (empty), ATS sender domain (empty), user override kept after re-resolution,
   two users isolated.

## Frontend

1. `CompanyLogo` component: `<img src="https://img.logo.dev/{domain}?token={key}&size={px}
   &retina=true&format=webp&fallback=404" referrerpolicy="origin" loading="lazy" decoding="async">`
   inside a fixed square with 8 px corners and `object-fit: contain`. Sizes: 24 (rows), 32–40
   (cards), 48 (details). On a missing domain, missing key, offline mode, logos turned off, or
   an image error → **initials** (1–2 letters, a colour chosen from the name with a hash, from a
   token palette that passes contrast in both themes). No retry loop. `alt=""` when the name is
   shown next to it; otherwise `alt="{company} logo"`. Use `theme=dark` only if it improves
   contrast in dark mode; otherwise put a light tile behind the logo.
2. Configuration: `NEXT_PUBLIC_LOGO_DEV_KEY` in `.env.example`, the web Docker build args and
   the README (where to get a publishable key, restrict it to your domain in the Logo.dev
   dashboard, no attribution needed for a personal or class project; a commercial project on
   the free plan needs a visible "Logos provided by Logo.dev" link).
3. Add `https://img.logo.dev` to the CSP `img-src` (the CSP is built with a nonce in
   `src/proxy.ts`; keep `shell.spec.ts` security-header tests passing and add one for this).
4. Settings: a switch "Show company logos (loaded from Logo.dev)" with one line explaining that
   the browser asks Logo.dev for the employer's logo. Store it with the user's preferences
   (backend preference field + migration) so it follows the user across devices. Default: on
   when a key is configured.
5. Job details: show the domain the logo uses, with "Edit" to correct it (this is how a wrong
   logo is fixed).
6. Use `CompanyLogo` on the board cards and list, job details, Find jobs results and detail,
   Inbox, interview sessions and chat company cards (the last two are restyled later; add the
   component now where those components already show a company name).
7. Privacy note (`docs/SECURITY.md` and the in-app privacy text on Help): what is sent to
   Logo.dev and how to turn it off.

## Done when

- [ ] All "Done when" cases in the plan's logos section have tests (unit + one e2e with the
      network request intercepted)
- [ ] No request to `img.logo.dev` in offline mode, with the switch off, or without a key
      (e2e asserts zero requests)
- [ ] Existing jobs saved before this phase get a domain where the rules allow, and initials
      otherwise
- [ ] Light and dark screenshots of board, Find jobs and job details with logos
- [ ] All checks in RULES.md are green

Commit as `redesign(p3): company logos with domain resolver and initials fallback`, then stop
and send the phase report.

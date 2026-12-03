# Gmail: Google OAuth setup

Two different situations with different requirements:

- **Part A — local testing**: you and a few named test users, on your own machine or
  server. About 15 minutes, no review by Google.
- **Part B — public distribution**: anyone with a Google account can connect. This needs
  Google's verification for a restricted scope, including a yearly security assessment.

How the integration works and what it stores: [GMAIL.md](GMAIL.md).

> **Status.** The live Google flow was **not exercised** while building this feature: no
> OAuth client credentials exist in the development environment. Part A is written from
> Google's documentation and from the code, not from a completed run. Google's pages were
> read on **2026-12-01**; the Cloud console's menu names change from time to time.

No setup at all is needed for the offline demo (`JOBCOPILOT_OFFLINE=true`, synthetic
mailbox): see GMAIL.md §10.

---

## Part A — local testing

### A1. Google Cloud project and Gmail API

1. Open the [Google Cloud console](https://console.cloud.google.com/) and create a project
   (or pick one).
2. **APIs & Services → Library → Gmail API → Enable.** Without it Gmail answers 403 and
   the app reports `gmail_api_disabled`.

### A2. Consent screen in "Testing"

Under **Google Auth Platform** (formerly "OAuth consent screen"):

1. **Branding**: app name, user support email, developer contact.
2. **Audience**: user type **External**, publishing status **Testing**. Add every Google
   account that should be able to connect under **Test users**. Only listed accounts can
   complete the sign-in; they see Google's "unverified app" notice.
3. **Data access**: add the scope
   `https://www.googleapis.com/auth/gmail.readonly` and no other. Google lists it as
   **restricted** ("View your email messages and settings") on its
   [Gmail scopes page][scopes].

What "Testing" means in practice, from Google's [OAuth 2.0 overview][oauth] ("Refresh token
expiration"): a project with an external user type and publishing status "Testing" "is
issued a refresh token expiring in 7 days". So **a test mailbox needs "Reconnect" about
once a week**: the app shows `reconnect_needed` when Google answers `invalid_grant`. This
is expected in testing and is not a bug. Google also invalidates a refresh token when the
user changes their password (for Gmail scopes), revokes the access, or does not use it for
six months.

### A3. OAuth client

**Clients → Create client → Web application.**

- **Authorized redirect URI**: exactly the URL of the API's callback endpoint,

  ```
  http://localhost:8010/api/v1/gmail/oauth/callback
  ```

  for a local run on port 8010. Google requires an exact match with the value the server
  sends (scheme, host, port, path, no trailing slash) and HTTPS, except for `localhost`.
  Behind a reverse proxy use the public URL, e.g.
  `https://jobs.example.org/api/v1/gmail/oauth/callback`.
- Copy the **client ID** and **client secret**.

The browser must reach the callback on the **same origin** it uses for the app, because
the callback is checked against the session cookie that started the sign-in. If you open
the app at `http://localhost:8010`, the redirect URI must use `localhost:8010` too (not
`127.0.0.1`).

### A4. Server settings

Generate the key that encrypts stored tokens:

```bash
uv run python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Add to `.env` (never commit it):

```bash
GOOGLE_CLIENT_ID=<client id>.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=<client secret>
GOOGLE_REDIRECT_URI=http://localhost:8010/api/v1/gmail/oauth/callback
TOKEN_ENCRYPTION_KEY=<the generated key>
# Optional
GMAIL_SYNC_INTERVAL_MINUTES=15      # background sync cadence, 1–1440
GMAIL_SCHEDULER_ENABLED=true        # false: sync only on "Sync now"
GMAIL_RETURN_PATH=/gmail            # web-app path the browser returns to after Google
COOKIE_SECURE=false                 # only for plain-http local testing
JOBCOPILOT_OFFLINE=false            # offline mode never contacts Google
```

| Setting | Missing or wrong |
|---|---|
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | `GET /gmail/status` lists them in `missing_settings`; starting the sign-in answers `gmail_not_configured` (503). |
| `TOKEN_ENCRYPTION_KEY` | Missing or not a Fernet key: `gmail_token_key_missing` (503) with the command above. Tokens are never stored unencrypted. |

Keep `TOKEN_ENCRYPTION_KEY` stable and backed up separately from the database. If it
changes, stored tokens cannot be decrypted; every mailbox then shows "reconnect needed"
(imported evidence is not encrypted with it and stays readable).

### A5. First run: what to check

Start the API (`uv run uvicorn app.api.main:app --host 127.0.0.1 --port 8010`), sign in,
then on the Gmail page:

1. `GET /gmail/status` → `configured: true`.
2. "Connect Gmail" → Google's consent screen shows **only** "View your email messages and
   settings". Leave the checkbox ticked; a grant without it is refused
   (`gmail_scope_mismatch`).
3. Back in the app: `?gmail=connected`, status `connected`, `data_origin: "live"`.
4. Preview → Import → "Sync now".
5. "Disconnect", then confirm at
   [myaccount.google.com/connections](https://myaccount.google.com/connections) that the
   app is no longer listed.

Since this flow has not been run against Google yet, treat the first run as the
verification, and check in particular: that Google accepts the consent URL with the PKCE
parameters, that the first incremental sync after an import succeeds (cursor taken from
`users.getProfile`), and that searches find German mail as expected (GMAIL.md §11).

| Problem | Likely cause |
|---|---|
| `redirect_uri_mismatch` on Google's page | The URI in the client differs from `GOOGLE_REDIRECT_URI` by a character. |
| "Access blocked" / `access_denied` | The Google account is not in **Test users**. |
| `?gmail=error&reason=gmail_oauth_state_invalid` | The sign-in took longer than 10 minutes, was opened in another browser or profile, or the callback host differs from the app's host (no session cookie). |
| `reason=gmail_oauth_failed` with "offline access" | Google returned no refresh token. Remove the app in the Google account, then connect again. |
| `reason=gmail_account_mismatch` | A different address was connected before. Delete its imported data first. |
| `reconnect_needed` after about a week | The 7-day refresh-token lifetime of "Testing" (A2). |

---

## Part B — public distribution

Everything in Part A stays the same technically. What changes is that Google must verify
the app before the publishing status can be "In production" for a restricted scope without
the unverified-app screen and the test-user list. Sources: Google's
[Gmail scopes page][scopes] and [restricted scope verification][restricted], read on
2026-12-01. **None of this has been started for this project.**

### B1. Why it applies

`gmail.readonly` is a **restricted** scope. Google's scopes page: "If your public
application uses scopes that permit access to certain user data, it must complete a
verification process", and for restricted scopes: "If you store restricted scope data on
servers (or transmit), then you must go through a security assessment." This app runs on a
server, stores tokens and message metadata there: the assessment applies.

There is no narrower scope that fits: `gmail.metadata` is also restricted and excludes the
body, which the classifier needs for candidate messages.

### B2. What Google requires

| Requirement | Detail |
|---|---|
| Scope justification | Declare `gmail.readonly` on the Data Access page, describe the feature, and explain why a narrower scope is not enough. |
| Brand verification | App name, support email, home page and privacy policy on the consent screen; domain ownership verified in Search Console. |
| Home page | Public (no login), describes the app, links to the privacy policy. A store listing or social page does not count. |
| Privacy policy | On the same domain as the home page, linked from the consent screen; discloses how Google user data is accessed, used, stored and shared; matches actual practice. |
| Limited Use | Compliance with the Google API Services User Data Policy including its Limited Use requirements; the app must be one of the permitted application types. |
| Demo video | Unlisted YouTube video, in English, showing the whole consent flow (app name, OAuth client ID visible in the address bar) and the features that use the scope. |
| Security assessment (CASA) | By an independent assessor approved by Google, against the App Defense Alliance's Cloud Application Security Assessment. Repeated **at least every 12 months** after the Letter of Assessment. The assessor's fee is the operator's cost. |
| Time | Google: restricted-scope verification "can potentially take several weeks". |

Exemptions Google lists: personal use (you and a few people you know), development and
testing (Part A), internal use within one Google Workspace organisation (user type
"Internal"). A Workspace organisation running this for its own members can use "Internal"
and needs no verification.

### B3. What the operator must prepare for this app

- A public home page and privacy policy for the deployment. The privacy policy can be
  written from GMAIL.md §8 (what is stored and never stored) and §9 (deletion), plus who
  operates the server and where.
- A Limited Use statement. This app's behaviour fits it as built: mail is used only for
  the user-facing feature, not transferred to third parties, not used for advertising, not
  read by humans, and **not sent to any AI model**. Adding model processing of mail later
  would change that statement and needs its own review (GMAIL.md §4).
- Deployment hardening an assessor will look at: HTTPS only (`COOKIE_SECURE=true`),
  `TOKEN_ENCRYPTION_KEY` from a secret store, database file permissions and backups,
  dependency and vulnerability scanning, logging without personal data (already the rule in
  this code base), an incident and deletion process.
- Operational items not built here: key rotation for `TOKEN_ENCRYPTION_KEY` (today a
  changed key means every user reconnects), `VACUUM` after deletions, and more than one API
  process (the sync lease and the scheduler assume one).

### B4. Without verification

In production status without verification, Google shows an "unverified app" warning and
limits how many users can grant access; in testing status only listed test users can
connect and refresh tokens last 7 days. The exact user cap is in Google's verification
help pages and was not confirmed for this document.

[scopes]: https://developers.google.com/workspace/gmail/api/auth/scopes
[oauth]: https://developers.google.com/identity/protocols/oauth2
[restricted]: https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification

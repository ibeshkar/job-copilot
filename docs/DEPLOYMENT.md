# Deployment: self-hosting on one Linux host

The reference deployment is **Docker Compose on a single Linux host**. No hosting provider was
specified for this project, so nothing here is tied to one. Publishing to a live host is a
decision for the owner; this document describes the procedure and what was tested locally.

**One sentence:** three containers — an HTTPS proxy, the web app and the API — where the
browser only ever talks to the proxy, and everything the app stores lives in one Docker volume.

```
browser ──HTTPS──▶ proxy (Caddy :443) ──▶ web (Next.js :3000) ──▶ api (FastAPI :8000)
                                                                      │
                                                              volume "data" (/data)
```

| Container | Image | Published ports | Outbound network | Writes to |
|---|---|---|---|---|
| `proxy` | `caddy:2.10-alpine` | 80, 443 | yes (certificates) | its own volumes (certificates) |
| `web` | built from `web/Dockerfile` | none | no | nothing (read-only) |
| `api` | built from `Dockerfile` | none | yes (model provider, job boards, Google) | the `data` volume |

All three run with a read-only root file system, no Linux capabilities (the proxy keeps only
the one to bind ports 80/443) and `no-new-privileges`. The API and the web app run as
unprivileged users.

---

## 1. Scope: what this setup is for

- **One host, one API process.** Background runs, the workflow checkpointer and the mailbox
  sync scheduler live inside the API process (`docs/PERSISTENCE.md`). Do not raise
  `--workers`, and do not run two `api` containers on the same volume as a scaling model.
- **SQLite on a local disk.** The `data` volume must be on a local file system, not NFS/SMB.
- **A handful of users.** Accounts are created by the first registration and afterwards by
  the administrator (section 5).

## 2. Prerequisites on the host

- Linux with Docker Engine and the Compose plugin (`docker compose version` ≥ 2.24 — the
  compose files use `env_file.required` and `!reset`/`!override`).
- For a public host name: a DNS record pointing at the host, and ports **80 and 443**
  reachable from the internet (Caddy needs them to obtain the certificate).
- About 2 GB of disk for the images, plus your data.

## 3. Try it first: the offline demo

No keys, no paid calls, nothing leaves the machine. The model, embeddings, web search, job
boards and mailbox are local stand-ins with synthetic data, and the app labels their results
as fixture data (`docs/OFFLINE.md`). The demo uses its own volume, so it never mixes with a
real installation.

```bash
docker compose -f compose.yaml -f compose.offline.yaml up -d --build
# when 80/443 are taken on your machine:
HTTP_PORT=8080 HTTPS_PORT=8443 docker compose -f compose.yaml -f compose.offline.yaml up -d --build
```

Open `https://localhost` (or `https://localhost:8443`). The certificate comes from Caddy's
local authority, so the browser warns once; accept it for this test. With non-default ports,
type the `https://…:8443` address directly: Caddy's http→https redirect from port 8080 points
at the standard port 443, not 8443. Register the first
account and follow the journey in the README ("Offline demo").

Stop and remove the demo, including its data:

```bash
docker compose -f compose.yaml -f compose.offline.yaml down -v
```

## 4. Real installation

### 4.1 Configuration

```bash
cp .env.example .env      # then edit .env
chmod 600 .env
```

| Variable | Needed for | Notes |
|---|---|---|
| `OPENROUTER_API_KEY` | every AI feature | Without it the app starts and shows what is not configured |
| `TAVILY_API_KEY` | company research | optional |
| `TOKEN_ENCRYPTION_KEY` | Gmail tracking | a Fernet key; `docs/GMAIL_SETUP.md` shows how to create one. **Back it up separately**: without it stored mailbox tokens cannot be read |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | Gmail tracking | `docs/GMAIL_SETUP.md` |
| `ALLOW_REGISTRATION` | open sign-up | default `false`: only the first account can register itself |
| `LANGSMITH_*` | tracing | off by default; read `docs/SECURITY.md` §2 before switching it on |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | Adzuna as a job source | optional; free key from developer.adzuna.com. `ADZUNA_MONTHLY_CALLS` (default 900) is the budget for the whole server, `ADZUNA_COUNTRY` (default `de`) |
| `DISCOVERY_SCHEDULER_ENABLED`, `DISCOVERY_MAX_DAILY_SEARCHES` | daily saved searches | default `true` and 5 per user; the schedule runs inside the `api` container (`docs/DISCOVERY.md` §13) |

Settings for Compose itself (put them in `.env` too, or export them):

| Variable | Default | Meaning |
|---|---|---|
| `SITE_ADDRESS` | `localhost` | the host name users type, e.g. `jobs.example.org` |
| `HSTS_VALUE` | `max-age=0` | set to `max-age=31536000; includeSubDomains` once HTTPS works on the real host name |
| `HTTP_PORT`, `HTTPS_PORT` | `80`, `443` | published ports |
| `APP_VERSION` | `local` | tag of the images that are built and started (section 8) |

Secrets stay on the server: they are read by the `api` container only. The web container
gets one setting (`API_ORIGIN`, the internal address of the API), and nothing from `.env`
reaches the browser bundle.

### 4.2 HTTPS

Caddy handles certificates by itself:

- `SITE_ADDRESS=jobs.example.org` → a public certificate from Let's Encrypt, renewed
  automatically. Requires the DNS record and reachable ports 80/443.
- `SITE_ADDRESS=localhost` → a certificate from Caddy's own local authority (browser warning
  until that authority is trusted).
- Behind another TLS terminator (a cloud load balancer, a company proxy): this is a
  host-specific setup that was **not tested**. In short: let that proxy forward to the `web`
  container on port 3000 and drop the `proxy` service; keep `COOKIE_SECURE=true` as long as
  users reach the site over HTTPS.

The session cookie is `HttpOnly`, `SameSite=Lax` and HTTPS-only (`COOKIE_SECURE=true` is set
in `compose.yaml`). Do not serve the app over plain http.

### 4.3 Start

```bash
APP_VERSION=1.0.0 docker compose up -d --build
docker compose ps            # all three "healthy"
docker compose logs -f api   # first start: "API started (schema v…)"
```

Open `https://<SITE_ADDRESS>` and register. **The first account that registers claims the
installation** (and any data from an earlier single-user installation, section 6). After
that, registration is closed unless `ALLOW_REGISTRATION=true`.

## 5. Accounts

```bash
docker compose exec api python -m app.cli create-user someone@example.org
docker compose exec api python -m app.cli set-password someone@example.org
```

Both ask for the password on the terminal. `set-password` signs the account out everywhere.

## 6. Database migration

Migrations run **automatically when the API starts**. They are versioned and idempotent
(`app/db/migrations.py`). Before an existing database is changed, the API writes a copy next
to it: `/data/app.db.pre-migration-v<old version>-<timestamp>.bak`.

```bash
docker compose exec api python -m app.cli migrate    # prints the schema version
docker compose logs api | grep -i migration          # what was applied on this start
```

**Moving from the earlier Streamlit installation** (data in `data/runtime/` of the checkout):
copy that directory into the volume once, before the first start, then start the stack. The
first account that registers becomes the owner of the existing jobs, drafts, documents and
memory. If the copy contains `dev_settings.json` (written by the old app's developer page), it
is ignored: the model comes from `.env`, and the API logs a warning at startup until the file
is deleted (`docker compose exec api rm /data/dev_settings.json`).

```bash
docker compose create api
docker compose cp ./data/runtime/. api:/data/
docker compose run --rm --no-deps --user 0 --entrypoint chown api -R app:app /data
docker compose up -d
```

## 7. Backup and restore

Everything is in the `data` volume: `app.db` (jobs, drafts, accounts, mailbox links),
`checkpoints.db` (workflow state), `memory.db`, the knowledge base (`chroma/`), exports and
logs. They belong together, so the scripts stop the API for the few seconds a copy takes.

```bash
deploy/backup.sh                 # writes backups/jobcopilot-data-<UTC time>.tar.gz
deploy/restore.sh backups/jobcopilot-data-<UTC time>.tar.gz   # asks before replacing data
```

- The archive contains CVs, drafts and (encrypted) mailbox tokens. Store it like a secret and
  keep `.env` (with `TOKEN_ENCRYPTION_KEY`) in a **separate** backup.
- Schedule `deploy/backup.sh` with cron and copy the archives off the host. Test a restore
  before you rely on it.
- For the demo stack, prefix both commands with
  `COMPOSE="docker compose -f compose.yaml -f compose.offline.yaml"`.

## 8. Upgrade and rollback

Upgrade:

```bash
deploy/backup.sh
git pull                                   # or check out the release tag
APP_VERSION=1.1.0 docker compose up -d --build
docker compose ps && docker compose logs --tail 50 api
```

Rollback. A newer version may have changed the database, and migrations only go forward, so
going back means **old images + the backup from before the upgrade**:

```bash
git checkout <previous tag>
APP_VERSION=1.0.0 docker compose up -d --build     # the old images are still present locally
deploy/restore.sh backups/jobcopilot-data-<time before the upgrade>.tar.gz
```

Everything users did after that backup is lost by a rollback. If the upgrade applied no
migration (`docker compose logs api | grep -i migration` shows none), starting the old images
without a restore is enough.

## 9. Health checks and operation

| Check | What it tells you |
|---|---|
| `GET /api/health` | the API process answers (used by the container health check) |
| `GET /api/ready` | the database is reachable and migrated |
| `docker compose ps` | health of all three containers |

Logs go to the container output (`docker compose logs`, rotated at 5 × 10 MB) and to
`/data/app.log`. CV text, prompts with candidate data, email bodies and tokens are not logged
(`docs/SECURITY.md`).

A restart is safe at any time: `docker compose restart api`. Runs that were in progress are
marked "interrupted" and can be retried from the page that started them; saved drafts and
workflow state are read back from the volume. Daily saved searches keep their schedule in the
database: one that was due while the API was down runs once after the restart.

## 10. What was tested, and what was not

See the README section "Verification" for the commands and results of the last run.

- Tested locally (Docker Desktop on macOS, linux/arm64 containers): building both images from
  the lock files, starting the stack in offline mode, sign-up and the main journey through
  `https://localhost`, restart of the services with data kept, backup and restore.
- **Not tested:** a public host name with a Let's Encrypt certificate, a Linux host other than
  the Docker Desktop VM, linux/amd64 images, running behind another TLS terminator, and the
  live Google sign-in.

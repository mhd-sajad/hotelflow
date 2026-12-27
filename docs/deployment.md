# Deployment on Azure (design)

> Status: design approved by the owner (19 Dec 2026, PR 40). Step 2 (cloud-ready code) built;
> steps 3–5 to follow. Measured numbers from step 2 are marked *(measured)*.
> Implements SPEC §12 (Cloud), AC-10 (deploy part), closes SPEC §19 open questions 2 and 3.
> Decisions behind it are rows dated 2026-12-19 at the bottom of `docs/decisions.md`.

Owner decisions this design follows (19 Dec): Azure Container Apps (consumption) on the Azure for
Students subscription, region Central India (nearest allowed region if the student policy blocks
it), one resource group `rg-hotelflow-prod`; PostgreSQL Flexible Server Burstable B1MS (free
12-month tier); Azure Blob Storage for room photos; images on GitHub Container Registry (no Azure
Container Registry); secrets in Container Apps secrets / Key Vault and GitHub environment secrets;
Langfuse Cloud (EU); MLflow stays local; LLM unchanged (Groq → NIM fallback); a ₹1,000/month
budget alert is set and everything must fit inside it.

## 1. Build order (one PR each)

| Step | PR | What | Proved by |
|---|---|---|---|
| 1 | PR 40 | `docs/deployment.md`, SPEC v2.15 (§12, §14, §16 AC-10, §17.2, §19), decision rows | Owner review |
| 2 | PR 41 | Blob photo storage, production settings (public URL, CORS, `sslmode=require`, pool for B1MS, nginx `Host` for internal ingress), migrations that run without superuser, models baked into the API image, production seed, `demo.sh reset` guard | Unit + integration tests, `docker.yml` |
| 3 | PR 43 | Bicep in `infra/azure/` + parameters, `az deployment group what-if` output in the PR | what-if output |
| 4 | PR 44 (+ PR 45 first-deploy fixes) | `.github/workflows/deploy.yml` (tests → images → migrate → deploy → smoke) with OIDC | First green run |
| 5 | this one | `docs/runbook.md`, `docs/test-report.md` AC-10 deploy part | Recorded deploy + public-URL check |

Step 1 was approved by the owner on 19 Dec; each later step is its own PR. First green deploy: run #4, 22 Dec (`docs/test-report.md`). Operating steps: `docs/runbook.md`.

## 2. Architecture

```mermaid
flowchart LR
  guest([Guest / manager browser]) -- HTTPS --> web
  subgraph rg["Resource group rg-hotelflow-prod (Central India)"]
    subgraph cae["Container Apps environment cae-hotelflow-prod (Consumption)"]
      web["Container App web<br/>nginx + React build<br/>public ingress, 0..1"]
      api["Container App api<br/>FastAPI + LangGraph + models<br/>internal ingress, 0..1"]
      sum["Job summary<br/>cron every 15 min<br/>python -m hotelflow.jobs --once"]
      mig["Job migrate<br/>manual trigger, per deploy<br/>alembic + seed + PDFs"]
    end
    pg[("PostgreSQL Flexible Server<br/>B1MS, PG16, 32 GB<br/>vector + btree_gist, SSL")]
    blob[("Storage account<br/>Standard LRS, private<br/>container media")]
    law["Log Analytics<br/>30 days, daily cap"]
  end
  web -- "/api, /media, WebSocket (internal)" --> api
  api --> pg
  sum --> pg
  mig --> pg
  api --> blob
  cae -. logs .-> law
  api -- HTTPS --> groq["Groq → NIM (LLM)"]
  sum -- HTTPS --> groq
  api -- HTTPS --> lf["Langfuse Cloud EU"]
  sum -- HTTPS --> lf
  gh["GitHub Actions<br/>environment production"] -- "OIDC login" --> rg
  gh -- "push images" --> ghcr["ghcr.io<br/>hotelflow-api, hotelflow-web"]
  ghcr -- "pull (public images)" --> cae
```

**Request path.** Only `web` has a public URL
(`https://ca-hotelflow-web.<env-id>.centralindia.azurecontainerapps.io`). The browser calls its own
origin, exactly as in the local demo; nginx in the web image (PR 28) proxies `/api` (including the
live WebSocket) and `/media` to `API_URL=http://ca-hotelflow-api`, the API's internal address in
the same environment. The API has **internal ingress only**, so it is not reachable from the
internet except through the web app. Because the browser only ever talks to one origin, CORS is not
needed for the app itself; `CORS_ORIGINS` is still set to the public URL. Container Apps route
internal traffic by the `Host` header, so nginx sends the API's own name instead (web image env
`API_HOST=ca-hotelflow-api`; the public host goes in `X-Forwarded-Host`). Behind two proxies the
rightmost `X-Forwarded-For` entry would be nginx itself, so nginx passes the guest's IP for the
SEC-07 rate limits in `X-HotelFlow-Client-IP` (`REAL_IP_FROM_XFF=on`: the last entry the
platform's front proxy added), and the API trusts it with `TRUSTED_PROXY=true`.

**Long answers (27 Dec).** The full bookings list (about 150 KB of JSON) was cut off on the way to
the browser (`ERR_HTTP2_PROTOCOL_ERROR`). The API now compresses its answers (that list is about
17 KB), nginx keeps a whole answer in memory instead of a temp file, and it no longer sends
`Connection: close` to the API's ingress. `docs/decisions.md` (27 Dec) says what is proven.

**Why these pieces.** The API image already runs migrations, the seed and the BR-42 job as other
commands (PR 28), so the two jobs reuse the API image with a different command. Nothing runs all
the time: both apps scale to zero, the summary job runs for under a minute per execution and the
migrate job only on deploy.

## 3. Resources, SKUs and monthly cost

Names use the Azure abbreviation prefixes; names that must be globally unique get a short suffix
from `uniqueString(resourceGroup().id)` (shown as `<sfx>`).

| Resource | Name | SKU / size | Settings that keep cost down | Est. cost / month |
|---|---|---|---|---|
| Container Apps environment | `cae-hotelflow-prod` | Workload-profiles environment (`environmentMode: WorkloadProfiles`, pinned), **Consumption** profile only | No VNet, no dedicated profile | ₹0 (no charge for the environment) |
| Container App `web` | `ca-hotelflow-web` | 0.25 vCPU, 0.5 GiB | min 0, max 1, public ingress | inside free grant |
| Container App `api` | `ca-hotelflow-api` | **1.5 vCPU, 3 GiB** *(measured: peak 1.65 GiB and rising under load, see below)* | **min 0**, max 1, internal ingress | inside free grant (see below) |
| Container Apps Job `summary` | `caj-hotelflow-summary` | 0.25 vCPU, 0.5 GiB | cron `*/15 * * * *`, timeout 300 s, retry 0, parallelism 1 | inside free grant |
| Container Apps Job `migrate` | `caj-hotelflow-migrate` | **1 vCPU, 2 GiB** *(step 3: the demo PDF ingestion loads e5)* | manual trigger, timeout 1800 s, retry 0 | ≈ ₹0 |
| Container Apps Job `demo-data` | `caj-hotelflow-demo-data` | 0.5 vCPU, 1 GiB | manual trigger only (`demo-data.yml`), timeout 900 s, retry 0 | ≈ ₹0 |
| PostgreSQL Flexible Server | `psql-hotelflow-<sfx>` | **Burstable B1MS**, PG 16, 32 GB P4 storage, 7-day backup, HA off, geo-backup off, storage autogrow off | Public access + firewall, SSL required | ₹0 for 12 months (free tier: 750 h B1MS + 32 GB storage + 32 GB backup) |
| Storage account | `sthotelflow<sfx>` | StorageV2, **Standard LRS**, Hot, private | Anonymous access off, one container `media` | ₹0 for 12 months (5 GB LRS hot free); photos are a few MB |
| Log Analytics workspace | `log-hotelflow-prod` | PerGB2018 | Retention **30 days**, daily cap **0.15 GB** | ₹0 (first 5 GB/month free; the cap keeps it under 4.5 GB) |
| Managed certificate | only with a custom domain (step 3) | Container Apps managed certificate | Renewed by Azure | ₹0 (free) |
| Images | `ghcr.io/mhd-sajad/hotelflow-api`, `…/hotelflow-web` | GHCR, **public** packages | Tagged by git SHA | ₹0 (public packages are free) |
| Langfuse Cloud (EU) | project `hotelflow` | Hobby | 50k units/month, 30 days of data | ₹0 |
| Egress | — | — | First 100 GB/month free | ₹0 |
| Key Vault | not created (see §5) | — | — | ₹0 |
| **Total (first 12 months)** | | | | **≈ ₹0–400 / month**, well under the ₹1,000 alert |

**Container Apps free grant** (per subscription per month, always free): 180,000 vCPU-seconds,
360,000 GiB-seconds and 2 million requests. A replica that is running is billed at the *active*
rate unless it is at a non-zero minimum and idle; scaled-to-zero apps cost nothing; jobs are billed
only while an execution runs.

Rough usage per month (assumes 20 hours of visitor/demo time):

| Consumer | vCPU-s | GiB-s |
|---|---|---|
| `summary` job: 96 runs/day × 30 days × ~60 s (start + run) × 0.25 vCPU / 0.5 GiB | 43,200 | 86,400 |
| `migrate` job: ~20 deploys × ~120 s × 1 vCPU / 2 GiB | 2,400 | 4,800 |
| `api`: 20 h awake × 1.5 vCPU / 3 GiB (a replica stays up ~5 min after the last request) | 108,000 | 216,000 |
| `web`: 20 h awake × 0.25 vCPU / 0.5 GiB | 18,000 | 36,000 |
| **Total** | **171,600** (grant 180,000) | **343,200** (grant 360,000) |

So about 21 awake hours a month are free. Past the grant, at list prices (US$ 0.000024 per active
vCPU-s, US$ 0.000003 per GiB-s, converted at ₹90 per US$; check the Azure pricing calculator for
Central India), **one extra hour with the API and web awake costs about ₹17**. The ₹1,000 alert is
roughly 60 extra awake hours.

**API size *(measured, 19 Dec)*.** Locally on NIM with both models loaded at start: 1.31 GiB after
start; 1.52 GiB after 8 chats and one PDF ingestion; **1.65 GiB peak** with 16 chats in parallel and
two PDF ingestions, and the resident size was still rising (1.50 → 1.72 GiB). That leaves only
~17 % under 2 GiB, so by the owner's rule the API gets **1.5 vCPU / 3 GiB** (Bicep parameters
`apiCpu`, `apiMemory`). Re-check on Azure after a week (Container App → Metrics → Memory working
set); if it stays well under 2 GiB, 1 vCPU / 2 GiB saves about a third.

**The one thing that can blow the budget: `api` min replicas left at 1.** An always-on 1.5 vCPU /
3 GiB replica costs about ₹3,200/month even at the idle rate. The runbook ("Demo day") sets min
replicas to 1 only for a demo and back to 0 afterwards, and `deploy.yml` always deploys with 0
(the Bicep parameter `apiMinReplicas` defaults to 0). An open WebSocket keeps the API replica
awake, so the manager portal closes its live connection after **15 minutes in a hidden tab** and
reconnects (and reloads) when the tab is visible again (`web/src/api/live.ts`); a visible portal
tab still keeps the API awake until it is closed.

**After the free year** (12 months after the Azure for Students subscription started, which was before Dec 2026; check Portal → Subscriptions): PostgreSQL B1MS + 32 GB costs about ₹1,500/month and Blob a
few rupees, which is over the alert. Before then: stop or delete the server, or move to a paid
plan on purpose.

## 4. Configuration in production

| Setting | Value | Where it comes from |
|---|---|---|
| `HOTELFLOW_ENV` | `production` (new, step 2) | Bicep, plain env |
| `PUBLIC_BASE_URL`, `CORS_ORIGINS` | `https://ca-hotelflow-web.<env-id>.<region>.azurecontainerapps.io` | Bicep (from the environment's default domain) |
| `DATABASE_URL` | `postgresql+psycopg://hotelflow_app:<pw>@<server>.postgres.database.azure.com:5432/hotelflow?sslmode=require` | Bicep builds it; password from secret `PG_APP_PASSWORD` |
| `MIGRATION_DATABASE_URL` | same server, admin login `hfadmin`, `sslmode=require` (migrate job only) | Bicep; password from secret `PG_ADMIN_PASSWORD` |
| DB pool (API) | `DB_POOL_SIZE=5`, `DB_MAX_OVERFLOW=5` (new, step 2; local default stays 10/20) | Bicep, plain env |
| `MEDIA_STORAGE` | `azure_blob` | Bicep |
| `AZURE_STORAGE_CONNECTION_STRING` | built in Bicep from the storage account's key | Never leaves Azure |
| `AZURE_STORAGE_CONTAINER` | `media` (new, step 2) | Bicep |
| `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE` | `1` (models are in the image) | API image |
| `LLM_PROVIDERS` | `groq,nim` (unchanged) | Bicep |
| `GROQ_API_KEY`, `NVIDIA_API_KEY` | — | GitHub secrets |
| `LANGFUSE_HOST` | `https://cloud.langfuse.com` | Bicep |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | project `hotelflow` keys | GitHub secrets |
| `JWT_SECRET` | 48+ random bytes | GitHub secret |
| `STAFF_PASSWORD` | demo staff password for production (new, step 2) | GitHub secret; the seed refuses `demo-password` in production |
| `TRUSTED_PROXY` | `true` (behind Container Apps' Envoy and nginx) | Bicep |
| `PRELOAD_MODELS`, `HF_HUB_OFFLINE` | `true`, `1` | API image |
| web: `API_URL`, `API_HOST`, `REAL_IP_FROM_XFF` | `http://ca-hotelflow-api`, `ca-hotelflow-api`, `on` | Bicep |
| `INJECTION_MODE` | `monitor` (unchanged) | Bicep |
| `LIVE_UPDATES` | `on` | Bicep |
| `MLFLOW_TRACKING_URI` | not set (MLflow stays local) | — |

**Database connections (B1MS).** B1MS allows 50 connections, 35 of them for users (15 reserved).
Budget with `api` max 1 replica: API pool 5 + overflow 5 = 10, LangGraph checkpointer and the live
listener ≤ 4, summary job ≤ 2, migrate job ≤ 2, owner `psql` ≤ 2 → **≤ 20 of 35**. The API's
`max replicas = 1` is what keeps this true; raising it means lowering the pool first.

**Database access.** Public access with SSL required, the firewall rule "Allow public access from
Azure services" (`0.0.0.0`) because consumption Container Apps have no fixed outbound IP without a
VNet, and optionally the owner's own IP for `psql`. Both database logins have long random
passwords; the app role has no `BYPASSRLS` and owns nothing (SEC-04), unchanged.

**Extensions.** Bicep sets the server parameter `azure.extensions = VECTOR,BTREE_GIST`; the admin
login (member of `azure_pg_admin`) can then `CREATE EXTENSION` both.

**Roles without superuser (built in step 2).** Azure's admin login has `CREATEROLE` but is not a
superuser. In PG 16 only a superuser may name the `SUPERUSER`/`BYPASSRLS` attributes, and giving a
function to another role needs `SET ROLE` rights on it plus `CREATE` on the schema for that role;
migrations 0001, 0005 and 0006 failed on such an admin. They now use two helpers in
`hotelflow/db/roles.py`: as a superuser the attributes are set as before; otherwise they are
checked (the migration stops if `hotelflow_app` or `hotelflow_lookup` has any of them), and the
owner change grants the admin `SET`-only membership (`INHERIT FALSE`) and lends `CREATE` on
`public` just for that statement. The grants on the lookup functions now come before the owner
change. `tests/security/test_managed_server_migration.py` runs `alembic upgrade head` as a
non-superuser admin on a throw-away database and checks that both roles have no `rolsuper` /
`rolbypassrls`, the app role owns nothing, RLS is forced and only the app role may run the
lookups. The admin login is the table owner (as `hotelflow` is locally), so
`FORCE ROW LEVEL SECURITY` keeps RLS on for it too. No separate bootstrap script is needed.

**AI models baked in (built in step 2).** The API image downloads `intfloat/multilingual-e5-small`
and the ProtectAI DeBERTa classifier at **pinned revisions** in a build stage
(`python -m hotelflow.model_files download`: only the safetensors weights, configs and tokenizers,
~1.2 GB), and runs with `HF_HUB_OFFLINE=1` so the container never reaches Hugging Face. The API
loads both in its startup (`PRELOAD_MODELS=true`), before `/health` answers, so the startup probe
covers the wait instead of the first guest; `docker.yml` checks they load with `--network none`.
While measuring, concurrent first chats loaded the models in parallel and could leave the
injection classifier off for the life of the process; both now load once under a lock. This replaces PR 28's "download on
first start into a volume" (Container Apps have no cheap persistent volume, and a download on every
cold start would add a minute and depend on Hugging Face). Image size grows by about 1 GB.

**Room photos (step 2).** `MEDIA_STORAGE=azure_blob` stores the same WebP files (random names,
validated and resized as today) as blobs in the private container `media`. The API serves
`GET /media/rooms/<id>.webp` by reading the blob, with `Cache-Control: public, max-age=31536000,
immutable` (names never change). URLs stay `/media/...`, so the web app and the database rows don't
change. The storage account has anonymous access off.

**Production seed (built in step 2).** The migrate job runs `python -m hotelflow.db.seed` without
`--reset` (creates the two demo hotels only if they are missing, and sets `STAFF_PASSWORD` on their
staff logins, so changing the secret and re-deploying rotates it) and `python -m hotelflow.rag.ingest --demo`
(an identical PDF is skipped, AC-17). Visitors can chat with both demo hotels. Staff logins use
`STAFF_PASSWORD` from a secret; with `HOTELFLOW_ENV=production` the seed refuses a missing password,
`demo-password` or one shorter than 12 characters. `scripts/demo.sh reset` and `seed --reset` refuse to run when
`HOTELFLOW_ENV=production` or the database host is not local.

**Demo data on the hosted copy (owner, 22 Dec).** Two production-safe commands in
`hotelflow/db/seed/demo_data.py`, run by hand from `.github/workflows/demo-data.yml` as an execution
of the job `caj-hotelflow-demo-data` (migrate job's image and secrets, plus the Blob settings):
`clean-demo-activity` (typed `CLEAN DEMO`) and `remove-demo-hotels` (typed `REMOVE DEMO`). They
only touch the two demo hotels; how to run them is in `docs/runbook.md`. No nightly clean (owner,
22 Dec). Because the migrate job seeds on every deploy, removed demo hotels stay removed only with
`SEED_DEMO_HOTELS=false` (a GitHub variable in the `production` environment that `deploy.yml` passes
to the migrate job).

**Summary job (BR-42).** `python -m hotelflow.jobs --once` already exists; it never imports torch,
transformers or the models (`tests/integration/test_summary_job_imports.py`), so 0.25 vCPU /
0.5 GiB is enough. The scheduled job calls it every 15 minutes (instead of every minute in the local demo) to stay inside the free grant. A
conversation still ends after 30 idle minutes (BR-42), but its summary can appear up to 15 minutes
later than locally. Before a demo the owner can run it at once (runbook:
`az containerapp job start -n caj-hotelflow-summary -g rg-hotelflow-prod`).

**Prompts.** The migrate job also runs `python -m hotelflow.llm.prompts sync` when Langfuse keys are
present, so Langfuse Cloud holds the `production` label of every prompt; the git fallback in
`prompts/` still works if Langfuse is unreachable.

**Bicep (step 3).** `infra/azure/` holds `main.bicep` (every resource in the table above),
`web.bicep` (the web app as a module, so the custom-domain binding lives in one place),
`main.bicepparam` (sizes and switches; every secret, image and per-deploy switch is read from an
environment variable with `readEnvironmentVariable`, so nothing secret is in the file) and
`what-if.sh` (preview with placeholder secrets, for Cloud Shell). `docker.yml` builds both files on
every push and fails on any linter warning. Images are parameters: `apiImage`, `webImage` and
`jobImage` (migrate, summary and demo-data jobs; defaults to `apiImage`), so a deploy can move the
jobs to the new image, run the migration, and only then move the apps (§6).

**Custom domain (optional, step 3).** Parameter `customDomain` (empty by default; GitHub variable
`CUSTOM_DOMAIN`). The web app gets the hostname and a **free managed certificate** that Azure renews.
Azure issues the certificate only for a hostname that is already on the app, so a new domain takes
two deploys: the first adds the hostname unbound and creates the certificate (`customDomainBound`
false), the second binds it (true); `deploy.yml` (step 4) sets `customDomainBound` itself once the
certificate exists. Before the first deploy, create two DNS records at your registrar: `CNAME
<sub>.<domain> → ca-hotelflow-web.<env default domain>` (the `defaultUrl` output without `https://`)
and `TXT asuid.<sub>.<domain> → <customDomainVerificationId output>`. For an apex domain set
`CUSTOM_DOMAIN_VALIDATION=HTTP` and use an A record to the environment's static IP instead of the
CNAME. With a custom domain, `PUBLIC_BASE_URL` (hotel links, QR codes) uses it; the default URL keeps
working. **Live since 22 Dec: `hotelflow.mhdsajad.me`** (runs #7 and #8; `docs/runbook.md` "Custom domain").

## 5. How secrets flow

```
GitHub environment "production" secrets
   │  (only jobs that declare environment: production can read them; branch rule: main only)
   ▼
deploy.yml ──az deployment group create (Bicep @secure() parameters, masked in logs and what-if)──▶
   Container Apps secrets (encrypted at rest, per app/job)
   ▼
env vars with secretRef in each container  →  the app reads os.environ, as today
```

- **Nothing in the repo**: no `.env`, no keys in Bicep parameter files (the `.bicepparam` file names
  only non-secret values; secrets are passed on the command line from `${{ secrets.* }}`).
- The storage connection string is built inside Bicep (`listKeys`) and goes straight into a
  Container Apps secret; it never passes through GitHub.
- Each app or job gets only the secrets it needs: `web` none; `api` DB app password, JWT, LLM and
  Langfuse keys, storage; `summary` DB app password, LLM and Langfuse keys; `migrate` both DB
  passwords, staff password, Langfuse keys.
- **No Key Vault** (decision row): Key Vault references from Container Apps need a managed identity
  plus a role assignment, which means giving the deploy identity Owner/User Access Administrator
  rights. Container Apps secrets are encrypted at rest and meet SEC-06 ("environment variables /
  Key Vault"). Rotation = change the GitHub secret and re-run `deploy.yml`.
- **Azure login uses OIDC**: GitHub's token is exchanged for an Azure token through a federated
  credential bound to `repo:mhd-sajad/hotelflow:environment:production` (and its immutable-ID form
  `repo:mhd-sajad@218607823/hotelflow@1489949335:environment:production`, which GitHub presents
  today, §8 step 5); no Azure password or
  client secret is stored anywhere.
- **GHCR**: the repo is public, so the two image packages are made public and Container Apps pull
  them without credentials. Images contain no secrets (`.dockerignore`, PR 28 smoke checks).

## 6. Deploy and rollback

**On every merge to `main`** (`.github/workflows/deploy.yml`, built in step 4; GitHub environment
`production` for the Azure job only, concurrency group `deploy-production`, never cancelled):

1. **Tests**: ruff, unit, security, concurrency, integration (same as the `backend` job in `ci.yml`,
   LLM mocked) and the web lint/test/build. A failure stops the deploy.
2. **Images**: build `hotelflow-api` and `hotelflow-web`, push to GHCR tagged with the full git SHA
   (and `main`), using `GITHUB_TOKEN` (`packages: write`).
3. **Azure login** (OIDC).
4. **Infrastructure** (Bicep), only on the **first deploy** (no apps yet), when `infra/azure/**`
   changed since the previous push, when a custom domain is set but not bound yet, or on a manual
   run with `infra=true` (needed after changing a secret or a GitHub variable): `what-if` in the
   log, then `az deployment group create` with `apiMinReplicas=0`, the apps' current images
   (`apiImage`, `webImage`) and the new image for the jobs (`jobImage`), so no app runs new code
   before step 5. Without a Bicep run the three jobs are moved to the new image with
   `az containerapp job update` (and the migrate job gets the current `SEED_DEMO_HOTELS`).
   Before any of this, the job checks that both images can be pulled anonymously from GHCR.
5. **Migrate**: start an execution of `caj-hotelflow-migrate` (already on the new image) and wait
   for it (`infra/azure/run-job.sh`: `alembic upgrade head` → seed → demo PDFs → prompt sync; its
   log is printed in the run). A failed migration stops the deploy; the old revisions keep serving.
6. **Deploy**: update `ca-hotelflow-api` (with min replicas 0, max 1) and `ca-hotelflow-web` to the
   new image tags (single revision mode; revision suffix `r<run>-<attempt>-<short SHA>`, unique
   even when an old image is re-deployed). Container Apps start the new revision and move traffic
   once it passes its probes.
7. **Smoke test** on the public URL (`infra/azure/smoke.sh`, retries for up to 5 minutes for a
   cold start; with `SEED_DEMO_HOTELS=false` only the SPA and the hotel list; with a bound custom
   domain, both URLs): `GET /` is the
   SPA, `GET /api/hotels` lists both demo hotels, `GET /api/sunrise-inn/public` and
   `/api/lakeview-retreat/public` answer, and the guest pages `/sunrise-inn` and
   `/lakeview-retreat` load. (`/health` and `/ready` are checked by the Container Apps probes inside
   the environment; nginx doesn't expose them.) No chat message is sent, so deploys spend no LLM
   quota.

**Migrations must be backward compatible** (expand, then contract in a later PR): the old API
revision keeps running against the new schema between steps 5 and 6, and a rollback runs old code
on the new schema.

**Rollback.**
- *Bad code*: run `deploy.yml` by hand (`workflow_dispatch`) with `image_tag=<previous SHA>` and
  `skip_migrate=true`. It skips tests and builds, re-points the apps and the jobs at the old images
  and runs the smoke test (always set `skip_migrate`: the old image doesn't know a newer schema). Fastest manual path: `az containerapp update -n ca-hotelflow-api -g rg-hotelflow-prod
  --image ghcr.io/mhd-sajad/hotelflow-api:<sha>` (same for web).
- *Bad migration*: Alembic `downgrade` only if the migration has a tested downgrade; otherwise a
  point-in-time restore (7-day backup) to a new server and re-point the URLs (`docs/runbook.md` "Rollback"; re-pointing needs a server-name parameter in `main.bicep` first). Data
  written after the restore point is lost, so this is the last resort.
- *Bad infrastructure change*: revert the PR; the next deploy re-applies the old Bicep.

## 7. Cold start

Both apps scale to zero after about 5 minutes without requests (Container Apps' cooldown, 300 s).

| What | First request after idle | Why |
|---|---|---|
| `web` (nginx) | ~3–10 s | Small image, starts at once |
| `api` | **~30–90 s**, up to ~3 min if the node has to pull the image | Image ~2.5 GB (torch + two models); Python start + loading e5 and the classifier ~20–30 s |
| `summary` job | ~30–60 s per run | Same image, no models loaded |

How the app copes:
- Container Apps hold the request while the API replica starts, so the browser just waits; nginx's
  `proxy_read_timeout` for `/api` goes from 120 s to 180 s (step 2) so it doesn't give up first.
- The API's **startup probe** allows 180 s for `/health`; readiness uses `/ready` (database
  reachable). Traffic only goes to a ready replica.
- The guest chat's existing "Connection problem" line can show if the wait is longer than nginx's
  timeout; resending the message works once the API is up.
- **Before a demo**: set API min replicas to 1 about 10 minutes before and back to 0 afterwards
  (runbook). At the idle rate this costs about ₹4 per hour (₹17 per hour while chatting).

## 8. One-time owner steps (browser)

Do these once, in this order. Steps marked *(after step 3/4)* wait for those PRs.

**Azure portal**
1. **Check the allowed regions.** Subscriptions → *Azure for Students* → Policies → Assignments →
   "Allowed locations" (or "Allowed resource deployment regions") → Parameters. If **Central India**
   is not listed, tell me which regions are; I'll use the nearest (e.g. South India, then
   Southeast Asia) in the Bicep parameters.
2. **Register resource providers.** Subscriptions → *Azure for Students* → Settings → Resource
   providers → register `Microsoft.App`, `Microsoft.OperationalInsights`,
   `Microsoft.DBforPostgreSQL`, `Microsoft.Storage`, `Microsoft.ManagedIdentity` (each takes a
   minute).
3. **Create the resource group** `rg-hotelflow-prod` in the region from step 1.
4. **Create the deploy identity.** Recommended: a *user-assigned managed identity* (works even
   when a university tenant blocks app registrations): Managed Identities → Create → resource group
   `rg-hotelflow-prod`, name `id-hotelflow-deploy`, same region. Note its **Client ID**, and the
   **Tenant ID** and **Subscription ID** (Overview page).
   *Alternative if you prefer an app registration:* Microsoft Entra ID → App registrations → New
   registration `gh-hotelflow-deploy`, single tenant, no redirect URI; note Application (client) ID
   and Directory (tenant) ID.
5. **Add the federated credential.** On the identity: Settings → Federated credentials → Add →
   scenario *GitHub Actions deploying Azure resources* → Organization `mhd-sajad`, Repository
   `hotelflow`, Entity **Environment**, Environment name **`production`**, name `github-production`.
   (Subject becomes `repo:mhd-sajad/hotelflow:environment:production`; audience
   `api://AzureADTokenExchange`.) On an app registration it is under Certificates & secrets →
   Federated credentials, same values.
   **Also add the immutable-ID subject** (first deploy, 22 Dec): GitHub now presents this repo's
   OIDC subject with the account and repository ids,
   `repo:mhd-sajad@218607823/hotelflow@1489949335:environment:production`, and Azure matches the
   subject exactly (`AADSTS700213` otherwise). Add a second credential `github-production-ids`
   (scenario *Other issuer*: issuer `https://token.actions.githubusercontent.com`, that subject,
   audience `api://AzureADTokenExchange`). Keeping both does no harm. *(Done by the owner, 22 Dec.)*
6. **Give it access.** `rg-hotelflow-prod` → Access control (IAM) → Add role assignment →
   **Contributor** → Members: *Managed identity* `id-hotelflow-deploy` (or the app registration) →
   Review + assign. Scope is the resource group only.

**Langfuse Cloud**
7. Project `hotelflow` → Settings → API keys → Create → copy the public and secret key.

**GitHub** (repo Settings)
8. **Environment.** Environments → New environment `production` → Deployment branches and tags:
   *Selected branches* → add `main`. (Optional: add yourself as a required reviewer if you want to
   approve each deploy; then merge alone no longer deploys.)
9. **Environment secrets** (in `production`; repository secrets work too, but a secret in both places takes the environment value, see `docs/runbook.md`), generating passwords with a password manager
   (32+ characters, letters and digits only, to avoid URL-escaping problems):

   | Secret | Value |
   |---|---|
   | `AZURE_CLIENT_ID` | from step 4 |
   | `AZURE_TENANT_ID` | from step 4 |
   | `AZURE_SUBSCRIPTION_ID` | from step 4 |
   | `PG_ADMIN_PASSWORD` | new random password (database admin `hfadmin`) |
   | `PG_APP_PASSWORD` | new random password (`hotelflow_app`) |
   | `JWT_SECRET` | new random string, 48+ characters |
   | `STAFF_PASSWORD` | the demo staff password you will give to visitors/assessors (not `demo-password`) |
   | `GROQ_API_KEY` | your Groq key |
   | `NVIDIA_API_KEY` | your NIM key |
   | `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | from step 7 |

10. *(after the first `deploy.yml` run pushes images)* **Make the images public.** Your profile →
    Packages → `hotelflow-api` → Package settings → Change visibility → Public; same for
    `hotelflow-web`. Then re-run the failed `deploy to Azure` job (Actions → the run → Re-run
    failed jobs). Until then the first run stops at its first deploy step, "Images exist and are
    public", before it changes anything in Azure, with this instruction in the error.

**After that**, merging to `main` deploys. Nothing else needs a browser, except the optional
"min replicas 1 before a demo" (one CLI command or Container App → Scale → Min replicas).

## 9. What is not in scope

- VNet / private endpoint for PostgreSQL (needs a VNet-integrated environment and a private DNS
  zone, about ₹45/month and much more setup); revisit if the project outlives the course.
- MLflow in Azure (stays local, owner 19 Dec).
- Staging environment (one environment keeps the cost at zero; PRs are tested by `ci.yml`).
- Razorpay webhook (P3) can use this public URL later.

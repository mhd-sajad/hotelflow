# HotelFlow on Azure — runbook

How to operate the hosted copy. `docs/deployment.md` has the design and the reasons; this file has
the steps. Everything is in resource group `rg-hotelflow-prod`, Central India.

| What | Name |
|---|---|
| Public URL | **https://hotelflow.mhdsajad.me** (custom domain, since 22 Dec; hotel links and QR codes use it) |
| Default URL (keeps working) | https://ca-hotelflow-web.orangeplant-cf218372.centralindia.azurecontainerapps.io |
| Web app (public, nginx) | `ca-hotelflow-web` |
| API (internal, min 0, max 1) | `ca-hotelflow-api` |
| Jobs | `caj-hotelflow-migrate` (each deploy), `caj-hotelflow-summary` (every 15 min), `caj-hotelflow-demo-data` (by hand) |
| Database | PostgreSQL Flexible Server `psql-hotelflow-<sfx>` (B1MS, free for 12 months) |
| Photos | storage account `sthotelflow<sfx>`, container `media` |
| Workflows | `deploy` (every push to `main`, or by hand), `demo-data` (by hand) |

`<sfx>` is the six-character suffix Azure shows in the resource names. The CLI commands below run
in Azure Cloud Shell (portal → the `>_` icon), which is already logged in.

## First deploy (22 Dec 2026)

The first successful deploy was run #4 (manual, image `49c4780`, `infra=true`). The three runs
before it failed. What went wrong, so a rebuild doesn't hit it again:

- **Azure login `AADSTS700213`**: GitHub presents the immutable-ID subject
  `repo:mhd-sajad@218607823/hotelflow@1489949335:environment:production`. The identity
  `id-hotelflow-deploy` needs a federated credential with exactly that subject
  (`github-production-ids`, added 22 Dec) next to the classic one (`docs/deployment.md` §8 step 5).
- **GHCR packages private**: the deploy job stops at "Images exist and are public"; make both
  packages public, then *Re-run failed jobs* (done 22 Dec).
- **Express environment**: without `environmentMode`, Azure created `cae-hotelflow-prod` as an
  Express environment (no jobs, no `allowInsecure`). `main.bicep` now pins `WorkloadProfiles`
  (PR 45). The mode can't change in place, so an environment in another mode is deleted once, by
  hand, before the next deploy (`deploy.yml` stops with these commands if it finds one):

  ```bash
  az containerapp delete     -g rg-hotelflow-prod -n ca-hotelflow-web  --yes
  az containerapp delete     -g rg-hotelflow-prod -n ca-hotelflow-api  --yes   # if it exists
  az containerapp env delete -g rg-hotelflow-prod -n cae-hotelflow-prod --yes
  ```

  Then re-run the deploy workflow (Actions → deploy → Run workflow on `main`). The database and
  storage account are not touched.
- **PostgreSQL `ServerIsBusy`**: the server's configurations, firewall rules and database now
  deploy one after another (`dependsOn` chain in `main.bicep`, PR 45).
- **Azure internal server error on the web app**: one Bicep run failed with an `InternalServerError`
  from Azure while creating `ca-hotelflow-web`. Nothing was wrong with the template; **Re-run failed
  jobs** went through. If it happens again, re-run once before looking further.
- **Langfuse `UnauthorizedError` (401) in the migrate job**: the last migrate step, prompt sync,
  failed because the `LANGFUSE_PUBLIC_KEY` secret held the Langfuse **project ID**, not the public
  key. The keys are under Langfuse Cloud → project `hotelflow` → Settings → API keys: the public key
  starts with `pk-lf-`, the secret key with `sk-lf-`. The host is the EU one
  (`https://cloud.langfuse.com`, set in `main.bicep`); keys from a US project are refused there too.
  After fixing the secret, the deploy has to run with **`infra=true`** (next section).

In a healthy first sync the migrate log shows `Prompt '<name>-label:production' not found during
refresh, evicting from cache` for each prompt, then `updated: concierge, coordinator, …`. Those
warnings only mean the prompts didn't exist in Langfuse yet. When no prompt changed, a later sync
prints `updated: nothing (all up to date)`.

## Every deploy

Merging a PR into `main` deploys it (`deploy.yml`, `docs/deployment.md` §6): tests → images →
infrastructure (only when needed) → migrate job → apps → smoke test of the public URL. It takes
about 15–20 minutes with the tests and image builds; run #4, without them, took 8 minutes (Bicep
4 min, migrate 2 min, apps 30 s, smoke test 50 s including a 45 s cold start).

- **Watch it**: Actions → deploy → the run. The migrate job's log is printed in the "Migrate" step;
  the smoke test prints `ok` for every URL it checked.
- **If it fails before "Apps to the new image"**, the site still runs the previous version: the
  apps are only moved after a successful migration.
- **Only one deploy runs at a time**; a second merge waits for the first (never cancelled).

### After changing a secret or a GitHub variable

Secrets and variables (`SEED_DEMO_HOTELS`, `CUSTOM_DOMAIN`, `OWNER_IP`) reach Azure only through the
Bicep step, which a normal push skips when `infra/azure/` didn't change. So after changing one:

1. Change the secret or variable where it is stored. Secrets can be in two places, and `deploy.yml`
   reads both:
   - **Repository secrets**: Settings → Secrets and variables → Actions → *Repository secrets*. The
     eight app secrets (`PG_ADMIN_PASSWORD`, `PG_APP_PASSWORD`, `JWT_SECRET`, `STAFF_PASSWORD`,
     `GROQ_API_KEY`, `NVIDIA_API_KEY`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`) are here
     today (22 Dec).
   - **Environment secrets**: Settings → Environments → `production` → *Environment secrets*.

   If a secret with the same name is in both, the **environment** one wins, so changing the
   repository copy then has no effect. Check both lists before changing one. Variables
   (`SEED_DEMO_HOTELS`, `CUSTOM_DOMAIN`, …) work the same way.
2. Actions → **deploy** → **Run workflow** on `main`, tick **infra**, leave `image_tag` empty (or set
   it to the running SHA to skip the tests and builds).
3. Check the run is green. The apps get a new revision with the new values.

## Demo day

The API sleeps when nobody uses it (min replicas 0), so the first chat after a quiet spell waits
**30–90 seconds** (up to about 3 minutes if Azure has to pull the image again). Before a demo, keep
it awake:

1. **About 10 minutes before**, in Cloud Shell:

   ```bash
   az containerapp update -g rg-hotelflow-prod -n ca-hotelflow-api --min-replicas 1 -o none
   ```

   (Portal: `ca-hotelflow-api` → Application → Scale → Min replicas `1` → Save.) Then open the public
   URL and one hotel's chat page so the web app is awake too, and send one message.
2. **Right after the demo**, put it back:

   ```bash
   az containerapp update -g rg-hotelflow-prod -n ca-hotelflow-api --min-replicas 0 -o none
   ```

   Forgetting this is the one thing that can break the budget: an always-on API costs about
   ₹3,200 a month (≈ ₹4 per idle hour, ≈ ₹17 per busy hour). The next deploy also sets it back to
   0, but don't rely on that.
3. Optional: run **demo-data** → `clean-demo-activity` before the demo for an empty alerts list and
   fresh bookings (see "Demo data" below).

Other things to know during a demo:

- **Summaries can take up to 15 minutes.** In the cloud the summary job (BR-42) runs every
  15 minutes, not every minute as on the laptop. A conversation ends 30 minutes after its last
  message, so its summary appears in the manager portal up to 15 minutes after that. To show one
  sooner: portal → `caj-hotelflow-summary` → **Run now**, or
  `az containerapp job start -g rg-hotelflow-prod -n caj-hotelflow-summary`.
- **The manager portal keeps the API awake** while its tab is visible (live updates). A hidden tab
  closes the connection after 15 minutes. Close the portal tab after the demo.
- **Staff logins** are `manager@sunrise-inn.demo` and `manager@lakeview-retreat.demo` (also
  `housekeeping@…`), with the `STAFF_PASSWORD` secret, not the laptop's `demo-password`.
- **Model**: Groq `gpt-oss-120b` first, NIM Nemotron when Groq's daily quota (100 requests per
  model) runs out. Many rehearsal chats on the same day can use up Groq before the demo.

## Rollback

**Bad code** (the new version misbehaves, the database is fine):

1. Find the last good SHA: Actions → deploy → the last green run before the bad one → its commit.
2. Actions → **deploy** → **Run workflow** on `main` with `image_tag` = that full SHA and
   **`skip_migrate` ticked**. It skips the tests and builds, moves the apps and jobs back to the old
   images and runs the smoke test. Always tick `skip_migrate`: the old image doesn't know a newer
   schema, and migrations are backward compatible, so old code runs on the new schema.
3. Fastest manual path (if GitHub Actions is down):

   ```bash
   az containerapp update -g rg-hotelflow-prod -n ca-hotelflow-api --image ghcr.io/mhd-sajad/hotelflow-api:<sha> -o none
   az containerapp update -g rg-hotelflow-prod -n ca-hotelflow-web --image ghcr.io/mhd-sajad/hotelflow-web:<sha> -o none
   ```

4. Revert the bad PR on GitHub, so the next merge doesn't deploy it again.

**Bad migration** (data or schema is wrong):

1. Prefer a fix-forward: a new migration in a PR that repairs the schema or data. Alembic
   `downgrade` only if that migration has a tested downgrade.
2. Last resort, **point-in-time restore** (backups are kept 7 days). It restores into a **new**
   server; data written after the restore time is lost there.

   ```bash
   az postgres flexible-server restore -g rg-hotelflow-prod \
     --name psql-hotelflow-<sfx>-restore --source-server psql-hotelflow-<sfx> \
     --restore-time "2026-12-22T10:00:00+05:30"
   ```

   The server name is fixed in `main.bicep`, so pointing the apps at the restored server needs a
   small Bicep change (a server-name parameter) and a deploy with `infra=true`; ask for that PR
   before restoring. A second server also costs money (the free tier covers one B1MS), so delete
   whichever one you don't keep.

**Bad infrastructure change**: revert the PR. The next deploy runs Bicep again (because
`infra/azure/` changed) and puts the old settings back. Resources that the bad change added stay
until they're deleted by hand (Bicep deploys in incremental mode).

## Costs

The budget is ₹1,000 a month. In the first 12 months the database and storage are free, and the
apps stay inside the Container Apps free grant at about 21 awake hours a month (`docs/deployment.md`
§3).

**A day after the first deploy (23 Dec), and then once a month:**

1. Portal → **Cost Management** → **Cost analysis**, scope `rg-hotelflow-prod`, this month, group
   by **Service name** (then by **Resource**).
2. Expected: **Azure Database for PostgreSQL ₹0** (free tier). If it shows a charge, the server
   isn't on the free offer: check its compute is *Burstable B1ms* and storage 32 GB, and ask before
   changing anything. Container Apps, Storage and Log Analytics should be ₹0 or a few rupees.
   Costs show up with a delay of up to a day.
3. Portal → Cost Management → **Budgets**: check there is a ₹1,000 monthly budget on the
   subscription with an e-mail alert (create one if not: Add → monthly, ₹1,000, alerts at 50 %, 80 %
   and 100 %).
4. If Container Apps cost more than expected: `ca-hotelflow-api` → Application → Scale must say
   **min replicas 0**, and Metrics → Replica count should drop to 0 when nobody uses the site.

**A week after the first deploy (29 Dec)**: `ca-hotelflow-api` → Monitoring → Metrics → **Memory
working set** (max). If it stays well under 2 GiB, the API can shrink to 1 vCPU / 2 GiB
(`apiCpu`/`apiMemory` in `main.bicepparam`), which saves about a third of its cost.

## Reminders

- **The free year ends 12 months after the subscription started.** The PostgreSQL free tier
  (750 hours of B1MS, 32 GB) and the 5 GB of free Blob storage last 12 months from the start of the
  Azure for Students subscription, which was before December 2026, so the end comes earlier than
  Dec 2027. Find the start date under Portal → **Subscriptions** → *Azure for Students* →
  Overview (the Education hub in the portal also lists the free services), and
  set a calendar reminder a month before 12 months after it. After that the database alone costs
  about ₹1,500 a month, over the budget. Then decide: stop the server
  (`az postgres flexible-server stop`; Azure restarts a stopped server after 7 days), delete the
  resource group, or move to a paid plan on purpose.
- **Azure for Students credit** renews yearly; check its end date under Subscriptions →
  *Azure for Students* → Overview.
- **Domain renewal, about Dec 2027.** `mhdsajad.me` is registered at Namecheap through the GitHub
  Student Pack, free for the first year (until about Dec 2027; the exact date is under Namecheap →
  Domain List → `mhdsajad.me`). Set a reminder a month before. If it may lapse, first delete the
  `CUSTOM_DOMAIN` variable and deploy with `infra=true`, so hotel links and QR codes go back to the
  default URL; otherwise printed QR codes would point at a dead domain.
- **Groq and NIM keys** are personal keys in GitHub secrets. When one is rotated, update the secret
  (in whichever of the two places it is, see "After changing a secret") and deploy with `infra=true`.

## Custom domain

The web app also answers on your own domain, with a free certificate that Azure renews
(`docs/deployment.md` §4). The parameter is empty by default.

**Live since 22 Dec: `https://hotelflow.mhdsajad.me`** (owner).

| What | Value |
|---|---|
| Registrar | Namecheap (GitHub Student Pack), domain `mhdsajad.me`, renews about Dec 2027 ("Reminders") |
| DNS | `CNAME hotelflow → ca-hotelflow-web.orangeplant-cf218372.centralindia.azurecontainerapps.io`; `TXT asuid.hotelflow → <environment verification ID>` |
| GitHub | `CUSTOM_DOMAIN` = `hotelflow.mhdsajad.me`, a **repository** variable (not a `production` environment variable); `CUSTOM_DOMAIN_VALIDATION` not set (CNAME) |
| Deploys | run #7 (`infra=true`) added the hostname and requested the certificate; run #8 found it (`certificate ready: true`), bound it and smoke-tested both URLs, 8/8 each |

For a new or different domain, the steps are:

1. **Get the two values** (Cloud Shell):

   ```bash
   az containerapp env show -g rg-hotelflow-prod -n cae-hotelflow-prod \
     --query "{domain: properties.defaultDomain, verificationId: properties.customDomainConfiguration.customDomainVerificationId}" -o table
   ```

2. **Create the DNS records** at your registrar, for a subdomain such as `hotels.example.com`:

   | Type | Name | Value |
   |---|---|---|
   | CNAME | `hotels` | `ca-hotelflow-web.<domain from step 1>` |
   | TXT | `asuid.hotels` | `<verificationId from step 1>` |

   For an apex domain (`example.com`) use an **A** record to the environment's static IP
   (`az containerapp env show … --query properties.staticIp`) and a TXT record `asuid`, and also set
   the GitHub variable `CUSTOM_DOMAIN_VALIDATION` = `HTTP`.
3. Wait until the records resolve (`nslookup -type=TXT asuid.hotels.example.com`), usually minutes.
4. GitHub → Settings → Secrets and variables → Actions → **Variables** → add `CUSTOM_DOMAIN` =
   `hotels.example.com` (a repository variable, as today; a `production` environment variable
   works too and wins if both exist).
5. Run **deploy** with `infra=true`. This first run adds the hostname and asks Azure for the
   certificate (a few minutes). The next deploy sees the certificate and binds it on its own (it
   runs Bicep while the domain isn't bound yet), so run **deploy** once more after about
   10 minutes. That run also smoke-tests `https://hotels.example.com`.
6. Hotel links and QR codes now use the custom domain; the default URL keeps working.

To remove it: delete the `CUSTOM_DOMAIN` variable and deploy with `infra=true` (the hostname is
removed from the app; delete the certificate under the environment → Certificates if you want).

## Demo data

The hosted copy has the two demo hotels (Sunrise Inn, Lakeview Retreat) for visitors, next to any
hotel that signed up. Two commands reset the demo hotels and **never touch any other hotel**
(`hotelflow/db/seed/demo_data.py`, `tests/integration/test_demo_data.py`).

| Command | Typed confirmation | What goes | What stays |
|---|---|---|---|
| `clean-demo-activity` | `CLEAN DEMO` | In both demo hotels: bookings (with their extras), conversations with their messages and tool calls, alerts, and the chat checkpoints. Then the seeded bookings are generated again for today, so the room grid looks freshly seeded. | The hotels, room types, rooms, photos, extras, policy documents, manager FAQ answers, staff logins and the audit log. |
| `remove-demo-hotels` | `REMOVE DEMO` | Both demo hotels completely (everything above and the hotel itself), then the room photos their managers uploaded (current and replaced ones) from Blob Storage. | Every other hotel and its photos. The demo photos that ship with the web app. |

There is **no nightly clean** (owner, 22 Dec): run it by hand when you want a clean demo.

### Run one

1. GitHub → **Actions** → **demo-data** → **Run workflow** (branch `main`).
2. Pick the action and type its confirmation exactly (`CLEAN DEMO` or `REMOVE DEMO`). A wrong or
   missing phrase stops the run before it logs in to Azure; nothing is changed.
3. The run logs in by OIDC, starts one execution of the job `caj-hotelflow-demo-data`, waits for
   it (up to 15 minutes) and prints its log, for example
   `sunrise-inn: 2 checkpoint rows, 14 bookings, 1 alerts, 9 tool calls, 3 conversations, 258 seeded bookings`.
4. If the log step says the logs are not available yet: Azure portal → `caj-hotelflow-demo-data`
   → **Execution history** → the execution → **Console logs**.

Each run takes about a minute of job time (≈ ₹0). Only one runs at a time.

### After `remove-demo-hotels`

The migrate job seeds the demo hotels on every deploy. To keep them removed:

1. GitHub → **Settings** → **Environments** → `production` → **Environment variables** → add
   `SEED_DEMO_HOTELS` = `false`. `deploy.yml` passes it to the migrate job, and the seed and
   `ingest --demo` then skip the demo hotels.
2. To bring them back later: set it to `true` (or delete it) and re-run the deploy workflow. The
   demo hotels come back with fresh seeded bookings, their PDFs and the `STAFF_PASSWORD` logins.

### Locally

The same commands work on a laptop (`uv run python -m hotelflow.db.seed.demo_data
clean-demo-activity --confirm "CLEAN DEMO"`). For the local demo, `scripts/demo.sh reset` is
still the full reset; it is refused in production.

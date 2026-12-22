# HotelFlow on Azure — runbook

How to operate the hosted copy (`docs/deployment.md` has the design). Resource group
`rg-hotelflow-prod`, Central India. The full runbook (first deploy, rollback, demo day, cost
check, reminders) is added in deployment step 5; this first version has the demo data section.

## First deploy: one-time fixes (22 Dec)

What the first run (`deploy` run 51052130566) ran into, so a rebuild doesn't hit it again:

- **Azure login `AADSTS700213`**: GitHub presents the immutable-ID subject
  `repo:mhd-sajad@218607823/hotelflow@1489949335:environment:production`. The identity
  `id-hotelflow-deploy` needs a federated credential with exactly that subject
  (`github-production-ids`, added 22 Dec) next to the classic one (`docs/deployment.md` §8 step 5).
- **GHCR packages private**: the deploy job stops at "Images exist and are public"; make both
  packages public, then *Re-run failed jobs* (done 22 Dec).
- **Express environment**: without `environmentMode`, Azure created `cae-hotelflow-prod` as an
  Express environment (no jobs, no `allowInsecure`). `main.bicep` now pins `WorkloadProfiles`.
  The mode can't change in place, so an environment in another mode is deleted once, by hand,
  before the next deploy (`deploy.yml` stops with these commands if it finds one):

  ```bash
  az containerapp delete     -g rg-hotelflow-prod -n ca-hotelflow-web  --yes
  az containerapp delete     -g rg-hotelflow-prod -n ca-hotelflow-api  --yes   # if it exists
  az containerapp env delete -g rg-hotelflow-prod -n cae-hotelflow-prod --yes
  ```

  Then re-run the deploy workflow (Actions → deploy → Run workflow on `main`). The database and
  storage account are not touched.
- **PostgreSQL `ServerIsBusy`**: the server's configurations, firewall rules and database now
  deploy one after another (`dependsOn` chain in `main.bicep`).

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

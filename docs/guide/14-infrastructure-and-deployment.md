# 14. Infrastructure and deployment (Azure)

[Guide index](00-index.md) · Previous: [13. Local setup](13-local-setup.md) · Next: [15. Problems and fixes](15-problems-and-fixes.md)

**What and why, in three sentences.** HotelFlow runs on Microsoft Azure in the region Central India, at <https://hotelflow.mhdsajad.me>. Every resource is described in code, and a merge to `main` tests, builds and deploys the app without any hand work. The design goal was a real, secure deployment for a student budget: under ₹1,000 a month.

Main files: `infra/azure/main.bicep`, `infra/azure/web.bicep`, `.github/workflows/deploy.yml`, `Dockerfile`, `web/Dockerfile`, `docs/deployment.md`, `docs/runbook.md`.

---

## 14.1 The picture

```mermaid
flowchart TB
    U["Guests and managers"] -->|"https"| WEB
    subgraph RG["Resource group rg-hotelflow-prod, Central India"]
        subgraph CAE["Container Apps environment cae-hotelflow-prod"]
            WEB["ca-hotelflow-web<br/>nginx, public"]
            API["ca-hotelflow-api<br/>FastAPI, internal only"]
            J1["caj-hotelflow-summary<br/>every 15 minutes"]
            J2["caj-hotelflow-migrate<br/>on each deploy"]
            J3["caj-hotelflow-demo-data<br/>by hand"]
        end
        PG[("PostgreSQL Flexible Server<br/>B1ms, 32 GB")]
        ST["Storage account<br/>private container media"]
        LOG["Log Analytics<br/>30 days"]
    end
    WEB -->|"/api, /media"| API
    API --> PG
    API --> ST
    J1 --> PG
    J2 --> PG
    J3 --> PG
    CAE -. logs .-> LOG
    API --> LLM["Groq and NVIDIA NIM"]
    API -.-> LF["Langfuse Cloud, EU"]
    GH["GitHub Actions"] -->|"OIDC login, deploy"| RG
    GHCR["GitHub Container Registry"] -->|"images"| CAE
```

> **Resource group**: a folder for Azure resources. **vCPU**: a share of a processor. **Replica**: one running copy of an app. **Ingress**: the way traffic comes into an app.

## 14.2 Every resource and why

| Resource | Size | Why this one |
|---|---|---|
| **Container Apps environment** `cae-hotelflow-prod` | WorkloadProfiles mode with the Consumption profile | Runs containers without managing servers. This mode allows jobs and internal HTTP |
| **Web app** `ca-hotelflow-web` | 0.25 vCPU, 0.5 GiB, 0 to 1 replica | The only public door |
| **API app** `ca-hotelflow-api` | 1.5 vCPU, 3 GiB, 0 to 1 replica | Needs memory for two AI models. Measured peak: 1.65 GiB |
| **Job** `caj-hotelflow-summary` | 0.25 vCPU, 0.5 GiB | Ends idle chats and writes summaries, every 15 minutes |
| **Job** `caj-hotelflow-migrate` | 1 vCPU, 2 GiB | Updates the database before a new version starts |
| **Job** `caj-hotelflow-demo-data` | 0.5 vCPU, 1 GiB | Cleans or removes demo data, only by hand |
| **PostgreSQL Flexible Server** `psql-hotelflow-…` | Burstable B1ms, version 16, 32 GB, 7 days of backups | A managed database, in the free offer for 12 months |
| **Storage account** `sthotelflow…` | Standard LRS, private | Room photos. A container's own disk is lost at restart |
| **Log Analytics** `log-hotelflow-prod` | 30 days, at most 0.15 GB a day | Logs. The cap protects the budget |

A **job** is a container that starts, does one thing and stops. An app keeps waiting for requests.

**Why Container Apps and not a virtual machine?** A VM runs and costs money all day, and I would have to update it. Container Apps scale to zero. Kubernetes would work too, but it is far too much for one small app.

**Why is the API internal?** Guests reach nginx only. nginx passes `/api` on. So there is one public address, no cross-origin setup, and nobody can call the API around nginx.

**Why "WorkloadProfiles" with a "Consumption" profile?** The environment's mode decides what is allowed. The profile decides how you pay. Consumption means: pay only for the seconds that a container runs.

## 14.3 Bicep: infrastructure as code

**Bicep** is Microsoft's language to describe Azure resources in a text file. Azure compares the file with what exists and changes only the difference. This is **infrastructure as code**: the setup is versioned, reviewed and repeatable.

From `infra/azure/main.bicep`, lines 114 to 131:

```bicep
resource env 'Microsoft.App/managedEnvironments@2026-07-01' = {
  name: names.env
  location: location
  tags: tags
  properties: {
    environmentMode: 'WorkloadProfiles'
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
    workloadProfiles: [
      { name: 'Consumption', workloadProfileType: 'Consumption' }
    ]
    zoneRedundant: false
  }
```

- `resource env '…managedEnvironments@2026-07-01'`: the type and the version of Azure's API.
- `environmentMode: 'WorkloadProfiles'` is the line that fixed the first deployment ([chapter 15](15-problems-and-fixes.md)). Without it, Azure chose another mode.
- `appLogsConfiguration` sends logs to Log Analytics.
- `logs.listKeys()` reads the key inside Azure. It never appears in the repo.
- `workloadProfiles` allows only the Consumption profile, so nobody creates an expensive one by accident.

Values come from `infra/azure/main.bicepparam`, which reads environment variables. `infra/azure/what-if.sh` shows the planned changes without making them.

## 14.4 Images and GHCR

Two images are built:

- `hotelflow-api` from `Dockerfile`: Python code plus both AI models. The jobs use the same image.
- `hotelflow-web` from `web/Dockerfile`: the built pages plus nginx.

They are stored in **GHCR** (GitHub Container Registry). Each image gets the Git commit ID as its **tag**, so I always know which code is running. The packages are public. The code is not secret, no keys are inside, and Azure can then pull them without a password.

**Why are the models inside the image?** Otherwise every cold start would download more than 1 GB, and the app would depend on Hugging Face at that moment. The image is larger, but starting is predictable. CI proves it by loading the models with the network switched off.

Both images run as a normal user and not as root.

## 14.5 Login to Azure without a password: OIDC

GitHub needs the right to change Azure. The old way is a stored password. HotelFlow uses **OIDC** (OpenID Connect) instead: GitHub gives each run a short-lived signed token that says who it is.

```mermaid
sequenceDiagram
    participant W as GitHub Actions run
    participant G as GitHub token service
    participant E as Microsoft Entra ID
    participant A as Azure
    W->>G: I am hotelflow, environment production
    G-->>W: signed token with a "subject"
    W->>E: please exchange this token
    E->>E: does a federated credential have exactly this subject?
    E-->>W: Azure access token, short-lived
    W->>A: deploy to rg-hotelflow-prod
```

- **Managed identity** `id-hotelflow-deploy`: an account for programs, without a password. It has the role Contributor on **this one resource group** and nothing else.
- **Federated credential**: a trust rule on that identity. It says "accept tokens from GitHub with exactly this subject".
- The **subject** names the repository and the environment `production`. A copy of the repo or another branch cannot deploy, because the environment allows only `main`.

There are two such credentials: one with the names, and one with GitHub's fixed ID numbers. The second one is the one GitHub's token matched ([chapter 15](15-problems-and-fixes.md)).

## 14.6 `deploy.yml`, step by step

```mermaid
flowchart TD
    M["Merge to main"] --> T1["Backend tests"]
    M --> T2["Web tests"]
    T1 --> I["Build both images,<br/>check models offline, push to GHCR"]
    T2 --> I
    I --> P["Images public? Azure login by OIDC"]
    P --> D{"infrastructure change needed?"}
    D -->|yes| B["Bicep: what-if, then deploy"]
    D -->|no| J["Jobs get the new image"]
    B --> MI["Run the migrate job"]
    J --> MI
    MI -->|"failed"| X["Stop. The old version keeps running"]
    MI -->|"ok"| A["API and web get the new image"]
    A --> S["Smoke test: 8 checks"]
```

1. **Tests.** The same tests as in CI. If one fails, nothing is deployed.
2. **Images.** Build, check, push.
3. **Login.** OIDC, as above.
4. **Decide.** Bicep runs only on the first deploy, when `infra/azure/` changed, when `infra=true` is chosen by hand, or when the custom domain is not connected yet. This saves several minutes.
5. **Migrate first.** The migrate job runs with the new image: `alembic upgrade head`, seed, demo PDFs, prompt sync. If it fails, the apps keep the old version.
6. **Apps.** Both get the new image. The API is set to 0 to 1 replicas.
7. **Smoke test.** `infra/azure/smoke.sh` opens the site and checks 8 things, for example that both demo hotels answer. A **smoke test** is a quick check that the most important things work. It sends no chat message.

Only one deployment runs at a time, and a running one is never cancelled.

The first successful deployment was run number 4 on 22 December. It took about 8 minutes. The first one started by a merge (run 5) took about 11 minutes.

**Why the migration before the app?** The new code may need a new column. So migrations must also work with the old code, which is still running for a moment.

## 14.7 Rollback

If the new version is bad: GitHub → Actions → **deploy** → Run workflow, with `image_tag` = the last good commit ID, and tick `skip_migrate`. No build, no tests: the old images already exist.

`skip_migrate` matters. The old image does not know the newest migration. The database stays on the new version, which the old code can also use.

A broken migration is harder. The preferred way is a new migration that repairs it. The last resort is a restore from backup (7 days). A restore creates a **new** server, and pointing the app to it needs a small Bicep change that is not prepared. `docs/runbook.md` says this openly.

## 14.8 Secrets

```mermaid
flowchart LR
    A["GitHub secrets"] -->|"environment variables<br/>of the deploy run"| B["Bicep: secure parameters"]
    B --> C["Container Apps secrets"]
    C -->|"secretRef"| D["Environment variables<br/>in the container"]
```

There are 11 GitHub secrets: three IDs for the Azure login, two database passwords, the JWT secret, the staff password, two model keys and two Langfuse keys. None is in the repo or in an image. GitHub hides them in logs.

**After changing a secret**, run the deploy workflow with `infra=true`. Only Bicep writes secrets to Azure.

**Why no Azure Key Vault?** A Key Vault needs an extra role assignment, and the deploy identity is not allowed to give out roles. For a project of this size, Container Apps secrets are enough. For a company I would add it.

## 14.9 Scale to zero and cold starts

With nobody online, both apps go down to 0 replicas and cost nothing. The first visitor wakes them up. This is a **cold start**. It takes 30 to 90 seconds, mostly for loading the two AI models. In the smoke test of 22 December it was 45 seconds.

- The **startup probe** asks `/health` until the API answers, so no request reaches a half-started app.
- Before a demo, one replica is kept awake:

```bash
az containerapp update -g rg-hotelflow-prod -n ca-hotelflow-api --min-replicas 1 -o none
# after the demo:
az containerapp update -g rg-hotelflow-prod -n ca-hotelflow-api --min-replicas 0 -o none
```

- **Why at most 1 replica?** The small database allows 35 connections for users, and the rate limiter counts inside one process. More replicas need changes in both places first.

## 14.10 Costs

| Part | Cost |
|---|---|
| Container Apps | Free up to a monthly amount, enough for about 21 awake hours |
| One more hour awake and busy | about ₹17 |
| One idle hour with min replicas 1 | about ₹4 |
| API always on by mistake | about ₹3,200 a month |
| PostgreSQL and storage | ₹0 in the first 12 months of the Azure subscription |
| PostgreSQL after that | about ₹1,500 a month |
| Images, certificate, Langfuse | ₹0 |
| **Expected in the first year** | **about ₹0 to 400 a month** |

These are estimates from `docs/deployment.md`, based on list prices. A budget alert warns at ₹1,000. An alert only sends a message; it does not stop anything.

The free year counts from the start of the Azure subscription, which was before December 2026. The exact end date is not written in the repo.

## 14.11 The custom domain

The address `hotelflow.mhdsajad.me` was bought at Namecheap. **DNS** is the phone book of the internet: it turns names into addresses. Two records were needed:

| Type | Name | Points to | Why |
|---|---|---|---|
| CNAME | `hotelflow` | the web app's Azure address | Sends visitors to Azure |
| TXT | `asuid.hotelflow` | a code from Azure | Proves that the domain is mine |

Then the GitHub variable `CUSTOM_DOMAIN` was set, and the deployment ran twice. Run 7 added the name and asked Azure for a free **managed certificate**. Run 8 connected it. Two runs are needed because the certificate can only be issued after the name is known. Azure renews the certificate by itself.

A **certificate** is what makes `https://` possible: encrypted traffic to a proven address.

## 14.12 The running example in the cloud

A guest opens `https://hotelflow.mhdsajad.me/sunrise-inn`. DNS leads to Azure. If the apps sleep, they wake up. nginx sends the page. The guest writes "Is breakfast available? If yes, book me a Deluxe for this weekend". nginx passes it to the internal API. The API talks to PostgreSQL over an encrypted connection, to Groq or NIM for language, and to Langfuse for the trace. After the "yes", the booking is in the managed database, and the manager's page turns red.

## Remember this

- One public app (nginx), one internal app (API), three jobs, one database.
- Merge → tests → images → OIDC login → migrate → apps → smoke test.
- No Azure password is stored anywhere.
- Set min replicas to 1 before the demo and **back to 0** after it.

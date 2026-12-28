# 15. Problems I hit and how I fixed them

[Guide index](00-index.md) · Previous: [14. Infrastructure and deployment](14-infrastructure-and-deployment.md) · Next: [16. Key decisions](16-key-decisions.md)

**What and why, in three sentences.** Every real project breaks many times. Examiners like this topic, because it shows whether I understand the system. Each problem below has five parts: what broke, why, how it was found, the fix, and what I learned.

Main files: `docs/runbook.md` (section "First deploy"), `docs/decisions.md`, `docs/test-report.md`, and the Git history. PR numbers are GitHub pull requests of this repo.

**If you have little time, learn these five:** 15.1 (Express), 15.2 (OIDC), 15.7 (citations), 15.8 (Groq waiting) and 15.11 (cut list).

---

## Part A: Deployment problems

### 15.1 The Express environment

- **What broke:** the first deployment failed. Azure said `ExpressEnvironmentResourceNotSupported`.
- **Why:** the Bicep file did not say which **mode** the Container Apps environment should have. Azure then created an **Express** environment. Express is simpler, but it supports no jobs and no internal plain HTTP. HotelFlow needs both.
- **How it was found:** by reading the error text of the deploy run, and then the mode of the created environment.
- **The fix (PR 45):** `environmentMode: 'WorkloadProfiles'` in `infra/azure/main.bicep`, with a newer API version that knows this setting. The mode cannot be changed later, so the wrong environment was deleted once by hand. `deploy.yml` now checks the mode and stops with the right commands if it is wrong.
- **What I learned:** a default can change under you. If something matters, write it down in the code.

### 15.2 OIDC login refused

- **What broke:** the Azure login step failed with `AADSTS700213`: no matching federated credential.
- **Why:** the trust rule on the managed identity must match the token's **subject** exactly. I had registered `repo:mhd-sajad/hotelflow:environment:production`. GitHub sent a subject that also contains fixed ID numbers: `repo:mhd-sajad@218607823/hotelflow@1489949335:environment:production`.
- **How it was found:** the error message prints the subject that it received.
- **The fix:** a second federated credential, `github-production-ids`, with exactly this subject.
- **What I learned:** OIDC compares text, letter by letter. The ID numbers are also safer: if somebody took over an old user name, the number would still be different.

### 15.3 GHCR images could not be used

- **What broke:** the deployment stopped at the step "Images exist and are public".
- **Why:** new packages in the GitHub Container Registry are **private**. Azure pulls the images without a password, so it was denied.
- **How it was found:** the deploy job tests this before it touches Azure, and prints what to do.
- **The fix:** both packages were set to public once, by hand. Then "Re-run failed jobs".
- **What I learned:** check the conditions before a long step, with a clear message. (The repo records only this access problem. If you remember a separate "push denied" message, it is not in the repo, so tell it from your own memory.)

### 15.4 Azure internal error

- **What broke:** creating the web app failed with `InternalServerError`.
- **Why:** a temporary fault inside Azure. The template was correct.
- **How it was found:** the message had no reason in it, and the same template had passed the preview.
- **The fix:** "Re-run failed jobs". It worked the second time.
- **What I learned:** a deployment must be safe to repeat. Bicep describes the wanted state, so running it twice does no harm.

### 15.5 Langfuse answered 401

- **What broke:** the migrate job failed at the prompt sync. Langfuse said 401, "not authorised".
- **Why:** the GitHub secret `LANGFUSE_PUBLIC_KEY` held the project ID and not the public key.
- **How it was found:** in the job log. Only the Langfuse step failed, so the database was fine.
- **The fix:** the right key in the secret, then a deployment with `infra=true`. Without `infra=true` the new secret does not reach Azure.
- **What I learned:** a public key from Langfuse starts with `pk-lf-`. Look at the shape of a value before you save it.

### 15.6 Two database problems on Azure

**(a) `ServerIsBusy`.** Bicep changed several settings of the PostgreSQL server at the same time. The server accepts one change at a time. Fix (PR 45): a `dependsOn` chain, so each step waits for the one before.

**(b) Migrations without a superuser.** On the laptop the owner role is a **superuser**, who may do everything. Azure gives nobody that right, so parts of migrations 0001, 0005 and 0006 would have failed. This was seen in the design phase, before the first deployment. Fix (PR 41): `hotelflow/db/roles.py`. As a superuser, the migration sets the safe attributes. Otherwise it **checks** them and stops if one is wrong. A second local database without a superuser was used to test it.

**What I learned:** "works on my laptop" often means "I have too many rights on my laptop".

---

## Part B: Agent and model problems

### 15.7 Answers without their source

- **What broke:** during my laptop test on 16 December only **1 of 7** answers from the PDF named its section.
- **Why:** the prompt asked the model to add the source. A model follows such a rule often, but not always. The earlier evaluations had looked good.
- **How it was found:** by using the app by hand with a newly created hotel.
- **The fix (PR 33):** code adds the source: `hotelflow/agents/citations.py`. It compares the words of the answer with the passages found and names the matching section. The model no longer decides.
- **What I learned:** if something must happen **every time**, code has to do it. This is the main idea of the whole project, in one bug.

### 15.8 Replies took 51 to 63 seconds

- **What broke:** on the live site some replies took about a minute.
- **Why:** Groq allows 10 requests a minute. One turn needs 3 to 5. When the minute was used up, the gateway **waited** for the next free slot, although NVIDIA NIM was idle.
- **How it was found:** by looking at the timing of live turns on 27 December.
- **The fix (PR 52):** if the wait is longer than 2 seconds and another provider is free, use the other provider (`MAX_SLOT_WAIT_S` in `hotelflow/llm/gateway.py`). A provider whose daily quota is used up does not count as free.
- **What I learned:** being polite to one service can be bad for the user. A fallback must also cover "slow", not only "failed".

### 15.9 "Yes" took 12.6 seconds

- **What broke:** the booking was saved at once, but the confirmation text came late.
- **Why:** a model rewrote the confirmation in nicer words. It was the only model call left in that turn.
- **The fix (PR 53):** in English the confirmation is now fixed text built by code. Live it took 0.7 seconds after that. The spec rule was changed in the same PR.
- **What I learned:** ask for every model call: what does it add?

### 15.10 The first answer got lost

- **What broke:** with "Is breakfast available? If yes, book me…", the guest saw the price summary but not the breakfast answer.
- **Why:** the graph paused with `interrupt()` in the middle of the workflow. The pause ended the turn before the answers were put together.
- **The fix (15 Dec):** `confirm_gate` moved to the **end** of the turn, after `responder` and `output_guard`.
- **What I learned:** where you place an interrupt is a design decision. It is the end of what the user sees in this turn.

### Smaller agent problems

| What broke | Why | Fix |
|---|---|---|
| "Can I check out late?" called the manager and made two alerts | The coordinator treated a question like a request | Prompt rule: questions about the policy go to the concierge (PR 31) |
| A third "yes" after a booking started again | A bare "yes" looked like a new request | Coordinator rule 9, and a short fixed answer |
| "Okay, the Suite then." got wrong dates | The model invented dates in the task text | Code drops dates that the guest did not write |
| A masked phone (`•••• 3210`) was used as the real phone | The text looked like a number | `is_masked_phone()` rejects it (PR 12) |
| "Penthouse" was ignored without a word | The model returned "no room type" | The unknown type is named and the real types are listed (PR 31) |
| Groq answered 400 when the JSON did not fit | The provider checks the schema itself | The gateway treats it as a wrong answer and tries again |

---

## Part C: Web and data problems

### 15.11 The bookings list was cut off

- **What broke:** on the live site the full bookings page failed with `ERR_HTTP2_PROTOCOL_ERROR`.
- **Why:** the answer was about 150 KB, and it was cut half way. Lists up to about 105 KB worked. **The exact step in Azure is not proven.** It could not be repeated locally with the same nginx.
- **How it was found:** by testing the live site in the browser with different list sizes.
- **The fix (PR 52):** remove every suspect. The API compresses answers, nginx keeps them in memory, and a wrong header is gone. The list is now about 17 KB.
- **What I learned:** it is fine to say "I removed the cause without fully proving it". It is not fine to pretend.

### 15.12 The demo rooms were already full

- **What broke:** in a rehearsal the Deluxe rooms for the demo dates were taken.
- **Why:** the seed creates random-looking bookings for each day.
- **The fix (PR 29):** `scripts/demo.sh reset` keeps the demo rooms free, and a check runs before each start.
- **What I learned:** a demo needs its own test.

### 15.13 "Failed to fetch"

A short network change left pages on the browser's own error text. Now reading requests are tried again after 0.5 and 2 seconds, with a clear message and a **Try again** button (`web/src/api/request.ts`). **Writing** requests and chat messages are never repeated by themselves, because that could do something twice.

---

## Part D: Tools, quotas and tests

### 15.14 Free quotas

- Groq's free plan allows about 100 requests a day for this model. Evaluation runs could use them up, and then CI failed although the code was fine.
- Fixes: the evaluation stops with **exit code 75**, which means "quota used up" and not "test failed" (PR 9). NIM became the fallback (PR 11). Evaluations run on NIM and only by hand.
- **What I learned:** separate "the code is wrong" from "the outside world says no".

### 15.15 The model disappeared

The plan was to use the same model, `gpt-oss-120b`, on NIM as the fallback. NIM answered **410 Gone**: it had been removed on 3 September 2026. Several others were tested with our real formats. Nemotron 3.5 Super was good and quick enough. **What I learned:** a model is a dependency that can end. A gateway makes the change one line of settings.

### 15.16 Libraries that did not fit

Guardrails AI needs an older version of the `openai` package than the one we use. DeepEval changed the locked versions. Both were left out. The guards are own code, and the agent tests are checked by code. **What I learned:** a library costs something too.

### 15.17 Deadlocks in the booking test

The test with 50 guests at the same time found **deadlocks**: two transactions waiting for each other. There was never a double booking, because the constraint decides. A lock per room now lets them wait in line (`hotelflow/tools/booking.py`). **What I learned:** test parallel work with real parallel work.

### 15.18 The classifier switched itself off

- **What broke:** when the first chats arrived at the same moment, the injection classifier stayed off until the next restart.
- **Why:** several threads loaded the same model at once. One import failed, and the program remembered "no classifier".
- **How it was found:** while measuring the memory use for the Azure design.
- **The fix (PR 41, decision of 19 December):** each model is loaded once, under a **lock** (only one thread may enter), and a test does it with 6 threads. The models are also part of the image and are loaded before the API says "I am ready".
- **What I learned:** a guard that fails quietly is dangerous. Log it, and test the start under load.

## Remember this

A good short answer has three parts: **what I saw, what the cause was, what I changed so that it cannot happen again.** For example: "Only 1 of 7 answers named its source. The model was responsible for it. Now code does it."

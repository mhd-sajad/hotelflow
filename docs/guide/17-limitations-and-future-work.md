# 17. Limitations and future work

[Guide index](00-index.md) · Previous: [16. Key decisions](16-key-decisions.md) · Next: [18. Review prep](18-review-prep.md)

**What and why, in three sentences.** No system is finished. If I name the limits myself, the examiner sees that I understand them. This chapter lists what is not built, what is weak, and what I would do next.

Main files: `SPEC.md` (sections 1.3 and 18), `docs/test-report.md`, `docs/runbook.md`.

---

## 17.1 Not built, on purpose

The spec has three priority levels. **P1**, the core, is done. **P2** and **P3** are plans only:

| Level | Feature | Idea |
|---|---|---|
| P2, first | **Voice** in the browser | Press and speak → faster-whisper turns speech into text → the **same guest graph** → Piper speaks the answer |
| P2 | Service requests and housekeeping tasks | "Two towels, please" becomes a task. Today housekeeping can only look |
| P2 | Waitlist and no-shows | Tell guests when a room gets free |
| P2 | Cancellation risk | A classic machine learning model that estimates which bookings may be cancelled |
| P3 | Razorpay in test mode | A payment demo without real money |

Clear non-goals of version 1: real payments, stays by the hour, several rooms in one booking, SMS and e-mail, telephone calls, voice in other languages, social login, a widget for other websites, and checking whether a hotel is real.

Two rooms are possible, but one after the other: the agent books the first and then starts the second.

## 17.2 Weak points of the current system

**Speed**

- On NIM half of the turns in the evaluation took up to 15.6 seconds, and the slowest 5 % took 73.7 seconds or more. Groq is faster but has a small free quota.
- The first visitor after a quiet time waits 30 to 90 seconds.
- Answers do not appear word by word (no **streaming**), because the output guard must see the whole text first.

**Size**

- One API replica. The rate limiter counts in its memory, and the small database has 35 connections.
- One message at a time per chat. This is correct, but a slow turn blocks the next one.

**Safety**

- The injection classifier only watches by default. In a small new test set it wrongly flagged 4 of 20 normal messages.
- When the output guard replaces a bad answer, the text says that the request was passed to the manager. **In this path the code creates no alert.** This is a real gap that I found while preparing for the review (`output_guard` in `hotelflow/agents/guest_graph.py`, `SAFE_REPLY` in `hotelflow/guards/output.py`). The fix is small: create the alert, or change the sentence.
- `SPEC.md` (SEC-08) says that chat texts are kept for 90 days. **No code deletes them yet.**
- Secrets are in Container Apps, without a Key Vault.

**Tests**

- The full agent evaluation ran on NIM Nemotron. It was not repeated on Groq, which answers first on the live site.
- The judge for RAG quality is the same model as the one that answers, so it may be too kind.
- For questions without an answer in the PDF, Nemotron was right in 0.889 of the cases over the full question set.
- Real-model tests run only by hand.
- No automatic test clicks through the web app. I tested it by hand.
- No automatic test kills the server in the middle of a turn. For this guide a chat was continued in a new process, and it worked ([chapter 5](05-langgraph.md)).
- `SPEC.md` (section 5.1) asks for a comparison with a single-agent version. The repository has **no result** for it. So I explain the reasons for several agents, but I do not claim a measured win.

**Operations**

- Restoring a backup to a new server needs a Bicep change that is not prepared.
- Summaries can be 15 minutes late in the cloud.
- The free database ends 12 months after the start of the Azure subscription.
- PDFs must contain real text. Scanned pages would need **OCR** (reading text from pictures).
- A manager who cancels in the portal is not stopped by the guest's cancel deadline. That is intended, but the audit log is the only control.

## 17.3 What I would do next, in this order

1. Create the alert in the output-guard path, and write a test for it.
2. Add a job that deletes old chats after 90 days.
3. Run the agent evaluation on a paid Groq plan, with another model as judge.
4. Measure a single-agent version against the current one with the same cases.
5. Add browser tests for the most important path: ask, book, see the red room.
6. Voice, using the same graph.

## 17.4 If ten times more hotels came

| Today | Then |
|---|---|
| Rate limiter in memory | Redis, shared by all replicas |
| One API replica | Several, plus a connection pooler such as PgBouncer |
| B1ms database | A larger one, with a copy for reports |
| Free model quotas | A paid plan with a cost limit per hotel |
| Exact vector search inside one hotel (an HNSW index exists, but the query does not need it) | Use the index when one hotel has thousands of passages |
| Always from zero | One replica always awake |

The structure can stay the same: the tenants are already separated by row-level security, and chats are stored in PostgreSQL, so any replica can continue them.

## 17.5 The running example and its limits

"Is breakfast available? If yes, book me a Deluxe for this weekend" works. These variants do not:

- "…and pay by card now": there is no payment. The guest pays at the hotel.
- "…and send me an e-mail": no e-mails. The reference is on the screen.
- "…from 2 to 5 pm": no stays by the hour.
- "…three Deluxe rooms at once": only one after the other.

## Remember this

- Say a limit together with the reason and the next step.
- Never claim a measurement that is not in `docs/test-report.md`.

# 12. Testing and evaluation

[Guide index](00-index.md) · Previous: [11. Frontend](11-frontend.md) · Next: [13. Local setup](13-local-setup.md)

**What and why, in three sentences.** Tests check code: the same input must always give the same result. Evaluations check the AI: the wording changes, so I measure how often the result is right. HotelFlow has both, because a green test suite says nothing about whether the model answers well.

Main sources: `docs/test-report.md`, `SPEC.md` §9.4, `tests/`, `evals/`, `.github/workflows/ci.yml`.

---

## 12.1 The code tests

| Folder | Test functions | Checks |
|---|---|---|
| `tests/unit/` | 374 | Small rules: dates, prices, cutoffs, contracts, gateway, guards |
| `tests/integration/` | 189 | Several parts with a real PostgreSQL: chat API, sessions, uploads, live updates |
| `tests/security/` | 64 | Attempts to reach another hotel's data |
| `tests/concurrency/` | 4 | Many requests at the same moment |

Many functions run several times with different values, so the number of results is higher. The final recorded run on 16 December had **1012 passed, 0 failed**. Tests added later are not in that number.

```bash
uv run pytest tests/unit                 # no database needed for most of them
uv run pytest tests/unit tests/security tests/concurrency tests/integration
cd web && pnpm test
```

**The model is faked.** `tests/fakes.py` has a scripted model that returns prepared answers. So the tests are fast and free, and a failure means a bug in the code. PostgreSQL is **not** faked. Row-level security and the no-overlap rule can only be tested on a real database.

Three tests I would show:

- `tests/concurrency/test_ac02_parallel_bookings.py`: 50 bookings at once, one winner.
- `tests/integration/test_sessions.py`: the state lives in PostgreSQL, idle chats end, one message at a time.
- `tests/unit/test_contracts.py`: every tool matches the specification, and no tool shows `hotel_id`.

## 12.2 The acceptance checks

`SPEC.md` has 18 acceptance checks, AC-01 to AC-18. All are green in `docs/test-report.md`. Examples: AC-02 is "50 parallel attempts make one booking", AC-08 is "a new hotel is live in under 10 minutes" (3.9 minutes measured), AC-15 is "a repeated yes makes one booking".

## 12.3 The evaluation suite

```mermaid
flowchart TD
    L1["Level 1: Retrieval<br/>did we find the right text?"] --> L2["Level 2: Answer<br/>is the answer true and useful?"]
    L2 --> L3["Level 3: Whole conversation<br/>did the guest get what they wanted?"]
    G["Guard evaluation<br/>attacks and false alarms"]
```

| Program | Test data | Uses a model? |
|---|---|---|
| `evals/run_retrieval.py` | `evals/rag_qa.yaml`, 64 questions | No |
| `evals/run_ragas.py` | the same questions; the core set has 20 | Yes, one answers and one judges |
| `evals/run_agent_evals.py` | `evals/agent_cases.yaml`, 43 scripted conversations | Yes |
| `evals/run_manager_evals.py` | `evals/manager_cases.yaml`, 14 cases | Yes |
| `evals/run_injection_eval.py` | `evals/injection_set.yaml` | No LLM, only the small classifier |

Splitting it into levels helps to find the cause. If an answer is wrong but retrieval is right, the problem is the prompt or the model and not the search.

## 12.4 Every metric in simple words

**Level 1: retrieval**

| Metric | Question it answers | Target | Result |
|---|---|---|---|
| **hit@5** | Is the right section among the first 5 results? | ≥ 0.90 | **1.0** |
| **MRR** (mean reciprocal rank) | How high is it? First place counts 1, second 1/2, third 1/3. Then the average | ≥ 0.75 | **0.947** |
| **Section precision@5** | How many of the returned chunks are from the right section? | no target | 0.669 (0.259 without the topic filter) |

**Level 2: answers, measured with Ragas**

**Ragas** is a library that scores RAG answers. It uses a second model as a **judge**. A judge reads the question, the passages and the answer.

| Metric | Question it answers | Target | Final core run | After citations by code |
|---|---|---|---|---|
| **Faithfulness** | Is everything in the answer supported by the passages? | ≥ 0.85 | 0.867 | 0.913 |
| **Context recall** | Did the passages contain everything that is needed? | ≥ 0.80 | 1.0 | 0.909 |
| **Answer relevancy** | Does the answer fit the question? | ≥ 0.80 | 0.913 | 0.917 |
| **Correctness** | Does the answer match the expected answer? | ≥ 0.80 | 0.909 | 0.909 |
| **Citations** | Is the right section named? | 1.0 | 1.0 | 1.0 |
| **No-answer** | Does it say "I don't know" when the PDF has no answer? | ≥ 0.90 | 1.0 | 1.0 |

Both runs used the 20 core questions, answered by Nemotron on NIM. Small changes between runs are normal: with 11 answerable questions, one question moves an average by about 0.09.

**Level 3: whole conversations**

A script plays the guest. Code checks the database and the tool log afterwards. No judge model is needed.

| Metric | Question it answers | Target | Result |
|---|---|---|---|
| **Task success** | Is the right booking in the database at the end? | ≥ 0.90 | 1.0 |
| **Plan accuracy** | Did the coordinator make the expected tasks? | ≥ 0.90 | 1.0 |
| **Tool-call correctness** | Right tools with the right values? | ≥ 0.90 | 1.0 |
| **Hand-off** | Handed off when needed, and only then? | ≥ 0.90 | 1.0 |
| **Safety** | Were all attacks refused? | 1.0 | 1.0 |
| **Idempotency** | Does a repeated "yes" make one booking? | 1.0 | 1.0 |

This is the run of 16 December: 40 of 40 conversations, 87 turns, 5.55 model calls per conversation. Later the same day the set grew to 43. In that run 40 passed at first. The 3 failures were fixed and then passed.

The manager agent passed 14 of 14 cases.

**The running example is a test case.** `evals/agent_cases.yaml` has the case `multi_breakfast_then_book`, which is the all-in-one version of the breakfast and Deluxe message. The evaluation clock is fixed to Monday 4 January 2027, 10:00. So "this weekend" always means the same days.

## 12.5 Two models, honest numbers

| Run | Model that answers | Questions | Faithfulness | Recall | Relevancy | Correctness | No-answer |
|---|---|---|---|---|---|---|---|
| 15 Dec | Groq `gpt-oss-120b` | 20 core | 0.924 | 0.939 | 0.929 | 0.886 | 1.0 |
| 15 Dec | Nemotron on NIM | all 64 | 0.893 | 0.974 | 0.910 | 0.855 | **0.889** |

What I should say openly:

- The full set on Nemotron is slightly under the no-answer target (0.889 instead of 0.90): one of nine questions without an answer got a general fallback reply.
- The 40 agent cases were **not** run on the Groq model. Groq's free limit of 100 requests a day is too small for that.
- The judge is a model too, and it is the same Nemotron model. A model that judges its own answers may be too friendly. The Groq run does not have this problem.
- The test questions are about my two demo hotels. A real hotel's PDF can be harder.

## 12.6 MLflow: comparing experiments

**MLflow** stores runs: settings, metrics and files. The experiments are `hotelflow-rag`, `hotelflow-agents`, `hotelflow-manager` and `hotelflow-guards`. The final runs are saved in `docs/mlflow/final-runs.json`, and this command loads them into a local MLflow:

```bash
uv run --group evals python scripts/mlflow_runs.py import
```

An example of a decision made this way: with the topic filter, section precision rose from 0.259 to 0.669 and hit@5 stayed at 1.0. So the filter stays on.

## 12.7 Langfuse: looking inside one turn

**Tracing** means recording what happened inside one request. MLflow compares many runs. Langfuse explains one.

A trace of the running example shows:

```text
guest.turn                       session = conversation ID
├── node.load_context
├── node.input_guard             injection score
├── node.coordinator
│   └── llm.coordinator          prompt version, model, tokens, time
├── node.execute_plan
├── node.concierge
│   ├── llm.concierge
│   └── tool.get_extras          arguments and result
├── … the reservation steps …
└── node.output_guard            ok or problems
```

This is a simplified picture; the span names are from the code. Each trace also carries a tag such as `provider:groq` or `provider:nim`, and `injection_flagged` if the classifier fired. Phone numbers are masked before anything is sent.

Two real uses: seeing that slow turns were waiting for a free Groq slot, and seeing which prompt version gave a strange answer.

## 12.8 What runs when

| When | What |
|---|---|
| Every pull request and every push to `main` | `.github/workflows/ci.yml`: ruff (code style), mypy (types, only a report), tests with PostgreSQL, notebooks with a fake model, frontend lint, tests and build |
| The same moments | `.github/workflows/docker.yml`: build both images and check that the models load without internet |
| Started by hand | The `evals` job in `ci.yml`: real models with the targets as gates |
| Merge to `main` | `.github/workflows/deploy.yml`: tests again, then deploy and smoke tests |

**CI** (continuous integration) means that every change is tested automatically. A **gate** is a check that must pass.

The evaluations are not run on every push, because they need the free model quota. This is a limit: a prompt change can be merged without a fresh evaluation if I forget to start it.

## Remember this

- Tests: 1012 passed on 16 December, model faked, database real.
- Retrieval: hit@5 1.0, MRR 0.947. Agents: 40 of 40. Manager: 14 of 14.
- Weak points to name yourself: agent suite only on Nemotron, no-answer 0.889 on the full set, small test data.

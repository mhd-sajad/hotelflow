# HotelFlow AI: the study guide

This guide explains the whole project in simple English: what it does, how it works, and why it was built this way. It was written on 28 December 2026 from the code, `SPEC.md`, the documents in `docs/` and the Git history (commit `6f23da3`).

Every chapter can be read alone. Each one starts with three sentences, "what and why", and ends with "Remember this".

---

## The chapters

| # | Chapter | What you learn |
|---|---|---|
| 1 | [The big picture](01-big-picture.md) | The problem, the users, and what kind of AI this is |
| 2 | [Architecture](02-architecture.md) | All parts, and one message on its way through them |
| 3 | [Tour of the repository](03-repo-tour.md) | Which folder does what |
| 4 | [Backend](04-backend.md) | FastAPI, logins, live updates, limits |
| 5 | [**LangGraph in depth**](05-langgraph.md) | Graph, state, plan, ReAct, workflow, pause and continue |
| 6 | [Tools and prompts](06-tools-and-prompts.md) | How a model uses tools, contracts, prompt versions |
| 7 | [The LLM gateway](07-llm-gateway.md) | Groq, NVIDIA NIM, limits, retries, tracing |
| 8 | [RAG](08-rag.md) | From the PDF to an answer with its source |
| 9 | [Database](09-database.md) | Tables, separation of hotels, no double booking |
| 10 | [Safety and guardrails](10-safety-and-guardrails.md) | Attacks, checks, calling a person |
| 11 | [Frontend](11-frontend.md) | The pages and how they get data |
| 12 | [Testing and evaluation](12-testing-and-evaluation.md) | Tests, measurements and results |
| 13 | [Local setup](13-local-setup.md) | Run it on a laptop, and the local dependencies |
| 14 | [Infrastructure and deployment](14-infrastructure-and-deployment.md) | Azure, Bicep, automatic deployment, costs |
| 15 | [Problems and fixes](15-problems-and-fixes.md) | What broke and what I learned |
| 16 | [Key decisions](16-key-decisions.md) | What was chosen, what was rejected, and the price |
| 17 | [Limitations and future work](17-limitations-and-future-work.md) | What is missing or weak |
| 18 | [**Review prep**](18-review-prep.md) | 66 questions with answers, demo script, cheat sheet |
| 19 | [Glossary](19-glossary.md) | Every technical word |

The guide is about 95 A4 pages when printed, with 18 diagrams.

## How to read it

**If you have one hour**

1. [Chapter 1](01-big-picture.md): 10 minutes.
2. [Chapter 5](05-langgraph.md), sections 5.1 to 5.7: 25 minutes. The examiner asked about LangGraph.
3. [Chapter 18](18-review-prep.md): the demo script and the cheat sheet, then as many questions as you can.

**If you have one day**

1. Morning: chapters 1, 2 and 5. Draw the graph on paper without looking.
2. Then chapters 6, 8, 9 and 10. Open the files that they name.
3. Afternoon: chapters 14 and 15, then 7 and 12.
4. Skim 3, 4, 11, 13, 16 and 17.
5. Evening: chapter 18. Answer aloud, in your own words. Do the demo once.

**A good way to learn a chapter:** read "what and why", look at the diagram, open the named file next to the text, then explain the "Remember this" part aloud.

## The running example

One guest goes through the whole guide. At **Sunrise Inn** the guest writes:

> "Is breakfast available? If yes, book me a Deluxe for this weekend"

Each chapter shows what happens to this message in its part of the system.

## Things to know

- **Rule numbers.** `BR-20`, `SEC-04` or `AC-14` are rules in `SPEC.md`: business rules, security rules and acceptance checks.
- **Code snippets** are copied from the repo with their line numbers. Line numbers move when the code changes. The names stay.
- **"Test run for this guide"** means: on 28 December the real code was run in a cloud test machine, with the real Nemotron model on NVIDIA NIM and the clock set to 29 December 2026. It was one run for each case and no official evaluation. A model may use other words in another run. The official results are in `docs/test-report.md`.
- **"I"** is the owner of the project. The answers are written so that you can say them. Change every sentence that is not exactly true for you.
- **Honest gaps** are named where they belong and collected in [chapter 17](17-limitations-and-future-work.md).
- **Diagrams** are written in Mermaid. GitHub shows them as pictures.
- If this guide and `SPEC.md` disagree, `SPEC.md` is right.

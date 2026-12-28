# 16. Key decisions and trade-offs

[Guide index](00-index.md) · Previous: [15. Problems and fixes](15-problems-and-fixes.md) · Next: [17. Limitations and future work](17-limitations-and-future-work.md)

**What and why, in three sentences.** `docs/decisions.md` has more than 200 entries. This chapter keeps the ones an examiner is likely to ask about, in plain words. A **trade-off** means: you win something and pay for it with something else.

Main file: `docs/decisions.md`. The spec sections are in `SPEC.md`.

---

## 16.1 Agents

| Decision | Why | Rejected | Price we pay |
|---|---|---|---|
| A **coordinator** that makes a plan of 1 to 3 tasks | One message can hold two wishes, and one can depend on the other | A router that picks one agent | One more model call per turn |
| Booking is a **fixed workflow** | Money and rooms: the steps must be the same every time and testable | A free ReAct agent with a booking tool | Less flexible, more code |
| The concierge is a **ReAct** agent | Questions are open, so the model may choose the tool | A fixed chain of steps | Less predictable, so max. 3 tool rounds |
| **LangGraph** | Has state, pause and resume, and saving to PostgreSQL built in | Own loop, or a simple chain | A library to learn and update |
| **Postgres checkpointer** | A chat survives a restart, and the data is in one database | Memory only, lost at restart | More database writes |
| The **confirm gate is last** in a turn | All answers reach the guest together with the price summary | Pause inside the workflow | More complex edges in the graph |
| **"Yes" is handled by code** when it is clear | Fast, and no model can misread it | Always ask a model | Only fixed words are recognised; the rest goes to the model |
| **Facts are checked after phrasing** | A model could change a price | Trust the model | Sometimes the plainer code text is shown |
| **Fixed confirmation text** in English | 0.7 instead of 12.6 seconds on the live site | A model writes it | Less personal |

## 16.2 Models

| Decision | Why | Rejected | Price we pay |
|---|---|---|---|
| **One gateway** for all model calls | One place for retries, limits, tracing and changing provider | Calls spread over the code | One central file that must be right |
| **Groq first, NIM second** | Groq is fast, NIM has more quota | One provider | Two models with slightly different style |
| Change after **2 seconds of waiting** | A guest should not wait for a quota | Always wait for Groq | More answers from the slower-thinking model |
| NIM model **Nemotron 3.5 Super** | Good with our formats, 1 to 5 seconds | Nemotron Ultra 550B (up to 16 s), Mistral Large 4 and Kimi K3.1 (timed out) | Quality differs a little from Groq's model |
| **No cache** for answers | Could show one hotel's answer to another, or old prices | A cache by question | More model calls |
| Budget of **40 calls** per chat | Stops endless loops and cost | No limit | Very long chats end with a hand-off |

## 16.3 RAG

| Decision | Why | Rejected | Price we pay |
|---|---|---|---|
| **RAG** instead of training a model | A new PDF works at once, and answers have a source | Fine-tuning per hotel | Search must be good |
| **pgvector** in PostgreSQL | One database, and row-level security also protects vectors | A separate vector database | Not made for many millions of vectors |
| **e5-small**, local | Free, many languages, small | A paid embedding service | Memory in the API |
| **Hotel filter before ranking** | No other hotel's text can even be ranked | Filter afterwards | None at this size |
| **Similarity limit 0.78** | Below it the honest answer is "I don't have that information" | Always answer | Some strange wordings may miss |
| **Citations by code** | Every PDF answer names its section | Ask the model | Word matching is simple and can pick a neighbour section |
| Prices **never from the PDF** | The database is always current | Read prices from text | The manager must keep prices in the portal |

## 16.4 Data and security

| Decision | Why | Rejected | Price we pay |
|---|---|---|---|
| **Row-level security** plus a filter in every query | If a developer forgets the filter, the database still protects | Only filters in code | More setup and tests |
| **Two database roles** | The app cannot change tables or switch off the rules | One role for all | Two addresses to configure |
| **Exclusion constraint** against double booking | The database decides, also for 50 guests at once | "Check, then insert" in code | Needs a PostgreSQL extension |
| **Idempotency key** per read-back | A repeated "yes" gives the same booking | Hope that nobody clicks twice | One more column |
| Hotel ID **never in a tool schema** | The model cannot choose another hotel | Model fills in the hotel | Context must be passed by code |
| **Own rules as guards** | Clear, testable, no version conflict | Guardrails AI | We maintain the rules |
| Classifier only **watches** | It wrongly flagged 4 of 20 normal messages | Block at once | Some attacks are only recorded. Other layers must stop damage |
| Same sentence for every failed identity check | An attacker learns nothing | Say which field is wrong | An honest guest gets less help |

## 16.5 Tests and operations

| Decision | Why | Rejected | Price we pay |
|---|---|---|---|
| **Agent tests by code**, on the database and the path | Clear yes or no | A model as judge for everything | Style is not measured |
| **Real-model tests by hand** | Free quotas | On every push | A bad prompt could be merged before somebody runs them |
| **Azure Container Apps**, scale to zero | Nearly free when nobody is online | A virtual machine, Kubernetes | Cold start of 30 to 90 s |
| **At most one API replica** | 35 database connections, limiter in memory | More replicas | Limit on growth |
| **API not public** | Smaller target, one address | Public API | nginx must be configured well |
| **Models inside the image** | Cold start without downloads | Download at start | Large image |
| **No Key Vault** | One less resource and role | Key Vault | Weaker rotation and audit of secrets |
| **OIDC** login | No Azure password in GitHub | Stored password | Setup is fussy ([chapter 15](15-problems-and-fixes.md)) |
| Langfuse **Cloud**, MLflow only **local** | Hosting Langfuse needs four more services | Host both | Masked traces go to an outside service in the EU |
| Summary job **every 15 minutes** in the cloud | Every minute would use up the free amount | Every minute | A summary can come 15 minutes late |

## 16.6 How to defend a decision

Use this pattern: "**I needed** … **I looked at** … **I chose** … because … **The price is** … and at larger scale I would …"

Example: "I needed booking to be safe. I looked at one ReAct agent with a booking tool, and at a fixed workflow. I chose the workflow, because code then decides every write. The price is less flexibility. For open questions I still use ReAct."

## Remember this

- Three ideas explain most decisions: **code decides, the model speaks**; **the database is the last guard**; **free when idle**.
- Always name the price. A decision without a price sounds learned by heart.

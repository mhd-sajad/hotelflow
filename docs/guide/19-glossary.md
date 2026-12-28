# 19. Glossary

[Guide index](00-index.md) · Previous: [18. Review prep](18-review-prep.md)

**What and why, in three sentences.** Every technical word of this guide in one or two simple sentences. The number shows the chapter with the full explanation. Learn the words of chapter 5 first.

Main files: the chapters `docs/guide/01-big-picture.md` to `docs/guide/18-review-prep.md`.

---

## A

| Word | Meaning | Chapter |
|---|---|---|
| **Acceptance check (AC)** | A numbered test of the finished product, AC-01 to AC-18 in `SPEC.md`. It says what must work. | [12](12-testing-and-evaluation.md) |
| **Agent** | A program that uses a language model to decide what to do next, often with tools. | [1](01-big-picture.md) |
| **Alembic** | The tool that changes the database structure step by step, in versions. | [9](09-database.md) |
| **Alert** | A message for the manager in the portal, for example when a guest wants to speak to a person. | [10](10-safety-and-guardrails.md) |
| **API** | Application programming interface: the door through which one program talks to another. Ours is under `/api`. | [2](02-architecture.md) |
| **argon2** | A slow, safe way to store passwords as a hash. | [4](04-backend.md) |
| **Audit log** | A table that records every change: who, what, when. It is only added to. | [9](09-database.md) |
| **Azure** | Microsoft's cloud: rented computers and services. | [14](14-infrastructure-and-deployment.md) |
| **Azure Container Apps** | An Azure service that runs containers and can scale them to zero. | [14](14-infrastructure-and-deployment.md) |

## B

| Word | Meaning | Chapter |
|---|---|---|
| **Bicep** | Microsoft's language to describe Azure resources in a text file. | [14](14-infrastructure-and-deployment.md) |
| **Blob storage** | Storage for files in Azure. We keep room photos there. | [14](14-infrastructure-and-deployment.md) |
| **Bound parameter** | A value sent to the database separately from the SQL text, so that it can never be read as a command. | [9](09-database.md) |
| **Budget (LLM call budget)** | The limit of 40 model calls for one chat. | [7](07-llm-gateway.md) |

## C

| Word | Meaning | Chapter |
|---|---|---|
| **Cache** | Saved results that are used again. We do not cache answers of the model. | [7](07-llm-gateway.md) |
| **Certificate** | A file that proves the address of a website and makes `https` possible. | [14](14-infrastructure-and-deployment.md) |
| **Checkpoint** | A saved copy of the graph's state after a step. | [5](05-langgraph.md) |
| **Checkpointer** | The LangGraph part that saves and loads checkpoints. Ours uses PostgreSQL. | [5](05-langgraph.md) |
| **Chunk** | A small piece of a document, at most 400 tokens, that can be searched. | [8](08-rag.md) |
| **CI (continuous integration)** | Automatic tests on every pull request. | [12](12-testing-and-evaluation.md) |
| **Citation** | The source line under an answer, for example "Source: Breakfast". | [8](08-rag.md) |
| **Classifier** | A model that puts a text into a class, here "safe" or "injection". | [10](10-safety-and-guardrails.md) |
| **Coding agent** | An AI program that writes code on instruction. This project used one. | [18](18-review-prep.md) |
| **Cold start** | The waiting time when a sleeping app has to start first. | [14](14-infrastructure-and-deployment.md) |
| **Concierge** | The agent that answers questions about the hotel. | [5](05-langgraph.md) |
| **Conditional edge** | An edge in a graph where a function chooses the next node. | [5](05-langgraph.md) |
| **Confirm gate** | The node where the graph waits for the guest's "yes". | [5](05-langgraph.md) |
| **Constraint** | A rule in the database that no data may break. | [9](09-database.md) |
| **Container** | A closed box with a program and everything it needs, started from an image. | [13](13-local-setup.md) |
| **Context (runtime context)** | Data that code passes to the graph and that the model never sees: hotel, role, database. | [5](05-langgraph.md) |
| **Contract (tool contract)** | The exact input, output and errors of a tool, written as Pydantic models. | [6](06-tools-and-prompts.md) |
| **Coordinator** | The agent that splits a message into 1 to 3 tasks. | [5](05-langgraph.md) |
| **CORS** | A browser rule about calls to other addresses. We avoid the topic with one address for everything. | [4](04-backend.md) |
| **Cosine distance** | A way to measure how different two vectors are. Small means similar meaning. | [8](08-rag.md) |
| **Coverage check** | The check which of 10 important topics are missing in a hotel's documents. | [8](08-rag.md) |
| **Cutoff** | The last moment for a free change or cancellation, for example 24 hours before check-in. | [1](01-big-picture.md) |

## D

| Word | Meaning | Chapter |
|---|---|---|
| **Deadlock** | Two transactions wait for each other, so none can continue. | [15](15-problems-and-fixes.md) |
| **DeBERTa** | The type of small neural network that we use as injection classifier. | [10](10-safety-and-guardrails.md) |
| **Deep learning** | Machine learning with neural networks that have many layers. | [1](01-big-picture.md) |
| **Dependency** | A library or service that the program needs. In FastAPI also: a function that runs before the endpoint. | [4](04-backend.md) |
| **Deploy** | Bring a new version to the server where users reach it. | [14](14-infrastructure-and-deployment.md) |
| **DNS** | The phone book of the internet. It turns a name into an address. | [14](14-infrastructure-and-deployment.md) |
| **Docker** | A program that builds and runs containers. | [13](13-local-setup.md) |
| **Docker Compose** | Starts several containers from one file. | [13](13-local-setup.md) |

## E

| Word | Meaning | Chapter |
|---|---|---|
| **Edge** | The connection from one node to the next in a graph. | [5](05-langgraph.md) |
| **Embedding** | A list of numbers that describes the meaning of a text. Ours has 384. | [8](08-rag.md) |
| **Endpoint** | One address of an API with one job, for example `POST /api/{hotel}/chat`. | [4](04-backend.md) |
| **Environment variable** | A setting that is given to a program from outside, not in the code. | [13](13-local-setup.md) |
| **Evaluation (eval)** | A measurement of quality with many example questions. | [12](12-testing-and-evaluation.md) |
| **Exclusion constraint** | A PostgreSQL rule that forbids overlapping rows. It prevents double bookings. | [9](09-database.md) |
| **Exponential backoff** | Wait longer after each failed try: 1, 2, 4 seconds and so on. | [7](07-llm-gateway.md) |
| **Extras** | Things that can be added to a booking: breakfast, extra bed, airport transfer. | [1](01-big-picture.md) |

## F

| Word | Meaning | Chapter |
|---|---|---|
| **Fail closed** | If a check cannot run, refuse. | [10](10-safety-and-guardrails.md) |
| **Fail open** | If a check cannot run, continue. Our classifier does this, because other layers protect. | [10](10-safety-and-guardrails.md) |
| **Faithfulness** | A score that says how much of an answer is supported by the passages found. | [12](12-testing-and-evaluation.md) |
| **Fallback** | The second way when the first one fails. | [7](07-llm-gateway.md) |
| **FastAPI** | The Python library for our API. | [4](04-backend.md) |
| **Federated credential** | A trust rule in Azure that accepts a token from another service, here GitHub. | [14](14-infrastructure-and-deployment.md) |
| **Fine-tuning** | Training a ready model further with own data. We do not do it. | [8](08-rag.md) |

## G

| Word | Meaning | Chapter |
|---|---|---|
| **Gateway (LLM gateway)** | The one file through which all model calls go. | [7](07-llm-gateway.md) |
| **GHCR** | GitHub Container Registry: the place where our images are stored. | [14](14-infrastructure-and-deployment.md) |
| **GitHub Actions** | GitHub's service that runs our tests and deployments. | [14](14-infrastructure-and-deployment.md) |
| **Graph** | Boxes (nodes) connected by arrows (edges). Here it describes the steps of an agent. | [5](05-langgraph.md) |
| **Groq** | A company that runs language models very fast. Our first provider. | [7](07-llm-gateway.md) |
| **Grounding** | Making sure that an answer rests on given facts and not on the model's memory. | [8](08-rag.md) |
| **Guardrails** | Checks around the model for input and output. Our code is in `hotelflow/guards/`. | [10](10-safety-and-guardrails.md) |

## H

| Word | Meaning | Chapter |
|---|---|---|
| **Hand-off** | Passing the conversation to a person. | [10](10-safety-and-guardrails.md) |
| **Hash** | A fixed-length fingerprint of data. The same file always gives the same hash. | [8](08-rag.md) |
| **Held-out set** | Test examples that were not used to adjust the system. | [10](10-safety-and-guardrails.md) |
| **hit@5** | The share of questions where the right section is among the first 5 results. | [12](12-testing-and-evaluation.md) |
| **HNSW** | A fast but approximate search index for vectors. | [8](08-rag.md) |

## I

| Word | Meaning | Chapter |
|---|---|---|
| **Idempotent, idempotency key** | Doing it twice has the same effect as once. The key recognises the repeat. | [9](09-database.md) |
| **Image (container image)** | The packed file from which containers are started. | [14](14-infrastructure-and-deployment.md) |
| **Infrastructure as code** | Servers and settings are described in files and stored in Git. | [14](14-infrastructure-and-deployment.md) |
| **Ingress** | The way traffic comes into an app. "Internal" means not from the internet. | [14](14-infrastructure-and-deployment.md) |
| **Interrupt** | The LangGraph function that pauses a graph and waits for an answer. | [5](05-langgraph.md) |

## J

| Word | Meaning | Chapter |
|---|---|---|
| **Jailbreak** | A text that tries to make a model ignore its rules. | [10](10-safety-and-guardrails.md) |
| **Jitter** | A small random extra wait, so that not everybody tries again at the same moment. | [7](07-llm-gateway.md) |
| **Job** | A container that starts, does one task and stops. | [14](14-infrastructure-and-deployment.md) |
| **JSON** | A text format for data with names and values. | [4](04-backend.md) |
| **Judge** | A model that scores the answers of a model. | [12](12-testing-and-evaluation.md) |
| **JWT** | JSON Web Token: a signed text that proves who is logged in. | [4](04-backend.md) |

## L

| Word | Meaning | Chapter |
|---|---|---|
| **Langfuse** | The tool that records every step of a conversation and stores prompt versions. | [7](07-llm-gateway.md) |
| **LangGraph** | The library for our agent graphs. | [5](05-langgraph.md) |
| **Lazy loading** | Load a part of the web app only when it is needed. | [11](11-frontend.md) |
| **LLM** | Large language model: a model that reads and writes text. | [1](01-big-picture.md) |
| **Log Analytics** | The Azure service that collects logs. | [14](14-infrastructure-and-deployment.md) |

## M

| Word | Meaning | Chapter |
|---|---|---|
| **Machine learning (ML)** | Programs that learn rules from examples. | [1](01-big-picture.md) |
| **Managed certificate** | A certificate that Azure creates and renews by itself. | [14](14-infrastructure-and-deployment.md) |
| **Managed identity** | An Azure account for a program, without a password. | [14](14-infrastructure-and-deployment.md) |
| **Migration** | One versioned step that changes the database structure. | [9](09-database.md) |
| **MLflow** | The tool that stores and compares evaluation runs. | [12](12-testing-and-evaluation.md) |
| **Mock** | A fake part used in tests, for example a model with fixed answers. | [12](12-testing-and-evaluation.md) |
| **MRR** | Mean reciprocal rank: 1.0 if the right result is always first, 0.5 if it is always second. | [12](12-testing-and-evaluation.md) |

## N

| Word | Meaning | Chapter |
|---|---|---|
| **Neural network** | A model made of many simple calculations in layers. | [10](10-safety-and-guardrails.md) |
| **nginx** | A web server. It sends the pages and passes API calls on. | [2](02-architecture.md) |
| **NIM (NVIDIA NIM)** | NVIDIA's service for running models. Our second provider. | [7](07-llm-gateway.md) |
| **Node** | One step in a graph, a Python function. | [5](05-langgraph.md) |
| **Notebook** | A document with text and code that runs step by step. | [3](03-repo-tour.md) |

## O

| Word | Meaning | Chapter |
|---|---|---|
| **OCR** | Reading text from a picture. Not built. | [17](17-limitations-and-future-work.md) |
| **OIDC** | OpenID Connect: login with a short-lived signed token instead of a password. | [14](14-infrastructure-and-deployment.md) |
| **Ollama** | A program that runs models on your own laptop. | [7](07-llm-gateway.md) |
| **Overlap** | The part of a chunk that is repeated in the next one, about 60 tokens. | [8](08-rag.md) |

## P

| Word | Meaning | Chapter |
|---|---|---|
| **p50, p95** | Half of the values are below p50, and 95 % are below p95. | [12](12-testing-and-evaluation.md) |
| **Pending action** | A booking or change that waits for the "yes". | [5](05-langgraph.md) |
| **pgvector** | The PostgreSQL extension that stores and compares vectors. | [8](08-rag.md) |
| **PII** | Personal data such as name, phone and e-mail. | [10](10-safety-and-guardrails.md) |
| **Plan-and-execute** | A pattern: first make a plan, then run its steps. | [5](05-langgraph.md) |
| **Pooler (connection pooler)** | A program that shares a few database connections between many users. | [17](17-limitations-and-future-work.md) |
| **PostgreSQL** | Our database. | [9](09-database.md) |
| **Prompt** | The text with instructions that is sent to a model. | [6](06-tools-and-prompts.md) |
| **Prompt injection** | A text from outside that contains hidden orders for the model. | [10](10-safety-and-guardrails.md) |
| **Provider** | A company or program that runs the model for us. | [7](07-llm-gateway.md) |
| **Pull request (PR)** | A proposed change on GitHub that is reviewed before it is merged. | [3](03-repo-tour.md) |
| **Pydantic** | The Python library that checks the shape of data. | [4](04-backend.md) |

## Q

| Word | Meaning | Chapter |
|---|---|---|
| **Quota** | The amount that you may use, for example requests a day. | [7](07-llm-gateway.md) |

## R

| Word | Meaning | Chapter |
|---|---|---|
| **RAG** | Retrieval-augmented generation: search first, then answer with the passages found. | [8](08-rag.md) |
| **Ragas** | A library that measures the quality of RAG. | [12](12-testing-and-evaluation.md) |
| **Rate limit** | How many requests are allowed in a certain time. | [7](07-llm-gateway.md) |
| **React** | The JavaScript library for our pages. | [11](11-frontend.md) |
| **ReAct** | Reason and act: the model chooses a tool, sees the result, and decides again. | [5](05-langgraph.md) |
| **Read-back** | The summary with dates and price that the guest must confirm. | [1](01-big-picture.md) |
| **Redis** | A very fast store in memory. Langfuse uses it locally. | [13](13-local-setup.md) |
| **Reducer** | The rule for how a new value is joined with the old one in the state. | [5](05-langgraph.md) |
| **Regular expression** | A pattern for finding text. | [10](10-safety-and-guardrails.md) |
| **Replica** | One running copy of an app. | [14](14-infrastructure-and-deployment.md) |
| **Repository (repo)** | The project folder with its Git history. | [3](03-repo-tour.md) |
| **Reservation workflow** | The fixed steps for a booking. | [5](05-langgraph.md) |
| **Resource group** | A folder for Azure resources. | [14](14-infrastructure-and-deployment.md) |
| **Responder** | The node that puts the results of all tasks into one reply. | [5](05-langgraph.md) |
| **Revision** | One version of a Container App. | [14](14-infrastructure-and-deployment.md) |
| **Role** | What a user may do: manager or housekeeping. In the database: the user of a connection. | [9](09-database.md) |
| **Rollback** | Going back to an older version. | [14](14-infrastructure-and-deployment.md) |
| **Router (code)** | In FastAPI a group of endpoints. In an agent system a part that picks one agent. | [4](04-backend.md) |
| **Row-level security (RLS)** | A database rule that shows each transaction only the rows of its hotel. | [9](09-database.md) |

## S

| Word | Meaning | Chapter |
|---|---|---|
| **Savepoint** | A point inside a transaction to which it can go back. | [9](09-database.md) |
| **Scale to zero** | No copy runs when nobody uses the app. | [14](14-infrastructure-and-deployment.md) |
| **Schema** | The description of the shape of data. | [6](06-tools-and-prompts.md) |
| **SECURITY DEFINER** | A database function that runs with the rights of its owner. We use it for a few small lookups before a hotel is known. | [9](09-database.md) |
| **Seed** | Create the demo data. | [9](09-database.md) |
| **Side effect** | A change outside the function, for example saving a booking. | [5](05-langgraph.md) |
| **Similarity threshold** | The value 0.78 below which a passage is not used. | [8](08-rag.md) |
| **Slug** | The short name of a hotel in the address, for example `sunrise-inn`. | [2](02-architecture.md) |
| **Smoke test** | A quick check that the most important things work. | [14](14-infrastructure-and-deployment.md) |
| **Startup probe** | The question "are you ready?" that Azure asks a starting app. | [14](14-infrastructure-and-deployment.md) |
| **State** | The shared data of one conversation in the graph. | [5](05-langgraph.md) |
| **Streaming** | Showing an answer word by word. Not built. | [17](17-limitations-and-future-work.md) |
| **Structured output** | An answer of the model in a fixed JSON form. | [7](07-llm-gateway.md) |
| **Subgraph** | A graph inside a graph. The concierge is one. | [5](05-langgraph.md) |
| **Superuser** | A database user who may do everything. The app is never one. | [15](15-problems-and-fixes.md) |

## T

| Word | Meaning | Chapter |
|---|---|---|
| **Tag** | The name of one version of an image. Ours is the Git commit ID. | [14](14-infrastructure-and-deployment.md) |
| **Tailwind CSS** | A library for styling pages with small class names. | [11](11-frontend.md) |
| **Temperature** | How random a model answers. 0 means as steady as possible. | [7](07-llm-gateway.md) |
| **Tenant** | One customer in a shared system. Here: one hotel. | [2](02-architecture.md) |
| **Thread (LangGraph)** | The saved history of one conversation, found by `thread_id`. | [5](05-langgraph.md) |
| **Throttle** | Slow down on purpose to stay under a limit. | [7](07-llm-gateway.md) |
| **Token (login)** | See JWT. | [4](04-backend.md) |
| **Token (text)** | A piece of text, often part of a word. Models count in tokens. | [7](07-llm-gateway.md) |
| **Tool** | A Python function that a model may ask for, or that code calls. | [6](06-tools-and-prompts.md) |
| **Tool call** | The model's request to run a tool with certain values. | [6](06-tools-and-prompts.md) |
| **Tool log** | The record of the tools that ran. It decides what really happened. | [6](06-tools-and-prompts.md) |
| **Trace, tracing** | The recorded steps of one request. | [7](07-llm-gateway.md) |
| **Transaction** | Several database steps that happen completely or not at all. | [9](09-database.md) |
| **Trigger** | A database function that runs by itself after a change. | [9](09-database.md) |
| **TypeScript** | JavaScript with types. | [11](11-frontend.md) |

## U

| Word | Meaning | Chapter |
|---|---|---|
| **uv** | The tool that installs Python and its packages. | [13](13-local-setup.md) |
| **Uvicorn** | The server that runs FastAPI. | [4](04-backend.md) |

## V

| Word | Meaning | Chapter |
|---|---|---|
| **vCPU** | A share of a processor. | [14](14-infrastructure-and-deployment.md) |
| **Vector** | A list of numbers. | [8](08-rag.md) |
| **Vite** | The tool that builds the web app. | [11](11-frontend.md) |
| **Vitest** | The test tool for the web app. | [11](11-frontend.md) |

## W

| Word | Meaning | Chapter |
|---|---|---|
| **WebSocket** | A connection that stays open, so that the server can send news at any time. | [4](04-backend.md) |
| **Workflow** | A fixed order of steps. In GitHub also: a file in `.github/workflows/`. | [5](05-langgraph.md) |
| **Workload profile** | Decides on which kind of machine a Container App runs and how you pay. | [14](14-infrastructure-and-deployment.md) |

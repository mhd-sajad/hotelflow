# 5. LangGraph in depth

[Guide index](00-index.md) · Previous: [4. Backend](04-backend.md) · Next: [6. Tools and prompts](06-tools-and-prompts.md)

**What and why, in three sentences.** LangGraph is a Python library that lets me draw an AI application as a graph: boxes that do work, and arrows that say what comes next. I use it because a booking conversation is a process with steps, branches and a long pause while the guest thinks. LangGraph gives me exactly those three things, and it can save the whole process in PostgreSQL.

This is the most important chapter for the review. Versions used: `langgraph` 1.3.3 and `langgraph-checkpoint-postgres` 3.3.0 (`pyproject.toml`).

Main files: `hotelflow/agents/guest_graph.py`, `hotelflow/agents/state.py`, `hotelflow/agents/session.py`, `hotelflow/agents/reservation.py`, `hotelflow/agents/coordinator.py`, `hotelflow/agents/concierge.py`, `hotelflow/agents/manager.py`. Walkthroughs: `notebooks/05_reservation.ipynb`, `notebooks/08_coordinator.ipynb`.

**Contents:** [5.1 Basics](#51-the-basic-words) · [5.2 The guest graph](#52-the-guest-graph) · [5.3 State](#53-the-state) · [5.4 Coordinator](#54-the-coordinator-plan-and-execute) · [5.5 Concierge](#55-the-concierge-react) · [5.6 Reservation](#56-the-reservation-workflow) · [5.7 Interrupt and resume](#57-how-the-graph-pauses-and-continues) · [5.8 What if](#58-what-happens-if) · [5.9 Manager and summary](#59-the-manager-agent-and-the-summary) · [5.10 Why these patterns](#510-why-each-agent-uses-its-pattern) · [5.11 Full trace](#511-the-running-example-as-a-real-trace)

---

## 5.1 The basic words

| Word | Simple meaning | In HotelFlow |
|---|---|---|
| **Graph** | A set of steps and the arrows between them | The guest graph, the small concierge graph, the manager graph |
| **State** | A shared notebook. Every step can read it and write to it | `GuestState` |
| **Node** | One step. A normal Python function: state in, changes out | `coordinator`, `propose`, `execute` |
| **Edge** | A fixed arrow: after A always comes B | `responder` → `output_guard` |
| **Conditional edge** | An arrow with a decision: a function looks at the state and returns the name of the next node | after `input_guard`: coordinator, handoff, responder or take_phone |
| **Reducer** | The rule for joining a new value with the old one in the state | `messages`: add to the list |
| **Checkpoint** | A saved copy of the state after a step | rows in PostgreSQL |
| **Checkpointer** | The part that saves and loads checkpoints | `PostgresSaver` |
| **Thread** | One saved history, found by its `thread_id` | one conversation |
| **Interrupt** | A planned pause in the middle of a graph | `confirm_gate` |

A node returns only what it changes. It does not return the whole state. LangGraph joins the changes into the state with the reducers.

**Is a graph always AI?** No. Most nodes in HotelFlow are plain code. A node calls the model only when language must be understood or written.

## 5.2 The guest graph

One graph handles every guest message. It has 20 nodes: 9 in the outer part and 11 for the reservation workflow.

```mermaid
flowchart TD
    START([START]) --> LC[load_context]
    LC --> IG[input_guard]
    IG -->|"normal message"| CO[coordinator]
    IG -->|"refused"| RE[responder]
    IG -->|"wants a person"| HO[handoff]
    IG -->|"phone number after a hand-off"| TP[take_phone]
    CO -->|"plan ready"| EP{execute_plan}
    CO -->|"no valid plan"| HO
    EP -->|"next task: question"| CI[concierge]
    EP -->|"next task: booking"| RW["reservation workflow<br/>11 nodes"]
    EP -->|"next task: hand-off"| HO
    EP -->|"yes, and something else"| CO
    EP -->|"no task left"| RE
    CI --> EP
    RW --> EP
    HO --> EP
    TP --> RE
    RE --> OG[output_guard]
    OG -->|"a read-back waits"| CG[["confirm_gate: PAUSE"]]
    OG -->|"nothing waits"| END([END])
    CG -->|"yes, no or change"| RW
    CG -->|"asks something else"| LC
```

`confirm_gate` belongs to the reservation workflow. It is drawn separately because it is the last step of a turn. If a specialist runs into an error it can also go to `handoff`; the diagram leaves those arrows out.

What each outer node does:

| Node | Uses the model? | Job |
|---|---|---|
| `load_context` | no | Reads the hotel's rules and local time, and starts a new turn |
| `input_guard` | no LLM, but a small local classifier | Checks length, attacks, insults, off-topic, and signs that a person is needed |
| `coordinator` | yes | Splits the message into 1 to 3 tasks |
| `execute_plan` | only for conditions | Runs the tasks in order. This is the loop of a turn |
| `concierge` | yes | Answers questions with tools |
| `handoff` | no | Creates the alert and the apology |
| `take_phone` | no | Stores the phone number a guest gives after a hand-off |
| `responder` | only for several results or small talk | Writes one reply |
| `output_guard` | no | Checks the reply before the guest sees it |

And here is the real wiring. First the nodes:

From `hotelflow/agents/guest_graph.py`, lines 170 to 181:

```python
def build_guest_graph(checkpointer: Any = None) -> Any:
    g = StateGraph(GuestState, context_schema=GuestDeps)
    g.add_node("load_context", load_context)
    g.add_node("input_guard", input_guard)
    g.add_node("coordinator", coordinator)
    g.add_node("execute_plan", execute_plan)
    g.add_node("concierge", concierge_task)
    g.add_node("handoff", handoff)
    reservation.add_workflow(g, end="execute_plan", gate="execute_plan", replan="load_context")
    g.add_node("take_phone", take_phone)
    g.add_node("responder", responder)
    g.add_node("output_guard", output_guard)
```

- `StateGraph(GuestState, context_schema=GuestDeps)` creates an empty graph. `GuestState` is the shared state. `GuestDeps` describes helpers that nodes may use but that are never saved.
- `add_node("load_context", load_context)` gives a name to a normal Python function.
- `reservation.add_workflow(...)` adds the 11 booking nodes to this same graph. `end="execute_plan"` means that a finished booking step goes back to the task loop.
- `checkpointer` is empty by default, so tests can run the graph without saving.

Then the edges:

From `hotelflow/agents/guest_graph.py`, lines 182 to 200:

```python
g.add_edge(START, "load_context")
g.add_edge("load_context", "input_guard")
g.add_conditional_edges(
    "input_guard",
    route_after_guard,
    ["handoff", "responder", "take_phone", "coordinator"],
)
g.add_conditional_edges("coordinator", route_after_coordinator, ["execute_plan", "handoff"])
g.add_conditional_edges(
    "execute_plan",
    route_plan,
    ["concierge", "handoff", "responder", "coordinator", *reservation.ENTRY],
)
g.add_conditional_edges("concierge", route_after_concierge, ["execute_plan", "handoff"])
g.add_edge("handoff", "execute_plan")
g.add_edge("take_phone", "responder")
g.add_edge("responder", "output_guard")
g.add_conditional_edges("output_guard", route_after_output, ["confirm_gate", "__end__"])
return g.compile(checkpointer=checkpointer)
```

- `add_edge(START, "load_context")`: a new turn always starts here.
- `add_conditional_edges("input_guard", route_after_guard, [...])`: after `input_guard`, LangGraph calls the function `route_after_guard`. It returns one of the listed names.
- The list of names is a promise about possible targets. LangGraph uses it to check and draw the graph.
- `add_edge("handoff", "execute_plan")`: after a hand-off, the loop looks at the plan again. It then marks the remaining tasks as skipped.
- `compile(checkpointer=...)` checks the graph and makes it runnable.

A router is ordinary code. This one decides if the turn ends or waits:

```python
def route_after_output(state: GuestState) -> str:
    return "confirm_gate" if waiting_for_yes(state) else "__end__"
```

`waiting_for_yes` is true when a pending action exists and its status is `proposed`. No model takes part in this decision.

## 5.3 The state

From `hotelflow/agents/state.py`, lines 55 to 74:

```python
class GuestState(TypedDict, total=False):
    # Conversation
    messages: Annotated[list[dict[str, Any]], operator.add]
    conversation_id: str
    language: str
    local_now: str  # hotel-local ISO date-time for this turn (BR-51)
    # Coordinator (agents/coordinator.py, SPEC §5.3)
    plan: list[dict[str, Any]]
    current_task: int
    task_results: Annotated[dict[str, dict[str, Any]], merge_by_task_id]
    # Reservation
    draft: dict[str, Any]
    missing_fields: list[str]
    verified_reference: str | None
    pending_action: dict[str, Any] | None
    # Concierge
    retrieved: Annotated[list[dict[str, Any]], operator.add]
    # Safety
    clarifications_in_a_row: int
    failed_identity_checks: int
```

- `TypedDict, total=False`: a dictionary with known field names. All fields are optional, so a node can return just a few.
- `Annotated[list, operator.add]`: the reducer. A new message is **added** to the list and does not replace it.
- `task_results` uses its own reducer, `merge_by_task_id`. A new result for task `t1` replaces the old result of `t1`, and the other tasks stay.
- Fields without a reducer are simply **replaced** by the newest value.

The most useful fields to know:

| Field | Holds |
|---|---|
| `messages` | The conversation |
| `plan`, `current_task`, `task_results` | The coordinator's tasks and how far they are |
| `draft` | What is known about the booking so far: dates, room type, guests, name |
| `missing_fields` | What the guest still has to tell |
| `pending_action` | The exact booking that waits for "yes" |
| `clarifications_in_a_row`, `failed_identity_checks` | Counters that lead to a hand-off |
| `tool_log` | Every tool call of the conversation |
| `llm_calls` | How many model calls this conversation has used. The limit is 40 |

**What is not in the state, and why.** The hotel ID, the role, the database engine and the clock are in `GuestDeps`, the **runtime context**. Code builds it fresh for every turn. There are two reasons. Saved state is close to the model, and the model must never see or change the hotel. And things like a database connection cannot be saved anyway.

From `hotelflow/agents/state.py`, lines 95 to 100:

```python
ctx: ToolContext
gateway: LLMGateway = field(default_factory=default_gateway)
engine: Engine | None = None
now: datetime | None = None
budget: CallBudget = field(default_factory=CallBudget)
embedder: Embedder | None = None  # concierge search; None = the default e5 model
```

- `ctx` holds hotel, role and conversation.
- `gateway` is the way to the models.
- `now` lets tests and evaluations fix the clock. Empty means the real time.
- `budget` counts model calls for the whole conversation.

## 5.4 The coordinator: plan and execute

**The pattern.** **Plan-and-execute** means: first make a plan for the whole request, then carry it out step by step. HotelFlow splits this into two nodes. `coordinator` plans with the model, and `execute_plan` carries out the plan with code.

**Why it exists.** The first design used a **router**. A router picks one intent per message. "Is breakfast available? If yes, book me a Deluxe for this weekend" has two, so a router would lose one of them.

The model must answer in this exact form:

From `hotelflow/agents/coordinator.py`, lines 50 to 66:

```python
class PlanTask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(description="t1, t2 or t3, in the order the tasks run")
    agent: Agent
    goal: str = Field(description="The task in one self-contained sentence")
    depends_on: str | None = Field(default=None, description="id of an earlier task, or null")
    condition: str | None = Field(
        default=None, description="Run only if this holds for the depends_on task's result"
    )
    handoff_reason: HandoffReason | None = Field(
        default=None, description="Only for agent=handoff: why the guest needs the manager"
    )
    refers_to_earlier: bool | None = Field(
        default=None,
        description="true if the guest accepts or repeats a request from earlier in the chat "
        "(e.g. 'yes, book it anyway'), so the goal carries the details",
    )
```

- `extra="forbid"`: unknown fields are an error.
- `agent` can only be `concierge`, `reservation`, `handoff` or `smalltalk`.
- `goal` is a full sentence, because the next agent works from it.
- `depends_on` and `condition` express "if yes".
- `refers_to_earlier` marks answers such as "yes, book it anyway", where the details are in an earlier message.

For the running example, the real run gave this plan:

```json
[
  {"id": "t1", "agent": "concierge",
   "goal": "Check whether breakfast is available at Sunrise Inn."},
  {"id": "t2", "agent": "reservation",
   "goal": "Book a Deluxe room for this weekend if breakfast is available.",
   "depends_on": "t1", "condition": "breakfast is available"}
]
```

The model's plan is not trusted blindly. Code checks it in `plan_problems`: 1 to 3 tasks, no double IDs, `depends_on` must name an earlier task, and a condition needs a `depends_on`. A bad plan gets one more try. After that the guest is handed to the manager.

**Running the plan.** `execute_plan` takes the tasks one by one, never in parallel:

1. Skip tasks that are finished.
2. If the task has a condition, ask a small yes/no/unknown question about the earlier answer (prompt `plan_condition`). **Only "yes" runs the task.** On "no" it explains why nothing was done. On "unknown" it says it could not confirm the condition, and offers to go ahead anyway.
3. If an earlier task was handed to the manager, skip the rest.
4. Only one booking request at a time. A second one is marked `deferred` and starts after the first is confirmed.
5. Send the graph to the right specialist. Each specialist comes back to `execute_plan`.
6. When no task is left, go to the `responder`.

## 5.5 The concierge: ReAct

**The pattern.** **ReAct** is short for "reason and act". The model thinks, asks for a tool, sees the result, and thinks again, until it can answer. The model chooses the tools.

```mermaid
flowchart LR
    S([START]) --> A["concierge_agent<br/>calls the model"]
    A -->|"asks for a tool"| T["concierge_tools<br/>code runs the tool"]
    T --> A
    A -->|"answers in text"| E([END])
```

It has four tools, and all of them only read: `search_hotel_docs`, `get_hotel_rules`, `get_room_types` and `get_extras`.

The loop cannot run forever:

From `hotelflow/agents/concierge.py`, lines 102 to 112:

```python
rounds = state.get("tool_rounds", 0)
use_tools = rounds < MAX_TOOL_ROUNDS
with tracing.observe("node.concierge_agent", "agent", metadata={"tool_round": rounds}):
    try:
        result = deps.gateway.chat(
            system + state["messages"],
            prompt=prompt,
            budget=deps.budget,
            tools=CONCIERGE_TOOLS if use_tools else None,
            name="llm.concierge",
        )
```

- `rounds` counts how often tools have been used in this question.
- `use_tools` becomes false after three rounds (`MAX_TOOL_ROUNDS = 3`).
- `tools=None` in the next call means the model gets no tools, so it has to answer with what it has.

This is a small graph of its own, with its own state. The guest graph's `concierge` node calls it and turns the answer into the result of the current task. The tool calls go to `tool_log`.

After the answer, code adds the source line ([chapter 8](08-rag.md)). In one test run for this guide the model answered "Is breakfast available?" from the database (`get_extras`), and no source line appeared, because no document was used. In another run it also searched the PDF, and the reply ended with "Source: Breakfast". Both are correct.

## 5.6 The reservation workflow

This part is **not** a free agent. It is a fixed state machine. The model may read the guest's words and phrase questions. Code decides every arrow.

```mermaid
flowchart TD
    IN([from execute_plan]) --> CT["classify_task<br/>model: which task?"]
    IN -->|"guest answers our question"| ED
    CT --> ED["extract_details<br/>model: read the details"]
    ED --> CM{"check_missing<br/>code"}
    CM -->|"something missing"| AD["ask_for_details"] --> OUT([back to execute_plan])
    CM -->|"existing booking"| VI["verify_identity<br/>reference + phone"]
    CM -->|"new booking"| CQ
    VI -->|"ok"| CQ["check_and_quote<br/>availability and price"]
    CQ -->|"not available"| OUT
    CQ -->|"available"| PR["propose<br/>pending action + read-back"]
    PR --> OUT2([execute_plan, responder, output_guard])
    OUT2 --> CG[["confirm_gate<br/>interrupt"]]
    CG -->|"yes"| EX["execute<br/>THE ONLY WRITE"]
    CG -->|"no"| RS["result"]
    CG -->|"change"| ED
    CG -->|"unclear"| RA["reask"] --> OUT2
    CG -->|"expired"| CQ
    EX --> RS
    RS --> OUT
```

If something goes wrong in most of these steps, the workflow can also go to `handoff`.

| Node | Who decides | What happens |
|---|---|---|
| `classify_task` | model, fixed choices | book, change, cancel, extend, add_extras, lookup or none |
| `extract_details` | model reads, code checks | Dates, room type, guests, extras, name, phone, reference |
| `check_missing` | code | For a booking: dates, room type, adults, name, phone |
| `ask_for_details` | code builds the question, model may phrase it | One question for everything that is missing |
| `verify_identity` | code | Reference and phone must match. Three failures lead to a hand-off |
| `check_and_quote` | code | Availability, price, extras. If full: other rooms and dates |
| `propose` | code | Stores the pending action and builds the read-back |
| `confirm_gate` | code first, model if unclear | Pauses, then reads the answer |
| `reask` | code | Asks again after an unclear answer |
| `execute` | code | Calls the write tool with the stored values |
| `result` | code | Builds the confirmation. In English no model is used |

**Dates are code.** The model only copies the words "this weekend". Python turns them into dates:

From `hotelflow/agents/dates.py`, lines 45 to 60:

```python
def weekend(today: date, *, next_: bool = False) -> tuple[date, date]:
    """(check-in, check-out) for "this weekend" / "next weekend"."""
    wd = today.weekday()  # Monday 0 … Sunday 6
    if wd == 5:  # Saturday
        start, end = today, today + timedelta(days=1)
    elif wd == 6:  # Sunday
        start, end = today, today + timedelta(days=1)
    else:
        start = today + timedelta(days=4 - wd)  # Friday of this week (today if Friday)
        end = start + timedelta(days=2)
    if next_:
        friday = today + timedelta(days=(4 - wd) % 7 or 7)
        if wd < 4:
            friday += timedelta(days=7)
        start, end = friday, friday + timedelta(days=2)
    return start, end
```

- `today` is the hotel's local date, not the server's.
- `weekday()` counts from Monday = 0. Friday is 4.
- From Monday to Friday, "this weekend" is Friday to Sunday of this week: two nights.
- On Saturday it is Saturday to Sunday, and on Sunday it is Sunday to Monday.
- On Tuesday 29 December 2026 the result is Friday 1 January to Sunday 3 January 2027.

**The pending action.** `propose` calls `propose_booking`. The result is stored in the state:

| Part | In the real run |
|---|---|
| `action` | `create_booking` |
| `args` | dates, "Asha Rao", phone, Deluxe, 2 adults, breakfast |
| `quote` | room ₹7,000, extras ₹1,800, total ₹8,800 |
| `idempotency_key` | a random unique ID, created once |
| `expires_at` | 10 minutes later |
| `read_back` | the exact text the guest sees |

## 5.7 How the graph pauses and continues

This is the heart of the project. Three LangGraph features work together: `interrupt()`, the checkpointer and `Command(resume=...)`.

### Step 1: `interrupt()` pauses

From `hotelflow/agents/reservation.py`, lines 1126 to 1138:

<!-- fmt: off -->
```python
pending = state.get("pending_action") or {}
answer = interrupt(
    {"read_back": pending.get("read_back"), "expires_at": pending.get("expires_at")}
)
deps = runtime.context
text = str(answer)
# A new turn starts here (load_context does not run on resume): one reservation task.
update: dict[str, Any] = {
    "messages": [{"role": "user", "content": text}],
    "plan": [{"id": "t1", "agent": "reservation", "goal": text}],
    "current_task": 0,
    "task_results": {"t1": {"agent": "reservation", "status": "running", "goal": text}},
}
```
<!-- fmt: on -->

- `pending` reads the pending action from the state. Reading has no effect on the outside world.
- `interrupt({...})` stops the graph **here**. The value inside is a note for the program that runs the graph.
- On the first run, `interrupt()` does not return. Inside LangGraph it raises a special exception. LangGraph catches it, saves the pause and ends the run normally.
- When the guest answers, the node starts **again from its first line**. This time `interrupt()` returns the guest's text, and `answer` is "yes".
- `update` then starts a new turn with one reservation task.

**Why the order matters.** Because the node runs twice, everything before `interrupt()` also runs twice. If a booking were saved before that line, it would be saved twice. So nothing before `interrupt()` may have a side effect. A **side effect** is a change outside the function, such as a database write or a model call.

### Step 2: the checkpointer saves

After each step LangGraph saves a checkpoint. Four tables hold the data (created in `hotelflow/db/migrations/versions/0004_sessions_idempotency.py`):

| Table | Holds |
|---|---|
| `checkpoints` | One row per step: ID, parent ID, simple values, step number |
| `checkpoint_blobs` | The larger state values, one version per change |
| `checkpoint_writes` | What each node wrote, including `__interrupt__` and `__resume__` |
| `checkpoint_migrations` | The library's own version number |

These tables were checked after a test run of the example (28 December). The pause is a row in `checkpoint_writes` with the channel `__interrupt__`, and it contains the read-back. After the guest's "yes" there is a second row, `__resume__`, with the value "yes". The all-in-one booking created 27 checkpoints for its two turns, about 33 KB. Five of them belong to the small concierge graph, which saves under its own name inside the same thread.

### Step 3: the same thread, then resume

From `hotelflow/agents/session.py`, lines 277 to 290:

<!-- fmt: off -->
```python
graph = build_guest_graph(checkpointer=PostgresSaver(conn))
config: dict[str, Any] = {"configurable": {"thread_id": str(conv_id)}}
paused = bool(graph.get_state(config).interrupts)
payload: Any = (
    Command(resume=text)
    if paused
    else {"messages": [{"role": "user", "content": text}]}
)
path: list[str] = []
scope = tracing.TraceScope(hotel_id, conv_id)
with tracing.trace_turn("guest.turn", scope, input={"message": text}) as root:
    for chunk in graph.stream(payload, config, context=deps, stream_mode="updates"):
        path += [k for k in chunk if not k.startswith("__")]
    snapshot = graph.get_state(config)
```
<!-- fmt: on -->

- `build_guest_graph(checkpointer=PostgresSaver(conn))`: the graph is built for this message and saves through this database connection.
- `thread_id` is the conversation ID. It is the key to the saved state. Same ID, same history.
- `graph.get_state(config).interrupts` asks PostgreSQL: is this conversation paused?
- If it is paused, the input is `Command(resume=text)`. That means: continue at the interrupt, and give it this text.
- If it is not paused, the input is a new user message, and the graph starts at `START`.
- `context=deps` passes the hotel and helpers for this turn only.
- `stream_mode="updates"` returns each node's changes as they happen. The code collects the node names in `path`. Tests and traces use that list.
- `snapshot` is the state after the run. If it has interrupts, the graph is now waiting at the gate.

The Python process holds nothing in between. The guest may answer in ten seconds or in nine minutes, and any API process can continue.

```mermaid
sequenceDiagram
    actor G as Guest
    participant S as session.py
    participant L as LangGraph
    participant D as PostgreSQL
    G->>S: "2 adults. Asha Rao, 98765 43210"
    S->>D: is this thread paused? No
    S->>L: stream(new message)
    L->>D: a checkpoint after each step
    L->>L: propose, responder, output_guard
    L->>L: confirm_gate calls interrupt()
    L->>D: save __interrupt__ with the read-back
    L-->>S: run ends
    S-->>G: read-back, "Shall I go ahead?"
    Note over G,D: Nothing runs now. The state is only in PostgreSQL.
    G->>S: "yes"
    S->>D: is this thread paused? Yes
    S->>L: stream(Command(resume="yes"))
    L->>D: load the state
    L->>L: confirm_gate runs again, interrupt() returns "yes"
    L->>D: execute: INSERT booking
    L-->>S: result
    S-->>G: "Your booking is confirmed. Reference: HF-…"
```

### Step 4: understanding the answer

`confirm_gate` reads the answer in a fixed order:

1. Run the input guard. A refused message counts as unclear. A wish for a person leads to a hand-off.
2. Code rules look for a plain yes or no in English and some Hindi words, such as "haan" and "ji". This needs no model call.
3. Only if the rules cannot tell, the model chooses: yes, no, change, other or unclear.
4. If the answer is yes, check the expiry time.

| Decision | What happens |
|---|---|
| **yes** | `execute` writes |
| **yes, but expired** | Availability and price are checked again, and the guest gets a new read-back |
| **no** | The pending action is deleted, nothing is saved |
| **change** | Back to `extract_details` with the new wish. Nothing is saved |
| **other** ("What time is check-in?") | The coordinator answers the question. The pending action stays, and the reply ends with a reminder |
| **unclear** | Ask again. After two unclear answers in a row: hand-off |

### Step 5: the one node that writes

From `hotelflow/agents/reservation.py`, lines 1225 to 1235:

```python
deps = runtime.context
pending = state.get("pending_action") or {}
action = str(pending["action"])
result, log = call_tool(
    state,
    deps,
    action,
    dict(pending["args"]),
    idempotency_key=pending["idempotency_key"],
    expires_at=datetime.fromisoformat(str(pending["expires_at"])),
)
```

- `pending["action"]` is the tool name, for example `create_booking`.
- `pending["args"]` are the stored values. The model is not asked again, so nothing can change between the read-back and the write.
- `idempotency_key` makes a repeat harmless: the database returns the first booking.
- `expires_at` is checked again inside the write tool.

## 5.8 What happens if…

| Situation | Answer |
|---|---|
| **The guest refreshes the page** | The chat history is in the browser's local storage, and the conversation ID with it. The state is in PostgreSQL. The next message continues the same thread, also at the confirm gate |
| **The server restarts while the guest thinks** | Nothing is lost. This was tested for the guide: one Python process made the read-back and ended, and a new process received "yes" and saved the booking |
| **The guest answers after 11 minutes** | The pending action has expired. The workflow checks price and availability again and shows a new read-back |
| **The guest answers after 30 minutes or more** | The conversation has ended. The message starts a new conversation that is linked to the old one (`previous_conversation_id`). The old pending action is never executed |
| **The guest sends "yes" twice quickly** | A database lock per conversation makes the second wait. When its turn comes, the graph is no longer paused. No second booking. The same key would also return the first booking |
| **The browser sends the same message twice** | The same `client_message_id` returns the stored reply. The graph does not run |
| **A second message arrives while the first is running** | It waits up to 30 seconds, then gets "I'm still working on your previous message. Please wait a moment." |
| **Someone takes the last room before the "yes"** | The write tool refuses, and the guest gets other rooms and dates. This really happened in a test run for this guide, because two test guests wanted the same last room |
| **The model fails during the confirmation** | A plain "yes" needs no model. After the write, the English confirmation is fixed text |
| **The process dies in the middle of a turn** | The lock disappears with the connection. No booking is half saved, because the write is one transaction. The guest can press Retry. There is **no** automated test that kills the process during a turn, so I say this from the design and not from a test |

The lock is a **PostgreSQL advisory lock**: a lock on a name that the program chooses, here `conversation:<id>`. See `conversation_connection` in `hotelflow/agents/session.py`.

**What cleans up old conversations?** A job looks for chats without a message for 30 minutes, ends them and writes the summary. It runs every 60 seconds on a laptop and every 15 minutes on Azure.

## 5.9 The manager agent and the summary

**Manager agent** (`hotelflow/agents/manager.py`). Also ReAct, with up to four tool rounds and six read-only tools: `occupancy`, `bookings`, `revenue`, `open_alerts`, `conversation_outcomes` and `extras_sales`.

- It is a **separate graph**. The guest graph cannot reach manager tools, because they are simply not in it.
- It has no checkpointer. The page sends the last 20 messages with each question, because there is no pause to survive.
- It cannot change anything. "Set the Deluxe price to ₹5,000" is refused with a pointer to the right page.
- Code checks the answer: every ₹ amount and booking reference must appear in a tool result or in the manager's question. If not, the model gets one more try, and then the manager sees a plain list built by code.

**Conversation summary** (`hotelflow/agents/summary.py`). This is not a graph. It writes four lines: request, actions, outcome and open items. The outcome comes from the log of tool calls and never from the model. So a summary cannot say "booked" if no booking was made.

## 5.10 Why each agent uses its pattern

| Part | Pattern | Why | What I rejected |
|---|---|---|---|
| Coordinator | Plan-and-execute | One message can hold several ordered requests with conditions | A one-intent router: it drops the second request |
| Concierge | ReAct | Questions vary. The right tool depends on the question. All tools only read, so a wrong choice is harmless | A fixed pipeline: it would search the PDF even for a price that is in the database |
| Reservation | Fixed workflow | The steps are always the same, and a mistake costs money | ReAct with write tools: the model could skip the read-back or change a value |
| Manager | ReAct, read-only | Free questions about numbers | One agent for guests and managers: a guest could reach manager tools |

**Why LangGraph and not plain Python?** The pause. I could write the steps as functions, but then I would have to build the saving, loading and resuming myself. LangGraph also gives reducers, clear nodes for tracing, and a graph that can be tested node by node.

**Why PostgreSQL for the checkpoints and not memory?** `MemorySaver` keeps state in the process and loses it at every restart. `docs/decisions.md` (14 Dec, "Sessions") records this choice. The checkpoint tables also get the same row-level security as other data, through the conversation they belong to.

**Why are the booking nodes inside the guest graph and not in their own subgraph?** The comment in `add_workflow` gives the reason: the state changes then go through the reducers only once, and `interrupt()` pauses the whole conversation.

**Why is `confirm_gate` the last step of a turn?** In the first version the pause ended the turn inside the workflow, and the concierge's answer from the same message was lost. Now the read-back goes through the responder and the output guard first, together with the other answers (`docs/decisions.md`, 15 Dec).

**An honest note.** `SPEC.md` §5.1 says the evaluation also compares this design with a single agent that has all tools. I found no such runner in `evals/` and no such result in `docs/`. So I do not claim a measured comparison. The reasons above are design reasons.

## 5.11 The running example as a real trace

These are the node paths from the test runs for this guide, in order.

**Turn 1:** "Is breakfast available? If yes, book me a Deluxe for this weekend"

```text
load_context → input_guard → coordinator → execute_plan
→ concierge → execute_plan                       (t1 answered, condition is true)
→ classify_task → extract_details → check_missing → ask_for_details → execute_plan
→ responder → output_guard → END                 (8 model calls)
```

**Turn 2:** "2 adults. Asha Rao, 98765 43210"

```text
load_context → input_guard → coordinator → execute_plan
→ extract_details → check_missing → check_and_quote → propose → execute_plan
→ responder → output_guard → confirm_gate        (PAUSE, 3 model calls)
```

`classify_task` is skipped here. The draft already says that we are booking and waiting for details, so `route_start` goes straight to `extract_details`.

**Turn 3:** "yes"

```text
confirm_gate → execute → result → execute_plan → responder → output_guard → END
                                                 (0 model calls)
```

The number of model calls changes a little between runs, for example when the concierge uses one more tool.

## 5.12 If the examiner asks "show me"

1. Open `hotelflow/agents/guest_graph.py` at `build_guest_graph`: the whole flow in one function.
2. Open `hotelflow/agents/reservation.py` at `confirm_gate`: the interrupt, and the comment above it.
3. Open `hotelflow/agents/session.py` at `handle_message`: `thread_id`, `get_state` and `Command(resume=...)`.
4. Run the notebook `notebooks/05_reservation.ipynb`.

## Remember this

- `interrupt()` pauses. The checkpointer saves. `thread_id` finds. `Command(resume=...)` continues.
- The node with the interrupt runs again from the top, so nothing before the interrupt may write.
- Questions: ReAct. Bookings: fixed workflow. Several wishes in one message: plan-and-execute.
- The model never chooses the next step of a booking and never writes.

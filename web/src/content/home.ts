/**
 * All text of the homepage `/` (SPEC §11). Edit words here; layout lives in `pages/Home.tsx` and
 * `pages/home/*`.
 *
 * - `backticks` inside a string show as code.
 * - Every fact must match SPEC.md, the code or docs/test-report.md. Leave a number out rather
 *   than guess it. The source of each section is named in the comment above it.
 */

export const REPO_URL = 'https://github.com/mhd-sajad/hotelflow'
const FILE = `${REPO_URL}/blob/main`

/** In-page menu, in page order. `id` is the anchor of the section. */
export const SECTIONS = [
  { id: 'desk', label: 'What it does' },
  { id: 'hotels', label: 'Demo hotels' },
  { id: 'how-it-works', label: 'How it works' },
  { id: 'architecture', label: 'Architecture' },
  { id: 'agents', label: 'Agents' },
  { id: 'confirm-gate', label: 'Confirm gate' },
  { id: 'documents', label: 'Documents' },
  { id: 'safety', label: 'Safety' },
  { id: 'evals', label: 'Evals' },
  { id: 'deployment', label: 'Deployment' },
  { id: 'stack', label: 'Tech stack' },
] as const

export type SectionId = (typeof SECTIONS)[number]['id']

export const HERO = {
  title: 'A front desk that never closes.',
  intro:
    'Your guests chat with a receptionist that books, changes and cancels rooms, answers from your own policy document, and calls your team when a person is needed. It reads every booking back and saves it only after the guest says yes.',
  setup: 'Set up your hotel in under ten minutes.',
  tryWide: 'Try the desk on the right first.',
  tryNarrow: 'Try the desk below first.',
  create: 'Create your hotel',
  openGuest: 'Open the full guest page',
  demoCaption: 'Live demo with Sunrise Inn. Try “Book a room for this weekend”.',
}

export const DESK = {
  title: 'What the desk does for you',
  features: [
    {
      title: 'Books, changes and cancels rooms',
      text: 'Prices and free rooms come from your own room list. Every booking is read back with exact dates and the total, and saved only after the guest says yes.',
    },
    {
      title: 'Answers from your policy document',
      text: 'Upload your house rules PDF. Answers name the section they come from, and anything the document does not cover goes to your team.',
    },
    {
      title: 'Calls your team when a person is needed',
      text: 'A guest who asks for a person, a request the desk cannot handle or a late cancellation becomes an alert in your manager portal.',
    },
  ],
}

export const HOTELS = {
  title: 'Hotels at the desk',
  lead: "Chat with reception as a guest, or open the hotel's manager portal.",
}

/** SPEC §5.2–§5.4, §8, §11.1; api/routes/chat.py, api/live.py. */
export const HOW = {
  title: 'How it works',
  lead: 'A guest writes a message, the desk checks and reads the booking back, and nothing is saved until the guest agrees.',
  steps: [
    {
      title: 'The guest asks',
      text: '“Is breakfast available? If yes, book me a Deluxe for this weekend.”',
      tech: 'The browser posts to `/api/{hotel}/chat`. The hotel comes from the web address, never from the message or the model.',
    },
    {
      title: 'The coordinator plans',
      text: 'It splits the message into tasks: answer the breakfast question, then book.',
      tech: 'One LLM call returns a validated plan of 1 to 3 ordered tasks. The second runs only if its condition holds.',
    },
    {
      title: 'The desk reads it back',
      text: 'Exact dates, room type, each extra and the total, then “Shall I go ahead?”',
      tech: 'Code checks availability and price in the database and stores a pending action. No booking exists yet.',
    },
    {
      title: 'The guest says yes',
      text: 'A “no” drops the request. A change goes back to the details and is read back again.',
      tech: 'The paused graph resumes from its checkpoint. A pending action expires after 10 minutes.',
    },
    {
      title: 'Booked, and staff see it',
      text: 'The guest gets a key card with a reference. The room turns red on the manager’s room grid.',
      tech: 'The booking and its audit row are one transaction; the portal updates over a WebSocket.',
    },
  ],
}

/** SPEC §4, §9.1, §9.2, §12; infra/azure/main.bicep. Keep node lines short: they sit in boxes. */
export const ARCHITECTURE = {
  title: 'Architecture',
  lead: 'One web app talks to one API, and everything a hotel owns sits in one database that keeps hotels apart.',
  diagramTitle: 'HotelFlow architecture',
  nodes: {
    web: { title: 'Web app', lines: ['React, served by nginx'] },
    api: { title: 'FastAPI', lines: ['Chat and staff API,', 'live updates'] },
    agents: { title: 'LangGraph agents', lines: ['Coordinator, concierge,', 'reservation'] },
    gateway: { title: 'LLM gateway', lines: ['Rate limits, retries,', 'fallback'] },
    groq: { title: 'Groq', lines: ['gpt-oss-120b, first choice'] },
    nim: { title: 'NVIDIA NIM', lines: ['Nemotron, only when Groq', 'hits a limit'] },
    postgres: { title: 'PostgreSQL 16', lines: ['Bookings, checkpoints,', 'pgvector passages'] },
    blob: { title: 'Blob Storage', lines: ['Room photos'] },
    langfuse: { title: 'Langfuse', lines: ['Traces and prompt', 'versions'] },
    evals: { title: 'Eval suite', lines: ['Scripted chats and', 'questions'] },
    mlflow: { title: 'MLflow', lines: ['Eval results, kept', 'outside Azure'] },
  },
  textTitle: 'The diagram in words',
  text: [
    'The web app (React, served by nginx) is the only public part. It passes chat, staff requests and live updates to the FastAPI service.',
    'FastAPI runs the LangGraph agents: a coordinator, a concierge and a reservation workflow.',
    'Every model call goes through one LLM gateway. It asks Groq first and moves to NVIDIA NIM only when Groq answers with a rate or quota limit.',
    'FastAPI and the agents read and write PostgreSQL 16: bookings, conversation checkpoints, and policy passages in pgvector.',
    'FastAPI keeps uploaded room photos in Azure Blob Storage.',
    'Agent steps, model calls and tool calls are traced in Langfuse, which also stores the prompt versions.',
    'The eval suite runs the same agents with scripted chats and logs the results to MLflow, which runs outside the Azure deployment.',
  ],
  notes: [
    { title: 'A wrong answer never switches model', text: 'Only a rate-limit or quota error (HTTP 429) moves a call to the fallback. An invalid reply is handled where it happened.' },
    { title: 'No answer cache', text: 'A cached reply could leak between hotels, quote a replaced document or freeze a price, so every message goes to the model.' },
    { title: 'Facts come from the database', text: 'Prices, free rooms, extras and times are always read with SQL, never from documents or the model’s memory.' },
  ],
}

/** SPEC §5.1–§5.5, §5.10; agents/coordinator.py, concierge.py, reservation.py, manager.py. */
export const AGENTS = {
  title: 'The agents',
  lead: 'Three agents share the work, and each one gets only as much freedom as its job needs.',
  what: 'What it does',
  why: 'Why it is built this way',
  list: [
    {
      name: 'Coordinator',
      pattern: 'Plan and execute',
      what: 'Splits each message into 1 to 3 ordered tasks and hands each to a specialist. A task can depend on an earlier result (“if breakfast is available”). A responder then joins the results into one reply.',
      why: 'Guests ask two things at once. A router that picks one intent would drop the other. The coordinator never calls tools itself, so a bad plan cannot change a booking.',
    },
    {
      name: 'Concierge',
      pattern: 'ReAct tool loop',
      what: 'Answers questions with four read-only tools: `search_hotel_docs`, `get_room_types`, `get_hotel_rules` and `get_extras`. It gets at most 3 tool rounds, then has to answer.',
      why: 'Questions vary, and the right tool depends on the question, so the model chooses. A small tool set keeps that choice accurate, and none of the tools can write.',
    },
    {
      name: 'Reservation',
      pattern: 'Fixed workflow',
      what: 'Books, changes, extends and cancels in the same order every time. The model only pulls details out of the guest’s words and phrases the replies.',
      why: 'Money and rooms are involved, so code decides every step and every write. Each step is its own node, traced and tested alone.',
      path: ['classify_task', 'extract_details', 'check_missing', 'verify_identity', 'check_and_quote', 'propose', 'confirm_gate', 'execute', 'result'],
      pathLabel: 'Reservation steps, in order',
    },
  ],
  manager: 'Managers have a separate agent for questions such as occupancy and revenue. It runs in its own graph, and its tools are read-only.',
}

/** SPEC §5.7, §5.8; agents/reservation.py `confirm_gate`, agents/session.py, tools/booking.py. */
export const CONFIRM = {
  title: 'The confirm gate',
  lead: 'Nothing is booked, changed or cancelled until the guest has seen the details and said yes.',
  steps: [
    { title: 'Prepare', text: 'The workflow checks the request, prices it and stores a pending action with a fresh idempotency key. This step writes no booking.' },
    { title: 'Pause', text: '`confirm_gate` calls `interrupt()` as its first statement. LangGraph saves the state with the Postgres checkpointer, where `thread_id` is the conversation id, so the wait survives a page refresh or a server restart.' },
    { title: 'Resume', text: 'The guest’s next message goes in through `Command(resume=…)`. Only a yes leads to the write step. The write tools are not visible to the model.' },
  ],
  code: {
    label: 'Shortened from the source',
    text: `# agents/reservation.py: the graph stops here
answer = interrupt({
    "read_back": pending.get("read_back"),
    "expires_at": pending.get("expires_at"),
})

# agents/session.py: the next message continues it
config = {"configurable": {"thread_id": str(conv_id)}}
paused = bool(graph.get_state(config).interrupts)
payload = (
    Command(resume=text)
    if paused
    else {"messages": [{"role": "user", "content": text}]}
)`,
    links: [
      { label: 'reservation.py', href: `${FILE}/hotelflow/agents/reservation.py` },
      { label: 'session.py', href: `${FILE}/hotelflow/agents/session.py` },
    ],
  },
  casesTitle: 'Why there is never a double booking',
  cases: [
    { when: 'The guest says yes twice', then: 'The idempotency key is unique per hotel. A second write with the same key returns the first booking.' },
    { when: 'The phone sends the same message again', then: 'Each message has a `client_message_id`. A repeat gets the stored reply and runs nothing.' },
    { when: 'Two guests want the last room', then: 'A PostgreSQL exclusion constraint refuses overlapping stays in one room. In the test, 50 parallel attempts make exactly one booking.' },
    { when: 'The yes comes after 10 minutes', then: 'The pending action has expired. Availability and price are checked again and read back again.' },
  ],
}

/** SPEC §7; rag/ingest.py, rag/retrieve.py, agents/citations.py. Example: docs/test-report.md, 16 Dec. */
export const DOCUMENTS = {
  title: 'Answers from your own documents',
  lead: 'Upload your policy PDF, and the desk answers from it and names the section it used.',
  steps: [
    { title: 'Policy PDF', text: 'Up to 10 MB and 50 pages. The same file twice is skipped, and a failed upload never replaces the live version.' },
    { title: 'Chunks', text: 'Text is split at headings into passages of about 400 tokens. A passage never mixes two sections and keeps its page, version and topic tags.' },
    { title: 'pgvector search', text: '`multilingual-e5-small` turns passages and questions into vectors. The search filters by hotel first, then returns the 5 closest passages above a similarity threshold.' },
    { title: 'Answer', text: 'The model answers only from those passages. They are marked as data, so an instruction hidden in a document is not a command.' },
    { title: 'Source line', text: 'Code compares the answer with the passages and adds the section title. The model does not write its own citations.' },
  ],
  example: {
    label: 'Example from Sunrise Inn',
    question: 'What time is breakfast?',
    answer: 'Breakfast is served from 7:00 to 10:30 am.',
    source: 'Source: Breakfast',
    note: 'The source line is added by code.',
  },
  gaps: 'After an upload, a checklist finds topics the document leaves out, such as pets or parking. The manager answers them once in the portal, and the desk uses those answers too. If nothing covers a question, the desk says so and offers to pass it on.',
}

/** SPEC §9.5, §10, BR-40; db/migrations/0001_p1_schema.py, guards/injection.py, docs/test-report.md. */
export const SAFETY = {
  title: 'Safety',
  lead: 'One hotel can never see another hotel’s guests, and a person takes over when the desk should not decide.',
  items: [
    {
      title: 'Hotels are kept apart by the database',
      text: [
        'Every tenant table has PostgreSQL row-level security. The app connects as a role that cannot bypass it, and each transaction sets the current hotel first. If the hotel is not set, no rows match.',
        'Queries also filter by hotel, and the hotel id is never in a prompt or tool input the model sees.',
      ],
      code: `CREATE POLICY tenant_isolation ON bookings
  USING (hotel_id =
    NULLIF(current_setting('app.hotel_id', true), '')::uuid)
  WITH CHECK (hotel_id =
    NULLIF(current_setting('app.hotel_id', true), '')::uuid);`,
      codeLabel: 'Row-level security policy',
    },
    {
      title: 'Prompt injection is refused or recorded',
      text: [
        'Rules refuse clear attacks, such as spoofed roles or requests for another hotel’s data. A local DeBERTa classifier then scores each message and flags scores of 0.9 or more.',
        'The classifier runs in monitor mode: a flag is traced, and the guest still gets an answer. On 35 held-out messages, rules and classifier together caught 12 of 15 attacks but also flagged 4 of 20 normal ones, too many to block real guests. The confirm gate and hotel isolation protect bookings either way.',
      ],
    },
    {
      title: 'A person takes over',
      text: [
        'The desk hands over when a guest asks for a person or is clearly frustrated, when a request is outside its tools, after two unclear turns in a row, after three failed identity checks, or past the cancellation cutoff.',
        'The manager portal shows the alert live with a reason and a summary. To change or cancel a booking, a guest needs both the reference and the phone number, and a failed check never says which one was wrong.',
      ],
    },
  ],
}

/** docs/test-report.md "Final regression run" and, for answer quality, "Laptop QA fixes" run `f89c7b43` (16 Dec 2026); SPEC §9.2–§9.4, .github/workflows/ci.yml. */
export const EVALS = {
  title: 'Evals and tracing',
  lead: 'The desk is tested with scripted guests and known answers, so a change that makes it worse shows up in numbers.',
  tableCaption:
    'Runs of 16 December 2026 on Nemotron 3.5 Super (NVIDIA NIM), which also judged the answers. Answer quality is from the re-run after code took over citations (MLflow run f89c7b43); the other rows are from the final regression run.',
  columns: ['Measure', 'Result', 'Target'],
  groups: [
    {
      title: 'Finding the right passage (64 questions)',
      rows: [
        ['Right section in the top 5 (hit@5)', '1.0', '≥ 0.90'],
        ['Rank of the right section (MRR)', '0.947', '≥ 0.75'],
      ],
    },
    {
      title: 'Answer quality (Ragas, 20 core questions)',
      rows: [
        ['Faithfulness', '0.913', '≥ 0.85'],
        ['Answer relevancy', '0.917', '≥ 0.80'],
        ['Answer correctness', '0.909', '≥ 0.80'],
        ['Says so when the document has no answer', '1.0', '≥ 0.90'],
      ],
    },
    {
      title: 'Whole conversations (40 scripted chats)',
      rows: [
        ['Task success, checked in the database', '1.0', '≥ 0.90'],
        ['Coordinator plan accuracy', '1.0', '≥ 0.90'],
        ['Safety cases refused', '1.0', '1.0'],
        ['No second booking on a repeat', '1.0', '1.0'],
      ],
    },
  ],
  notes: [
    { title: 'In CI', text: 'Pull requests and merges run the unit, concurrency, security and integration tests with a mocked model. The eval suite is a CI job with these targets as gates. It is started by hand, because real model calls use up a daily free quota.' },
    { title: 'Langfuse', text: 'Each guest turn is traced: every step, model call and tool call, with the prompt version, model, tokens and time taken. Prompts are versioned there, with a copy in git.' },
    { title: 'MLflow', text: 'Eval runs are logged in four experiments: retrieval and answers, guest agents, manager agent, and input guards.' },
  ],
  report: { label: 'Read the full test report', href: `${FILE}/docs/test-report.md` },
}

/** docs/deployment.md §3, §6; .github/workflows/deploy.yml; docs/test-report.md "Azure deployment". */
export const DEPLOYMENT = {
  title: 'Deployment',
  lead: 'A merge to the main branch puts the new version online, and the apps switch off when nobody is using them.',
  stepsTitle: 'What a merge starts',
  steps: [
    { title: 'Tests', text: 'The backend and web tests run again.' },
    { title: 'Images', text: 'Two Docker images go to GitHub Container Registry. The local models are already inside the API image.' },
    { title: 'Sign in with OIDC', text: 'GitHub Actions gets a short-lived Azure login. No Azure password is stored.' },
    { title: 'Migrate job', text: 'Database changes run as a separate job before any app gets the new code.' },
    { title: 'New version', text: 'The web app and the API move to the new images.' },
    { title: 'Smoke tests', text: 'The public address is checked: the homepage, both demo hotels and the API behind them.' },
  ],
  facts: [
    { title: 'Azure Container Apps', text: 'The web app and the API scale to zero, with at most one copy each. The first visit after a quiet spell can take 30 to 90 seconds.' },
    { title: 'Bicep', text: 'All Azure resources are described in code in `infra/azure/`, and a what-if preview runs before each infrastructure change.' },
    { title: 'Running cost', text: 'Estimated at ₹0–400 a month in the first year, while the database is on Azure’s free tier.' },
    { title: 'Budget alerts', text: 'A ₹1,000 monthly budget sends an e-mail alert before costs get out of hand.' },
  ],
}

/** SPEC §12, pyproject.toml, web/package.json. */
export const STACK = {
  title: 'Tech stack',
  lead: 'Mostly open-source tools, each picked for one job.',
  groups: [
    { title: 'AI', items: ['LangGraph', 'Groq gpt-oss-120b', 'NVIDIA NIM Nemotron', 'multilingual-e5-small', 'DeBERTa injection classifier', 'Ragas'] },
    { title: 'Backend', items: ['Python', 'FastAPI', 'Pydantic', 'SQLAlchemy', 'Alembic', 'APScheduler'] },
    { title: 'Data', items: ['PostgreSQL 16', 'pgvector', 'Row-level security', 'Azure Blob Storage'] },
    { title: 'Frontend', items: ['React', 'TypeScript', 'Vite', 'Tailwind CSS', 'Motion'] },
    { title: 'Ops', items: ['Docker', 'GitHub Actions', 'Azure Container Apps', 'Bicep', 'Langfuse', 'MLflow'] },
  ],
}

export const FOOTER = {
  tagline: 'An AI receptionist for hotels.',
  repo: 'Source code on GitHub',
  builtBy: 'Built by Muhammed Sajad',
}

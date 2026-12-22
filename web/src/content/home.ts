/**
 * All text of the homepage `/` (SPEC §11). Edit words here; layout lives in `pages/Home.tsx` and
 * `pages/home/*`.
 *
 * - `backticks` inside a string show as code.
 * - Every fact must match SPEC.md, the code or docs/test-report.md. Leave a number out rather
 *   than guess it. The source of each section is named in the comment above it.
 */

export const REPO_URL = 'https://github.com/mhd-sajad/hotelflow'
/** The repo's `docs/` folder (spec decisions, test report, deployment, runbook). */
export const DOCS_URL = `${REPO_URL}/tree/main/docs`

/** In-page menu, in page order. `id` is the anchor of the section. */
export const SECTIONS = [
  { id: 'desk', label: 'What it does' },
  { id: 'hotels', label: 'Demo hotels' },
  { id: 'how-it-works', label: 'How it works' },
  { id: 'architecture', label: 'Architecture' },
  { id: 'agents', label: 'Agents' },
  { id: 'documents', label: 'Documents' },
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
  docs: 'Read the docs',
  builtBy: 'Built by Muhammed Sajad',
}

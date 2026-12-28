# 1. The big picture

[Guide index](00-index.md) · Next: [2. Architecture overview](02-architecture.md)

**What and why, in three sentences.** HotelFlow AI gives every hotel its own AI receptionist that guests can chat with. The assistant answers questions from the hotel's own documents and live data, and it can book, change, extend and cancel stays. Many hotels share one system, and no hotel can see another hotel's data.

Main sources for this chapter: `SPEC.md` (§1 and §2), `README.md`, `web/src/content/home.ts`.

---

## 1.1 The problem

A hotel's front desk answers the same questions all day: "Is breakfast included?", "Can I check out late?", "Do you have a room this weekend?". Small hotels often have one person at the desk, or nobody at night. A guest who gets no answer books somewhere else.

A simple chatbot does not solve this, for two reasons:

- **It can make things up.** A plain language model does not know this hotel's prices, rooms or rules. It may still answer, and sound sure.
- **It can do damage.** If a model is allowed to write bookings on its own, one misunderstanding creates a wrong booking.

HotelFlow is built around those two problems. Facts come from the database or from the hotel's own PDF. Nothing is saved until the guest says "yes" to an exact summary.

> **LLM** (large language model): the kind of AI model that reads and writes text, like the models behind ChatGPT. HotelFlow uses open models that run at Groq and NVIDIA.
>
> **Agent**: an LLM combined with instructions and tools, so it can do a job and not only chat.

## 1.2 Who uses it

| User | Page | Login | What they can do |
|---|---|---|---|
| Visitor | `/` | none | Read about the system, open a listed hotel, sign up a new hotel |
| **Guest** | `/sunrise-inn` (each hotel has its own address) | none | Chat: ask questions, book, change, extend, cancel, ask for a person |
| **Manager** | `/sunrise-inn/manager` | email + password | Room grid, bookings, conversations with summaries, alerts, prices and rooms, PDF upload, settings, and a manager assistant that answers questions about the hotel's numbers |
| **Housekeeping** | `/sunrise-inn/housekeeping` | email + password | A read-only view of tonight's rooms, arrivals and departures. No prices, no guest names, no phone numbers |

A guest has no account. When a guest wants to change or cancel a booking, they must give the booking reference **and** the phone number used for it (rule BR-21).

Rule numbers like BR-21 come from `SPEC.md`. `BR` means business rule, `SEC` means security rule and `AC` means acceptance check.

## 1.3 What it does

1. **Answers questions with a source.** The hotel uploads its policy PDF. The assistant finds the right part and answers from it, and code adds a line such as "Source: Breakfast".
2. **Books, changes, extends and cancels stays by chat.** It reads back the exact dates, extras and total, and waits for a clear "yes".
3. **Understands two requests in one message.** "Is breakfast available? If yes, book me a Deluxe for this weekend" becomes two ordered tasks.
4. **Hands off to a person.** If the guest is upset, asks for a human, or asks for something no agent can do, an alert appears live in the manager portal.
5. **Gives managers an overview.** Every finished chat gets a short summary. The room grid turns red live when a chat booking is saved.
6. **Lets a new hotel join by itself.** Signup creates the hotel, its rooms and its chat page. A timed run on my laptop took 3.9 minutes, including a PDF upload (`docs/test-report.md`, AC-08).

There are two demo hotels. **Sunrise Inn** is a city hotel with Deluxe and Suite rooms. **Lakeview Retreat** is a resort with Garden, Lake View and Villa rooms.

## 1.4 What makes it different

- **The model proposes and code decides.** The LLM understands the message and writes friendly text. Normal Python code decides every step of a booking, and one single step writes to the database.
- **Confirm before write.** The booking graph really pauses at a "confirm gate". It continues only when the guest answers.
- **The database stops double bookings.** Even with 50 people booking the last room at the same moment, one wins. That is a PostgreSQL rule, not a hope.
- **Real separation between hotels.** The hotel comes from the page address or from the staff login, never from the model. PostgreSQL hides other hotels' rows by itself.
- **It is measured.** Retrieval, answers, agent behaviour and safety are tested with fixed question sets and written targets ([chapter 12](12-testing-and-evaluation.md)).
- **It is live.** It runs on Azure at <https://hotelflow.mhdsajad.me>, and a merge to `main` tests and deploys it ([chapter 14](14-infrastructure-and-deployment.md)).

## 1.5 The running example

This guide follows one guest through every layer. The guest opens Sunrise Inn's page and writes:

> **"Is breakfast available? If yes, book me a Deluxe for this weekend"**

This small sentence is a good test. It holds a question, a condition, a booking, a relative date ("this weekend"), and it leaves things out: how many guests, which name, which phone number.

For this guide (28 December) the example was run with the real code and the real Nemotron model, with the clock set to Tuesday 29 December 2026. This is what happened, shortened:

| Turn | Guest | Assistant |
|---|---|---|
| 1 | Is breakfast available? If yes, book me a Deluxe for this weekend | "Yes, breakfast is available at Sunrise Inn…" and then a question: how many adults, which name, which phone number? |
| 2 | 2 adults. Asha Rao, 98765 43210 | The read-back: Deluxe, Fri 1 Jan 2027 to Sun 3 Jan 2027, 2 adults, room ₹7,000, breakfast ₹1,800, total **₹8,800**. "Shall I go ahead?" |
| 3 | yes | "Your booking is confirmed", with a reference such as HF-297672 |

A model's exact words change from run to run. The steps, dates and prices do not, because code decides them.

One detail to know: in turn 1 the guest never says "with breakfast". In this test run the coordinator still wrote "with breakfast included" into the booking task in turn 2, so the read-back had breakfast in it. In another run it may leave breakfast out, and the total is then ₹7,000. This is exactly why the read-back exists: the guest sees every line before saying yes.

## 1.6 The 30-second pitch

> "HotelFlow AI is a receptionist for hotels that works as a chat. A guest can ask about the hotel and book, change or cancel a room in normal language. Behind it are several LangGraph agents: a coordinator that plans, a concierge that answers from the hotel's own PDF, and a fixed reservation workflow that books. The important idea is that the model never writes to the database by itself. Code reads back the exact dates and price, the graph pauses, and only a yes saves the booking. Many hotels share the system safely, it is tested with automated evaluations, and it runs live on Azure."

## 1.7 The 2-minute version

> "Small hotels lose bookings because nobody answers at the front desk. A normal chatbot is risky here, because it can invent a price or make a wrong booking. So I built HotelFlow AI, where the language model does the talking and normal code makes the decisions.
>
> When a guest writes 'Is breakfast available? If yes, book me a Deluxe for this weekend', a coordinator agent turns that into two tasks. The first goes to a concierge agent, which uses search tools on the hotel's documents and database. The second only runs if the answer was yes. It goes to a reservation workflow, which is a fixed graph and not a free agent. Code works out that 'this weekend' means Friday to Sunday, checks availability and calculates the price.
>
> Then the graph pauses. I use LangGraph's interrupt function, and the state is saved in PostgreSQL, so the pause survives a restart. The guest sees the exact read-back. Only after a yes does one node write the booking, with an idempotency key, so saying yes twice still makes one booking. A database constraint makes double booking impossible.
>
> The system is multi-tenant. Every hotel's data is separated by row-level security in PostgreSQL, and the model never sees or chooses the hotel ID.
>
> For quality, I have about a thousand automated tests, an evaluation suite for retrieval, answers and full conversations, traces in Langfuse and experiments in MLflow. The backend is FastAPI, the frontend is React, and it is deployed on Azure Container Apps with GitHub Actions. The main limits today are one room per booking, no online payment, and slower replies when the free model quota is used up."

## 1.8 What it does not do

These are on purpose (`SPEC.md` §1.3): real online payments, hourly stays, several rooms in one booking, SMS or email messages, voice calls, Google sign-in, and a chat widget for other websites. [Chapter 17](17-limitations-and-future-work.md) explains what I would build next.

## Remember this

- One system, many hotels, each with its own AI receptionist.
- The model talks. Code decides. The guest confirms.
- Facts come from the database (prices, rooms) or from the hotel's PDF (policies).

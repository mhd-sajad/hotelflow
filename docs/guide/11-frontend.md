# 11. Frontend

[Guide index](00-index.md) · Previous: [10. Safety and guardrails](10-safety-and-guardrails.md) · Next: [12. Testing and evaluation](12-testing-and-evaluation.md)

**What and why, in three sentences.** The frontend is everything that runs in the browser: the homepage, the guest chat, the manager portal, the housekeeping view and the signup. It is built with React and TypeScript and becomes plain files that nginx sends to the browser. It shows data and collects clicks, and it never decides anything important: all checks are repeated on the server.

Main files: `web/src/router.tsx`, `web/src/api/client.ts`, `web/src/pages/guest/ChatPanel.tsx`, `web/src/pages/guest/ChatCards.tsx`, `web/src/index.css`.

---

## 11.1 The building blocks

| Tool | Version | Job |
|---|---|---|
| **React** | 19.3.1 | Builds pages from **components**, small reusable pieces |
| **TypeScript** | 7.0.2 | JavaScript with types, so many mistakes appear before the page runs |
| **Vite** | 8.4.2 | Development server and build tool |
| **Tailwind CSS** | 4.3.5 | Styling with short class names |
| **React Router** | 8.5.4 | Shows the right page for an address |
| **Motion** | 15.0.3 | Small animations |
| **Vitest** | 5.1.2 | Runs the frontend tests |
| **oxlint** | 1.94.0 | Finds common code mistakes |

Shared parts such as buttons, dialogs and tables are in `web/src/components/ui/`. They follow the shadcn/ui idea: the component code is in our repo, not hidden in a package.

## 11.2 Pages

| Address | Page | File |
|---|---|---|
| `/` | Homepage | `web/src/pages/Home.tsx`, text in `web/src/content/home.ts` |
| `/signup` | Signup in 10 steps | `web/src/pages/signup/SignupWizard.tsx` |
| `/:hotel` | Guest page with chat | `web/src/pages/guest/GuestPage.tsx` |
| `/:hotel/housekeeping` | Housekeeping view | `web/src/pages/housekeeping/HousekeepingPage.tsx` |
| `/:hotel/manager` | Dashboard | `web/src/pages/manager/Dashboard.tsx` |
| `…/grid` | Rooms: one tag per room and night | `web/src/pages/manager/RoomGridPage.tsx` |
| `…/bookings` | Bookings | `web/src/pages/manager/BookingsPage.tsx` |
| `…/conversations` | Chats with summaries | `web/src/pages/manager/ConversationsPage.tsx` |
| `…/alerts` | Hand-off alerts | `web/src/pages/manager/AlertsPage.tsx` |
| `…/rooms` | Rooms and prices | `web/src/pages/manager/RoomsPricesPage.tsx` |
| `…/documents` | PDF upload and missing answers | `web/src/pages/manager/DocumentsPage.tsx` |
| `…/settings` | Hotel settings | `web/src/pages/manager/SettingsPage.tsx` |
| `…/agent` | Manager assistant | `web/src/pages/manager/AgentPage.tsx` |

`:hotel` is a placeholder for the slug, for example `sunrise-inn`.

The homepage, portal and signup are **lazy-loaded**: their code is downloaded only when somebody opens them. A guest on a phone downloads only the guest page.

The signup steps are Account, Hotel, Times, Room types, Rooms, Extras, Cancellation, Policy PDF, Test chat and Live.

## 11.3 Talking to the backend

One interface lists every call (`web/src/api/client.ts`). There are two versions of it:

- `web/src/api/http.ts` calls the real API.
- `web/src/api/mock/` pretends to be the API, inside the browser.

`VITE_API_MODE` chooses; the default is `http`. The **mock** helped to build the pages before the backend existed. It also lets the frontend tests run without a server.

All real calls go through `web/src/api/request.ts`:

From `web/src/api/request.ts`, lines 30 to 39:

```typescript
  const delays = readOnly ? RETRY_DELAYS_MS : []
  for (let attempt = 0; ; attempt++) {
    try {
      return await once<T>(`${BASE}${path}`, { ...init, headers })
    } catch (e) {
      if (!(e instanceof ConnectionError) || attempt >= delays.length) throw e
      await new Promise((resolve) => setTimeout(resolve, delays[attempt]))
    }
  }
}
```

- `readOnly` is true for calls that only read.
- `delays`: a read gets two more tries, after 0.5 and 2 seconds. A write gets none.
- `once(...)` sends the request one time.
- Only a `ConnectionError` is retried. If the server answered with an error, trying again would not help.

Why are writes not repeated by themselves? The browser cannot know if the first try arrived. For chat messages the guest can press Retry, and the same `client_message_id` keeps it safe.

## 11.4 State: where data lives in the browser

There is no big state library such as Redux. The app is small enough without one.

| Data | Where | Why |
|---|---|---|
| Page data (bookings, alerts) | React state with the helper `web/src/lib/useAsync.ts` | Loaded fresh for each page |
| Staff login | `sessionStorage` | Gone when the tab closes |
| Guest chat | `localStorage`, one entry per hotel | Survives a refresh |
| Light or dark theme | `localStorage` | Keeps the choice |

`localStorage` and `sessionStorage` are small stores in the browser. A side effect of `sessionStorage`: a second tab needs its own login.

## 11.5 The guest chat

The running example in the browser:

1. The guest types "Is breakfast available? If yes, book me a Deluxe for this weekend" and presses Enter.
2. `send()` in `web/src/pages/guest/ChatPanel.tsx` creates the message with a new `client_message_id` and shows it at once as "sending".
3. `deliver()` calls the API.
4. The reply is added to the list and stored in `localStorage`.
5. If the call fails, the message gets the status "failed" and a Retry button.

From `web/src/pages/guest/ChatPanel.tsx`, lines 92 to 96:

```typescript
const res = await api.sendChat(hotel.slug, {
  conversation_id: chatRef.current.conversation_id,
  client_message_id: item.client_message_id!,
  message: item.text,
})
```

- `conversation_id` is empty for the first message. The server creates it and sends it back.
- `client_message_id` is made once per message and never changes, also on a retry.
- `message` is the text.

The reply can hold data for cards (`web/src/pages/guest/ChatCards.tsx`):

| Card | Shown when | Content |
|---|---|---|
| Read-back card | `pending_action` is set | Dates, guests, extras, total, and "Nothing is saved until you say yes." |
| Key card | A booking was saved | Reference, room type, dates, total. It looks like a hotel key card |
| Cancel card | A booking was cancelled | Reference and dates |
| Room cards | The reply names room types | Photo, capacity, price |

The buttons **Yes**, **No** and **Change something** only send that text as a normal message. The button has no special power: the server does not know if the guest clicked or typed.

## 11.6 Live updates in the portal

`web/src/api/live.ts` keeps a WebSocket open for the manager ([chapter 4](04-backend.md)):

- Lost connections are opened again after 1, 2, 4 seconds and so on, at most 30.
- After a reconnect, the page loads its data again, because events may have been missed.
- A tab that is hidden for 15 minutes closes its connection. Otherwise a forgotten tab would keep the Azure server awake and cost money.
- Close code 1008 means that the login has expired. The page asks for a new login.

## 11.7 Design

The look follows a hotel front desk: paper, deep green and a little brass.

| | Light | Dark |
|---|---|---|
| Background | ivory `#F7F5EF` | very dark green `#0D1614` |
| Main colour | deep green `#183B35` | brass `#C5A46D` |

- Colours are **design tokens**: named values such as `--primary` in `web/src/index.css`. Components use the name and not the colour. So dark mode changes one list and not every component.
- Fonts: Spectral for headings and Figtree for text.
- The product logo is a brass "H" (`web/src/components/Logo.tsx`). Hotels get a monogram made from their initials (`web/src/components/Monogram.tsx`).
- `scripts/check_contrast.py` checks that text is readable on its background.
- States are never shown by colour alone. A booked room also has an icon and a word. This helps colour-blind users.

The design rules are written down in `.claude/skills/hotelflow-ui/SKILL.md`.

## 11.8 Build and delivery

```bash
cd web
pnpm install     # get the packages
pnpm dev         # development server on http://localhost:5173
pnpm lint        # find mistakes
pnpm test        # run the tests
pnpm build       # check the types and create web/dist
```

In production, `web/Dockerfile` builds the files and puts them into an nginx image. nginx does three jobs: it sends the files, it passes `/api` and `/media` to the backend, and it compresses the built files. Because the browser sees only one address, there are no cross-origin problems, and the backend can stay private.

## 11.9 What the frontend does not do

- It does not check permissions in a way you should trust. Hiding a button is only comfort. The server checks every call.
- It does not calculate prices in the real mode. They come from the API.
- It has component logic tests, but no automated click-through tests of the whole app in the repo.

## Remember this

- React + TypeScript + Vite. No Redux. One API interface with a real and a mock version.
- Cards are drawn from data, not from the model's text.
- The guest chat survives a refresh because the conversation ID is in `localStorage` and the state is in PostgreSQL.

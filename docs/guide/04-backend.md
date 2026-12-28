# 4. Backend (FastAPI)

[Guide index](00-index.md) · Previous: [3. Repo tour](03-repo-tour.md) · Next: [5. LangGraph in depth](05-langgraph.md)

**What and why, in three sentences.** The backend is a Python web service that receives requests from the browser and answers in JSON. It decides which hotel a request belongs to and who is asking, and only then does it run any business code. I chose FastAPI because it checks inputs with typed models, supports WebSockets, and creates API documentation by itself.

> **API**: a set of web addresses that programs call, not people. **JSON**: a simple text format for data. **Endpoint** or **route**: one such address, for example `POST /api/{hotel}/chat`.

Main files: `hotelflow/api/main.py`, `hotelflow/api/deps.py`, `hotelflow/api/security.py`, `hotelflow/api/settings.py`, `hotelflow/api/live.py`, `hotelflow/api/routes/`.

---

## 4.1 What happens at startup

The command `uv run uvicorn hotelflow.api.main:app --reload` starts the server. **Uvicorn** is the program that listens for web requests and hands them to FastAPI.

`create_app()` in `hotelflow/api/main.py` puts the parts together: the error format, compression, the upload size limit, CORS, the health checks and the seven route files.

The `lifespan` function runs once at start and once at stop:

1. If `PRELOAD_MODELS=true` (set in the container image), it loads the two local AI models before the first guest arrives.
2. If `LIVE_UPDATES` is not off, it starts the `LiveHub`, which listens for database notifications.
3. At shutdown it stops the hub cleanly.

Two addresses report the server's health:

| Address | Question it answers |
|---|---|
| `/health` | Is the process alive? |
| `/ready` | Can it reach the database, as the right role, with the migrations applied? |

> **CORS** (cross-origin resource sharing): a browser rule about which websites may call an API. In production only the public address may.

## 4.2 The routes

| Group | Main addresses | Who | File |
|---|---|---|---|
| Public | `GET /api/hotels`, `GET /api/{hotel}/public` | everyone | `hotelflow/api/routes/public.py` |
| Account | `POST /api/signup`, `POST /api/login` | everyone, limited | `hotelflow/api/routes/auth.py` |
| Guest chat | `POST /api/{hotel}/chat`, `POST /api/{hotel}/chat/{conversation_id}/end` | guest, limited | `hotelflow/api/routes/chat.py` |
| Manager | settings, room types, rooms, extras, room grid, bookings, conversations, alerts, dashboard, `POST /api/{hotel}/manager/chat` | manager | `hotelflow/api/routes/manager.py` |
| Documents | upload, list, archive, coverage questions | manager | `hotelflow/api/routes/documents.py` |
| Housekeeping | `GET /api/{hotel}/housekeeping/today` | any staff | `hotelflow/api/routes/housekeeping.py` |
| Live updates | `WS /api/{hotel}/live` | manager | `hotelflow/api/routes/live.py` |

With the server running, `/docs` shows every address with its input and output.

## 4.3 Which hotel? The tenant resolver

A **tenant** is one customer of a shared system. Here, one hotel. Everything depends on choosing the right tenant, so exactly one kind of code does it.

For a **guest**, the hotel comes from the address:

From `hotelflow/api/deps.py`, lines 52 to 65:

```python
def lookup_hotel(engine: Engine, slug: str) -> HotelRef | None:
    """Slug → hotel through the SECURITY DEFINER lookup (no tenant needed, SEC-04)."""
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT id, slug, name FROM hotelflow_hotel_by_slug(:slug)"), {"slug": slug}
        ).one_or_none()
    return HotelRef(row.id, row.slug, row.name) if row else None


def guest_hotel(hotel: SlugPath, engine: EngineDep) -> HotelRef:
    found = lookup_hotel(engine, hotel)
    if found is None:
        raise ApiError(404, "hotel_not_found", "Hotel not found.")
    return found
```

Line by line:

- `lookup_hotel` receives the slug, for example `sunrise-inn`.
- The SQL calls `hotelflow_hotel_by_slug`, a small database function. At this moment no hotel is known yet, so the normal tables would return nothing. This function may read only what is needed to find a hotel ([chapter 9](09-database.md)).
- `:slug` is a **bound parameter**. The value travels separately from the SQL text, so a guest cannot inject SQL.
- `guest_hotel` is a **dependency**. FastAPI runs it before the route, and an unknown hotel gives a 404 answer.

For **staff**, the hotel comes from the login token:

From `hotelflow/api/deps.py`, lines 115 to 124:

```python
def staff_from_token(token: str, slug: str, settings: ApiSettings) -> StaffClaims:
    """Decode the JWT and check it belongs to the hotel in the URL (SEC-01)."""
    try:
        claims = decode_token(token, settings)
    except InvalidToken as exc:
        raise ApiError(401, "not_authenticated", "Please log in again.") from exc
    if claims.slug != slug:
        # Same answer as an unknown hotel: a token never reveals that another hotel exists.
        raise ApiError(404, "hotel_not_found", "Hotel not found.")
    return claims
```

- `decode_token` checks the token's signature and expiry. A bad token gives 401, "Please log in again."
- `claims.slug != slug` compares the token's hotel with the address. If a Sunrise manager opens Lakeview's address, the answer is 404, the same as for a hotel that does not exist. So the token cannot be used to find out which hotels exist.

`_staff` then looks the hotel up again and checks the role. A wrong role gives 403.

No route takes a `hotel_id` from the request body. The security tests check that other hotels stay out of reach (`tests/security/test_api_isolation.py`, `tests/security/test_api_manager_isolation.py`).

## 4.4 Login: passwords, tokens, roles

> **Hash**: a one-way fingerprint of a text. You can check a password against its hash, but you cannot get the password back. **JWT** (JSON Web Token): a small signed text that proves who you are. The server can check the signature, so nobody can change the content.

`hotelflow/api/security.py` does the following:

- **Passwords** are stored as argon2id hashes. Argon2 is slow on purpose, which makes guessing expensive.
- **Unknown emails** are checked against a dummy hash. The answer then takes the same time as for a real account, so an attacker cannot find out which emails exist.
- **Tokens** are JWTs signed with HS256 and valid for 60 minutes. They carry the user ID, hotel ID, slug, role, email, issue time and expiry time.
- **Roles** are `manager` and `housekeeping`.
- **Login attempts** are limited to 10 per minute per IP address.

Guests have no login. For a change or a cancellation they prove themselves with the reference and phone number (rule BR-21).

## 4.5 One chat request, step by step

`POST /api/sunrise-inn/chat` with the running example "Is breakfast available? If yes, book me a Deluxe for this weekend":

From `hotelflow/api/routes/chat.py`, lines 44 to 60:

```python
limit(f"chat-ip:{client_ip(request, settings)}", settings.rate_limit_per_min)
if body.conversation_id is not None:
    limit(f"chat-conv:{body.conversation_id}", settings.rate_limit_per_min)
ctx = ToolContext(hotel_id=hotel.id, role="guest", channel="chat")
deps = GuestDeps(ctx=ctx, gateway=gateway, engine=engine)
try:
    turn = handle_message(
        deps,
        body.message,
        conversation_id=body.conversation_id,
        client_message_id=body.client_message_id,
        channel="chat",
    )
except LLMError as exc:
    # Every provider failed or its quota is used up. The guest's message was not answered;
    # resending the same client_message_id is safe (SPEC §5.8), so the page offers "Retry".
    raise ApiError(503, "not_available", BUSY_MESSAGE) from exc
```

- `limit(...)` counts messages per IP address and per conversation. The limit is 30 per minute each, then the answer is 429, "Too many requests".
- `ToolContext(...)` holds the hotel, the role `guest` and the channel. **Code** fills it in. The request body has no field for it.
- `GuestDeps(...)` adds the model gateway and the database engine.
- `handle_message(...)` runs the whole turn ([chapter 5](05-langgraph.md)).
- If every model provider fails, the route returns 503 with a friendly text: "Reception is very busy right now. Please try again in a minute."

`hotelflow/api/chat_view.py` then builds the reply. Besides the text it can carry:

| Field | Meaning |
|---|---|
| `pending_action` | The booking that waits for "yes", as data. The page draws a card from it |
| `quick_replies` | The buttons "Yes", "No" and "Change something" |
| `booking` | The saved booking, for the confirmation card |
| `suggested_room_type_ids` | Room types named in the reply, so the page can show their cards |
| `handoff` | True if the chat was handed to the manager |

The cards are built from data and never from the model's text. A price on a card always comes from the database.

## 4.6 Live updates with WebSockets

> **WebSocket**: a connection that stays open, so the server can send news at any time. With normal HTTP only the browser can start.

When a chat booking is saved, the manager's room grid changes without a refresh:

```mermaid
sequenceDiagram
    participant A as Guest graph
    participant D as PostgreSQL
    participant H as LiveHub in the API
    participant M as Manager's browser
    M->>H: opens WS /api/sunrise-inn/live with the login token
    A->>D: INSERT booking, COMMIT
    D-->>H: NOTIFY hotelflow_live (hotel id, table, row id)
    H->>D: read that row again, inside the hotel's tenant session
    H-->>M: booking event, phone number masked
    M->>M: the room turns red
```

Details that matter (`hotelflow/api/live.py`):

- A database **trigger** sends the notification. So it works no matter who made the change: the agent, a manager or the job.
- The notification holds only IDs. The hub reads the row again under the hotel's own security rules, so a mistake here cannot leak another hotel's data.
- A browser cannot add a login header to a WebSocket, so the token travels as a "subprotocol".
- The socket closes with code 1008 when the login token expires.
- If the database connection drops, the hub reconnects after 1, 2, 4 seconds and so on, up to 30.

## 4.7 Errors

Every planned error has the same shape: `{"code": "...", "message": "..."}` (`hotelflow/api/errors.py`). The code is for programs and the message is for people. An unexpected error is written to the log, and the user sees only "Something went wrong. Please try again." No internal details leave the server.

| Status | When |
|---|---|
| 401 | Not logged in, or the token has expired |
| 403 | Logged in, but the role is not allowed |
| 404 | Unknown hotel, or a token for another hotel |
| 413 | The upload is too large (`hotelflow/api/bodylimit.py` checks the size before reading the file) |
| 429 | Too many requests |
| 503 | No model provider can answer, or the database is not ready |

## 4.8 Settings

All settings come from **environment variables**: named values that are given to the program from outside. `.env.example` lists them with comments, and `hotelflow/api/settings.py` reads the API's part.

The code checks dangerous mistakes. When `HOTELFLOW_ENV=production`:

- The API does not start without a `JWT_SECRET` of at least 32 characters.
- `PUBLIC_BASE_URL` must start with `https://`.
- The database addresses must use encryption (`hotelflow/db/config.py`).
- The demo password and data resets are refused.

On a laptop a missing `JWT_SECRET` is replaced by a random one, with a warning. Logins then end when the API restarts.

## 4.9 Two smaller parts

- **Compression.** Answers over 1 KB are compressed with gzip. The full bookings list shrinks from about 150 KB to about 17 KB. This was a real production problem ([chapter 15](15-problems-and-fixes.md)).
- **Photos.** `hotelflow/api/media.py` stores room photos as WebP images, in a local folder or in Azure Blob Storage. The API serves them at `/media`, so the storage account can stay private.

## 4.10 Honest limits

- The rate limiter counts inside one process. That is fine with one API replica, which is what runs today. With several replicas, each would count for itself, and a shared store such as Redis would be needed. The file says so.
- The chat reply is sent in one piece. There is no word-by-word streaming. With streaming, the output guard could not check the complete reply before the guest sees it.

## Remember this

- Guest hotel: from the address. Staff hotel: from the signed token. Never from the body, never from the model.
- One entry point for a chat turn: `handle_message` in `hotelflow/agents/session.py`.
- Live updates: database trigger → notification → read again under row-level security → WebSocket.

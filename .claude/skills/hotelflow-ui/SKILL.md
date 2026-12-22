---
name: hotelflow-ui
description: HotelFlow web design system (front-desk concept, light/dark tokens, type, key card, key rack). Read before adding or restyling anything in web/.
---

# HotelFlow UI

Concept: **an Indian hotel's front desk, not a tech startup.** Deep green leather, ivory paper,
ink and a little brass; the hotel's own monogram instead of a robot; things a receptionist hands
you (a key card, a key rack, a brochure page) instead of dashboards of identical cards.
Palette since 16 Dec 2026 (owner, UI refinement PR 1): deep green + ivory in light, deep green
night + brass in dark. **Use gold sparingly**: brass is for the one main action in dark mode,
small decorations and accent text, never large areas.

## Theme

- Every colour is a CSS variable in `web/src/index.css`, defined twice: `:root, [data-theme='light']`
  and `[data-theme='dark']`. Tailwind reads them through `@theme inline` (`bg-surface`,
  `text-muted`, `border-line-strong`, …). **Never** use Tailwind's palette (`slate-*`, `teal-*`,
  `text-white`, …) or a hex value in a component.
- `index.html` sets `data-theme` before first paint: saved choice (localStorage
  `hotelflow-theme`), else `prefers-color-scheme`. `useTheme()` in `lib/theme.ts` follows the system
  until the person picks; `<ThemeToggle />` goes in **every** header (home, guest, manager nav,
  manager sign-in, signup).

| Token | Light | Dark | Use |
|---|---|---|---|
| `bg` | #F7F5EF | #0D1614 | page (ivory / deep green night) |
| `surface` | #FFFFFF | #12201D | cards, panels, inputs |
| `surface-2` | #EFECE4 | #182A26 | agent bubble, rack board, hover |
| `ink` | #252B28 | #EDF1EE | text |
| `muted` | #5C645F | #A3B0AA | secondary text |
| `line` / `line-strong` | #DDD8CB / #85897F | #2A3D37 / #5F7A72 | dividers / input borders (3:1) |
| `primary` / `primary-hover` | #183B35 / #24524A | #C5A46D / #D4B47C | primary buttons, guest bubble, selected nav, monogram ring |
| `on-primary` | #FFFFFF | #0D1614 | text on primary |
| `primary-soft` | #F3E9D6 | #2E2A1C | read-back card, notices |
| `accent-ink` | #7A5C22 | #D4B47C | brass-coloured **text** and links |
| `success` / `on-success` / `success-ink` / `success-soft` | #3F6B4F / #FFF / #3F6B4F / #E2EBE2 | #8FC3A0 / #0D1614 / #8FC3A0 / #1B3327 | confirmed, free |
| `error` / `on-error` / `error-ink` / `error-soft` | #B03A30 / #FFF / #A0392E / #F6E0DD | #F08A7E / #0D1614 / #F08A7E / #3C2424 | booked, alerts, errors |
| `focus` | #7A5C22 | #D4B47C | focus ring |
| `brass` | #C5A46D | #C5A46D | decoration only (rack rail, hooks, the logo's H) |
| `logo` | #183B35 | #183B35 | ground of the HotelFlow logo |
| `stripe` | #183B35 | #070D0B | key-card magnetic stripe |
| `backdrop` | #183B35 | #070D0B | dialog backdrop, used at 60% (`backdrop:bg-backdrop/60`) |

Shadows (`shadow-card`) are tinted deep green in light mode: `rgb(24 59 53 / 0.06)`.

### Contrast (WCAG, checked 16 Dec 2026)

Brass (#C5A46D) on white is only 2.4:1, so **brass is never text in light mode**: use `accent-ink`.
Every text pair is at least 4.5:1.

| Pair | Light | Dark |
|---|---|---|
| ink on bg | 13.2 | 16.1 |
| muted on bg / surface / surface-2 | 5.6 / 6.1 / 5.2 | 8.2 / 7.5 / 6.7 |
| muted on primary-soft | 5.1 | 6.4 |
| on-primary on primary / primary-hover | 12.2 / 8.8 | 7.8 / 9.3 |
| accent-ink on bg / surface-2 / primary-soft | 5.7 / 5.3 / 5.2 | 9.3 / 7.6 / 7.3 |
| success-ink on success-soft | 5.0 | 6.8 |
| on-success on success | 6.1 | 9.2 |
| error-ink on error-soft | 5.3 | 5.9 |
| on-error on error | 6.0 | 7.6 |
| line-strong on surface / bg (non-text) | 3.6 / 3.3 | 3.6 / 4.0 |
| focus on bg (non-text) | 5.7 | 9.3 |

Re-run the check when you add or change a token: `python3 scripts/check_contrast.py`
(reads `web/src/index.css`; relative luminance formula; text ≥ 4.5, UI borders ≥ 3; exits 1 on a
failure). `brass` is decorative and never carries meaning.

## Type

- **Spectral** (`font-display`, 500–700) for headings, hotel names, room names, big numbers
  (HF reference, occupancy). **Figtree** (`font-sans`, variable) for everything else. Both
  self-hosted via `@fontsource`; no font CDN.
- Prices, counts, times, references, masked phones: add `num` (tabular numbers).
- Sentence case everywhere. **No ALL-CAPS labels**, no `uppercase`, no letter-spaced eyebrow text.
- Join facts with words and commas ("Suite, 2 adults"; "Check-in 12:00 pm, checkout 11:00 am"),
  or a `<dl>`. **No "·"-joined meta lines.**

## Components and patterns

- **Monogram** (`components/Monogram.tsx`): hotel initials in a double `primary` ring. It is the
  receptionist's avatar, the nav logo and the key-card mark. No robot, bot or sparkle icons anywhere.
- **Browser-tab icon** (`web/public/favicon.svg`): HotelFlow's own brass serif H on a deep-green
  rounded square, drawn as shapes on a 4-unit grid so every edge is a whole pixel at 16 px.
  `apple-touch-icon.png` (180×180) is the same H on a full square; phones round the corners.
- **Key card** (`ChatCards.tsx` `ConfirmationCard`): stripe band, hotel name + monogram, "Your
  reference" with the HF reference in 4xl Spectral, guest, dashed tear line, stay details; the
  price lines sit in a separate panel below. Cancellations get a plain error-soft card.
- **Key rack** (`RoomGridPage.tsx`): a brass-bordered board, one rail per floor, one key tag per
  room. Every tag says its state **in words** (Free / Booked + guest name / Out of service);
  colour and border style (solid, red, dashed) only repeat it. Counts above the rack in a sentence.
  Each tag also carries a status icon next to the word (check = free, person = booked, wrench =
  out of service); colours cross-fade in 200 ms; a small swing on hover (motion-safe only). Room
  detail opens in the shared `Sheet` (full width on phones); Esc closes it and focus returns to the tag.
- **Room entries**: `RoomCard layout="entry"` (photo 16:10, Spectral name, price a night) in a
  spaced list; `layout="tile"` only for the small cards inside the chat. Room photos live in
  `web/public/rooms/` with credits in `LICENSES.md`; any new photo needs a free licence and a row there.
- **Lists over card grids**: several similar items (hotels, room types, recent conversations,
  today's numbers) are rows in one bordered list or a `<dl>`, not a grid of identical cards.
  Exception (owner, 16 Dec): the **homepage hotels are cards** (two columns from 640 px; the whole
  card opens the guest chat, the "Manager portal" link sits above it; hover from `cardInteractive`).
- **Logo** (`components/Logo.tsx`): HotelFlow's own mark, the same shapes as the tab icon, always on
  the `logo` token (#183B35 in both themes; `primary` is brass in dark). `LogoLink` = logo +
  "HotelFlow". Monogram = a hotel, Logo = the product; never swap them.
- **Homepage** (`pages/Home.tsx`, `pages/home/*`, all text in `content/home.ts`): one page. The hero
  is still the live guest chat (`ChatPanel persist={false}`), not feature cards; then "What the desk
  does" (the `rooms/suite.jpg` photo with its credit, three points that each describe a feature that
  exists), the hotel cards, and nine sections on how it is built. Each section: heading, one plain
  sentence in `ink`, then the detail in `muted`. Forms vary with the content: key tags on a brass rail
  (how it works), SVG diagram, rows (agents, stack), numbered steps for real sequences, a table with
  targets (evals). No number that isn't in the repo.
- **Guest chat**: typing dots only while a reply is pending (static with reduced motion); new
  messages `fadeUp`, messages restored from localStorage static; guest message states Sending
  (dimmed) and failed + Retry (same `client_message_id`); the connection line comes from
  `pages/guest/connection.ts` ("Connected" / "Connection problem", never "Online" by default; busy
  or rate-limit replies are message errors); a one-time success tick on a key card confirmed in
  this session.
- **Alert level** (`lib/labels.ts` `alertLevel`, `AlertLevelBadge` in `components/badges.tsx`):
  icon + word + colour, never colour alone. Urgent (red octagon) = asked_for_human, frustrated,
  agent_error; Needs action (brass circle) = unsupported_request, after_cutoff,
  identity_check_failed, clarification_loop and **any unknown reason**; For information (neutral)
  = hotel_full. Open alerts list urgent first.
- **Manager navigation**: the selected menu item is solid `primary` with `on-primary` text (200 ms
  colour transition). Sidebar from 1024 px; below that a `StickyHeader` top bar (hotel, open-alert
  count, theme switch, menu button) with the menu in the shared `Sheet`. Bookings are cards with a
  `<dl>` below 1024 px. Booking status `completed` reads "Checked out" (`bookingStatusText`).
- **Signup**: "Step N of 10: Name" + a progress bar; on phones the step pills are `sr-only` and
  "Next: …" is shown.
- Buttons: `primary` (deep green with white text in light, brass with dark text in dark) for the one main action per view; `outline`/`ghost`
  for the rest. Quick-reply "Yes" is primary, other chips outline.

## Shared UI building blocks (`web/src/components/ui/`, UI base PR, 16 Dec 2026)

Use these instead of writing your own; only the UI base PR changes this folder, `index.css` and
`package.json`. Ask before changing them from a page PR.

| Need | Use | Notes |
|---|---|---|
| Page header | `StickyHeader` (`sticky-header.tsx`), `scrollRef` when a list scrolls instead of the window | transparent at top; glass after scroll (`--header-glass`, blur, border, shadow); solid fallback; safe-area padding on the outer `<header>`; your `className` (padding, layout) goes on the inner `<div>` |
| Scroll state | `useScrolled(ref?)` (`use-scrolled.ts`) | |
| Buttons | `Button` / `buttonVariants` | colours 200 ms, 2% press shrink |
| Clickable card | `<Card interactive>` or `cardInteractive` (`card-variants.ts`) on a `Link` | lift 2 px + `shadow-card-hover` |
| Tabs | `Tabs` + `tabPanelProps` (`tabs-a11y.ts`) | ARIA tabs, arrows/Home/End |
| Menu | `Dropdown` | ARIA menu button; Esc returns focus; flips at screen edge |
| Confirm / form pop-up | `Dialog` | native `<dialog>`, fade + scale, focus returns to opener |
| Side panel | `Sheet` | right panel `sm:max-w-md`, full-width on phones, Esc closes, focus returns (`useReturnFocus`) |
| Note after an action | `toast({ title, description?, tone })` from `toast-store.ts` | `<Toaster />` is mounted once in `main.tsx`; max 3; 4 s (errors 6 s) |
| Loading | `Skeleton`, `SkeletonText` (+ an `sr-only` "Loading…") | shimmer only with motion allowed; `Loading`/`Spinner` stay for small waits |

### Motion

- Package `motion` 15.0.3 (exact pin). `<MotionProvider>` (main.tsx) = `LazyMotion` with the
  `domAnimation` features imported directly (main bundle, not lazy; `strict`) +
  `MotionConfig reducedMotion="user"`. Animate with **`m.*`** from `motion/react`, never `motion.*`
  (strict mode throws). Use `AnimatePresence` for exits.
- Presets in `motion-presets.ts`: `DURATION` (0.18 / 0.22 / 0.25 s), `EASE_OUT`, `transition`,
  `fadeIn`, `fadeUp`, `popIn`, `stagger()`. CSS twins: `--dur-fast`, `--dur`, `--dur-slow`,
  `--ease-out` in index.css. Nothing outside 180–250 ms.
- Simple hovers and colour changes are CSS (`transition-*`, `duration-200`), not Motion.
- On-load entrances (homepage hero, signup steps) are CSS:
  `motion-safe:animate-[hf-pop-in_var(--dur-slow)_var(--ease-out)_both]` (keyframes with only a
  `from`, so content stays visible if it never runs). Scroll reveal fails open (`useReveal`,
  in `pages/home/reveal.ts`; the build sections use it only for the step rail and the diagram): a
  section is hidden only after mount, only when it starts below the fold and motion is allowed, and
  a 6 s timeout shows it anyway. Move it to `components/ui/` if another page needs it.
- The reduced-motion rule in index.css cuts every CSS transition/animation; Motion follows the
  system setting through `MotionConfig`.
- Theme switch: `lib/theme.ts` adds `.theme-switching` to `<html>` for 300 ms (colours cross-fade);
  `ThemeToggle` turns the sun/moon icons in and out.
- `initial="hidden"` on an `m.*` element renders it at opacity 0 until its animation runs, and
  forever if it never runs (JS error, blocked script). Use it only for content that appears
  after the page is interactive (new chat message, toast, menu). Content on the page at load
  (hero, sections, cards) must be visible without JS: animate it with CSS or render it visible
  and only enhance it.

## Quality bar

- Responsive from 360 px: no horizontal page scroll (`min-w-0` on flex children that hold
  scrollers); mobile guest page = compact header + chat.
- Keyboard: every action is a `<button>`/`<a>`; visible `focus-visible` outline (`--focus`);
  icon-only buttons have `aria-label`; state changes that matter (rack counts, chat) are in
  `aria-live` regions. Respect `prefers-reduced-motion` (`motion-safe:` for pulses).
- Check both themes with screenshots (Playwright `colorScheme: 'light' | 'dark'`) at 1280, 768
  and 375 px before a PR: no sideways scroll, no overlap.

## Motion and refinement rules (owner, 16 Dec 2026)

- Presentation only: UI refinement never changes backend, API calls, chat logic, routes or data,
  and never drops a feature. Restyle pages; don't rebuild them from scratch.
- Keep Spectral + Figtree, the key-rack grid, and booked = red, free = green, out of service =
  grey, always with a text label.
- Framer Motion (package `motion`, exact version pinned) is allowed; import only what is used.
  Simple hovers stay in CSS. Transitions 180–250 ms. Everything respects
  `prefers-reduced-motion`, and content stays visible if a JS animation never runs.
- Guest chat: no message timestamps. No fake AI steps: an indicator only shows real app state.

---
name: hotelflow-ui
description: HotelFlow web design system (front-desk concept, light/dark tokens, type, key card, key rack). Read before adding or restyling anything in web/.
---

# HotelFlow UI

Concept: **an Indian hotel's front desk, not a tech startup.** Brass, paper, ink and marigold;
the hotel's own monogram instead of a robot; things a receptionist hands you (a key card, a key
rack, a brochure page) instead of dashboards of identical cards.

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
| `bg` | #F3F5F4 | #12162B | page |
| `surface` | #FFFFFF | #1C2140 | cards, panels, inputs |
| `surface-2` | #E8ECEA | #262C52 | agent bubble, rack board, hover |
| `ink` | #1B2140 | #EDEEF5 | text |
| `muted` | #545B76 | #A6ABC8 | secondary text |
| `line` / `line-strong` | #CDD3D0 / #878DA6 | #363D6B / #6A71A3 | dividers / input borders (3:1) |
| `primary` (marigold) | #E3A21A | #F0B43C | primary buttons, guest bubble, monogram ring |
| `on-primary` | #1B2140 | #12162B | text on marigold (always dark) |
| `primary-soft` | #FBEFD3 | #3A3326 | read-back card, active nav |
| `accent-ink` | #8A5A00 | #F0B43C | marigold-coloured **text** and links |
| `success` (henna) / `success-ink` / `success-soft` | #5E7A55 / #4A6343 / #E3EBDF | #9DBF91 / #9DBF91 / #24332A | confirmed, free |
| `error` (sindoor) / `error-ink` / `error-soft` | #B83A2E / #A0442F / #F6E0DD | #F08A7E / #F08A7E / #3F2530 | booked, alerts, errors |
| `focus` | #8A5A00 | #F0B43C | focus ring |
| `brass` | #B88A2E | #D6A94A | decoration only (rack rail, hooks) |
| `stripe` | #1B2140 | #070914 | key-card magnetic stripe |

### Contrast (WCAG, checked 14 Dec 2026)

Marigold on white is only 2.2:1, so **marigold is never text in light mode**: use `accent-ink`.

| Pair | Light | Dark |
|---|---|---|
| ink on bg | 14.3 | 15.4 |
| muted on surface-2 | 5.6 | 5.9 |
| on-primary on primary | 7.1 | 9.6 |
| accent-ink on bg | 5.4 | 9.6 |
| success-ink on success-soft | 5.5 | 6.5 |
| error-ink on error-soft | 4.9 | 5.7 |
| on-error on error | 5.7 | 7.4 |
| line-strong on surface (non-text) | 3.3 | 3.4 |

Re-run the check when you add or change a token (relative luminance formula; text ≥ 4.5,
large text and UI borders ≥ 3). `brass` is decorative and never carries meaning.

## Type

- **Spectral** (`font-display`, 500–700) for headings, hotel names, room names, big numbers
  (HF reference, occupancy). **Figtree** (`font-sans`, variable) for everything else. Both
  self-hosted via `@fontsource`; no font CDN.
- Prices, counts, times, references, masked phones: add `num` (tabular numbers).
- Sentence case everywhere. **No ALL-CAPS labels**, no `uppercase`, no letter-spaced eyebrow text.
- Join facts with words and commas ("Suite, 2 adults"; "Check-in 12:00 pm, checkout 11:00 am"),
  or a `<dl>`. **No "·"-joined meta lines.**

## Components and patterns

- **Monogram** (`components/Monogram.tsx`): hotel initials in a double marigold ring. It is the
  receptionist's avatar, the nav logo and the key-card mark. No robot, bot or sparkle icons anywhere.
- **Key card** (`ChatCards.tsx` `ConfirmationCard`): stripe band, hotel name + monogram, "Your
  reference" with the HF reference in 4xl Spectral, guest, dashed tear line, stay details; the
  price lines sit in a separate panel below. Cancellations get a plain error-soft card.
- **Key rack** (`RoomGridPage.tsx`): a brass-bordered board, one rail per floor, one key tag per
  room. Every tag says its state **in words** (Free / Booked + guest name / Out of service);
  colour and border style (solid, red, dashed) only repeat it. Counts above the rack in a sentence.
- **Room entries**: `RoomCard layout="entry"` (photo 16:10, Spectral name, price a night) in a
  spaced list; `layout="tile"` only for the small cards inside the chat. Room photos live in
  `web/public/rooms/` with credits in `LICENSES.md`; any new photo needs a free licence and a row there.
- **Lists over card grids**: several similar items (hotels, room types, recent conversations,
  today's numbers) are rows in one bordered list or a `<dl>`, not a grid of identical cards.
- **Homepage**: the hero is the live guest chat (`ChatPanel persist={false}`), not feature cards.
- Buttons: `primary` marigold with dark text for the one main action per view; `outline`/`ghost`
  for the rest. Quick-reply "Yes" is primary, other chips outline.

## Quality bar

- Responsive from 360 px: no horizontal page scroll (`min-w-0` on flex children that hold
  scrollers); mobile guest page = compact header + chat.
- Keyboard: every action is a `<button>`/`<a>`; visible `focus-visible` outline (`--focus`);
  icon-only buttons have `aria-label`; state changes that matter (rack counts, chat) are in
  `aria-live` regions. Respect `prefers-reduced-motion` (`motion-safe:` for pulses).
- Check both themes with screenshots (Playwright `colorScheme: 'light' | 'dark'`) before a PR.

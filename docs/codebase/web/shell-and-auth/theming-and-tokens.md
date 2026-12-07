# Theming and design tokens

The theme is a per-browser preference with three values — `system`, `light`,
`dark` — stored in `localStorage['sarjy-theme']`. `lib/ui/theme.ts` is the pure
policy: it parses the stored value, resolves it against the OS, cycles it,
names it and stamps it as attributes. `lib/ui/themeSession.svelte.ts` is the
runes session that owns storage, the `matchMedia` subscription and the
`theme-color` meta. `ThemeSwitch.svelte` is the header control. All colours,
radii, spacing, type and motion come from `lib/ui/tokens.css`, and
`shell.css` plus `app.css` consume those tokens for layout and the page
surface. The inline script in `app.html` applies the saved theme before first
paint.

## Where it sits

The theme is presentation only. It is applied after the gate and the root
layout have allowed the page, and it never touches the voice session, the orb
identity, storage on the server, or the API. SSR emits no theme attributes; the
CSS default is dark so there is no flash before the boot script runs. The
theme session starts on mount and stops on destroy; the orb subscribes to the
resolved value reported by the shell rather than reading `data-theme` itself.

## Preference, resolution and persistence — theme.ts

File: [`apps/web/src/lib/ui/theme.ts`](../../../../apps/web/src/lib/ui/theme.ts).
Pure, with no Svelte import. The file comment: a preference is the user's
explicit (or system-following) choice and is persisted per browser; the resolved
theme is the concrete `data-theme` value stamped on `<html>`; all colour work is
cosmetic. "SSR must never read storage."

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `THEME_STORAGE_KEY` | Storage key. | — | `'sarjy-theme'`. |
| `THEME_ATTRIBUTE` | Resolved-theme attribute. | — | `'data-theme'`. |
| `THEME_PREFERENCE_ATTRIBUTE` | Preference attribute. | — | `'data-theme-preference'`. |
| `THEME_PREFERENCES` | Allowed preferences. | — | `['system','light','dark']`. |
| `ThemePreference` (type) | Preference union. | — | One of the three. |
| `ResolvedTheme` (type) | Concrete theme. | — | `'light' \| 'dark'`. |
| `ThemeAttributes` (interface) | Stamped pair. | — | `{theme, preference}`. |
| `parseThemePreference` | Narrows arbitrary storage content. | `string \| null \| undefined` -> `ThemePreference` | Anything unsupported, including wrong case and empty, is `'system'`. |
| `resolveTheme` | Resolves against the OS. | `(preference, systemPrefersDark)` -> `ResolvedTheme` | `system` follows the OS; explicit values win. |
| `nextThemePreference` | Cycle order. | `ThemePreference` -> `ThemePreference` | system → light → dark → system. The header control uses its own rule; this helper is exported for callers that want a plain cycle. |
| `themeName` | Human-readable name. | `ThemePreference` -> `string` | `Light`, `Dark`, `System`. |
| `themeAttributes` | Computes the attribute pair. | `(preference, systemPrefersDark)` -> `ThemeAttributes` | `resolveTheme` plus the raw preference. |
| `readStoredTheme` | Guarded read. | `Pick<Storage,'getItem'> \| null \| undefined` -> `ThemePreference` | Accepts a null storage (SSR, blocked storage); a throw is `'system'`. |
| `storeTheme` | Guarded write. | `(storage, preference)` -> `void` | A quota or private-mode throw is swallowed; the in-memory preference still applies. |
| `applyTheme` | Stamps both attributes. | `(root, preference, systemPrefersDark)` -> `ThemeAttributes` | Uses `setAttribute` on the supplied root; returns the pair. |

## The theme session — themeSession.svelte.ts

File: [`apps/web/src/lib/ui/themeSession.svelte.ts`](../../../../apps/web/src/lib/ui/themeSession.svelte.ts).

`createThemeSession(onResolved?)` keeps `preference` and `systemDark` as
`$state` and `resolved` as a `$derived` value. An `$effect` reports `resolved`
through `onResolved`, which `AppShell` passes `onthemechange`. Reporting happens
only after the browser resolves storage; SSR keeps the CSS fallback.

- `apply()` stamps the root with `applyTheme` and collapses the
  `<meta name="theme-color">` variants into one: it keeps the first, removes the
  rest, removes their `media` attribute and sets `#dceaf7` for light or
  `#080f29` for dark. The comment: the media variants are only the
  pre-hydration default; once resolved, the user's choice, not the OS, owns the
  chrome.
- `set(preference)` assigns the preference, persists it with `storeTheme` and
  applies it.
- `cycle()` calls `set(nextThemePreference(preference))`.
- `start()` reads the stored preference, reads
  `matchMedia('(prefers-color-scheme: dark)')`, applies, then subscribes to
  future OS changes and re-applies only while the preference is `system`.
  Returns the unsubscribe cleanup, which `AppShell` calls on destroy.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `createThemeSession` | Builds the session. | `(onResolved?)` -> session object | Getters `resolved` and `preference`; methods `set`, `cycle`, `start`. |
| `ThemeSession` (type) | Session type. | — | `ReturnType<typeof createThemeSession>`. |
| `ThemeControl` (type) | The one surface a voice theme command may use. | — | `Pick<ThemeSession,'set'>`. |

## The header control — ThemeSwitch.svelte

File: [`apps/web/src/lib/ui/ThemeSwitch.svelte`](../../../../apps/web/src/lib/ui/ThemeSwitch.svelte).
Prop: `theme: ReturnType<typeof createThemeSession>`. No custom events.

It renders a `role="group"` labelled "Theme" with two icon buttons, "Theme:
Light" and "Theme: Dark". Each button sets `aria-pressed` from the explicit
preference and `data-active` from the resolved theme, so the sun button
reflects the preference while the active surface follows what is actually
shown. The `title` reads "Light theme" or "Dark theme", with "— activate to
follow your system" when that mode is already the preference.

`choose(mode)` sets `system` when `mode` is already the preference, otherwise
sets that mode. That keeps the OS-following choice reachable without a third
pill. At coarse pointers the buttons grow to the 44 px tap target.

## Pre-paint boot — app.html

File: [`apps/web/src/app.html`](../../../../apps/web/src/app.html).

The document is `lang="en"` and declares
`viewport width=device-width, initial-scale=1, viewport-fit=cover`. It has two
`theme-color` metas: `#dceaf7` for `(prefers-color-scheme: light)` and `#080f29`
for `(prefers-color-scheme: dark)`.

An inline script runs before `%sveltekit.head%` and before first paint. It
reads `localStorage['sarjy-theme']`, accepts only `light` or `dark` (anything
else is `system`), resolves `system` against
`matchMedia('(prefers-color-scheme: dark)')`, and stamps `data-theme` and
`data-theme-preference` on `<html>`. If storage or `matchMedia` throws, it
stamps `data-theme="dark"`. The comment: "Apply the saved theme before first
paint. This is the only place the boot path touches storage; SSR never reads
localStorage."

The body enables `data-sveltekit-preload-data="hover"` and mounts the app inside
a `display: contents` wrapper. There is no nonce placeholder in this file.

## Global stylesheet — app.css

File: [`apps/web/src/app.css`](../../../../apps/web/src/app.css).

It imports Tailwind (`@import 'tailwindcss'`) and the token sheet
(`@import './lib/ui/tokens.css'`). It makes `html` and `body` fill the viewport
(`height: 100%`, `overflow: hidden`) and hides scrollbars globally while
keeping scroll containers functional (`scrollbar-width: none`,
`-ms-overflow-style: none`, a zero-size WebKit scrollbar). On touch screens
(`pointer: coarse`) it keeps every text field at 16px or more, so iOS Safari
does not zoom in when a field gets focus (body text is 15px). It defines
`.skip-link`, fixed above the page and translated off-screen until
`:focus-visible`, and `.sr-only`, the visually-hidden utility used by the live
region.

It also holds the shared component classes:

- `.section-label`: the one small-caps heading style (`--text-xs`,
  `--weight-semibold`, 0.08em tracking, uppercase, `--text-muted`). Used by the
  sidebar RECENT label, the Settings section titles, the Help category headings
  and the lesson kicker.
- `.danger-button`: the destructive action (Reset account, Delete memory): a
  pill at least `--min-tap-target` tall with `--status-error-text` text and
  border over a light `--status-error` tint; disabled uses `--disabled-opacity`.
- `.error-text` and `.panel-error`: `--status-error-text` at `--text-sm`;
  `.panel-error` is a column block that can carry a Retry button (the history
  list error).

## Design tokens — tokens.css

File: [`apps/web/src/lib/ui/tokens.css`](../../../../apps/web/src/lib/ui/tokens.css).

Three blocks define the palette:

1. `:root, [data-theme='dark']` — dark ("Cosmic Cloud") is the server-rendered
   fallback, so there is no flash before the resolver runs. It also defines every
   non-colour token.
2. `[data-theme='light']` — light ("Sky Prism") overrides only colours.
3. `@media (prefers-color-scheme: light) { :root:not([data-theme]) { … } }` —
   the light colours again, for the moment before the resolver stamps an
   attribute.

A `prefers-reduced-motion: reduce` block sets both transition tokens to `0ms`.
The file also sets the global `html, body` background, text, font and transition,
`box-sizing: border-box`, a 2 px `--focus-ring` outline with 2 px offset for
`:focus-visible`, a `::selection` of `--orb-listening` mixed 35 % with
transparent, and `.visually-hidden`.

### Colour tokens

| token | role |
| --- | --- |
| `--bg-app` | Page and stage background; the contrast baseline. |
| `--bg-sidebar` | Left and right rail background and the drawer tab strip. |
| `--surface-elevated` | Cards, drawer panels, popup surfaces. |
| `--surface-raised` | Selected or raised chips, tabs and rows. |
| `--surface-hover` | Hover fill. |
| `--text-primary` | Body text. |
| `--text-muted` | Secondary text, inactive tabs, placeholders. |
| `--border-subtle` | Functional 1 px boundaries; held at 3:1 or better on every shell surface. |
| `--accent` | Primary fill. |
| `--on-accent` | Text and glyphs on `--accent` and `--accent-hover` (4.5:1 or better). |
| `--accent-hover` | Darker accent for hover and active. |
| `--accent-text` | Accent used as foreground text rather than a fill. |
| `--focus-ring` | `:focus-visible` outline. |
| `--status-success` | Success glyphs and fills (3:1 or better). |
| `--status-error` | Error glyphs and fills (3:1 or better). |
| `--status-success-text` | Success text (4.5:1 or better). |
| `--status-error-text` | Error text (4.5:1 or better). |
| `--wordle-correct-bg` | Correct tile fill; independent of the orb colours. |
| `--wordle-correct-text` | Correct tile text. |
| `--wordle-present-bg` | Present tile fill. |
| `--wordle-present-text` | Present tile text. |
| `--orb-idle` | Orb idle phase. |
| `--orb-listening` | Orb listening phase; also the `::selection` colour. |
| `--orb-thinking` | Orb thinking phase. |
| `--orb-speaking` | Orb speaking phase. |
| `--orb-memory` | Memory accent and phase. |
| `--orb-confirmation` | Confirmation phase. |
| `--orb-error` | Error phase. |
| `--orb-offline` | Offline phase. |
| `--orb-palette-1` … `--orb-palette-6` | Living Cloud render palette read by `lib/orb/palette.ts`; slots 1–2 are the dominant pair and 3–6 are accents, in a stable order. |
| `--orb-amber` | Amber memory and confirmation accent, the same value in both themes. |

Wordle absent tiles are not tokens: [`wordle.css`](../../../../apps/web/src/lib/wordle/wordle.css)
derives `--wordle-absent-bg` from `--text-muted` and `--surface-elevated`, and
sets `--wordle-absent-text: var(--text-primary)`.

### Non-colour tokens

| token | role |
| --- | --- |
| `--radius-control` | Buttons, inputs, small cards (12 px). |
| `--radius-panel` | Panels and dialogs (18 px). |
| `--radius-composer` | Composer pill (28 px). |
| `--radius-pill` | Fully rounded pills and tabs (999 px). |
| `--control-height` | Minimum control height (44 px). |
| `--min-tap-target` | Minimum touch target (44 px). |
| `--space-xs` | 4 px. |
| `--space-sm` | 8 px. |
| `--space-md` | 12 px. |
| `--space-lg` | 16 px. |
| `--space-xl` | 24 px. |
| `--space-2xl` | 32 px. |
| `--space-3xl` | 48 px. |
| `--sidebar-left-width` | Left dock width (264 px). |
| `--sidebar-right-width` | Right dock and overlay max width (328 px). |
| `--stage-max-width` | Stage content cap (760 px). |
| `--header-height` | Topbar and sidebar brand height (68 px). |
| `--orb-desktop` | Desktop orb diameter (290 px). |
| `--orb-mobile` | Mobile orb diameter (220 px). |
| `--text-xs` … `--text-2xl`, `--text-hero` | Type scale: 12, 13, 15, 17, 20, 24 and 28 px. Components use these, not literal sizes. |
| `--font-size-caption` | Caption size (`--text-xs`). |
| `--font-size-body` | Body size (`--text-md`). |
| `--font-size-heading` | Heading size (`--text-2xl`). |
| `--weight-regular`, `--weight-medium`, `--weight-semibold` | 400, 500, 600. |
| `--line-tight`, `--line-body` | Line heights 1.25 (headings) and 1.5 (body). |
| `--radius-sm` | Small radius (8 px): menu items, chips, small buttons. |
| `--shadow-sm`, `--shadow-md`, `--shadow-lg` | Elevation: raised controls, menus and toasts, dialogs and drawers. |
| `--scrim` | Backdrop behind dialogs, sheets and the drawer overlay. |
| `--disabled-opacity` | Opacity of every disabled control (0.45). |
| `--font-ui` | UI stack: Inter, system UI, Segoe UI, Roboto, Helvetica, Arial, Noto Sans, Noto Sans Arabic, Noto Naskh Arabic. |
| `--transition-quick` | 160 ms ease-out for hover and tabs; 0 under reduced motion. |
| `--transition-state` | 280 ms ease-in-out for surfaces and theme changes; 0 under reduced motion. |

Light overrides the colour tokens (and sets `color-scheme: light`):
surfaces, text, borders, accent, status, the Wordle pairs, the orb phases and
the orb palette, plus the lighter `--shadow-*` and `--scrim` recipes.

`apps/web/src/lib/ui/tokens.contrast.test.ts` parses all three blocks and
enforces `--on-accent` ≥ 4.5:1 on `--accent` and `--accent-hover`, both Wordle
pairs ≥ 4.5:1, `--accent`, `--status-error`, `--status-success`,
`--border-subtle` and `--focus-ring` ≥ 3:1 on the app, sidebar and elevated
surfaces, `--accent-text` and the status text ≥ 4.5:1 on every surface
including raised and hover, and every orb phase colour ≥ 4.5:1 on every
surface. The Playwright `theme.spec.ts` repeats the functional-token checks
against the rendered page.

## Shell layout — shell.css

File: [`apps/web/src/lib/ui/shell.css`](../../../../apps/web/src/lib/ui/shell.css).

- `.shell` is `100dvh` with hidden overflow, `--bg-app` and `--text-primary`.
- `.body` is a row: left rail, main column, right dock.
- `.main-column` is a flex column; in dark theme it adds a diagonal violet glow
  over `--bg-app`. The comment keeps `--bg-app` as the contrast baseline.
- `.topbar` is a 68 px utility header inside the main column, `z-index: 20`.
- The file documents the shell z-order from low to high: 20 topbar, 25 scrim,
  26 `.stage-controls` (Mute/End stay clickable while a drawer is open), 29
  change toast, 30 overlay drawers, 45 Memory popup, 50 end-call confirmation,
  60 Wordle stage, 80 delete-memory confirmation.
- `.sidebar` is a column; left 264 px, right 328 px with its own scroll and the
  safe-area padding.
- At `max-width: 1199px` both rails become `position: fixed`, translated
  off-canvas, `visibility: hidden`, `z-index: 30`, max width
  `min(88vw, var(--sidebar-right-width))`; `[data-open='true']` slides one in and
  `.scrim` is displayed.
- At `max-width: 767px` paddings shrink and rail widths become
  `min(86vw,320px)` and `min(92vw,360px)`.
- At `min-width: 1200px` the left rail displays while `data-hydrated` is false
  (pre-hydration) or `data-open` is true; a hydrated closed left rail and a
  closed right rail are `display: none`. The left menu button is hidden.
- At `max-height: 480px` the main column scrolls instead of shrinking the stage
  to zero; the stage keeps its own min-height.
- Reduced motion removes the rail transitions.
- `.brand-orb` is the decorative gradient mark; `.memory-button-label` appears
  at ≥1024 px.

## Invariants and gotchas

- SSR never reads storage. The server HTML has no `data-theme` or
  `data-theme-preference` attribute; the CSS fallback is dark, and the inline
  boot script is the only pre-paint reader.
- After the session starts there is exactly one `theme-color` meta, carrying the
  resolved colour, with no `media` attribute. The two media variants exist only
  for the pre-hydration default.
- The resolved theme is reported by the shell; consumers such as the orb must
  not re-derive it from `data-theme` or `prefers-color-scheme`.
- A throwing `localStorage` getter, `getItem` or `setItem` never aborts shell
  initialisation; the page keeps working with the in-memory preference.
- A failed write still advances the preference for the current page view.
- Selecting the already-selected explicit mode returns to `system`; there is no
  third pill.
- Contrast is a test contract, not a comment: changing a token in any of the
  three blocks must keep the assertions in `tokens.contrast.test.ts` true.

## Tests

- `apps/web/src/lib/ui/theme.test.ts` — stored-value parsing, preference versus
  OS resolution, the cycle, null storage, swallowed write failures and the two
  stamped attributes.
- `apps/web/src/lib/ui/tokens.contrast.test.ts` — the contrast contract above.
- `apps/web/test/theme.spec.ts` — the control's cycle, orb following, pre-paint
  apply and SSR output, desktop/tablet/mobile initial state, measured contrast,
  the right dock's tabs and Escape behaviour.
- `apps/web/test/shell-storage.spec.ts` — throwing and blocked storage.
- `apps/web/test/shell-a11y.spec.ts` — the theme-color meta count and colour,
  exactly one page title, skip link and tap sizes.

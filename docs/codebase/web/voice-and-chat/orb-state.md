# Orb state, labels and palette

The orb's appearance is derived, never painted by an event handler. `orbState.ts`
takes a small `VoiceUiState` and returns an `OrbPresentation`: the effective
phase, a blended colour, an optional accent, motion scalars, labels, enabled
actions and an accessible name. `labels.ts` holds every string and action set,
`palette.ts` holds the literal-colour contract for both themes, `rendererTier.ts`
chooses static/light/enhanced, `staticGlyph.ts` supplies the static glyph, and
`audioEnvelope.ts` measures the local microphone amplitude. `orbActions.ts` is
the single dispatch point for a press.

Files covered in this doc:

- `../../../../apps/web/src/lib/orb/orbState.ts`
- `../../../../apps/web/src/lib/orb/labels.ts`
- `../../../../apps/web/src/lib/orb/orbActions.ts`
- `../../../../apps/web/src/lib/orb/palette.ts`
- `../../../../apps/web/src/lib/orb/rendererTier.ts`
- `../../../../apps/web/src/lib/orb/staticGlyph.ts`
- `../../../../apps/web/src/lib/orb/audioEnvelope.ts`

## orb/orbState.ts (HOT)

### Purpose

The pure voice/orb state model: priority resolution, colour blending, motion
presets, labels, enabled actions and ARIA. It performs no fetch, no storage and
no side effects.

### Where it sits

`stageView.deriveStage` builds a `VoiceUiState` and calls
`deriveOrbPresentation`; `VoiceOrb.svelte` renders the result;
`orbActions.activateOrb` dispatches `presentation.primaryAction`. It is on the
critical path for every visual state change: every agent status, transport
status, transcript and level update flows through it.

### Walkthrough

`deriveOrbPresentation(state, theme)` starts with `resolveEffectivePhase` and
`resolveOrbPriority`. It clamps both levels with `clampLevel` (non-finite
becomes 0, then `[0, 1]`). It takes the base motion for the effective phase from
the internal `MOTION` table and adds a pulse: `micLevel` while listening,
`outputLevel` while speaking, otherwise 0, with
`radialPulse = max(base.radialPulse * (0.35 + pulse * 0.65), pulse *
base.radialPulse)`.

The base colour is `resolvePhaseColor(theme, effectivePhase)`. When the overlay
priority is `confirming`, `memory_work` or `muted`, the presentation becomes
accent-only and starts from the phase's ARIA overlay text:

- `confirming` uses the confirmation colour, the "Confirmation needed" label
  and adds `end` when it is missing.
- `memory_work` uses the memory colour and the "Checking memory…" label.
- `muted` blends the base colour halfway toward the muted colour, uses the muted
  accent, keeps the phase label while speaking or thinking (otherwise
  "Microphone muted"), removes `mute`, adds `unmute` and sets `showMicSlash`.

For `effectivePhase === 'error'` it clears the accent and ARIA parts, disables
`accentOnly` and uses the error label. `showMicSlash` also starts true when the
phase is listening but `micActive` is false.

`advertisedAction(enabledActions)` picks the single action the button
advertises; `joinAria` joins the overlay description, the phase description and
the action name per language, filtering empty localisations.
`resolvePhaseColor(theme, phase)` returns the theme's error colour for
`error`, otherwise blends the phase's palette weights in order using a running
cumulative weight, and for `disconnected` fades the result 0.55 toward the theme's
disconnected slate. `paletteWeights` in the result uses `state.phase` when the
effective phase is `error`, so the renderer keeps a living palette behind the
error tint.

### Orb state diagram

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Connecting: connect pressed
    Idle --> Error: fatal error, or any error with no live call
    Connecting --> Listening: agent listening or transport connected
    Connecting --> Thinking: agent thinking
    Connecting --> Idle: cancel or microphone denied
    Listening --> Thinking: agent thinking
    Listening --> Speaking: agent speaking
    Thinking --> Speaking: agent speaking
    Thinking --> Listening: agent idle or interrupt
    Speaking --> Listening: agent idle or interrupt
    Listening --> Idle: end call
    Thinking --> Idle: end call
    Speaking --> Idle: end call
    Listening --> Disconnected: connection lost or transport disconnected
    Thinking --> Disconnected: connection lost or transport disconnected
    Speaking --> Disconnected: connection lost or transport disconnected
    Connecting --> Disconnected: transport disconnected
    Disconnected --> Connecting: reconnect
    Disconnected --> Idle: end call
    Listening --> Error: fatal error while live
    Thinking --> Error: fatal error while live
    Speaking --> Error: fatal error while live
    Error --> Connecting: retry
    Error --> Idle: end call
    note right of Idle
        Overlays memory_work, confirming and muted
        decorate the current phase and never replace it.
        Error is the presentation effective phase, not a VoicePhase.
    end note
```

### Invariants and gotchas

- The file comment: "Everything visual is derived from this module so that no
  event handler paints colours directly (spec section 8.3). The derivation is
  pure: no fetch, no storage, no side effects." `orbState.test.ts` pins "never
  performs network or storage work during derivation".
- The comment on `VOICE_PHASES` says onboarding and Wordle are deliberately
  absent: "they are separate UI/game states and must never be reported as a
  voice phase by this module."
- Priority: error > disconnected > confirming > memory_work > muted > the live
  phase. Accents never change the phase.
- "Theme may change colours, never phase, overlay, actions, labels or session
  identity." (comment on `deriveOrbPresentation`).
- "muting the microphone must not hide that the assistant is producing a reply"
  (comment on the muted overlay): a speaking or thinking phase keeps its label.
- `export * from './rendererTier'` makes `selectRendererTier`,
  `nextRendererTier`, `RendererTier` and `RendererEnvironment` part of this
  module's public surface; `VoiceOrb.svelte` imports them from here.
- `accentOnly` is true only for the three accent overlays; the error state sets
  it false.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `VoiceUiState` | Input to the derivation. | — | Phase, overlay, mic/session flags, levels, optional messages. |
| `MotionPreset` | Eight motion scalars. | — | `breath`, `flowRate`, `turbulence`, `edgeGlow`, `particleActivity`, `radialPulse`, `hueMix`, `opacity`. |
| `OrbPresentation` | Everything the orb needs. | — | `primaryAction` is always in `enabledActions`. |
| `INITIAL_STATE` | Idle state. | — | Phase idle, overlay none, levels 0, no session. |
| `VOICE_PHASES` | Canonical phase list. | — | No onboarding or Wordle phase. |
| `ORB_OVERLAYS` | Canonical overlay list. | — | `none`, `memory_work`, `confirming`, `muted`, `error`. |
| `OrbPriority` | Priority rank. | — | Error, disconnected, phase, confirming, memory_work, muted. |
| `resolveOrbPriority(state)` | Rank the state. | phase and overlay -> `OrbPriority` | Error first, then disconnected, then accents, then phase. |
| `resolveEffectivePhase(state)` | Phase after priority. | phase and overlay -> `VoicePhase \| 'error'` | Error and disconnected win; accents do not change it. |
| `resolvePhaseColor` | Blend the phase palette. | theme, phase -> hex string | Error colour for error; disconnected fades 0.55 to slate. |
| `deriveOrbPresentation(state, theme)` | Full pure derivation. | state, theme -> `OrbPresentation` | Theme changes colours only; never mutates the input. |
| `PaletteWeight` (re-export) | Palette slot and weight. | — | Re-exported from `palette.ts`. |
| `ThemeName` (re-export) | `'light' \| 'dark'`. | — | — |
| `LocalizedText` (re-export) | `{en}`. | — | — |
| `OrbAction` (re-export) | Action name. | — | — |
| `OrbOverlay` (re-export) | Overlay name. | — | — |
| `VoicePhase` (re-export) | Phase name. | — | — |

## orb/labels.ts

### Purpose

The voice/orb vocabulary and copy: phases, overlays, actions, labels, ARIA
descriptions and the action set per phase.

### Where it sits

`orbState.ts` imports every table; `stageView.ts` imports `PHASE_LABELS` and
`RECONNECTING_LABEL`; `orbActions.ts` uses the action names through the
presentation.

### Walkthrough

`PHASE_LABELS` has bilingual copy for the six phases. `RECONNECTING_LABEL` is a
separate bilingual string for a live transport that is reconnecting.
`OVERLAY_LABELS` has copy for `memory_work`, `confirming`, `muted` and `error`.
`OVERLAY_ARIA` has descriptions for `memory_work`, `confirming` and `muted`.
`PHASE_ARIA` describes each phase plus `error`; `idle` is empty.
`ACTION_ARIA` names each of the eight actions. `ACTIONS_BY_PHASE` is the base
action set: idle `start`; connecting `cancel`; listening `mute` and `end`;
thinking and speaking `interrupt` and `end`; disconnected `reconnect`; error
`retry`.

`advertisedAction(actions)` returns the first present action in the priority
`unmute`, `mute`, `interrupt`, `cancel`, `retry`, `reconnect`, `start`, or null.
`joinAria(parts)` space-joins the parts' English text.

### Invariants and gotchas

- "The single action the accessible name advertises. It is always drawn from
  `enabledActions`, so the name cannot offer something the state disallows (the
  muted regression: '… Mute microphone' while `mute` was removed)." (comment on
  `advertisedAction`).
- Both language tables are complete; the page decides whether the language
  switch is offered.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `VoicePhase` | Phase union. | — | Six phases only. |
| `OrbOverlay` | Overlay union. | — | Five overlays including `none`. |
| `OrbAction` | Action union. | — | Eight actions. |
| `LocalizedText` | A label's text. | — | `en`. |
| `PHASE_LABELS` | Labels per phase. | — | Complete for all six phases. |
| `RECONNECTING_LABEL` | Label for a reconnecting live call. | — | Separate from the connecting phase. |
| `OVERLAY_LABELS` | Labels for overlays. | — | Partial by design. |
| `OVERLAY_ARIA` | ARIA descriptions for overlays. | — | Partial; `error` is handled by the phase table. |
| `PHASE_ARIA` | ARIA descriptions per phase. | — | Includes `error`; `idle` is empty. |
| `ACTION_ARIA` | ARIA names per action. | — | Complete for all eight actions. |
| `ACTIONS_BY_PHASE` | Base action set per phase. | — | Mutated only by the derivation through a copy. |
| `advertisedAction(actions)` | The one advertised action. | action list -> `OrbAction \| null` | Priority order; null when the list is empty. |
| `joinAria(parts)` | Join parts per language. | parts -> `LocalizedText` | Space-joined, no trimming beyond the separator. |

## orb/orbActions.ts

### Purpose

The single dispatch point for orb activation: the button performs exactly the
action its accessible name advertises.

### Where it sits

Called by `handleOrb` in `+page.svelte`, which adapts the real
`VoiceConnection` to the `OrbActionSurface` and passes spies in tests.

### Walkthrough

`activateOrb(presentation, surface)` switches on
`presentation.primaryAction`: `start` calls `surface.start`; `cancel` calls
`surface.cancel`; both `mute` and `unmute` call `surface.mute` (a toggle);
`interrupt`, `retry`, `reconnect` and `end` call the matching method; a null or
unknown action does nothing.

### Invariants and gotchas

- "The single button performs exactly the action its accessible name advertises,
  so the name and the behaviour cannot disagree: the name and this dispatch both
  read `presentation.primaryAction`." (comment).
- `orbActions.test.ts` checks one method per reachable state and that the name
  stays on the same action.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `OrbActionSurface` | The connection operations the orb can invoke. | — | `start`, `cancel`, `mute`, `interrupt`, `retry`, `reconnect`, `end`. |
| `activateOrb(presentation, surface)` | Dispatch the primary action. | presentation, surface -> `void` | Unknown or null action is a no-op. |
| `DOUBLE_PRESS_MS` | 500 ms after a start, retry or reconnect in which a cancel is ignored. | — | — |
| `guardDoublePress(surface, now?)` | Wraps the page's surface so a double-click's second click cannot cancel the call the first one started (Start, Retry and Reconnect all open the window). | surface -> surface | Needed because the orb reads "connecting" (primary action Cancel) from the press; a later cancel passes through. |

## orb/palette.ts

### Purpose

The theme-aware Living Cloud palette contract shared by the state derivation and
both renderers.

### Where it sits

`orbState.ts`, `render/canvasLoop.ts`, `render/webgl.ts` and
`VoiceOrb.svelte` import it.

### Walkthrough

`ORB_PALETTES` holds six literal hex colours per theme. `ORB_CLOUD_HUES` holds
the hues the cloud renderers blend in shader-slot order; the light theme reuses
`ORB_PALETTES.light` and the dark theme has its own cyan, mint, gold, coral,
lavender and white-pink. `orbPalette(theme)` returns the phase palette.
`PHASE_PALETTE_WEIGHTS` maps each theme and living phase to palette slots and
weights (each phase sums to 1), `orbPhaseWeights` looks one pair up.
`ORB_STATE_COLORS` holds the non-phase colours (memory, confirmation, error,
muted, disconnected) per theme, and `orbStateColors` looks them up.

### Invariants and gotchas

- "The renderer requires literal 6-digit hex. Never pass CSS `color-mix()` or
  named colours across this boundary (regression B01)." (module comment). The
  semantic colours reuse the shell token *values* rather than resolving
  `var(...)`.
- `palette.test.ts` parses `ui/tokens.css` and fails if the two drift.
- The dark cloud has its own hues because "a cloud built only from it reads
  near-monochrome" (comment on `ORB_CLOUD_HUES`).

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `ThemeName` | Theme union. | — | `light` or `dark`. |
| `ORB_PALETTES` | Six phase colours per theme. | — | Literal hex only. |
| `ORB_CLOUD_HUES` | Six cloud hues per theme. | — | Shader-slot order. |
| `orbPalette` | Phase palette lookup. | theme -> `readonly string[]` | — |
| `LivingPhase` | Phases that carry a palette weighting. | — | Six phases. |
| `PaletteWeight` | Slot and weight. | — | Weights per phase sum to 1. |
| `PHASE_PALETTE_WEIGHTS` | Weight table. | — | Both themes, all six phases. |
| `orbPhaseWeights(theme, phase)` | Weight lookup. | theme, phase -> `readonly PaletteWeight[]` | — |
| `OrbStateColors` | Non-phase colours. | — | Memory, confirmation, error, muted, disconnected. |
| `ORB_STATE_COLORS` | Non-phase table. | — | Literal hex, mirroring shell tokens. |
| `orbStateColors(theme)` | Non-phase lookup. | theme -> `OrbStateColors` | — |

## orb/rendererTier.ts

### Purpose

Choose the renderer tier and demote it when measured frames are slow.

### Where it sits

Re-exported by `orbState.ts`; `render/renderer.ts` and `VoiceOrb.svelte` use it.

### Walkthrough

`selectRendererTier(environment)` returns `static` for reduced motion, `light`
when WebGL is unavailable or a known frame rate is below 30, and `enhanced`
otherwise. `nextRendererTier(tier, fps)` keeps static static, returns the same
tier for a non-finite or non-positive frame rate, returns `static` below 12 fps,
`light` below 30, and otherwise the same tier.

### Invariants and gotchas

- "A recovered frame rate never promotes the tier again, which avoids
  oscillating between canvas and WebGL mid-session." (comment on
  `nextRendererTier`). `orbState.test.ts` pins "steps down but never back up".

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `RendererTier` | Tier union. | — | `enhanced`, `light`, `static`. |
| `RendererEnvironment` | Selection inputs. | — | `reducedMotion`, `webglAvailable`, optional `fps`. |
| `MIN_FPS_TARGET` | Target frame rate. | — (`30`) | Below it selects light. |
| `selectRendererTier(environment)` | Pick the starting tier. | environment -> `RendererTier` | Reduced motion wins. |
| `nextRendererTier(tier, fps)` | Demote only. | tier, fps -> `RendererTier` | Never promotes. |

## orb/staticGlyph.ts

### Purpose

The glyph shown by the static renderer (reduced motion or terminal failure).

### Where it sits

Used by `VoiceOrb.svelte`.

### Walkthrough

`staticGlyph(phase)` returns `◌` for connecting, `◉` for listening, `✦` for
thinking, `◍` for speaking, `⊘` for disconnected, `!` for error and `●`
otherwise.

### Invariants and gotchas

- The glyph is decorative: the orb button's accessible name comes from the
  presentation, and the glyph span is `aria-hidden` in the component.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `staticGlyph(phase)` | Pick a glyph. | phase string -> `string` | Unknown phase falls back to `●`. |

## orb/audioEnvelope.ts

### Purpose

Local microphone envelope metering: amplitude only.

### Where it sits

`voice/meters.ts` creates one per live microphone stream.

### Walkthrough

`createEnvelopeMeter(stream, options)` returns a zero meter when neither
`window.AudioContext` nor `window.webkitAudioContext` exists. Otherwise it
creates a context, a media stream source and an analyser (`fftSize = 512`,
smoothing `0.6`), connects source to analyser and preallocates a float buffer.
`level()` reads the time-domain data, computes RMS, subtracts `floor`
(default `0.015`), scales by 6 and clamps, then applies an attack-fast,
release-slow smoother: a rising value jumps to the new amplitude, a falling one
decays by `smoothing` (default `0.82`). `dispose()` disconnects the nodes and
closes the context in a try/catch.

### Invariants and gotchas

- "Only amplitude is measured. Nothing is recorded, stored, or sent anywhere;
  the analyser lives for the duration of the voice session and is disposed with
  it (spec sections 4.6 and 10.2)." (module comment).
- A missing `AudioContext` degrades to a zero meter rather than breaking the
  call.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `EnvelopeMeter` | Meter surface. | — | `level`, `dispose`. |
| `createEnvelopeMeter(stream, options?)` | Build the analyser meter. | stream, options -> `EnvelopeMeter` | Zero meter without a context; level clamped to 0–1. |

## Tests

- `../../../../apps/web/src/lib/orb/orbState.test.ts` — priority matrix,
  labels, purity, motion, tier selection and demotion.
- `../../../../apps/web/src/lib/orb/orbState.aria.test.ts` — accessible names.
- `../../../../apps/web/src/lib/orb/orbState.theme.test.ts` — theme colours and
  blending.
- `../../../../apps/web/src/lib/orb/orbActions.test.ts` — one dispatch per
  reachable state.
- `../../../../apps/web/src/lib/orb/palette.test.ts` — palette and
  `ui/tokens.css` agreement.
- `../../../../apps/web/test/orb.spec.ts`,
  `../../../../apps/web/test/orb-cloud.spec.ts`,
  `../../../../apps/web/test/orb-muted.spec.ts`,
  `../../../../apps/web/test/orb-buffer.spec.ts` — rendered orb.
- `../../../../apps/web/test/calm-centre.spec.ts` — stage geometry.
- `../../../../apps/web/test/theme.spec.ts` — theme propagation.

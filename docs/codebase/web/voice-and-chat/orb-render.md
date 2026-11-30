# Orb rendering

`VoiceOrb.svelte` is the single orb button. It renders one of three tiers: a
WebGL2 cloud, a Canvas2D fallback, or a static gradient with a glyph. The
component keeps the renderer in sync with the `OrbPresentation` and remounts the
canvas when a tier change needs a fresh element. `orb/render/` holds the renderer
selection, the two drawing loops, the shader sources, canvas sizing, strict
literal-colour parsing and the shared types. The renderer never reads the theme
from the document: it receives it in `OrbRenderState`.

Files covered in this doc:

- `../../../../apps/web/src/lib/orb/VoiceOrb.svelte`
- `../../../../apps/web/src/lib/orb/render/types.ts`
- `../../../../apps/web/src/lib/orb/render/colors.ts`
- `../../../../apps/web/src/lib/orb/render/backingSize.ts`
- `../../../../apps/web/src/lib/orb/render/renderer.ts`
- `../../../../apps/web/src/lib/orb/render/canvasLoop.ts`
- `../../../../apps/web/src/lib/orb/render/webgl.ts`
- `../../../../apps/web/src/lib/orb/render/shaders.ts`

## orb/VoiceOrb.svelte

### Purpose

Render the tier that fits the device, animate it from the presentation and the
live levels, and dispatch one activation callback.

### Where it sits

Rendered by `VoiceStage.svelte` with the presentation from `deriveStage`. It
imports `selectRendererTier` from `orbState.ts`, `ORB_PALETTES` from
`palette.ts`, `staticGlyph` from `staticGlyph.ts`, `startOrbRenderer` from
`render/renderer.ts` and the `OrbRenderState`/`OrbTierState` types.

### Props, events and rendering

Props: `presentation: OrbPresentation`, `micLevel = 0`, `outputLevel = 0`,
`label: string`, `disabled = false`, `onactivate?: () => void`.

It renders a `<button class="orb-button" type="button" aria-label={label}>`
with `data-renderer` (`'static'` when failed, otherwise the tier),
`data-theme`, `data-phase`, `data-mic-level` and `data-output-level`; the click
calls `onactivate`. Inside, a static tier or a failed renderer shows the
gradient `.orb-static` and the `.orb-glyph` from `staticGlyph`; otherwise a
`{#key surfaceKey}` `<canvas class="orb-canvas">` whose opacity comes from
`presentation.motionPreset.opacity`. A `.mic-slash` badge renders when
`presentation.showMicSlash`. The button is the visual ring: its width is
`--orb-size` falling back to `--orb-desktop`.

### Walkthrough

`tier` starts `'static'`; `failed`, `surfaceKey` and `canvas` are reactive. In
`onMount` the component reads
`matchMedia('(prefers-reduced-motion: reduce)')`, probes a throwaway canvas for
`webgl2`, sets `tier` with `selectRendererTier` and calls `begin`. The mount
cleanup bumps `surfaceGeneration` and stops the renderer.

`begin()` bumps `surfaceGeneration`, waits one `tick`, and returns if a newer
remount or unmount won; otherwise it stops any previous renderer, sets
`starting`, calls `startOrbRenderer(canvas, renderState, hooks, tierState)` and
clears `starting`. `renderState` is a plain mutable object read by the animation
loop; a `$effect` copies theme, colour, accent and motion from the presentation
and writes `data-phase`, `data-color` and `data-accent` on the canvas.

`handleTier(value)` records the previous tier, sets the new one, clears `failed`
for any non-static tier (a WebGL shader failure or a lost context may fall back
to Canvas2D, and `failed` must not pin the glyph over a surface that draws),
ignores a change while `starting`, and remounts only for enhanced→light or
static→non-static. A remount stops the renderer, bumps `surfaceKey` and calls
`begin`; `tierState.demoted` survives the remount so the replacement starts one
step down.

### Invariants and gotchas

- "A canvas cannot hand out a 2D context once it owns a WebGL2 context, and a
  tier change that adds/removes the canvas leaves the renderer holding a
  detached node. Both need a fresh element, so remount the surface and start the
  next tier on it instead of collapsing to static." (comment on `handleTier`).
- The first frame uses the dark palette's first colour as a fallback before the
  presentation effect runs; the comment says it "matches the tokens.css SSR
  fallback and still comes from the shared palette".
- The tier probe happens here and again inside `startOrbRenderer`; the component
  needs it before the first render, the renderer needs it for a later
  reduced-motion change.
- `failed` is a terminal marker for the current surface only; a fresh tier that
  can draw clears it.

## orb/render/types.ts

### Purpose

The renderer types shared by the renderer, the canvas loop and the WebGL setup.

### Walkthrough

`OrbRenderState` carries the resolved theme, colour, accent and motion. The
renderer never reads `data-theme` itself. `OrbRendererHooks` is `getPulse`,
`onTier` and `onFailed`. `OrbTierState` is a single `demoted` flag that survives
canvas remounts. `Rgb` is a three-number tuple in 0–1.

### Invariants and gotchas

- "Reduced-motion tier changes do not set it, so turning reduced motion off can
  still restore the enhanced tier." (comment on `OrbTierState`).

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `OrbRenderState` | Per-frame render inputs. | — | Theme is resolved by the shell, not read from the DOM. |
| `OrbRendererHooks` | Callbacks into the component. | — | `getPulse`, `onTier`, `onFailed`. |
| `OrbTierState` | Tier continuity across remounts. | — | `demoted` only; reduced motion does not set it. |
| `Rgb` | Colour tuple. | — | Three 0–1 components. |

## orb/render/colors.ts

### Purpose

Strict literal-colour parsing and blending.

### Where it sits

`orbState.ts` uses `mixHexColors`; the renderer, canvas loop and WebGL setup use
`hexToRgb`.

### Walkthrough

`parseHexColor(value)` accepts only `#rgb` or `#rrggbb` (case-insensitive),
expands the short form, and returns three 0–1 components, or null.
`hexToRgb(value, fallback = [0,0,0])` returns the parse or the fallback.
`mixHexColors(base, other, weight)` requires both inputs to parse, clamps the
weight to `[0, 1]`, computes `base * weight + other * (1 - weight)` per channel,
and returns a six-digit hex string; a bad input throws `UNSUPPORTED_COLOR`.

### Invariants and gotchas

- The strict parser exists so a CSS expression can never be "parsed as a
  prefix" (comment on `hexToRgb`).
- `mixHexColors` throws instead of silently returning black; `colors.test.ts`
  pins this.
- The weight semantics are worth remembering: a weight of 1 returns `base`, a
  weight of 0 returns `other`.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `parseHexColor` | Strict parse. | string -> `Rgb \| null` | Only `#rgb` and `#rrggbb`. |
| `hexToRgb(value, fallback?)` | Parse with fallback. | string, fallback -> `Rgb` | Never throws. |
| `mixHexColors(base, other, weight)` | Blend two literals. | two hex strings, weight -> hex string | Throws `UNSUPPORTED_COLOR` on a non-literal input. |

## orb/render/backingSize.ts

### Purpose

Size the canvas backing buffer with a device-pixel-ratio cap and write only on
change.

### Where it sits

`render/renderer.ts` creates it through its internal `createSizer`.

### Walkthrough

`createBackingSizer(canvas, getCssSize, getDpr, getMaxDpr)` caches the CSS size.
`computed()` uses `min(getDpr() || 1, getMaxDpr())` and rounds up to at least
one pixel. `apply()` returns false after dispose or when the computed size
equals the last written size; otherwise it writes `canvas.width` and
`canvas.height` and returns true. `refreshCss()` re-measures the CSS size and
then applies. `dispose()` sets a flag that makes later calls no-ops.

### Invariants and gotchas

- Writing `canvas.width`/`height` clears the drawing surface, so the size is
  written only when it actually changed; `orb-buffer.spec.ts` pins "frames do
  not reset the backing buffer when dimensions are unchanged".

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `CssSize` | CSS width and height. | — | — |
| `BackingSizer` | Sizing surface. | — | `apply`, `refreshCss`, `dispose`. |
| `createBackingSizer(canvas, getCssSize, getDpr, getMaxDpr)` | Build the sizer. | canvas, getters -> `BackingSizer` | Never writes after dispose; de-duplicates writes. |

## orb/render/renderer.ts

### Purpose

Start the best available renderer on a canvas and own tier demotion, resize and
reduced-motion re-evaluation.

### Where it sits

Called by `VoiceOrb.svelte` (`startOrbRenderer`). It calls `selectRendererTier`,
`nextRendererTier`, `createBackingSizer`, `startCanvasDrawing` and `setupWebgl`.

### Walkthrough

`startOrbRenderer(canvas, renderState, hooks, tierState)` reads the reduced-motion
media query and probes for WebGL2 once. `initialTier` selects a tier and applies
the sticky `tierState.demoted` cap (a demoted environment never starts at
enhanced). It reports the tier through `hooks.onTier`. It keeps a
`currentColor` holder, a smoothed `currentMotion` copy, FPS accumulators and the
current drawing stop function.

`setup()` stops the previous loop and returns for a static tier. For enhanced it
asks for a `webgl2` context with alpha, antialias and premultiplied alpha; when
that exists, `setupWebgl` either returns a stop function (used) or null
(then `demote('light')` and fall through). It then asks for a `2d` context,
demotes to static when there is none, otherwise calls `startCanvasDrawing`.

`monitorFps(delta)` is skipped for static, disposed or hidden frames; it
accumulates for 3000 ms, computes frames per second, calls `nextRendererTier`,
and on a change calls `demote`, calls `hooks.onFailed()` when the new tier is
static, and re-runs `setup` after a tick. `smoothMotion(delta)` lerps
turbulence, flow rate, edge glow, particle activity and opacity toward the
render state.

`createSizer` caps the device ratio at 1.5 on viewports up to 767 px and at 2
otherwise. A `ResizeObserver` and the window `resize` event refresh the CSS
size; the reduced-motion `change` event re-selects the tier (capped by
`demoted`) and re-runs `setup`. The returned cleanup sets a disposed flag,
disconnects the observer, disposes the sizer, removes the listeners and stops the
drawing loop.

### Invariants and gotchas

- "Demotion is sticky state, not a tier passed into this constructor: once the
  ladder has dropped, a preference change cannot climb back to WebGL." (comment
  on `onMotionChange`).
- A lost WebGL context calls `demote('light')`, not `hooks.onFailed()`: "a lost
  context is a downgrade, not a terminal failure: `failed` would pin the static
  glyph for the session even though Canvas2D can draw."
- FPS is sampled over three-second windows and ignored while the document is
  hidden, so a background tab cannot demote the orb.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `startOrbRenderer(canvas, renderState, hooks, tierState)` | Start a tier and return its stop function. | canvas, state, hooks, tier state -> `() => void` | Sticky demotion; re-runs setup on tier, resize and motion changes. |
| `createSizer` (internal) | Build the DPR-capped sizer. | canvas -> `{apply, refreshCss, dispose}` | Cap 1.5 on small viewports, else 2. |
| `initialTier` (internal) | Select the starting tier. | environment, tier state -> `RendererTier` | Honours `demoted`. |

## orb/render/canvasLoop.ts

### Purpose

The Canvas2D fallback: draw a cached layered cloud once and animate it cheaply.

### Where it sits

Called by `render/renderer.ts`'s `setup`. It reads `ORB_CLOUD_HUES` and
`hexToRgb`.

### Walkthrough

`startCanvasDrawing(options)` gets a 2D context and returns a no-op when it
cannot. `ensureCache()` rebuilds the body and detail textures only when the
theme or colour changed, and writes `canvas.dataset.rendererTheme`, which the
comment calls "Observable proof that the renderer consumed the presentation's
theme". `buildCloudTexture(palette, phase, seed, wisp)` draws into a 256×256
offscreen canvas with a deterministic `mulberry32` PRNG: the body layer is a
radial body gradient, ten hue islands, a bright core, a phase tint and ten fixed
sparse dots; the detail layer is six faint billows and four thin wisp arcs.

The request-animation-frame loop skips hidden frames, caps `delta` at 64 ms,
smooths motion, monitors FPS, advances an angle by
`0.05 + flowRate * 0.3 + pulse * 0.1`, resizes, lerps `currentColor` toward the
render state's colour, clears the canvas and draws the body layer rotated and
breathed. It then rotates the other way (`-angle * 0.62 + wobble`) and draws the
detail layer at lower alpha, so the interior moves without the silhouette
spinning like a rigid ball. The cleanup cancels the frame and drops the texture
references.

### Invariants and gotchas

- `currentColor` and `currentMotion` are mutable holders created inside
  `startOrbRenderer` and shared by the canvas and WebGL paths of that renderer
  instance, so a tier switch within one instance keeps colour continuity. They
  do not survive a remount: only `tierState.demoted` does.
- `context.save()`/`restore()` bounds the transforms.
- The texture geometry numbers (body radius about 0.96 of the half-width, ten
  dots in four clusters) come from the drawing comments; the visual tests assert
  fill and motion, not exact pixels. unverified: pixel-level intent — check
  `orb-cloud.spec.ts` assertions before quoting geometry as a requirement.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `CanvasLoopOptions` | Loop inputs. | — | Canvas, state, colour and motion holders, hooks, disposed predicate. |
| `startCanvasDrawing(options)` | Start the 2D loop. | options -> `() => void` | No-op without a 2D context; cleanup cancels the frame. |
| `buildCloudTexture` (internal) | Draw one cached layer. | palette, phase, seed, wisp flag -> canvas | Deterministic; no outline is stroked. |

## orb/render/webgl.ts

### Purpose

The WebGL2 cloud: one full-screen triangle and a fragment-shader cloud volume.

### Where it sits

Called by `render/renderer.ts` when the enhanced tier has a `webgl2` context.
It uses `VERTEX` and `FRAGMENT` from `shaders.ts` and `ORB_CLOUD_HUES`.

### Walkthrough

`setupWebgl(options)` compiles the vertex and fragment shaders and links a
program. A compile or link failure releases every allocation, calls
`options.onFailed()` and returns null, so a retry does not leak shaders. On
success it creates and binds a vertex array, looks up every uniform, and calls
`applyPalette(theme)`, which writes `canvas.dataset.rendererTheme`, uploads the
six colours as 18 floats from `paletteValues` and sets the per-theme
`THEME_LOOK` values. It enables blending with
`ONE, ONE_MINUS_SRC_ALPHA` because the shader emits premultiplied colour, and
disables depth testing.

The draw loop skips hidden frames and, on a device with four or fewer hardware
threads, skips frames to about 30 fps. The FPS monitor receives the real frame
delta, not the capped one: "Judge the browser's frame delivery, not our own
low-power frame cap." It updates the palette when the theme changes, resizes and
clears, lerps `currentColor` toward the render colour, smooths motion, monitors
FPS and sets the uniforms (resolution, time, pulse, turbulence, flow at least
0.05, glow, opacity, phase colour, accent and a has-accent flag) before
`drawArrays(TRIANGLES, 0, 3)`. A `webglcontextlost` listener prevents the
default and calls `onContextLost`. Cleanup cancels the frame, removes the
listener, deletes the VAO, program and shaders, and calls
`WEBGL_lose_context.loseContext()` to drop the GPU context eagerly.

### Invariants and gotchas

- Palette values are literal hex parsed to floats; a non-literal colour would
  fall back through `hexToRgb`, but `orbState` already guarantees literals.
- The theme look differs per theme: light has more body shade and saturation,
  dark keeps a deeper body so its hue islands read (comment on `THEME_LOOK`).
- The low-power cap must not feed the FPS monitor, or a deliberate 30 fps skip
  would look like a slow renderer.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `WebglOptions` | WebGL inputs. | — | Context, canvas, state, colour holder, hooks, disposed predicate. |
| `setupWebgl(options)` | Compile, link and start the loop. | options -> `(() => void) \| null` | Null after `onFailed`; cleanup releases GPU resources. |
| `compile` (internal) | Compile one shader. | gl, type, source -> shader or null | Deletes a failed shader. |
| `paletteValues` (internal) | Six colours as floats. | theme -> `Float32Array(18)` | Literal hex only. |
| `releaseProgram` (internal) | Delete a program and shaders. | gl, program, shaders -> `void` | Used on link failure and cleanup. |

## orb/render/shaders.ts

### Purpose

The GLSL sources for the cloud.

### Walkthrough

`VERTEX` is a `#version 300 es` vertex shader that builds a full-screen triangle
from three corners selected by `gl_VertexID`. `FRAGMENT` is a `#version 300 es`
fragment shader: hash and value noise, a four-octave `fbm`, a three-octave
`fbm3` for the colour islands, a two-octave `fbm2` for the domain warp, a
circular silhouette, hue islands at the mid radii, saturation and body shade
from uniforms, a bright core, a top-left light, the phase tint, an optional
accent field, four wisp arcs, ten dot clusters and a circular edge clip. It
outputs premultiplied `outColor`.

### Invariants and gotchas

- The comment pins the octave budgets: `fbm3` uses three octaves because a
  fourth "reads as speckle at these scales", and `fbm2` uses two to keep the
  warp cheap.
- The halo disc is CSS (`.orb-glow`); the shader draws only the cloud and fades
  every layer on a circle before the square border.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `VERTEX` | Vertex shader source. | — | Full-screen triangle from `gl_VertexID`; no attributes. |
| `FRAGMENT` | Fragment shader source. | — | Premultiplied output; uniforms listed in `setupWebgl`. |

## Tests

- `../../../../apps/web/test/orb.spec.ts` — static glyph under reduced motion,
  tier and data attributes.
- `../../../../apps/web/test/orb-cloud.spec.ts` — WebGL and Canvas2D fills,
  theme propagation, a lost context and a low-FPS downgrade.
- `../../../../apps/web/test/orb-buffer.spec.ts` — backing buffer stability.
- `../../../../apps/web/test/orb-muted.spec.ts` — muted rendering.
- `../../../../apps/web/src/lib/orb/render/backingSize.test.ts` — sizing.
- `../../../../apps/web/src/lib/orb/render/colors.test.ts` — strict parsing and
  blending.
- `../../../../apps/web/test/calm-centre.spec.ts`,
  `../../../../apps/web/test/theme.spec.ts` — stage and theme integration.

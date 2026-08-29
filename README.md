# Vocab Vacuum

English words float in the room. An open palm creates a gravity well; closing to a fist swallows
them. Suck up only the words in the category you were given.

Built for Gen Z students at an English immersion camp in Kampung Inggris, Pare. It runs entirely
in the browser, entirely on the device, and entirely offline once the page has loaded.

```
npm install     # also vendors the wasm runtime and the hand model into public/
npm run dev     # http://localhost:5173
```

Then open it on a phone on the same wifi — `npm run dev` binds to all interfaces and prints a LAN
URL. A camera needs `https` or `localhost`, so for a phone on the LAN you will want a tunnel
(`npx localtunnel --port 5173`) or a self-signed cert.

| Command | What it does |
| --- | --- |
| `npm run dev` | Dev server with HMR |
| `npm run build` | Typecheck, then a production build into `dist/` |
| `npm run preview` | Serve the production build |
| `npm test` | Unit tests |
| `npm run typecheck` | `tsc --noEmit` |

`dist/` is a static folder. Copy it onto a USB stick, drop it in any subdirectory of any web
server, open `index.html` — the build uses relative paths, so it works from anywhere.

## Putting it on the web

```
npm run deploy      # builds, then wrangler deploy
```

Deployed at **https://vocab-vacuum.davdiv.workers.dev**.

It is an **assets-only Cloudflare Worker** — `wrangler.jsonc` has no `main`, because there is no
server-side code at all. That is worth doing deliberately: static asset requests on Workers are
free and unlimited and do not count as Worker invocations, so the 42 MB this app ships costs
nothing to serve and cannot burn a free-tier request budget. Putting even a trivial Worker script
in front would move every request back onto that meter.

It fits the free plan with room to spare: the largest file is 11.2 MB against a 25 MiB per-file
cap, there are 10 files against a 20,000 cap, and there is no aggregate size limit.

`https` comes free on `workers.dev`, which the app needs — `getUserMedia` will not run on plain
http.

### First load is about 10.7 MB

Brotli takes the 11.2 MB wasm down to 3.1 MB, but the 7.5 MB hand model is already compressed and
does not shrink. That is the real number a student on camp wifi pays the first time.

`public/_headers` is what makes it a one-time cost. The defaults are wrong for this app in both
directions — one hour of caching would re-download 10 MB most mornings, and would also take an
hour to ship a fix — so the two kinds of file get opposite treatment:

| Path | Cache-Control | Why |
| --- | --- | --- |
| `/assets/*` | `max-age=31536000, immutable` | Vite content-hashes these; the name changes when the bytes do |
| `/wasm/*`, `/models/*` | `max-age=2592000` (30 days) | Big and rarely changed. Not `immutable`: the filenames are stable across MediaPipe versions, so a reload must still be able to revalidate |
| `/index.html` | `max-age=0, must-revalidate` | 8 KB, and it is what points at the year-cached bundles |

If a deploy ever needs to break the wasm cache before 30 days are up, tell people to hard-refresh
— or bump the MediaPipe version, which changes the bytes but not the filenames, so the hard
refresh is still the honest fix.

Worth knowing: `public/wasm` and `public/models` are gitignored, so a fresh clone must run
`npm install` (which vendors them) before `wrangler deploy` has anything to upload.

**`?demo`** runs the whole app with no camera: a scripted hand drives the real mirror, the real
One Euro filter, the real fistness maths, the real recognizer and the real renderer. Useful on a
machine with no webcam, and useful for checking a change without waving at your laptop.
**`d`** toggles the performance readout, in the shipped build.

---

## How to play

1. Show an open palm. That arms the vortex.
2. Steer the well around the screen with your palm. Words inside its reach bend toward it along
   curved paths.
3. Close your fist. The mouth of the well grows with how closed your hand is — this is analog,
   not a switch — and swallows whatever is inside it.
4. Wrong-category words bounce off in magenta and cost you 1.5 seconds.
5. Don't just hold the fist. After 900 ms the well goes *spent* and spits everything back out.
   Gather with an open palm, swallow with a fist.

Thirty-second rounds. Your personal best in that category is drawn on the score bar as a ghost
line to race. Afterwards you get the study screen, which is the actual point of the app.

---

## Architecture

```
src/
  main.ts            entry, browser capability check
  app.ts             round lifecycle, well geometry, event handling, the frame loop
  config.ts          every tunable in the app, in one place
  camera.ts          getUserMedia at 640x480, with a bounded wait for a first frame
  tracking.ts        the detection clock — MediaPipe HandLandmarker, decoupled from rendering
  landmarks.ts       THE MIRROR, One Euro smoothing, hand size, palm centre, fistness
  gestures.ts        the well state machine and the analog fist value
  filters.ts         One Euro bank, rolling mean, seeded rng
  field.ts           the word field: 40-60 sprites under a gravity well, integrated on the CPU
  perf.ts            frame timing and the low-power governor
  demo.ts            a scripted hand for ?demo
  content/
    categories.json  20 categories, 15-25 words each   <-- the file a tutor edits
    deck.ts          loading, validation, round composition
  render/
    renderer.ts      nine draw calls
    atlas.ts         the glyph atlas, baked once at startup
    gl.ts            thin WebGL2 helpers
    videoTexture.ts  the camera frame, straight to the GPU
    view.ts          the slow sway that makes the parallax read, plus screen shake
    shaders/         common, scene (lens + words + pops), particles, post
  ui/
    shell.ts         every piece of in-play DOM
    results.ts       the study screen
    progress.ts      localStorage: streak, bests, what has been learned
    hud.ts           the performance readout
    recorder.ts      MediaRecorder off the canvas we are already drawing
  styles.css         hand-written, one file, no framework
```

No React, no Tailwind, no UI framework, no state library, no physics engine. Two dependencies at
runtime: `@mediapipe/tasks-vision`, and nothing else. WebGL2 directly — no Three.js; the scene is
nine draw calls and did not warrant it.

---

## The performance architecture

The frame budget is 16.6 ms and it is measured, not assumed. Press `d`.

On an M-series Mac at 2880x1464 the app holds a locked 59.9 fps with **0.86 ms** spent inside our
own render callback, 8 draw calls and a 6 MB heap. The remaining 15.7 ms is the browser waiting
for vsync.

### Detection is decoupled from rendering

This is the single most important decision in the app.

`detectForVideo` runs on its own clock, driven by `requestVideoFrameCallback`, so it fires exactly
once per decoded camera frame — about 30 Hz — and never twice on the same image. The render loop
is a separate `requestAnimationFrame` at display rate. **Detection is never awaited inside the
render loop.**

Between detections the render loop extrapolates landmark positions forward from their last known
velocity, with the time step clamped, each channel's step clamped in absolute terms, and
confidence falling off past one detection interval. Without it every other rendered frame repeats
the previous one and the well visibly stair-steps — dragging forty-eight word sprites with it, so
the stutter is multiplied rather than hidden.

### Zero allocation in the hot path

Every vector, matrix and buffer is preallocated at init. The field is a structure of arrays of
`Float32Array`; `update()` runs every frame over 48 words and allocates nothing — no vector
objects, no closures, no `map`/`filter`/`slice`/spread, no string concatenation. Events are
raised into a preallocated ring rather than as objects. The two DOM bars that update per frame
read their `scaleX()` strings from a 101-entry lookup table built once. A GC pause is a dropped
frame.

### One instanced draw for the entire word field

The glyphs are baked into a single 1024x1024 atlas at startup, behind the loading screen — once,
not on category change. Every glyph of every word is then one instance in one draw call. There is
no DOM element and no mesh per word.

The per-instance buffer holds four floats a glyph: which word it belongs to, where it sits along
that word's baseline, and its cell in the atlas. It is rewritten only when a word is *recycled*,
a few times a second. Everything that changes per frame — position, velocity, size, fade, flash —
lives in a 64x2 `RGBA32F` texture the vertex shader samples. So the per-frame upload is two
kilobytes no matter how many letters are on screen, and a word's glyphs physically cannot tear
apart from one another, because they all read the same texel.

Each word slot owns a *fixed-width* region of instances. Packing them tightly would save a few
hundred bytes and would be a bug: a slot recycled from `egg` onto `sightseeing` would write eight
glyphs into the next word's region. Unused instances carry a negative word id and are discarded
in the vertex shader before the texture fetch.

### The lens distortion is one pass and one sample

The black-hole distortion is a radial uv warp applied while sampling the video — the camera pass
*is* the lens pass. It costs one normalize and one divide per pixel over drawing the video flat,
and it is still the dominant GPU cost, because it is the only thing that touches every pixel.

As the fist closes, the warp radius grows. **The shader does not get more complicated**: no branch
that turns on at high collapse, no second sample, no extra pass. The photon ring is analytic. That
is what lets it hold 60 fps at full strength.

### Everything else

- **Particles simulate on the GPU.** 9,216 accretion-disc particles in a ping-pong `RGBA32F` pair
  with MRT, then one instanced draw. No CPU-side particle loop exists anywhere in the app.
  Orbits are velocity-targeted rather than force-integrated — unconditionally stable near the
  centre, one `sqrt`, and it looks better.
- **Nine draw calls total**, against a budget of 30. Solver, camera+lens, words, disc, pops,
  bloom down, blur X, blur Y, composite. Passes with nothing to show early-out.
- **One bloom pass** on a quarter-resolution chain — downsample, blur X, blur Y. No effect
  composer. Bloom is what makes this read as magic instead of a school project, so it stays;
  it just stays cheap.
- **Every shader is compiled *and drawn* at init**, behind the loading screen, with values chosen
  to clear every early-out the real frame has. Linking is not enough: drivers defer the real
  compile until a draw uses the program, and that stall would land on the first collapse.
- **The video goes to the GPU as a texture**, `texSubImage2D` after the first upload, and only on
  frames where a new camera frame actually arrived. No `getImageData`, no readback, ever.
- **640x480 camera input.** Detection cost scales with pixel count and this is the cheapest input
  the landmarker still does well on. Device pixel ratio is capped at 2 (1.25 in low power).
- **Textures are power-of-two and mipmapped**, none larger than 1024.
- **Low-power mode**: half the particles, eighth-resolution bloom, a 30 fps cap, 1.25x DPR cap,
  40 words instead of 48. Auto-enables when the rolling average frame time exceeds 20 ms for two
  seconds — and says so, because a silent quality drop reads as the app getting worse for no
  reason. It latches; climbing back out on its own would oscillate for anyone sitting on the
  boundary.
- **Bundle: 82 kB gzipped** of JS, against a 150 kB budget. The wasm runtime and the 7.8 MB model
  are vendored into `public/` and served as separate files — never from a CDN, because this runs
  on shared camp wifi.

---

## Gesture design

Every distance is normalized by hand size — `distance(landmark 0, landmark 9)` — so a gesture
behaves identically at 0.5 m and at 2 m from the camera. There is a unit test for that.

**`fistness`** is the mean distance from the five fingertips (4, 8, 12, 16, 20) to the wrist,
divided by hand size, remapped so a flat open hand reads 0 and a closed fist reads 1. Measured on
the synthetic hand in `tests/handFixture.ts`, a flat hand averages 1.75 hand-widths and a fist
0.83; the live range is set slightly inside those so neither end needs the pose taken to an
extreme.

It is never thresholded. The pull strength, the horizon radius and the lens warp radius are all
driven continuously off it. Closing halfway really is half a vortex — the mouth is 2.6x wider
fully closed than fully open, and that is the whole skill of the game.

**The state machine** exists for the other half: deciding the moment a collapse fires, and
stopping a held fist from being a winning strategy.

```
   Away ──open palm held 110 ms──▶ Open ◀───────────────────┐
     ▲                              │                       │
     │             fist past 0.62 held 70 ms                │ palm reopens
     │                              ▼                       │ past 0.40
     │                         Collapsed ────────────────────┤
     │                              │                       │
     │                   held past 900 ms                   │
     │                              ▼                       │
     └──────── hand lost ───────  Spent ─────────────────────┘
```

Every threshold is one of a pair — a different value to enter than to leave — with a hold time in
milliseconds. Never a bare threshold: a bare threshold oscillates whenever the signal sits on the
boundary, and a black hole that strobes reads as a broken app rather than as a hand held midway.
There is a test that parks a hand exactly on the boundary with jitter for five seconds and asserts
zero state transitions.

`Away` also means a hand that walks into frame already closed can never fire a collapse — you
have to show an open palm first.

### The mirror

The video is displayed mirrored, because that is the only orientation that feels natural to move a
hand in. The landmarker sees the raw frame. **Every landmark x is flipped to `1 - x` the instant
it arrives**, in `landmarks.ts`, before anything else touches it. That is the only mirror in the
codebase; nothing downstream flips anything.

Get it wrong and nothing throws — the well just drifts the wrong way under the hand and the whole
app feels subtly, maddeningly reversed. `tests/mirror.test.ts` exists for exactly that.

Turning the mirror off in settings does **not** touch the landmark pipeline. It flips the
composition instead: the video's u axis and the palm-to-world mapping change sign together, so
they can never disagree.

---

## Swapping in your own word list

Everything the app teaches is in **`src/content/categories.json`**.

```json
{
  "name": "Class B, week 3",
  "categories": [
    {
      "id": "food",
      "label": "FOOD",
      "words": [
        { "word": "rice", "meaning": "small white grain; the base of almost every meal" },
        { "word": "noodle", "meaning": "long thin strip of dough, boiled or fried" }
      ]
    }
  ]
}
```

- `id` — lowercase, unique. Also what shows on the results card as "that one is transport".
- `label` — what the prompt says: *Suck up only the **FOOD** words*.
- `word` — **14 letters or fewer.** That is what the sprite layout is built for; longer words are
  dropped with a console warning.
- `meaning` — one short line, shown on the study screen. Keep it under about 55 characters so it
  stays on one line on a phone.

You need **at least two categories** — one to collect and one to avoid — and at least 8 words in
each, or the category is skipped. 15 to 25 words each is the sweet spot: enough that a
thirty-second round does not exhaust the list, few enough that a student sees each word often.

Then `npm run build`.

### Without rebuilding

If you cannot run a build, drop your JSON next to `index.html` and open the app with
`?words=myclass.json` (or just `?words` for `words.json`). It is opt-in rather than a probe on
every load, so nobody ever sees a 404 for a file they were never expected to have. If the file
is unreadable or has fewer than two usable categories, the built-in list is kept and the reason is
logged.

### One rule that is easy to miss

A word may legitimately appear in more than one category — `chicken` is both FOOD and ANIMALS,
`injury` is both SPORTS and HEALTH. When FOOD is the target, the ANIMALS copy of `chicken` must
never spawn as a distractor, or the student is penalised for being right and has no way to know
why. `deck.ts` filters distractors against the target category's own word set, by spelling, every
round, and `tests/deck.test.ts` checks it across all 20 categories.

You get this for free. Just don't be surprised that a word in two categories only ever appears as
a target.

---

## Tests

```
npm test
```

66 tests, no browser needed.

- **`mirror.test.ts`** — the mirror is its own inverse, flips x and leaves y alone, puts a hand on
  the raw right onto the display left, runs before the geometry is derived, and steers the same
  way the hand moves. Plus the extrapolation: it steps forward, it clamps, and it holds still for
  a hand that is not moving.
- **`gestures.test.ts`** — fistness clamps at both ends, is a continuous ramp rather than a step,
  and reads identically at three hand sizes and both corners of the frame. Then the state machine:
  it needs an open palm first, ignores a twitch, does not oscillate on the boundary under jitter,
  stays collapsed inside the hysteresis band, rate-limits pumping, goes spent when held, and drops
  everything when the hand leaves.
- **`field.test.ts`** — the acceleration matches the softened inverse-square law analytically at
  four radii, paths curve, words outside the reach are untouched, the speed clamp holds, a spent
  well repels, the horizon grows with the fist, and a wrong word parked inside the horizon is
  charged **one** penalty rather than one per frame.
- **`deck.test.ts`** — the bundled list is well formed, a tutor's typo drops one row rather than
  the app, and the shared-word rule above.

---

## Things that are deliberately the way they are

- **The counter is the largest element on screen** by a wide margin, and the middle of the frame
  is left empty. That is where the person's face is, and a clip that buries the person does not
  get posted.
- **The results card is not a score popup.** The replay buttons sit *below* the whole word list
  rather than beside the score, and nothing on that screen is on a timer. The thirty seconds
  before it are how the words got someone's attention; that screen is where they are studied.
- **Rejected words get their own section** on the results card. Knowing `chicken` is FOOD is half
  of it; knowing `helmet` is not is the other half, and the round just taught that the expensive
  way.
- **Failure microcopy is about the vacuum, never about the person.** The joke is that the machine
  is fussy. Nobody at a language camp needs a computer being clever about their English.
- **Nothing is smaller than 16px.** This gets watched on phones, at arm's length, in a lit room.
- **The display face is a system stack**, not a webfont. A 40 kB font request that times out on
  camp wifi means no words on screen at all, in an app whose entire content is words.
- **The ready countdown waits for a hand.** Nobody should lose two seconds of a thirty-second
  round to getting their hand into frame.

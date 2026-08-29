import { startCamera, startPlayback, stopCamera } from './camera';
import { FIELD, FIST, RECORD, RGB, ROUND } from './config';
import { Deck, loadDeck, type Category, type RoundDeck, type WordEntry } from './content/deck';
import { createDemoStream, DemoHand } from './demo';
import { Event, WordField } from './field';
import { Rng } from './filters';
import { VacuumRecognizer, Well } from './gestures';
import { Perf } from './perf';
import { Pop, Renderer } from './render/renderer';
import { Tracker } from './tracking';
import { Hud } from './ui/hud';
import { Progress, type Settings } from './ui/progress';
import { Recorder } from './ui/recorder';
import { Results } from './ui/results';
import { Shell } from './ui/shell';

const Phase = {
  Ready: 0,
  Playing: 1,
  Over: 2,
} as const;
type PhaseId = (typeof Phase)[keyof typeof Phase];

/** Seconds the results card waits before it will accept a replay tap. */
const RESULTS_SETTLE_SEC = 0.4;

export class App {
  private readonly video = document.getElementById('cam') as HTMLVideoElement;
  private readonly canvas = document.getElementById('gl') as HTMLCanvasElement;

  private readonly progress = new Progress();
  private readonly shell = new Shell(this.progress.settings);
  private readonly results = new Results();
  private readonly perf = new Perf();
  private readonly hud = new Hud();
  private readonly tracker = new Tracker();
  private readonly recognizer = new VacuumRecognizer();
  private readonly rng = new Rng(0x5eed1234);
  private readonly field = new WordField(this.rng);

  private renderer!: Renderer;
  private recorder!: Recorder;
  private deck!: Deck;

  private category: Category | null = null;
  private round: RoundDeck | null = null;
  private phase: PhaseId = Phase.Ready;
  private readyLeft: number = ROUND.readySeconds;
  private timeLeft: number = ROUND.seconds;
  private overFor = 0;
  private score = 0;
  private mistakes = 0;
  private readonly collected: WordEntry[] = [];
  private readonly rejected: WordEntry[] = [];

  private running = false;
  private framed = false;
  private videoDirty = true;
  private lastRenderMs = 0;
  private videoAspect = 4 / 3;

  private readonly demoMode = new URLSearchParams(window.location.search).has('demo');

  constructor() {
    this.shell.onStart = (): void => void this.boot();
    this.shell.onRetry = (): void => window.location.reload();
    this.shell.onSettingsChange = (s): void => this.applySettings(s);
    this.results.onReplay = (): void => this.replay(false);
    this.results.onNextCategory = (): void => this.replay(true);
  }

  /** Shown before the browser's own permission prompt. */
  present(): void {
    if (this.demoMode) {
      void this.boot();
      return;
    }
    this.shell.showExplainer('Everything runs on this device. Nothing is uploaded, ever.');
  }

  destroy(): void {
    this.running = false;
    this.tracker.stop();
    stopCamera(this.video);
  }

  // ------------------------------------------------------------------ boot ---

  private async boot(): Promise<void> {
    this.shell.hideExplainer();
    this.shell.showLoading(this.demoMode ? 'Starting demo mode' : 'Opening the camera');

    try {
      if (this.demoMode) {
        this.tracker.demo = new DemoHand();
        await this.startDemoVideo();
      } else {
        const info = await startCamera(this.video);
        if (this.video.videoWidth === 0) {
          throw new Error(
            'The camera opened but never sent any video. Close anything else using it — another tab, a video call — and reload.',
          );
        }
        this.videoAspect = info.width / Math.max(1, info.height);
      }
      this.tracker.setVideoAspect(this.videoAspect);

      this.shell.showLoading('Warming up the graphics');
      this.renderer = new Renderer(this.canvas);
      this.recorder = new Recorder(this.canvas);
      this.recorder.setFraming = (on): void => this.setFraming(on);
      this.recorder.onMessage = (msg): void => this.shell.toast(msg, true);
      this.applyCanvasSize();

      this.shell.showLoading('Loading words');
      this.deck = await loadDeck();
      this.shell.setDeckInfo(
        `${this.deck.wordCount} words in ${this.deck.categories.length} categories, from ${this.deck.name} (${this.deck.source}).`,
      );

      await this.tracker.load((msg) => this.shell.showLoading(msg));

      // Every shader compiled and drawn once while the loading screen is still
      // up. A shader compiling mid-session is a several-hundred-millisecond
      // stall, and it would land exactly on the first collapse.
      this.shell.showLoading('Baking the letters');
      await nextFrame();
      this.renderer.warmup();

      this.attachGovernor();
      this.applySettings(this.progress.settings);
      this.startRound(this.deck.pickCategory(this.rng, null));

      this.tracker.onDetect = (tMs): void => this.onDetect(tMs);
      this.tracker.start(this.video);

      window.addEventListener('resize', this.onResize);
      window.addEventListener('orientationchange', this.onResize);
      window.addEventListener('keydown', this.onKey);

      this.shell.hideLoading();
      if (this.demoMode) this.shell.toast('Demo mode — scripted hand, no camera.');
      this.running = true;
      requestAnimationFrame(this.loop);
    } catch (err) {
      const e = err as Error;
      const msg =
        e.name === 'NotAllowedError'
          ? 'The camera was blocked. Allow it in your browser settings and reload — no camera, no vacuum.'
          : e.name === 'NotFoundError'
            ? 'No camera found on this device.'
            : e.message || 'Something went wrong starting up.';
      this.shell.showFatal(msg);
      console.error(err);
    }
  }

  /** A canvas captureStream standing in for the webcam, so rVFC still drives us. */
  private async startDemoVideo(): Promise<void> {
    this.video.srcObject = createDemoStream();
    this.video.playsInline = true;
    this.video.muted = true;
    await startPlayback(this.video);
    this.videoAspect = (this.video.videoWidth || 640) / (this.video.videoHeight || 480);
  }

  private attachGovernor(): void {
    this.perf.onLowPower = (): void => {
      this.shell.setLowPowerToggle(true);
      this.renderer.setLowPower(true);
      this.applyCanvasSize();
      this.shell.toast('Phone was working too hard — dropped to low power mode.', true);
    };
  }

  private applySettings(s: Settings): void {
    if (!this.renderer) return;
    this.renderer.intensity = s.intensity / 100;
    // The mirror is a display decision. The landmark pipeline stays mirrored
    // either way; the renderer flips the camera frame and the palm-to-world
    // mapping together so they can never disagree.
    this.renderer.mirror = s.mirror;
    if (s.lowPower !== this.perf.lowPower) {
      this.perf.setLowPower(s.lowPower);
      this.renderer.setLowPower(s.lowPower);
      this.applyCanvasSize();
    }
    this.progress.save();
  }

  // ------------------------------------------------------------------ round ---

  private startRound(category: Category): void {
    this.category = category;
    this.round = this.deck.openRound(category, this.rng);

    // The quality tier is read here rather than applied the moment it changes.
    // Resizing the field mid-round would leave slots holding words that are no
    // longer drawn — or worse, bring back slots that were cleared — and the
    // word count is not what costs anything anyway. Particles and bloom are,
    // and those do change immediately.
    this.field.setAspect(this.renderer.screenAspect);
    this.field.begin(
      this.round,
      this.perf.lowPower ? FIELD.countLow : FIELD.count,
      this.layout,
    );
    this.renderer.glyphCount = this.field.glyphTotal;
    this.renderer.uploadGlyphs();
    this.field.glyphsDirty = false;
    this.renderer.respawnDisc();

    this.phase = Phase.Ready;
    this.readyLeft = ROUND.readySeconds;
    this.timeLeft = ROUND.seconds;
    this.score = 0;
    this.mistakes = 0;
    this.overFor = 0;
    this.collected.length = 0;
    this.rejected.length = 0;

    this.results.hide();
    this.shell.setPlayVisible(true);
    this.shell.setCategory(category.label);
    this.shell.placeGhost(this.progress.bestFor(category.id));
    this.shell.setScore(0, this.progress.bestFor(category.id));
    this.shell.setTime(ROUND.seconds, ROUND.seconds);
    this.shell.setReady(ROUND.readySeconds);
  }

  /**
   * @param switchCategory true for "try another category", false for "same one
   *   again". Replaying the same one is the common case after a near miss, and
   *   it has to be the one that keeps the ghost line meaningful.
   */
  private replay(switchCategory: boolean): void {
    // The card appears the instant the clock hits zero, and a finger already on
    // its way down to the screen must not skip past the words.
    if (this.overFor < RESULTS_SETTLE_SEC) return;
    const current = this.category;
    this.startRound(
      switchCategory || !current ? this.deck.pickCategory(this.rng, current?.id ?? null) : current,
    );
  }

  private finishRound(): void {
    this.phase = Phase.Over;
    this.overFor = 0;
    const category = this.category;
    if (!category) return;

    const best = this.progress.bestFor(category.id);
    const isRecord = this.progress.finishRound(category.id, this.score, this.mistakes);

    this.shell.setPlayVisible(false);
    this.results.show({
      categoryLabel: category.label,
      score: this.score,
      best,
      isRecord,
      collected: this.collected,
      rejected: this.rejected,
      streak: this.progress.streak,
      learnedCount: this.progress.learnedCount,
    });
  }

  /**
   * Lays one word's glyphs into the shared instance buffer, and blanks the rest
   * of that word's fixed-width region. An arrow property, so the closure is
   * created once at construction and never inside the frame loop.
   */
  private readonly layout = (slot: number, word: string, start: number): number => {
    const glyphs = this.renderer.glyphs;
    const n = this.renderer.atlas.layout(glyphs, start, FIELD.maxGlyphs, slot, word);
    for (let k = n; k < FIELD.maxGlyphs; k++) glyphs[(start + k) * 4] = -1;
    return n;
  };

  // -------------------------------------------------------------- detection ---

  /** Runs on the detection clock, at camera rate. Never inside the render loop. */
  private onDetect(tMs: number): void {
    // requestVideoFrameCallback drove this, so there is a new camera frame to
    // hand the GPU. Uploading here rather than every rendered frame skips the
    // duplicate upload on the ~50% of display frames with no new image.
    this.videoDirty = true;
    this.recognizer.update(this.tracker.hand, tMs);

    if (this.recognizer.collapsed) {
      // The collapse itself kicks the camera, whether or not it catches
      // anything — the gesture has to feel like it did something.
      this.renderer.setFlashColor(RGB.yellow);
      this.renderer.view.pulse(0.22 + 0.3 * this.recognizer.fistness);
    }
    // Only while a round is actually running. The recognizer keeps ticking
    // behind the results card — the well is still on screen there — and without
    // this gate it would keep throwing coaching toasts over the study screen.
    if (this.recognizer.spent && this.phase === Phase.Playing) {
      this.shell.toast('Held too long — the well spat everything back out.', true);
    }
  }

  // ------------------------------------------------------------------ frame ---

  private readonly loop = (nowMs: number): void => {
    requestAnimationFrame(this.loop);
    if (!this.running) return;

    // Low power caps the display rate at 30. Skipping here rather than in the
    // renderer keeps the skipped frames out of the frame-time average, so the
    // HUD reports 30 fps rather than a bimodal mess.
    if (this.perf.lowPower && nowMs - this.lastRenderMs < 32.4) return;
    this.lastRenderMs = nowMs;

    const dtMs = this.perf.beginFrame(nowMs);
    const dt = Math.min(0.05, dtMs / 1000);

    if (this.videoDirty) {
      this.renderer.video.upload(this.video);
      this.videoDirty = false;
    }

    // Landmarks stepped forward from the last detection to this display frame.
    this.tracker.predict(nowMs);
    this.step(dt);

    this.renderer.frame(dt, nowMs / 1000);

    this.perf.detectMs = this.tracker.detectMs;
    this.perf.detectHz = this.tracker.detectHz;
    this.perf.endFrame(performance.now());
    this.updateHud(nowMs);
  };

  /**
   * One simulation step: the well's geometry, the field, the events it raised,
   * and the round clock.
   */
  private step(dt: number): void {
    const renderer = this.renderer;
    const hand = this.tracker.hand;
    const rec = this.recognizer;
    const well = renderer.well;

    const engaged = hand.present && rec.state !== Well.Away;
    const paused = this.shell.settingsOpen || this.recorder.state === 'preview';

    // --- the well's geometry, all of it analog off fistness ---
    //
    // Hand size in world units is what ties the well to the hand rather than to
    // the screen: hold your hand closer and the mouth really is bigger. Clamped
    // at both ends so a hand at the lens cannot eat the whole field and a hand
    // across the room is still playable.
    const handWorld = clamp(
      hand.handSize * renderer.worldPerVideoY,
      FIELD.handWorldMin,
      FIELD.handWorldMax,
    );
    const reachR = clamp(
      handWorld * FIELD.horizonBase * FIELD.reachScale,
      FIELD.reachMin,
      FIELD.reachMax,
    );
    const spent = rec.state === Well.Spent;
    // THE ANALOG CONTROL, in one line: the mouth grows with the fist.
    const horizonR = spent
      ? 0
      : Math.min(
          handWorld * (FIELD.horizonBase + FIELD.horizonGain * rec.fistness),
          reachR * 0.55,
        );

    well.active = engaged;
    well.fistness = rec.fistness;
    well.collapse = rec.collapse01;
    well.reachR = reachR;
    well.horizonR = horizonR;
    // The lens is wider than the hole it surrounds and widens further through
    // the collapse. Its RADIUS is the only thing that changes — the shader does
    // the same work at every fist position.
    well.lensR = Math.max(horizonR, handWorld * 0.3) * (1.35 + 1.25 * rec.collapse01);

    if (engaged) {
      well.x = renderer.worldXFromVideo(hand.viewPalmX);
      well.y = renderer.worldYFromVideo(hand.viewPalmY);
    }
    // Eased rather than switched, so a dropped detection does not blink the
    // whole black hole out and back.
    const targetAlpha = engaged ? 1 : 0;
    well.alpha += (targetAlpha - well.alpha) * (1 - Math.exp(-dt * (engaged ? 12 : 6)));
    if (well.alpha < 0.003) well.alpha = 0;

    // --- the field ---
    const input = this.wellInput;
    input.active = engaged && !paused;
    input.x = well.x;
    input.y = well.y;
    input.horizonR = horizonR;
    input.reachR = reachR;
    input.pullScale = spent ? -0.55 : FIELD.pullBase + FIELD.pullGain * rec.fistness;
    input.judging = this.phase === Phase.Playing && rec.swallowing && !paused;

    this.field.update(dt, input, this.layout);
    if (this.field.glyphsDirty) {
      this.renderer.uploadGlyphs();
      this.field.glyphsDirty = false;
    }
    this.field.packState(this.renderer.wordState, FIELD.maxWords);
    this.drainEvents();

    // --- the clock ---
    this.tickClock(dt, hand.present, paused);
    this.shell.setEmptyState(!hand.present && !this.results.visible);
    this.updateHint(hand.present, rec);
  }

  private readonly wellInput = {
    active: false,
    x: 0,
    y: 0,
    horizonR: 0,
    reachR: 0.8,
    pullScale: 0,
    judging: false,
  };

  private drainEvents(): void {
    const field = this.field;
    if (field.eventCount === 0) return;
    const renderer = this.renderer;

    for (let e = 0; e < field.eventCount; e++) {
      const slot = field.eventSlot[e]!;
      const entry = field.entries[slot];
      if (!entry) continue;
      const x = field.posX[slot]!;
      const y = field.posY[slot]!;

      if (field.eventKind[e] === Event.Swallowed) {
        this.score++;
        this.collected.push(entry);
        this.progress.collect(entry.word);
        renderer.pop(x, y, Pop.Swallow);
        renderer.setFlashColor(RGB.yellow);
        renderer.view.pulse(0.12);
      } else {
        this.mistakes++;
        this.timeLeft = Math.max(0, this.timeLeft - ROUND.penaltySec);
        this.rejected.push(entry);
        renderer.pop(x, y, Pop.Reject);
        renderer.setFlashColor(RGB.magenta);
        renderer.view.pulse(0.34);
        this.shell.flashPenalty();
        // Named once per round, as a teaching moment. Every time would be
        // nagging, and the magenta already says it without any text at all.
        if (this.mistakes === 1) {
          this.shell.toast(`${this.shell.nextRejectLine()} -${ROUND.penaltySec}s`, true);
        }
      }
    }
    field.eventCount = 0;
    if (this.category) this.shell.setScore(this.score, this.progress.bestFor(this.category.id));
  }

  private tickClock(dt: number, handPresent: boolean, paused: boolean): void {
    if (paused) return;

    if (this.phase === Phase.Ready) {
      // The countdown waits for a hand. Nobody should lose two seconds of a
      // thirty second round to getting their hand into frame.
      if (!handPresent) return;
      this.readyLeft -= dt;
      this.shell.setReady(Math.max(1, Math.ceil(this.readyLeft)));
      if (this.readyLeft <= 0) {
        this.phase = Phase.Playing;
        this.shell.setReady(0);
      }
      return;
    }

    if (this.phase === Phase.Playing) {
      this.timeLeft -= dt;
      this.shell.setTime(this.timeLeft, ROUND.seconds);
      if (this.timeLeft <= 0) {
        this.timeLeft = 0;
        this.finishRound();
      }
      return;
    }

    this.overFor += dt;
  }

  private updateHint(handPresent: boolean, rec: VacuumRecognizer): void {
    if (this.results.visible) return;
    if (!handPresent) {
      this.shell.setHint('');
      return;
    }
    if (rec.state === Well.Away) this.shell.setHint('Open your palm to start the vortex');
    else if (rec.state === Well.Spent) this.shell.setHint('Open your hand — the well is full');
    else if (this.phase === Phase.Ready) this.shell.setHint('Steer with your palm');
    else if (rec.fistness > FIST.collapseOn) this.shell.setHint('Swallowing');
    else this.shell.setHint('Close your fist to swallow');
  }

  // ----------------------------------------------------------------- canvas ---

  private applyCanvasSize(): void {
    if (this.framed) {
      const low = this.perf.lowPower;
      this.renderer.resize(
        low ? RECORD.widthLow : RECORD.width,
        low ? RECORD.heightLow : RECORD.height,
      );
    } else {
      // Capped device pixel ratio. A 3x phone panel at full resolution is nine
      // times the fill cost of 1x for a difference nobody can see at arm's
      // length, and the lens pass is per-pixel.
      const cap = this.perf.lowPower ? 1.25 : 2;
      const dpr = Math.min(window.devicePixelRatio || 1, cap);
      this.renderer.resize(window.innerWidth * dpr, window.innerHeight * dpr);
    }
    this.renderer.setVideoAspect(this.videoAspect);
    this.field.setAspect(this.renderer.screenAspect);
  }

  private setFraming(on: boolean): void {
    this.framed = on;
    this.canvas.classList.toggle('framed', on);
    this.applyCanvasSize();
  }

  private readonly onResize = (): void => {
    if (this.recorder?.framing) return;
    this.applyCanvasSize();
  };

  private readonly onKey = (e: KeyboardEvent): void => {
    if (e.key === 'd' || e.key === 'D') this.hud.toggle();
    else if (e.key === 'Escape' && this.shell.settingsOpen) this.shell.toggleSettings(false);
  };

  private updateHud(nowMs: number): void {
    if (!this.hud.visible) return;
    const hand = this.tracker.hand;
    this.hud.update(
      this.perf,
      {
        drawCalls: this.renderer.drawCalls,
        particles: this.renderer.particlesDrawn,
        glyphs: this.renderer.glyphsDrawn,
        words: this.field.count,
        hand: hand.present,
        delegate: this.tracker.delegate,
        state: this.recognizer.stateName,
        fistness: this.recognizer.fistness,
        rawFistness: this.recognizer.rawFistness,
        tipDistance: hand.tipDistance,
        horizonR: this.renderer.well.horizonR,
        reachR: this.renderer.well.reachR,
        renderer: this.renderer.caps.renderer,
      },
      nowMs,
    );
  }
}

function clamp(v: number, lo: number, hi: number): number {
  return v < lo ? lo : v > hi ? hi : v;
}

function nextFrame(): Promise<void> {
  return new Promise((resolve) => requestAnimationFrame(() => resolve()));
}

import type { Settings } from './progress';

/**
 * Failure microcopy. Every one of these is about the vacuum, never about the
 * person using it — the joke is that the machine is fussy, not that somebody's
 * English is wrong. Nobody at a language camp needs a computer being clever
 * about their mistakes.
 */
const REJECT_LINES = [
  'Wrong shelf! The vacuum spat it out.',
  'Not that one — salah kategori.',
  'Nope. Back out it goes.',
  'The vacuum has standards.',
  'Rejected. Try the other ones.',
];

const el = <T extends HTMLElement>(id: string): T => {
  const node = document.getElementById(id);
  if (!node) throw new Error(`missing element #${id}`);
  return node as T;
};

/**
 * Every piece of DOM the app touches, behind one object.
 *
 * Only three things update per frame — the timer bar, the score bar and the
 * counter — and all three are a transform or a textContent write, both of which
 * stay off the layout path. Every one is guarded by a cached previous value, so
 * an unchanged frame costs a comparison.
 */
export class Shell {
  onSettingsChange: ((settings: Settings) => void) | null = null;
  onStart: (() => void) | null = null;
  onRetry: (() => void) | null = null;

  private readonly explainer = el('explainer');
  private readonly explainerFoot = el('explainer-foot');
  private readonly loading = el('loading');
  private readonly loadingMsg = el('loading-msg');
  private readonly fatal = el('fatal');
  private readonly fatalMsg = el('fatal-msg');
  private readonly settingsPanel = el('settings');
  private readonly emptyState = el('empty-state');
  private readonly play = el('play');

  private readonly score = el('score');
  private readonly scoreFill = el('score-fill');
  private readonly ghost = el('ghost');
  private readonly ghostLabel = el('ghost-label');
  private readonly timerFill = el('timer-fill');
  private readonly timerValue = el('timer-value');
  private readonly targetLabel = el('target-label');
  private readonly hint = el('hint');
  private readonly toastEl = el('toast');
  private readonly deckInfo = el('deck-info');
  private readonly ready = el('ready');
  private readonly readyNum = el('ready-num');

  private readonly optMirror = el<HTMLInputElement>('opt-mirror');
  private readonly optLowPower = el<HTMLInputElement>('opt-lowpower');
  private readonly optIntensity = el<HTMLInputElement>('opt-intensity');
  private readonly intensityValue = el('intensity-value');

  /**
   * All 101 scale transforms, built once.
   *
   * The two bars update every frame while a round is running, and building
   * `scaleX(0.37)` per frame would mean a small string allocation on the frame
   * path forever. A lookup table costs 101 strings once and nothing after that.
   */
  private readonly scaleX: string[] = Array.from(
    { length: 101 },
    (_, i) => `scaleX(${i / 100})`,
  );

  private lastEmpty: boolean | null = null;
  private lastScore = -1;
  private lastFill = -1;
  private lastTimer = -1;
  private lastSeconds = -1;
  private lastHint = '';
  private lastAhead = false;
  private toastTimer: ReturnType<typeof setTimeout> | null = null;
  private rejectIndex = 0;

  constructor(private readonly settings: Settings) {
    el('start-btn').addEventListener('click', () => this.onStart?.());
    el('fatal-retry').addEventListener('click', () => this.onRetry?.());
    el('settings-btn').addEventListener('click', () => this.toggleSettings(true));
    el('settings-close').addEventListener('click', () => this.toggleSettings(false));
    this.settingsPanel.addEventListener('click', (e) => {
      if (e.target === this.settingsPanel) this.toggleSettings(false);
    });

    this.optMirror.checked = settings.mirror;
    this.optLowPower.checked = settings.lowPower;
    this.optIntensity.value = String(settings.intensity);
    this.intensityValue.textContent = `${settings.intensity}%`;

    const push = (): void => {
      this.settings.mirror = this.optMirror.checked;
      this.settings.lowPower = this.optLowPower.checked;
      this.settings.intensity = Number(this.optIntensity.value);
      this.intensityValue.textContent = `${this.settings.intensity}%`;
      this.onSettingsChange?.(this.settings);
    };
    for (const input of [this.optMirror, this.optLowPower]) {
      input.addEventListener('change', push);
    }
    this.optIntensity.addEventListener('input', push);
  }

  // ---------------------------------------------------------------- screens ---

  showExplainer(note: string): void {
    this.explainerFoot.textContent = note;
    this.explainer.hidden = false;
  }

  hideExplainer(): void {
    this.explainer.hidden = true;
  }

  showLoading(msg: string): void {
    this.loadingMsg.textContent = msg;
    this.loading.hidden = false;
  }

  hideLoading(): void {
    this.loading.hidden = true;
  }

  showFatal(msg: string): void {
    this.loading.hidden = true;
    this.explainer.hidden = true;
    this.fatalMsg.textContent = msg;
    this.fatal.hidden = false;
  }

  toggleSettings(open: boolean): void {
    this.settingsPanel.hidden = !open;
  }

  get settingsOpen(): boolean {
    return !this.settingsPanel.hidden;
  }

  setDeckInfo(text: string): void {
    this.deckInfo.textContent = text;
  }

  setLowPowerToggle(on: boolean): void {
    this.optLowPower.checked = on;
    this.settings.lowPower = on;
  }

  /** Shows or hides the whole in-play layer, so the results card gets the screen. */
  setPlayVisible(show: boolean): void {
    this.play.hidden = !show;
  }

  // ------------------------------------------------------------------ round ---

  /** The 3-2-1 before the clock starts. Pass 0 to hide it. */
  setReady(count: number): void {
    if (count <= 0) {
      this.ready.hidden = true;
      return;
    }
    this.ready.hidden = false;
    this.readyNum.textContent = String(count);
  }

  setCategory(label: string): void {
    this.targetLabel.textContent = label;
  }

  /**
   * The counter, and the ghost target line.
   *
   * The track is scaled to the personal best, so the ghost tick sits where the
   * best sits and the fill is literally a race against it. With no best yet the
   * track falls back to a nominal ten, which is about a first honest round.
   */
  setScore(score: number, best: number): void {
    if (score !== this.lastScore) {
      this.lastScore = score;
      this.score.textContent = String(score);
    }

    const scale = Math.max(best, 10);
    const fill = Math.round(Math.min(1, score / scale) * 100);
    if (fill !== this.lastFill) {
      this.lastFill = fill;
      this.scoreFill.style.transform = this.scaleX[fill]!;
    }

    const ahead = best > 0 && score > best;
    if (ahead !== this.lastAhead) {
      this.lastAhead = ahead;
      this.scoreFill.classList.toggle('ahead', ahead);
      this.score.classList.toggle('ahead', ahead);
      this.ghostLabel.textContent = ahead ? 'NEW BEST' : `BEST ${best}`;
    }
  }

  /** Called once when a round opens, since the ghost only moves between rounds. */
  placeGhost(best: number): void {
    const scale = Math.max(best, 10);
    this.ghost.hidden = best <= 0;
    this.ghost.style.left = `${Math.min(100, (best / scale) * 100)}%`;
    this.ghostLabel.textContent = best > 0 ? `BEST ${best}` : 'NO BEST YET';
    this.lastAhead = false;
    this.lastFill = -1;
    this.lastScore = -1;
    this.scoreFill.classList.remove('ahead');
    this.score.classList.remove('ahead');
  }

  setTime(remaining: number, total: number): void {
    const q = Math.round(Math.max(0, Math.min(1, remaining / total)) * 100);
    if (q !== this.lastTimer) {
      this.lastTimer = q;
      this.timerFill.style.transform = this.scaleX[q]!;
      this.timerFill.classList.toggle('low', remaining <= 5);
    }
    const s = Math.max(0, Math.ceil(remaining));
    if (s !== this.lastSeconds) {
      this.lastSeconds = s;
      this.timerValue.textContent = `${s}s`;
    }
  }

  /** Restarts the penalty animation even if it is already running. */
  flashPenalty(): void {
    const bar = this.timerFill.parentElement;
    if (!bar) return;
    bar.classList.remove('penalty');
    void bar.offsetWidth;
    bar.classList.add('penalty');
  }

  setHint(text: string): void {
    if (text === this.lastHint) return;
    this.lastHint = text;
    this.hint.textContent = text;
  }

  setEmptyState(show: boolean): void {
    if (show === this.lastEmpty) return;
    this.lastEmpty = show;
    this.emptyState.hidden = !show;
  }

  nextRejectLine(): string {
    const line = REJECT_LINES[this.rejectIndex % REJECT_LINES.length]!;
    this.rejectIndex++;
    return line;
  }

  toast(text: string, warn = false): void {
    this.toastEl.textContent = text;
    this.toastEl.className = warn ? 'toast warn' : 'toast';
    this.toastEl.hidden = false;
    if (this.toastTimer !== null) clearTimeout(this.toastTimer);
    this.toastTimer = setTimeout(() => {
      this.toastEl.hidden = true;
    }, 3000);
  }
}

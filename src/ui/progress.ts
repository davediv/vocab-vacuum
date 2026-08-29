import { STORAGE_KEY } from '../config';

export interface Settings {
  mirror: boolean;
  lowPower: boolean;
  /** Effect intensity as a percentage, 40-150. */
  intensity: number;
}

interface Saved {
  /** Consecutive clean rounds — rounds finished without swallowing a wrong word. */
  streak: number;
  bestStreak: number;
  /** Best score per category id. The ghost line is drawn from this. */
  bests: Record<string, number>;
  /** Total words collected, ever. */
  collected: number;
  /** Distinct words collected at least once. This is the real progress number. */
  learned: string[];
  settings: Settings;
}

const DEFAULT_SETTINGS: Settings = { mirror: true, lowPower: false, intensity: 100 };

/**
 * Streak, personal bests, and what has actually been learned — one localStorage
 * key, written on change rather than on a timer.
 *
 * Storage can throw: private mode, a full quota, a locked-down school device.
 * None of that is worth losing a session over, so every access is guarded and
 * the app simply runs without persistence if it has to.
 */
export class Progress {
  streak = 0;
  bestStreak = 0;
  collected = 0;
  readonly settings: Settings = { ...DEFAULT_SETTINGS };

  private bests: Record<string, number> = {};
  private learned = new Set<string>();

  constructor() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const saved = JSON.parse(raw) as Partial<Saved>;
      this.streak = num(saved.streak, 0);
      this.bestStreak = num(saved.bestStreak, 0);
      this.collected = num(saved.collected, 0);
      if (saved.bests && typeof saved.bests === 'object') {
        for (const [k, v] of Object.entries(saved.bests)) {
          if (typeof v === 'number' && Number.isFinite(v)) this.bests[k] = v;
        }
      }
      if (Array.isArray(saved.learned)) {
        for (const w of saved.learned) if (typeof w === 'string') this.learned.add(w);
      }
      Object.assign(this.settings, saved.settings ?? {});
      this.settings.intensity = Math.max(40, Math.min(150, num(this.settings.intensity, 100)));
      this.settings.mirror = saved.settings?.mirror !== false;
      this.settings.lowPower = saved.settings?.lowPower === true;
    } catch {
      // Unreadable or unavailable. Defaults stand.
    }
  }

  bestFor(categoryId: string): number {
    return this.bests[categoryId] ?? 0;
  }

  get learnedCount(): number {
    return this.learned.size;
  }

  /** Records one collected word. Called per swallow, so it stays cheap. */
  collect(word: string): void {
    this.collected++;
    this.learned.add(word.toLowerCase());
  }

  /**
   * Closes out a round.
   *
   * @returns true when this round set a new personal best for the category.
   */
  finishRound(categoryId: string, score: number, mistakes: number): boolean {
    const previous = this.bestFor(categoryId);
    const record = score > previous;
    if (record) this.bests[categoryId] = score;

    if (mistakes === 0 && score > 0) {
      this.streak++;
      if (this.streak > this.bestStreak) this.bestStreak = this.streak;
    } else if (mistakes > 0) {
      this.streak = 0;
    }

    this.save();
    return record;
  }

  save(): void {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          streak: this.streak,
          bestStreak: this.bestStreak,
          bests: this.bests,
          collected: this.collected,
          // Bounded so a year of daily use cannot grow the key without limit.
          // The tail is the oldest, and the count is what anyone looks at.
          learned: Array.from(this.learned).slice(-600),
          settings: this.settings,
        } satisfies Saved),
      );
    } catch {
      // Nothing to be done, and nothing worth interrupting the session for.
    }
  }
}

function num(v: unknown, fallback: number): number {
  return typeof v === 'number' && Number.isFinite(v) ? v : fallback;
}

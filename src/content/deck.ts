import type { Rng } from '../filters';
import bundled from '../vocab_vacuum/categories.json';

export interface WordEntry {
  readonly word: string;
  readonly meaning: string;
  /** Which category this copy came from. */
  readonly category: string;
}

export interface Category {
  readonly id: string;
  readonly label: string;
  readonly words: readonly WordEntry[];
}

interface CategoryFile {
  name?: string;
  note?: string;
  categories?: unknown;
}

/** Longest word the sprite layout will lay out. Anything longer is dropped. */
const MAX_WORD_LENGTH = 14;
/** A category with fewer than this cannot fill a round on its own. */
const MIN_WORDS = 8;

/**
 * Loads the word list.
 *
 * The bundled list is compiled in, so the app always has something to teach
 * with no network at all and no extra request on startup.
 *
 * A tutor who cannot rebuild can drop their own JSON next to index.html and
 * open the app with `?words` — or `?words=classB.json` to pick between several.
 * It is opt-in rather than a probe on every load, so nobody ever sees a 404 in
 * the console for a file they were never expected to have.
 */
export async function loadDeck(): Promise<Deck> {
  let file: CategoryFile = bundled;
  let source = 'built in';

  const param = new URLSearchParams(window.location.search).get('words');
  if (param !== null) {
    const name = param || 'words.json';
    try {
      const url = new URL(name, `${window.location.origin}${import.meta.env.BASE_URL}`);
      const res = await fetch(url, { cache: 'no-cache' });
      if (!res.ok) throw new Error(String(res.status));
      const override = (await res.json()) as CategoryFile;
      if (parse(override).length >= 2) {
        file = override;
        source = name;
      } else {
        console.warn(`[deck] ${name} has fewer than two usable categories; keeping the built-in list`);
      }
    } catch (err) {
      console.warn(
        `[deck] could not load ${name} (${(err as Error).message}); using the built-in list`,
      );
    }
  }

  const categories = parse(file);
  if (categories.length < 2) {
    throw new Error('The word list needs at least two categories to play — one to collect and one to avoid.');
  }
  return new Deck(categories, file.name ?? 'word list', source);
}

/**
 * Validates and normalizes the file. A tutor editing JSON by hand will make
 * typos, and one bad row must not take the app down — bad rows are dropped with
 * a console warning naming the row.
 */
export function parse(file: CategoryFile): Category[] {
  const rows = Array.isArray(file.categories) ? file.categories : [];
  const out: Category[] = [];
  const seenIds = new Set<string>();

  for (let i = 0; i < rows.length; i++) {
    const row = rows[i] as Partial<Category> | null;
    const id = typeof row?.id === 'string' ? row.id.trim().toLowerCase() : '';
    if (!id) {
      console.warn(`[deck] category ${i}: missing "id", skipped`);
      continue;
    }
    if (seenIds.has(id)) {
      console.warn(`[deck] category "${id}" appears twice; the second one is skipped`);
      continue;
    }

    const label = (typeof row?.label === 'string' && row.label.trim()) || id.toUpperCase();
    const words: WordEntry[] = [];
    const seenWords = new Set<string>();
    const src = Array.isArray(row?.words) ? row.words : [];

    for (const raw of src) {
      const entry = raw as Partial<WordEntry> | null;
      const word = typeof entry?.word === 'string' ? entry.word.trim() : '';
      const meaning = typeof entry?.meaning === 'string' ? entry.meaning.trim() : '';
      if (!word) continue;
      if (word.length > MAX_WORD_LENGTH) {
        console.warn(`[deck] "${word}" is longer than ${MAX_WORD_LENGTH} letters, skipped`);
        continue;
      }
      const key = word.toLowerCase();
      if (seenWords.has(key)) continue;
      seenWords.add(key);
      // A word with no meaning still plays, it just teaches less. Dropping it
      // would be a worse trade for a tutor mid-edit than showing it bare.
      words.push({ word, meaning, category: id });
    }

    if (words.length < MIN_WORDS) {
      console.warn(`[deck] category "${id}" has only ${words.length} usable words, skipped`);
      continue;
    }
    seenIds.add(id);
    out.push({ id, label, words });
  }
  return out;
}

/**
 * The loaded word list, and the source of every round.
 *
 * The one job that is not obvious: a word may legitimately appear in more than
 * one category — `chicken` is both FOOD and ANIMALS, `injury` is both SPORTS
 * and HEALTH. When FOOD is the target, an ANIMALS `chicken` must never be
 * spawned as a distractor, because rejecting it would be punishing the user
 * for being right. Distractors are filtered against the target's own word set,
 * by spelling, every round.
 */
export class Deck {
  constructor(
    readonly categories: readonly Category[],
    readonly name: string,
    readonly source: string,
  ) {}

  get wordCount(): number {
    let n = 0;
    for (const c of this.categories) n += c.words.length;
    return n;
  }

  /**
   * Picks a category, never the same one twice running.
   *
   * Chosen by index among the eligible ones rather than by retrying a random
   * pick. Retrying is the obvious way to write this and it is wrong in exactly
   * the case that matters: with only two categories, the retry loop terminates
   * on the avoided one often enough to be noticed.
   */
  pickCategory(rng: Rng, avoid: string | null): Category {
    const n = this.categories.length;
    if (n === 1 || avoid === null) return this.categories[rng.int(n)]!;

    const skip = this.categories.findIndex((c) => c.id === avoid);
    if (skip < 0) return this.categories[rng.int(n)]!;

    const pick = rng.int(n - 1);
    return this.categories[pick < skip ? pick : pick + 1]!;
  }

  /** Builds the draw pools for one round. */
  openRound(target: Category, rng: Rng): RoundDeck {
    const forbidden = new Set<string>();
    for (const w of target.words) forbidden.add(w.word.toLowerCase());

    const distractors: WordEntry[] = [];
    for (const c of this.categories) {
      if (c.id === target.id) continue;
      for (const w of c.words) {
        if (forbidden.has(w.word.toLowerCase())) continue;
        distractors.push(w);
      }
    }
    return new RoundDeck(target, distractors, rng);
  }
}

/**
 * One round's worth of draws.
 *
 * Both pools are shuffled once and then walked in order, reshuffling when they
 * run out. That is not the same as picking at random each time: a random pick
 * repeats words while others never appear, and over a 30 second round the
 * repeats are very visible on screen. Walking a shuffled pool guarantees every
 * word gets its turn before any word gets a second one.
 *
 * The shuffles happen at round start, never during play.
 */
export class RoundDeck {
  private readonly targets: WordEntry[];
  private readonly distractors: WordEntry[];
  private ti = 0;
  private di = 0;

  constructor(
    readonly category: Category,
    distractors: WordEntry[],
    private readonly rng: Rng,
  ) {
    this.targets = shuffle(target(category), rng);
    this.distractors = shuffle(distractors, rng);
  }

  /** @param wantTarget true for a word that should be collected. */
  next(wantTarget: boolean): WordEntry {
    if (wantTarget || this.distractors.length === 0) {
      if (this.ti >= this.targets.length) {
        reshuffle(this.targets, this.rng);
        this.ti = 0;
      }
      return this.targets[this.ti++]!;
    }
    if (this.di >= this.distractors.length) {
      reshuffle(this.distractors, this.rng);
      this.di = 0;
    }
    return this.distractors[this.di++]!;
  }

  isTarget(entry: WordEntry): boolean {
    return entry.category === this.category.id;
  }
}

function target(category: Category): WordEntry[] {
  return category.words.slice();
}

function shuffle(items: WordEntry[], rng: Rng): WordEntry[] {
  reshuffle(items, rng);
  return items;
}

/** Fisher-Yates, in place. */
function reshuffle(items: WordEntry[], rng: Rng): void {
  for (let i = items.length - 1; i > 0; i--) {
    const j = rng.int(i + 1);
    const tmp = items[i]!;
    items[i] = items[j]!;
    items[j] = tmp;
  }
}

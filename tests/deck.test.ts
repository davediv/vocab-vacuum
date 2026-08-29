import { describe, expect, it, vi } from 'vitest';
import bundled from '../src/vocab_vacuum/categories.json';
import { Deck, parse, type Category } from '../src/content/deck';
import { Rng } from '../src/filters';

const rng = (): Rng => new Rng(0xbeef);

describe('the bundled word list', () => {
  const categories = parse(bundled);

  it('loads twenty categories', () => {
    expect(categories.length).toBe(20);
  });

  it('gives every category between 15 and 25 words', () => {
    for (const c of categories) {
      expect(c.words.length, c.id).toBeGreaterThanOrEqual(15);
      expect(c.words.length, c.id).toBeLessThanOrEqual(25);
    }
  });

  it('gives every word a meaning worth reading on the results card', () => {
    for (const c of categories) {
      for (const w of c.words) {
        expect(w.meaning.length, `${c.id}/${w.word}`).toBeGreaterThan(8);
      }
    }
  });

  it('keeps every word inside the sprite layout budget', () => {
    for (const c of categories) {
      for (const w of c.words) {
        expect(w.word.length, `${c.id}/${w.word}`).toBeLessThanOrEqual(14);
      }
    }
  });
});

describe('parsing a tutor-edited file', () => {
  it('drops a bad row without taking the rest of the list down', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const out = parse({
      categories: [
        {
          id: 'ok',
          label: 'OK',
          words: [
            ...Array.from({ length: 9 }, (_, i) => ({ word: `w${i}`, meaning: 'a word' })),
            { word: 'thisoneiswaytoolongtofit', meaning: 'dropped' },
            { meaning: 'no word at all' },
          ],
        },
      ],
    });
    warn.mockRestore();
    expect(out.length).toBe(1);
    expect(out[0]!.words.length).toBe(9);
  });

  it('skips a category too small to fill a round', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const out = parse({
      categories: [{ id: 'tiny', words: [{ word: 'one', meaning: 'just the one' }] }],
    });
    warn.mockRestore();
    expect(out.length).toBe(0);
  });

  it('survives a file that is not shaped like a word list at all', () => {
    expect(parse({}).length).toBe(0);
    expect(parse({ categories: 'nope' as unknown as [] }).length).toBe(0);
  });
});

describe('round composition', () => {
  /**
   * The rule that matters most, and the one nobody would think to check.
   *
   * `chicken` is in FOOD and in ANIMALS. `injury` is in SPORTS and in HEALTH.
   * If a FOOD round spawned the ANIMALS copy of `chicken` as a distractor, the
   * player would be penalised for correctly identifying a food word — and would
   * have no way to know why.
   */
  it('never offers a distractor that also belongs to the target category', () => {
    const categories = parse(bundled);
    const deck = new Deck(categories, 'test', 'test');

    for (const target of categories) {
      const own = new Set(target.words.map((w) => w.word.toLowerCase()));
      const round = deck.openRound(target, rng());
      for (let i = 0; i < 500; i++) {
        const entry = round.next(false);
        expect(round.isTarget(entry), `${target.id} drew ${entry.word}`).toBe(false);
        expect(own.has(entry.word.toLowerCase()), `${target.id} drew ${entry.word}`).toBe(false);
      }
    }
  });

  it('actually has words that appear in two categories, so the rule is doing work', () => {
    const categories = parse(bundled);
    const seen = new Map<string, string[]>();
    for (const c of categories) {
      for (const w of c.words) {
        const key = w.word.toLowerCase();
        const list = seen.get(key) ?? [];
        list.push(c.id);
        seen.set(key, list);
      }
    }
    const shared = [...seen.entries()].filter(([, ids]) => ids.length > 1);
    expect(shared.length).toBeGreaterThan(0);
  });

  it('marks every target draw as a target', () => {
    const categories = parse(bundled);
    const deck = new Deck(categories, 'test', 'test');
    const target = categories[0]!;
    const round = deck.openRound(target, rng());
    for (let i = 0; i < 200; i++) {
      expect(round.isTarget(round.next(true))).toBe(true);
    }
  });

  it('walks a shuffled pool, so every word appears before any word repeats', () => {
    const categories = parse(bundled);
    const deck = new Deck(categories, 'test', 'test');
    const target = categories[0]!;
    const round = deck.openRound(target, rng());

    const seen = new Set<string>();
    for (let i = 0; i < target.words.length; i++) {
      const w = round.next(true).word;
      expect(seen.has(w)).toBe(false);
      seen.add(w);
    }
    expect(seen.size).toBe(target.words.length);
  });

  it('falls back to target words when there is nothing else to draw from', () => {
    const only: Category[] = [
      {
        id: 'solo',
        label: 'SOLO',
        words: Array.from({ length: 10 }, (_, i) => ({
          word: `w${i}`,
          meaning: 'm',
          category: 'solo',
        })),
      },
    ];
    const deck = new Deck(only, 'test', 'test');
    const round = deck.openRound(only[0]!, rng());
    expect(round.next(false).category).toBe('solo');
  });
});

describe('category rotation', () => {
  it('never picks the category that just finished', () => {
    const categories = parse(bundled);
    const deck = new Deck(categories, 'test', 'test');
    const r = rng();
    let previous: string | null = null;
    for (let i = 0; i < 200; i++) {
      const next = deck.pickCategory(r, previous);
      expect(next.id).not.toBe(previous);
      previous = next.id;
    }
  });

  it('returns the only category there is rather than failing', () => {
    const one = parse(bundled).slice(0, 1);
    const deck = new Deck(one, 'test', 'test');
    expect(deck.pickCategory(rng(), one[0]!.id).id).toBe(one[0]!.id);
  });
});

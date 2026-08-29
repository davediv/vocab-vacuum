import type { WordEntry } from '../content/deck';

export interface RoundSummary {
  categoryLabel: string;
  score: number;
  best: number;
  isRecord: boolean;
  /** Every word swallowed this round, in the order it went in. */
  collected: readonly WordEntry[];
  /** Every wrong word that hit the well and bounced. */
  rejected: readonly WordEntry[];
  streak: number;
  learnedCount: number;
}

const el = <T extends HTMLElement>(id: string): T => {
  const node = document.getElementById(id);
  if (!node) throw new Error(`missing element #${id}`);
  return node as T;
};

/**
 * The post-round card.
 *
 * THIS SCREEN IS THE POINT OF THE APP. The thirty seconds before it are how the
 * words got somebody's attention; this is where they are actually studied. So
 * it is not a score popup with a replay button — it is a word list with the
 * score at the top, the replay button sits below the whole list rather than
 * beside the score, and nothing here is on a timer.
 *
 * The rejected words get their own section on purpose. Knowing that `chicken`
 * is FOOD is half of it; knowing that `helmet` is not is the other half, and
 * the round just taught that the expensive way.
 *
 * Everything is built with createElement and textContent rather than innerHTML.
 * The word list comes from a JSON file a tutor is invited to edit by hand, and
 * that file must never be able to inject markup into the page.
 */
export class Results {
  onReplay: (() => void) | null = null;
  onNextCategory: (() => void) | null = null;

  private readonly root = el('results');
  private readonly score = el('results-score');
  private readonly headline = el('results-headline');
  private readonly sub = el('results-sub');
  private readonly list = el('results-list');
  private readonly missed = el('results-missed');
  private readonly missedList = el('results-missed-list');
  private readonly foot = el('results-foot');
  private readonly scroll = el('results-scroll');

  constructor() {
    el('results-replay').addEventListener('click', () => this.onReplay?.());
    el('results-next').addEventListener('click', () => this.onNextCategory?.());
  }

  get visible(): boolean {
    return !this.root.hidden;
  }

  show(summary: RoundSummary): void {
    this.score.textContent = String(summary.score);
    this.score.classList.toggle('record', summary.isRecord);

    this.headline.textContent = summary.isRecord
      ? `New best in ${summary.categoryLabel}!`
      : summary.score === 0
        ? `No ${summary.categoryLabel} words collected`
        : `${summary.categoryLabel} words collected`;

    // "Beat your old best of 0" is technically true and reads like a bug, so a
    // first score gets its own line.
    this.sub.textContent =
      summary.best <= 0
        ? 'That is your first score in this category. The bar to beat is set.'
        : summary.isRecord
          ? `Beat your old best of ${summary.best}. Mantap!`
          : `Your best is ${summary.best}.`;

    this.fill(this.list, summary.collected, true);

    const hasMissed = summary.rejected.length > 0;
    this.missed.hidden = !hasMissed;
    if (hasMissed) this.fill(this.missedList, summary.rejected, false);

    const bits: string[] = [];
    bits.push(`${summary.learnedCount} different words collected all-time`);
    if (summary.streak > 1) bits.push(`${summary.streak} clean rounds in a row`);
    this.foot.textContent = bits.join(' · ');

    this.root.hidden = false;
    this.scroll.scrollTop = 0;
    // Any toast still up belongs to the round that just ended, and it would
    // land on top of the word list.
    const toast = document.getElementById('toast');
    if (toast) toast.hidden = true;
  }

  hide(): void {
    this.root.hidden = true;
  }

  /**
   * Rebuilds one list. Runs once per round, never during play.
   *
   * Duplicates are folded together with a count rather than repeated — the same
   * word swallowed three times is one thing to study, and three identical rows
   * make the list look longer than the round actually was.
   */
  private fill(target: HTMLElement, words: readonly WordEntry[], showMeaning: boolean): void {
    target.textContent = '';
    if (words.length === 0) {
      const empty = document.createElement('p');
      empty.className = 'results-empty';
      empty.textContent = 'Nothing this time. Open your palm wider and steer the well.';
      target.append(empty);
      return;
    }

    const counts = new Map<string, number>();
    const order: WordEntry[] = [];
    for (const w of words) {
      const key = w.word.toLowerCase();
      const seen = counts.get(key);
      if (seen === undefined) {
        counts.set(key, 1);
        order.push(w);
      } else {
        counts.set(key, seen + 1);
      }
    }

    const frag = document.createDocumentFragment();
    for (const entry of order) {
      const row = document.createElement('li');
      row.className = 'word-row';

      const term = document.createElement('span');
      term.className = 'word-term';
      term.textContent = entry.word;
      row.append(term);

      const n = counts.get(entry.word.toLowerCase()) ?? 1;
      if (n > 1) {
        const tally = document.createElement('span');
        tally.className = 'word-tally';
        tally.textContent = `x${n}`;
        row.append(tally);
      }

      if (showMeaning && entry.meaning) {
        const meaning = document.createElement('span');
        meaning.className = 'word-meaning';
        meaning.textContent = entry.meaning;
        row.append(meaning);
      } else if (!showMeaning) {
        const from = document.createElement('span');
        from.className = 'word-meaning';
        from.textContent = `that one is ${entry.category}`;
        row.append(from);
      }

      frag.append(row);
    }
    target.append(frag);
  }
}

import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

/**
 * AC-15 (tracking-board-list-tabs): the board is a list, so no drag-and-drop remains under
 * `features/tracking`, nor the deleted `useCardDrag` / `BoardColumn`. Scans every `.ts`/`.tsx`
 * (tests included) except this file, which names the needles.
 */
const ROOT = dirname(fileURLToPath(import.meta.url));
const THIS_FILE = fileURLToPath(import.meta.url);
const NEEDLE = /draggable|onDrag\w*|onDrop|dataTransfer|useCardDrag|BoardColumn/;

function files(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const full = join(dir, entry.name);
    return entry.isDirectory() ? files(full) : /\.tsx?$/.test(full) ? [full] : [];
  });
}

function hits(paths: readonly string[], read: (p: string) => string): string[] {
  return paths.filter((p) => p !== THIS_FILE && NEEDLE.test(read(p)));
}

describe('AC-15: no drag-and-drop under features/tracking', () => {
  it('scans the tracking tree (positive control)', () => {
    expect(files(ROOT).length).toBeGreaterThan(10);
  });

  it('finds no draggable, drag/drop handler, useCardDrag or BoardColumn', () => {
    expect(hits(files(ROOT), (p) => readFileSync(p, 'utf-8'))).toEqual([]);
  });

  it('discriminates: each needle is flagged', () => {
    for (const text of ['<li draggable />', 'onDrop={f}', 'onDragStart={f}', 'useCardDrag()']) {
      expect(
        hits(['/x.tsx'], () => text),
        text,
      ).toEqual(['/x.tsx']);
    }
  });
});

import { describe, expect, it } from 'vitest';
import { effectScope, ref } from 'vue';

// Dynamic import keeps RED failures on the missing public behavior instead of aborting collection.
const modulePath = new URL('../../src/composables/designWriteSeed.js', import.meta.url).pathname;
const seed = await import(/* @vite-ignore */ modulePath).catch(() => ({}));
const BEFORE = '"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r3"';
const LATER = '"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r99"';
const REPLACED = '"crf-design-v1:p5:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb:r100"';

function seeded(data, revision = BEFORE) {
  expect(seed.seedDesignData, 'must pair independent data with its response tag').toBeTypeOf('function');
  return seed.seedDesignData(data, revision);
}

describe('Design write seeds · frozen response authority', () => {
  it('clones the response without mutating cache data or exposing transport metadata in JSON', () => {
    const cached = [{ id: 1, options: [{ id: 2, decode: 'original' }] }];
    const rows = seeded(cached);
    rows[0].options[0].decode = 'local';

    expect(cached[0].options[0].decode).toBe('original');
    expect(JSON.parse(JSON.stringify(rows))).toEqual([{ id: 1, options: [{ id: 2, decode: 'local' }] }]);
    expect(seed.designSeedRevision(rows[0].options[0])).toBe(BEFORE);
  });

  it('a fresh parent projection cannot upgrade an old row, selection or opened editor seed', () => {
    const oldRows = seeded([{ id: 1, name: 'old' }]);
    const editor = oldRows[0];
    const selection = [oldRows[0]];
    const freshRows = seeded([{ id: 1, name: 'replacement' }], REPLACED);

    expect(seed.designSeedRevision(editor)).toBe(BEFORE);
    expect(seed.requireMatchingDesignSeeds(...selection)).toBe(BEFORE);
    expect(seed.designSeedRevision(freshRows[0])).toBe(REPLACED);
  });

  it('different revisions in the same incarnation remain compatible for a two-projection command', () => {
    const visit = seeded({ id: 1 });
    const form = seeded({ id: 7 }, LATER);

    expect(seed.requireMatchingDesignSeeds(visit, form)).toBe(BEFORE);
  });

  it('mixed restoration identities refuse before a command can borrow the other projection tag', () => {
    const visit = seeded({ id: 1 });
    const form = seeded({ id: 7 }, REPLACED);

    expect(() => seed.requireMatchingDesignSeeds(visit, form)).toThrow(expect.objectContaining({ code: 'TARGET_CHANGED' }));
  });

  it.each([null, '', undefined])('an absent response revision %s never becomes write authority', (revision) => {
    expect(seed.seedDesignData).toBeTypeOf('function');
    const row = seed.seedDesignData({ id: 1 }, revision);

    expect(() => seed.requireMatchingDesignSeeds(row)).toThrow(expect.objectContaining({ status: 428, code: 'PRECONDITION_REQUIRED' }));
  });

  it('an unseeded row and an empty selection have no write authority', () => {
    expect(seed.requireMatchingDesignSeeds).toBeTypeOf('function');
    expect(() => seed.requireMatchingDesignSeeds({ id: 1 })).toThrow(expect.objectContaining({ code: 'PRECONDITION_REQUIRED' }));
    expect(() => seed.requireMatchingDesignSeeds()).toThrow(expect.objectContaining({ code: 'PRECONDITION_REQUIRED' }));
  });
});

describe('Design write context · originating lifetime', () => {
  it('project A→B→A invalidates a captured operation even in one render batch', () => {
    expect(seed.useDesignWriteContext).toBeTypeOf('function');
    const projectId = ref(5);
    const scope = effectScope();
    const capture = scope.run(() => seed.useDesignWriteContext(() => projectId.value));
    const operation = capture();
    projectId.value = 6;
    projectId.value = 5;

    expect(operation.projectId).toBe(5);
    expect(operation.isCurrent()).toBe(false);
    scope.stop();
  });

  it('scope disposal invalidates a settled callback without changing the project', () => {
    expect(seed.useDesignWriteContext).toBeTypeOf('function');
    const scope = effectScope();
    const capture = scope.run(() => seed.useDesignWriteContext(() => 5));
    const operation = capture();
    expect(operation.isCurrent()).toBe(true);
    scope.stop();

    expect(operation.isCurrent()).toBe(false);
  });

  it('auth replacement or a departed target invalidates the captured operation', () => {
    expect(seed.useDesignWriteContext).toBeTypeOf('function');
    localStorage.setItem('crf_token', 'seed-session-a');
    const scope = effectScope();
    const capture = scope.run(() => seed.useDesignWriteContext(() => 5));
    let targetCurrent = true;
    const first = capture(() => targetCurrent);
    targetCurrent = false;
    expect(first.isCurrent()).toBe(false);
    const second = capture();
    localStorage.setItem('crf_token', 'seed-session-b');

    expect(second.isCurrent()).toBe(false);
    scope.stop();
  });
});

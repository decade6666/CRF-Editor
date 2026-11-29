import { beforeEach, describe, expect, it, vi } from 'vitest';
import { mount } from '@vue/test-utils';
import { defineComponent, h, onMounted, ref } from 'vue';
import Sortable from 'sortablejs';
import { useSortableTable } from '../../src/composables/useSortableTable.js';
import { useOrdinalQuickEdit } from '../../src/composables/useOrdinalQuickEdit.js';

vi.mock('sortablejs', () => ({ default: { create: vi.fn(() => ({ destroy() {}, option() {} })) } }));

const BEFORE = '"crf-design-v1:p5:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:r3"';
const REPLACED = '"crf-design-v1:p5:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb:r100"';
const rows = () => [{ id: 1, order_index: 1 }, { id: 2, order_index: 2 }];

beforeEach(() => Sortable.create.mockClear());

function sortableHarness({ captureContext, saveOrder }) {
  const source = ref(rows());
  const Host = defineComponent({
    setup() {
      const table = ref({ $el: { querySelector: () => document.createElement('tbody') } });
      const { initSortable } = useSortableTable(table, source, '/api/projects/5/units/reorder', {
        captureContext,
        saveOrder,
      });
      onMounted(initSortable);
      return () => h('div');
    },
  });
  mount(Host);
  return { source, events: Sortable.create.mock.calls.at(-1)[1] };
}

describe('Management reorder · opening-time seed', () => {
  it('a drag captures its seed on start, not after a parent refresh at drop', async () => {
    let revision = BEFORE;
    const captureContext = vi.fn(() => ({ revision }));
    const saveOrder = vi.fn().mockResolvedValue(undefined);
    const { source, events } = sortableHarness({ captureContext, saveOrder });
    expect(events.onStart).toBeTypeOf('function');
    events.onStart();
    revision = REPLACED;
    source.value = rows();

    await events.onEnd({ oldIndex: 0, newIndex: 1 });

    expect(captureContext).toHaveBeenCalledTimes(1);
    expect(saveOrder).toHaveBeenCalledWith([2, 1], { revision: BEFORE });
  });

  it('a drop without a captured start never asks for a fresh seed', async () => {
    const captureContext = vi.fn(() => ({ revision: REPLACED }));
    const saveOrder = vi.fn().mockResolvedValue(undefined);
    const { events } = sortableHarness({ captureContext, saveOrder });

    await events.onEnd({ oldIndex: 0, newIndex: 1 });

    expect(captureContext).not.toHaveBeenCalled();
    expect(saveOrder.mock.calls[0][1]).toBeUndefined();
  });

  it('ordinal editing keeps its opening seed across a replacement list', async () => {
    const source = ref(rows());
    let revision = BEFORE;
    const captureContext = vi.fn(() => ({ revision }));
    const saveOrder = vi.fn().mockResolvedValue(undefined);
    const edit = useOrdinalQuickEdit(source, '/api/projects/5/units/reorder', { captureContext, saveOrder });
    edit.startEdit(source.value[0]);
    revision = REPLACED;
    source.value = rows();
    edit.editingValue.value = 2;

    await edit.commitEdit();

    expect(captureContext).toHaveBeenCalledTimes(1);
    expect(saveOrder).toHaveBeenCalledWith([2, 1], { revision: BEFORE });
  });

  it('cancel then explicit reopen captures a new ordinal seed', async () => {
    const source = ref(rows());
    let revision = BEFORE;
    const captureContext = vi.fn(() => ({ revision }));
    const saveOrder = vi.fn().mockResolvedValue(undefined);
    const edit = useOrdinalQuickEdit(source, '/api/projects/5/units/reorder', { captureContext, saveOrder });
    edit.startEdit(source.value[0]);
    edit.cancelEdit();
    revision = REPLACED;
    edit.startEdit(source.value[0]);
    edit.editingValue.value = 2;

    await edit.commitEdit();

    expect(saveOrder).toHaveBeenCalledWith([2, 1], { revision: REPLACED });
  });

  it('a departed drag context sends no write and starts no follow-up reload', async () => {
    let current = true;
    const saveOrder = vi.fn().mockResolvedValue(undefined);
    const { events } = sortableHarness({ captureContext: () => ({ isCurrent: () => current }), saveOrder });
    events.onStart();
    current = false;

    await events.onEnd({ oldIndex: 0, newIndex: 1 });

    expect(saveOrder).not.toHaveBeenCalled();
  });

  it('a pending ordinal completion cannot replace a newer list after its context departs', async () => {
    const source = ref(rows());
    let current = true;
    let finish;
    const reloadFn = vi.fn();
    const edit = useOrdinalQuickEdit(source, '/api/reorder', {
      captureContext: () => ({ isCurrent: () => current }),
      saveOrder: () => new Promise((resolve) => { finish = resolve; }),
      reloadFn,
    });
    edit.startEdit(source.value[0]);
    edit.editingValue.value = 2;
    const pending = edit.commitEdit();
    current = false;
    source.value = [{ id: 8, order_index: 1 }];
    finish();

    await pending;

    expect(source.value.map((row) => row.id)).toEqual([8]);
    expect(reloadFn).not.toHaveBeenCalled();
  });

  it('an older failed ordinal command reports and rolls back without closing a newly opened editor', async () => {
    const source = ref(rows());
    let reject;
    const reloadFn = vi.fn();
    const notifyRestore = vi.fn();
    const edit = useOrdinalQuickEdit(source, '/api/reorder', {
      captureContext: () => ({ isCurrent: () => true }),
      saveOrder: () => new Promise((_resolve, fail) => { reject = fail; }),
      reloadFn,
      notifyRestore,
    });
    edit.startEdit(source.value[0]);
    edit.editingValue.value = 2;
    const pending = edit.commitEdit();
    edit.cancelEdit();
    edit.startEdit(source.value.find((row) => row.id === 2));
    edit.editingValue.value = 2;
    reject(new Error('暂不可用'));

    await pending;

    expect(source.value.map((row) => row.id)).toEqual([1, 2]);
    expect(notifyRestore).toHaveBeenCalledTimes(1);
    expect(reloadFn).toHaveBeenCalledTimes(1);
    expect(edit.editingId.value).toBe(2);
    expect(edit.editingValue.value).toBe(2);
  });

  it('existing unguarded ordinal consumers retain the one-argument save callback contract', async () => {
    const source = ref(rows());
    const saveOrder = vi.fn().mockResolvedValue(undefined);
    const edit = useOrdinalQuickEdit(source, '/api/reorder', { saveOrder });
    edit.startEdit(source.value[0]);
    edit.editingValue.value = 2;

    await edit.commitEdit();

    expect(saveOrder).toHaveBeenCalledWith([2, 1]);
  });
});

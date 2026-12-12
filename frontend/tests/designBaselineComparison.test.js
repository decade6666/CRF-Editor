import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as comparison from '../src/composables/useDesignBaselineComparison.js';
import { DIFFERENCE_COUNT_KEYS } from '../src/composables/quickHistoryLabels.js';
const { comparisonGroups, formatComparisonValue } = comparison;

describe('历史差异的只读展示规则', () => {
  it('共享来源标签不可变并区分手动、定时和恢复前保护', () => {
    assert.deepEqual(comparison.HISTORY_ORIGIN_LABELS, {
      manual: '手动',
      scheduled: '定时',
      restore_protection: '恢复前保护',
    });
    assert.ok(Object.isFrozen(comparison.HISTORY_ORIGIN_LABELS));
  });

  it('共享能力标签不将仅设计或未知类型宣称为双原件', () => {
    assert.equal(comparison.historyCapabilityLabel({ kind: 'formal_pair' }), '正式双原件');
    assert.equal(comparison.historyCapabilityLabel({ kind: 'data_only' }), '仅设计数据');
    assert.equal(comparison.historyCapabilityLabel({ kind: 'unknown' }), '未知记录类型');
  });

  it('差异计数标签覆盖服务器除总数外的全部计数项，比较结果与恢复预览共用', () => {
    assert.deepEqual(['total', ...Object.keys(comparison.COMPARISON_COUNT_LABELS)], DIFFERENCE_COUNT_KEYS);
    assert.ok(Object.isFrozen(comparison.COMPARISON_COUNT_LABELS));
    const counts = Object.fromEntries(DIFFERENCE_COUNT_KEYS.map((key, index) => [key, index]));
    assert.equal(
      comparison.comparisonCountText(counts),
      '新增 1；移除 2；属性变化 3；移动 4；设计语义 5；版式 6；顺序 7；交付文件 8；身份待核对 9',
    );
  });

  for (const [value, present, expected] of [
    [null, false, '（不存在）'],
    [null, true, 'null'],
    ['', true, '""'],
    ['<img src=x onerror=alert(1)>', true, '<img src=x onerror=alert(1)>'],
    [false, true, 'false'],
    [0, true, '0'],
    [{ label: '中文', values: [1, null] }, true, '{\n  "label": "中文",\n  "values": [\n    1,\n    null\n  ]\n}'],
  ]) {
    it(`保留值与存在性差异：${expected}`, () => {
      assert.equal(formatComparisonValue(value, present), expected);
    });
  }

  it('共享变更只展示一次明细，各表单只引用同一差异项，不重复统计', () => {
    const shared = { id: 'shared', section: 'library', label: '共享字段' };
    const form = { id: 'form', section: 'form', label: '表单属性' };
    const result = {
      changes: [shared, form, { id: 'delivery', section: 'delivery', label: '文件' }],
      forms: [
        { id: 1, name: '一', code: 'F1', change_ids: ['shared', 'form'] },
        { id: 2, name: '二', code: null, change_ids: ['shared', 'form'] },
        { id: 3, name: '未变化', code: null, change_ids: [] },
      ],
    };
    const original = JSON.stringify(result);
    const groups = comparisonGroups(result);
    assert.deepEqual(
      groups.flatMap((group) => group.changes.map((item) => item.id)),
      ['shared', 'delivery', 'form'],
    );
    assert.deepEqual(groups.find((group) => group.key === 'form-1').references, [shared]);
    assert.deepEqual(groups.find((group) => group.key === 'form-2').references, [shared, form]);
    assert.equal(groups.find((group) => group.key === 'form-3').changes.length, 0);
    assert.equal(JSON.stringify(result), original);
  });

  it('没有差异时仍保留项目、访视、字段库、交付与未变化表单的分组', () => {
    const groups = comparisonGroups({ changes: [], forms: [{ id: 7, name: '空表单', code: null, change_ids: [] }] });
    assert.equal(groups.length, 5);
    assert.ok(groups.every((group) => group.changes.length === 0 && group.references.length === 0));
    assert.deepEqual(comparisonGroups(null), []);
  });

  it('比较明细只使用项目已定义的主题颜色，窄屏不出现无效背景变量', () => {
    const component = ['DesignBaselineComparison.vue', 'DesignComparisonGroups.vue']
      .map((name) => readFileSync(new URL(`../src/components/${name}`, import.meta.url), 'utf8'))
      .join('\n');
    const theme = readFileSync(new URL('../src/styles/main.css', import.meta.url), 'utf8');
    const colors = [...component.matchAll(/var\((--color-[a-z-]+)\)/g)].map((match) => match[1]);
    for (const color of new Set(colors)) assert.ok(new RegExp(`${color}\\s*:`).test(theme), `缺少主题变量 ${color}`);
  });

  it('宿主只向专用组件传递历史上下文，所有请求继续走统一 API', () => {
    const component = readFileSync(new URL('../src/components/DesignBaselineComparison.vue', import.meta.url), 'utf8');
    const composable = readFileSync(
      new URL('../src/composables/useDesignBaselineComparison.js', import.meta.url),
      'utf8',
    );
    const host = readFileSync(new URL('../src/components/DesignBaselinesView.vue', import.meta.url), 'utf8');
    const tag = host.match(/<DesignBaselineComparison\b[^>]*\/>/s)?.[0];
    assert.ok(tag);
    for (const prop of ['active', 'project-id', 'rows', 'page', 'context-version'])
      assert.ok(tag.includes(`:${prop}=`));
    assert.ok(tag.includes('@access-lost='));
    assert.match(composable, /api\.get\(/);
    assert.match(composable, /api\.getOriginal\(/);
    const groups = readFileSync(new URL('../src/components/DesignComparisonGroups.vue', import.meta.url), 'utf8');
    assert.doesNotMatch(
      component + groups + composable,
      /v-html|\bfetch\s*\(|localStorage|api\.(post|put|patch|del)\(/,
    );
    assert.match(component, /@media\s*\(max-width:/);
    assert.match(component, /overflow-wrap:\s*anywhere/);
    assert.match(groups, /@media\s*\(max-width:/);
    assert.match(groups, /overflow-wrap:\s*anywhere/);
  });
});

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('./app_v8.js', import.meta.url), 'utf8');
const start = source.indexOf('const PENDING_MODIFICATION_FIELD_LABELS =');
const end = source.indexOf('function renderPendingModificationRecords()', start);
assert.notEqual(start, -1, 'pending modification render helpers must exist');
assert.notEqual(end, -1, 'pending modification renderer boundary must exist');

const context = {
  escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, character => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    })[character]);
  },
};
const detailStart = source.indexOf('function _openModDetailsByItem(item) {');
const modelHelperStart = source.indexOf('function parseModDetailsObject(value) {');
assert.notEqual(modelHelperStart, -1, 'formal modification metadata parser must exist');
const modelHelperSource = source.slice(modelHelperStart, detailStart);
vm.runInNewContext(`${source.slice(start, end)}\nglobalThis.renderChange = renderPendingModificationChange;`, context);
vm.runInNewContext(modelHelperSource, context);
const diffStart = source.indexOf('function _tokenizeForDiff(text) {');
const diffEnd = source.indexOf('function startModAutoRefresh()', diffStart);
assert.ok(diffStart >= 0 && diffEnd > diffStart, 'detail text diff helpers must exist');
const productNameStart = source.indexOf('function normalizeMatrixProductName(value) {');
const productNameEnd = source.indexOf('function canonicalMatrixProductName(value) {', productNameStart);
const productListStart = source.indexOf('function normalizeProductsListText(value) {');
const productListEnd = source.indexOf('function _normalizeModScalar(v) {', productListStart);
assert.ok(productNameStart >= 0 && productNameEnd > productNameStart, 'model-name normalizer must exist');
assert.ok(productListStart >= 0 && productListEnd > productListStart, 'product-list normalizers must exist');
const diffContext = vm.createContext({
  _escapeHtml(value) {
    return String(value ?? '')
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  },
});
vm.runInContext([
  source.slice(productNameStart, productNameEnd),
  source.slice(productListStart, productListEnd),
  source.slice(diffStart, diffEnd),
].join('\n'), diffContext);
vm.runInContext('globalThis.renderDiff = _renderDiff; globalThis.renderProductDiff = _renderProductDiff;', diffContext);

test('detail comparison highlights only the newly added Chinese answer prefix', () => {
  const before = '在拆卸安装清水箱时，清水箱下方的出水口会有一定概率漏几滴水，但在正常清洁时不会漏水。此为正常现象，请您放心使用。';
  const after = '您好，' + before;
  const rendered = diffContext.renderDiff(before, after);

  assert.equal(rendered.beforeHtml, before);
  assert.equal(rendered.afterHtml, '<span class="diff-add">您好，</span>' + before);
});

test('detail comparison highlights a Chinese edit in the middle without changing surrounding text', () => {
  const before = '清水箱下面会有水残留？';
  const rendered = diffContext.renderDiff(before, '清水箱下面会有水残留吗？');

  assert.equal(rendered.beforeHtml, before);
  assert.equal(rendered.afterHtml, '清水箱下面会有水残留<span class="diff-add">吗</span>？');
});

test('detail comparison escapes inserted markup before placing it inside a highlight', () => {
  const rendered = diffContext.renderDiff('答案', '<新>答案');

  assert.equal(rendered.afterHtml, '<span class="diff-add">&lt;新&gt;</span>答案');
});

test('model comparison highlights only newly added models after earlier list insertions', () => {
  const before = 'G20S,G20S Ultra,G30,P10 Pro,P10S Pro 系列,P20 MAX,P30 Member';
  const after = 'G10S,G10S Auto,G10S Pro,G10S Pure,G20S,G20S Ultra,G30,P10,P10 Pro,P10S Pro 系列,P10S Pure,P20 MAX,P20,P30 Member,P30';
  const rendered = diffContext.renderProductDiff(before, after);

  assert.equal(rendered.beforeHtml, before);
  assert.equal(rendered.afterHtml,
    '<span class="diff-add">G10S</span>,<span class="diff-add">G10S Auto</span>,<span class="diff-add">G10S Pro</span>,<span class="diff-add">G10S Pure</span>,G20S,G20S Ultra,G30,<span class="diff-add">P10</span>,P10 Pro,P10S Pro 系列,<span class="diff-add">P10S Pure</span>,P20 MAX,<span class="diff-add">P20</span>,P30 Member,<span class="diff-add">P30</span>');
});

test('model comparison keeps reordered existing names unchanged and marks removals on the before side', () => {
  const rendered = diffContext.renderProductDiff('G10S, G20S, G30S Ultra', 'G30S Ultra,G10S');

  assert.equal(rendered.beforeHtml, 'G10S,<span class="diff-del">G20S</span>,G30S Ultra');
  assert.equal(rendered.afterHtml, 'G30S Ultra,G10S');
});

test('model comparison distinguishes replacement names from retained models', () => {
  const rendered = diffContext.renderProductDiff('P20 Pro,P30 Member', 'P21 Pro,P30 Member');

  assert.equal(rendered.beforeHtml, '<span class="diff-del">P20 Pro</span>,P30 Member');
  assert.equal(rendered.afterHtml, '<span class="diff-add">P21 Pro</span>,P30 Member');
});

test('model comparison preserves duplicate entries without marking retained duplicates changed', () => {
  const rendered = diffContext.renderProductDiff('G20S,G20S,G20S Ultra,G30', 'G10S,G10S Pro,G20S,G20S Ultra,G30');

  assert.equal(rendered.beforeHtml, 'G20S,<span class="diff-del">G20S</span>,G20S Ultra,G30');
  assert.equal(rendered.afterHtml, '<span class="diff-add">G10S</span>,<span class="diff-add">G10S Pro</span>,G20S,G20S Ultra,G30');
});

test('pending-version snapshots render readable field changes and escaped full values', () => {
  const html = context.renderChange({
    baseline_snapshot: { question: '旧问题', answer: '旧答案' },
    pending_snapshot: { question: '新问题', answer: '<新答案>' },
  });

  assert.match(html, /2 项/);
  assert.match(html, /问题：新问题/);
  assert.match(html, /答案：&lt;新答案&gt;/);
  assert.match(html, /<em>原<\/em>旧问题/);
  assert.match(html, /<em>新<\/em>&lt;新答案&gt;/);
});

test('records with no field-level delta retain a useful change label', () => {
  const html = context.renderChange({
    before: { question: '相同内容' },
    after: { question: '相同内容' },
    change_type: 'kb_association',
  });

  assert.match(html, /内容变更（kb_association）/);
});

test('detail header shows the operation after the question ID and omits models', () => {
  const item = {
    question_wiki_id: 'KB123', source_module: '知识库管理', modifier: 'admin',
    modification_time: '2026-12-24T14:40:09', products: 'A30, A30 Pro',
    change_meta: { model_id: 'P30 Member' },
  };
  const time = new Date(item.modification_time).toLocaleString();
  for (const [fields, label] of [
    [{ change_type: 'edit' }, '修改'],
    [{ change_type: 'create' }, '新增'],
    [{ change_type: 'delete' }, '删除'],
    [{ opera: 'create' }, '新增'],
    [{ operation: '删除' }, '删除'],
    [{ modification_type: '增加' }, '新增'],
    [{ action_kind: 'association' }, '修改'],
  ]) {
    const meta = context.formatModDetailsMeta({ ...item, ...fields });
    assert.ok(meta.indexOf('问题编号') < meta.indexOf('KB123'));
    assert.ok(meta.indexOf('KB123') < meta.indexOf('操作'));
    assert.ok(meta.indexOf('操作') < meta.indexOf('来源'));
    assert.ok(meta.indexOf('来源') < meta.indexOf('知识库管理'));
    assert.ok(meta.indexOf('知识库管理') < meta.indexOf('操作人'));
    assert.ok(meta.indexOf('操作人') < meta.indexOf('admin'));
    assert.ok(meta.indexOf('admin') < meta.indexOf('修改时间'));
    assert.ok(meta.includes(label));
    assert.ok(meta.includes(time));
  }
});

test('association detail describes an added model without implying replacement', () => {
  assert.equal(context.getModAssociationSummary({
    action_kind: 'association',
    before: { products: ['G10S Pro', 'G20S'] },
    after: { products: ['G10S Pro', 'G20S', 'P30 Member'] },
  }), '新增关联型号：P30 Member');
});

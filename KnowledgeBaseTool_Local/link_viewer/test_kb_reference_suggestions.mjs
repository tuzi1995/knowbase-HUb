import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const appPath = fileURLToPath(new URL('./app_v8.js', import.meta.url));
const htmlPath = fileURLToPath(new URL('./index.html', import.meta.url));
const source = readFileSync(appPath, 'utf8');
const html = readFileSync(htmlPath, 'utf8');

function sourceSlice(start, end) {
  const startIndex = source.indexOf(start);
  const endIndex = source.indexOf(end, startIndex);
  assert.notEqual(startIndex, -1, `Missing source marker: ${start}`);
  assert.notEqual(endIndex, -1, `Missing source marker: ${end}`);
  return source.slice(startIndex, endIndex);
}

function createCandidates(count = 6) {
  return Array.from({ length: count }, (_, index) => ({
    wiki_id: `KB-${index + 1}`,
    question: `候选问题 ${index + 1}`,
    answer_excerpt: `候选答案 ${index + 1}`,
    reason: '问题内容相近',
  }));
}

function createContext() {
  const elements = {
    kbEditReferencePanel: { style: {} },
    kbReferenceCandidates: {
      innerHTML: '',
      className: 'kb-reference-candidates',
      classList: {
        toggle(name, force) {
          const classes = new Set(elements.kbReferenceCandidates.className.split(/\s+/).filter(Boolean));
          if (force) classes.add(name);
          else classes.delete(name);
          elements.kbReferenceCandidates.className = [...classes].join(' ');
        },
      },
    },
    kbReferenceToggleBtn: {
      hidden: true,
      textContent: '',
      attributes: {},
      setAttribute(name, value) {
        this.attributes[name] = value;
      },
    },
  };
  const calls = { dirty: 0, draft: 0, status: [] };
  const context = vm.createContext({
    document: { getElementById: id => elements[id] || null },
    __kbEditIsCreateMode: true,
    __kbEditReferenceCandidates: createCandidates(),
    __kbEditConfirmedReferences: [],
    __kbEditReferenceExpanded: false,
    KB_EDIT_REFERENCE_PREVIEW_COUNT: 2,
    __kbEditTouched: false,
    _escapeHtml: value => String(value),
    _escapeAttr: value => String(value),
    __kbEditSetReferenceStatus: (text, isError) => calls.status.push({ text, isError }),
    __kbEditRefreshDirtyState: () => { calls.dirty += 1; },
    __kbEditScheduleDraftSave: () => { calls.draft += 1; },
    showToast: () => {},
  });
  vm.runInContext(sourceSlice(
    'function __kbEditRenderReferenceCandidates()',
    'function __kbEditResetReferenceSuggestions()',
  ), context);
  vm.runInContext(sourceSlice(
    'function kbToggleReferenceCandidate(wikiId)',
    'window.kbRefreshReferenceCandidates = kbRefreshReferenceCandidates;',
  ), context);
  return { context, elements, calls };
}

function articleCount(elements) {
  return (elements.kbReferenceCandidates.innerHTML.match(/<article/g) || []).length;
}

test('reference suggestions show two compact cards by default and expand on demand', () => {
  const { context, elements } = createContext();
  context.__kbEditRenderReferenceCandidates();

  assert.equal(articleCount(elements), 2);
  assert.equal(elements.kbReferenceCandidates.className.includes('is-expanded'), false);
  assert.equal(elements.kbReferenceToggleBtn.hidden, false);
  assert.equal(elements.kbReferenceToggleBtn.textContent, '展开全部（共 6 条）');
  assert.equal(elements.kbReferenceToggleBtn.attributes['aria-expanded'], 'false');

  context.kbToggleReferenceCandidates();
  assert.equal(articleCount(elements), 6);
  assert.equal(elements.kbReferenceCandidates.className.includes('is-expanded'), true);
  assert.equal(elements.kbReferenceToggleBtn.textContent, '收起建议');
  assert.equal(elements.kbReferenceToggleBtn.attributes['aria-expanded'], 'true');

  context.kbToggleReferenceCandidates();
  assert.equal(articleCount(elements), 2);
  assert.equal(elements.kbReferenceCandidates.className.includes('is-expanded'), false);
});

test('collapsed preview keeps a selected candidate visible even when it ranked last', () => {
  const { context, elements } = createContext();
  context.__kbEditConfirmedReferences = [context.__kbEditReferenceCandidates[5]];
  context.__kbEditRenderReferenceCandidates();

  assert.equal(articleCount(elements), 2);
  assert.match(elements.kbReferenceCandidates.innerHTML, /data-reference-id="KB-6"/);
  assert.match(elements.kbReferenceCandidates.innerHTML, /kb-reference-candidate is-selected/);
  assert.match(elements.kbReferenceCandidates.innerHTML, /aria-pressed="true"/);
});

test('confirming a reference records its id and defers persistence until save', () => {
  const { context, calls } = createContext();
  context.kbToggleReferenceCandidate('KB-3');

  assert.equal(context.__kbEditConfirmedReferences.length, 1);
  assert.equal(context.__kbEditConfirmedReferences[0].wiki_id, 'KB-3');
  assert.equal(context.__kbEditTouched, true);
  assert.equal(calls.dirty, 1);
  assert.equal(calls.draft, 1);
  assert.equal(calls.status.at(-1).text, '已确认引用 1 条知识；保存后仅记录内部来源。');
  assert.ok(!calls.status.at(-1).isError);

  context.kbToggleReferenceCandidate('KB-3');
  assert.equal(context.__kbEditConfirmedReferences.length, 0);
  assert.equal(calls.status.at(-1).text, '已确认引用 0 条知识；保存后仅记录内部来源。');
});

test('reference panel exposes an accessible expand control in the create form', () => {
  assert.match(html, /id="kbReferenceToggleBtn"[^>]+aria-controls="kbReferenceCandidates"[^>]+aria-expanded="false"/);
  assert.match(html, /onclick="kbToggleReferenceCandidates\(\)"/);
  assert.doesNotMatch(html, /class="kb-reference-subtitle"/);
});

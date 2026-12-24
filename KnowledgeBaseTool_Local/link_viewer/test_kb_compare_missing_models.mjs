import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('./app_v8.js', import.meta.url), 'utf8');
function slice(start, end) {
    const offset = source.indexOf(start);
    const limit = source.indexOf(end, offset);
    assert.ok(offset >= 0 && limit > offset, start);
    return source.slice(offset, limit);
}

class Element {
    constructor() { this.style = {}; this.elements = new Map(); this.dataset = {}; }
    set innerHTML(html) {
        this.html = html;
        this.elements.clear();
        for (const match of html.matchAll(/id="([^"]+)"/g)) this.elements.set('#' + match[1], new Element());
    }
    get innerHTML() { return this.html || ''; }
    addEventListener(type, listener) { this['on' + type] = listener; }
    querySelector(selector) { return this.elements.get(selector); }
    querySelectorAll(selector) { return selector === '[data-model-scope]:checked' ? [{ dataset: { modelScope: 'category:洗衣机' } }] : []; }
    remove() { this.removed = true; }
}

function setup({ randomUUIDAvailable = true } = {}) {
    const state = { rows: [
        { question_wiki_id: 'ICWIKI001', question: '售后政策？', answer: '原答案', product_name: 'Z1', content_version: 1 },
        { question_wiki_id: 'ICWIKI002', question: '保修政策？', answer: '第二条答案', product_name: 'Z1 Pro', content_version: 1 },
    ], baseRowId: 'ICWIKI001', table: 'knowledge_base_v1', fieldChoices: {}, selectedDraftFields: null,
    selectedDraftDeletes: null, mergeDraft: null, aiMerge: { status: 'idle' } };
    const calls = [];
    let overlay;
    const deterministicMath = Object.create(Math);
    deterministicMath.random = () => 0.5;
    const context = vm.createContext({
        kbCompareState: state, console,
        document: { createElement: () => new Element(), body: { appendChild: el => { overlay = el; } }, getElementById: () => null },
        api: async (url, method, payload) => {
            calls.push({ url, method, payload });
            if (url === '/kb/product_catalog') return { catalog: { 洗衣机: ['Z1', 'Z1 Pro', 'Z1 Mini Pure', 'z1 mini pure'] } };
            if (url.startsWith('/model_mappings')) return { mappings: {} };
            return { success: true, edit_count: 1, question_wiki_id: 'ICWIKI001' };
        },
        escapeHtml: value => String(value), _escapeAttr: value => String(value),
        showToast() {}, getKbActionChangeSource: () => '知识对比',
        showDangerConfirmModal: async () => true,
        clearKBCache() {}, postKbActionEmbedMessage() {},
        window: { crypto: randomUUIDAvailable ? { randomUUID: () => 'test' } : {} },
        crypto: randomUUIDAvailable ? { randomUUID: () => 'test' } : {},
        Math: deterministicMath,
    });
    vm.runInContext([
        slice('function createKBCompareAIState(', 'let kbCompareState ='),
        slice('function normalizeProductsListText(', 'function _normalizeModScalar('),
        slice('function normalizeMatrixProductName(', 'function canonicalMatrixProductName('),
        slice('function parseSmartListValue(', 'async function loadKBTable('),
        slice('const KB_COMPARE_FIELDS =', 'function getKBCompareSharedItemMap('),
        slice('function ensureKBCompareDraftSelection(', 'function renderKBCompareMergeDraft('),
        slice('async function generateKBCompareMergeDraft(', 'function applyKBCompareDraftDigestToEditor('),
        slice('function buildKBCompareSubmitPayload(', 'async function refreshKBCompareLatest('),
        slice('function matrixRandomId() {', 'function matrixChangeKey('),
    ].join('\n'), context);
    context.renderKBCompareResults = () => {};
    context.fetchKBCompareRows = async () => state.rows;
    return { context, state, calls, dialog: () => overlay };
}

test('submits the comparison when crypto.randomUUID is unavailable', async () => {
    const { context, state, calls } = setup({ randomUUIDAvailable: false });
    state.mergeDraft = context.buildKBCompareMergeDraft();
    context.resetKBCompareDraftSelection(state.mergeDraft);

    await context.submitKBCompareMergeDraft();

    const commit = calls.find(call => call.url === '/kb/compare/commit');
    assert.ok(commit, `comparison should reach the save request: ${state.submitResult?.message || 'no result'}`);
    assert.match(commit.payload.operation_id, /^kb-compare-.+$/);
    assert.equal(state.submitResult.success, true);
});

test('missing-model result offers one-click addition and submits it with the existing AI draft', async () => {
    const { context, state, calls, dialog } = setup();
    state.mergeDraft = context.applyKBCompareAIResultToDraft(context.buildKBCompareMergeDraft(), {
        recommend_merge: true, question: 'AI 合并问题', answer: 'AI 合并答案', similar_questions: [],
    });
    context.resetKBCompareDraftSelection(state.mergeDraft);
    state.selectedDraftFields.delete('product_name');
    state.selectedDraftDeletes.add('ICWIKI002');
    await context.openKBCompareMissingModels();
    dialog().querySelector('#kbCompareMissingModelsRun').onclick();
    const result = dialog().querySelector('#kbCompareMissingModelsResult');
    assert.match(result.innerHTML, /缺少 1 个型号/);
    const add = result.querySelector('#kbCompareMissingModelsAdd');
    assert.ok(add, '查询结果应提供一键补充到合并草稿按钮');
    add.onclick();
    assert.equal(state.mergeDraft.digest.product_name, 'Z1\nZ1 Pro\nZ1 Mini Pure');
    assert.equal(state.mergeDraft.digest.answer, 'AI 合并答案');
    assert.equal(state.selectedDraftFields.has('product_name'), true);
    assert.equal(state.selectedDraftDeletes.has('ICWIKI002'), true);
    assert.equal(dialog().removed, true);
    assert.equal(calls.some(call => call.method === 'POST'), false, '补充草稿不应直接保存知识');
    await context.submitKBCompareMergeDraft();
    const commit = calls.find(call => call.url === '/kb/compare/commit');
    assert.ok(commit);
    assert.equal(commit.payload.product_name, 'Z1,Z1 Pro,Z1 Mini Pure');
    assert.equal(commit.payload.answer, 'AI 合并答案');
    assert.deepEqual(Array.from(commit.payload.delete_ids), ['ICWIKI002']);
});

test('supplements are deduplicated, survive rule and AI regeneration, and disappear from missing results', async () => {
    const { context, state, dialog } = setup();
    assert.equal(context.addKBCompareMissingModelsToDraft(['Z1 Mini Pure', 'z1 mini pure']), true);
    assert.equal(context.addKBCompareMissingModelsToDraft([' Z1 Mini Pure ']), true);
    assert.equal(state.mergeDraft.digest.product_name, 'Z1\nZ1 Pro\nZ1 Mini Pure');
    assert.equal(state.selectedDraftDeletes.size, 0);
    context.useKBCompareRuleMergeDraft();
    assert.equal(state.mergeDraft.digest.product_name, 'Z1\nZ1 Pro\nZ1 Mini Pure');
    context.api = async () => ({ success: true, data: { recommend_merge: true, answer: '重新生成的答案' } });
    await context.generateKBCompareMergeDraft();
    assert.equal(state.mergeDraft.digest.product_name, 'Z1\nZ1 Pro\nZ1 Mini Pure');
    assert.equal(state.mergeDraft.digest.answer, '重新生成的答案');
    context.api = async url => url === '/kb/product_catalog'
        ? { catalog: { 洗衣机: ['Z1', 'Z1 Pro', 'Z1 Mini Pure'] } } : { mappings: {} };
    await context.openKBCompareMissingModels();
    dialog().querySelector('#kbCompareMissingModelsRun').onclick();
    const result = dialog().querySelector('#kbCompareMissingModelsResult');
    assert.match(result.innerHTML, /没有缺失的型号/);
    assert.equal(result.querySelector('#kbCompareMissingModelsAdd'), undefined);
    assert.equal(state.rows[0].product_name, 'Z1', '补充不应修改作为版本校验基准的原记录');
});

test('missing-model addition requires a primary record and waits for generation or submission', () => {
    const { context, state } = setup();
    state.baseRowId = '';
    assert.equal(context.addKBCompareMissingModelsToDraft(['Z1 Mini Pure']), false);
    assert.equal(state.mergeDraft, null);
    assert.equal(state.additionalProductModels, undefined);
    state.baseRowId = 'ICWIKI001';
    state.aiMerge.status = 'loading';
    assert.equal(context.addKBCompareMissingModelsToDraft(['Z1 Mini Pure']), false);
    state.aiMerge.status = 'idle';
    state.submittingDraft = true;
    assert.equal(context.addKBCompareMissingModelsToDraft(['Z1 Mini Pure']), false);
    assert.equal(state.mergeDraft, null);
});

test('a missing-model result cannot be applied after replacing the compared records', async () => {
    const { context, state, dialog } = setup();
    await context.openKBCompareMissingModels();
    dialog().querySelector('#kbCompareMissingModelsRun').onclick();
    const add = dialog().querySelector('#kbCompareMissingModelsResult').querySelector('#kbCompareMissingModelsAdd');
    state.rows = [...state.rows];
    add.onclick();
    assert.equal(state.mergeDraft, null);
    assert.equal(dialog().removed, true);
});

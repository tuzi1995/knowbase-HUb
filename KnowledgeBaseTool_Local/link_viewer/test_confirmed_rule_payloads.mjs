import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
const source = readFileSync(new URL('./app_v8.js', import.meta.url), 'utf8');
const functionSource = source.slice(source.indexOf('function buildKBCompareSubmitPayload('), source.indexOf('async function submitKBCompareMergeDraft('));
const buildPayload = new Function('kbCompareState', 'getKBCompareRowId', 'getKBCompareFieldEditValue', 'KB_COMPARE_FIELDS', 'getKbActionChangeSource', 'parseSmartListValue', 'normalizeProductsListText', '__kbParseTagNames', functionSource + '; return buildKBCompareSubmitPayload;')(
    { rows: [{ question_wiki_id: 'KB-1', if_bm25: null, answer: 'old' }] },
    row => row.question_wiki_id, (row, field) => row[field?.key], [],
    () => '知识对比', value => String(value || '').split(',').filter(Boolean), value => value,
    value => String(value).split(',').filter(Boolean)
);
test('compare submits only selected fields', () => {
    const payload = buildPayload({ editId: 'KB-1' }, [{ key: 'answer', formField: 'answer', value: 'new', changed: true }]);
    assert.deepEqual(payload, { question_wiki_id: 'KB-1', change_source: '知识对比', answer: 'new' });
});
test('compare preserves explicit false', () => {
    assert.equal(buildPayload({ editId: 'KB-1' }, [{ key: 'if_bm25', formField: 'if_bm25', value: false }]).if_bm25, false);
});
test('delete-only compare carries no content fields', () => {
    assert.deepEqual(buildPayload({ editId: 'KB-1' }, []), { question_wiki_id: 'KB-1', change_source: '知识对比' });
});

test('failed matrix batch retries with the same operation id', async () => {
    const start = source.indexOf('const matrixSubmitRetryOperations = new Map();');
    const end = source.indexOf('async function openMatrixSubmitLogsModal()', start);
    const ids = [];
    let sequence = 0;
    const submit = new Function('api', 'matrixRandomId', source.slice(start, end) + '; return submitMatrixChangesInBatches;')(
        async (path, method, payload) => {
            ids.push(payload.operation_id);
            return ids.length === 1
                ? { success: false, item_results: [{ success: false, message: 'timeout' }] }
                : { success: true, item_results: [{ success: true }], operation_id: payload.operation_id };
        }, () => 'operation-' + ++sequence
    );
    const changes = [{ question_wiki_id: 'KB-1', product_name: 'A', old_is_configured: false, new_is_configured: true }];
    await submit(changes);
    await submit(changes);
    assert.equal(ids[0], ids[1]);
    await submit(changes);
    assert.notEqual(ids[1], ids[2]);
});

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('./app_v8.js', import.meta.url), 'utf8');
const sections = [
    ['let modCurrentPage =', 'function kbRenderCompactText('],
    ['async function loadModifications(', 'function initModSortHeaders('],
    ['function updateModPagination(', 'function resetModificationsFilter('],
    ['function resetModificationsFilter(', 'async function copyModRow('],
].map(([startMarker, endMarker]) => {
    const start = source.indexOf(startMarker);
    const end = source.indexOf(endMarker, start);
    assert.ok(start >= 0 && end > start, `Missing source section: ${startMarker}`);
    return source.slice(start, end);
});

function createElement() {
    return {
        children: [], style: {}, dataset: {}, classes: new Set(),
        get classList() { return this.classes; },
        set innerHTML(value) { this.children = []; this.html = value; },
        appendChild(child) { this.children.push(child); },
        addEventListener() {},
    };
}

function setup() {
    const elements = {
        modTableBody: createElement(), modDupOnlyToggle: { checked: true },
        modPageInfo: {}, modPageJumpInput: {}, modPageSizeSelect: { value: '10' },
        prevModPageBtn: {}, nextModPageBtn: {}, modSelectAll: createElement(),
    };
    const data = Array.from({ length: 21 }, (_, index) => ({
        supabase_id: index + 1,
        question_wiki_id: `KB${String(Math.min(Math.floor(index / 2), 9)).padStart(2, '0')}`,
    }));
    data.push({ supabase_id: 22, question_wiki_id: 'unique' });
    const context = vm.createContext({
        document: { getElementById: id => elements[id] ?? null, createElement },
        window: {}, URLSearchParams,
        async api(url) {
            const params = new URLSearchParams(url.split('?')[1]);
            context.lastQuery = params;
            const page = Number(params.get('page'));
            const size = Number(params.get('pageSize'));
            return { success: true, data: data.slice((page - 1) * size, page * size), total: data.length };
        },
        getModLatestField() {}, isModFieldChanged() { return false; },
        tdRenderExpandableText() {}, formatJsonCell() {}, parseSmartListValue() { return []; },
        normalizeProductsListText() {}, makeTableResizable() {},
        modBindCellDetailInteractions() {}, tdRefreshCellOverflow() {},
    });
    vm.runInContext(sections.join('\n'), context);
    return { elements, context, data };
}

test('duplicate filter paginates 21 records and keeps the last row marked as a duplicate', async () => {
    const { elements, context, data } = setup();
    await context.loadModifications();
    await context.changeModPageSize();
    assert.equal(elements.modTableBody.children.length, 10);
    assert.match(elements.modPageInfo.innerText, /1 \/ 3.*21/);
    assert.equal(elements.nextModPageBtn.disabled, false);
    assert.equal(elements.prevModPageBtn.disabled, true);
    assert.equal(elements.modPageJumpInput.max, '3');

    await context.changeModPage(1);
    context.toggleModSelectAll(true);
    assert.deepEqual(Array.from(context.getSelectedModificationArchiveIds()), [11, 12, 13, 14, 15, 16, 17, 18, 19, 20]);
    assert.equal(elements.modTableBody.children.length, 10);

    elements.modPageJumpInput.value = '3';
    await context.jumpModPage();
    assert.equal(elements.modTableBody.children.length, 1);
    assert.equal(elements.modTableBody.children[0].classes.has('mod-row-duplicate'), true);
    assert.equal(elements.nextModPageBtn.disabled, true);
    assert.equal(elements.prevModPageBtn.disabled, false);
    assert.match(elements.modPageInfo.innerText, /3 \/ 3.*21/);
    assert.equal(context.getSelectedModificationArchiveIds().length, 0);

    data.splice(18, 3);
    await context.loadModifications(3);
    assert.equal(elements.modTableBody.children.length, 8);
    assert.match(elements.modPageInfo.innerText, /2 \/ 2.*18/);
    await context.changeModPage(-1);
    assert.match(elements.modPageInfo.innerText, /1 \/ 2.*18/);
});

test('modifications display the recorded username and share the modifier filter with exports', async () => {
    const { elements, context, data } = setup();
    elements.modDupOnlyToggle.checked = false;
    data[0].modifier = '小李';
    data[1].created_by = 'another-account';
    await context.loadModifications();
    const rows = elements.modTableBody.children;
    assert.equal(rows[0].children.length, 21);
    assert.equal(rows[0].children[3].textContent, '小李');
    assert.equal(rows[1].children[3].textContent, '未记录');
    for (const id of ['modSearchId', 'modSearchProduct', 'modSearchQuestion', 'modSearchAnswer', 'modSearchModifier']) {
        elements[id] = { value: '' };
    }
    elements.modSearchModifier.value = ' 小李 ';
    await context.loadModifications();
    assert.equal(context.lastQuery.get('modifier'), '小李');
    assert.equal(context._buildModFilterParams().modifier, '小李');
    context.resetModificationsFilter();
    assert.equal(context.lastQuery.get('modifier'), '');
});

test('regular results still use server pagination', async () => {
    const { elements, context } = setup();
    elements.modDupOnlyToggle.checked = false;
    await context.changeModPageSize();
    await context.loadModifications(3);
    assert.equal(elements.modTableBody.children.length, 2);
    assert.match(elements.modPageInfo.innerText, /3 \/ 3.*22/);
    assert.equal(elements.nextModPageBtn.disabled, true);
});

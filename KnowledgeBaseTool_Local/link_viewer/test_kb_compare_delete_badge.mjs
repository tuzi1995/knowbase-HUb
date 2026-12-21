import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';
import postcss from 'postcss';

const source = readFileSync(new URL('./app_v8.js', import.meta.url), 'utf8');
const start = source.indexOf('function renderKBCompareDeleteButton(');
const end = source.indexOf('function renderKBCompareSameDetail(', start);
assert.ok(start >= 0 && end > start);
const context = vm.createContext({
    kbCompareState: { rows: [{}, {}] },
    getKBCompareRowId: row => row.question_wiki_id,
    kbCompareJsString: value => JSON.stringify(value),
});
vm.runInContext(source.slice(start, end), context);

test('deleting records display a dedicated status badge without a delete button', () => {
    const html = context.renderKBCompareDeleteButton({ question_wiki_id: 'ICWIKI001', review_status: 'deleting' });
    assert.match(html, /class="kb-compare-badge is-deleting">删除中/);
    assert.doesNotMatch(html, /<button/);
    assert.match(context.renderKBCompareDeleteButton({ question_wiki_id: 'ICWIKI002' }), /删除此条/);
    context.kbCompareState.rows = [{}];
    assert.match(context.renderKBCompareDeleteButton({ question_wiki_id: 'ICWIKI001', review_status: 'deleting' }), /is-deleting/);
});

test('deleting badge uses bold red text with a red background and border', () => {
    const css = postcss.parse(readFileSync(new URL('./extra_styles.css', import.meta.url), 'utf8'));
    const rules = [];
    css.walkRules('.kb-compare-badge.is-deleting', rule => rules.push(rule));
    assert.equal(rules.length, 1);
    const declarations = Object.fromEntries(rules[0].nodes.map(node => [node.prop, node.value]));
    assert.equal(declarations.color, '#B91C1C');
    assert.equal(declarations.background, '#FEE2E2');
    assert.equal(declarations.border, '1px solid #FCA5A5');
    assert.equal(declarations['font-weight'], '800');
});

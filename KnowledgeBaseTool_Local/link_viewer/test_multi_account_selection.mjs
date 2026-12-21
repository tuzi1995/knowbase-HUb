import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const source = fs.readFileSync(new URL('./app_v8.js', import.meta.url), 'utf8');
const start = source.indexOf('let currentKBData = [];');
const end = source.indexOf('let kbSelectedProductCategories', start);
assert.ok(start >= 0 && end > start);
const context = vm.createContext({});
vm.runInContext(source.slice(start, end), context);
const run = expression => vm.runInContext(expression, context);

test('selection preserves its original version across refreshed rows', () => {
    run("multiAccountEnabled = true; currentKBData = [{question_wiki_id:'a', content_version: 3}]; rememberKBSelection('a'); currentKBData = [{question_wiki_id:'a', content_version: 4}]");
    assert.equal(run("selectedKBExpectedVersions(['a']).a"), 3);
    run("rememberKBSelection('a')");
    assert.equal(run("selectedKBExpectedVersions(['a']).a"), 4);
});

test('missing version blocks the whole batch, including missing and null fields', () => {
    run("currentKBData = [{question_wiki_id:'b', content_version:null}]; rememberKBSelection('b')");
    assert.throws(() => run("selectedKBExpectedVersions(['a','b'])"), /缺少可信版本/);
    run("currentKBData = [{question_wiki_id:'b'}]; rememberKBSelection('b')");
    assert.throws(() => run("selectedKBExpectedVersions(['b'])"), /缺少可信版本/);
});

test('legacy mode omits version snapshot', () => {
    run('multiAccountEnabled = false');
    assert.equal(run("selectedKBExpectedVersions(['b'])"), undefined);
});

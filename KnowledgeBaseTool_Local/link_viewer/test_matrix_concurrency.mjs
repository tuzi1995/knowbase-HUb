import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const source = fs.readFileSync(new URL('./app_v8.js', import.meta.url), 'utf8');
function context() {
    const start = source.indexOf('function matrixRowVersions(');
    const end = source.indexOf('async function toggleMatrixConfig(', start);
    const ctx = vm.createContext({});
    vm.runInContext("let currentMatrixData = []; let matrixColumns = ['P1', 'P2']; let multiAccountEnabled = true; const selectedMatrixVersions = new Map();" + source.slice(start, end), ctx);
    return expression => vm.runInContext(expression, ctx);
}
test('selection keeps original versions across refreshed rows', () => {
    const run = context();
    run("currentMatrixData = [{question_wiki_id:'K1',products:{P1:{matrix_version:3}}}]; rememberMatrixSelection('K1'); currentMatrixData[0].products.P1.matrix_version = 4;");
    assert.equal(run("matrixSelectedExpectedVersions(['K1'],'P1').K1"), 3);
    assert.equal(run("matrixSelectedExpectedVersions(['K1'],'P2').K1"), 0);
    run("rememberMatrixSelection('K1')");
    assert.equal(run("matrixSelectedExpectedVersions(['K1'],'P1').K1"), 4);
});
test('invalid or absent versions block the whole batch', () => {
    const run = context();
    for (const value of ['null', 'undefined', "'3'", 'false', '-1', '1.5']) {
        run("currentMatrixData = [{question_wiki_id:'K1',products:{P1:{matrix_version:" + value + "}}}]; rememberMatrixSelection('K1')");
        assert.throws(() => run("matrixSelectedExpectedVersions(['K1'],'P1')"), /缺少可信矩阵版本/);
    }
    run("currentMatrixData = []; rememberMatrixSelection('missing')");
    assert.throws(() => run("matrixSelectedExpectedVersions(['missing'],'P1')"), /缺少可信矩阵版本/);
});
test('single-account mode preserves the legacy request format', () => {
    const run = context();
    run('multiAccountEnabled = false');
    assert.equal(run("matrixSelectedExpectedVersions(['missing'],'P1')"), undefined);
});
test('bulk conflict preserves selection, target and modal', async () => {
    const start = source.indexOf('async function confirmMatrixBulkConfigModal(');
    const end = source.indexOf('function openSyncMatrixModal(', start);
    const calls = [];
    const ctx = vm.createContext({
        document:{getElementById:()=>({value:'P1'})},
        api:async (...args)=>{calls.push(args); return {success:false,message:'版本冲突'};},
        showToast:()=>{}, closeMatrixBulkConfigModal:()=>{throw Error('must preserve modal');},
        cancelMatrixSelection:()=>{throw Error('must preserve selection');}
    });
    vm.runInContext("let selectedMatrixRows = new Set(['K1']); let matrixColumns = ['P1']; let currentMatrixData = [{question_wiki_id:'K1',products:{P1:{is_configured:false}}}]; let matrixBulkPendingIsConfigured = true; let multiAccountEnabled = true; function matrixSelectedExpectedVersions(){return {K1:3};}" + source.slice(start,end), ctx);
    await vm.runInContext('confirmMatrixBulkConfigModal()', ctx);
    assert.equal(calls.length, 1);
    assert.equal(calls[0][2].expected_versions.K1, 3);
    assert.equal(vm.runInContext('selectedMatrixRows.size', ctx), 1);
    assert.equal(vm.runInContext('matrixBulkPendingIsConfigured', ctx), true);
});

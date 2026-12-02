import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fileURLToPath } from 'node:url';

const html = readFileSync(fileURLToPath(new URL('./index.html', import.meta.url)), 'utf8');
const app = readFileSync(fileURLToPath(new URL('./app_v8.js', import.meta.url)), 'utf8');
const archiveStart = html.indexOf('<div id="archiveView"');
const archiveEnd = html.indexOf('<div id="newProductEntryView"', archiveStart);
const archiveMarkup = html.slice(archiveStart, archiveEnd);
const appArchiveStart = app.indexOf('let archiveBatches = []');
const appArchiveEnd = app.indexOf('async function createArchiveBatch()', appArchiveStart);
const archiveScript = app.slice(appArchiveStart, appArchiveEnd);

test('archive view has one unified search field and a separate batch-creation field', () => {
  assert.equal((archiveMarkup.match(/id="archiveSearchQ"/g) || []).length, 1);
  assert.match(archiveMarkup, /搜索批次名称 \/ 问题 \/ 答案 \/ 型号/);
  assert.match(archiveMarkup, /id="archiveBatchName" aria-label="新建归档批次名称"/);
  assert.match(archiveMarkup, /id="archiveSearchResultsBody"/);
  assert.match(archiveMarkup, /批次创建时间/);
  assert.match(archiveMarkup, /archiveSearchPrevBtn/);
  assert.match(archiveMarkup, /id="archiveSearchResultsContainer"[^>]+style="display:none;/);
  assert.match(archiveMarkup, /id="archiveSearchPagination"[^>]+style="display:none;/);
});

test('archive search requests paginated matches and renders KB fields with batch context', () => {
  assert.match(archiveScript, /api\(`\/archives\/search\?\$\{params\.toString\(\)\}`\)/);
  assert.match(archiveScript, /item\.batch_created_at/);
  assert.match(archiveScript, /item\.question/);
  assert.match(archiveScript, /item\.answer/);
  assert.match(archiveScript, /item\.products/);
  assert.match(archiveScript, /requestSeq !== archiveSearchRequestSeq/);
});

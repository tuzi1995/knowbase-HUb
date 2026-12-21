import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import test from 'node:test';
import vm from 'node:vm';

const source = readFileSync(new URL('./app_v8.js', import.meta.url), 'utf8');
const slice = (start, end) => {
    const offset = source.indexOf(start);
    const limit = source.indexOf(end, offset);
    assert.ok(offset >= 0 && limit > offset, start);
    return source.slice(offset, limit);
};

function setup() {
    const textarea = {
        value: '',
        dispatchEvent() {
            preview.innerHTML = context.__kbEditRenderPreviewDiffHtml(initial, textarea.value);
        },
    };
    const initial = '- 请完全取出清洁液盒后，再向内添加石头官方清洁液；该清洁液无需加水稀释，可直接添加使用。';
    const preview = { innerHTML: initial };
    const timers = new Map();
    let timerId = 0;
    const context = vm.createContext({
        document: { getElementById: id => id === 'answerEditor' ? textarea : { style: {} } },
        window: { toastui: { Editor: class {
            constructor(options) { this.markdown = options.initialValue; this.handlers = {}; }
            on(event, handler) { this.handlers[event] = handler; }
            getMarkdown() { return this.markdown; }
            setMarkdown(value) { this.markdown = value; this.handlers.change?.(); }
        } } },
        Event: class {},
        setTimeout(callback) { timers.set(++timerId, callback); return timerId; },
        clearTimeout(id) { timers.delete(id); },
    });
    vm.runInContext([
        slice('function _escapeHtml(', 'function getModDuplicateIdSet('),
        slice('function _tokenizeForDiff(', 'function _renderDiff('),
        slice('function __kbEditTokenizePreviewDiff(', 'function __kbEditGetInitialValue('),
        slice('let __kbAnswerTui =', 'function __kbAnswerInsertText('),
    ].join('\n'), context);
    // Layout does not affect answer synchronization.
    context.__kbAnswerScheduleLayoutRefresh = () => {};
    context.__kbAnswerSetMarkdown(initial);
    return { context, textarea, preview, timers, initial, editor: context.__kbAnswerEnsureTui() };
}

test('typing, deleting and undo immediately synchronize the answer and its highlighted preview', () => {
    const { editor, textarea, preview, initial } = setup();
    editor.setMarkdown(initial + 'qin');
    assert.equal(textarea.value, editor.getMarkdown());
    assert.equal(preview.innerHTML, initial + '<span class="kb-preview-diff-add">qin</span>');
    editor.setMarkdown(initial);
    assert.equal(textarea.value, initial);
    assert.equal(preview.innerHTML, initial);
    editor.setMarkdown(initial.replace('添加使用', '使用'));
    assert.equal(textarea.value, editor.getMarkdown());
    assert.equal(preview.innerHTML, initial.replace('添加使用', '<span class="kb-preview-diff-del">添加</span>使用'));
    editor.setMarkdown(initial);
    assert.equal(preview.innerHTML, initial);
});

test('programmatic replacements and pending callbacks keep the preview consistent', () => {
    const { context, textarea, preview, editor, timers, initial } = setup();
    editor.setMarkdown(initial + 'qin');
    context.__kbAnswerSetMarkdown(initial);
    for (const callback of timers.values()) callback();
    assert.equal(editor.getMarkdown(), initial);
    assert.equal(textarea.value, initial);
    assert.equal(preview.innerHTML, initial);
});

test('real ToastUI input, undo and replacements keep the rendered preview synchronized', async () => {
    const require = createRequire(import.meta.url);
    const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
    const browser = await chromium.launch({
        headless: true,
        ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH } : {}),
    });
    try {
        const page = await browser.newPage();
        await page.setContent(
            '<form id="kbEditForm"><div id="answerTuiEditorWrap"><div id="answerTuiEditor"></div></div>' +
            '<textarea id="answerEditor" name="answer" hidden></textarea></form>' +
            '<div id="kbEditPreviewAnswer"></div>'
        );
        await page.addScriptTag({ path: fileURLToPath(new URL('./vendor/toastui-editor-all.min.js', import.meta.url)) });
        await page.addScriptTag({ content: [
            'let __kbEditInitialDigest = null;',
            slice('function _escapeHtml(', 'function getModDuplicateIdSet('),
            slice('function _tokenizeForDiff(', 'function _renderDiff('),
            slice('function __kbEditTokenizePreviewDiff(', 'function __kbEditBuildPreviewItemMap('),
            slice('let __kbAnswerTui =', 'function __kbAnswerInsertText('),
        ].join('\n') });
        const before = '- 请完全取出清洁液盒后，再向内添加石头官方清洁液；该清洁液无需加水稀释，可直接添加使用。';
        await page.evaluate(before => {
            __kbAnswerSetMarkdown(before);
            __kbEditInitialDigest = { answer: before };
            document.getElementById('kbEditForm').addEventListener('input', () => {
                __kbEditRenderPreviewTextDiff(
                    'kbEditPreviewAnswer', 'answer', document.getElementById('answerEditor').value, '暂无答案内容'
                );
            }, true);
        }, before);
        const assertPreview = async () => {
            const state = await page.evaluate(() => {
                const preview = document.getElementById('kbEditPreviewAnswer');
                const current = preview.cloneNode(true);
                current.querySelectorAll('.kb-preview-diff-del').forEach(element => element.remove());
                const original = preview.cloneNode(true);
                original.querySelectorAll('.kb-preview-diff-add').forEach(element => element.remove());
                return {
                    editor: __kbAnswerTui.getMarkdown().trim(),
                    textarea: document.getElementById('answerEditor').value.trim(),
                    preview: current.textContent,
                    original: original.textContent,
                    added: Array.from(preview.querySelectorAll('.kb-preview-diff-add'), el => el.textContent).join(''),
                    deleted: Array.from(preview.querySelectorAll('.kb-preview-diff-del'), el => el.textContent).join(''),
                };
            });
            assert.equal(state.textarea, state.editor);
            assert.equal(state.preview, state.editor);
            assert.equal(state.original, before);
            return state;
        };
        await page.evaluate(() => { __kbAnswerTui.moveCursorToEnd(); __kbAnswerTui.focus(); });
        await page.keyboard.type('qin');
        assert.equal((await assertPreview()).added, 'qin');
        for (let i = 0; i < 3; i++) await page.keyboard.press('Backspace');
        assert.equal((await assertPreview()).added, '');
        await page.evaluate(() => __kbAnswerTui.insertText('新增'));
        assert.equal((await assertPreview()).added, '新增');
        await page.keyboard.press('ControlOrMeta+z');
        await assertPreview();
        await page.evaluate(before => __kbAnswerSetMarkdown(before.replace('添加使用', '使用')), before);
        assert.equal((await assertPreview()).deleted, '添加');
        await page.evaluate(before => __kbAnswerSetMarkdown(before), before);
        assert.equal((await assertPreview()).deleted, '');
        // Loading an answer still cleans duplicate prefixes on the same line.
        await page.evaluate(() => __kbAnswerSetMarkdown('1. 1. 内容'));
        assert.equal(await page.evaluate(() => document.getElementById('answerEditor').value), '1. 内容');

        // Enter creates an empty list item between two existing items in WYSIWYG mode.
        await page.evaluate(() => {
            __kbAnswerSetMarkdown('1. 第一项\n2. 第二项\n\n末尾段落');
            __kbAnswerTui.changeMode('wysiwyg');
            __kbAnswerTui.focus();
            // The list, first list item and paragraph each occupy one opening position.
            __kbAnswerTui.setSelection(3 + '第一项'.length);
        });
        const selectionItem = () => {
            const { anchorNode } = window.getSelection();
            const element = anchorNode?.nodeType === Node.ELEMENT_NODE ? anchorNode : anchorNode?.parentElement;
            return element?.closest('li');
        };
        await page.waitForFunction(`(${selectionItem})()?.textContent === '第一项'`);
        await page.keyboard.press('Enter');
        assert.equal(await page.evaluate(`(${selectionItem})()?.textContent`), '');
        await page.keyboard.insertText('新增项');
        assert.deepEqual(await page.locator('.toastui-editor-ww-container ol li').allTextContents(), ['第一项', '新增项', '第二项']);
        assert.match(await page.locator('#answerEditor').inputValue(), /^1\. 第一项\n2\. 新增项\n3\. 第二项\n+末尾段落$/);
    } finally {
        await browser.close();
    }
});

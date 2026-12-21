import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

const require = createRequire(import.meta.url);
const source = readFileSync(new URL('./app_v8.js', import.meta.url), 'utf8');
const editorSource = source.slice(source.indexOf('let __kbAnswerTui ='), source.indexOf('function __kbAnswerInsertText('));
const editorMarkup = '<div id="answerTuiEditorWrap"><div id="answerTuiEditor"></div></div>' +
    '<textarea id="answerEditor" hidden></textarea>';

test('answer editor recognizes pasted numbering, applies list formatting once and closes numbering gaps', async t => {
    const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
    const browser = await chromium.launch({
        ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH } : {}),
    });
    t.after(() => browser.close());
    const page = await browser.newPage();
    await page.clock.install();
    const origin = 'http://localhost';
    await page.context().grantPermissions(['clipboard-read', 'clipboard-write'], { origin });
    await page.route(`${origin}/`, route => route.fulfill({ contentType: 'text/html', body: editorMarkup }));
    await page.goto(`${origin}/`);
    await page.addStyleTag({ path: fileURLToPath(new URL('./vendor/toastui-editor.min.css', import.meta.url)) });
    await page.addScriptTag({ path: fileURLToPath(new URL('./vendor/toastui-editor-all.min.js', import.meta.url)) });
    await page.addScriptTag({ content: editorSource });

    const load = text => page.evaluate(text => __kbAnswerSetMarkdown(text), text);
    const select = (from, to) => page.evaluate(([from, to]) => {
        __kbAnswerTui.focus();
        __kbAnswerTui.setSelection(from, to);
    }, [from, to]);
    const paste = async text => {
        await page.evaluate(text => navigator.clipboard.writeText(text), text);
        await page.keyboard.press('ControlOrMeta+v');
    };
    const assertAnswer = async expected => {
        assert.equal(await page.evaluate(() => __kbAnswerTui.getMarkdown()), expected);
        assert.equal(await page.locator('#answerEditor').inputValue(), expected);
    };

    await t.test('paste converts numbers into a single list and keeps the continuation text', async () => {
        await load('');
        await select([1, 1]);
        await paste('#### 操作步骤\r\n1.取出盒子\r\n提示：拿稳盖板\r\n2、加入清洁液\r\n3．装回盒子\r\n\r\n提示：\r\n* 使用官方清洁液');
        await assertAnswer('#### 操作步骤\n1. 取出盒子\n提示：拿稳盖板\n2. 加入清洁液\n3. 装回盒子\n\n提示：\n* 使用官方清洁液');
        assert.equal(await page.locator('.toastui-editor-md-preview ol > li').count(), 3);
    });

    await t.test('the numbered-list button converts existing plaintext numbers', async () => {
        await load('#### 操作步骤\n1.取出盒子\n提示：拿稳盖板\n2.加入清洁液\n3.装回盒子');
        await select([2, 1], [5, 8]);
        await page.getByRole('button', { name: 'Ordered list', exact: true }).click();
        const expected = '#### 操作步骤\n1. 取出盒子\n提示：拿稳盖板\n2. 加入清洁液\n3. 装回盒子';
        await assertAnswer(expected);
        await select([2, 1], [5, 8]);
        await page.getByRole('button', { name: 'Ordered list', exact: true }).click();
        await assertAnswer(expected);
    });

    await t.test('plain text lists that start above 1 can be converted without duplicating markers', async () => {
        const text = '请依次操作：\n3. 第三步\n4. 第四步';
        await load(text);
        await select([2, 1], [3, 7]);
        await page.getByRole('button', { name: 'Ordered list', exact: true }).click();
        await assertAnswer('请依次操作：\n\n3. 第三步\n4. 第四步');
        assert.equal(await page.locator('.toastui-editor-md-preview ol').getAttribute('start'), '3');
    });

    await t.test('deletion and undo carry the numbering and answer value together', async () => {
        const original = '1. 取出盒子\n2. 加入清洁液\n3. 装回盒子';
        await load(original);
        await page.clock.fastForward(600);
        await select([2, 1], [3, 1]);
        await page.keyboard.press('Backspace');
        await assertAnswer('1. 取出盒子\n2. 装回盒子');
        await page.keyboard.press('ControlOrMeta+z');
        await assertAnswer(original);
        await page.keyboard.press('ControlOrMeta+Shift+z');
        await assertAnswer('1. 取出盒子\n2. 装回盒子');
    });

    await t.test('deleting the first item preserves list recognition after an intro', async () => {
        const intro = '请依次操作：';
        await load(`${intro}\n1. 取出盒子\n2. 加入清洁液\n3. 装回盒子`);
        await select([2, 1], [3, 1]);
        await page.keyboard.press('Backspace');
        await assertAnswer(`${intro}\n1. 加入清洁液\n2. 装回盒子`);
        assert.equal(await page.locator('.toastui-editor-md-preview ol > li').count(), 2);
    });

    await t.test('deletion preserves numbering in nested and separate lists', async () => {
        await load('4. 第一步\n5. 第二步\n6. 第三步\n   1. 子步骤\n   2. 另一子步骤\n\n提示：\n\n1. 注意安全\n3. 保持干燥');
        await select([2, 1], [3, 1]);
        await page.keyboard.press('Backspace');
        await assertAnswer('4. 第一步\n5. 第三步\n   1. 子步骤\n   2. 另一子步骤\n\n提示：\n\n1. 注意安全\n3. 保持干燥');
    });

    await t.test('deletion from a two-digit sequence keeps the remaining nesting', async () => {
        await load('8. 第一步\n9. 第二步\n10. 第三步\n    1. 子步骤\n    2. 另一子步骤');
        await select([2, 1], [3, 1]);
        await page.keyboard.press('Backspace');
        await assertAnswer('8. 第一步\n9. 第三步\n    1. 子步骤\n    2. 另一子步骤');
        assert.equal(await page.locator('.toastui-editor-md-preview ol ol li').count(), 2);
    });

    await t.test('pasted decimals and fenced code keep their original text', async () => {
        await load('');
        await select([1, 1]);
        const text = '1.5 升水\n\n```text\n1.示例\n3. 示例\n```';
        await paste(text);
        await assertAnswer(text);
    });
});

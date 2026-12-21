import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE_PATH || 'playwright');
const script = fileURLToPath(new URL('./account_management.js', import.meta.url));

async function setup() {
    const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH });
    const page = await browser.newPage({ viewport: { width: 700, height: 500 } });
    await page.setContent('<div class="workbench-header-actions"></div>');
    await page.evaluate(() => {
        window.accountsPending = false;
        window.deletedAccounts = [];
        window.accounts = [
            { id: 10, username: 'admin', role: 'owner', active: true },
            { id: 1, username: 'synthetic-member', role: 'member', active: true },
        ];
        window.fetch = async (url, options = {}) => {
            if (options.method === 'DELETE') {
                window.deletedAccounts.push(url);
                if (window.deleteFails) return { ok: false, json: async () => ({ message: '删除失败，请重试' }) };
                window.accounts = window.accounts.filter(account => url !== '/api/accounts/' + account.id);
                return { ok: true, json: async () => ({ success: true }) };
            }
            if (url === '/api/accounts' && window.accountsPending) {
                await new Promise(resolve => { window.finishAccounts = resolve; });
            }
            const data = url === '/api/status' ? { logged_in: true, role: 'owner' }
                : url === '/api/accounts' ? {
                    accounts: window.accounts,
                    available_permissions: { knowledge_base: ['view', 'edit'] },
                } : { account: { permissions: [] } };
            return { ok: true, json: async () => data };
        };
    });
    await page.addScriptTag({ path: script });
    await page.evaluate(() => window.dispatchEvent(new Event('DOMContentLoaded')));
    await page.getByRole('button', { name: '账号管理', exact: true }).waitFor();
    return { browser, page };
}

function accountCard(page, username) {
    return page.locator('.am-account').filter({ has: page.getByText(username, { exact: true }) });
}

test('account styling is ready before opening and permissions retain the selected member', async () => {
    const { browser, page } = await setup();
    try {
        const opener = page.getByRole('button', { name: '账号管理', exact: true });
        assert.equal(await opener.evaluate(node => getComputedStyle(node).display), 'inline-flex');
        await opener.click();
        await accountCard(page, 'synthetic-member').getByRole('button', { name: '配置权限' }).click();
        const dialog = page.getByRole('dialog');
        await dialog.getByText('子账号 · synthetic-member', { exact: true }).waitFor();
        const view = dialog.getByRole('checkbox', { name: '查看' });
        await view.check();
        assert.equal(await view.isChecked(), true);
        await dialog.getByRole('button', { name: '返回' }).click();
        await accountCard(page, 'synthetic-member').waitFor();
        assert.equal(await page.locator('#am-styles').count(), 1);
    } finally { await browser.close(); }
});

for (const action of ['header', 'escape', 'backdrop']) {
    test('account manager closes via ' + action + ' and restores focus', async () => {
        const { browser, page } = await setup();
        try {
            await page.getByRole('button', { name: '账号管理', exact: true }).click();
            const dialog = page.getByRole('dialog');
            await dialog.getByRole('button', { name: '配置权限' }).waitFor();
            const close = dialog.getByRole('button', { name: '关闭账号管理', exact: true });
            await close.waitFor({ timeout: 1500 });
            const box = await close.boundingBox();
            const panel = await dialog.boundingBox();
            assert.ok(box.x > panel.x + panel.width / 2 && box.y < panel.y + 80);
            if (action === 'header') await close.click();
            if (action === 'escape') await page.keyboard.press('Escape');
            if (action === 'backdrop') await page.mouse.click(2, 2);
            assert.equal(await dialog.count(), 0);
            assert.equal(await page.getByRole('button', { name: '账号管理', exact: true }).evaluate(node => node === document.activeElement), true);
        } finally { await browser.close(); }
    });
}

test('permission editor retains close control', async () => {
    const { browser, page } = await setup();
    try {
        await page.getByRole('button', { name: '账号管理', exact: true }).click();
        await page.getByRole('button', { name: '配置权限' }).click();
        await page.getByRole('button', { name: '保存权限' }).waitFor();
        await page.getByRole('button', { name: '关闭账号管理', exact: true }).click({ timeout: 1500 });
        assert.equal(await page.getByRole('dialog').count(), 0);
    } finally { await browser.close(); }
});

test('deleting a member requires confirmation and never offers owner deletion', async () => {
    const { browser, page } = await setup();
    try {
        await page.getByRole('button', { name: '账号管理', exact: true }).click();
        const remove = page.getByRole('button', { name: '删除子账号', exact: true });
        await remove.waitFor();
        assert.equal(await remove.count(), 1);
        const owner = accountCard(page, 'admin');
        const member = accountCard(page, 'synthetic-member');
        assert.equal(await owner.getByText('主账号', { exact: true }).count(), 1);
        assert.equal(await owner.getByRole('button').count(), 0);
        page.once('dialog', dialog => dialog.dismiss());
        await remove.click();
        assert.deepEqual(await page.evaluate(() => window.deletedAccounts), []);
        assert.equal(await member.getByText('启用', { exact: true }).count(), 1);
        let confirmation = '';
        page.once('dialog', async dialog => { confirmation = dialog.message(); await dialog.accept(); });
        await remove.click();
        await page.waitForFunction(() => window.deletedAccounts.length === 1);
        await member.waitFor({ state: 'detached' });
        assert.match(confirmation, /synthetic-member/);
        assert.match(confirmation, /无法重新启用/);
        assert.deepEqual(await page.evaluate(() => window.deletedAccounts), ['/api/accounts/1']);
        assert.equal(await remove.count(), 0);
        assert.equal(await owner.getByText('主账号', { exact: true }).count(), 1);
    } finally { await browser.close(); }
});

test('failed member deletion shows an error and preserves the row', async () => {
    const { browser, page } = await setup();
    try {
        await page.evaluate(() => { window.deleteFails = true; });
        await page.getByRole('button', { name: '账号管理', exact: true }).click();
        const alert = new Promise(resolve => page.on('dialog', async dialog => {
            if (dialog.type() === 'confirm') await dialog.accept();
            else { const message = dialog.message(); await dialog.accept(); resolve(message); }
        }));
        await page.getByRole('button', { name: '删除子账号', exact: true }).click();
        assert.equal(await alert, '删除失败，请重试');
        assert.equal(await accountCard(page, 'synthetic-member').getByText('启用', { exact: true }).count(), 1);
    } finally { await browser.close(); }
});

test('close is available during loading and completion does not reopen modal', async () => {
    const { browser, page } = await setup();
    try {
        await page.evaluate(() => { window.accountsPending = true; });
        await page.getByRole('button', { name: '账号管理', exact: true }).click();
        await page.getByRole('button', { name: '关闭账号管理', exact: true }).click({ timeout: 1500 });
        await page.evaluate(() => window.finishAccounts());
        assert.equal(await page.getByRole('dialog').count(), 0);
        await page.evaluate(() => { window.accountsPending = false; });
        await page.getByRole('button', { name: '账号管理', exact: true }).click();
        await page.getByRole('button', { name: '配置权限' }).waitFor();
        assert.equal(await page.getByRole('dialog').count(), 1);
        await page.keyboard.press('Escape');
        assert.equal(await page.getByRole('dialog').count(), 0);
    } finally { await browser.close(); }
});

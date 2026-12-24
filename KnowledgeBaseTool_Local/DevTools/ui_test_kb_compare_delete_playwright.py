"""Run explicitly with pytest and Playwright WebKit. No live server is used."""
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

from DevTools.test_kb_revision_atomicity import revision_client


VIEWER = Path(__file__).resolve().parents[1] / 'link_viewer'


def test_knowledge_compare_single_delete(revision_client):
    client, http = revision_client
    rows = client.tables['knowledge_base_v1']
    rows[:] = [dict(rows[0], question_wiki_id=f'ICWIKI00{i}', content_version=i) for i in (1, 2, 3)]
    submissions = []

    def respond(route):
        request = route.request
        path = urlsplit(request.url).path
        if path == '/api/status':
            return route.fulfill(json={'logged_in': True, 'username': 'tester'})
        if path == '/api/kb/compare/rows':
            ids = parse_qs(urlsplit(request.url).query)['ids'][0].split(',')
            return route.fulfill(json={'success': True, 'data': [r for r in rows if r['question_wiki_id'] in ids]})
        if path == '/api/kb/data':
            return route.fulfill(json={'success': True, 'data': rows, 'total': len(rows)})
        if path == '/api/kb/modifications':
            return route.fulfill(json=http.get('/api/kb/modifications?operation=delete').get_json())
        if path == '/api/kb/compare/ai_merge':
            return route.fulfill(json={'success': True, 'data': {
                'recommend_merge': True, 'question': '清洁步骤', 'answer': '测试草稿',
            }})
        if request.method == 'POST':
            submissions.append((path, request.post_data_json))
            if path == '/api/kb/delete':
                res = http.post(path, json=request.post_data_json)
                return route.fulfill(status=res.status_code, json=res.get_json())
        if path.startswith('/api/'):
            return route.fulfill(json={'success': True, 'data': [], 'total': 0})
        asset = VIEWER / (path.lstrip('/') or 'index.html')
        if asset.is_file() and asset.resolve().is_relative_to(VIEWER):
            return route.fulfill(path=asset)
        route.abort()

    with sync_playwright() as pw:
        browser = pw.webkit.launch(executable_path=os.getenv('KMATRIX_WEBKIT_BIN'))
        page = browser.new_page(viewport={'width': 1440, 'height': 980})
        page.set_default_timeout(3500)
        page.route('**/*', respond)
        page.goto('http://compare.test/')
        page.locator('#tab-kbCompareView').click()
        ids = page.locator('#kbCompareIdInput')
        ids.fill('ICWIKI001\nICWIKI002\nICWIKI003')
        page.locator('#kbCompareRunBtn').click()
        detail = page.locator('#kbCompareDetail')
        duplicate = detail.locator('article').filter(has_text='ICWIKI002')
        dialog = page.locator('#dangerConfirmModal')
        duplicate.get_by_text('删除此条').click()
        expect(dialog).to_contain_text('ICWIKI002')
        expect(dialog).to_contain_text('如何清洁？')
        dialog.get_by_text('取消').click()
        assert submissions == []
        page.locator('#kbCompareSameModeBtn').click()
        duplicate.get_by_text('删除此条').click()
        dialog.locator('.btn-confirm').click()
        expect(duplicate).to_have_count(0)
        expect(ids).to_have_value('ICWIKI001\nICWIKI003')
        expect(detail.locator('article')).to_have_count(2)
        assert submissions == [('/api/kb/delete', {
            'ids': ['ICWIKI002'], 'expected_versions': {'ICWIKI002': 2}, 'change_source': '知识对比',
        })]
        logs = http.get('/api/kb/modifications?operation=delete').get_json()['data']
        assert [(item['kb_id'], item['source_module']) for item in logs] == [('ICWIKI002', '知识对比')]

        # 主记录在对比后被更新，拒绝删除并保留草稿，重新对比后可再提交。
        page.locator('#kbCompareDiffModeBtn').click()
        primary = detail.locator('article').filter(has_text='ICWIKI001')
        primary.get_by_text('设为主记录').click()
        page.locator('#kbCompareGenerateDraftBtn').click()
        draft = page.locator('#kbCompareMergeDraft')
        expect(draft).to_contain_text('测试草稿')
        rows[0]['content_version'] = 4
        primary.get_by_text('删除此条').click()
        expect(dialog).to_contain_text('删除当前主记录')
        expect(dialog).to_contain_text('当前合并草稿将清空')
        dialog.locator('.btn-confirm').click()
        expect(page.locator('#toast-container')).to_contain_text('知识版本已变化')
        expect(draft).to_contain_text('测试草稿')
        expect(primary.get_by_text('删除此条')).to_be_enabled()
        page.locator('#kbCompareRunBtn').click()
        primary.get_by_text('设为主记录').click()
        page.locator('#kbCompareGenerateDraftBtn').click()
        expect(draft).to_contain_text('测试草稿')
        primary.get_by_text('删除此条').click()
        dialog.locator('.btn-confirm').click()
        expect(primary).to_have_count(0)
        expect(detail).to_contain_text('ICWIKI003')
        expect(draft).not_to_contain_text('提交到修改记录')
        expect(detail.get_by_text('删除此条')).to_have_count(0)
        expect(draft).to_contain_text('仅剩 1 条')
        page.locator('#tab-modificationsView').click()
        logs_table = page.locator('#modTableBody')
        expect(logs_table).to_contain_text('知识对比')
        expect(logs_table).to_contain_text('ICWIKI002')
        expect(logs_table).to_contain_text('ICWIKI001')
        expect(logs_table).not_to_contain_text('ICWIKI003')
        browser.close()

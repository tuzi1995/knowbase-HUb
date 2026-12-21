(function () {
  'use strict';
  var moduleNames = { knowledge_base: '知识库', matrix: '机型矩阵', new_product_entry: '新品录入', modification_records: '修改记录' };
  var actionNames = { view: '查看', create: '新增', edit: '编辑', delete: '删除', import: '导入', export: '导出', manage: '管理', review: '复核和提交', publish: '正式发布' };
  var overlay;
  var closeManager;
  async function api(path, options) {
    var response = await fetch(path, Object.assign({ credentials: 'same-origin', headers: { 'Content-Type': 'application/json' } }, options || {}));
    var data = await response.json();
    if (!response.ok) throw new Error(data.message || '操作失败');
    return data;
  }
  function element(tag, text) { var node = document.createElement(tag); if (text) node.textContent = text; return node; }
  function button(text, callback) {
    var node = element('button', text); node.type = 'button'; node.className = 'action-btn btn-secondary-outline';
    node.addEventListener('click', async function () { try { await callback(); } catch (error) { alert(error.message || '操作失败'); } });
    return node;
  }
  async function openManager() {
    if (closeManager) closeManager();
    var opener = document.activeElement;
    overlay = element('div'); overlay.style.cssText = 'position:fixed;inset:0;z-index:9999;background:rgba(0,0,0,.5);display:flex;align-items:center;justify-content:center;padding:20px';
    var currentOverlay = overlay;
    var panel = element('section'); panel.style.cssText = 'background:white;color:#1f2937;border-radius:12px;width:min(900px,100%);max-height:90vh;overflow:hidden;display:flex;flex-direction:column;box-sizing:border-box';
    panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', '账号管理'); panel.setAttribute('aria-modal', 'true');
    var header = element('div'); header.style.cssText = 'display:flex;align-items:center;justify-content:space-between;gap:16px;padding:18px 24px;border-bottom:1px solid #e5e7eb;flex-shrink:0';
    var title = element('h2', '账号管理'); title.style.cssText = 'margin:0;font-size:22px';
    var content = element('div'); content.style.cssText = 'padding:20px 24px;overflow:auto;min-height:0';
    var previousOverflow = document.body.style.overflow;
    function close() {
      currentOverlay.remove();
      document.removeEventListener('keydown', handleKey);
      document.body.style.overflow = previousOverflow;
      if (overlay === currentOverlay) { overlay = null; closeManager = null; }
      if (opener && opener.isConnected) opener.focus();
    }
    function handleKey(event) {
      if (event.key === 'Escape') { event.preventDefault(); close(); }
      if (event.key === 'Tab') {
        var focusable = Array.from(panel.querySelectorAll('button,input,select,textarea,a[href],[tabindex="0"]')).filter(function (node) { return !node.disabled && node.getClientRects().length; });
        var first = focusable[0], last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      }
    }
    var closeButton = button('×', close);
    closeButton.setAttribute('aria-label', '关闭账号管理'); closeButton.title = '关闭（Esc）';
    closeButton.style.cssText = 'font-size:26px;line-height:1;width:40px;height:40px;padding:0;flex-shrink:0;display:flex;align-items:center;justify-content:center;cursor:pointer';
    header.appendChild(title); header.appendChild(closeButton);
    panel.appendChild(header); panel.appendChild(content);
    overlay.appendChild(panel); document.body.appendChild(overlay);
    overlay.addEventListener('click', function (event) { if (event.target === currentOverlay) close(); });
    closeManager = close; document.addEventListener('keydown', handleKey);
    document.body.style.overflow = 'hidden'; closeButton.focus();
    content.appendChild(element('p', '正在加载账号…'));
    async function render() {
      var data = await api('/api/accounts'); content.replaceChildren();
      title.textContent = '账号管理';
      content.appendChild(element('p', '新账号默认无业务权限。临时密码只显示一次，请妥善交付。'));
      var username = element('input'); username.placeholder = '子账号用户名'; username.maxLength = 80; content.appendChild(username);
      content.appendChild(button('创建子账号', async function () {
        var result = await api('/api/accounts', { method: 'POST', body: JSON.stringify({ username: username.value }) });
        alert('临时密码，请立即保存并安全交付：' + result.temporary_password); await render();
      }));
      content.appendChild(button('查看账号操作记录', async function () {
        var audit = await api('/api/account-audit');
        alert(audit.entries.map(function (entry) { return entry.created_at + ' ' + entry.actor + ' → ' + entry.target + ' ' + entry.action; }).join('\n') || '暂无记录');
      }));
      for (var account of data.accounts) {
        var row = element('div'); row.style.cssText = 'border-top:1px solid #ddd;padding:16px 0;display:flex;gap:8px;align-items:center;flex-wrap:wrap';
        row.appendChild(element('strong', account.username + (account.role === 'owner' ? '（主账号）' : account.active ? '（启用）' : '（停用）')));
        if (account.role === 'member') {
          (function (selected) {
            row.appendChild(button('配置权限', async function () { await editPermissions(selected, data.available_permissions); }));
            row.appendChild(button(selected.active ? '停用' : '启用', async function () {
              if (!confirm('确认' + (selected.active ? '停用' : '启用') + '账号 ' + selected.username + '？')) return;
              await api('/api/accounts/' + selected.id, { method: 'PATCH', body: JSON.stringify({ active: !selected.active }) }); await render();
            }));
            row.appendChild(button('重置密码', async function () {
              if (!confirm('确认重置密码并使旧会话失效？')) return;
              var result = await api('/api/accounts/' + selected.id + '/reset-password', { method: 'POST' });
              alert('新临时密码，请立即保存并安全交付：' + result.temporary_password);
            }));
            var deleteButton = button('删除子账号', async function () {
              if (!confirm('确认删除子账号“' + selected.username + '”？删除后将立即退出登录，无法重新启用。历史操作记录和用户名保留。')) return;
              await api('/api/accounts/' + selected.id, { method: 'DELETE' }); await render();
            });
            deleteButton.style.color = '#b91c1c';
            row.appendChild(deleteButton);
          }(account));
        }
        content.appendChild(row);
      }
    }
    async function editPermissions(selected, available) {
      var detail = await api('/api/accounts/' + selected.id); content.replaceChildren(); title.textContent = '配置权限 · ' + selected.username;
      content.appendChild(element('p', '操作权限需同时勾选本模块的查看权限。新品提交还需机型矩阵的查看和复核权限。授权后请刷新页面。'));
      var current = new Set(detail.account.permissions.map(function (p) { return p.module + '.' + p.action; })); var checks = [];
      Object.entries(available).forEach(function (entry) {
        var section = element('fieldset'); section.style.cssText = 'margin:12px 0;padding:12px;border:1px solid #ddd';
        section.appendChild(element('legend', moduleNames[entry[0]] || entry[0]));
        entry[1].forEach(function (action) {
          var label = element('label'); label.style.cssText = 'display:inline-flex;gap:5px;margin:6px 14px 6px 0';
          var checkbox = element('input'); checkbox.type = 'checkbox'; checkbox.checked = current.has(entry[0] + '.' + action);
          checks.push({ node: checkbox, module: entry[0], action: action });
          label.appendChild(checkbox); label.appendChild(document.createTextNode(actionNames[action] || action)); section.appendChild(label);
        }); content.appendChild(section);
      });
      content.appendChild(button('保存权限', async function () {
        var permissions = checks.filter(function (item) { return item.node.checked; }).map(function (item) { return { module: item.module, action: item.action }; });
        await api('/api/accounts/' + selected.id, { method: 'PATCH', body: JSON.stringify({ permissions: permissions }) }); await render();
      }));
      content.appendChild(button('返回', render));
    }
    await render();
  }
  window.addEventListener('DOMContentLoaded', async function () {
    try { var status = await api('/api/status'); if (!status.logged_in || status.role !== 'owner') return;
      var actions = document.querySelector('.workbench-header-actions'); if (actions) actions.prepend(button('账号管理', openManager));
    } catch (_) { /* Multi-account mode may be disabled. */ }
  });
}());

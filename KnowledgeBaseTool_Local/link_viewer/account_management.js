(function () {
  'use strict';
  var moduleNames = { knowledge_base: '知识库', matrix: '机型矩阵', new_product_entry: '新品录入', modification_records: '修改记录' };
  var actionNames = { view: '查看', create: '新增', edit: '编辑', delete: '删除', import: '导入', export: '导出', manage: '管理', review: '复核和提交', publish: '正式发布' };
  var permissionLabels = {
    'product_catalog.mappings': '编辑分类映射', 'media.edit': '导入与编辑',
    'smart_mapping.run': '导入与比对', 'duplicate_check.run': '执行查重', 'duplicate_check.review': '保存结论',
    'kb_compare.ai_merge': '生成 AI 草稿', 'knowledge_graph.edit': '编辑关系与主题',
    'knowledge_graph.review': '复核关系', 'parameter_check.run': '同步参数与校对', 'parameter_check.review': '复核',
    'scoring.run': '执行评分', 'modification_records.manage': '创建归档', 'archives.delete': '永久删除批次',
    'quality_control.edit': '处理任务', 'quality_control.manage': '管理任务池', 'quality_control.delete': '删除任务池',
    'data_settings.import': '导入数据（批量新增）', 'data_settings.sync': '一键同步下游',
    'data_settings.edit': '重命名标签', 'data_settings.delete': '删除标签'
  };
  var overlay;
  var closeManager;
  var STYLES = [
    '.am-overlay{position:fixed;inset:0;z-index:9999;background:rgba(15,23,42,.55);backdrop-filter:blur(6px);-webkit-backdrop-filter:blur(6px);display:flex;align-items:center;justify-content:center;padding:24px;animation:am-fade-in .22s ease}',
    '@keyframes am-fade-in{from{opacity:0}to{opacity:1}}',
    '@keyframes am-slide-up{from{opacity:0;transform:translateY(14px) scale(.98)}to{opacity:1;transform:none}}',
    '.am-panel{background:var(--card,#fff);color:var(--foreground,#1f2937);border-radius:var(--radius-2xl,24px);width:min(760px,100%);max-height:88vh;overflow:hidden;display:flex;flex-direction:column;box-shadow:var(--shadow-xl,0 20px 25px rgba(0,0,0,.1));animation:am-slide-up .28s cubic-bezier(.16,1,.3,1)}',
    '.am-header{display:flex;align-items:center;gap:14px;padding:22px 26px;border-bottom:1px solid var(--border,#e5e7eb);flex-shrink:0;background:linear-gradient(180deg,rgba(0,82,255,.05),transparent)}',
    '.am-header-icon{width:42px;height:42px;border-radius:14px;flex-shrink:0;display:flex;align-items:center;justify-content:center;background:var(--gradient-primary,linear-gradient(to right,#0052FF,#4D7CFF));color:#fff;box-shadow:var(--shadow-accent,0 4px 14px rgba(0,82,255,.25))}',
    '.am-header-icon svg{width:22px;height:22px}',
    '.am-header-text{flex:1;min-width:0}',
    '.am-title{margin:0;font-size:19px;font-weight:700;letter-spacing:.01em;color:var(--foreground,#0F172A)}',
    '.am-subtitle{overflow-wrap:anywhere;margin:3px 0 0;font-size:12.5px;color:var(--muted-foreground,#64748B)}',
    '.am-content{padding:22px 26px;overflow:auto;min-height:0}',
    '.am-close{width:36px;height:36px;min-height:36px;padding:0;flex-shrink:0;display:flex;align-items:center;justify-content:center;cursor:pointer;border:none;background:transparent;border-radius:var(--radius-full,9999px);color:var(--muted-foreground,#64748B);font-size:22px;line-height:1;transition:all 180ms ease}',
    '.am-close:hover{background:var(--muted,#F1F5F9);color:var(--foreground,#0F172A)}',
    '.am-notice{display:flex;gap:10px;align-items:flex-start;padding:12px 16px;margin:0 0 18px;border-radius:var(--radius-md,12px);background:rgba(0,82,255,.06);border:1px solid rgba(0,82,255,.14);color:var(--muted-foreground,#475569);font-size:13px;line-height:1.6}',
    '.am-notice svg{width:16px;height:16px;flex-shrink:0;margin-top:2px;color:var(--accent,#0052FF)}',
    '.am-toolbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;padding:14px 16px;margin-bottom:20px;border-radius:var(--radius-lg,16px);background:var(--muted,#F8FAFC);border:1px solid var(--border,#E2E8F0)}',
    '.am-input{flex:1;min-width:200px;height:40px;padding:0 14px;border:1px solid var(--border,#E2E8F0);border-radius:var(--radius-md,12px);background:var(--card,#fff);color:var(--foreground,#0F172A);font-size:13px;outline:none;transition:border-color 180ms ease,box-shadow 180ms ease}',
    '.am-input:focus{border-color:var(--accent,#0052FF);box-shadow:0 0 0 3px rgba(0,82,255,.12)}',
    '.am-input::placeholder{color:var(--muted-foreground,#94A3B8)}',
    '.am-btn{min-height:40px;padding:9px 16px;border-radius:var(--radius-md,12px);font-size:13px;font-weight:600;border:1px solid transparent;cursor:pointer;transition:all 180ms ease;white-space:nowrap;display:inline-flex;align-items:center;gap:6px}',
    '.am-btn-primary{background:var(--gradient-primary,linear-gradient(to right,#0052FF,#4D7CFF));color:#fff;box-shadow:var(--shadow-accent,0 4px 14px rgba(0,82,255,.25))}',
    '.am-btn-primary:hover{box-shadow:var(--shadow-accent-lg,0 8px 24px rgba(0,82,255,.35));transform:translateY(-1px)}',
    '.am-btn-ghost{background:transparent;color:var(--muted-foreground,#475569);border-color:var(--border,#E2E8F0)}',
    '.am-btn-ghost:hover{background:var(--card,#fff);color:var(--foreground,#0F172A);border-color:#CBD5E1}',
    '.am-btn-danger{background:rgba(220,38,38,.06);color:#DC2626;border-color:rgba(220,38,38,.2)}',
    '.am-btn-danger:hover{background:rgba(220,38,38,.12);border-color:rgba(220,38,38,.35)}',
    '.am-section-label{display:flex;align-items:center;gap:10px;margin:0 0 12px;font-size:12px;font-weight:700;letter-spacing:.12em;color:var(--muted-foreground,#64748B);text-transform:uppercase}',
    '.am-section-label::after{content:"";flex:1;height:1px;background:var(--border,#E2E8F0)}',
    '.am-account{display:flex;align-items:center;gap:14px;padding:14px 18px;margin-bottom:10px;border-radius:var(--radius-lg,16px);border:1px solid var(--border,#E2E8F0);background:var(--card,#fff);flex-wrap:wrap;transition:border-color 180ms ease,box-shadow 180ms ease}',
    '.am-account:hover{border-color:#CBD5E1;box-shadow:var(--shadow-sm,0 1px 3px rgba(0,0,0,.06))}',
    '.am-avatar{width:38px;height:38px;flex-shrink:0;border-radius:var(--radius-full,9999px);display:flex;align-items:center;justify-content:center;font-size:15px;font-weight:700;color:#fff;background:var(--gradient-primary-diagonal,linear-gradient(135deg,#0052FF,#4D7CFF))}',
    '.am-avatar--owner{background:linear-gradient(135deg,#F59E0B,#F97316)}',
    '.am-avatar--inactive{background:#CBD5E1;color:#64748B}',
    '.am-account-info{flex:1;min-width:140px;display:flex;flex-direction:column;gap:2px}',
    '.am-account-name{font-size:14px;font-weight:600;color:var(--foreground,#0F172A);overflow-wrap:anywhere}',
    '.am-account-actions{display:flex;gap:8px;flex-wrap:wrap}',
    '.am-account-actions .am-btn{min-height:32px;padding:6px 12px;font-size:12px}',
    '.am-badge{display:inline-flex;align-items:center;gap:5px;width:fit-content;padding:2px 9px;border-radius:var(--radius-full,9999px);font-size:11px;font-weight:600;line-height:1.5}',
    '.am-badge::before{content:"";width:6px;height:6px;border-radius:var(--radius-full,9999px);background:currentColor}',
    '.am-badge--owner{background:rgba(245,158,11,.12);color:#B45309}',
    '.am-badge--active{background:rgba(22,163,74,.1);color:#15803D}',
    '.am-badge--inactive{background:var(--muted,#F1F5F9);color:var(--muted-foreground,#64748B)}',
    '.am-loading{margin:32px 0;text-align:center;color:var(--muted-foreground,#64748B);font-size:13px}',
    '.am-empty{margin:32px 0;text-align:center;color:var(--muted-foreground,#94A3B8);font-size:13px}',
    '.am-fieldset{margin:0 0 14px;padding:14px 16px;border:1px solid var(--border,#E2E8F0);border-radius:var(--radius-lg,16px);background:var(--card,#fff)}',
    '.am-fieldset legend{padding:0 8px;font-size:13px;font-weight:700;color:var(--foreground,#0F172A)}',
    '.am-check{display:inline-flex;align-items:center;gap:6px;margin:6px 14px 6px 0;padding:6px 12px;border-radius:var(--radius-md,12px);border:1px solid var(--border,#E2E8F0);cursor:pointer;font-size:12.5px;color:var(--muted-foreground,#475569);transition:all 180ms ease;user-select:none}',
    '.am-check:hover{border-color:var(--accent,#0052FF);color:var(--accent,#0052FF)}',
    '.am-check input{accent-color:var(--accent,#0052FF);margin:0;cursor:pointer}',
    '.am-check:has(input:checked){background:rgba(0,82,255,.07);border-color:rgba(0,82,255,.35);color:var(--accent,#0052FF);font-weight:600}',
    '.am-form-actions{display:flex;gap:10px;justify-content:flex-end;margin-top:18px;padding-top:16px;border-top:1px solid var(--border,#E2E8F0)}',
    '.am-permissions .am-fieldset{margin-bottom:8px;padding:5px 12px 8px}',
    '.am-permissions .am-section-label{margin:20px 0 10px}',
    '.am-permissions .am-form-actions{position:sticky;bottom:-22px;padding:12px 0;background:var(--card,#fff);z-index:1}',
    '.am-permissions .am-check{margin:4px 8px 2px 0;padding:5px 10px}',
    '.am-select-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:6px 12px;background:var(--muted,#F8FAFC);border:1px solid var(--border,#E2E8F0);border-radius:var(--radius-md,12px);font-size:12.5px;color:var(--muted-foreground,#64748B)}',
    '.am-select-all{display:inline-flex;align-items:center;gap:6px;padding:5px 0;cursor:pointer;user-select:none;font-size:13px;font-weight:600;color:var(--foreground,#0F172A)}',
    '.am-fieldset .am-select-all{margin:4px 12px 2px 0;padding-right:12px;border-right:1px solid var(--border,#E2E8F0)}',
    '.am-select-all input{margin:0;cursor:pointer;accent-color:var(--accent,#0052FF)}',
    '.am-select-all:hover,.am-select-all:has(input:checked,input:indeterminate){color:var(--accent,#0052FF)}',
    '.am-advanced{color:#994909;background:#fff2db;border-radius:4px;padding:1px 4px;font-size:11px}',
    '.am-help{border-top:1px solid var(--border,#E2E8F0);margin-top:9px;padding-top:5px;font-size:13px;line-height:1.65}',
    '.am-help p{margin:4px 0}',
    '.am-back-btn{margin-right:auto}',
    '@media (max-width:560px){.am-account-actions{width:100%}.am-toolbar{flex-direction:column;align-items:stretch}.am-input{min-width:0;flex:none}}'
  ].join('\n');
  var ICONS = {
    users: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></svg>',
    info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/></svg>'
  };
  function injectStyles() {
    if (document.getElementById('am-styles')) return;
    var style = element('style'); style.id = 'am-styles'; style.textContent = STYLES;
    document.head.appendChild(style);
  }
  async function api(path, options) {
    var response = await fetch(path, Object.assign({ credentials: 'same-origin', headers: { 'Content-Type': 'application/json' } }, options || {}));
    var data = await response.json();
    if (!response.ok) throw new Error(data.message || '操作失败');
    return data;
  }
  async function saveMemberPassword(path, payload) {
    var result = await api(path, { method: 'POST', body: JSON.stringify(payload) });
    // The server may have changed since the account list was opened.
    if (result.success !== true || 'temporary_password' in result) {
      throw new Error('未能确认指定密码已生效。请重启服务并刷新页面，再为该子账号重新设置密码。');
    }
  }
  function element(tag, text) { var node = document.createElement(tag); if (text) node.textContent = text; return node; }
  function button(text, callback, variant) {
    var node = element('button', text); node.type = 'button'; node.className = 'am-btn ' + (variant || 'am-btn-ghost');
    node.addEventListener('click', async function () { try { await callback(); } catch (error) { alert(error.message || '操作失败'); } });
    return node;
  }
  function badge(account) {
    var node;
    if (account.role === 'owner') node = element('span', '主账号'), node.className = 'am-badge am-badge--owner';
    else if (account.suspended) node = element('span', '上级停用或已撤权'), node.className = 'am-badge am-badge--inactive';
    else if (account.active) node = element('span', '启用'), node.className = 'am-badge am-badge--active';
    else node = element('span', '停用'), node.className = 'am-badge am-badge--inactive';
    return node;
  }
  function avatar(account) {
    var node = element('span', (account.username || '?').charAt(0).toUpperCase());
    node.className = 'am-avatar' + (account.role === 'owner' ? ' am-avatar--owner' : account.active ? '' : ' am-avatar--inactive');
    return node;
  }
  async function openManager() {
    if (closeManager) closeManager();
    var opener = document.activeElement;
    overlay = element('div'); overlay.className = 'am-overlay';
    var currentOverlay = overlay;
    var panel = element('section'); panel.className = 'am-panel';
    panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', '账号管理'); panel.setAttribute('aria-modal', 'true');
    var header = element('div'); header.className = 'am-header';
    var headerIcon = element('div'); headerIcon.className = 'am-header-icon'; headerIcon.innerHTML = ICONS.users;
    var headerText = element('div'); headerText.className = 'am-header-text';
    var title = element('h2', '账号管理'); title.className = 'am-title';
    var subtitle = element('p', '管理子账号、权限与登录状态'); subtitle.className = 'am-subtitle';
    headerText.appendChild(title); headerText.appendChild(subtitle);
    var content = element('div'); content.className = 'am-content';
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
    var closeButton = element('button', '×'); closeButton.type = 'button'; closeButton.className = 'am-close';
    closeButton.addEventListener('click', close);
    closeButton.setAttribute('aria-label', '关闭账号管理'); closeButton.title = '关闭（Esc）';
    header.appendChild(headerIcon); header.appendChild(headerText); header.appendChild(closeButton);
    panel.appendChild(header); panel.appendChild(content);
    overlay.appendChild(panel); document.body.appendChild(overlay);
    overlay.addEventListener('click', function (event) { if (event.target === currentOverlay) close(); });
    closeManager = close; document.addEventListener('keydown', handleKey);
    document.body.style.overflow = 'hidden'; closeButton.focus();
    var loading = element('p', '正在加载账号…'); loading.className = 'am-loading';
    content.appendChild(loading);
    function notice(text) {
      var node = element('div'); node.className = 'am-notice';
      node.innerHTML = ICONS.info;
      node.appendChild(element('span', text));
      return node;
    }
    function passwordField(label) {
      var field = element('input'); field.className = 'am-input'; field.type = 'password';
      field.autocomplete = 'new-password'; field.minLength = 6; field.required = true;
      field.placeholder = label + '（至少 6 位）'; field.setAttribute('aria-label', label);
      return field;
    }
    function validPassword(field) {
      if (Array.from(field.value).length >= 6 && field.value.trim()) return true;
      alert('密码至少为 6 个字符，不能全为空格'); field.focus(); return false;
    }
    function editPassword(selected) {
      title.textContent = '重置密码'; subtitle.textContent = '子账号 · ' + selected.username;
      content.replaceChildren(notice('无需输入旧密码。确认后，该子账号需要使用新密码重新登录。'));
      var fields = element('div'); fields.className = 'am-toolbar';
      var password = passwordField('新密码');
      var repeat = passwordField('确认新密码');
      fields.append(password, repeat);
      var actions = element('div'); actions.className = 'am-form-actions';
      var cancel = button('取消', render);
      var save = button('确认重置', async function () {
        if (!validPassword(password)) return;
        if (password.value !== repeat.value) { alert('两次输入的密码不一致'); repeat.focus(); return; }
        save.disabled = cancel.disabled = true;
        try {
          await saveMemberPassword('/api/accounts/' + selected.id + '/reset-password', { password: password.value });
          password.value = repeat.value = '';
          alert(selected.active ? '密码已重置，请使用新密码重新登录。' : '密码已重置。该账号仍处于停用状态，启用后才能登录。'); await render();
        } finally { save.disabled = cancel.disabled = false; }
      }, 'am-btn-primary');
      actions.append(cancel, save); content.append(fields, actions); password.focus();
    }
    async function render() {
      var data = await api('/api/accounts'); content.replaceChildren();
      content.classList.remove('am-permissions'); content.scrollTop = 0;
      title.textContent = '账号管理';
      var owner = data.is_owner !== false;
      subtitle.textContent = owner ? '管理全部账号、权限与登录状态' : '管理我创建的直属下级';
      var canSetPassword = data.supports_custom_password === true;
      content.appendChild(notice(canSetPassword
        ? (owner ? '新账号默认无权限，密码至少 6 位。你可以管理全部账号，包括其他人创建的下级。'
          : '只能管理自己创建的直属下级，分配自己已有的业务权限。新账号默认无权限，密码至少 6 位。')
        : '当前服务不支持指定密码，已暂停创建子账号和重置密码。请重启服务并刷新页面后再试。'));
      var toolbar = element('div'); toolbar.className = 'am-toolbar';
      var username = element('input'); username.className = 'am-input'; username.placeholder = '子账号用户名'; username.maxLength = 80;
      username.setAttribute('aria-label', '子账号用户名'); username.autocomplete = 'off';
      var password = passwordField('设置密码');
      toolbar.appendChild(username); toolbar.appendChild(password);
      var create = button('创建子账号', async function () {
        if (!username.value.trim()) { alert('请输入子账号用户名'); username.focus(); return; }
        if (!validPassword(password)) return;
        await saveMemberPassword('/api/accounts', { username: username.value, password: password.value });
        password.value = '';
        alert('子账号创建成功'); await render();
      }, 'am-btn-primary');
      create.disabled = username.disabled = password.disabled = !canSetPassword;
      toolbar.appendChild(create);
      if (owner) toolbar.appendChild(button('查看账号操作记录', async function () {
        var audit = await api('/api/account-audit');
        alert(audit.entries.map(function (entry) { return entry.created_at + ' ' + entry.actor + ' → ' + entry.target + ' ' + entry.action; }).join('\n') || '暂无记录');
      }));
      content.appendChild(toolbar);
      content.appendChild((function () { var label = element('div', '账号列表'); label.className = 'am-section-label'; return label; }()));
      if (!data.accounts.length) {
        var empty = element('p', '暂无账号'); empty.className = 'am-empty';
        content.appendChild(empty);
      }
      for (var account of data.accounts) {
        var row = element('div'); row.className = 'am-account';
        row.appendChild(avatar(account));
        var info = element('div'); info.className = 'am-account-info';
        info.appendChild(element('span', account.username)).className = 'am-account-name';
        info.appendChild(badge(account));
        if (owner && account.created_by) info.appendChild(element('span', '创建人 · ' + account.created_by)).className = 'am-subtitle';
        row.appendChild(info);
        var actionsWrap = element('div'); actionsWrap.className = 'am-account-actions';
        if (account.role === 'member') {
          (function (selected) {
            actionsWrap.appendChild(button('配置权限', async function () { await editPermissions(selected, data.available_permissions, data.modules, data.permission_details || {}); }));
            actionsWrap.appendChild(button(selected.active ? '停用' : '启用', async function () {
              if (!confirm('确认' + (selected.active ? '停用' : '启用') + '账号 ' + selected.username + '？')) return;
              await api('/api/accounts/' + selected.id, { method: 'PATCH', body: JSON.stringify({ active: !selected.active }) }); await render();
            }));
            var reset = button('重置密码', function () { editPassword(selected); });
            reset.disabled = !canSetPassword;
            actionsWrap.appendChild(reset);
            actionsWrap.appendChild(button('删除子账号', async function () {
              if (!confirm('确认删除子账号“' + selected.username + '”？删除后将立即退出登录，无法重新启用。历史操作记录和用户名保留。')) return;
              await api('/api/accounts/' + selected.id, { method: 'DELETE' }); await render();
            }, 'am-btn-danger'));
          }(account));
        }
        row.appendChild(actionsWrap);
        content.appendChild(row);
      }
    }
    async function editPermissions(selected, available, modules, details) {
      var detail = await api('/api/accounts/' + selected.id); content.replaceChildren();
      title.textContent = '配置权限';
      subtitle.textContent = '子账号 · ' + selected.username;
      content.classList.add('am-permissions'); content.scrollTop = 0;
      content.appendChild(notice('勾选操作会自动勾选查看。取消查看会清除该模块的所有权限。全选包含普通业务和标有「高级」的高级业务，请留意全库操作。拉取最新邮件、接口和密钥配置等系统管理功能仅 admin 可用。保存后请子账号刷新页面。'));
      available = detail.account.available_permissions || available;
      var current = new Set(detail.account.permissions.map(function (p) { return p.module + '.' + p.action; }));
      var delegate;
      if (detail.account.can_delegate) {
        var delegation = element('div'); delegation.className = 'am-select-bar';
        var label = element('label'); label.className = 'am-select-all';
        delegate = element('input'); delegate.type = 'checkbox'; delegate.checked = current.has('accounts.manage');
        label.append(delegate, document.createTextNode('账号管理 · 创建和管理直属下级'));
        delegation.append(label, element('span', '此项需单独勾选。下级只能获得创建人已有的业务权限，不能再创建账号。撤权或停用上级会暂停下级访问。'));
        delegation.style.marginBottom = '10px';
        content.appendChild(delegation);
      } else if (detail.account.can_delegate === false) {
        content.appendChild(notice('下级账号只能分配创建人已有的业务权限。'));
      }
      var checks = [], selectors = [], lastGroup;
      var bar = element('div'); bar.className = 'am-select-bar';
      var count = element('span'); count.setAttribute('role', 'status');
      function addSelectAll(container, text, items) {
        var label = element('label'); label.className = 'am-select-all';
        var toggle = element('input'); toggle.type = 'checkbox';
        label.append(toggle, document.createTextNode(text));
        container.appendChild(label);
        toggle.addEventListener('change', function () {
          items.forEach(function (item) { item.node.checked = toggle.checked; });
          syncSelection();
        });
        selectors.push({ toggle: toggle, items: items });
      }
      function syncSelection() {
        selectors.forEach(function (selector) {
          var total = selector.items.length;
          var selected = selector.items.filter(function (item) { return item.node.checked; }).length;
          selector.toggle.checked = total > 0 && selected === total;
          selector.toggle.indeterminate = selected > 0 && selected < total;
          if (selector.items === checks) count.textContent = '已选 ' + selected + ' / ' + total + ' 项';
        });
      }
      addSelectAll(bar, '全选所有权限', checks);
      if (delegate) bar.appendChild(element('span', '仅限业务权限'));
      bar.appendChild(count);
      var toggleHelp = button('显示功能说明', function () {
        var show = toggleHelp.getAttribute('aria-expanded') !== 'true';
        toggleHelp.setAttribute('aria-expanded', String(show));
        toggleHelp.textContent = show ? '收起功能说明' : '显示功能说明';
        content.querySelectorAll('.am-help').forEach(function (help) { help.hidden = !show; });
      });
      toggleHelp.setAttribute('aria-expanded', 'false');
      bar.appendChild(toggleHelp);
      if (Object.keys(available).length) content.appendChild(bar);
      else content.appendChild(notice('创建人当前没有可分配的业务权限。'));
      var order = modules || Object.keys(available).map(function (key) { return { key: key, label: moduleNames[key] || key }; });
      order.forEach(function (item) {
        if (!available[item.key]) return;
        if (item.group !== lastGroup) {
          lastGroup = item.group;
          var heading = element('h3', lastGroup); heading.className = 'am-section-label'; content.appendChild(heading);
        }
        var section = element('fieldset'); section.className = 'am-fieldset';
        section.appendChild(element('legend', item.label));
        var fields = {}, moduleChecks = [];
        var help = element('div'); help.className = 'am-help'; help.hidden = true;
        addSelectAll(section, '全选', moduleChecks);
        available[item.key].forEach(function (action) {
          var key = item.key + '.' + action;
          var label = element('label'); label.className = 'am-check';
          var checkbox = element('input'); checkbox.type = 'checkbox'; checkbox.checked = current.has(key);
          fields[action] = checkbox;
          checkbox.addEventListener('change', function () {
            if (action === 'view' && !checkbox.checked) Object.values(fields).forEach(function (field) { field.checked = false; });
            else if (checkbox.checked) fields.view.checked = true;
            syncSelection();
          });
          moduleChecks.push({ node: checkbox, module: item.key, action: action });
          var info = details[key];
          var name = info ? info.label : permissionLabels[key] || actionNames[action] || action;
          label.append(checkbox, document.createTextNode(name));
          if (info) {
            label.title = info.level + ' · ' + info.description;
            if (info.level === '高级业务') {
              var badge = element('span', '高级'); badge.className = 'am-advanced';
              badge.setAttribute('aria-hidden', 'true'); label.appendChild(badge);
            }
            var line = element('p', name + ' · ' + label.title);
            line.id = 'am-help-' + key; checkbox.setAttribute('aria-describedby', line.id);
            help.appendChild(line);
          }
          section.appendChild(label);
        });
        section.appendChild(help);
        checks.push(...moduleChecks);
        content.appendChild(section);
      });
      syncSelection();
      var formActions = element('div'); formActions.className = 'am-form-actions';
      var backButton = button('返回', render); backButton.classList.add('am-back-btn');
      formActions.appendChild(backButton);
      formActions.appendChild(button('保存权限', async function () {
        var permissions = checks.filter(function (item) { return item.node.checked; }).map(function (item) { return { module: item.module, action: item.action }; });
        if (delegate && delegate.checked) permissions.push({ module: 'accounts', action: 'manage' });
        await api('/api/accounts/' + selected.id, { method: 'PATCH', body: JSON.stringify({ permissions: permissions }) }); await render();
      }, 'am-btn-primary'));
      content.appendChild(formActions);
    }
    await render();
  }
  window.addEventListener('DOMContentLoaded', async function () {
    try {
      var status = await api('/api/status');
      if (!status.logged_in || (status.role !== 'owner' && !status.can_manage_accounts)) return;
      var actions = document.querySelector('.workbench-header-actions');
      if (actions) {
        injectStyles();
        actions.prepend(button('账号管理', openManager, 'am-btn-ghost'));
      }
    } catch (_) { /* Multi-account mode may be disabled. */ }
  });
}());

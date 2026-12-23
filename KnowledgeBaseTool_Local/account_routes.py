"""Opt-in account routes and conservative member authorization."""

import secrets
import sqlite3
from urllib.parse import urlsplit

from flask import g, jsonify, request, session
from flask_login import current_user

import account_store
import account_policy
import interprocess_lock


def _member_password_request():
    # Legacy clients omit the password on creation and send an empty reset request.
    data = request.get_json(silent=True) if request.get_data() else {}
    if not isinstance(data, dict):
        raise ValueError('请求格式无效')
    if 'password' in data:
        return data, data['password'], {}
    password = secrets.token_urlsafe(18)
    return data, password, {'temporary_password': password}


def install(app, db_path):
    def enabled():
        return bool(app.config.get('MULTI_ACCOUNT_ENABLED', False))

    def same_origin():
        origin = request.headers.get('Origin', '')
        if not origin:
            return False
        try:
            parsed = urlsplit(origin)
        except ValueError:
            return False
        return (parsed.scheme in ('http', 'https') and parsed.scheme == request.scheme
                and parsed.netloc == request.host and not parsed.path
                and not parsed.query and not parsed.fragment)

    @app.after_request
    def account_no_cache(response):
        if enabled() and request.path.startswith('/api/') or request.path.startswith('/api/accounts') or request.path == '/api/account-audit':
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.teardown_request
    def release_writer_lock(error):
        lock = g.pop('matrix_write_lock', None)
        if lock:
            lock.close()

    @app.before_request
    def account_security():
        if not enabled() or request.url_rule is None:
            return None
        method = 'GET' if request.method == 'HEAD' else request.method
        rule = request.url_rule.rule
        policy = account_policy.ROUTES.get((method, rule))
        if policy == 'service' or method == 'OPTIONS':
            return None
        writing = method != 'GET'
        if writing and not same_origin():
            return jsonify(success=False, message='请求来源无效'), 403
        if policy == 'public' and rule != '/api/status':
            return None
        if not current_user.is_authenticated:
            if policy == 'public':
                return None
            return jsonify(success=False, message='需要登录'), 401
        try:
            profile = account_store.profile(db_path, int(current_user.id))
        except sqlite3.Error:
            return jsonify(success=False, message='账号权限服务不可用'), 503
        if not profile or not profile['active'] or session.get('account_session_version') != profile['session_version']:
            session.clear()
            return jsonify(success=False, message='账号已停用或登录已失效'), 401
        g.account_profile = profile
        if policy == 'maintenance' and profile['role'] == 'owner':
            return jsonify(success=False, code='maintenance_only', message='此入口不支持多人版本保护，请在独立维护窗口使用'), 409
        data = request.get_json(silent=True) if writing and request.is_json else None
        if policy == 'archive_preview':
            data = request.args.to_dict()
        if not account_policy.permits(profile, policy, data):
            return jsonify(success=False, message='没有此操作的权限'), 403
        if policy == 'matrix.sync' and (not isinstance(data, dict) or data.get('mode') not in ('merge', 'content_refresh', 'reset')):
            return jsonify(success=False, message='请选择同步模式'), 400
        if policy == 'data_settings.import':
            mode = request.form.get('mode') or request.form.get('importMode')
            if mode != 'append' or any(key in request.form for key in ('delete_missing', 'confirm_delete_missing', 'confirm_overwrite')):
                return jsonify(success=False, code='maintenance_only', message='多人模式只允许批量新增，不能更新、覆盖或删除已有数据'), (409 if profile['role'] == 'owner' else 403)
        if writing and rule.startswith('/api/accounts') and data is not None and not isinstance(data, dict):
            return jsonify(success=False, message='请求格式无效'), 400
        # One SQLite-backed installation can have multiple WSGI processes.
        # Reserve the projection across remote commits and local completion.
        if writing and (rule.startswith(('/api/matrix/', '/api/models', '/api/new-product-release/'))
                        or rule.startswith(('/api/kb/activity-archives', '/api/pending-changes/'))
                        or policy in ('release_save', 'data_settings.import', 'data_settings.sync', 'catalog_write',
                                      'knowledge_base.complete', 'media.sync', 'scoring.sync', 'mapping_submit',
                                      'smart_mapping.archive', 'modification_records.manage', 'compare_commit')):
            lock = interprocess_lock.acquire(str(db_path) + '.matrix.lock')
            if lock is None:
                return jsonify(success=False, code='matrix_busy', message='矩阵、新品或数据同步正在处理，请稍后重试'), 409
            g.matrix_write_lock = lock
        return None

    @app.route('/api/accounts', methods=['GET', 'POST'])
    def accounts():
        if not enabled() or not current_user.is_authenticated:
            return jsonify(success=False, message='需要登录'), 401
        try:
            actor = int(current_user.id)
            if request.method in ('GET', 'HEAD'):
                owner = g.account_profile['role'] == 'owner'
                available = account_store.PERMISSIONS if owner else account_store.business_permissions(
                    {(p['module'], p['action']) for p in g.account_profile['permissions']})
                return jsonify(success=True, supports_custom_password=True, is_owner=owner,
                               accounts=account_store.list_accounts(db_path, actor),
                               available_permissions=available,
                               permission_details={key: dict(label=label, level=level, description=description)
                                                   for key, (label, level, description) in account_store.PERMISSION_DETAILS.items()
                                                   if key.split('.')[1] in available.get(key.split('.')[0], ())},
                               modules=[dict(group=group, key=key, label=label)
                                        for group, key, _, label, _ in account_store.MODULES if key in available])
            data, password, extra = _member_password_request()
            user_id = account_store.create_member(db_path, actor, data.get('username'), password)
            return jsonify(success=True, user_id=user_id, **extra), 201
        except PermissionError as exc:
            return jsonify(success=False, message=str(exc)), 403
        except ValueError as exc:
            return jsonify(success=False, message=str(exc)), 400
        except sqlite3.IntegrityError:
            return jsonify(success=False, message='账号数据无效或用户名已存在'), 400
        except sqlite3.Error:
            app.logger.exception('account management failed')
            return jsonify(success=False, message='账号服务不可用'), 503

    @app.route('/api/account-audit', methods=['GET'])
    def account_audit():
        if not enabled() or not current_user.is_authenticated:
            return jsonify(success=False, message='需要登录'), 401
        try:
            return jsonify(success=True, entries=account_store.list_audit(db_path, int(current_user.id)))
        except PermissionError:
            return jsonify(success=False, message='没有此操作的权限'), 403
        except sqlite3.Error:
            app.logger.exception('account audit unavailable')
            return jsonify(success=False, message='账号服务不可用'), 503

    @app.route('/api/accounts/<int:user_id>', methods=['GET', 'PATCH', 'DELETE'])
    def account(user_id):
        if not enabled() or not current_user.is_authenticated:
            return jsonify(success=False, message='需要登录'), 401
        try:
            actor = int(current_user.id)
            if request.method == 'DELETE':
                account_store.delete_member(db_path, actor, user_id)
                return jsonify(success=True)
            if request.method in ('GET', 'HEAD'):
                result = account_store.account_detail(db_path, actor, user_id)
                return (jsonify(success=True, account=result), 200) if result else (jsonify(success=False, message='账号不存在'), 404)
            data = request.get_json(silent=True) or {}
            if set(data) == {'active'}:
                account_store.set_active(db_path, actor, user_id, data['active'])
            elif set(data) == {'permissions'}:
                account_store.set_permissions(db_path, actor, user_id, data['permissions'])
            else:
                return jsonify(success=False, message='请求格式无效'), 400
            return jsonify(success=True)
        except PermissionError as exc:
            return jsonify(success=False, message=str(exc)), 403
        except ValueError as exc:
            return jsonify(success=False, message=str(exc)), 400
        except sqlite3.Error:
            app.logger.exception('account management failed')
            return jsonify(success=False, message='账号服务不可用'), 503

    @app.route('/api/accounts/<int:user_id>/reset-password', methods=['POST'])
    def account_reset_password(user_id):
        if not enabled() or not current_user.is_authenticated:
            return jsonify(success=False, message='需要登录'), 401
        try:
            _, password, extra = _member_password_request()
            account_store.reset_password(db_path, int(current_user.id), user_id, password)
            return jsonify(success=True, **extra)
        except PermissionError as exc:
            return jsonify(success=False, message=str(exc)), 403
        except ValueError as exc:
            return jsonify(success=False, message=str(exc)), 400
        except sqlite3.Error:
            app.logger.exception('account password reset failed')
            return jsonify(success=False, message='账号服务不可用'), 503

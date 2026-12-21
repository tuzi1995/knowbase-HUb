"""Opt-in account routes and conservative member authorization."""

import secrets
import sqlite3
from urllib.parse import urlsplit

from flask import g, jsonify, request, session
from flask_login import current_user

import account_store
import account_policy
import interprocess_lock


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
        if not account_policy.permits(profile, policy, data):
            return jsonify(success=False, message='没有此操作的权限'), 403
        if writing and rule.startswith('/api/accounts') and data is not None and not isinstance(data, dict):
            return jsonify(success=False, message='请求格式无效'), 400
        # One SQLite-backed installation can have multiple WSGI processes.
        # Reserve the projection across remote commits and local completion.
        if writing and (rule.startswith(('/api/matrix/', '/api/models', '/api/new-product-release/'))
                        or policy == 'release_save'):
            lock = interprocess_lock.acquire(str(db_path) + '.matrix.lock')
            if lock is None:
                return jsonify(success=False, code='matrix_busy', message='矩阵或新品正在保存，请稍后重试'), 409
            g.matrix_write_lock = lock
        return None

    @app.route('/api/accounts', methods=['GET', 'POST'])
    def accounts():
        if not enabled() or not current_user.is_authenticated:
            return jsonify(success=False, message='需要登录'), 401
        try:
            actor = int(current_user.id)
            if request.method == 'GET':
                return jsonify(success=True, accounts=account_store.list_accounts(db_path, actor),
                               available_permissions={key: sorted(value - {"import"}) for key, value in account_store.PERMISSIONS.items()})
            data = request.get_json(silent=True) or {}
            password = secrets.token_urlsafe(18)
            user_id = account_store.create_member(db_path, actor, data.get('username'), password)
            return jsonify(success=True, user_id=user_id, temporary_password=password), 201
        except PermissionError as exc:
            return jsonify(success=False, message=str(exc)), 403
        except (ValueError, sqlite3.IntegrityError) as exc:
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
            account_store.list_accounts(db_path, actor)
            if request.method == 'DELETE':
                account_store.delete_member(db_path, actor, user_id)
                return jsonify(success=True)
            if request.method == 'GET':
                result = account_store.profile(db_path, user_id)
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
            password = secrets.token_urlsafe(18)
            account_store.reset_password(db_path, int(current_user.id), user_id, password)
            return jsonify(success=True, temporary_password=password)
        except PermissionError as exc:
            return jsonify(success=False, message=str(exc)), 403
        except ValueError as exc:
            return jsonify(success=False, message=str(exc)), 400
        except sqlite3.Error:
            app.logger.exception('account password reset failed')
            return jsonify(success=False, message='账号服务不可用'), 503

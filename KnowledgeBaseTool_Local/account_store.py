"""Account migration and permission storage for an explicitly selected SQLite DB.

No migration is performed on import. Callers are responsible for creating and
verifying a consistent backup before migrating an existing database.
"""

import json
import argparse
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from werkzeug.security import generate_password_hash


PERMISSIONS = {
    'knowledge_base': {'view', 'create', 'edit', 'delete', 'import', 'export'},
    'matrix': {'view', 'edit', 'review', 'export', 'manage'},
    'new_product_entry': {'view', 'create', 'edit', 'review', 'publish'},
    'modification_records': {'view', 'manage', 'delete', 'export'},
}


def _now():
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def _connect(path):
    connection = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=rw', uri=True, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys = ON')
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def migrate(path):
    """Upgrade an existing user database, preserving user IDs and hashes."""
    with _connect(path) as connection:
        connection.execute('BEGIN IMMEDIATE')
        users = connection.execute('SELECT id, username FROM user ORDER BY id').fetchall()
        owners = [row for row in users if row['username'] == 'admin']
        if len(owners) != 1:
            raise ValueError('必须存在唯一的 admin 账号')
        connection.execute('''CREATE TABLE IF NOT EXISTS account_profile (
            user_id INTEGER PRIMARY KEY REFERENCES user(id),
            role TEXT NOT NULL CHECK(role IN ('owner', 'member')),
            active INTEGER NOT NULL CHECK(active IN (0, 1)),
            session_version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )''')
        connection.execute('''CREATE UNIQUE INDEX IF NOT EXISTS account_single_owner
                              ON account_profile(role) WHERE role = 'owner' ''')
        connection.execute('''CREATE TABLE IF NOT EXISTS account_permission (
            user_id INTEGER NOT NULL REFERENCES account_profile(user_id),
            module TEXT NOT NULL, action TEXT NOT NULL,
            PRIMARY KEY(user_id, module, action)
        )''')
        connection.execute('''CREATE TABLE IF NOT EXISTS account_audit (
            id INTEGER PRIMARY KEY, actor_id INTEGER NOT NULL REFERENCES user(id),
            target_id INTEGER NOT NULL REFERENCES user(id), action TEXT NOT NULL,
            detail TEXT NOT NULL, created_at TEXT NOT NULL
        )''')
        now = _now()
        for row in users:
            role = 'owner' if row['id'] == owners[0]['id'] else 'member'
            connection.execute('''INSERT OR IGNORE INTO account_profile
                (user_id, role, active, created_at, updated_at) VALUES (?, ?, ?, ?, ?)''',
                (row['id'], role, int(role == 'owner'), now, now))
        owner = connection.execute(
            "SELECT user_id, active FROM account_profile WHERE role='owner'"
        ).fetchall()
        if len(owner) != 1 or owner[0]['user_id'] != owners[0]['id'] or not owner[0]['active']:
            raise ValueError('主账号角色无效，迁移已回滚')


def profile(path, user_id):
    with _connect(path) as connection:
        row = connection.execute('''SELECT u.id, u.username, p.role, p.active, p.session_version
            FROM user u JOIN account_profile p ON p.user_id=u.id WHERE u.id=?
            AND NOT EXISTS (SELECT 1 FROM account_audit a WHERE a.target_id=u.id AND a.action='delete')''',
            (user_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        result['permissions'] = [dict(item) for item in connection.execute(
            'SELECT module, action FROM account_permission WHERE user_id=? ORDER BY module, action',
            (user_id,))]
        return result


def validate_schema(path):
    """Reject incomplete migrations before accepting multi-account traffic."""
    with _connect(path) as connection:
        for table, columns in {
            'account_profile': {'user_id', 'role', 'active', 'session_version', 'created_at', 'updated_at'},
            'account_permission': {'user_id', 'module', 'action'},
            'account_audit': {'id', 'actor_id', 'target_id', 'action', 'detail', 'created_at'},
        }.items():
            existing = {row['name'] for row in connection.execute('PRAGMA table_info(' + table + ')')}
            if not columns.issubset(existing):
                raise RuntimeError('账号数据库尚未完成迁移')
        owners = connection.execute('''SELECT u.username, p.active FROM account_profile p
            JOIN user u ON u.id=p.user_id WHERE p.role='owner' ''').fetchall()
        if len(owners) != 1 or owners[0]['username'] != 'admin' or not owners[0]['active']:
            raise RuntimeError('主账号状态无效')


def _owner(connection, actor_id):
    actor = connection.execute(
        "SELECT user_id FROM account_profile WHERE user_id=? AND role='owner' AND active=1",
        (actor_id,)).fetchone()
    if not actor:
        raise PermissionError('只有主账号可以管理账号')


def _member(connection, target_id):
    target = connection.execute(
        """SELECT user_id FROM account_profile WHERE user_id=? AND role='member'
        AND NOT EXISTS (SELECT 1 FROM account_audit a WHERE a.target_id=account_profile.user_id AND a.action='delete')""", (target_id,)
    ).fetchone()
    if not target:
        raise ValueError('子账号不存在')


def _audit(connection, actor_id, target_id, action, detail):
    connection.execute('INSERT INTO account_audit(actor_id,target_id,action,detail,created_at) VALUES (?,?,?,?,?)',
                       (actor_id, target_id, action, json.dumps(detail, ensure_ascii=False), _now()))


def create_member(path, actor_id, username, password):
    username = str(username or '').strip()
    if not username or len(username) > 80 or len(str(password or '')) < 8:
        raise ValueError('用户名不能为空，密码至少为 8 个字符')
    password_hash = generate_password_hash(password)
    with _connect(path) as connection:
        connection.execute('BEGIN IMMEDIATE')
        _owner(connection, actor_id)
        cursor = connection.execute('INSERT INTO user(username,password_hash) VALUES (?,?)', (username, password_hash))
        user_id = cursor.lastrowid
        now = _now()
        connection.execute("INSERT INTO account_profile(user_id,role,active,created_at,updated_at) VALUES (?,'member',1,?,?)",
                           (user_id, now, now))
        _audit(connection, actor_id, user_id, 'create', {})
    return user_id


def set_permissions(path, actor_id, target_id, permissions):
    if not isinstance(permissions, list):
        raise ValueError('权限必须为列表')
    pairs = set()
    for item in permissions:
        if not isinstance(item, dict):
            raise ValueError('权限格式无效')
        module, action = item.get('module'), item.get('action')
        if not isinstance(module, str) or not isinstance(action, str) or module not in PERMISSIONS or action not in PERMISSIONS[module]:
            raise ValueError('未知模块或操作')
        pairs.add((module, action))
    with _connect(path) as connection:
        connection.execute('BEGIN IMMEDIATE')
        _owner(connection, actor_id)
        _member(connection, target_id)
        connection.execute('DELETE FROM account_permission WHERE user_id=?', (target_id,))
        connection.executemany('INSERT INTO account_permission(user_id,module,action) VALUES (?,?,?)',
                               [(target_id, module, action) for module, action in sorted(pairs)])
        _audit(connection, actor_id, target_id, 'permissions', {'permissions': sorted(pairs)})


def set_active(path, actor_id, target_id, active):
    if not isinstance(active, bool):
        raise ValueError('账号状态必须为布尔值')
    with _connect(path) as connection:
        connection.execute('BEGIN IMMEDIATE')
        _owner(connection, actor_id)
        _member(connection, target_id)
        connection.execute('UPDATE account_profile SET active=?, session_version=session_version+1, updated_at=? WHERE user_id=?',
                           (int(active), _now(), target_id))
        _audit(connection, actor_id, target_id, 'activate' if active else 'deactivate', {})


def reset_password(path, actor_id, target_id, password):
    if len(str(password or '')) < 8:
        raise ValueError('密码至少为 8 个字符')
    password_hash = generate_password_hash(password)
    with _connect(path) as connection:
        connection.execute('BEGIN IMMEDIATE')
        _owner(connection, actor_id)
        _member(connection, target_id)
        connection.execute('UPDATE user SET password_hash=? WHERE id=?', (password_hash, target_id))
        connection.execute('UPDATE account_profile SET session_version=session_version+1, updated_at=? WHERE user_id=?',
                           (_now(), target_id))
        _audit(connection, actor_id, target_id, 'reset_password', {})


def list_accounts(path, actor_id):
    with _connect(path) as connection:
        _owner(connection, actor_id)
        rows = connection.execute('''SELECT u.id, u.username, p.role, p.active
            FROM user u JOIN account_profile p ON p.user_id=u.id
            WHERE NOT EXISTS (SELECT 1 FROM account_audit a WHERE a.target_id=u.id AND a.action='delete')
            ORDER BY u.id''').fetchall()
        return [dict(row) for row in rows]


def delete_member(path, actor_id, target_id):
    """Remove access and listing while retaining identity for historical audits."""
    with _connect(path) as connection:
        connection.execute('BEGIN IMMEDIATE')
        _owner(connection, actor_id)
        _member(connection, target_id)
        connection.execute('DELETE FROM account_permission WHERE user_id=?', (target_id,))
        connection.execute('UPDATE account_profile SET active=0, session_version=session_version+1, updated_at=? WHERE user_id=?',
                           (_now(), target_id))
        _audit(connection, actor_id, target_id, 'delete', {})


def list_audit(path, actor_id):
    with _connect(path) as connection:
        _owner(connection, actor_id)
        rows = connection.execute('''SELECT a.id, actor.username AS actor, target.username AS target,
            a.action, a.detail, a.created_at FROM account_audit a
            JOIN user actor ON actor.id=a.actor_id JOIN user target ON target.id=a.target_id
            ORDER BY a.id DESC LIMIT 200''').fetchall()
        return [dict(row) for row in rows]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Upgrade an explicitly selected account database')
    parser.add_argument('database', help='SQLite database to migrate')
    arguments = parser.parse_args()
    migrate(arguments.database)
    print('Account schema migration complete')

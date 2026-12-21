import sqlite3

import pytest
from werkzeug.security import check_password_hash, generate_password_hash

import account_store


@pytest.fixture
def database(tmp_path):
    path = tmp_path / 'accounts.sqlite'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE user (id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL)')
        connection.executemany('INSERT INTO user VALUES (?, ?, ?)', [
            (1, 'admin', generate_password_hash('admin-password')),
            (2, 'qa_test', generate_password_hash('test-password')),
        ])
    return path


def test_migration_preserves_admin_and_disables_historical_account(database):
    account_store.migrate(database)
    account_store.migrate(database)
    account_store.validate_schema(database)
    assert account_store.profile(database, 1)['role'] == 'owner'
    assert account_store.profile(database, 2)['active'] == 0
    with sqlite3.connect(database) as connection:
        assert check_password_hash(connection.execute('SELECT password_hash FROM user WHERE id=1').fetchone()[0], 'admin-password')


def test_owner_creates_default_denied_account_and_can_revoke_access(database):
    account_store.migrate(database)
    member = account_store.create_member(database, 1, 'alice', 'strong-password')
    assert account_store.profile(database, member)['permissions'] == []
    account_store.set_permissions(database, 1, member, [{'module': 'knowledge_base', 'action': 'view'}])
    assert account_store.profile(database, member)['permissions'] == [{'module': 'knowledge_base', 'action': 'view'}]
    account_store.set_active(database, 1, member, False)
    assert account_store.profile(database, member)['active'] == 0
    assert account_store.profile(database, member)['session_version'] == 2
    with pytest.raises(PermissionError):
        account_store.create_member(database, member, 'other', 'strong-password')


def test_permission_audit_failure_rolls_back_change(database):
    account_store.migrate(database)
    member = account_store.create_member(database, 1, 'alice', 'strong-password')
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TRIGGER reject_audit BEFORE INSERT ON account_audit BEGIN SELECT RAISE(ABORT, 'failed'); END")
    with pytest.raises(sqlite3.IntegrityError):
        account_store.set_permissions(database, 1, member, [{'module': 'matrix', 'action': 'view'}])
    assert account_store.profile(database, member)['permissions'] == []


def test_reset_invalidates_sessions_and_does_not_audit_secret(database):
    account_store.migrate(database)
    member = account_store.create_member(database, 1, 'alice', 'strong-password')
    account_store.reset_password(database, 1, member, 'new-secret-value')
    assert account_store.profile(database, member)['session_version'] == 2
    with sqlite3.connect(database) as connection:
        password_hash = connection.execute('SELECT password_hash FROM user WHERE id=?', (member,)).fetchone()[0]
        audit = str(connection.execute('SELECT detail FROM account_audit').fetchall())
    assert check_password_hash(password_hash, 'new-secret-value')
    assert 'new-secret-value' not in audit and password_hash not in audit


def test_cannot_disable_owner_or_grant_unknown_permissions(database):
    account_store.migrate(database)
    with pytest.raises(ValueError):
        account_store.set_active(database, 1, 1, False)
    with pytest.raises(ValueError):
        account_store.set_permissions(database, 1, 2, [{'module': 'unknown', 'action': 'view'}])


def test_schema_validation_rejects_unmigrated_database(database):
    with pytest.raises(RuntimeError, match='迁移'):
        account_store.validate_schema(database)


def test_delete_member_hides_account_preserves_history_and_blocks_reactivation(database):
    account_store.migrate(database)
    member = account_store.create_member(database, 1, 'removed', 'strong-password')
    account_store.set_permissions(database, 1, member, [{'module': 'knowledge_base', 'action': 'view'}])
    account_store.delete_member(database, 1, member)
    assert account_store.profile(database, member) is None
    assert member not in [row['id'] for row in account_store.list_accounts(database, 1)]
    account_store.migrate(database)
    assert account_store.profile(database, member) is None
    assert any(row['action'] == 'delete' and row['target'] == 'removed' for row in account_store.list_audit(database, 1))
    with sqlite3.connect(database) as connection:
        assert connection.execute('SELECT count(*) FROM account_permission WHERE user_id=?', (member,)).fetchone()[0] == 0
        assert connection.execute('SELECT username FROM user WHERE id=?', (member,)).fetchone()[0] == 'removed'
    for operation in [lambda: account_store.set_active(database, 1, member, True),
                      lambda: account_store.reset_password(database, 1, member, 'new-password'),
                      lambda: account_store.set_permissions(database, 1, member, []),
                      lambda: account_store.delete_member(database, 1, member)]:
        with pytest.raises(ValueError): operation()
    with pytest.raises(sqlite3.IntegrityError):
        account_store.create_member(database, 1, 'removed', 'strong-password')


def test_deletion_protects_owner_and_rolls_back_when_audit_fails(database):
    account_store.migrate(database)
    member = account_store.create_member(database, 1, 'removed', 'strong-password')
    with pytest.raises(ValueError): account_store.delete_member(database, 1, 1)
    with pytest.raises(PermissionError): account_store.delete_member(database, member, member)
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TRIGGER reject_delete_audit BEFORE INSERT ON account_audit WHEN NEW.action='delete' BEGIN SELECT RAISE(ABORT,'failed'); END")
    with pytest.raises(sqlite3.IntegrityError): account_store.delete_member(database, 1, member)
    assert account_store.profile(database, member)['active'] == 1
    assert account_store.profile(database, member)['session_version'] == 1


def test_disabled_member_can_be_deleted(database):
    account_store.migrate(database)
    member = account_store.create_member(database, 1, 'disabled', 'strong-password')
    account_store.set_active(database, 1, member, False)
    account_store.delete_member(database, 1, member)
    assert account_store.profile(database, member) is None
    assert member not in [row['id'] for row in account_store.list_accounts(database, 1)]

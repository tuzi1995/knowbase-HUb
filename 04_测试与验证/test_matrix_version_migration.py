import sqlite3
import subprocess
from pathlib import Path
import sys

import pytest
from sqlalchemy import create_engine

from matrix_versioning import upgrade


def test_old_schema_migration_is_repeatable_and_preserves_matrix(tmp_path):
    path = tmp_path / 'legacy.sqlite'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE product_matrix(id INTEGER PRIMARY KEY, question_wiki_id TEXT, product_name TEXT, is_configured INTEGER)')
        connection.execute("INSERT INTO product_matrix VALUES(1, 'K1', 'P1', 1)")
    engine = create_engine('sqlite:///' + str(path))
    upgrade(engine)
    upgrade(engine)
    with sqlite3.connect(path) as connection:
        assert connection.execute('SELECT question_wiki_id,is_configured,matrix_version FROM product_matrix').fetchall() == [('K1', 1, 1)]
        connection.execute('UPDATE product_matrix SET is_configured=0')
        assert connection.execute('SELECT matrix_version FROM product_matrix').fetchone() == (2,)
        connection.execute('UPDATE product_matrix SET is_configured=1, matrix_version=3')
        assert connection.execute('SELECT matrix_version FROM product_matrix').fetchone() == (3,)
    engine.dispose()


def test_cli_backs_up_before_migration_and_refuses_overwriting_backup(tmp_path):
    source, backup = tmp_path / 'source.sqlite', tmp_path / 'backup.sqlite'
    with sqlite3.connect(source) as connection:
        connection.execute('CREATE TABLE product_matrix(id INTEGER PRIMARY KEY, question_wiki_id TEXT, product_name TEXT, is_configured INTEGER)')
        connection.execute("INSERT INTO product_matrix VALUES(1, 'K1', 'P1', 1)")
    module = Path(__file__).resolve().parents[1] / 'KnowledgeBaseTool_Local' / 'matrix_versioning.py'
    command = [sys.executable, str(module), '--sqlite-path', str(source), '--backup-path', str(backup)]
    first = subprocess.run(command, capture_output=True, text=True)
    assert first.returncode == 0, first.stderr
    with sqlite3.connect(backup) as connection:
        assert connection.execute('SELECT * FROM product_matrix').fetchall() == [(1, 'K1', 'P1', 1)]
        assert 'matrix_version' not in {row[1] for row in connection.execute('PRAGMA table_info(product_matrix)')}
    original_backup = backup.read_bytes()
    assert subprocess.run(command, capture_output=True).returncode != 0
    assert backup.read_bytes() == original_backup


def test_migration_failure_leaves_original_schema_and_rows(tmp_path):
    path = tmp_path / 'invalid.sqlite'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE unrelated(id INTEGER PRIMARY KEY)')
        connection.execute('INSERT INTO unrelated VALUES(1)')
    engine = create_engine('sqlite:///' + str(path))
    with pytest.raises(Exception):
        upgrade(engine)
    with sqlite3.connect(path) as connection:
        assert connection.execute('SELECT * FROM unrelated').fetchall() == [(1,)]
        assert not connection.execute("SELECT name FROM sqlite_master WHERE name='matrix_version_on_update'").fetchall()
    engine.dispose()


def test_unprotected_schema_cannot_pass_version_validation(tmp_path):
    from matrix_versioning import validate
    path = tmp_path / 'unprotected.sqlite'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE product_matrix(id INTEGER PRIMARY KEY, question_wiki_id TEXT, product_name TEXT, matrix_version INTEGER NOT NULL DEFAULT 1)')
    engine = create_engine('sqlite:///' + str(path))
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match='migration'):
        validate(engine)
    assert path.read_bytes() == before
    upgrade(engine)
    validate(engine)
    engine.dispose()

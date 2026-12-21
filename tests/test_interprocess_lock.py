"""Portable lock behavior, with real POSIX locks and a simulated Windows API."""
import os
import subprocess
import sys
from types import SimpleNamespace
import pytest
import interprocess_lock


def test_process_lock_releases_on_close(tmp_path):
    path=tmp_path/'writer.lock'
    lock=interprocess_lock.acquire(path)
    assert lock is not None
    assert interprocess_lock.acquire(path) is None
    lock.close()
    again=interprocess_lock.acquire(path)
    assert again is not None
    again.close()


def test_windows_lock_initializes_one_byte_and_handles_contention(tmp_path,monkeypatch):
    calls=[]
    fake=SimpleNamespace(LK_NBLCK=2,locking=lambda *args:calls.append(args))
    monkeypatch.setitem(sys.modules,'msvcrt',fake)
    monkeypatch.setattr(interprocess_lock,'os',SimpleNamespace(name='nt',SEEK_END=os.SEEK_END))
    path=tmp_path/'windows.lock'
    lock=interprocess_lock.acquire(path)
    assert path.read_bytes()==b'\0'
    assert calls==[(lock.fileno(),2,1)]
    lock.close()
    def busy(*args):raise PermissionError('busy')
    fake.locking=busy
    assert interprocess_lock.acquire(path) is None


def test_unexpected_lock_failure_is_not_reported_as_contention(tmp_path,monkeypatch):
    if os.name=='nt':pytest.skip('POSIX failure branch')
    import fcntl
    def fail(*args):raise OSError('filesystem failure')
    monkeypatch.setattr(fcntl,'flock',fail)
    with pytest.raises(OSError,match='filesystem failure'):
        interprocess_lock.acquire(tmp_path/'bad.lock')

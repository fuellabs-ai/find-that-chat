"""Who may write which index. Advisory locks vanish with their process.

meaning.lock + process.lock   the meaning index, model files, deletion
words.lock                    the exact-word index
storage.lock                  one short database commit, in either index

A scan owns the meaning index for hours, so exact words have their own owner.
Every commit still takes storage.lock: the shared size limit and its rollback
journal reserve are measured and used by one writer at a time.

Take them in that order. Never wait for an earlier lock while holding a later
one. words-next.lock is a turnstile: whoever waits for words.lock holds it, so
a long word update can notice and hand over.
"""
import contextlib
import os
import threading
import time

from .errors import FindThatChatError

_LOCAL = threading.local()


def _held():
    if not hasattr(_LOCAL, 'paths'):
        _LOCAL.paths = set()
    return _LOCAL.paths


def _acquire(path, wait):
    """Return an open descriptor, or None after wait seconds (None: no limit)."""
    import fcntl
    if path.is_symlink():
        raise FindThatChatError('Index files cannot be symlinks.')
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    until = None if wait is None else time.monotonic() + wait
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except BlockingIOError:
                if until is not None and time.monotonic() >= until:
                    os.close(fd)
                    return None
                time.sleep(.003)
    except BaseException:
        with contextlib.suppress(OSError):
            os.close(fd)
        raise


@contextlib.contextmanager
def _hold(path, wait):
    held = _held()
    if path in held:
        yield True
        return
    fd = _acquire(path, wait)
    if fd is None:
        yield False
        return
    held.add(path)
    try:
        yield True
    finally:
        held.discard(path)
        os.close(fd)


@contextlib.contextmanager
def meaning(base):
    """Yield 'owned', 'busy', or 'legacy'; never wait.

    Older releases hold only process.lock, for both indexes. An app
    left open across an upgrade must therefore keep exact words to itself too.
    """
    with _hold(base / 'meaning.lock', 0) as current:
        if not current:
            yield 'busy'
            return
        with _hold(base / 'process.lock', 0) as process:
            yield 'owned' if process else 'legacy'


@contextlib.contextmanager
def words(base, wait):
    """Yield true while this thread owns the exact-word index."""
    path = base / 'words.lock'
    if path in _held():
        yield True
        return
    until = time.monotonic() + wait
    turn = _acquire(base / 'words-next.lock', wait)
    if turn is None:
        yield False
        return
    with contextlib.ExitStack() as stack:
        try:
            owned = stack.enter_context(_hold(path, max(0, until - time.monotonic())))
        finally:
            os.close(turn)
        yield owned


def words_wanted(base):
    """True when this thread owns exact words and somebody is waiting."""
    if base / 'words.lock' not in _held():
        return False
    now = time.monotonic()
    if now < getattr(_LOCAL, 'next_look', 0):
        return False
    _LOCAL.next_look = now + .01
    turn = _acquire(base / 'words-next.lock', 0)
    if turn is None:
        return True
    os.close(turn)
    return False


def storage(base, wait):
    """Serialize one commit across both indexes."""
    return _hold(base / 'storage.lock', wait)


@contextlib.contextmanager
def owner(base, root, wait):
    """Own the index stored in root before changing another index's chats."""
    if root == base:
        with meaning(base) as state:
            yield state == 'owned'
    else:
        with words(base, wait) as owned:
            yield owned

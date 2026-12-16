"""Public operational error type."""


class FindThatChatError(RuntimeError):
    """Local setup, index contention, or model download failed. Safe to display."""


def error_message(error):
    """Describe the actual cause without including an OS exception's source path."""
    import errno
    import sqlite3
    from .core import mask
    if isinstance(error,OSError):
        if error.errno==errno.ENOSPC:return 'Low disk space. Free disk space and retry; saved progress is kept.'
        if error.errno in (errno.EACCES,errno.EPERM):return 'Permission denied while accessing a local file.'
        if error.errno==errno.ENOENT:return 'A required local file was not found.'
        return 'Local file operation failed: '+(error.strerror or type(error).__name__)
    if isinstance(error,sqlite3.Error):
        if 'locked' in str(error).lower():return 'The index database is locked. Wait a moment and retry.'
        return 'SQLite index error: '+str(error)
    return type(error).__name__+': '+mask(str(error))

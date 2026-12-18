"""Quiet local API. Only download_model() can contact a model host."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import date
from functools import wraps
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import time
from typing import TYPE_CHECKING, Any, Callable, Iterable, Iterator, Literal, ParamSpec, TypeVar

from . import _locks
from ._indexing import BUSY_NOTE as PAGE_NOTE, Paused
from .core import ROOT, Encoder, discover, index, mask, secure_root
from .download import CACHE, cached_model, ensure_model, prepare_index, model_stamp
from .errors import FindThatChatError, error_message
from .presentation import Presentation, continue_command
from ._search import KeywordChunks, Search

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray

Mode = Literal['meaning', 'words']
By = Literal['auto', 'meaning', 'words']
Progress = Callable[[dict[str, Any]], None]
P = ParamSpec('P')
T = TypeVar('T')
SEARCH_SECONDS = 1.0
WORDS_WAIT = .3


@dataclass(frozen=True)
class SearchResult:
    """One masked chat match. Ranking scores are deliberately omitted."""

    title: str
    app: str
    project: str
    date: str
    asked: str
    text: str
    chat_id: str
    file: str
    line: int
    resume_command: str | None

    def to_dict(self) -> dict[str, Any]:
        """Return JSON-serializable fields."""
        return asdict(self)


class SearchResults(list[SearchResult]):
    """A list of matches, the actual mode, and an optional index update note."""

    def __init__(self, rows: Iterable[SearchResult], mode: Mode, note: str | None = None) -> None:
        super().__init__(rows)
        self.mode = mode
        self.note = note


def _platform() -> None:
    if sys.platform == 'win32':
        raise FindThatChatError('find-that-chat supports macOS and Linux; Windows is not supported (fcntl is required).')


def _local_errors(function: Callable[P, T]) -> Callable[P, T]:
    @wraps(function)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
        _platform()
        try:
            return function(*args, **kwargs)
        except (OSError, sqlite3.DatabaseError, RuntimeError) as error:
            if isinstance(error, FindThatChatError):
                raise
            raise FindThatChatError(error_message(error)) from None
    return wrapped


def validate(query: str, by: By, limit: int, filters: dict[str, Any]) -> dict[str, str]:
    """Validate all interfaces without allowing dates to affect source discovery."""
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 2000:
        raise ValueError('Enter a nonempty question up to 2000 characters.')
    if by not in ('auto', 'meaning', 'words'):
        raise ValueError('by must be auto, meaning, or words.')
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError('limit must be an integer of at least 1.')
    if not isinstance(filters, dict):
        raise ValueError('filters must be an object.')
    result = {}
    for key in ('app', 'project', 'after', 'before'):
        value = filters.get(key)
        if value is None or (key == 'project' and value == ''):
            continue
        if not isinstance(value, str):
            raise ValueError(f'{key} must be a string.')
        if key == 'app' and value not in ('claude', 'codex'):
            raise ValueError('app must be claude or codex.')
        if key in ('after', 'before'):
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
                raise ValueError(f'{key} must be a date in YYYY-MM-DD format.')
            try:
                date.fromisoformat(value)
            except ValueError:
                raise ValueError(f'{key} must be a valid date in YYYY-MM-DD format.') from None
        result[key] = value
    if result.get('after', '') > result.get('before', '9999-12-31'):
        raise ValueError('after must be on or before before.')
    return result


def source_groups() -> tuple[list[tuple[str, Path]], list[tuple[str, Path]]]:
    """Use the web page's last-30-days policy, based on source modification time."""
    recent, older = [], []
    cutoff = time.time() - 30 * 86400
    for app, path in discover():
        try:
            (recent if path.stat().st_mtime >= cutoff else older).append((app, path))
        except FileNotFoundError:
            continue
    return recent, older


@contextmanager
def _access() -> Iterator[str]:
    """Yield 'owned', 'busy' (a scan is running) or 'legacy' (an older release)."""
    _platform()
    if ROOT.is_symlink():
        raise FindThatChatError('Index directory cannot be a symlink.')
    if not ROOT.exists():
        secure_root(ROOT)
    with _locks.meaning(ROOT) as state:
        if state == 'owned':
            secure_root(ROOT)
        yield state


@contextmanager
def writer_lock() -> Iterator[bool]:
    """Own the meaning index and model files; yield false when a scan has them."""
    with _access() as state:
        yield state == 'owned'


@contextmanager
def delete_lock() -> Iterator[bool]:
    """Own everything, for deletion."""
    with writer_lock() as acquired:
        if not acquired:
            yield False
            return
        with _locks.words(ROOT, 2) as words:
            yield words


def update_words(sources: Callable[[], list[tuple[str, Path]]], progress: Progress | None = None,
                 time_budget: float | None = None, *, checkpoint: Callable[[], None] | None = None,
                 on_publish: Callable[[], None] | None = None) -> dict[str, Any]:
    """Update exact words, also while a scan owns the meaning index.

    sources is called only once this thread owns the word index: indexing with
    an older list would drop a chat that another search has just added. A
    bounded update waits briefly for the index and counts that wait. A complete
    update hands the index over whenever a search asks, then continues.
    """
    started = time.monotonic()
    read, seconds = 0, 0.0

    def relay(event: dict[str, Any]) -> None:
        if progress:
            counts = {key: event[key] + read for key in ('files_to_read', 'files_read') if key in event}
            if 'files_read' in event:
                counts['of'] = event['of'] + read
            progress(dict(event, **counts))

    def step() -> None:
        if checkpoint:
            checkpoint()
        if time_budget is None and _locks.words_wanted(ROOT):
            raise Paused('yield')

    while True:
        if checkpoint:
            checkpoint()
        with _access() as state:
            if state == 'legacy':
                return {'skipped': True, 'note': PAGE_NOTE}
            with _locks.words(ROOT, WORDS_WAIT) as acquired:
                if acquired:
                    waited = time.monotonic() - started
                    budget = time_budget
                    if budget is not None and waited > .02:
                        budget = max(.05, budget - waited)
                    result = index(KeywordChunks(), sources(), ROOT / 'keyword', embed=False, budget_root=ROOT,
                                   on_publish=on_publish, checkpoint=step, progress=relay, time_budget=budget)
                    read += result.get('files_read', 0)
                    seconds += result.get('seconds', 0)
                    if result.get('reason') != 'yield':
                        return dict(result, files_read=read, seconds=seconds) if seconds else result
                elif time_budget is not None:
                    return {'skipped': True, 'note': PAGE_NOTE}


def _mode(by: By) -> Mode:
    if by not in ('auto', 'meaning', 'words'):
        raise ValueError('by must be auto, meaning, or words.')
    if by == 'words':
        return 'words'
    available = cached_model()
    if by == 'meaning' and not available:
        raise FindThatChatError('Search by meaning needs the local model. Run download_model() or find-that-chat download-model first.')
    return 'meaning' if available else 'words'


_encoder: Encoder | None = None
_encoder_stamp = None


def _get_encoder() -> Encoder:
    global _encoder, _encoder_stamp
    stamp=model_stamp(CACHE)
    if _encoder is None or stamp != _encoder_stamp:
        _encoder = Encoder(CACHE)
        _encoder_stamp=stamp
    return _encoder


def _refresh(mode: Mode, progress: Progress | None, time_budget: float | None = None) -> dict[str, Any]:
    if mode == 'words':
        return _update(mode, _sources, progress, time_budget)
    with writer_lock() as acquired:
        if not acquired:
            return {'skipped': True, 'note': PAGE_NOTE}
        return _update(mode, _sources, progress, time_budget)


def _sources() -> list[tuple[str, Path]]:
    recent, older = source_groups()
    return recent + older if (ROOT / 'include-older').exists() else recent


def _update(mode: Mode, sources: Callable[[], list[tuple[str, Path]]], progress: Progress | None,
            time_budget: float | None) -> dict[str, Any]:
    if mode == 'words':
        return update_words(sources, progress, time_budget)
    selected=sources()
    prepare_index(ROOT)
    result=index(_get_encoder(), selected, ROOT, embed=True, budget_root=ROOT, progress=progress, time_budget=time_budget)
    from ._readiness import state
    state(ROOT,selected,commit=True)
    return result


def _auto_refresh(progress: Progress | None, *, full: bool = False) -> dict[str, Any]:
    from ._readiness import state
    budget=None if full else SEARCH_SECONDS
    with writer_lock() as acquired:
        if not acquired:
            # A scan is finishing meaning already. Exact words are still ours.
            return dict(_update('words',_sources,progress,budget),skipped=True,note=PAGE_NOTE)
        if state(ROOT,_sources())['mode']=='meaning':
            return _update('meaning',_sources,progress,budget)
        # Keep exact words usable while devoting the normal update budget to
        # meaning on every call. Each scan keeps its own resumable progress.
        words=_update('words',_sources,progress,budget)
        meaning=_update('meaning',_sources,progress,budget)
        return meaning if state(ROOT,_sources())['mode']=='meaning' else words


def _fast_refresh(progress: Progress | None, *, qualify: bool = False) -> dict[str, Any]:
    """Maintain words briefly; meaning indexing is always an explicit scan.

    A first word index finishes, with count-only progress, so the first answer
    is useful. A meaning scan has its own lock, so this never waits for one.
    """
    with _access() as access:
        if access == 'legacy':
            return {'note': PAGE_NOTE}
        first = not (ROOT / 'keyword' / 'index.sqlite3').exists()
        result=_update('words', _sources, progress if first else None,
                       None if first else SEARCH_SECONDS)
        if qualify and access == 'owned':
            from ._readiness import state
            state(ROOT,_sources(),commit=True)
        return result


@_local_errors
def refresh(*, by: By = 'auto', progress: Progress | None = None) -> dict[str, Any]:
    """Update the selected index, preserving the web page's older-chats choice.

    Explicit by selects one index; auto finishes both until meaning qualifies.
    progress receives count-only events.
    If a scan is running, return skipped=True and a note; exact words still update.
    This call never downloads a model or changes host process settings.
    """
    mode=_mode(by)
    return _auto_refresh(progress,full=True) if by=='auto' and mode=='meaning' else _refresh(mode, progress)


def query_rows(snapshot: Search, query: str, mode: Mode,
               filters: dict[str, Any] | None = None, limit: int = 5) -> tuple[list[dict[str, Any]], float]:
    """Shared validation, retrieval and presentation for web, terminal and Python."""
    # Empty HTML form fields mean no filter; explicit API dates/apps are strict.
    if isinstance(filters, dict):
        filters = {key: value for key, value in filters.items() if value != ''}
    checked = validate(query, mode, limit, filters if filters is not None else {})
    rows, milliseconds = snapshot.run(mask(query), 'embed' if mode == 'meaning' else 'bm25', checked, limit)
    return (Presentation(snapshot.root).decorate(rows) if rows else []), milliseconds


def _result(row: dict[str, Any], root: Path) -> SearchResult:
    actual = row['display_chat']
    command = continue_command(row, root, bool(shutil.which(row['app'])))
    return SearchResult(row['title'], row['app'], row['display_project'], row['date'],
                        row['asked'], row['text'], actual, row['file'], row['line'] or 0, command)


@_local_errors
def search(query: str, *, by: By = 'auto', limit: int = 5, app: str | None = None,
           project: str | None = None, after: str | None = None, before: str | None = None,
           refresh: bool = True, progress: Progress | None = None) -> SearchResults:
    """Return masked, frozen chat matches and .mode ('meaning' or 'words').

    Dates are inclusive YYYY-MM-DD result filters. project is an exact path.
    refresh=False reads only saved progress. progress receives count-only events
    during the first word scan; committed batches survive interruption. Default
    maintenance spends about one second on words, never starts a meaning scan.
    Use refresh() or ftc scan to finish meaning indexing. ValueError denotes
    invalid input; FindThatChatError denotes local setup or database errors.
    This function never downloads or changes the caller's networking settings.
    Returned chat text goes wherever the caller's own code sends it.
    """
    filters = validate(query, by, limit, dict(app=app, project=project, after=after, before=before))
    if not isinstance(refresh, bool):
        raise ValueError('refresh must be a bool.')
    mode = _mode(by)
    auto_note=None
    if by=='auto' and mode=='meaning':
        from ._readiness import state
        status=_fast_refresh(progress,qualify=True) if refresh else {}
        readiness=state(ROOT,_sources())
        mode=readiness['mode'];auto_note=readiness['note']
    else:
        status = _fast_refresh(progress) if refresh else {}
    root = ROOT if mode == 'meaning' else ROOT / 'keyword'
    if mode=='meaning' and status.get('note')!=PAGE_NOTE:
        # Word maintenance counts must never masquerade as meaning coverage.
        status.pop('note',None)
    from ._indexing import saved_status
    saved=saved_status(root)
    if saved.get('note'):
        status['note']=' '.join(dict.fromkeys(filter(None,(status.get('note'),saved['note']))))
    snapshot = Search(_get_encoder() if mode == 'meaning' else None, root,
                      selected={str(path) for _,path in _sources()})
    if mode=='meaning' and not len(snapshot.ids):
        rows=[]
        status['note']=' '.join(filter(None,(status.get('note'),'No chats are saved for search by meaning yet. Run ftc scan to finish.')))
    else:
        rows, _ = query_rows(snapshot, query, mode, filters, limit)
    note=' '.join(dict.fromkeys(filter(None,(auto_note,status.get('note'))))) or None
    return SearchResults((_result(row, root) for row in rows), mode, note)


@_local_errors
def download_model(progress: Progress | None = None) -> Path:
    """Explicitly download and verify the model; the API's only network operation.

    progress receives byte-count events. Interrupted downloads can be resumed by
    calling again. No chats are read. Returns the local model directory.
    """
    with writer_lock() as acquired:
        if not acquired:
            raise FindThatChatError('Another search or the web page is running. Close it before downloading the model here.')
        return ensure_model(progress=progress)


@_local_errors
def embed(texts: Iterable[str], kind: Literal['query', 'passage'] = 'query') -> NDArray[np.float32]:
    """Return normalized float32 vectors of shape (len(texts), 512), locally.

    Run download_model() once first. Uses the unchanged query/passage prefixes
    and 512-token truncation. A string is not accepted in place of a list.
    """
    if kind not in ('query', 'passage'):
        raise ValueError('kind must be query or passage.')
    if isinstance(texts, (str, bytes)):
        raise ValueError('texts must be an iterable of strings, such as ["question"].')
    try:
        values = list(texts)
    except TypeError:
        raise ValueError('texts must be an iterable of strings.') from None
    if any(not isinstance(text, str) for text in values):
        raise ValueError('Every text must be a string.')
    _mode('meaning')
    return _get_encoder().encode(values, kind)

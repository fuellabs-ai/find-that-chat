"""Explicit, disposable scan jobs. No login item, daemon service or chat logging."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import threading
import time

from .core import ROOT, atomic, private_open, secure_root
from .errors import FindThatChatError

ACTIVE = ('starting', 'waiting', 'running', 'stopping')


@contextlib.contextmanager
def _control():
    secure_root(ROOT)
    with private_open(ROOT / 'scan-control.lock', 'a') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def _process(pid):
    """PID plus OS start time prevents signalling a later, unrelated process."""
    try:
        result = subprocess.run(['/bin/ps', '-p', str(int(pid)), '-o', 'lstart=', '-o', 'stat='],
                                capture_output=True, text=True, timeout=2)
        value = result.stdout.strip()
        if result.returncode or not value or value.split()[-1].startswith('Z'):
            return None
        return ' '.join(value.split()[:-1])
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def _read():
    path = ROOT / 'scan.json'
    if path.is_symlink():
        raise FindThatChatError('Scan files cannot be symlinks.')
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        return {'state': 'idle', 'files_done': 0, 'pieces_done': 0}


def status():
    if not ROOT.exists():
        return {'state': 'idle', 'files_done': 0, 'pieces_done': 0}
    with _control():
        value = _read()
        if value.get('state') in ACTIVE:
            stamp = _process(value.get('pid')) if value.get('pid') else None
            if (not stamp or stamp != value.get('process')) and time.time() - value.get('started', 0) > 3:
                value.update(state='crashed', note='Scan interrupted. Saved progress is safe; run ftc scan to continue.')
                atomic(ROOT / 'scan.json', value)
        return value


def start():
    from .download import cached_model
    if not cached_model():
        raise FindThatChatError('Download the model first: ftc download-model. Exact-word search is available.')
    with _control():
        value = _read()
        stamp = _process(value.get('pid')) if value.get('pid') else None
        if value.get('state') in ACTIVE and stamp and stamp == value.get('process'):
            return dict(value, already_running=True)
        job = secrets.token_hex(16)
        value = dict(job=job, state='starting', started=time.time(), files_done=0, pieces_done=0)
        # The worker also takes scan.lock. The control lock makes publishing its
        # PID atomic with respect to other starts and stop requests.
        child = subprocess.Popen([sys.executable, '-m', 'find_that_chat._scan', '--worker', job],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        value.update(pid=child.pid, process=_process(child.pid))
        atomic(ROOT / 'scan.json', value)
        return value


def stop():
    with _control():
        value = _read()
        stamp = _process(value.get('pid')) if value.get('pid') else None
        if value.get('state') in ACTIVE and stamp and stamp == value.get('process'):
            # Durable request also covers the small interval before the worker
            # has installed its signal handler.
            atomic(ROOT / 'scan-stop.json', {'job': value['job']})
            if value['state'] != 'starting':
                try:
                    os.kill(int(value['pid']), signal.SIGTERM)
                except ProcessLookupError:
                    pass
            value['state'] = 'stopping'
            atomic(ROOT / 'scan.json', value)
        return value


def describe(value):
    state = value.get('state', 'idle')
    counts = f"{value.get('files_done', 0)} chats read; {value.get('pieces_done', 0)} passages embedded"
    return f"Meaning scan: {state}. {counts}." + (' ' + value['note'] if value.get('note') else '')


def worker(job, progress=None):
    from . import api
    from .download import DownloadCancelled, cached_model
    cancelled = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: cancelled.set())
    signal.signal(signal.SIGINT, lambda *_: cancelled.set())
    try:
        os.nice(10)
    except OSError:
        pass
    secure_root(ROOT)
    with private_open(ROOT / 'scan.lock', 'a') as guard:
        try:
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        with _control():
            value = _read()
            if value.get('job') != job:
                return
            value.update(state='waiting', pid=os.getpid(), process=_process(os.getpid()))
            atomic(ROOT / 'scan.json', value)
        last = [0.0]
        def checkpoint():
            try:
                requested = json.loads((ROOT / 'scan-stop.json').read_text()).get('job') == job
            except (OSError, ValueError):
                requested = False
            if cancelled.is_set() or requested:
                raise DownloadCancelled('Stopped; saved progress is safe. Run ftc scan to continue.')

        def publish(force=False):
            if force or time.monotonic() - last[0] >= .25:
                with _control():
                    if _read().get('job') == job:
                        atomic(ROOT / 'scan.json', value)
                # Only a fixed vocabulary and numeric counts reach the log.
                with private_open(ROOT / 'scan.log', 'w') as log:
                    log.write(json.dumps({key: value.get(key, 0) for key in
                                          ('state', 'files_done', 'files_total', 'pieces_done', 'pieces_total')}) + '\n')
                last[0] = time.monotonic()
                if progress:
                    progress(dict(value))

        def event(data):
            if 'files_to_read' in data:
                value['files_total'] = data['files_to_read']
            if 'files_read' in data:
                value['files_done'] = data['files_read']
            if 'pieces_embedded' in data:
                value.update(pieces_done=data['pieces_embedded'], pieces_total=data['of'])
            publish()

        try:
            if not cached_model():
                raise FindThatChatError('The saved model is missing or damaged. Run ftc download-model.')
            while True:
                checkpoint()
                with api.writer_lock() as acquired:
                    if acquired:
                        value['state'] = 'running'; publish(True)
                        from .core import index
                        from .download import prepare_index
                        api.update_words(api._sources, event, checkpoint=checkpoint)
                        sources = api._sources()
                        checkpoint(); prepare_index(ROOT)
                        result = index(api._get_encoder(), sources, ROOT, budget_root=ROOT,
                                       checkpoint=checkpoint, progress=event)
                        from ._readiness import state
                        ready = state(ROOT, sources, commit=True)
                        value.update(covered=ready['covered'], total=ready['total'], note=result.get('note'),
                                     state='paused' if result.get('reason') in ('capacity', 'space') else 'finished')
                        break
                publish(); cancelled.wait(.2)
        except DownloadCancelled:
            value.update(state='stopped', note='Saved progress is safe. Run ftc scan to continue.')
        except Exception as error:
            from .errors import error_message
            value.update(state='failed', note=error_message(error))
        finally:
            publish(True)


def foreground(progress):
    value = start()
    if value.get('already_running'):
        progress(value)
    try:
        while True:
            value = status(); progress(value)
            if value.get('state') not in ACTIVE:
                if value.get('state') in ('failed', 'crashed'):
                    raise FindThatChatError(value.get('note', 'Scan interrupted. Run ftc scan to continue.'))
                return value
            time.sleep(.3)
    except KeyboardInterrupt:
        stop()
        raise


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--worker':
        from .main import network_guard
        network_guard()
        worker(sys.argv[2])

"""New and changed chats stay findable by exact words while a scan runs."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import random
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest.mock import Mock, patch

from find_that_chat import _scan, api, core
from test_auto import FakeEncoder
from test_v020 import invented, session_headers
import test_v030


class Owners(unittest.TestCase):
    """Deterministic checks with the scan's lock held, without a model."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.home = Path(self.temp.name).resolve()
        self.root = self.home/'.find-that-chat'; self.stack = contextlib.ExitStack()
        self.stack.enter_context(patch.dict(os.environ, HOME=str(self.home), CODEX_HOME=str(self.home/'.codex')))
        self.stack.enter_context(patch.object(api, 'ROOT', self.root))
        self.stack.enter_context(patch.object(api, 'cached_model', return_value=False))

    def tearDown(self):
        self.stack.close(); self.temp.cleanup()

    @contextlib.contextmanager
    def scan(self):
        """Another thread owns the meaning index, as a scan process does."""
        ready, done = threading.Event(), threading.Event()
        def hold():
            with api.writer_lock() as acquired:
                self.assertTrue(acquired); ready.set(); done.wait(30)
        thread = threading.Thread(target=hold); thread.start(); self.assertTrue(ready.wait(5))
        try: yield
        finally: done.set(); thread.join()

    def test_new_changed_and_deleted_chats(self):
        first = invented(self.home); api.refresh(by='words')
        with self.scan():
            started = time.monotonic()
            invented(self.home, n=2, text='zebra printer labels')
            self.assertEqual(len(api.search('zebra')), 1)
            with first.open('a') as out:
                out.write(json.dumps({'type': 'user', 'message': {'content': 'giraffe ladder'}})+'\n')
            self.assertEqual(api.search('giraffe')[0].file, str(first))
            first.unlink(); self.assertFalse(api.search('giraffe'))
            # Python's explicit updates do not skip exact words either.
            invented(self.home, n=3, text='walrus umbrella'); api.refresh(by='words')
            self.assertEqual(len(api.search('walrus', refresh=False)), 1)
            self.assertLess(time.monotonic()-started, 2)

    def test_finished_journals_do_not_break_search_or_budget(self):
        # The other writer can finish a DELETE journal between listing it and
        # chmod/stat. Only disappearance is harmless; permission errors aren't.
        self.root.mkdir();journal=self.root/'index.sqlite3-journal';journal.touch()
        chmod=Path.chmod
        def finish(path,*args,**kwargs):
            if path==journal:journal.unlink();raise FileNotFoundError(str(journal))
            return chmod(path,*args,**kwargs)
        with patch.object(Path,'chmod',new=finish):core.secure_root(self.root)
        missing=Mock();missing.is_file.return_value=True;missing.is_symlink.return_value=False
        missing.stat.side_effect=FileNotFoundError('finished journal')
        base=Mock();base.rglob.return_value=[missing]
        self.assertEqual(core.disk_size(base),0)
        missing.stat.side_effect=PermissionError('denied')
        with self.assertRaises(PermissionError):core.disk_size(base)

    def test_long_word_update_hands_over_and_keeps_the_new_chat(self):
        for n in range(1, 41): invented(self.home, n=n)
        original = core.parse; reading = threading.Event(); errors = []
        def slow(*args, **kwargs):
            if threading.current_thread() is thread: reading.set(); time.sleep(.05)
            return original(*args, **kwargs)
        def update():
            try: api.refresh(by='words')
            except BaseException as error: errors.append(error)
        thread = threading.Thread(target=update)
        with patch.object(core, 'parse', side_effect=slow):
            thread.start(); self.assertTrue(reading.wait(5))
            invented(self.home, n=99, text='zebra printer labels')
            started = time.monotonic(); rows = api.search('zebra'); elapsed = time.monotonic()-started
            self.assertTrue(thread.is_alive(), 'the long update finished first')
            self.assertEqual(len(rows), 1); self.assertLess(elapsed, 1.5)
            thread.join(30)
        self.assertEqual(errors, [])
        # An update that kept its first file list would now have dropped it.
        self.assertEqual(len(api.search('zebra', refresh=False)), 1)
        self.assertEqual(len(api.search('sprocket', limit=99, refresh=False)), 40)

    def test_an_older_release_left_open_keeps_both_indexes(self):
        import fcntl
        invented(self.home); api.refresh(by='words'); invented(self.home, n=2, text='zebra')
        with (self.root/'process.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            rows = api.search('zebra'); self.assertFalse(rows); self.assertIn('saved progress', rows.note)
        self.assertEqual(len(api.search('zebra')), 1)

    def test_killed_owner_leaves_no_lock_behind(self):
        invented(self.home); api.refresh(by='words')
        code = ('import sys,time\nfrom pathlib import Path\nfrom find_that_chat import _locks\nroot=Path(sys.argv[1])\n'
                'with _locks.meaning(root),_locks.words(root,1),_locks.storage(root,1):\n print("held",flush=True);time.sleep(60)')
        owner = subprocess.Popen([sys.executable, '-c', code, str(self.root)], stdout=subprocess.PIPE, text=True)
        try:
            self.assertEqual(owner.stdout.readline().strip(), 'held')
            invented(self.home, n=2, text='zebra')
            started = time.monotonic(); self.assertFalse(api.search('zebra')); self.assertLess(time.monotonic()-started, 1.5)
        finally: owner.kill(); owner.wait(); owner.stdout.close()
        self.assertEqual(len(api.search('zebra')), 1)

    def test_shared_limit_with_both_indexes_writing(self):
        rng = random.Random(7); now = time.time_ns(); limit = 2_000_000; sources = []
        def chat(n, age, text=''):
            path = invented(self.home, n=n, text=text+' '.join(f'{rng.getrandbits(40):010x}' for _ in range(1000)))
            os.utime(path, ns=(now-age,)*2); return path
        for n in range(1, 61): sources.append(chat(n, (100-n)*10**9))
        before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
        peak = [0]; stop = threading.Event(); errors = []; scanning = threading.Event()
        def monitor():
            while not stop.wait(.001): peak[0] = max(peak[0], core.disk_size(self.root))
        class Slow(FakeEncoder):
            def iter_encode(self, *args, **kwargs):
                for item in super().iter_encode(*args, **kwargs): scanning.set(); time.sleep(.02); yield item
        def scan():
            try:
                with api.writer_lock() as acquired:
                    assert acquired
                    core.index(Slow(), list(core.discover()), self.root, budget_root=self.root)
            except BaseException as error: errors.append(error)
        with patch.object(core, 'LIMIT', limit):
            api.refresh(by='words'); watcher = threading.Thread(target=monitor); watcher.start()
            worker = threading.Thread(target=scan); worker.start()
            try:
                self.assertTrue(scanning.wait(10)); during = 0
                for n in range(8):
                    chat(200+n, -n*10**9, text=f'newneedle{n} '); during += worker.is_alive()
                    self.assertEqual(len(api.search(f'newneedle{n}')), 1, n)
            finally: worker.join(60); stop.set(); watcher.join()
            self.assertEqual(errors, []); self.assertGreater(during, 0)
            self.assertLessEqual(peak[0], limit); self.assertGreater(peak[0], limit//3)
            for root in (self.root, self.root/'keyword'):
                db = core.connect(root, readonly=True)
                try:
                    self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
                    # Every completed chat still has its messages and passages.
                    self.assertEqual(db.execute('SELECT count(*) FROM files WHERE path NOT IN (SELECT file FROM messages) OR path NOT IN (SELECT file FROM refs)').fetchone()[0], 0)
                    self.assertEqual(db.execute('SELECT count(*) FROM pieces WHERE id NOT IN (SELECT piece FROM refs)').fetchone()[0], 0)
                finally: db.close()
        for path, value in before.items(): self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), value)

    def test_paused_app_gives_way_to_a_terminal_search(self):
        from find_that_chat import main
        for n in range(1, 6): invented(self.home, n=n)
        with patch.object(main, 'ROOT', self.root), patch.object(main, 'cached_model', return_value=False):
            runtime = {'state': 'starting'}; app = main.Indexer(runtime); original = core.parse
            def pausing(*args, **kwargs):
                if threading.current_thread() is thread and not runtime.get('tested'): runtime['tested'] = True; app.gate.clear()
                return original(*args, **kwargs)
            failures = []
            def run():
                from find_that_chat.download import DownloadCancelled
                try: app.run(once=True)
                except DownloadCancelled: pass
                except BaseException as error: failures.append(error)
            thread = threading.Thread(target=run)
            with patch.object(core, 'parse', side_effect=pausing):
                thread.start()
                try:
                    for _ in range(200):
                        if runtime.get('state') == 'paused': break
                        time.sleep(.01)
                    self.assertEqual(runtime.get('state'), 'paused')
                    invented(self.home, n=50, text='zebra'); self.assertEqual(len(api.search('zebra')), 1)
                    self.assertTrue(thread.is_alive())
                finally: app.gate.set(); thread.join(20)
            self.assertFalse(thread.is_alive()); self.assertEqual(failures, [])
            self.assertEqual(len(api.search('zebra', refresh=False)), 1)


class RealScan(test_v030.Scan):
    """The same checks against real scan processes and the approved model."""

    # Only the lifecycle helpers are shared; their tests run once, in test_v030.
    test_background_start_one_only_search_stop_resume_finish = None
    test_crash_is_detected_and_resumes_without_losing_vectors = None
    test_foreground_finishes_and_no_process_remains = None
    test_app_searches_during_job_and_refreshes_meaning_after_new_chats = None

    def embedding(self):
        """Wait until the scan is past its own exact-word update."""
        for _ in range(400):
            value = _scan.status()
            if value.get('pieces_done', 0) > 0: return value
            time.sleep(.05)
        self.fail(value)

    def found(self, n, word):
        invented(self.home, n=n, text=word+' printer labels')
        started = time.monotonic(); answer = self.cli(word, '--by', 'words', '--json'); elapsed = time.monotonic()-started
        self.assertEqual(answer.returncode, 0, answer.stderr)
        self.assertEqual([r['chat_id'][-3:] for r in json.loads(answer.stdout)['results']], [f'{n:03d}'])
        self.assertLess(elapsed, 1.5)
        code = 'import sys,find_that_chat as f;print(len(f.search(sys.argv[1],by="words")))'
        python = subprocess.run([sys.executable, '-c', code, word], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(python.stdout.strip(), '1', python.stderr)
        self.assertIn(_scan.status()['state'], _scan.ACTIVE, 'the scan finished before the check')

    def vectors(self):
        import numpy as np
        db = core.connect(self.root, readonly=True)
        try: return {r['hash']: np.frombuffer(r['vector'], dtype=np.float32) for r in db.execute('SELECT hash,vector FROM pieces WHERE vector IS NOT NULL')}
        finally: db.close()

    def test_background_stop_crash_resume_and_vectors(self):
        import numpy as np
        self.dense(); self.cli('scan', '--background'); self.embedding()
        self.found(101, 'zebra');saved=self.vectors()
        self.assertTrue(saved)
        self.cli('scan', '--stop'); self.wait({'stopped'})
        self.cli('scan', '--background'); value = self.embedding(); self.found(102, 'walrus')
        os.kill(value['pid'], signal.SIGKILL); self.wait({'crashed'}, seconds=8)
        self.cli('scan', '--background'); self.embedding(); self.found(103, 'giraffe')
        self.wait({'finished'}, seconds=120)
        self.cli('scan', '--background'); time.sleep(.2); self.wait({'finished'}, seconds=60)
        actual = self.vectors()
        for key,vector in saved.items():np.testing.assert_array_equal(actual[key],vector)
        def ranked():
            # Equal word scores keep saved order, so each word query has one match.
            return [[r['chat_id'] for r in json.loads(self.cli(q, '--by', by, '--json').stdout)['results']]
                    for q, by in (('zebra', 'words'), ('walrus', 'words'), ('labels come out empty', 'meaning'), ('a tall animal', 'meaning'))]
        order = ranked()
        # A quiet scan from scratch must give the same vectors and the same order.
        for path in ('index.sqlite3', 'keyword/index.sqlite3', 'auto-ready.json', 'scan.json'): (self.root/path).unlink(missing_ok=True)
        self.cli('browser', '--by', 'words'); self.cli('scan', '--background'); time.sleep(.2); self.wait({'finished'}, seconds=120)
        quiet = self.vectors(); self.assertEqual(set(actual), set(quiet))
        for key, vector in quiet.items(): np.testing.assert_allclose(actual[key], vector, rtol=0, atol=2e-6)
        self.assertEqual(ranked(), order)

    def test_foreground(self):
        self.dense()
        scan = subprocess.Popen([sys.executable, '-m', 'find_that_chat.main', 'scan'], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try: self.embedding(); self.found(101, 'zebra')
        finally: scan.send_signal(signal.SIGINT); scan.wait(30)

    def test_app_open(self):
        self.dense()
        page = subprocess.Popen([sys.executable, '-m', 'find_that_chat.main', '--no-browser', '--port', '0'], env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            url = json.loads(page.stdout.readline())['local_url'].rstrip('/')
            self.cli('scan', '--background'); self.embedding()
            headers=session_headers(url)
            invented(self.home, n=101, text='zebra printer labels'); started=time.monotonic()
            request = urllib.request.Request(url+'/api/search', json.dumps({'query': 'zebra', 'by': 'words'}).encode(), headers=headers)
            with urllib.request.urlopen(request) as response: rows = json.load(response)['chats']
            self.assertLess(time.monotonic()-started,1.5)
            self.assertEqual(len(rows), 1); self.assertIn(_scan.status()['state'], _scan.ACTIVE)
            self.found(102, 'walrus')
        finally:
            page.send_signal(signal.SIGINT); out, err = page.communicate(timeout=15)
            self.assertEqual(page.returncode, 0, err); self.assertNotIn('Traceback', err)

"""Regression and real-model acceptance tests. Only disposable, invented chats.

Set HOME and CODEX_HOME before starting Python. Real model tests use the
read-only directory named by FTC_TEST_MODEL_DIR, served over loopback.
"""
import contextlib
from dataclasses import FrozenInstanceError
import functools
import hashlib
import http.server
import io
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.request

import find_that_chat as ftc
from find_that_chat import api, core, download, main
from find_that_chat._search import Search, KeywordChunks
from find_that_chat.terminal import terminal_text

def session_headers(url):
    with urllib.request.urlopen(url+'/api/session') as response:token=json.load(response)['token']
    return {'Origin':url,'Content-Type':'application/json','X-FTC-Token':token}


def invented(home, app='claude', n=1, text='repair the purple sprocket', old=False):
    text += f' Topic {n}.'
    chat = f'10000000-0000-4000-8000-{n:012d}'
    project = home / 'project with spaces'
    project.mkdir(exist_ok=True)
    root = home / ('.claude/projects/invented' if app == 'claude' else '.codex/sessions')
    root.mkdir(parents=True, exist_ok=True)
    path = root / (chat+'.jsonl')
    when = '2026-12-01T10:00:00Z'
    if app == 'claude':
        records = [{'type': 'user', 'sessionId': chat, 'cwd': str(project), 'timestamp': when,
                    'message': {'content': text}}]
    else:
        records = [{'type': 'session_meta', 'payload': {'id': chat, 'cwd': str(project), 'timestamp': when}},
                   {'type': 'event_msg', 'timestamp': when, 'payload': {'type': 'user_message', 'message': text}}]
    path.write_text('\n'.join(json.dumps(r) for r in records)+'\n')
    if old:
        os.utime(path, (time.time()-40*86400,)*2)
    return path


class Local(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name).resolve()
        self.root = self.home / '.find-that-chat'
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(patch.dict(os.environ, HOME=str(self.home), CODEX_HOME=str(self.home/'.codex')))
        self.stack.enter_context(patch.object(api, 'ROOT', self.root))
        self.stack.enter_context(patch.object(api, 'cached_model', return_value=False))

    def tearDown(self):
        self.stack.close()
        self.temp.cleanup()

    def runcli(self, *args, **kwargs):
        return subprocess.run([sys.executable, '-m', 'find_that_chat.main', *args],
                              capture_output=True, text=True, env=os.environ.copy(), timeout=40, **kwargs)

    def test_01_public_search_survives_module_loading_and_lazy_import(self):
        code = '''
import os, socket, signal, logging, sys
before = (dict(os.environ), socket.socket.connect, signal.getsignal(signal.SIGINT), list(logging.root.handlers))
umask = os.umask(0); os.umask(umask)
import find_that_chat
from find_that_chat import main, server, _search
assert callable(find_that_chat.search)
assert not any(x in sys.modules for x in ('numpy', 'onnxruntime', 'tokenizers'))
assert before == (dict(os.environ), socket.socket.connect, signal.getsignal(signal.SIGINT), list(logging.root.handlers))
after = os.umask(0); os.umask(after)
assert after == umask
'''
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, env=os.environ.copy())
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_02_private_at_creation_and_host_umask(self):
        source = invented(self.home)
        before = source.read_bytes()
        prior = os.umask(0)
        try:
            seen = []
            original = core.os.open
            def opening(path, flags, mode=0o777, *args, **kwargs):
                fd = original(path, flags, mode, *args, **kwargs)
                if flags & os.O_CREAT:
                    seen.append(os.fstat(fd).st_mode & 0o777)
                return fd
            with patch.object(core.os, 'open', opening):
                ftc.search('sprocket', by='words')
            actual = os.umask(0)
            self.assertEqual(actual, 0)
            self.assertTrue(seen)
            self.assertTrue(all(mode & 0o077 == 0 for mode in seen), seen)
            self.assertTrue(all((p.stat().st_mode & 0o077) == 0 for p in self.root.rglob('*') if p.is_file()))
        finally:
            os.umask(prior)
        self.assertEqual(source.read_bytes(), before)

    def test_03_network_unchanged_and_no_search_connections(self):
        invented(self.home)
        original = socket.socket.connect
        host = http.server.ThreadingHTTPServer(('127.0.0.1', 0), QuietHost)
        thread = threading.Thread(target=host.serve_forever, daemon=True); thread.start()
        try:
            with patch.object(socket.socket, 'connect', side_effect=AssertionError('network attempted')):
                ftc.search('sprocket', by='words')
            self.assertIs(socket.socket.connect, original)
            with urllib.request.urlopen(f'http://127.0.0.1:{host.server_port}/') as response:
                self.assertEqual(response.status, 200)
        finally:
            host.shutdown(); host.server_close(); thread.join()

    def test_04_quiet_api_and_clean_json_and_controls(self):
        invented(self.home, text='sprocket \x1b[31mred\x1b[0m \x1b]0;owned\x07 café 雪 \u202e')
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ftc.refresh(by='words')
            ftc.search('sprocket', by='words')
        self.assertEqual((out.getvalue(), err.getvalue()), ('', ''))
        result = self.runcli('search', 'sprocket', '--by', 'words', '--json')
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data['mode'], 'words')
        self.assertEqual(len(data['results']), 1)
        self.assertNotIn('\x1b', result.stdout)
        self.assertNotIn('owned', result.stdout)
        self.assertIn('Search by words', result.stderr)
        self.assertEqual(terminal_text('x\x1b[31my\x00\u202ez'), 'xyz')

    def test_05_date_filters_never_shrink_recent_or_older_index(self):
        invented(self.home, n=1)
        invented(self.home, n=2, old=True)
        self.assertEqual(len(ftc.search('sprocket', by='words')), 1)
        (self.root/'include-older').touch(mode=0o600)
        self.assertEqual(len(ftc.search('sprocket', by='words')), 2)
        self.assertFalse(ftc.search('sprocket', by='words', after='2026-12-02'))
        self.assertEqual(len(ftc.search('sprocket', by='words', refresh=False)), 2)
        self.assertTrue((self.root/'include-older').exists())

    def test_06_refresh_selected_keyword_index(self):
        invented(self.home)
        result = ftc.search('sprocket', by='words')
        self.assertTrue(result)
        self.assertTrue((self.root/'keyword/index.sqlite3').exists())
        self.assertFalse((self.root/'index.sqlite3').exists())
        with self.assertRaisesRegex(ftc.FindThatChatError, 'download_model'):
            ftc.search('sprocket', by='meaning')

    def test_07_read_only_with_page_lock_first_run_and_database_lock(self):
        import fcntl
        self.assertEqual(ftc.search('anything', by='words', refresh=False), [])
        self.assertFalse(self.root.exists())
        invented(self.home)
        ftc.refresh(by='words')
        index_path = self.root/'keyword/index.sqlite3'
        before = hashlib.sha256(index_path.read_bytes()).hexdigest()
        with (self.root/'process.lock').open('r+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch.object(core, 'secure_root', side_effect=AssertionError('read wrote files')):
                result = ftc.search('sprocket', by='words')
            self.assertTrue(result)
            self.assertIn('web page', result.note)
        self.assertEqual(hashlib.sha256(index_path.read_bytes()).hexdigest(), before)
        db = sqlite3.connect(index_path)
        try:
            db.execute('BEGIN EXCLUSIVE')
            with self.assertRaisesRegex(ftc.FindThatChatError, 'locked'):
                ftc.search('sprocket', by='words', refresh=False)
        finally:
            db.rollback(); db.close()
        runs = [subprocess.Popen([sys.executable, '-m', 'find_that_chat.main', 'search', 'sprocket', '--by', 'words', '--json'], env=os.environ.copy(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
        for run in runs:
            stdout, stderr = run.communicate(timeout=40)
            self.assertEqual(run.returncode, 0, stderr)
            self.assertEqual(len(json.loads(stdout)['results']), 1)

    def test_08_real_limit_preserves_top_five(self):
        for n in range(1, 10):
            invented(self.home, n=n)
        five = ftc.search('sprocket', by='words')
        nine = ftc.search('sprocket', by='words', limit=9)
        self.assertEqual(nine[:5], five)
        self.assertEqual(len(nine), 9)
        with self.assertRaises(FrozenInstanceError):
            five[0].title = 'changed'
        self.assertEqual(set(five[0].to_dict()), {'title','app','project','date','asked','text','chat_id','file','line','resume_command'})

    def test_09_progress_resume_after_interruption(self):
        for n in range(1, 4):
            invented(self.home, n=n)
        events = []
        def stop(event):
            events.append(event)
            if event.get('files_read'):
                raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            ftc.search('sprocket', by='words', progress=stop)
        saved = ftc.search('sprocket', by='words', refresh=False)
        self.assertTrue(saved)
        self.assertEqual(len(ftc.search('sprocket', by='words')), 3)
        self.assertTrue(events)

    def test_10_no_heavy_import_on_words_search(self):
        invented(self.home)
        result = subprocess.run([sys.executable, '-c', 'import sys; from find_that_chat import search; search("sprocket", by="words"); assert not any(m in sys.modules for m in ("numpy","tokenizers","onnxruntime"))'], env=os.environ.copy(), capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_11_single_version_source(self):
        import importlib.metadata
        self.assertEqual(main.VERSION, ftc.__version__)
        self.assertEqual(importlib.metadata.version('find-that-chat'), ftc.__version__)
        self.assertIn('@v'+ftc.__version__, download.INSTALL_COMMAND)
        literals=[path.name for path in Path(ftc.__file__).parent.iterdir()
                  if path.suffix in ('.py','.js') and __import__('re').search(r'(?<![.\d])0\.\d+\.\d+',path.read_text())]
        self.assertEqual(literals,['__init__.py'])
        self.assertEqual(self.runcli('--version').stdout.strip(), 'find-that-chat '+ftc.__version__)

    def test_edge_cases_and_validation_and_sources_preserved(self):
        self.assertFalse(ftc.search('nothing', by='words'))
        sources = [invented(self.home, 'claude', 1, '紫 sprocket password=hunter2'), invented(self.home, 'codex', 2)]
        with sources[0].open('a') as stream:
            stream.write('{broken json\n[]\n')
        hashes = [hashlib.sha256(p.read_bytes()).hexdigest() for p in sources]
        for app in ('claude', 'codex'):
            matches = ftc.search('sprocket', by='words', app=app)
            self.assertEqual([r.app for r in matches], [app])
        for query in ('"sprocket" AND OR NOT * : ^ - ()', '紫', '"'):
            ftc.search(query, by='words')
        masked = ftc.search('紫', by='words')[0]
        self.assertNotIn('hunter2', masked.text)
        self.assertIn('[MASKED]', masked.text)
        self.assertEqual(len(ftc.search('sprocket', by='words', project=str(self.home/'project with spaces'))), 2)
        (self.home/'project with spaces').rmdir()
        ftc.search('sprocket', by='words')
        for kwargs in ({'by':'bad'}, {'app':'bad'}, {'app':''}, {'limit':0}, {'limit':True}, {'after':''}, {'after':'2026-02-30'}, {'before':'x'}, {'after':'2026-12-02','before':'2026-12-01'}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                ftc.search('question', **kwargs)
        for query in ('', ' ', None):
            with self.assertRaises(ValueError): ftc.search(query)
        for texts, kind in ((['x'],'bad'), ('x','query'), ([1],'query')):
            with self.assertRaises(ValueError): ftc.embed(texts, kind)
        self.assertEqual([hashlib.sha256(p.read_bytes()).hexdigest() for p in sources], hashes)

    def test_terminal_errors_empty_and_confirm_and_windows(self):
        for args in (('search',''), ('search','x','--limit','0'), ('search','x','--after','wrong'), ('search','x','--by','bad')):
            self.assertEqual(self.runcli(*args).returncode, 2)
        self.assertEqual(self.runcli('search','x','--by','meaning').returncode, 1)
        self.assertEqual(self.runcli('search','x','--by','words').returncode, 0)
        self.assertEqual(self.runcli('download-model', input='n\n').returncode, 0)
        self.assertEqual(self.runcli('remove-model').returncode, 0)
        with patch.object(api.sys, 'platform', 'win32'):
            with self.assertRaisesRegex(ftc.FindThatChatError, 'macOS and Linux'):
                ftc.search('x')

    def test_either_app_alone_and_resume_paths(self):
        import shlex
        for app in ('claude','codex'):
            source=invented(self.home,app=app)
            with patch.object(api.shutil,'which',return_value='/invented/cli'):
                result=ftc.search('sprocket',by='words')
                self.assertEqual([r.app for r in result],[app])
                self.assertIn('cd -- '+shlex.quote(str(self.home/'project with spaces')),result[0].resume_command)
                (self.home/'project with spaces').rmdir()
                result=ftc.search('sprocket',by='words')
                self.assertFalse(result[0].resume_command.startswith('cd'))
            source.unlink()
            ftc.refresh(by='words')

    def test_closed_pipe_and_ctrl_c_and_simultaneous_first_run(self):
        invented(self.home)
        runs=[subprocess.Popen([sys.executable,'-m','find_that_chat.main','search','sprocket','--by','words','--json'],
                               env=os.environ.copy(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for _ in range(2)]
        for run in runs:
            out,err=run.communicate(timeout=20)
            self.assertEqual(run.returncode,0,err)
            self.assertEqual(json.loads(out)['mode'],'words')
        page=subprocess.Popen([sys.executable,'-c',
            'import time; from find_that_chat import main; main.main=lambda: (print("ready",flush=True),time.sleep(30)); main.cli()'],
            env=os.environ.copy(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        self.assertEqual(page.stdout.readline().strip(),'ready')
        page.send_signal(signal.SIGINT)
        out,err=page.communicate(timeout=10)
        self.assertEqual(page.returncode,0,err)
        self.assertNotIn('Traceback',err)
        process=subprocess.Popen([sys.executable,'-m','find_that_chat.main','search','sprocket','--by','words','--json'],
                                 env=os.environ.copy(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        process.stdout.close()
        err=process.stderr.read(); process.stderr.close(); process.wait(timeout=20)
        self.assertEqual(process.returncode,0,err)
        self.assertNotIn('BrokenPipe',err)


class QuietHost(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b'fictional')


class Model(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = os.environ.get('FTC_TEST_MODEL_DIR')
        if not directory:
            raise RuntimeError('Set FTC_TEST_MODEL_DIR to the approved read-only ONNX directory; real-model tests are mandatory.')
        cls.temp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.temp.name).resolve()
        cls.root = cls.home/'.find-that-chat'
        cls.cache = cls.home/'.cache/find-that-chat/model-v1'
        class Host(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args): pass
        cls.host = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Host, directory=directory))
        cls.thread = threading.Thread(target=cls.host.serve_forever, daemon=True); cls.thread.start()
        cls.stack = contextlib.ExitStack()
        cls.stack.enter_context(patch.dict(os.environ, HOME=str(cls.home), CODEX_HOME=str(cls.home/'.codex'), FIND_THAT_CHAT_MODEL_URL=f'http://127.0.0.1:{cls.host.server_port}/'))
        cls.stack.enter_context(patch.object(api, 'ROOT', cls.root))
        cls.stack.enter_context(patch.object(api, 'CACHE', cls.cache))
        cls.stack.enter_context(patch.object(api, 'cached_model', functools.partial(download.cached_model, cls.cache)))
        cls.stack.enter_context(patch.object(api, 'ensure_model', functools.partial(download.ensure_model, cls.cache)))
        cls.stack.enter_context(patch.object(api, '_encoder', None))
        cls.events = []
        with contextlib.redirect_stdout(io.StringIO()) as stdout:
            ftc.download_model(progress=cls.events.append)
        assert stdout.getvalue() == ''
        cls.paths = [invented(cls.home, n=1, text='The refresh credential expires after sixty minutes, invalidating the browser session.'),
                     invented(cls.home, 'codex', n=2, text='Paint the navigation bar purple and fix the button spacing.')]
        cls.before = [hashlib.sha256(p.read_bytes()).hexdigest() for p in cls.paths]

    @classmethod
    def tearDownClass(cls):
        assert [hashlib.sha256(p.read_bytes()).hexdigest() for p in cls.paths] == cls.before
        cls.stack.close(); cls.host.shutdown(); cls.host.server_close(); cls.thread.join(); cls.temp.cleanup()

    def test_real_model_semantic_without_useful_word_overlap_and_embed(self):
        question = 'Why do users keep getting logged out?'
        self.assertFalse(ftc.search(question, by='words'))
        events = []
        ftc.refresh(by='meaning', progress=events.append)
        matches = ftc.search(question, by='meaning', progress=events.append)
        self.assertEqual(matches[0].chat_id, '10000000-0000-4000-8000-000000000001')
        self.assertEqual([row.chat_id for row in matches], ['10000000-0000-4000-8000-000000000001','10000000-0000-4000-8000-000000000002'])
        self.assertEqual(matches.mode, 'meaning')
        self.assertTrue(events)
        import numpy as np
        vectors = ftc.embed(['hello', 'snow 雪'], kind='query')
        self.assertEqual(vectors.dtype, np.float32)
        self.assertEqual(vectors.shape, (2,512))
        np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-6)
        self.assertEqual(ftc.embed([], kind='passage').shape, (0,512))
        self.assertTrue(self.events)
        with patch.object(socket.socket, 'connect', side_effect=AssertionError('network attempted')):
            self.assertEqual(ftc.search(question, by='meaning', refresh=False), matches)
        ftc.refresh(by='meaning')
        self.assertTrue((self.root/'index.sqlite3').exists())
        self.assertTrue((self.root/'keyword/index.sqlite3').exists())

    def test_auto_transition_survives_new_terminal_process_and_new_chat(self):
        ftc.refresh(by='words');ftc.refresh(by='meaning')
        self.assertEqual(ftc.search('browser',refresh=False).mode,'meaning')
        arrival=invented(self.home,n=3,text='unicorn arrival')
        try:
            result=subprocess.run([sys.executable,'-m','find_that_chat.main','search','browser','--json','--no-refresh'],
                                  env=os.environ.copy(),capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout)['mode'],'meaning')
        finally:arrival.unlink()

    def test_host_process_and_cold_meaning_search_without_network(self):
        script='''
import os, socket, urllib.request
from unittest.mock import patch
from find_that_chat import search
before=dict(os.environ)
umask=os.umask(0); os.umask(umask)
original=socket.socket.connect
with patch.object(socket.socket,'connect',side_effect=AssertionError('network attempted')), patch.object(socket,'getaddrinfo',side_effect=AssertionError('DNS attempted')):
    result=search('browser',by='meaning')
    assert result.mode=='meaning' and result
assert socket.socket.connect is original
assert dict(os.environ)==before
after=os.umask(0); os.umask(after)
assert after==umask
with urllib.request.urlopen(os.environ['FIND_THAT_CHAT_MODEL_URL']+'tokenizer.json') as response:
    assert response.status==200
    response.read()
'''
        result=subprocess.run([sys.executable,'-c',script],env=os.environ.copy(),capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(result.stdout,'')

    def test_v010_saved_model_and_index_keep_vectors_and_older_choice(self):
        ftc.search('browser', by='meaning')
        marker = self.root/'embedding-model.json'
        identity = json.loads(marker.read_text())
        self.assertEqual(identity['model_sha256'], download.MANIFEST['files'][0]['sha256'])
        index_path = self.root/'index.sqlite3'
        before = hashlib.sha256(index_path.read_bytes()).hexdigest()
        (self.root/'include-older').touch(mode=0o600)
        with patch.object(download.urllib.request, 'build_opener', side_effect=AssertionError('unexpected download')):
            ftc.download_model()
            ftc.search('browser', by='meaning')
        self.assertEqual(hashlib.sha256(index_path.read_bytes()).hexdigest(), before)
        self.assertTrue((self.root/'include-older').exists())

    def test_verified_model_cache_covers_search_embed_and_encoder_replacement(self):
        download._VERIFIED.pop(str(self.cache),None)
        with patch.object(download,'filehash',wraps=download.filehash) as hashing:
            ftc.embed(['browser']);old=api._get_encoder()
            ftc.embed(['browser']);ftc.search('browser',by='meaning',refresh=False)
            self.assertEqual(hashing.call_count,len(download.MANIFEST['files']))
            path=self.cache/'tokenizer.json';stamp=path.stat()
            os.utime(path,ns=(stamp.st_atime_ns,stamp.st_mtime_ns+1))
            ftc.embed(['browser'])
            self.assertIsNot(api._get_encoder(),old)
            self.assertEqual(hashing.call_count,2*len(download.MANIFEST['files']))

    def test_zz_real_semantic_progress_resumes_saved_vectors(self):
        events=[]
        root=self.home/'resume-index'
        def stop(event):
            events.append(event)
            if event.get('pieces_embedded'):
                raise KeyboardInterrupt
        with patch.object(api,'ROOT',root):
            with self.assertRaises(KeyboardInterrupt):
                ftc.refresh(by='meaning',progress=stop)
            db=core.connect(root,readonly=True)
            try:
                saved=db.execute('SELECT count(*) FROM pieces WHERE vector IS NOT NULL').fetchone()[0]
            finally: db.close()
            self.assertGreater(saved,0)
            later=[]
            ftc.refresh(by='meaning',progress=later.append)
            matches=ftc.search('browser',by='meaning')
            self.assertEqual(len(matches),2)
            self.assertLess(sum(e.get('pieces_embedded',0) for e in later),len(matches))

    def test_web_terminal_python_parity_and_legacy_flags(self):
        ftc.refresh(by='words')
        ftc.refresh(by='meaning')
        def run(*args, **kwargs):
            return subprocess.run([sys.executable,'-m','find_that_chat.main',*args],
                                  env=os.environ.copy(),capture_output=True,text=True,timeout=40,**kwargs)
        for flag in ('--help','--version','--index-only','--search','--index-only'):
            if flag == '--search': continue
            result=run(flag)
            self.assertEqual(result.returncode,0,result.stderr)
        # --search was a no-op legacy flag; combine it with an exit-producing flag.
        self.assertEqual(run('--search','--index-only').returncode,0)
        for mode in ('words','meaning'):
            (self.root/'search-mode.json').write_text(json.dumps({'meaning':True,'selection':'keyword' if mode=='words' else 'embed'}))
            command=[sys.executable,'-m','find_that_chat.main','--no-browser','--port','0']
            if mode=='words': command.append('--serve-only')
            page=subprocess.Popen(command,env=os.environ.copy(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                url=json.loads(page.stdout.readline())['local_url'].rstrip('/')
                for _ in range(600):
                    with urllib.request.urlopen(url+'/api/status') as response: status=json.load(response)
                    if status['state']=='error' or (mode=='meaning' and status.get('model_state')=='error'):
                        self.fail('web worker failed: '+json.dumps(status))
                    if status['state']=='ready' and (mode=='words' or status.get('meaning_available')): break
                    time.sleep(.05)
                else: self.fail('web index did not become ready: '+json.dumps(status))
                for filters in ({},{'app':'claude'},{'project':str(self.home/'project with spaces'),'after':'2026-12-01','before':'2026-12-01'}):
                    request=urllib.request.Request(url+'/api/search',json.dumps({'query':'browser','filters':filters}).encode(),
                                                   headers=session_headers(url))
                    with urllib.request.urlopen(request) as response: web=json.load(response)
                    python=ftc.search('browser',by=mode,**filters)
                    args=['search','browser','--by',mode,'--json']
                    for key,value in filters.items(): args += ['--'+key,value]
                    cli=run(*args)
                    self.assertEqual(cli.returncode,0,cli.stderr)
                    terminal=json.loads(cli.stdout)
                    expected=[r.chat_id for r in python]
                    self.assertEqual([r['display_chat'] for r in web['chats']],expected)
                    self.assertEqual([r['chat_id'] for r in terminal['results']],expected)
                    self.assertEqual(terminal['mode'],python.mode)
                if os.environ.get('FTC_PLAYWRIGHT'):
                    browser_env=dict(os.environ,FTC_BROWSER_URL=url,FTC_BROWSER_MODE=mode,FTC_SCREENSHOT_DIR=str(Path.cwd()/'.validation'))
                    result=subprocess.run(['node','tests/browser.cjs'],env=browser_env,capture_output=True,text=True,timeout=50)
                    self.assertEqual(result.returncode,0,result.stderr)
                    print(result.stdout.strip())
            finally:
                page.send_signal(signal.SIGINT)
                stdout,stderr=page.communicate(timeout=15)
                self.assertEqual(page.returncode,0,stderr)
                self.assertNotIn('Traceback',stderr)
        # Existing model/index format uses the same schema and manifest marker.
        keep=run('--delete-index',input='n\n')
        self.assertEqual(keep.returncode,0)
        self.assertTrue((self.root/'include-older').exists())


if __name__ == '__main__':
    unittest.main()

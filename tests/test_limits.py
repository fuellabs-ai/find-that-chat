"""Storage, deadlines, cache identity and cause-specific error regressions."""
import contextlib
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import sqlite3
import subprocess
import sys
import signal
import tempfile
import threading
import time
import unittest
import urllib.request
from unittest.mock import patch

from find_that_chat import api, core, download, FindThatChatError
from find_that_chat import _indexing
from find_that_chat._search import KeywordChunks, Search
from test_v020 import invented, session_headers


class Limits(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.home=Path(self.temp.name).resolve()
        self.root=self.home/'.find-that-chat';self.stack=contextlib.ExitStack()
        self.stack.enter_context(patch.dict(os.environ,HOME=str(self.home),CODEX_HOME=str(self.home/'.codex')))
        self.stack.enter_context(patch.object(api,'ROOT',self.root))
        self.stack.enter_context(patch.object(api,'cached_model',return_value=False))

    def tearDown(self):self.stack.close();self.temp.cleanup()

    def test_search_deadline_saves_offset_and_refresh_finishes(self):
        source=invented(self.home,text='deadline sprocket')
        api.refresh(by='words')
        with source.open('a') as out:
            for _ in range(100):out.write(json.dumps({'type':'progress','data':'x '*32000})+'\n')
        original=core.parse
        def slow(*args,**kwargs):
            callback=kwargs['checkpoint']
            def step(state):time.sleep(.002);callback(state)
            return original(*args,**dict(kwargs,checkpoint=step))
        offsets=[]
        with patch.object(api,'SEARCH_SECONDS',.015),patch.object(core,'parse',side_effect=slow):
            for _ in range(3):
                matches=api.search('sprocket',by='words')
                self.assertIn('Search again to continue',matches.note)
                db=core.connect(self.root/'keyword',readonly=True)
                try: offsets.append(json.loads(db.execute('SELECT state FROM pending_files').fetchone()[0])['offset'])
                finally:db.close()
        self.assertTrue(all(a<b for a,b in zip(offsets,offsets[1:])),offsets)
        result=api.refresh(by='words')
        self.assertIsNone(result['reason'])
        self.assertEqual(len(api.search('sprocket',by='words',refresh=False)),1)

    def populate(self,n=24):
        rng=random.Random(42);paths=[]
        for number in range(n):
            text='sprocket '+ ' '.join(f'{rng.getrandbits(40):010x}' for _ in range(1000))
            path=invented(self.home,n=number+1,text=text)
            os.utime(path,ns=(time.time_ns()-10_000_000_000+number,)*2);paths.append(path)
        return paths

    def test_real_capacity_both_indexes_evict_oldest_and_do_not_retry(self):
        paths=self.populate();before=[hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]
        peak=[0];stop=threading.Event()
        def monitor():
            while not stop.wait(.001):
                try:peak[0]=max(peak[0],core.disk_size(self.root))
                except FileNotFoundError:pass
        thread=threading.Thread(target=monitor);thread.start()
        try:
            with patch.object(core,'LIMIT',2_000_000):
                result=api.refresh(by='words')
                self.assertEqual(result['reason'],'capacity',result)
                self.assertGreater(result['searchable_chats'],0)
                self.assertLess(result['searchable_chats'],len(paths))
                with patch.object(core,'parse',side_effect=AssertionError('retried blocked chats')):
                    second=api.refresh(by='words')
                    self.assertEqual(second['files_read'],0)
                    self.assertIn('storage limit',api.search('sprocket',by='words').note)
                # A new recent chat displaces the oldest saved chats, then stays searchable.
                new=invented(self.home,n=99,text='freshest sprocket')
                updated=api.refresh(by='words')
                self.assertTrue(api.search('freshest',by='words',refresh=False))
                self.assertGreater(updated['chats_evicted'],0)
                rows=core.connect(self.root/'keyword',readonly=True)
                try: mtimes=[r[0] for r in rows.execute('SELECT mtime FROM files')]
                finally:rows.close()
                self.assertEqual(min(mtimes), sorted(p.stat().st_mtime_ns for p in paths+[new])[-len(mtimes)])
                # A second real FTS index must share the same cap and journal reserve.
                core.index(KeywordChunks(),list(core.discover()),self.root,embed=False,budget_root=self.root)
                self.assertLessEqual(core.disk_size(self.root),core.LIMIT)
        finally:stop.set();thread.join()
        self.assertLessEqual(peak[0],2_000_000,peak)
        self.assertEqual([hashlib.sha256(p.read_bytes()).hexdigest() for p in paths],before)

    def test_low_disk_preserves_results_and_waits_until_space_returns(self):
        invented(self.home);api.refresh(by='words');invented(self.home,n=2,text='new sprocket')
        usage=shutil.disk_usage(self.home)
        with patch.object(_indexing.shutil,'disk_usage',return_value=type(usage)(usage.total,usage.used,1)):
            results=api.search('sprocket',by='words')
            self.assertTrue(results);self.assertIn('Low disk space',results.note)
            with patch.object(core,'parse',side_effect=AssertionError('retried low-space scan')):
                self.assertTrue(api.search('sprocket',by='words'))
        self.assertEqual(len(api.search('sprocket',by='words')),2)

    def test_first_run_low_disk_returns_empty_saved_results_without_parsing(self):
        invented(self.home);usage=shutil.disk_usage(self.home)
        with patch.object(_indexing.shutil,'disk_usage',return_value=type(usage)(usage.total,usage.used,1)),patch.object(core,'parse',side_effect=AssertionError('low-space scan ran')):
            for _ in range(2):
                result=api.search('sprocket',by='words')
                self.assertEqual(result,[]);self.assertIn('0 of 1 newest chats searchable',result.note)
                self.assertFalse((self.root/'keyword/index.sqlite3').exists())

    def test_upgrade_legacy_database_keeps_vectors_and_older_choice(self):
        source=invented(self.home);api.refresh(by='words')
        (self.root/'include-older').touch(mode=0o600)
        root=self.root/'keyword';db=sqlite3.connect(root/'index.sqlite3')
        db.execute('PRAGMA auto_vacuum=NONE');db.execute('VACUUM')
        db.execute("UPDATE pieces SET vector=x'01020304'");db.commit();db.close()
        api.refresh(by='words')
        db=core.connect(root,readonly=True)
        try:
            self.assertEqual(db.execute('PRAGMA auto_vacuum').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT vector FROM pieces').fetchone()[0],b'\x01\x02\x03\x04')
        finally:db.close()
        self.assertTrue((self.root/'include-older').exists())
        self.assertEqual(api.search('sprocket',by='words')[0].file,str(source))

    def test_errors_name_actual_cause(self):
        for error,expected in ((PermissionError(13,'denied'),'Permission denied'),
                               (FileNotFoundError(2,'missing'),'not found'),
                               (RuntimeError('tokenizer is invalid'),'tokenizer is invalid'),
                               (sqlite3.DatabaseError('malformed database'),'malformed database')):
            with self.subTest(error=error),patch.object(api,'index',side_effect=error):
                with self.assertRaises(FindThatChatError) as caught:api.refresh(by='words')
                self.assertIn(expected,str(caught.exception))
                self.assertNotIn('free space',str(caught.exception).lower())

    def test_model_hash_once_rehash_on_change_remove_and_replace(self):
        cache=self.home/'model';cache.mkdir();path=cache/'fixture.onnx';body=b'fictional model'
        path.write_bytes(body);item={'name':path.name,'size':len(body),'sha256':hashlib.sha256(body).hexdigest()}
        with patch.dict(download.MANIFEST,files=[item]),patch.object(download,'filehash',wraps=download.filehash) as hashing:
            self.assertTrue(download.cached_model(cache));self.assertTrue(download.cached_model(cache))
            self.assertEqual(hashing.call_count,1)
            os.utime(path,ns=(path.stat().st_atime_ns,path.stat().st_mtime_ns+1))
            self.assertTrue(download.cached_model(cache));self.assertEqual(hashing.call_count,2)
            replacement=cache/'new';replacement.write_bytes(body);replacement.replace(path)
            self.assertTrue(download.cached_model(cache));self.assertEqual(hashing.call_count,3)
            path.write_bytes(b'x'*len(body))
            self.assertFalse(download.cached_model(cache));self.assertEqual(hashing.call_count,4)
            path.unlink();self.assertFalse(download.cached_model(cache))

    def test_capacity_note_and_order_match_web_terminal_python(self):
        self.populate()
        script='import sys; from find_that_chat import core,main; core.LIMIT=2000000; sys.argv=["find-that-chat"]+sys.argv[1:]; main.cli()'
        page=subprocess.Popen([sys.executable,'-c',script,'--no-browser','--port','0'],env=os.environ.copy(),
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            url=json.loads(page.stdout.readline())['local_url'].rstrip('/')
            for _ in range(200):
                with urllib.request.urlopen(url+'/api/status') as response:status=json.load(response)
                if status['state']=='ready':break
                time.sleep(.02)
            else:self.fail('page not ready')
            with patch.object(core,'LIMIT',2_000_000):results=api.search('sprocket',by='words')
            self.assertIn(status['label'],results.note)
            request=urllib.request.Request(url+'/api/search',json.dumps({'query':'sprocket','filters':{}}).encode(),headers=session_headers(url))
            with urllib.request.urlopen(request) as response:web=json.load(response)
            terminal=subprocess.run([sys.executable,'-c',script,'search','sprocket','--by','words','--json'],env=os.environ.copy(),capture_output=True,text=True,timeout=30)
            self.assertEqual(terminal.returncode,0,terminal.stderr)
            self.assertIn(results.note,terminal.stderr)
            self.assertEqual([r['display_chat'] for r in web['chats']],[r.chat_id for r in results])
            self.assertEqual([r['chat_id'] for r in json.loads(terminal.stdout)['results']],[r.chat_id for r in results])
            if os.environ.get('FTC_PLAYWRIGHT'):
                env=dict(os.environ,FTC_BROWSER_URL=url,FTC_BROWSER_QUERY='sprocket',FTC_BROWSER_MODE='capacity',FTC_SCREENSHOT_DIR=str(Path.cwd()/'.validation'))
                check=subprocess.run(['node','tests/browser.cjs'],env=env,capture_output=True,text=True,timeout=45)
                self.assertEqual(check.returncode,0,check.stderr)
        finally:
            page.send_signal(signal.SIGINT);out,err=page.communicate(timeout=15)
            self.assertEqual(page.returncode,0,err)

"""Short command, bounded maintenance and explicit scan lifecycle regressions."""
import contextlib
import functools
import hashlib
import http.server
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from find_that_chat import api,core,_scan,download
from test_v020 import invented,session_headers


class FastSearch(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.home=Path(self.temp.name).resolve();self.root=self.home/'.find-that-chat'
        self.stack=contextlib.ExitStack()
        self.stack.enter_context(patch.dict(os.environ,HOME=str(self.home),CODEX_HOME=str(self.home/'.codex')))
        self.stack.enter_context(patch.object(api,'ROOT',self.root))
        self.stack.enter_context(patch.object(api,'cached_model',return_value=False))
    def tearDown(self):self.stack.close();self.temp.cleanup()
    def cli(self,*args):
        return subprocess.run([sys.executable,'-m','find_that_chat.main',*args],env=os.environ.copy(),capture_output=True,text=True,timeout=20)
    def test_shorthand_and_reserved_subcommand_questions(self):
        invented(self.home,text='scan search download-model remove-model the old browser session')
        for question in ('browser session','scan the old browser','search the old browser'):
            r=self.cli(question,'--by','words','--json');self.assertEqual(r.returncode,0,r.stderr);self.assertTrue(json.loads(r.stdout)['results'])
        for reserved in ('scan','search','download-model','remove-model'):
            r=self.cli('search','--by','words','--json','--',reserved)
            self.assertEqual(r.returncode,0,r.stderr);self.assertTrue(json.loads(r.stdout)['results'])
        r=self.cli('--','scan');self.assertEqual(r.returncode,0,r.stderr);self.assertIn('scan',r.stdout)
        self.assertNotEqual(self.cli('scan','the old browser').returncode,0)
        help=self.cli('--help');self.assertIn('usage: ftc',help.stdout);self.assertIn('scan [--background',help.stdout)
    def test_first_word_scan_finishes_then_maintenance_is_bounded(self):
        for i in range(5):invented(self.home,n=i+1)
        events=[];result=api.search('sprocket',limit=20,progress=events.append)
        self.assertEqual(len(result),5);self.assertTrue(events)
        original=api._update;calls=[]
        def update(mode,sources,progress,budget):calls.append((mode,budget));return original(mode,sources,progress,budget)
        with patch.object(api,'_update',side_effect=update),patch.object(api,'_get_encoder',side_effect=AssertionError('meaning scan started')):
            invented(self.home,n=6);result=api.search('sprocket',limit=20)
        self.assertEqual(len(result),6);self.assertEqual(calls,[('words',1.0)])
    def test_search_during_scan_never_waits_for_writer(self):
        invented(self.home);api.refresh(by='words')
        import fcntl
        with (self.root/'process.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            start=time.monotonic();rows=api.search('sprocket');elapsed=time.monotonic()-start
        self.assertTrue(rows);self.assertLess(elapsed,.3);self.assertIn('saved progress',rows.note)
    def test_no_model_starts_no_job_and_missing_model_scan_is_clear(self):
        invented(self.home);self.cli('sprocket')
        self.assertFalse((self.root/'scan.json').exists())
        r=self.cli('scan','--background');self.assertNotEqual(r.returncode,0);self.assertIn('download-model',r.stderr)
    def test_empty_meaning_does_not_claim_word_coverage_or_start_inference(self):
        invented(self.home);api.refresh(by='words')
        with patch.object(api,'cached_model',return_value=True),patch.object(api,'_get_encoder',return_value=object()):
            result=api.search('sprocket',by='meaning')
        self.assertEqual(result.mode,'meaning');self.assertFalse(result)
        self.assertIn('No chats are saved for search by meaning',result.note)
        self.assertNotIn('1 of 1',result.note)


class App(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.home=Path(self.temp.name).resolve();self.env=dict(os.environ,HOME=str(self.home),CODEX_HOME=str(self.home/'.codex'))
        self.paths=[invented(self.home,n=1),invented(self.home,'codex',n=2)]
        self.page=subprocess.Popen([sys.executable,'-m','find_that_chat.main','--no-browser','--port','0'],env=self.env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        self.url=json.loads(self.page.stdout.readline())['local_url'].rstrip('/')
        for _ in range(200):
            with urllib.request.urlopen(self.url+'/api/status') as response:value=json.load(response)
            if value.get('state')=='ready':break
            time.sleep(.02)
        else:self.fail(value)
    def tearDown(self):
        self.page.send_signal(signal.SIGINT);out,err=self.page.communicate(timeout=15)
        self.assertEqual(self.page.returncode,0,err);self.assertNotIn('Traceback',err);self.temp.cleanup()
    def post(self,path,data,headers=None):
        request=urllib.request.Request(self.url+path,json.dumps(data).encode(),headers=headers or session_headers(self.url))
        with urllib.request.urlopen(request) as response:return json.load(response)
    def test_already_running_opens_same_verified_instance(self):
        browser=self.home/'browser';opened=self.home/'opened'
        browser.write_text('#!/bin/sh\nprintf "%s" "$1" > "'+str(opened)+'"\n');browser.chmod(0o700)
        env=dict(self.env,BROWSER=str(browser)+' %s')
        r=subprocess.run([sys.executable,'-m','find_that_chat.main'],env=env,capture_output=True,text=True,timeout=10)
        self.assertEqual(r.returncode,0,r.stderr);self.assertIn('Already running',r.stdout);self.assertEqual(opened.read_text(),self.url+'/')
        self.assertEqual(json.loads((self.home/'.find-that-chat/instance.json').read_text())['pid'],self.page.pid)
    def test_recent_and_paged_whole_conversation_and_security(self):
        recent=self.post('/api/recent',{});self.assertEqual(len(recent['chats']),2)
        row=recent['chats'][0];context=self.post('/api/conversation',row)
        self.assertTrue(context['messages']);self.assertTrue(any(m['match'] for m in context['messages']))
        for chat in recent['chats']:
            page=self.post('/api/conversation',chat)
            message=page['messages'][0]
            self.assertEqual(message['date'],'2026-12-01T10:00:00Z')
            chunk=self.post('/api/conversation',dict(chat,message_seq=message['seq'],text_offset=1))
            self.assertEqual(chunk['messages'][0]['date'],message['date'])
            self.assertEqual(chunk['version'],page['version'])
        with self.assertRaises(urllib.error.HTTPError) as error:self.post('/api/search',{'query':'sprocket'},headers={'Origin':self.url,'Content-Type':'application/json'})
        self.assertEqual(error.exception.code,403)
        headers=session_headers(self.url);headers['Origin']='https://evil.example'
        with self.assertRaises(urllib.error.HTTPError) as error:self.post('/api/search',{'query':'sprocket'},headers=headers)
        self.assertEqual(error.exception.code,403)
        request=urllib.request.Request(self.url+'/api/session',headers={'Host':'evil.example'})
        with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(request)
        self.assertEqual(error.exception.code,403)
        with self.assertRaises(urllib.error.HTTPError):self.post('/api/conversation',dict(row,file='/etc/passwd'))


class Scan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.environ.get('FTC_TEST_MODEL_DIR'):raise unittest.SkipTest('Approved local model not supplied')
        class Host(http.server.SimpleHTTPRequestHandler):
            def log_message(self,*args):pass
        cls.host=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Host,directory=os.environ['FTC_TEST_MODEL_DIR']))
        cls.thread=threading.Thread(target=cls.host.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):cls.host.shutdown();cls.host.server_close();cls.thread.join()
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.home=Path(self.temp.name).resolve();self.root=self.home/'.find-that-chat'
        self.env=dict(os.environ,HOME=str(self.home),CODEX_HOME=str(self.home/'.codex'),FIND_THAT_CHAT_MODEL_URL=f'http://127.0.0.1:{self.host.server_port}/')
        self.stack=contextlib.ExitStack();self.stack.enter_context(patch.object(_scan,'ROOT',self.root))
        self.assertEqual(self.cli('download-model','--yes').returncode,0)
        self.assertFalse((self.root/'scan.json').exists(),'download implicitly started a job')
    def tearDown(self):
        _scan.stop()
        for _ in range(100):
            if _scan.status().get('state') not in _scan.ACTIVE:break
            time.sleep(.05)
        self.stack.close();self.temp.cleanup()
    def cli(self,*args):return subprocess.run([sys.executable,'-m','find_that_chat.main',*args],env=self.env,capture_output=True,text=True,timeout=30)
    def wait(self,states,seconds=20):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            value=_scan.status()
            if value.get('state') in states:return value
            time.sleep(.05)
        self.fail(value)
    def dense(self):
        for i in range(24):invented(self.home,n=i+1,text='browser session '+('regular invented visible prose about a session refresh. '*1500)+str(i))
        self.assertEqual(self.cli('browser','--by','words').returncode,0)
    def test_background_start_one_only_search_stop_resume_finish(self):
        self.dense();before={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.home/'.claude').rglob('*.jsonl')}
        self.assertEqual(self.cli('scan','--background').returncode,0)
        first=self.wait({'running'});self.assertEqual(self.cli('scan','--background').returncode,0)
        self.assertEqual(_scan.status()['pid'],first['pid'])
        start=time.monotonic();answer=self.cli('browser','--by','words','--json')
        self.assertEqual(answer.returncode,0,answer.stderr);self.assertTrue(json.loads(answer.stdout)['results']);self.assertLess(time.monotonic()-start,1.5)
        self.assertEqual(self.cli('scan','--status').returncode,0);self.assertEqual(self.cli('scan','--stop').returncode,0)
        stopped=self.wait({'stopped'});self.assertEqual(stopped['job'],first['job'])
        self.assertEqual(self.cli('scan','--background').returncode,0)
        final=self.wait({'finished'},seconds=90);self.assertNotEqual(final['job'],first['job'])
        for p,h in before.items():self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),h)
        for path in (self.root/'scan.json',self.root/'scan.log'):self.assertEqual(path.stat().st_mode&0o777,0o600)
        log=(self.root/'scan.log').read_text();self.assertNotIn('browser',log);self.assertNotIn('regular invented',log)
        self.assertEqual(json.loads(log)['state'],'finished')
    def test_crash_is_detected_and_resumes_without_losing_vectors(self):
        self.dense();self.cli('scan','--background');value=self.wait({'running'})
        for _ in range(100):
            value=_scan.status()
            if value.get('pieces_done',0)>0:break
            time.sleep(.05)
        os.kill(value['pid'],signal.SIGKILL)
        self.wait({'crashed'},seconds=8)
        self.assertEqual(self.cli('browser','--by','words').returncode,0)
        self.cli('scan','--background');self.wait({'finished'},seconds=90)
    def test_foreground_finishes_and_no_process_remains(self):
        invented(self.home);r=self.cli('scan')
        self.assertEqual(r.returncode,0,r.stderr);self.assertIn('finished',r.stderr)
        final=_scan.status();self.assertEqual(final['state'],'finished')
        for _ in range(30):
            if _scan._process(final['pid']) is None:break
            time.sleep(.03)
        self.assertIsNone(_scan._process(final['pid']))

    def test_app_searches_during_job_and_refreshes_meaning_after_new_chats(self):
        for i in range(2):invented(self.home,n=i+1,text='browser '+('ordinary session repair discussion. '*600)+str(i))
        self.cli('browser','--by','words');self.cli('scan','--background');self.wait({'running'})
        page=subprocess.Popen([sys.executable,'-m','find_that_chat.main','--no-browser','--port','0'],env=self.env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            url=json.loads(page.stdout.readline())['local_url'].rstrip('/')
            def post(path,data):
                request=urllib.request.Request(url+path,json.dumps(data).encode(),headers=session_headers(url))
                with urllib.request.urlopen(request) as response:return json.load(response)
            def web(query,by):return post('/api/search',{'query':query,'by':by})
            def ready(job):
                for _ in range(300):
                    with urllib.request.urlopen(url+'/api/status') as response:value=json.load(response)
                    if value.get('meaning_available') and value.get('model_state')=='ready' and value.get('scan',{}).get('job')==job:return value
                    time.sleep(.03)
                self.fail(value)
            for _ in range(100):
                with urllib.request.urlopen(url+'/api/status') as response:value=json.load(response)
                if value.get('searchable'):break
                time.sleep(.02)
            self.assertTrue(web('browser','words')['chats'])
            finished=self.wait({'finished'});ready(finished['job'])
            for query in ('browser','newest unicorn'):
                if query!='browser':
                    invented(self.home,n=3,text='newest unicorn browser '+('different renewal path discussion. '*2400))
                    self.cli('scan','--background');self.wait({'running'})
                    self.assertTrue(post('/api/model/cancel',{})['accepted']);self.wait({'stopped'})
                    with urllib.request.urlopen(url+'/api/status') as response:paused=json.load(response)
                    self.assertTrue(paused['meaning_available']);self.assertEqual(paused['model_state'],'paused')
                    self.assertTrue(post('/api/model/scan',{})['accepted'])
                    finished=self.wait({'finished'});ready(finished['job'])
                expected=json.loads(self.cli(query,'--by','meaning','--json').stdout)['results']
                self.assertEqual([r['display_chat'] for r in web(query,'meaning')['chats']],[r['chat_id'] for r in expected])
        finally:
            page.send_signal(signal.SIGINT);out,err=page.communicate(timeout=15)
            self.assertEqual(page.returncode,0,err);self.assertNotIn('Traceback',err)

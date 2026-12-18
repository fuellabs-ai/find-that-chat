"""200 invented chats, 17 MB of visible text; actual-model auto progression."""
import argparse
import functools
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading

parser=argparse.ArgumentParser();parser.add_argument('--model-dir',required=True);args=parser.parse_args()
repo=Path(__file__).resolve().parents[1]
assert shutil.disk_usage(repo).free>800_000_000
class Host(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args):pass
host=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Host,directory=args.model_dir))
thread=threading.Thread(target=host.serve_forever,daemon=True);thread.start()
child=r'''
import hashlib,json,time,os,sys,subprocess,signal,urllib.request
from pathlib import Path
from find_that_chat import api,core,download_model,search,refresh
from find_that_chat._readiness import state
home=Path.home();paths=sorted((home/'.claude').rglob('*.jsonl'))
before=[hashlib.sha256(path.read_bytes()).hexdigest() for path in paths]
download_model();refresh(by='words')
# Reproduce a first meaning scan with one of 200 complete chats.
core.index(api._get_encoder(),[('claude',paths[-1])],core.ROOT)
initial=search('browser',limit=300,refresh=False)
assert initial.mode=='words' and len(initial)==200
assert '0% ready' in initial.note
page=subprocess.Popen([sys.executable,'-m','find_that_chat.main','--serve-only','--no-browser','--port','0'],
                      env=os.environ.copy(),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
try:
    url=json.loads(page.stdout.readline())['local_url'].rstrip('/')
    for _ in range(300):
        with urllib.request.urlopen(url+'/api/status') as response:status=json.load(response)
        if status['state']=='ready':break
        time.sleep(.02)
    else:raise AssertionError(status)
    request=urllib.request.Request(url+'/api/search',json.dumps({'query':'browser','filters':{}}).encode(),
                                   headers={'Origin':url,'Content-Type':'application/json','X-FTC-Token':json.load(urllib.request.urlopen(url+'/api/session'))['token']})
    with urllib.request.urlopen(request) as response:web=json.load(response)
    cli=subprocess.run([sys.executable,'-m','find_that_chat.main','search','browser','--json','--no-refresh'],
                       env=os.environ.copy(),capture_output=True,text=True,timeout=30)
    assert cli.returncode==0,cli.stderr
    terminal=json.loads(cli.stdout);assert terminal['mode']=='words'
    assert [r['chat_id'] for r in terminal['results']]==[r.chat_id for r in initial[:5]]
    assert [r['display_chat'] for r in web['chats']]==[r.chat_id for r in initial[:5]]
    assert 'Search by words. Search by meaning is ' in cli.stderr
finally:
    page.send_signal(signal.SIGINT);out,err=page.communicate(timeout=15)
    assert page.returncode==0,err
start=time.perf_counter();later=search('browser',limit=300);seconds=time.perf_counter()-start
info=state(core.ROOT,api._sources())
assert later.mode==info['mode']
assert later.mode!='meaning' or info['percent']>=95
if later.mode=='words':assert len(later)==200
assert info['covered']==1,'search unexpectedly started meaning work'
assert before==[hashlib.sha256(path.read_bytes()).hexdigest() for path in paths]
print(json.dumps(dict(chats=200,raw_bytes=sum(path.stat().st_size for path in paths),initial_mode=initial.mode,
                     initial_hits=len(initial),initial_note=initial.note,later_mode=later.mode,later_hits=len(later),
                     later_note=later.note,seconds=seconds,readiness=info,source_hashes_preserved=True,auto_three_way_parity=True)))
'''
try:
    with tempfile.TemporaryDirectory(dir=repo/'.validation') as directory:
        home=Path(directory).resolve();root=home/'.claude/projects/invented';root.mkdir(parents=True)
        paragraph='The browser session expires when the refresh credential is no longer valid. We discussed extending the renewal window and checking the cookie settings. '
        for number in range(200):
            chat=f'10000000-0000-4000-8000-{number+1:012d}'
            text=(f'Fictional browser case {number+1}. '+paragraph*600)[:85000]
            record={'type':'user','sessionId':chat,'timestamp':'2026-12-01T00:00:00Z','message':{'content':text}}
            (root/(chat+'.jsonl')).write_text(json.dumps(record)+'\n')
        env=dict(os.environ,HOME=str(home),CODEX_HOME=str(home/'.codex'),FIND_THAT_CHAT_MODEL_URL=f'http://127.0.0.1:{host.server_port}/')
        result=subprocess.run([sys.executable,'-c',child],env=env,cwd=repo,capture_output=True,text=True,timeout=150)
        assert result.returncode==0,result.stderr
        print(result.stdout.strip())
finally:host.shutdown();host.server_close();thread.join()

"""Real cold-command timings and upgrade checks; invented 200-chat/17 MB history.

Run --phase before before editing the installed implementation, with --baseline
pointing to the saved package. Run --phase after after the functional checks.
Both phases use one disposable fixture, removed after the second phase.
Use --phase fixes for the reviewed release's vector digest and five-run timings
including exact-word and auto searches during an active meaning scan.
"""
import argparse
import functools
import hashlib
import http.server
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import threading
import time

parser=argparse.ArgumentParser()
parser.add_argument('--phase',choices=('before','after','final','fixes'),required=True)
parser.add_argument('--model-dir',required=True)
parser.add_argument('--baseline',default='.validation/baseline')
args=parser.parse_args()
repo=Path(__file__).resolve().parents[1];validation=repo/'.validation';home=validation/'dense-home'
assert shutil.disk_usage(repo).free>1_000_000_000
class Host(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args):pass
host=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Host,directory=args.model_dir))
thread=threading.Thread(target=host.serve_forever,daemon=True);thread.start()
env=dict(os.environ,HOME=str(home),CODEX_HOME=str(home/'.codex'),
         FIND_THAT_CHAT_MODEL_URL=f'http://127.0.0.1:{host.server_port}/')
if args.phase=='before':env['PYTHONPATH']=str(Path(args.baseline).resolve())
else:env['PYTHONPATH']=str(repo)

def run(code,timeout=900):
    result=subprocess.run([sys.executable,'-c',code],env=env,cwd=validation,capture_output=True,text=True,timeout=timeout)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout)

def commands(by,arrivals=False):
    results=[]
    for number in range(5):
        query='browser';arrival=None
        if arrivals:
            query=f'zebraprinter{number}';chat=f'10000000-0000-4000-8000-{901+number:012d}'
            arrival=home/'.claude/projects/invented'/(chat+'.jsonl')
            arrival.write_text(json.dumps(dict(type='user',sessionId=chat,message={'content':query+' the zebra printer keeps printing blank labels'}))+'\n')
        code='''import json,resource,sys,time
from find_that_chat import search
from find_that_chat import main
sys.argv=['ftc','search',%r,'--by',%r,'--json']
main.cli()
peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print('PEAK',peak if sys.platform=='darwin' else peak*1024,file=sys.stderr)
'''%(query,by)
        start=time.perf_counter()
        try:result=subprocess.run([sys.executable,'-c',code],env=env,cwd=validation,capture_output=True,text=True,timeout=90)
        finally:
            if arrival:arrival.unlink()
        seconds=time.perf_counter()-start
        assert result.returncode==0,result.stderr
        data=json.loads(result.stdout)
        if arrivals:assert [r['chat_id'] for r in data['results']]==[chat],data
        results.append(dict(seconds=seconds,peak_rss_bytes=int(result.stderr.rsplit('PEAK ',1)[1].strip()),
                            mode=data['mode'],ids=[r['chat_id'] for r in data['results']]))
    return dict(runs=results,median_seconds=statistics.median(x['seconds'] for x in results),
                peak_rss_bytes=max(x['peak_rss_bytes'] for x in results))

snapshot='''
import hashlib,json,resource,sys,time
from find_that_chat import refresh,search,core
start=time.perf_counter();result=refresh(by='meaning');seconds=time.perf_counter()-start
db=core.connect(core.ROOT,readonly=True);h=hashlib.sha256()
for row in db.execute('SELECT hash,vector FROM pieces ORDER BY hash'):
 h.update(row['hash'].encode());h.update(row['vector'] or b'')
db.close();peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print(json.dumps(dict(seconds=seconds,index_bytes=core.disk_size(core.ROOT),vector_sha256=h.hexdigest(),
 peak_rss_bytes=peak if sys.platform=='darwin' else peak*1024,
 words=[r.chat_id for r in search('browser',by='words',refresh=False)],
 meaning=[r.chat_id for r in search('browser',by='meaning',refresh=False)])))
'''
try:
    if args.phase in ('before','final','fixes'):
        root=home/'.claude/projects/invented';root.mkdir(parents=True)
        project=home/'web-app';project.mkdir()
        paragraph='The browser session expires when the refresh credential is no longer valid. We discussed extending the renewal window and checking the cookie settings. '
        for i in range(200):
            chat=f'10000000-0000-4000-8000-{i+1:012d}'
            text=(f'Fictional browser case {i+1}. '+paragraph*600)[:85000]
            (root/(chat+'.jsonl')).write_text(json.dumps(dict(type='user',sessionId=chat,cwd=str(project),timestamp='2026-12-01T00:00:00Z',message={'content':text}))+'\n')
        initial=run('from find_that_chat import download_model,refresh;import json,time;download_model();s=time.perf_counter();r=refresh(by="words");print(json.dumps(dict(seconds=time.perf_counter()-s,result=r)))')
        during={}
        if args.phase=='fixes':
            during['scan_started']=run('''import json,time
from find_that_chat import _scan
_scan.start()
for _ in range(600):
 value=_scan.status()
 if value.get('pieces_done',0)>0:break
 time.sleep(.05)
else:raise AssertionError(value)
print(json.dumps(value))''')
        auto=commands('auto')
        if args.phase=='fixes':
            during['words_during_scan']=commands('words',arrivals=True)
            during['scan_stopped']=run('''import json,time
from find_that_chat import _scan
assert _scan.status()['state'] in _scan.ACTIVE
_scan.stop()
for _ in range(600):
 value=_scan.status()
 if value['state'] not in _scan.ACTIVE:break
 time.sleep(.05)
else:raise AssertionError(value)
print(json.dumps(value))''')
        measured={'initial_words':initial,'auto_incomplete':auto,**during,'full_index':run(snapshot),'words':commands('words'),'meaning':commands('meaning')}
        if args.phase=='fixes':
            assert measured['full_index']['vector_sha256']=='937f98bd933f307d7b4ddbc61f2897dad405bc9d55d96bc7263c1cd7a4345e6a'
            for by in ('words','meaning'):
                assert all(x['ids']==measured['full_index'][by] for x in measured[by]['runs'])
            for mode in ('auto_incomplete','words','words_during_scan','meaning'):
                assert all(x['seconds']<(4 if mode=='meaning' else 1.5) for x in measured[mode]['runs'])
            assert all(x['mode']=='words' for x in auto['runs'])
            assert measured['full_index']['peak_rss_bytes']<1_200_000_000
            measured['same_vectors_as_reviewed_v030']=True
        if args.phase=='final':
            before=json.loads((validation/'performance-before.json').read_text())
            assert measured['full_index']['vector_sha256']==before['full_index']['vector_sha256']
            for by in ('words','meaning'):
                assert all(x['ids']==before['full_index'][by] for x in measured[by]['runs'])
            assert measured['full_index']['peak_rss_bytes']<1_200_000_000
            measured['same_vectors_and_ranking_as_v020']=True
    else:
        before=json.loads((validation/'performance-before.json').read_text())
        # An actual index produced by the saved v0.2 implementation is reused.
        # refresh must find no pending passages, so forbid inference during it.
        upgrade=run('''from unittest.mock import patch
from find_that_chat import refresh,core
import json
with patch.object(core.Encoder,'iter_encode',side_effect=AssertionError('Existing vectors rebuilt')):
 r=refresh(by='meaning')
print(json.dumps(r))''')
        measured={'upgrade':upgrade,'full_index':run(snapshot),'words':commands('words'),'meaning':commands('meaning')}
        assert before['full_index']['vector_sha256']==measured['full_index']['vector_sha256']
        for by in ('words','meaning'):
            assert all(x['ids']==before['full_index'][by] for x in measured[by]['runs'])
        measured['upgrade_same_vectors_and_ranking']=True
        # A separate fresh index of the same invented source history measures
        # full-index RSS too; the upgrade measurement above remains independent.
        (home/'.find-that-chat').rename(home/'.v020-index')
        run('import json;from find_that_chat import refresh;print(json.dumps(refresh(by="words")))')
        measured['auto_incomplete']=commands('auto')
        measured['fresh_index']=run(snapshot)
        measured['fresh_hits']=run('import json;from find_that_chat import search;print(json.dumps({by:len(search("browser",by=by,limit=300,refresh=False)) for by in ("words","meaning")}))')
        assert measured['fresh_hits']=={'words':200,'meaning':200}
        assert measured['fresh_index']['peak_rss_bytes']<1_200_000_000
    paths=sorted((home/'.claude').rglob('*.jsonl'))
    h=hashlib.sha256()
    for path in paths:h.update(path.read_bytes())
    measured.update(raw_bytes=sum(p.stat().st_size for p in paths),chats=len(paths),source_sha256=h.hexdigest())
    (validation/f'performance-{args.phase}.json').write_text(json.dumps(measured,indent=2))
    if args.phase in ('after','final'):
        assert measured['source_sha256']==before['source_sha256']
        shutil.rmtree(home)
    if args.phase=='fixes':shutil.rmtree(home)
    print(json.dumps(measured),flush=True)
finally:
    host.shutdown();host.server_close();thread.join()
    if args.phase=='fixes' and home.exists():shutil.rmtree(home)

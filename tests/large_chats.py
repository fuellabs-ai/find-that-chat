"""Generated-size acceptance measurements; run with disposable HOME/CODEX_HOME.

python tests/large_chats.py --model-dir /approved/read-only/onnx
One generated dataset and one model cache exist at a time; all are removed.
"""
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
import time

parser=argparse.ArgumentParser();parser.add_argument('--model-dir',required=True);parser.add_argument('--cases');args=parser.parse_args()
repo=Path(__file__).resolve().parents[1]
class Host(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args):pass
host=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Host,directory=args.model_dir))
thread=threading.Thread(target=host.serve_forever,daemon=True);thread.start()
child=r'''
import hashlib,json,resource,sys,time,os,threading
from pathlib import Path
from find_that_chat import search,refresh,download_model,embed
from find_that_chat import core
home=Path.home();paths=sorted((home/'.claude').rglob('*.jsonl'))
def hashes():
    result=[]
    for path in paths:
        h=hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
        result.append(h.hexdigest())
    return result
before=hashes();download_model();kind=os.environ['FTC_LARGE_KIND']
legacy_vectors={};legacy_bytes=None
if kind=='upgrade':
    sys.path.insert(0,str(Path.cwd()/'tests'))
    from legacy_fixture import build
    build(core.Encoder(),list(core.discover()),core.ROOT)
    from find_that_chat.download import MANIFEST
    core.atomic(core.ROOT/'embedding-model.json',{'model_sha256':MANIFEST['files'][0]['sha256'],'tokenizer_sha256':MANIFEST['files'][1]['sha256']})
    (core.ROOT/'include-older').touch(mode=0o600)
    db=core.connect(core.ROOT,readonly=True)
    legacy_vectors={r['hash']:r['vector'] for r in db.execute('SELECT hash,vector FROM pieces')};db.close()
    legacy_bytes=core.disk_size(core.ROOT)
if kind in ('capacity','upgrade'):core.LIMIT=2_000_000
peak_disk=[0];stop=threading.Event()
def monitor():
    while not stop.wait(.001):
        try:peak_disk[0]=max(peak_disk[0],core.disk_size(core.ROOT))
        except FileNotFoundError:pass
sampler=threading.Thread(target=monitor,daemon=True);sampler.start()
start=time.perf_counter();partial=search('browser',by='words',limit=100)
first=time.perf_counter()-start
start=time.perf_counter();words=refresh(by='words');word_time=first+time.perf_counter()-start
start=time.perf_counter();meaning_partial=search('browser',by='meaning',limit=100)
meaning_first=time.perf_counter()-start
start=time.perf_counter();meaning=refresh(by='meaning');mean_time=meaning_first+time.perf_counter()-start
word_results=search('browser',by='words',limit=100,refresh=False)
meaning_results=search('browser',by='meaning',limit=100,refresh=False)
if kind in ('capacity','upgrade'):
    assert meaning_results and len(meaning_results)<len(paths),(len(meaning_results),words,meaning)
    assert core.disk_size(core.ROOT)<=core.LIMIT
else:
    assert len(word_results)==len(paths)
    assert len(meaning_results)==len(paths)
if kind=='upgrade':
    db=core.connect(core.ROOT,readonly=True)
    kept={r['hash']:r['vector'] for r in db.execute('SELECT hash,vector FROM pieces')};db.close()
    assert kept and all(legacy_vectors[k]==v for k,v in kept.items() if k in legacy_vectors)
    assert (core.ROOT/'include-older').exists()
assert hashes()==before
embed(['warmup']);start=time.perf_counter()
for _ in range(20):embed(['browser session'])
embed_ms=(time.perf_counter()-start)/20*1000
peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
if sys.platform!='darwin':peak*=1024
stop.set();sampler.join()
print(json.dumps(dict(case=kind,raw_bytes=sum(p.stat().st_size for p in paths),chats=len(paths),first_search_seconds=first,
                     first_search_note=partial.note,words_seconds=word_time,meaning_seconds=mean_time,
                     peak_rss_bytes=peak,index_bytes=core.disk_size(core.ROOT),words_index=words['index_bytes'],
                     meaning_index=meaning['index_bytes'],embed_ms=embed_ms,source_hashes_preserved=True,
                     first_meaning_seconds=meaning_first,first_meaning_note=meaning_partial.note,
                     peak_index_bytes=peak_disk[0],legacy_index_bytes=legacy_bytes,words_ready=len(word_results),meaning_ready=len(meaning_results),
                     words_note=words.get('note'),meaning_note=meaning.get('note'))))
'''
try:
    for total,count,kind in ((60_000_000,20,'60mb'),(2_000_000_000,20,'2gb'),(300_000_000,1,'300mb'),(400_000,24,'capacity'),(400_000,24,'upgrade')):
        if args.cases and kind not in args.cases.split(','):continue
        assert shutil.disk_usage(repo).free > total+600_000_000,'Not enough free disk for this generated fixture'
        with tempfile.TemporaryDirectory(dir=repo/'.validation') as directory:
            home=Path(directory).resolve();root=home/'.claude/projects/invented';root.mkdir(parents=True)
            # Successful tool outputs are intentionally ignored by the parser.
            tool=(json.dumps({'type':'user','message':{'content':[{'type':'tool_result','tool_use_id':'invented','content':'tool output '*10000}]}})+'\n').encode()
            started=time.perf_counter()
            for number in range(count):
                path=root/f'10000000-0000-4000-8000-{number+1:012d}.jsonl';target=total//count
                text=f'The browser session credential expires after sixty minutes. Topic {number+1}.'
                if kind in ('capacity','upgrade'):
                    import random
                    rng=random.Random(number);text+=' '+' '.join(f'{rng.getrandbits(40):010x}' for _ in range(1000))
                first=(json.dumps({'type':'user','sessionId':path.stem,'timestamp':'2026-12-01T00:00:00Z',
                                  'message':{'content':text}})+'\n').encode()
                with path.open('wb') as stream:
                    stream.write(first);left=target-len(first)
                    while left>=len(tool):stream.write(tool);left-=len(tool)
                    if left:stream.write(b' '*max(0,left-1)+b'\n')
            environment=dict(os.environ,HOME=str(home),CODEX_HOME=str(home/'.codex'),FTC_LARGE_KIND=kind,FIND_THAT_CHAT_MODEL_URL=f'http://127.0.0.1:{host.server_port}/')
            result=subprocess.run([sys.executable,'-c',child],env=environment,cwd=repo,capture_output=True,text=True,timeout=240)
            assert result.returncode==0,result.stderr
            print(result.stdout.strip(),flush=True)
finally:host.shutdown();host.server_close();thread.join()

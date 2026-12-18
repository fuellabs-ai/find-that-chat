"""Fictional-fixture timing; downloads only from a supplied loopback model host.

Run with temporary HOME/CODEX_HOME and FIND_THAT_CHAT_MODEL_URL already set.
"""
import json
import os
from pathlib import Path
import time

home=Path(os.environ['HOME'])
assert os.environ['CODEX_HOME'].startswith(str(home))
root=home/'.claude/projects/invented';root.mkdir(parents=True,exist_ok=True)
source=root/'10000000-0000-4000-8000-000000000001.jsonl'
source.write_text(json.dumps({'type':'user','sessionId':source.stem,'timestamp':'2026-12-01T00:00:00Z',
                              'message':{'content':'The refresh credential expires after sixty minutes, invalidating the browser session.'}})+'\n')
before=source.read_bytes()
start=time.perf_counter()
from find_that_chat import search, download_model, refresh
result={'import_seconds':time.perf_counter()-start}
start=time.perf_counter(); search('browser',by='words')
result['words_seconds']=time.perf_counter()-start
download_model()
question='Why do users keep getting logged out?'
start=time.perf_counter();refresh(by='meaning')
result['full_scan_seconds']=time.perf_counter()-start
start=time.perf_counter();assert search(question,by='meaning')
result['first_meaning_seconds']=time.perf_counter()-start
start=time.perf_counter();assert search(question,by='meaning')
result['later_meaning_seconds']=time.perf_counter()-start
assert source.read_bytes()==before
print(json.dumps(result))

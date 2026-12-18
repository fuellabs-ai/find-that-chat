"""Run the actual app with invented conversations, and capture the release screens."""
import hashlib,json,os,subprocess,sys,tempfile,time,signal,urllib.request,functools,http.server,threading
from pathlib import Path
repo=Path(__file__).resolve().parents[1]
website=repo/'website'
if not website.is_dir():website=repo.parents[2]/'site/tools/find-that-chat'
corpus=json.loads((website/'sample.json').read_text())
shots=Path(os.environ.get('FTC_SCREENSHOT_DIR',str(repo/'.validation/screens')));shots.mkdir(parents=True,exist_ok=True)
processes=[]
with tempfile.TemporaryDirectory(dir=repo/'.validation') as folder:
 base=Path(folder).resolve();home=base/'home';home.mkdir();empty=base/'empty';empty.mkdir();tools=base/'bin';tools.mkdir()
 for app in ('claude','codex'):
  path=tools/app;path.write_text('#!/bin/sh\ntouch "'+str(base/(app+'.executed'))+'"\nexit 1\n');path.chmod(0o700)
 sources=[];names=[]
 for i,row in enumerate(corpus['chats']):
  chat=f'10000000-0000-4000-8000-{i+1:012d}';app=row['app'];project=home/'Projects'/row['project_label'];project.mkdir(parents=True,exist_ok=True)
  root=home/('.claude/projects/invented' if app=='claude' else '.codex/sessions');root.mkdir(parents=True,exist_ok=True)
  records=[]
  if app=='claude':records.append(dict(type='custom-title',customTitle=row['title'],sessionId=chat,cwd=str(project)))
  else:records.append(dict(type='session_meta',payload=dict(id=chat,cwd=str(project),title=row['title'])));names.append(dict(id=chat,thread_name=row['title']))
  for turn,m in enumerate(row['messages']):
   stamp=f'2026-12-14T10:{turn%60:02d}:00Z'
   role='user' if m['role']=='user' else 'assistant'
   if app=='claude':records.append(dict(type=role,sessionId=chat,cwd=str(project),timestamp=stamp,message={'content':m['text']}))
   else:records.append(dict(type='event_msg',timestamp=stamp,payload={'type':'user_message' if role=='user' else 'agent_message','message':m['text']}))
  path=root/(chat+'.jsonl');path.write_text('\n'.join(json.dumps(r) for r in records)+'\n');sources.append(path)
 index=home/'.codex/session_index.jsonl';index.parent.mkdir(exist_ok=True);index.write_text('\n'.join(json.dumps(r) for r in names)+'\n')
 # Injection and long-conversation fixtures are deliberately ordinary chat records.
 root=home/'.claude/projects/invented';root.mkdir(parents=True,exist_ok=True)
 payload='<img src=x onerror="window.pwned=1"><script>window.pwned=2</script>'
 for number,title,messages in ((90,payload,[{'role':'user','text':'injectionneedle \n~~~~\n'+payload+'\n```html\n'+payload+'\n```'}]),(91,'A long original exchange',[{'role':'user' if i%2==0 else 'assistant','text':('paginationneedle ' if i==144 else '')+f'Invented message {i}: ordinary browser session discussion.'} for i in range(240)]),(92,'A long original message',[{'role':'user','text':'longmessageneedle 🌲 '+('ordinary visible words about the browser. '*1800)}])):
  chat=f'10000000-0000-4000-8000-{number:012d}';project=home/'Projects'/('<img onerror=window.pwned=1>' if number==90 else 'studio/web-app' if number==91 else 'web-app')
  if number!=90:project.mkdir(parents=True,exist_ok=True)
  records=[dict(type='custom-title',customTitle=title,sessionId=chat,cwd=str(project))]
  records += [dict(type=m['role'],sessionId=chat,cwd=str(project),timestamp='2026-12-14T11:00:00Z',message={'content':m['text']}) for m in messages]
  path=root/(chat+'.jsonl');path.write_text('\n'.join(json.dumps(r) for r in records)+'\n');sources.append(path)
  os.utime(path,(time.time()-3*86400,)*2)
 hashes={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}
 try:
  urls=[];scanhome=base/'scan-home';scanhome.mkdir();modelhost=None
  if os.environ.get('FTC_TEST_MODEL_DIR'):
   class Host(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args):pass
   modelhost=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Host,directory=os.environ['FTC_TEST_MODEL_DIR']))
   threading.Thread(target=modelhost.serve_forever,daemon=True).start()
   scanenv=dict(os.environ,HOME=str(scanhome),CODEX_HOME=str(scanhome/'.codex'),FIND_THAT_CHAT_MODEL_URL=f'http://127.0.0.1:{modelhost.server_port}/')
   root=scanhome/'.claude/projects/invented';root.mkdir(parents=True)
   for n in range(24):
    path=root/f'10000000-0000-4000-8000-{n+1:012d}.jsonl';path.write_text(json.dumps(dict(type='user',sessionId=path.stem,message={'content':f'Invented browser case {n}. '+('The browser session credential needs a longer renewal window. '*1800)}))+'\n');sources.append(path);hashes[path]=hashlib.sha256(path.read_bytes()).hexdigest()
   download=subprocess.run([sys.executable,'-m','find_that_chat.main','download-model','--yes'],env=scanenv,capture_output=True,text=True,timeout=60);assert download.returncode==0,download.stderr
  for chosen in ((home,empty,scanhome) if modelhost else (home,empty)):
   env=dict(os.environ,HOME=str(chosen),CODEX_HOME=str(chosen/'.codex'),PATH=str(tools)+':'+os.environ['PATH'])
   p=subprocess.Popen([sys.executable,'-m','find_that_chat.main','--no-browser','--port','0'],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True);processes.append(p)
   url=json.loads(p.stdout.readline())['local_url'].rstrip('/');urls.append(url)
   for _ in range(300):
    with urllib.request.urlopen(url+'/api/status') as response:state=json.load(response)
    if state['state']=='ready':break
    time.sleep(.02)
   else:raise AssertionError(state)
  result=subprocess.run(['node','tests/browser_v030.cjs'],env=dict(os.environ,FTC_APP_URL=urls[0],FTC_EMPTY_URL=urls[1],FTC_SCAN_URL=urls[2] if modelhost else '',FTC_SCREENSHOT_DIR=str(shots)),capture_output=True,text=True,timeout=180)
  print(result.stdout,flush=True);assert result.returncode==0,result.stderr
  assert all(hashlib.sha256(p.read_bytes()).hexdigest()==h for p,h in hashes.items())
  assert not list(base.glob('*.executed')),'A resume command was executed'
  print('PASS original chat hashes and resume-only stubs untouched',flush=True)
 finally:
  if modelhost:
   subprocess.run([sys.executable,'-m','find_that_chat.main','scan','--stop'],env=scanenv,capture_output=True,timeout=15)
   for _ in range(100):
    status=subprocess.run([sys.executable,'-m','find_that_chat.main','scan','--status'],env=scanenv,capture_output=True,text=True)
    if not any(x in status.stdout for x in ('"running"','"starting"','"stopping"')):break
    time.sleep(.05)
   modelhost.shutdown();modelhost.server_close()
  for p in processes:
   p.send_signal(signal.SIGINT);out,err=p.communicate(timeout=15);assert p.returncode==0,err;assert 'Traceback' not in err,err

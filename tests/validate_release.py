"""Clean local-build installs, every README command, archive audit; invented chats only."""
import argparse,functools,hashlib,http.server,json,os,re,shutil,signal,subprocess,tarfile,tempfile,threading,time,urllib.request,zipfile
from pathlib import Path
parser=argparse.ArgumentParser();parser.add_argument('--uv',required=True);parser.add_argument('--model-dir',required=True);parser.add_argument('--wheelhouse',type=Path,help='Optional local dependency wheels for offline clean installs');args=parser.parse_args()
repo=Path(__file__).resolve().parents[1];uv=str(Path(args.uv).resolve());dist=repo/'.validation/dist'
wheel=next(dist.glob('*.whl'));sdist=next(dist.glob('*.tar.gz'))
for archive in (wheel,sdist):
 if archive.suffix=='.whl':
  with zipfile.ZipFile(archive) as source:entries={name:source.read(name) for name in source.namelist() if not name.endswith('/')}
 else:
  with tarfile.open(archive) as source:entries={m.name:source.extractfile(m).read() for m in source.getmembers() if m.isfile()}
 for name,data in entries.items():
  assert not any(part in name.split('/') for part in ('.validation','__pycache__','.venv','.cache','.claude','.codex','build','.impeccable')),(archive,name)
  assert not name.endswith(('.onnx','.pyc','.onnx.data','tokenizer.json')),(archive,name)
  assert re.search(rb'/(?:Users|private/var/folders)/[^/\s]+/',data) is None,(archive,name)
  if name.startswith('find_that_chat/') or '/find_that_chat/' in name:
   relative='find_that_chat/'+name.split('find_that_chat/',1)[1]
   assert data==(repo/relative).read_bytes(),('Archive/source drift',archive,name)
 for name in ('py.typed','workspace.js','workspace.css','_scan.py'):assert any(p.endswith('/'+name) for p in entries),(archive,name)
 print('ARCHIVE PASS',archive.name,len(entries),hashlib.sha256(archive.read_bytes()).hexdigest(),flush=True)
class Host(http.server.SimpleHTTPRequestHandler):
 def log_message(self,*args):pass
host=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Host,directory=args.model_dir));thread=threading.Thread(target=host.serve_forever,daemon=True);thread.start()
try:
 with tempfile.TemporaryDirectory(dir=repo/'.validation') as directory:
  base=Path(directory).resolve();home=base/'home';home.mkdir();work=base/'work';work.mkdir();toolbin=base/'bin';toolbin.mkdir();stubs=base/'stubs';stubs.mkdir()
  for app in ('claude','codex'):
   stub=stubs/app;stub.write_text('#!/bin/sh\ntouch "'+str(base/(app+'.executed'))+'"\n');stub.chmod(0o700)
  opened=base/'browser.log';browser=stubs/'browser';browser.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "'+str(opened)+'"\n');browser.chmod(0o700)
  env=dict(os.environ,HOME=str(home),CODEX_HOME=str(home/'.codex'),FIND_THAT_CHAT_MODEL_URL=f'http://127.0.0.1:{host.server_port}/',UV_CACHE_DIR=str(repo/'.validation/uv-cache') if args.wheelhouse else str(base/'uv-cache'),UV_PYTHON_INSTALL_DIR=str(repo/'.validation/pythons'),UV_TOOL_DIR=str(base/'tools'),UV_TOOL_BIN_DIR=str(toolbin),BROWSER=str(browser)+' %s',PIP_DISABLE_PIP_VERSION_CHECK='1')
  if args.wheelhouse:
   wheels=str(args.wheelhouse.resolve());assert Path(wheels).is_dir(),wheels
   env.update(UV_OFFLINE='1',UV_NO_INDEX='1',UV_FIND_LINKS=wheels,PIP_NO_INDEX='1',PIP_FIND_LINKS=wheels)
  env.pop('PYTHONPATH',None)
  original_path=os.environ['PATH']
  def run(command,**kwargs):
   r=subprocess.run(command,env=env,cwd=work,capture_output=True,text=True,timeout=240,**kwargs);assert r.returncode==0,(command,r.stdout[-2500:],r.stderr[-3500:]);return r
  def setup(version):
   assert shutil.disk_usage(base).free>1_000_000_000
   run([uv,'venv','--python',version,str(base/'env')]);env['PATH']=str(toolbin)+':'+str(base/'env/bin')+':'+str(stubs)+':'+str(Path(uv).parent)+':'+original_path
   run([str(base/'env/bin/python'),'-m','ensurepip','--default-pip'])
  def status():
   r=run([str(base/'env/bin/python'),'-c','from find_that_chat._scan import status;import json;print(json.dumps(status()))']);return json.loads(r.stdout)
  def stop_wait():
   if not (home/'.find-that-chat/scan.json').exists():return
   for _ in range(100):
    value=json.loads((home/'.find-that-chat/scan.json').read_text())
    if value['state'] not in ('starting','running','waiting','stopping'):return
    time.sleep(.1)
   raise AssertionError(value)
  def visit(command):
   page=subprocess.Popen(command,env=env,cwd=work,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
   try:
    url=json.loads(page.stdout.readline())['local_url'].rstrip('/')
    with urllib.request.urlopen(url) as response:assert response.status==200
    for _ in range(200):
     with urllib.request.urlopen(url+'/api/status') as response:value=json.load(response)
     if value['state']=='ready':break
     time.sleep(.03)
    with urllib.request.urlopen(url+'/api/session') as response:token=json.load(response)['token']
    def post(path,data):
     request=urllib.request.Request(url+path,json.dumps(data).encode(),headers={'Origin':url,'Content-Type':'application/json','X-FTC-Token':token})
     with urllib.request.urlopen(request) as response:return json.load(response)
    rows=post('/api/search',{'query':'session','by':'words'})['chats'];assert rows
    assert post('/api/conversation',rows[0])['messages']
    assert 'resume' in post('/api/resume',rows[0])['command']
    print('VISITOR PASS install → open → find → read → copyable continue',flush=True)
   finally:
    page.send_signal(signal.SIGINT);out,err=page.communicate(timeout=15);assert page.returncode==0,err;assert 'Traceback' not in err
  sources=[]
  for n,app in enumerate(('claude','codex')):
   root=home/('.claude/projects/invented' if app=='claude' else '.codex/sessions');root.mkdir(parents=True)
   chat=f'10000000-0000-4000-8000-{n+1:012d}';source=root/(chat+'.jsonl')
   records=[dict(type='user',sessionId=chat,timestamp='2026-12-14T00:00:00Z',message={'content':'The browser session expires after sixty minutes.'})] if app=='claude' else [dict(type='session_meta',payload={'id':chat,'timestamp':'2026-12-14T00:00:00Z'}),dict(type='event_msg',payload={'type':'user_message','message':'The browser session needs recovery.'})]
   source.write_text('\n'.join(json.dumps(r) for r in records)+'\n');sources.append(source)
  before={p:hashlib.sha256(p.read_bytes()).hexdigest() for p in sources};setup('3.12')
  git_url='git+https://github.com/fuellabs-ai/find-that-chat@v0.3.0'
  for block in re.findall(r'```sh\n([\s\S]*?)```',(repo/'README.md').read_text()):
   command=block.replace(git_url,wheel.as_uri()).strip()
   if command=='ftc':
    visit(['ftc']);assert opened.exists(),'default app did not open browser'
   else:
    r=run(['/bin/sh','-c',command],input='y\ny\n')
    if command=='ftc download-model':
     notice='The first scan for search by meaning can take an hour or more if you have a lot of chats. Exact-word search works while it runs, and you can stop and continue later.'
     assert notice in r.stderr;assert not (home/'.find-that-chat/scan.json').exists()
     assert notice in run(['ftc','download-model','--yes']).stderr
    if 'ftc scan --stop' in command:stop_wait()
   print('README PASS',block.splitlines()[0],flush=True)
   if 'from find_that_chat import search' in block:
    with tempfile.TemporaryDirectory(dir=base) as fresh:
     benchmark_env=dict(env,HOME=fresh,CODEX_HOME=str(Path(fresh)/'.codex'))
     measured=subprocess.run([str(base/'env/bin/python'),str(repo/'tests/benchmark.py')],env=benchmark_env,cwd=work,capture_output=True,text=True,timeout=120)
     assert measured.returncode==0,measured.stderr
     print('BENCHMARK PASS',measured.stdout.strip(),flush=True)
  assert not (base/'env/bin/ftc').exists();assert not (toolbin/'ftc').exists()
  shutil.rmtree(base/'env');env['PATH']=str(stubs)+':'+str(Path(uv).parent)+':'+original_path
  # Both installation methods and aliases at the minimum requested versions.
  for version in ('3.10','3.14'):
   setup(version)
   run([str(base/'env/bin/python'),'-m','pip','install',str(wheel)])
   for alias in ('ftc','find-that-chat'):
    assert '@' not in run([str(base/'env/bin'/alias),'--version']).stdout
    r=run([str(base/'env/bin'/alias),'session','--by','words','--json']);assert json.loads(r.stdout)['results']
   visit([str(base/'env/bin/ftc'),'--no-browser','--port','0'])
   print('PIP CLEAN PASS',version,flush=True)
   shutil.rmtree(base/'env');env['PATH']=str(toolbin)+':'+str(stubs)+':'+str(Path(uv).parent)+':'+original_path
   run([uv,'tool','install','--python',version,str(wheel)])
   for alias in ('ftc','find-that-chat'):assert json.loads(run([str(toolbin/alias),'session','--by','words','--json']).stdout)['results']
   visit([str(toolbin/'ftc'),'--no-browser','--port','0'])
   run([uv,'tool','uninstall','find-that-chat']);print('UV TOOL CLEAN PASS',version,flush=True)
  setup('3.12');run([uv,'pip','install','--python',str(base/'env/bin/python'),str(sdist)])
  assert json.loads(run([str(base/'env/bin/ftc'),'session','--by','words','--json']).stdout)['results'];visit([str(base/'env/bin/ftc'),'--no-browser','--port','0']);print('SDIST PASS install and search',flush=True)
  for alias in ('ftc','find-that-chat'):
   assert '0.3.0' in run([str(base/'env/bin'/alias),'--version']).stdout
  page=subprocess.Popen([str(base/'env/bin/ftc'),'--test','--no-browser','--port','0'],env=env,cwd=work,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
  try:
   url=json.loads(page.stdout.readline())['local_url'];assert url.endswith('/test')
   with urllib.request.urlopen(url) as response:assert response.status==200
  finally:page.send_signal(signal.SIGINT);out,err=page.communicate(timeout=15);assert page.returncode==0,err
  shutil.rmtree(base/'env');env['PATH']=str(stubs)+':'+str(Path(uv).parent)+':'+original_path
  assert json.loads(run([uv,'tool','run','--from',str(wheel),'ftc','search','session','--by','words','--json']).stdout)['results'];print('LEGACY UVX PASS',flush=True)
  for path,sha in before.items():assert hashlib.sha256(path.read_bytes()).hexdigest()==sha
  assert not list(base.glob('*.executed')),'resume command executed'
  print('README PASS every shell block and full Python example; source hashes preserved; no resume command executed',flush=True)
finally:host.shutdown();host.server_close();thread.join()

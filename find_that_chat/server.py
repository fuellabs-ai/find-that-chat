import hashlib, http.server, json, os, re, secrets, shlex, subprocess, threading
from pathlib import Path
from urllib.parse import urlsplit
if __package__:
    from .core import ROOT, connect, delete_index, digest, mask, version, LIMIT, disk_size
else:
    from core import ROOT, connect, delete_index, digest, mask, version, LIMIT, disk_size
if __package__:
    from .search import Search
    from .presentation import Presentation, request_text, resume_command, resume_target, display_chat_id, display_project
else:
    from search import Search
    from presentation import Presentation, request_text, resume_command, resume_target, display_chat_id, display_project

def atomic(path,data):
    tmp=path.with_suffix('.tmp')
    with tmp.open('w') as f:
        json.dump(data,f,ensure_ascii=False);f.flush();os.fsync(f.fileno())
    tmp.chmod(0o600);tmp.replace(path)

def filehash(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def resume_support():
    # Never start a third-party CLI process: even --help may initialize telemetry.
    import shutil
    return {app:bool(shutil.which(app)) for app in ('claude','codex')}

class HumanTest:
    def __init__(self,search,root):self.search,self.root=search,root
    def read(self):
        p=self.root/'test-state.json'
        return json.loads(p.read_text()) if p.exists() else None
    def check(self,s):
        if s['version']!=version():raise ValueError('Code changed after lock. Human test is frozen; restore the locked code.')
    def public(self):
        s=self.read()
        if not s:return {'locked':False}
        self.check(s)
        i=len(s['answers'])
        if i==30:
            self.finish(s)
            return {'locked':True,'complete':True,'results':json.loads((self.root/'results.json').read_text())}
        if len(s['pools'])<=i:
            q=s['questions'][i]
            e,_=self.search.run(q,'embed'); b,_=self.search.run(q,'bm25')
            merged={}
            for r in e+b:
                if r['id'] not in merged:merged[r['id']]=dict(r,matches=[])
                if r['text'] not in [m['text'] for m in merged[r['id']]['matches']]: merged[r['id']]['matches'].append({'text':r['text'],'piece':r['piece'],'chat':r['chat'],'file':r.get('file')})
            pool=list(merged.values());secrets.SystemRandom().shuffle(pool)
            s['pools'].append({'embed':[r['id'] for r in e],'bm25':[r['id'] for r in b],'chats':pool})
            atomic(self.root/'test-state.json',s)
        return {'locked':True,'complete':False,'index':i,'question':s['questions'][i],'hash':s['hash'],'version':s['version'],'chats':s['pools'][i]['chats']}
    def lock(self,questions):
        if self.read():raise ValueError('Questions are already locked')
        if not isinstance(questions,list) or len(questions)!=30 or any(not isinstance(q,str) or not q.strip() or len(q)>2000 for q in questions):raise ValueError('Enter exactly 30 nonempty questions, at most 2000 characters each')
        if len(set(q.strip() for q in questions))!=30:raise ValueError('Use 30 distinct questions')
        v=version();corpus=filehash(self.root/'index.sqlite3')
        s={'questions':questions,'version':v,'corpus':corpus,'hash':digest(json.dumps({'questions':questions,'version':v,'corpus':corpus},sort_keys=True)),'answers':[],'pools':[]}
        # Commit the lock before either retrieval method sees a question.
        atomic(self.root/'test-state.json',s)
        return {'locked':True,'hash':s['hash']}
    def answer(self,index,correct,none):
        s=self.read()
        if not s:raise ValueError('Lock questions first')
        self.check(s)
        if index!=len(s['answers']) or index>=len(s['pools']):raise ValueError('Answer the current question')
        valid={r['id'] for r in s['pools'][index]['chats']}
        if not isinstance(correct,list) or any(c not in valid for c in correct) or (none and correct) or (not none and not correct):raise ValueError('Tick every correct chat, or none of these')
        s['answers'].append([] if none else list(set(correct)))
        atomic(self.root/'test-state.json',s)
        if len(s['answers'])==30:self.finish(s)
        return {'saved':True}
    def finish(self,s):
        result={'questions':30}
        for m in ('embed','bm25'):
            for k in (1,5): result[f'{m}_top{k}']=sum(bool(set(p[m][:k])&set(a)) for p,a in zip(s['pools'],s['answers']))
        result['pass']=int(result['embed_top5']>=23 and result['embed_top5']>result['bm25_top5'])
        atomic(self.root/'results.json',result)

def serve(search,port=8765,open_path='/test',browser=True,runtime=None):
    root=search.root if search else ROOT; runtime=runtime if runtime is not None else {'state':'ready','search':search,'mode':'embed','model_state':'ready','searchable':True}; human=HumanTest(search,root); lock=threading.Lock(); supports=resume_support(); presentation=Presentation(root)
    frozen=human.read()
    if frozen:
        human.check(frozen)
        if filehash(root/'index.sqlite3')!=frozen['corpus']:raise ValueError('Index changed after lock; restore the frozen index')
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def send(self,status,data,kind='application/json',demo=False):
            if kind=='application/json' and isinstance(data,dict):
                if 'chats' in data:data=dict(data,chats=Presentation(runtime.get('search',search).root).decorate(data['chats']))
                for r in data.get('chats',[]):
                    r['project_exists']=Path(r.get('display_project') or r.get('project') or '/nonexistent-find-chat-project').is_dir()
                    r['resume_available']=bool(supports.get(r.get('app')) and resume_target(r.get('display_chat',r.get('chat','')),r.get('parent','')))
            body=(json.dumps(data,ensure_ascii=False).encode() if kind=='application/json' else data)
            self.send_response(status);self.send_header('Content-Type',kind+'; charset=utf-8');self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer')
            policy="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-src 'self'; font-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
            if demo:
                import base64
                source=body.decode()
                scripts=re.findall(r'<script>([\s\S]*?)</script>',source)
                styles=re.findall(r'<style>([\s\S]*?)</style>',source)
                hashes=lambda parts:' '.join("'sha256-"+base64.b64encode(hashlib.sha256(x.encode()).digest()).decode()+"'" for x in parts)
                policy="default-src 'none'; script-src "+hashes(scripts)+"; style-src "+hashes(styles)+"; connect-src 'none'; font-src data:; frame-ancestors http://127.0.0.1:"+str(self.server.server_port)+"; base-uri 'none'; form-action 'none'"
            self.send_header('Content-Security-Policy',policy)
            self.end_headers();self.wfile.write(body)
        def allowed(self,post=False):
            expected=f'127.0.0.1:{self.server.server_port}'
            if self.headers.get_all('Host')!=[expected]:return False
            origin=self.headers.get_all('Origin')
            if origin and origin!=['http://'+expected]:return False
            if self.headers.get('Sec-Fetch-Site')=='cross-site':return False
            if post and (origin!=['http://'+expected] or self.headers.get('Content-Type')!='application/json'):return False
            return True
        def do_GET(self):
            if not self.allowed():self.send(403,{'error':'Local Host/Origin required'});return
            path=urlsplit(self.path).path
            if path=='/how-it-works':
                self.send(200,(Path(__file__).parent/'how-it-works.html').read_bytes(),'text/html',demo=True);return
            if path=='/api/status':
                self.send(200,{k:v for k,v in runtime.items() if k!='search' and not k.startswith('_')});return
            here=Path(__file__).resolve().parent; bundled=(here/'assets').is_dir(); assets=here if bundled else here.parents[1]/'site'; shared=here if bundled else assets/'tools/find-that-chat'
            safe_assets={'/assets/fl.css':assets/'assets/fl.css','/assets/fonts/geist-latin.woff2':assets/'assets/fonts/geist-latin.woff2','/assets/fonts/geist-mono-latin.woff2':assets/'assets/fonts/geist-mono-latin.woff2','/workbench.css':shared/'workbench.css','/workbench.js':shared/'workbench.js'}
            if path in safe_assets:
                f=safe_assets[path]; self.send(200,f.read_bytes(),'font/woff2' if f.suffix=='.woff2' else 'text/javascript' if f.suffix=='.js' else 'text/css');return
            if path in ('/','/test','/app.js','/judge.js','/style.css'):
                name={'/':'index.html','/test':'test.html','/app.js':'app.js','/judge.js':'judge.js','/style.css':'style.css'}[path]
                self.send(200,(Path(__file__).parent/name).read_bytes(), 'text/html' if name.endswith('.html') else 'text/javascript' if name.endswith('.js') else 'text/css');return
            if path=='/api/meta':
                if runtime['state']!='ready' and not runtime.get('searchable'):self.send(200,{'projects':[]});return
                db=connect(runtime['search'].root);projects=[r[0] for r in db.execute('SELECT DISTINCT project FROM files ORDER BY project')];db.close()
                self.send(200,{'projects':projects});return
            if path=='/api/test':
                if runtime['state']!='ready':self.send(409,{'error':'Wait until older chats finish indexing before starting the human test.'});return
                human.search=runtime.get('search')
                try:
                    with lock: data=human.public()
                    self.send(200,data)
                except ValueError as e:self.send(409,{'error':str(e)})
                except Exception:self.send(500,{'error':'Local test operation failed; text omitted'})
                return
            self.send(404,{'error':'Not found'})
        def do_POST(self):
            if not self.allowed(True):self.send(403,{'error':'Local Host/Origin required'});return
            try:
                n=int(self.headers.get('Content-Length','0'))
                if n<=0 or n>100_000:raise ValueError('Request size limit')
                data=json.loads(self.rfile.read(n))
                if not isinstance(data,dict):raise ValueError('Expected an object')
                path=urlsplit(self.path).path
                model_actions={'/api/model/enable':'enable-model','/api/model/cancel':'cancel-model','/api/model/remove':'remove-model'}
                if path=='/api/mode' and runtime.get('_action'):
                    if data.get('mode') not in ('embed','keyword'):raise ValueError('Invalid mode')
                    self.send(200,runtime['_action']('use-'+data['mode']));return
                if path in model_actions and runtime.get('_action'):
                    self.send(200,runtime['_action'](model_actions[path]));return
                if path in ('/api/older','/api/pause','/api/resume-scan') and runtime.get('_action'):
                    action={'/api/older':'older','/api/pause':'pause','/api/resume-scan':'resume'}[path]
                    if runtime['state']=='starting':self.send(409,{'error':'Keyword search is starting.'});return
                    self.send(200,runtime['_action'](action));return
                if runtime['state']!='ready' and not (runtime.get('searchable') and path in ('/api/search','/api/context','/api/parent','/api/resume')):self.send(409,{'error':'Older chats are still being added. This action is available after indexing finishes.'});return
                snapshot=runtime.copy();current_search=snapshot['search'];human.search=current_search;current_root=current_search.root;current_presentation=Presentation(current_root)
                if path in ('/api/context','/api/parent','/api/resume') and 'index_mode' in data:
                    if data['index_mode'] not in ('embed','keyword'):raise ValueError('Invalid result mode')
                    current_root=root/'keyword' if data['index_mode']=='keyword' else root
                    current_search=Search(None,current_root);current_presentation=Presentation(current_root)
                with lock:
                    if path=='/api/search':
                        if human.read() and len(human.read()['answers'])<30:raise ValueError('Finish the blinded test before using ordinary search')
                        q=data.get('query','')
                        if not isinstance(q,str) or not 1<=len(q.strip())<=2000:raise ValueError('Enter a question up to 2000 characters')
                        method=snapshot.get('mode','embed');rows,ms=current_search.run(mask(q),'bm25' if method=='keyword' else 'embed',data.get('filters',{}));result={'chats':[dict(r,index_mode=method) for r in rows],'milliseconds':ms,'mode':method}
                    elif path=='/api/context':
                        messages=current_presentation.context(int(data['piece']),str(data['chat']),str(data['file'])) if data.get('file') else current_search.context(int(data['piece']),str(data['chat']))
                        result={'messages':[dict(m,text=request_text(m['text']) or 'Editor context omitted') if m['role']=='user' else m for m in messages]}
                    elif path=='/api/parent':result=current_search.parent_context(str(data['chat']),str(data['app']),max(0,int(data.get('offset',0))))
                    elif path=='/api/resume':
                        db=connect(current_root)
                        if data.get('file') and data.get('piece'):
                            r=db.execute('SELECT f.* FROM files f JOIN refs r ON r.file=f.path WHERE f.path=? AND f.chat=? AND r.piece=? LIMIT 1',(data['file'],data.get('chat'),data['piece'])).fetchone()
                        else:r=db.execute('SELECT * FROM files WHERE chat=?',(data.get('chat'),)).fetchone()
                        db.close()
                        if not r or not supports.get(r['app']) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',r['chat']):raise ValueError('Resume command unavailable for this chat')
                        actual=display_chat_id(r['app'],r['chat'],r['path'])
                        target=resume_target(actual,r['parent'])
                        project=display_project(r['app'],r['chat'],r['path'],r['project'])
                        if target!=actual:
                            db=connect(current_root);parent=db.execute('SELECT project FROM files WHERE app=? AND chat=? LIMIT 1',(r['app'],target)).fetchone();db.close()
                            if parent:project=parent['project']
                        result={'command':resume_command(r['app'],target,project,supports.get(r['app']))}
                    elif path=='/api/test/lock':
                        if runtime.get('mode','embed')!='embed' or runtime.get('model_state','ready')!='ready':self.send(409,{'error':'Turn on search by meaning and finish its scan before starting the comparison test.'});return
                        result=human.lock(data.get('questions'))
                    elif path=='/api/test/answer':result=human.answer(data.get('index'),data.get('correct'),data.get('none') is True)
                    elif path=='/api/delete':
                        if data.get('confirm')!='delete my index':raise ValueError('Deletion confirmation required')
                        delete_index(root);result={'deleted':True};threading.Thread(target=self.server.shutdown,daemon=True).start()
                    else:self.send(404,{'error':'Not found'});return
                self.send(200,result)
            except (ValueError,KeyError,TypeError):self.send(400,{'error':'Invalid request or test is locked. Check the current test step.'})
            except Exception:self.send(500,{'error':'Local operation failed; text omitted'})
    try:server=http.server.HTTPServer(('127.0.0.1',port),Handler)
    except OSError as error:
        import errno
        if error.errno!=errno.EADDRINUSE:raise
        print('Port busy. Choosing another local port.',flush=True)
        server=http.server.HTTPServer(('127.0.0.1',0),Handler)
    if root==ROOT:atomic(root/'instance.json',{'port':server.server_port})
    url=f'http://127.0.0.1:{server.server_port}{open_path}'
    print(json.dumps({'local_url':url}),flush=True)
    if browser:
        import webbrowser
        webbrowser.open(url)
    try:server.serve_forever()
    finally:server.server_close()

"""Local chat retrieval. No content is printed; all persisted text is masked."""
import collections, hashlib, json, os, re, shutil, sqlite3, time
from pathlib import Path

MODEL = 'harims95/hobbylm-embed-140m'
REVISION = 'ea708cee107818fa0c1871eebd26d82a1e3fb1aa'
ROOT = Path.home() / '.find-that-chat'
LIMIT = 500_000_000
os.umask(0o077)

def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

def mask(s):
    s = re.sub(r'-----BEGIN [^-]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-]*PRIVATE KEY-----|$)', '[MASKED PRIVATE KEY]', s)
    s = re.sub(r'\b(?:sk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[baprs]-[A-Za-z0-9-]{12,}|(?:AKIA|ASIA)[A-Z0-9]{16}|hf_[A-Za-z0-9]{20,}|glpat-[A-Za-z0-9_-]{20,}|npm_[A-Za-z0-9]{20,}|AIza[A-Za-z0-9_-]{30,}|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+)\b', '[MASKED TOKEN]', s)
    s = re.sub(r'(?i)(\b(?:[A-Za-z0-9]+[_-])*(?:api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|token|secret[_-]?(?:access[_-]?)?key|private[_-]?key|client[_-]?secret|connection[_-]?string|secret|password|passwd|pwd)\b[\s"\x27]*[:=]\s*)(?:"[^"\n]*"|\x27[^\x27\n]*\x27|[^\s,;]+)', r'\1[MASKED]', s)
    s = re.sub(r'(?i)(\b(?:Bearer|Basic)\s+)[A-Za-z0-9+/_=.\-]{8,}', r'\1[MASKED]', s)
    return re.sub(r'(://[^\s/:]+:)[^\s/@]+@', r'\1[MASKED]@', s)

INJECTED = re.compile(r'<(?P<tag>system-reminder|environment_context|permissions instructions|turn_aborted|user_instructions|developer_instructions|local-command-stdout|local-command-caveat|command-message|command-name|ide_opened_file|ide_selection|file|file_contents|file-content|attachment)\b[^>]*>[\s\S]*?(?:</(?P=tag)\s*>|$)', re.I)

def clean(s, counts):
    if not isinstance(s, str): return ''
    if s.startswith(('This session is being continued from a previous conversation', 'This is a summary of the conversation', 'You are a helpful assistant', '# AGENTS.md instructions for ', '<INSTRUCTIONS>')):
        counts['compaction_or_injection'] += 1; return ''
    counts['injected_blocks'] += len(INJECTED.findall(s))
    s = INJECTED.sub('', s)
    s,n = re.subn(r'```[^\n]*\n[\s\S]{4000,}?```', '[file/code dump omitted]', s)
    counts['file_dump_blocks'] += n
    s,n = re.subn(r'(?:data:[^;\s]+;base64,)?[A-Za-z0-9+/]{200,}={0,2}', '[binary omitted]', s)
    counts['binary_blocks'] += n
    # Numbered file reads and very large serialized payloads are not dialogue.
    if len(s) > 3000 and (len(re.findall(r'(?m)^\s*\d+[→|:]|^diff --git|^\+\+\+ |^--- ', s)) > 15 or s.lstrip().startswith(('{"', '[{"'))):
        counts['file_dump'] += 1; return ''
    s = mask(s).strip()
    if not s: counts['empty_or_injected'] += 1
    return s

def text_blocks(content, counts):
    if isinstance(content, str): return content
    if not isinstance(content, list): return ''
    parts = []
    for b in content:
        if not isinstance(b, dict): continue
        if b.get('type') in ('text', 'Text', 'input_text', 'output_text'):
            parts.append(b.get('text', '') if isinstance(b.get('text'),str) else '')
        else: counts['non_visible_block'] += 1
    return '\n'.join(parts)

def parse(path, app):
    """Only called on fixtures during development; real callers consume counts only."""
    counts = collections.Counter()
    meta = dict(chat=path.stem, title='', project='', date='', parent='')
    is_subagent = app=='claude' and (path.parent.name=='subagents' or path.stem.startswith('agent-'))
    if app == 'claude' and path.parent.name == 'subagents':
        meta['parent'] = path.parent.parent.name
    messages, seen_ids = [], set()
    last_key, last_type, last_date = None, None, None
    # A bounded readline discards oversized records without allocating their contents.
    with path.open('rb') as f:
        line_no = 0
        while True:
            raw = f.readline(16_000_001)
            if not raw: break
            line_no += 1
            if len(raw) > 16_000_000:
                while raw and not raw.endswith(b'\n'): raw = f.readline(16_000_001)
                counts['oversize_line'] += 1; continue
            try:
                r = json.loads(raw)
                if not isinstance(r, dict): raise ValueError()
            except (ValueError, UnicodeError): counts['broken_line'] += 1; continue
            typ, p = r.get('type'), r.get('payload', {})
            if not isinstance(p, dict): p = {}
            role, text, identity, priority = '', '', '', 0
            if app == 'claude':
                meta['chat'] = (path.stem if is_subagent else r.get('sessionId')) or meta['chat']
                meta['project'] = r.get('cwd') or meta['project']
                meta['parent'] = r.get('parentSessionId') or meta['parent'] or (r.get('sessionId') if is_subagent else '')
                if typ in ('custom-title', 'ai-title'):
                    meta['title'] = r.get('customTitle') or r.get('aiTitle') or meta['title']
                m = r.get('message') or {}
                if not isinstance(m, dict): m = {}
                if typ in ('user', 'assistant') and not r.get('isMeta') and not r.get('isCompactSummary'):
                    role = typ
                    content = m.get('content', '')
                    if isinstance(content, list):
                        errors = [b for b in content if isinstance(b, dict) and b.get('type') == 'tool_result' and b.get('is_error')]
                        if errors:
                            role = 'error'; text = '\n'.join(text_blocks(b.get('content'), counts) for b in errors)[:800]
                        elif any(isinstance(b,dict) and b.get('type')=='tool_result' for b in content):
                            counts['successful_tool_output'] += 1; continue
                    if not text: text = text_blocks(content, counts)
                    identity = r.get('uuid') or ''
            else:
                if typ == 'session_meta':
                    meta.update(chat=p.get('id') or meta['chat'], project=p.get('cwd') or meta['project'], date=p.get('timestamp') or r.get('timestamp') or meta['date'])
                    meta['title'] = p.get('title') or meta['title']
                    meta['parent'] = p.get('forked_from_id') or p.get('parent_thread_id') or ''
                    source = p.get('source', {})
                    if isinstance(source, dict):
                        sub = source.get('subagent', {})
                        if isinstance(sub, dict):
                            spawn = sub.get('thread_spawn', {})
                            if isinstance(spawn, dict): meta['parent'] = spawn.get('parent_thread_id') or meta['parent']
                if typ == 'event_msg' and p.get('type') == 'item_completed':
                    item=p.get('item',{})
                    if isinstance(item,dict) and item.get('type') in ('UserMessage','AgentMessage'):
                        role='user' if item['type']=='UserMessage' else 'assistant'
                        if item.get('phase') not in (None,'final_answer','commentary'):role=''
                        text=text_blocks(item.get('content'),counts);identity=item.get('id') or ''
                    elif isinstance(item,dict) and item.get('type')=='CommandExecution' and isinstance(item.get('exit_code'),int) and item['exit_code']!=0:
                        output=item.get('aggregated_output','')
                        if isinstance(output,str):
                            error=re.search(r'(?im)^.*(?:error:|fatal:|exception:|permission denied|failed:).*$',output)
                            if error:role='error';text=output[error.start():error.start()+800]
                elif typ == 'event_msg' and p.get('type') in ('user_message', 'agent_message'):
                    role = 'user' if p['type'] == 'user_message' else 'assistant'
                    if p.get('phase') not in (None, 'final_answer', 'commentary'): role = ''
                    text = p.get('message', ''); priority = 1
                elif typ == 'response_item' and p.get('type') == 'message' and p.get('role') in ('user', 'assistant'):
                    identity = p.get('id') or ''
                    if p.get('phase') not in (None, 'final_answer', 'commentary'):
                        counts['reasoning'] += 1; continue
                    role = p['role']; text = text_blocks(p.get('content'), counts)
                elif typ == 'response_item' and p.get('type') in ('function_call_output', 'custom_tool_call_output'):
                    out = p.get('output', '')
                    if isinstance(out, str):
                        failed = re.search(r'Process exited with code [1-9]|"exit_code"\s*:\s*[1-9]|^Error:|^error:|is_error["\x27]?\s*:\s*true', out, re.M)
                        if failed:
                            role = 'error'; text = out[failed.start():failed.start()+800]
                        else: counts['successful_tool_output'] += 1
            if not role:
                counts['meta_or_unknown'] += 1; continue
            text = clean(text, counts)
            if not text: continue
            key = digest(role+'\0'+text)
            date = str(r.get('timestamp') or meta['date'])
            identity_key=str(identity)+'|'+key if identity else None
            origin=typ+':'+str(p.get('type','')) if app=='codex' and isinstance(typ,str) else typ
            alias_key=digest(role+'\0'+re.sub(r'\s+',' ',text).strip())
            alias=(app=='codex' and alias_key==last_key and origin!=last_type)
            repeated_record=bool(identity_key and identity_key in seen_ids)
            if alias or repeated_record:
                counts['duplicate_message'] += 1; continue
            if identity_key: seen_ids.add(identity_key)
            last_key,last_type,last_date=alias_key,origin,date
            if not meta['date']: meta['date'] = date
            messages.append(dict(role=role, text=text, line=line_no, date=date or '', key=key))
            counts['messages_kept'] += 1
    for k in meta: meta[k] = mask(str(meta[k]))
    for m in messages: m['date'] = str(m['date'])
    return meta, messages, counts

class Encoder:
    """Native normalized ONNX embedding; same prefixes, offsets and 512-token limit."""
    def __init__(self, model_dir=None, model_file=None):
        import threading
        from tokenizers import Tokenizer
        if __package__:
            from .download import CACHE, MANIFEST
        else:
            from download import CACHE, MANIFEST
        self.directory = Path(model_dir or CACHE)
        self.model_file = model_file or next(x['name'] for x in MANIFEST['files'] if x['name'].endswith('.onnx'))
        self.tokenizer = Tokenizer.from_file(str(self.directory/'tokenizer.json'))
        self.truncated = Tokenizer.from_file(str(self.directory/'tokenizer.json'))
        self.truncated.enable_truncation(512)
        self.model = None
        self.lock = threading.Lock()
    def load(self):
        with self.lock:
            if self.model is None:
                import onnxruntime as ort
                ort.disable_telemetry_events()
                opts = ort.SessionOptions()
                opts.intra_op_num_threads = min(4, os.cpu_count() or 2)
                opts.inter_op_num_threads = 1
                self.model = ort.InferenceSession(str(self.directory/self.model_file), opts, providers=['CPUExecutionProvider'])
    def chunks(self, text):
        enc = self.tokenizer.encode(text, add_special_tokens=False)
        offsets = enc.offsets
        for start in range(0, len(offsets), 448):
            end = min(start+480, len(offsets))
            yield text[offsets[start][0]:offsets[end-1][1]]
            if end == len(offsets): break
    def encode(self, texts, kind='passage'):
        import numpy as np
        self.load()
        if not texts: return np.zeros((0,512), dtype=np.float32)
        enc = self.truncated.encode_batch([kind+': '+t for t in texts])
        n = max(len(e.ids) for e in enc)
        ids = np.array([e.ids+[0]*(n-len(e.ids)) for e in enc], dtype=np.int64)
        attention = np.array([[1]*len(e.ids)+[0]*(n-len(e.ids)) for e in enc], dtype=np.int64)
        with self.lock:
            out = self.model.run(['embedding'], {'input_ids':ids, 'attention_mask':attention})[0]
        return np.asarray(out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12), dtype=np.float32)

def secure_root(root=ROOT):
    if root.is_symlink(): raise RuntimeError('Index directory cannot be a symlink')
    root.mkdir(mode=0o700, parents=True, exist_ok=True); root.chmod(0o700)
    for p in root.iterdir():
        if p.is_symlink(): raise RuntimeError('Index files cannot be symlinks')
        if p.is_file(): p.chmod(0o600)

def connect(root=ROOT):
    secure_root(root)
    db = sqlite3.connect(root/'index.sqlite3')
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA max_page_count=110000')
    db.executescript('''PRAGMA foreign_keys=ON; PRAGMA journal_mode=DELETE; PRAGMA secure_delete=ON; PRAGMA temp_store=MEMORY;
    CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, app TEXT, chat TEXT, parent TEXT, title TEXT, project TEXT, date TEXT, size INTEGER, mtime INTEGER, stats TEXT);
    CREATE TABLE IF NOT EXISTS messages(file TEXT REFERENCES files(path) ON DELETE CASCADE, seq INTEGER, line INTEGER, date TEXT, role TEXT, text TEXT, PRIMARY KEY(file,seq));
    CREATE TABLE IF NOT EXISTS pieces(id INTEGER PRIMARY KEY, hash TEXT UNIQUE, text TEXT, vector BLOB);
    CREATE TABLE IF NOT EXISTS refs(piece INTEGER REFERENCES pieces(id) ON DELETE CASCADE, file TEXT REFERENCES files(path) ON DELETE CASCADE, seq INTEGER, endseq INTEGER, PRIMARY KEY(piece,file,seq));
    CREATE INDEX IF NOT EXISTS refs_file ON refs(file);
    CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(text, content='pieces', content_rowid='id');
    CREATE TRIGGER IF NOT EXISTS pieces_ai AFTER INSERT ON pieces BEGIN INSERT INTO words(rowid,text) VALUES(new.id,new.text); END;
    CREATE TRIGGER IF NOT EXISTS pieces_ad AFTER DELETE ON pieces BEGIN INSERT INTO words(words,rowid,text) VALUES('delete',old.id,old.text); END;
    ''')
    option=db.execute("SELECT v FROM words_config WHERE k='secure-delete'").fetchone()
    if not option or str(option[0])!='1':
        try:
            with db: db.execute("INSERT INTO words(words,rank) VALUES('secure-delete',1)")
        except sqlite3.OperationalError: pass
    return db

def discover():
    roots = [('claude', Path.home()/'.claude/projects'), ('codex', Path(os.environ.get('CODEX_HOME', str(Path.home()/'.codex'))).expanduser()/'sessions')]
    for app, root in roots:
        if '.sealed-tests' in root.resolve().parts: raise RuntimeError('Protected source root refused')
        if root.is_symlink(): raise RuntimeError('Source root symlink refused')
        for directory, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not (Path(directory)/d).is_symlink() and d != '.sealed-tests')
            for name in sorted(files):
                path = Path(directory)/name
                if name.endswith('.jsonl') and not path.is_symlink(): yield app,path.resolve()

def turns(messages):
    groups=[]
    for i,m in enumerate(messages):
        if m['role']=='user' or not groups: groups.append([i,i,[]])
        groups[-1][1]=i; groups[-1][2].append(m['role']+': '+m['text'])
    for first,last,texts in groups: yield first,last,'\n\n'.join(texts)

def disk_size(root=ROOT):
    return sum(p.stat().st_size for p in root.rglob('*') if p.is_file() and not p.is_symlink())

def index(encoder, sources=None, root=ROOT, on_publish=None, checkpoint=None, embed=True, budget_root=None, progress=None):
    def emit(event):
        print(json.dumps(event),flush=True)
        if progress:progress(event)
    started = time.perf_counter(); db = connect(root); budget_root=budget_root or root
    if (root/'test-state.json').exists():
        db.close(); return {'frozen_for_human_test':True, 'seconds':round(time.perf_counter()-started,3)}
    sources = list(discover() if sources is None else sources)
    before = {str(p): (p.stat().st_size,p.stat().st_mtime_ns) for _,p in sources}
    known = {r['path']:(r['size'],r['mtime']) for r in db.execute('SELECT * FROM files')}
    changed = sorted([(a,p) for a,p in sources if known.get(str(p)) != before[str(p)]], key=lambda item:before[str(item[1])][1], reverse=True)
    chunk_cache=collections.OrderedDict(); cache_bytes=0; cache_hits=0
    def chunks(text):
        nonlocal cache_bytes,cache_hits
        key=digest(text)
        if key in chunk_cache:
            cache_hits+=1;chunk_cache.move_to_end(key);return chunk_cache[key][0]
        result=tuple(encoder.chunks(text));cost=sum(len(c.encode()) for c in result)
        if cost<=8_000_000:
            while chunk_cache and cache_bytes+cost>8_000_000:
                _,(_,old_cost)=chunk_cache.popitem(last=False);cache_bytes-=old_cost
            chunk_cache[key]=(result,cost);cache_bytes+=cost
        return result
    # Metadata-only upper bound: do not parse every chat before publishing the first.
    estimate=disk_size(budget_root)+2_000_000+sum(before[str(p)][0]*12+65536 for _,p in changed)
    if checkpoint: checkpoint()
    emit({'estimated_index_bytes':estimate,'files_found':len(sources),'files_to_read':len(changed),'index_limit_bytes':LIMIT})
    if estimate>LIMIT:
        db.close();raise RuntimeError('Estimated index exceeds 500 MB. Delete the index or reduce saved chat history.')
    if __package__:
        from .download import check_space
    else:
        from download import check_space
    check_space(root, estimate)
    with db:
        for p in set(known)-set(before): db.execute('DELETE FROM files WHERE path=?',(p,))
        db.execute('DELETE FROM pieces WHERE id NOT IN (SELECT piece FROM refs)')
    embedded=0
    def embed_pending():
        nonlocal embedded
        if not embed:
            if on_publish:on_publish()
            return
        pending=db.execute('SELECT count(*) FROM pieces WHERE vector IS NULL').fetchone()[0]
        if not pending:return
        emit({'estimated_index_bytes':disk_size(budget_root)+pending*2304+2_000_000,'pieces_to_embed':pending})
        if disk_size(budget_root)+pending*2304+2_000_000>LIMIT:raise RuntimeError('Estimated index exceeds 500 MB')
        if hasattr(encoder,'load'):encoder.load()
        from concurrent.futures import ThreadPoolExecutor,as_completed
        with ThreadPoolExecutor(max_workers=1) as pool:
            while True:
                rows=db.execute('SELECT id,text FROM pieces WHERE vector IS NULL ORDER BY id LIMIT 96').fetchall()
                if not rows:break
                rows=sorted(rows,key=lambda r:len(r['text']))
                for wave in range(0,len(rows),8):
                    if checkpoint: checkpoint()
                    jobs={pool.submit(encoder.encode,[r['text'] for r in rows[i:i+8]]):rows[i:i+8] for i in range(wave,min(wave+8,len(rows)),8)}
                    for future in as_completed(jobs):
                        batch=jobs[future];vectors=future.result()
                        with db:db.executemany('UPDATE pieces SET vector=? WHERE id=?',[(v.tobytes(),r['id']) for v,r in zip(vectors,batch)])
                        embedded+=len(batch)
                        if on_publish:on_publish()
                    emit({'pieces_embedded':embedded,'of':embedded+db.execute('SELECT count(*) FROM pieces WHERE vector IS NULL').fetchone()[0],'elapsed_seconds':round(time.perf_counter()-started,1)})
                    if disk_size(budget_root)>LIMIT:raise RuntimeError('500 MB budget reached')
    for n,(app,path) in enumerate(changed,1):
        if checkpoint: checkpoint()
        if not path.exists(): continue
        meta, messages, counts = parse(path,app)
        with db:
            db.execute('DELETE FROM files WHERE path=?',(str(path),))
            db.execute('INSERT INTO files VALUES(?,?,?,?,?,?,?,?,?,?)',(str(path),app,meta['chat'],meta['parent'],meta['title'],meta['project'],meta['date'],*before[str(path)],json.dumps(dict(counts))))
            for i,m in enumerate(messages): db.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',(str(path),i,m['line'],m['date'],m['role'],m['text']))
            for first,last,text in turns(messages):
                for chunk in chunks(text):
                    h=digest(chunk)
                    db.execute('INSERT OR IGNORE INTO pieces(hash,text) VALUES(?,?)',(h,chunk))
                    pid=db.execute('SELECT id FROM pieces WHERE hash=?',(h,)).fetchone()[0]
                    db.execute('INSERT OR IGNORE INTO refs VALUES(?,?,?,?)',(pid,str(path),first,last))
            db.execute('DELETE FROM pieces WHERE id NOT IN (SELECT piece FROM refs)')
            if disk_size(budget_root) > LIMIT: raise RuntimeError('500 MB budget exceeded during parsing; stopped')
        if n==1 or n%10==0 or n==len(changed): emit({'files_read':n,'of':len(changed)})
        # Commit and publish the newest chat first, then bounded groups of older files.
        if n==1 or n==len(changed) or db.execute('SELECT count(*) FROM pieces WHERE vector IS NULL').fetchone()[0]>=96:embed_pending()
    embed_pending()
    if on_publish:on_publish(force=True)
    stats=collections.Counter()
    for r in db.execute('SELECT stats FROM files'): stats.update(json.loads(r[0]))
    unchanged=active=missing=0
    for p,st in before.items():
        try:
            now=Path(p).stat()
            if (now.st_size,now.st_mtime_ns)==st: unchanged+=1
            else: active+=1
        except FileNotFoundError: missing+=1
    result={'embedding_backend':'onnx_cpu' if embed else 'keyword_fts5','exact_turn_chunk_cache_hits':cache_hits,'embedding_batch_size':8,'embedding_workers':1,'sources_newest_first':True,'files_found':len(sources),'files_read':len(changed),'files_deleted':len(set(known)-set(before)), 'pieces_kept':db.execute('SELECT count(*) FROM pieces').fetchone()[0], 'duplicate_pieces':db.execute('SELECT count(*) FROM refs').fetchone()[0]-db.execute('SELECT count(*) FROM pieces').fetchone()[0], 'counts':dict(stats),'seconds':round(time.perf_counter()-started,3),'index_bytes':disk_size(budget_root),'sources_unchanged':unchanged,'sources_active_or_changed':active,'sources_disappeared':missing}
    db.close(); return result

def version():
    here=Path(__file__).parent
    import importlib.metadata, sys
    runtime=sys.version+'|'+ '|'.join(importlib.metadata.version(x) for x in ('onnxruntime','tokenizers','numpy'))
    return digest(runtime+''.join(p.name+'\0'+p.read_text() for p in sorted(here.iterdir()) if p.suffix in ('.py','.js','.html','.css') or p.name=='run'))

def delete_index(root=ROOT):
    if root != ROOT or root.is_symlink() or root.resolve()!=(Path.home()/'.find-that-chat').resolve(): raise RuntimeError('Unsafe delete target')
    if root.exists(): shutil.rmtree(root)

def align_refs(root=ROOT):
    """Point split excerpts at the original message containing their first character."""
    db=connect(root)
    if (root/'test-state.json').exists():db.close();return 0
    rows=db.execute('SELECT r.*,p.text FROM refs r JOIN pieces p ON p.id=r.piece').fetchall()
    changed=0
    with db:
        for r in rows:
            messages=db.execute('SELECT seq,role,text FROM messages WHERE file=? AND seq BETWEEN ? AND ? ORDER BY seq',(r['file'],r['seq'],r['endseq'])).fetchall()
            full='\n\n'.join(m['role']+': '+m['text'] for m in messages)
            start=full.find(r['text'])
            if start<0:continue
            end=start+len(r['text']);position=0;overlap=[]
            for m in messages:
                stop=position+len(m['role'])+2+len(m['text'])
                if start<stop and end>position:overlap.append(m['seq'])
                position=stop+2
            if not overlap:continue
            first,last=min(overlap),max(overlap)
            if (first,last)!=(r['seq'],r['endseq']):
                db.execute('DELETE FROM refs WHERE piece=? AND file=? AND seq=?',(r['piece'],r['file'],r['seq']))
                db.execute('INSERT OR IGNORE INTO refs VALUES(?,?,?,?)',(r['piece'],r['file'],first,last));changed+=1
    db.close();return changed

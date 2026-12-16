"""Read-only presentation metadata. Never changes retrieval or the vector database."""
import json,os,re,shlex,sqlite3
from datetime import datetime
from pathlib import Path
if __package__:
    from .core import mask, connect
else:
    from core import mask

IDS=re.compile(r'^(?:[0-9a-f]{8}-[0-9a-f-]{27,}|agent-[A-Za-z0-9_-]+)$',re.I)
WRAPPERS=re.compile(r'<(?P<tag>environment_context|system-reminder|user_instructions|developer_instructions|ide_opened_file|ide_selection|file_contents|attachment)\b[^>]*>[\s\S]*?(?:</(?P=tag)\s*>|$)',re.I)

def request_text(text):
    if not isinstance(text,str):return ''
    marker=re.search(r'(?im)^\s*##\s+My request:\s*',text)
    if marker:text=text[marker.end():]
    text=WRAPPERS.sub('',text)
    if re.match(r'(?i)^\s*(?:# AGENTS\.md instructions|<INSTRUCTIONS>|This session is being continued)',text):return ''
    # Editor context has no user request unless it includes the explicit marker.
    if not marker and re.search(r'(?im)^\s*#\s+Context from my IDE setup:',text):return ''
    text=re.sub(r'(?im)^\s*(?:user|assistant):\s*','',text).strip()
    lines=text.splitlines();kept=[];file_section=False
    for line in lines:
        if re.match(r'(?i)^\s*(?:#{1,4}\s*)?(?:open tabs|open files|file list|files in (?:this|the) workspace|workspace files)\s*:',line):file_section=True;continue
        if file_section:
            if re.match(r'^\s*(?:[-*]|\d+\.)?\s*(?:[~/]|[A-Za-z0-9_.-]+/|[A-Za-z0-9_.-]+\.[A-Za-z0-9]{1,8}(?:\s|$))',line) or not line.strip():continue
            file_section=False
        if re.match(r'^\s*(?:[-*]\s+)?(?:[/~][^\s]*|[\w.-]+(?:/[\w. -]+)+)\s*$',line):continue
        kept.append(line)
    return mask('\n'.join(kept).strip())

def shorten(text,limit=70):
    text=re.sub(r'\s+',' ',text).strip()
    return text if len(text)<=limit else text[:limit-1].rstrip()+'…'

def display_date(value):
    try:
        date=datetime.fromisoformat(value.replace('Z','+00:00'))
        return f'{date.day} {date.strftime("%b %Y")}'
    except (ValueError,AttributeError):return 'Date unavailable'

def display_chat_id(app,chat,file):
    if app=='codex':
        match=re.search(r'([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$',Path(file).stem,re.I)
        if match:return match[1]
    return chat

def display_project(app,chat,file,project):
    actual=display_chat_id(app,chat,file)
    if app!='codex' or actual==chat:return project
    path=Path(file)
    if path.is_symlink() or '.sealed-tests' in path.resolve().parts:return project
    # Copied session_meta records can obscure the file's own session identity in old indexes.
    # Read only the header metadata for this display/continue overlay; never rewrite the index.
    try:
        with path.open('rb') as f:
            for _ in range(32):
                line=f.readline(1_000_001)
                if not line:break
                if len(line)>1_000_000:
                    while line and not line.endswith(b'\n'):line=f.readline(1_000_001)
                    continue
                try:record=json.loads(line)
                except (ValueError,UnicodeError):continue
                if not isinstance(record,dict) or record.get('type')!='session_meta':continue
                payload=record.get('payload',{})
                if isinstance(payload,dict) and (payload.get('id') or payload.get('session_id'))==actual:
                    return mask(payload['cwd']) if isinstance(payload.get('cwd'),str) else project
    except OSError:pass
    return project


def resume_target(chat,parent=''):
    for value in (chat,parent):
        if re.fullmatch(r'[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}',value or ''):return value
    return ''

def resume_command(app,chat,project,supported):
    if not supported or not re.fullmatch(r'[0-9a-fA-F]{8}-[0-9a-fA-F-]{27,}',chat):raise ValueError('Resume unavailable')
    command=('codex resume ' if app=='codex' else 'claude --resume ')+shlex.quote(chat)
    # A command is constructed from metadata only; it is never executed here.
    if project and Path(project).expanduser().is_dir():
        command='cd -- '+shlex.quote(str(Path(project).expanduser()))+' && '+command
    return command

def continue_command(row,root,supported):
    """Build the same safe continuation command for every interface, or None."""
    row=dict(row)
    file=row.get('file',row.get('path',''))
    actual=row.get('display_chat') or display_chat_id(row['app'],row['chat'],file)
    target=resume_target(actual,row.get('parent',''))
    if not supported or not target:return None
    project=row.get('display_project')
    if project is None:project=display_project(row['app'],row['chat'],file,row.get('project',''))
    if target!=actual:
        db=connect(root,readonly=True)
        try:
            parent=db.execute('SELECT project FROM files WHERE app=? AND chat=? LIMIT 1',(row['app'],target)).fetchone()
            if parent:project=parent['project']
        finally:db.close()
    return resume_command(row['app'],target,project,True)

class Presentation:
    def __init__(self,root,session_index=None):
        self.root=Path(root)
        self.session_index=Path(session_index) if session_index else Path(os.environ.get('CODEX_HOME',str(Path.home()/'.codex'))).expanduser()/'session_index.jsonl'
        self.names={};self.stamp=None
    def refresh_names(self):
        sealed=(Path.home()/'refuel/.sealed-tests').resolve()
        path=self.session_index
        if path.resolve()==sealed or sealed in path.resolve().parents or path.is_symlink():return
        try:st=path.stat();stamp=(st.st_size,st.st_mtime_ns)
        except OSError:self.names={};return
        if stamp==self.stamp:return
        names={}
        with path.open('rb') as f:
            while True:
                line=f.readline(1_000_001)
                if not line:break
                if len(line)>1_000_000:
                    while line and not line.endswith(b'\n'):line=f.readline(1_000_001)
                    continue
                try:record=json.loads(line)
                except (ValueError,UnicodeError):continue
                if isinstance(record,dict) and isinstance(record.get('id'),str):
                    name=record.get('thread_name')
                    names[record['id']]=mask(name.strip()) if isinstance(name,str) else ''
        self.names=names;self.stamp=stamp
    def decorate(self,rows):
        self.refresh_names()
        db=sqlite3.connect((self.root/'index.sqlite3').as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
        output=[]
        for original in rows:
            r=dict(original)
            first=''
            for m in db.execute("SELECT text FROM messages WHERE file=? AND role='user' ORDER BY seq",(r['file'],)):
                first=request_text(m['text'])
                if first:break
            asked=''
            for m in db.execute("SELECT text FROM messages WHERE file=? AND role='user' AND seq<=? ORDER BY seq DESC",(r['file'],r['seq'])):
                asked=request_text(m['text'])
                if asked:break
            actual=display_chat_id(r['app'],r['chat'],r['file'])
            project=display_project(r['app'],r['chat'],r['file'],r.get('project',''))
            named=self.names.get(actual,'') if r['app']=='codex' else mask(r.get('title') or '')
            if not named or IDS.fullmatch(named) or named in (r.get('chat'),r.get('id')):named=shorten(first) or 'Untitled chat'
            if IDS.fullmatch(named) or named in (r.get('chat'),r.get('id'),actual):named='Untitled chat'
            r.update(display_chat=actual,display_project=project,title=named,asked=asked or first or 'User request unavailable',date_label=display_date(r.get('date','')),project_label=Path(project or '').name or 'Project unavailable')
            output.append(r)
        db.close();return output

    def context(self,piece,chat,file):
        db=sqlite3.connect((self.root/'index.sqlite3').as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
        ref=db.execute('SELECT r.* FROM refs r JOIN files f ON f.path=r.file WHERE r.piece=? AND f.chat=? AND f.path=? LIMIT 1',(piece,chat,file)).fetchone()
        if not ref:db.close();return []
        rows=db.execute('SELECT seq,line,date,role,text FROM messages WHERE file=? AND seq BETWEEN ? AND ? ORDER BY seq',(file,max(0,ref['seq']-2),ref['endseq']+2)).fetchall();db.close()
        return [dict(r,match=ref['seq']<=r['seq']<=ref['endseq']) for r in rows]

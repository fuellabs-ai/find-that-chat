"""Resumable newest-first indexing with one measured disk budget for both indexes."""
import contextlib
import errno
import json
from pathlib import Path
import shutil
import sqlite3
import threading
import time

from . import _locks, core

WRITE_LOCKS = {}
WRITE_LOCKS_GUARD = threading.Lock()
BUSY_NOTE = 'The web page or another search is updating the index; reading saved progress.'
SPACE_RESERVE = 150_000_000

def _write_lock(root):
    """One writer per index inside this process; the two indexes are independent."""
    with WRITE_LOCKS_GUARD:return WRITE_LOCKS.setdefault(root,threading.RLock())

def _existing(path):
    if path.is_symlink() or path.parent.is_symlink():
        raise RuntimeError('Index files cannot be symlinks')
    db=sqlite3.connect(path);db.row_factory=sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


class Paused(Exception):
    def __init__(self, reason): self.reason = reason


def _dump(value):
    return json.dumps(value, default=lambda obj: list(obj) if isinstance(obj, set) else str(obj))


def saved_status(root):
    if not (root/'index.sqlite3').exists(): return {}
    db = core.connect(root, readonly=True)
    try:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='scan_status'").fetchone(): return {}
        row = db.execute('SELECT value FROM scan_status WHERE id=1').fetchone()
        result=json.loads(row[0]) if row else {}
        if result.get('note'):
            ready=db.execute('SELECT count(DISTINCT file) FROM refs r JOIN pieces p ON p.id=r.piece'+(' WHERE vector IS NOT NULL' if result.get('embed') else '')).fetchone()[0]
            complete=db.execute('SELECT count(*) FROM files').fetchone()[0]
            result['note']=f"{ready:,} of {result['files_found']:,} newest chats searchable; {complete:,} chats scanned. "+result['note'].partition('. ')[2]
            if result.get('reason')=='time' and result.get('embed'):
                result['note']=f'{ready:,} of {result["files_found"]:,} newest chats searchable. Meaning scan paused; run ftc scan or refresh() to finish.'
        return result
    finally: db.close()


class Budget:
    """Reserve a full rollback journal as well as the database's measured pages.

    Each index has one owner, and storage.lock admits one commit at a time, so
    sizes cannot change between measuring and writing. DELETE journals have at
    most one copy of each original page, plus record/sector headers; 1% and
    64 KiB cover those. FULL auto-vacuum reclaims deleted pages at commit
    without a second disk DB.
    """
    def __init__(self, db, root, budget_root, deadline=None):
        self.db, self.root, self.base = db, root, budget_root
        self.deadline = deadline
        self.evicted = 0
        self.floor = 0

    def remaining(self, most):
        if self.deadline is None:return most
        left=max(.05,self.deadline-time.monotonic())
        return left if most is None else min(most,left)

    @contextlib.contextmanager
    def storage(self):
        with _locks.storage(self.base,self.remaining(None)) as acquired:
            if not acquired:raise Paused('time')
            yield

    def owners(self, stack, roots):
        """Take every index this thread may change; a scan's index is never waited for."""
        return [root for root in roots if stack.enter_context(_locks.owner(self.base,root,self.remaining(5)))]

    def allowance(self):
        other = core.disk_size(self.base) - (self.root/'index.sqlite3').stat().st_size
        largest=max((p.stat().st_size for p in self.base.rglob('index.sqlite3') if p.parent!=self.root),default=0)
        # Reserve the largest journal in either index, including when this
        # transaction evicts a chat from the other database.
        available=core.LIMIT-other-65536
        maximum=available/2.01 if available>=2.01*largest else available-1.01*largest
        return max(0,int(maximum))

    def configure(self):
        page = self.db.execute('PRAGMA page_size').fetchone()[0]
        self.db.execute(f'PRAGMA max_page_count={max(1, self.allowance()//page)}')

    def space_needed(self):
        largest=max(p.stat().st_size for p in self.base.rglob('index.sqlite3'))
        return SPACE_RESERVE + int(largest*1.01) + 65536

    def oversized(self):
        paths=sorted(self.base.rglob('index.sqlite3'))
        if core.disk_size(self.base)+max(path.stat().st_size for path in paths)*1.01+65536>core.LIMIT:return True
        for path in paths:
            db=core.connect(path.parent,readonly=True)
            try:
                if db.execute('PRAGMA auto_vacuum').fetchone()[0]!=1:return True
            finally:db.close()
        return False

    def upgrade(self):
        if not self.oversized():return
        roots=[path.parent for path in sorted(self.base.rglob('index.sqlite3'))]
        with contextlib.ExitStack() as stack:
            # Both indexes are rewritten. If a scan owns one, it has already
            # done this, or will; max_page_count still caps this writer.
            if len(self.owners(stack,roots))<len(roots):return
            with self.storage():self._upgrade()

    def _upgrade(self):
        paths=sorted(self.base.rglob('index.sqlite3'))
        total=core.disk_size(self.base)
        largest=max(path.stat().st_size for path in paths)
        connections={path:(self.db if path.parent==self.root else _existing(path)) for path in paths}
        memories={}
        try:
            legacy=any(db.execute('PRAGMA auto_vacuum').fetchone()[0]!=1 for db in connections.values())
            if not legacy and total+largest*1.01+65536<=core.LIMIT:return
            # Upgrade and, if necessary, trim both legacy indexes together in
            # RAM. No disk VACUUM copy or oversized rollback journal is made.
            for path,db in connections.items():
                memory=sqlite3.connect(':memory:');memory.row_factory=sqlite3.Row
                memories[path]=memory;db.backup(memory)
                memory.execute('PRAGMA foreign_keys=ON')
                memory.execute('PRAGMA temp_store=MEMORY')
                memory.execute('PRAGMA auto_vacuum=FULL');memory.execute('VACUUM')
            control=total-sum(path.stat().st_size for path in paths)
            def size(db):return db.execute('PRAGMA page_count').fetchone()[0]*db.execute('PRAGMA page_size').fetchone()[0]
            while True:
                sizes=[size(db) for db in memories.values()]
                if sum(sizes)+max(sizes)*1.01+control+65536<=core.LIMIT:break
                candidates=[]
                for path,db in memories.items():
                    row=db.execute('SELECT path,mtime FROM files ORDER BY mtime,path LIMIT 1').fetchone()
                    if row:candidates.append((row['mtime'],row['path'],path))
                if not candidates:break
                mtime,chat,path=min(candidates);self.delete(memories[path],chat)
                self.evicted+=1;self.floor=max(self.floor,mtime)
            # Shrinking databases go first, preserving the physical disk cap
            # even if another database gains a pointer-map page on upgrade.
            for path in sorted(paths,key=lambda path:size(memories[path])-path.stat().st_size):
                db=connections[path];db.execute('PRAGMA journal_mode=MEMORY')
                try:memories[path].backup(db)
                finally:db.execute('PRAGMA journal_mode=DELETE')
        finally:
            for db in memories.values():db.close()
            for db in connections.values():
                if db is not self.db:db.close()

    @staticmethod
    def delete(db, path):
        with db:
            db.execute('DELETE FROM files WHERE path=?',(path,))
            db.execute('DELETE FROM pieces WHERE id NOT IN (SELECT piece FROM refs)')
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='pending_files'").fetchone():
                db.execute('DELETE FROM staged_messages WHERE file=?',(path,))
                db.execute('DELETE FROM pending_files WHERE path=?',(path,))

    def remove(self, path):
        with self.storage():self.delete(self.db,path)

    def evict(self, incoming):
        others=[path.parent for path in sorted(self.base.rglob('index.sqlite3')) if path.parent!=self.root]
        with contextlib.ExitStack() as stack:
            roots=[self.root,*self.owners(stack,others)]
            with self.storage():return self._evict(incoming,roots)

    def _evict(self, incoming, roots):
        candidates=[]
        for path in sorted(root/'index.sqlite3' for root in roots):
            db = self.db if path.parent == self.root else core.connect(path.parent)
            try:
                row=db.execute('SELECT path,mtime FROM files WHERE mtime<? ORDER BY mtime,path LIMIT 1',(incoming,)).fetchone()
                if row: candidates.append((row['mtime'],row['path'],path.parent))
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='pending_files'").fetchone():
                    row=db.execute('SELECT path,mtime FROM pending_files WHERE mtime<? ORDER BY mtime,path LIMIT 1',(incoming,)).fetchone()
                    if row: candidates.append((row['mtime'],row['path'],path.parent))
            finally:
                if db is not self.db: db.close()
        if not candidates: return False
        oldest, path, root = min(candidates)
        self.floor=max(self.floor,oldest)
        if root == self.root: db = self.db
        else: db=core.connect(root)
        try:
            if db.execute('PRAGMA auto_vacuum').fetchone()[0] != 1:
                Budget(db,root,self.base,self.deadline).upgrade()
            self.delete(db,path)
        finally:
            if db is not self.db: db.close()
        self.evicted += 1
        return True

    def write(self, operation, incoming=0):
        while True:
            if shutil.disk_usage(self.base).free < self.space_needed(): raise Paused('space')
            try:
                with self.storage():
                    self.configure()
                    with self.db: operation()
                return
            except sqlite3.OperationalError as error:
                if 'full' not in str(error).lower(): raise
                self.db.rollback()
                if shutil.disk_usage(self.base).free < self.space_needed(): raise Paused('space') from None
                if not self.evict(incoming): raise Paused('capacity') from None
            except OSError as error:
                self.db.rollback()
                if error.errno != errno.ENOSPC: raise
                raise Paused('space') from None


def run_index(encoder, sources, root, on_publish, checkpoint, embed, base, progress, time_budget):
    started=time.monotonic()
    deadline=started+time_budget if time_budget is not None else None
    with _write_lock(root):
        existing=base
        while not existing.exists():existing=existing.parent
        if shutil.disk_usage(existing).free < SPACE_RESERVE+65536:
            count=len(list(core.discover() if sources is None else sources));ready=complete=0
            if (root/'index.sqlite3').exists():
                old=core.connect(root,readonly=True)
                try:
                    complete=old.execute('SELECT count(*) FROM files').fetchone()[0]
                    ready=old.execute('SELECT count(DISTINCT file) FROM refs r JOIN pieces p ON p.id=r.piece'+(' WHERE vector IS NOT NULL' if embed else '')).fetchone()[0]
                finally:old.close()
            note=f'{ready:,} of {count:,} newest chats searchable; {complete:,} chats scanned. Low disk space: indexing paused; saved matches remain available. Free disk space, then refresh or search again.'
            if on_publish:on_publish()
            if progress:progress({'note':note})
            return dict(reason='space',note=note,files_read=0,seconds=0,retry_free=SPACE_RESERVE+65536,limit=core.LIMIT)
        core.secure_root(base)
        db=None
        try:
            # Reclaim legacy space before even creating the other index's schema.
            # Opening these connections does not run schema/configuration writes.
            paths=sorted(base.rglob('index.sqlite3'))
            if paths:
                existing_db=_existing(paths[0])
                try:Budget(existing_db,paths[0].parent,base,deadline).upgrade()
                finally:existing_db.close()
            with Budget(None,root,base,deadline).storage():db=core.connect(root)
            return _run(db,encoder,sources,root,on_publish,checkpoint,embed,base,progress,time_budget,deadline)
        except Paused:
            # Another commit outlasted this search's budget before it could start.
            return dict(skipped=True,reason='time',note=BUSY_NOTE,files_read=0,seconds=time.monotonic()-started)
        finally:
            if db is not None:db.close()


def _run(db,encoder,sources,root,on_publish,checkpoint,embed,base,progress,time_budget,deadline):
    started=time.monotonic()
    if (root/'test-state.json').exists():return {'frozen_for_human_test':True,'seconds':0}
    budget=Budget(db,root,base,deadline)
    budget.upgrade()
    # Small resumable state lives inside the same bounded, private database.
    with budget.storage():db.executescript('''
    CREATE TABLE IF NOT EXISTS pending_files(path TEXT PRIMARY KEY, size INTEGER, mtime INTEGER, state TEXT);
    CREATE TABLE IF NOT EXISTS staged_messages(file TEXT,seq INTEGER,line INTEGER,date TEXT,role TEXT,text TEXT,PRIMARY KEY(file,seq));
    CREATE TABLE IF NOT EXISTS scan_status(id INTEGER PRIMARY KEY,value TEXT);
    ''')
    sources=list(core.discover() if sources is None else sources)
    before={}
    for _,path in sources:
        try: st=path.stat();before[str(path)]=(st.st_size,st.st_mtime_ns)
        except FileNotFoundError:pass
    sources=[(app,path) for app,path in sources if str(path) in before]
    signature=core.digest(_dump(sorted(before.items())))
    previous=saved_status(root)
    same=(previous.get('signature')==signature and previous.get('limit')==core.LIMIT)
    if same and previous.get('reason') in ('capacity','space'):
        unchanged = True
        if previous['reason']=='space':unchanged=shutil.disk_usage(base).free < previous.get('retry_free',SPACE_RESERVE)
        if unchanged:
            if progress:progress({'note':previous['note']})
            if on_publish:on_publish()
            return dict(previous,files_read=0,seconds=time.monotonic()-started)
    known={r['path']:(r['size'],r['mtime']) for r in db.execute('SELECT path,size,mtime FROM files')}
    changed=sorted([(app,path) for app,path in sources if known.get(str(path))!=before[str(path)]],
                   key=lambda item:before[str(item[1])][1],reverse=True)
    if same and not previous.get('reason') and not changed and not budget.evicted:
        if not embed or not db.execute('SELECT 1 FROM pieces WHERE vector IS NULL LIMIT 1').fetchone():
            if progress:progress({'files_found':len(sources),'files_to_read':0,'index_bytes':core.disk_size(base)})
            if on_publish:on_publish()
            return dict(previous,files_read=0,seconds=time.monotonic()-started)
    read=embedded=0; reason=None
    def emit(event):
        if progress:progress(event)
    def guard():
        if checkpoint:checkpoint()
        if deadline is not None and time.monotonic()>=deadline:raise Paused('time')
    def publish():
        if on_publish:on_publish()
    def finish_pending():
        nonlocal embedded
        if not embed:return
        while True:
            guard()
            rows=db.execute('SELECT id,text FROM pieces WHERE vector IS NULL ORDER BY id LIMIT 96').fetchall()
            if not rows:return
            rows=sorted(rows,key=lambda row:len(row['text']))
            emit({'pieces_to_embed':len(rows)})
            for start,vectors in encoder.iter_encode([row['text'] for row in rows],checkpoint=guard):
                batch=rows[start:start+len(vectors)]
                # Vector growth belongs to the chats already being indexed.
                newest=db.execute('SELECT max(mtime) FROM files f JOIN refs r ON r.file=f.path WHERE r.piece IN ('+','.join('?' for _ in batch)+')',tuple(row['id'] for row in batch)).fetchone()[0] or 0
                budget.write(lambda:db.executemany('UPDATE pieces SET vector=? WHERE id=?',[(v.tobytes(),r['id']) for v,r in zip(vectors,batch)]),newest)
                embedded+=len(batch);publish()
                emit({'pieces_embedded':embedded,'of':embedded+db.execute('SELECT count(*) FROM pieces WHERE vector IS NULL').fetchone()[0]})
    emit({'files_found':len(sources),'files_to_read':len(changed),'index_bytes':core.disk_size(base)})
    try:
        # Deletions reclaim physical pages on commit, across restarts and upgrades.
        pending_paths={row[0] for row in db.execute('SELECT path FROM pending_files')}
        for path in (set(known)|pending_paths)-set(before):budget.remove(path)
        finish_pending()
        for app,path in changed:
            guard();name=str(path);size,mtime=before[name]
            # Do not refill the space just reclaimed for a new chat with an
            # older file from the scan's original change list.
            if mtime<=budget.floor:raise Paused('capacity')
            pending=db.execute('SELECT * FROM pending_files WHERE path=?',(name,)).fetchone()
            if pending and (pending['size'],pending['mtime'])!=(size,mtime):
                with budget.storage(),db:
                    db.execute('DELETE FROM staged_messages WHERE file=?',(name,))
                    db.execute('DELETE FROM pending_files WHERE path=?',(name,))
                pending=None
            state=json.loads(pending['state']) if pending else {}
            buffer=[];latest=state;last_offset=state.get('offset',0);last_save=time.monotonic()
            seq=db.execute('SELECT count(*) FROM staged_messages WHERE file=?',(name,)).fetchone()[0]
            def save(current,force=False):
                nonlocal latest,last_offset,last_save,seq
                latest=current
                expired=deadline is not None and time.monotonic()>=deadline
                if force or expired or len(buffer)>=128 or current['offset']-last_offset>=8_000_000 or time.monotonic()-last_save>=.25:
                    def commit():
                        db.executemany('INSERT INTO staged_messages VALUES(?,?,?,?,?,?)',[(name,seq+i,m['line'],core.mask(m['date']),m['role'],m['text']) for i,m in enumerate(buffer)])
                        private=dict(current,meta={k:core.mask(str(v)) for k,v in current['meta'].items()},
                                     last=[core.mask(v) if isinstance(v,str) else v for v in current['last']])
                        db.execute('INSERT OR REPLACE INTO pending_files VALUES(?,?,?,?)',(name,size,mtime,_dump(private)))
                    budget.write(commit,mtime)
                    seq+=len(buffer);buffer.clear();last_offset=current['offset'];last_save=time.monotonic()
                guard()
            meta,_,counts=core.parse(path,app,state=state,sink=buffer.append,checkpoint=save)
            save(latest,True)
            # Tokenize before the commit, which other searches may be waiting for.
            messages=db.execute('SELECT role,text FROM staged_messages WHERE file=? ORDER BY seq',(name,)).fetchall()
            pieces=[(first,last,core.digest(chunk),chunk) for first,last,text in core.turns(messages) for chunk in encoder.chunks(text)]
            del messages
            def install():
                db.execute('DELETE FROM files WHERE path=?',(name,))
                db.execute('INSERT INTO files VALUES(?,?,?,?,?,?,?,?,?,?)',(name,app,meta['chat'],meta['parent'],meta['title'],meta['project'],meta['date'],size,mtime,_dump(dict(counts))))
                db.execute('INSERT INTO messages SELECT file,seq,line,date,role,text FROM staged_messages WHERE file=? ORDER BY seq',(name,))
                for first,last,h,chunk in pieces:
                    db.execute('INSERT OR IGNORE INTO pieces(hash,text) VALUES(?,?)',(h,chunk))
                    pid=db.execute('SELECT id FROM pieces WHERE hash=?',(h,)).fetchone()[0]
                    db.execute('INSERT OR IGNORE INTO refs VALUES(?,?,?,?)',(pid,name,first,last))
                db.execute('DELETE FROM pieces WHERE id NOT IN (SELECT piece FROM refs)')
                db.execute('DELETE FROM staged_messages WHERE file=?',(name,))
                db.execute('DELETE FROM pending_files WHERE path=?',(name,))
            budget.write(install,mtime)
            read+=1;emit({'files_read':read,'of':len(changed)})
            finish_pending();publish()
        finish_pending()
    except Paused as stopped:reason=stopped.reason
    complete=db.execute('SELECT count(*) FROM files').fetchone()[0]
    ready=db.execute('SELECT count(DISTINCT file) FROM refs r JOIN pieces p ON p.id=r.piece'+(' WHERE p.vector IS NOT NULL' if embed else '')).fetchone()[0]
    note=None
    prefix=f'{ready:,} of {len(sources):,} newest chats searchable; {complete:,} chats scanned.'
    if reason=='time':
        pending=db.execute('SELECT size,state FROM pending_files LIMIT 1').fetchone()
        partial=f" Current chat: {json.loads(pending['state']).get('offset',0):,} of {pending['size']:,} bytes read." if pending else ''
        duration=max(1,round(time_budget or 1));unit='second' if duration==1 else 'seconds'
        note=prefix+partial+f' Update paused after about {duration} {unit}. Search again to continue exact-word updates; run ftc scan or refresh() in Python to finish search by meaning.'
    elif reason=='capacity':note=prefix+f' Index storage limit reached ({core.LIMIT/1e6:g} MB including temporary database files). Oldest indexed chats are removed first. Remaining chats are paused until space is reclaimed, the limit changes, or new chats arrive.'
    elif reason=='space':note=prefix+' Low disk space: indexing paused; saved matches remain available. Free disk space, then refresh or search again.'
    elif budget.evicted:note=prefix+' Oldest indexed chats were removed to leave room for newer chats.'
    result={'signature':signature,'limit':core.LIMIT,'reason':reason,'note':note,'embed':embed,'searchable_chats':ready,'files_found':len(sources),
            'files_read':read,'files_completed':complete,'files_deleted':len(set(known)-set(before)), 'chats_evicted':budget.evicted,
            'seconds':time.monotonic()-started,'index_bytes':core.disk_size(base),'retry_free':budget.space_needed(),
            'pieces_kept':db.execute('SELECT count(*) FROM pieces').fetchone()[0]}
    # Leave control-page headroom even at the storage ceiling. Low-space stops
    # occur with a reserve left, so this small durable marker can still be saved.
    # A busy disk only delays this note; the chats above are already committed.
    with contextlib.suppress(Paused):
        with budget.storage(),db:db.execute('INSERT OR REPLACE INTO scan_status VALUES(1,?)',(_dump(result),))
    result['index_bytes']=core.disk_size(base)
    publish()
    if note:emit({'note':note})
    return result

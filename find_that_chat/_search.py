import json, re, time
if __package__:
    from .core import connect
else:
    from core import connect

class Search:
    def __init__(self, encoder, root, *, selected=None):
        self.encoder, self.root = encoder, root
        self.selected=selected
        self.parents={}
        self.ids=[]
        self.vectors=None
        self.ready=False
        if not (root/'index.sqlite3').exists():return
        db=connect(root,readonly=True)
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'pieces','files','refs','messages','words'} <= tables:
            db.close();return
        self.ready=True
        if encoder is not None:
            import numpy as np
            rows=db.execute('SELECT id,vector FROM pieces WHERE vector IS NOT NULL ORDER BY id').fetchall()
            self.ids=np.array([r['id'] for r in rows])
            self.vectors=np.stack([np.frombuffer(r['vector'],dtype=np.float32) for r in rows]) if rows else np.zeros((0,512),dtype=np.float32)
        else:
            self.ids=[]
        self.parents={r['chat']:r['parent'] for r in db.execute('SELECT chat,parent FROM files WHERE parent!=""')}
        db.close()
    def group(self, chat):
        seen=set()
        while chat in self.parents and chat not in seen:
            seen.add(chat);chat=self.parents[chat]
        return chat
    def run(self, query, method='embed', filters=None, limit=5):
        start=time.perf_counter()
        selected=self.selected
        if not self.ready or not (self.root/'index.sqlite3').exists():return [],0.0
        db=connect(self.root,readonly=True); filters=filters or {}
        if method=='embed':
            import numpy as np
            scores=np.einsum('ij,j->i', self.vectors, self.encoder.encode([query],'query')[0])
            ranked=[(int(self.ids[i]),float(scores[i])) for i in np.argsort(-scores,kind='stable')]
        else:
            words=list(dict.fromkeys(re.findall(r'\w+',query.lower())))
            expr=' OR '.join('"'+w.replace('"','""')+'"' for w in words)
            ranked=[(r[0],-r[1]) for r in db.execute('SELECT rowid,bm25(words) AS score FROM words WHERE words MATCH ? ORDER BY score',(expr,))] if expr else []
        out=[]; groups=set()
        for pid,score in ranked:
            rows=db.execute('''SELECT f.*,r.seq,r.endseq,p.text,m.line,m.date AS match_date FROM refs r JOIN files f ON f.path=r.file JOIN pieces p ON p.id=r.piece LEFT JOIN messages m ON m.file=r.file AND m.seq=r.seq WHERE r.piece=? ORDER BY f.date,f.path''',(pid,)).fetchall()
            for r in rows:
                # Expiry/deletion changes selection immediately, without a
                # meaning re-index. Scores and ordering of selected rows stay
                # exactly the same. None preserves saved-index internal usage.
                if selected is not None and r['path'] not in selected:continue
                if filters.get('app') and r['app']!=filters['app']: continue
                if filters.get('project') and filters['project']!=r['project']: continue
                date=(r['match_date'] or r['date'])[:10]
                if filters.get('after') and date<filters['after']: continue
                if filters.get('before') and date>filters['before']: continue
                group=r['app']+':'+self.group(r['chat'])
                if group in groups: break
                groups.add(group)
                out.append(dict(id=group, app=r['app'],chat=r['chat'],parent=r['parent'],title=r['title'],project=r['project'],date=date, file=r['path'],line=r['line'],piece=pid,seq=r['seq'],endseq=r['endseq'],text=r['text']))
                break
            if len(out)==limit: break
        db.close()
        return out,round((time.perf_counter()-start)*1000,2)
    def context(self,piece,chat):
        db=connect(self.root,readonly=True)
        ref=db.execute('SELECT r.* FROM refs r JOIN files f ON f.path=r.file WHERE r.piece=? AND f.chat=? LIMIT 1',(piece,chat)).fetchone()
        if not ref: db.close(); return []
        rows=db.execute('SELECT seq,line,date,role,text FROM messages WHERE file=? AND seq BETWEEN ? AND ? ORDER BY seq',(ref['file'],max(0,ref['seq']-2),ref['endseq']+2)).fetchall()
        db.close()
        return [dict(r,match=ref['seq']<=r['seq']<=ref['endseq']) for r in rows]

    def parent_context(self, chat, app, offset=0):
        db=connect(self.root,readonly=True)
        child=db.execute('SELECT parent FROM files WHERE chat=? AND app=? AND parent!="" LIMIT 1',(chat,app)).fetchone()
        if not child: db.close(); return {'messages':[], 'more':False}
        parent=db.execute('SELECT path,chat FROM files WHERE chat=? AND app=? LIMIT 1',(child['parent'],app)).fetchone()
        if not parent: db.close(); return {'messages':[], 'more':False}
        rows=db.execute('SELECT seq,line,date,role,text FROM messages WHERE file=? ORDER BY seq LIMIT 21 OFFSET ?',(parent['path'],offset)).fetchall()
        db.close()
        return {'messages':[dict(r,match=False) for r in rows[:20]],'more':len(rows)>20,'chat':parent['chat']}


class KeywordChunks:
    """Bounded text pieces without a tokenizer, model, or network access."""
    def chunks(self, text):
        for start in range(0, len(text), 3600):
            yield text[start:start+4000]

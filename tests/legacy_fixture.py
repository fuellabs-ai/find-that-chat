"""Build an invented legacy schema/index for upgrade tests, without raw-size limits."""
import json

from find_that_chat import core


def build(encoder, sources, root):
    """Create the original schema, non-vacuum layout and saved local vectors."""
    db=core.connect(root)
    try:
        db.execute('PRAGMA auto_vacuum=NONE');db.execute('VACUUM')
        for app,path in sorted(sources,key=lambda item:item[1].stat().st_mtime_ns,reverse=True):
            meta,messages,counts=core.parse(path,app);st=path.stat();name=str(path)
            with db:
                db.execute('INSERT INTO files VALUES(?,?,?,?,?,?,?,?,?,?)',
                           (name,app,meta['chat'],meta['parent'],meta['title'],meta['project'],meta['date'],st.st_size,st.st_mtime_ns,json.dumps(dict(counts))))
                db.executemany('INSERT INTO messages VALUES(?,?,?,?,?,?)',[(name,i,m['line'],m['date'],m['role'],m['text']) for i,m in enumerate(messages)])
                for first,last,text in core.turns(messages):
                    for chunk in encoder.chunks(text):
                        digest=core.digest(chunk)
                        db.execute('INSERT OR IGNORE INTO pieces(hash,text) VALUES(?,?)',(digest,chunk))
                        pid=db.execute('SELECT id FROM pieces WHERE hash=?',(digest,)).fetchone()[0]
                        db.execute('INSERT OR IGNORE INTO refs VALUES(?,?,?,?)',(pid,name,first,last))
        while True:
            rows=db.execute('SELECT id,text FROM pieces WHERE vector IS NULL ORDER BY id LIMIT 96').fetchall()
            if not rows:break
            rows=sorted(rows,key=lambda row:len(row['text']))
            for offset in range(0,len(rows),8):
                batch=rows[offset:offset+8];vectors=encoder.encode([row['text'] for row in batch])
                with db:db.executemany('UPDATE pieces SET vector=? WHERE id=?',[(v.tobytes(),row['id']) for v,row in zip(vectors,batch)])
    finally:db.close()

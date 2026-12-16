"""Coverage gate for auto search, independent of ranking and result filters."""
import json

from .core import atomic, connect
from .download import MANIFEST
from .errors import FindThatChatError
from ._indexing import saved_status

# Read-only callers can remember an observed transition without writing files.
_OBSERVED = set()


def _identity(root):
    path=root/'index.sqlite3'
    if not path.exists() or path.is_symlink():return None
    stat=path.stat()
    return [stat.st_dev,stat.st_ino,[item['sha256'] for item in MANIFEST['files']]]


def _coverage(root, selected, meaning):
    path=root/'index.sqlite3'
    if path.is_symlink():raise FindThatChatError('Index files cannot be symlinks')
    if not path.exists():return set()
    db=connect(root,readonly=True)
    try:
        tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'files','refs','pieces'}<=tables:return set()
        rows=db.execute('''SELECT f.path,f.size,f.mtime,count(r.piece) pieces,
            sum(CASE WHEN r.piece IS NOT NULL AND p.vector IS NULL THEN 1 ELSE 0 END) missing
            FROM files f LEFT JOIN refs r ON r.file=f.path LEFT JOIN pieces p ON p.id=r.piece
            GROUP BY f.path''')
        return {row['path'] for row in rows if selected.get(row['path'])==(row['size'],row['mtime'])
                and (row['missing']==0 if meaning else row['pieces']>0)}
    finally:db.close()


def state(root, sources, *, commit=False):
    """Return actual mode/readiness; commit a transition only while owning the writer lock.

    Empty parsed chats count as scanned, since there is nothing to embed. At
    capacity, compare fully embedded word-covered chats, rather than two unrelated
    counts. A transition is remembered separately for recent and older history.
    """
    selected={}
    for _,path in sources:
        try:st=path.stat();selected[str(path)]=(st.st_size,st.st_mtime_ns)
        except FileNotFoundError:continue
    identity=_identity(root)
    policy='older' if (root/'include-older').exists() else 'recent'
    key=(str(root),policy,json.dumps(identity))
    marker=root/'auto-ready.json'
    if marker.is_symlink() or (root/'index.sqlite3').is_symlink():
        raise FindThatChatError('Index files cannot be symlinks')
    try:choices=json.loads(marker.read_text())
    except (OSError,ValueError):choices={}
    latched=identity is not None and (choices.get(policy)==identity or key in _OBSERVED)
    complete=_coverage(root,selected,True)
    capacity=saved_status(root).get('reason')=='capacity' or saved_status(root/'keyword').get('reason')=='capacity'
    target=set(selected)
    if capacity:target=_coverage(root/'keyword',selected,False)
    covered=len(complete & target)
    ready=bool(selected) and ((bool(target) and covered*100>=95*len(target)) or (capacity and not target and bool(complete)))
    if ready and identity is not None:
        _OBSERVED.add(key)
        if commit and choices.get(policy)!=identity:
            choices[policy]=identity
            atomic(marker,choices)
        latched=True
    percent=min(100,covered*100//len(target)) if target else (100 if complete and capacity else 0)
    mode='meaning' if latched else 'words'
    note=None
    if mode=='words':
        note=f'Searched by exact words. Search by meaning is {percent}% ready. Leave find-that-chat open to finish.'
        if capacity:note+=' Readiness is compared with exact-word coverage because the index storage limit was reached.'
    return dict(mode=mode,note=note,percent=percent,covered=covered,total=len(target),capacity=capacity)

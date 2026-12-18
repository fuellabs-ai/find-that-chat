"""One verified model download. Never reads chats. Partial files survive interruption."""
import hashlib, json, os, re, shutil, time, threading, urllib.error, urllib.request
from pathlib import Path
from urllib.parse import urlsplit
from . import __version__
from .errors import FindThatChatError
from .core import atomic, private_open

MANIFEST = json.loads((Path(__file__).parent/'model_files.json').read_text())
INSTALL_COMMAND = f'uv tool install --python 3.12 "git+https://github.com/fuellabs-ai/find-that-chat@v{__version__}"'
CACHE = Path.home()/'.cache/find-that-chat/model-v1'
SCAN_NOTICE = 'The first scan for search by meaning can take an hour or more if you have a lot of chats. Exact-word search works while it runs, and you can stop and continue later.'

SetupError = FindThatChatError

class DownloadCancelled(SetupError):
    pass

def safe_cache(cache):
    if any(p.is_symlink() and not (str(p) in ('/tmp','/var') and p.resolve()==Path('/private'+str(p))) for p in [cache, *cache.parents]):
        raise SetupError('Model cache cannot use symlinks.')

_VERIFIED = {}
_VERIFY_LOCK = threading.Lock()

def model_stamp(cache=CACHE):
    """Cheap identity check; replacements, deletions and in-place edits invalidate it."""
    safe_cache(cache)
    stamps=[]
    for item in MANIFEST['files']:
        path=cache/item['name']
        try:st=path.lstat()
        except FileNotFoundError:return None
        import stat
        if not stat.S_ISREG(st.st_mode) or st.st_size!=item['size']:return None
        stamps.append((item['name'],item['sha256'],st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns))
    return tuple(stamps)

def cached_model(cache=CACHE):
    """Hash once per process; subsequently validate local file identities only."""
    with _VERIFY_LOCK:
        stamp=model_stamp(cache);key=str(cache)
        if stamp is None:
            _VERIFIED.pop(key,None);return False
        if _VERIFIED.get(key)==stamp:return True
        if not all(filehash(cache/item['name'])==item['sha256'] for item in MANIFEST['files']):
            _VERIFIED.pop(key,None);return False
        if model_stamp(cache)!=stamp:return False
        _VERIFIED[key]=stamp;return True

def remove_model(cache=CACHE):
    """Remove only this tool's model and partial downloads, never source chats."""
    safe_cache(cache)
    names={item['name'] for item in MANIFEST['files']} | {'hobbylm_embed_140m.fp32.onnx','hobbylm_embed_140m.fp16.onnx'}
    for name in names:
        target=cache/name
        for candidate in (target,target.with_suffix(target.suffix+'.part')):
            if candidate.is_symlink():raise SetupError('Model cache cannot use symlinks.')
            candidate.unlink(missing_ok=True)
    if cache.exists() and not any(cache.iterdir()):cache.rmdir()

def model_base_url():
    override=os.environ.get('FIND_THAT_CHAT_MODEL_URL')
    if override:
        parsed=urlsplit(override)
        if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','::1'):
            raise SetupError('Review downloads require a loopback HTTP model host.')
        return override.rstrip('/')+'/'
    repository=MANIFEST.get('repository')
    tag=MANIFEST.get('release_tag')
    if not isinstance(repository,str) or not re.fullmatch(r'[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+',repository):
        raise SetupError('Model download requires a valid GitHub repository. Keyword search is available.')
    if not isinstance(tag,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*',tag) or '..' in tag or tag.endswith(('.', '.lock')):
        raise SetupError('Model download requires a valid GitHub release tag. Keyword search is available.')
    return f"https://github.com/{repository}/releases/download/{tag}/"

class ModelRedirects(urllib.request.HTTPRedirectHandler):
    """Check every hop before following it, including GitHub's asset redirect."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        destination=urlsplit(newurl)
        local=urlsplit(req.full_url)
        loopback=local.scheme=='http' and local.hostname in ('127.0.0.1','::1') and destination.scheme=='http' and destination.hostname in ('127.0.0.1','::1')
        if destination.scheme!='https' and not loopback:
            raise SetupError('Unsafe model redirect refused.')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def prepare_index(root):
    """Invalidate old vectors before changing precision; never mix model versions."""
    if __package__:
        from .core import connect
    else:
        from core import connect
    model=next(item for item in MANIFEST['files'] if item['name'].endswith('.onnx'))
    identity={'model_sha256':model['sha256'],'tokenizer_sha256':next(item['sha256'] for item in MANIFEST['files'] if item['name']=='tokenizer.json')}
    marker=root/'embedding-model.json'
    try:previous=json.loads(marker.read_text())
    except (OSError,ValueError):previous=None
    if previous==identity:return
    if (root/'test-state.json').exists():raise SetupError('The human test index is frozen. Keep its model and index unchanged.')
    db=connect(root)
    with db:db.execute('UPDATE pieces SET vector=NULL')
    db.close()
    atomic(marker,identity)

def filehash(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''): h.update(block)
    return h.hexdigest()

def check_space(path, needed):
    while not path.exists(): path = path.parent
    if shutil.disk_usage(path).free < needed + 150_000_000:
        raise SetupError(f'Low disk space. Free at least {(needed+150_000_000)/1e6:.0f} MB, then run {INSTALL_COMMAND} again.')

def ensure_model(cache=CACHE, progress=None, cancel=None):
    def checkpoint():
        if cancel is not None and cancel.is_set():raise DownloadCancelled('Download cancelled. Keyword search is still available. Resume when you choose.')
    checkpoint()
    if cached_model(cache):return cache
    base = model_base_url()
    u = urlsplit(base)
    if u.scheme != 'https' and not (u.scheme == 'http' and u.hostname in ('127.0.0.1','::1')):
        raise SetupError('Model downloads require HTTPS (or loopback HTTP for local testing).')
    # Refuse symlinks, including parent directories, before creating or replacing files.
    if any(p.is_symlink() and not (str(p) in ('/tmp','/var') and p.resolve()==Path('/private'+str(p))) for p in [cache, *cache.parents]): raise SetupError('Model cache cannot use symlinks.')
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    cache.chmod(0o700)
    for item in MANIFEST['files']:
        checkpoint()
        target = cache/item['name']; part = target.with_suffix(target.suffix+'.part')
        if target.is_symlink() or part.is_symlink(): raise SetupError('Model cache cannot use symlinks.')
        if target.exists() and target.stat().st_size == item['size'] and filehash(target) == item['sha256']: continue
        if target.exists(): target.unlink()
        offset = part.stat().st_size if part.exists() else 0
        if offset > item['size']: part.unlink(); offset = 0
        check_space(cache, item['size']-offset)
        started = time.monotonic(); initial = offset
        def report(n):
            checkpoint()
            elapsed = max(time.monotonic()-started, .001)
            rate = (n-initial)/elapsed
            event = {'state':'downloading','label':f"Downloading {item['name']}: {n/1e6:.1f} / {item['size']/1e6:.1f} MB",'done':n,'total':item['size'],'eta_seconds':round((item['size']-n)/rate) if rate else None}
            if progress: progress(event)
        if offset == item['size'] and filehash(part) == item['sha256']:
            part.replace(target); continue
        request = urllib.request.Request(base+item['name'],headers={'Range':f'bytes={offset}-','Accept-Encoding':'identity'} if offset else {'Accept-Encoding':'identity'})
        report(offset)
        try:
            with urllib.request.build_opener(ModelRedirects()).open(request, timeout=20) as response:
                final = urlsplit(response.url)
                if final.scheme != 'https' and not (final.scheme == 'http' and final.hostname in ('127.0.0.1','::1')): raise SetupError('Unsafe model redirect refused.')
                if response.status == 206:
                    if not response.headers.get('Content-Range','').startswith(f'bytes {offset}-'): raise SetupError('Download range mismatch. Choose Resume to retry.')
                else: offset = 0; initial = 0
                with private_open(part,'ab' if offset else 'wb') as f:
                    last = 0
                    while True:
                        checkpoint()
                        block=response.read(64*1024)
                        if not block:break
                        offset += len(block)
                        if offset > item['size']: raise SetupError('Model download exceeded its expected size.')
                        f.write(block)
                        if time.monotonic()-last > .3: report(offset); last=time.monotonic()
                    f.flush(); os.fsync(f.fileno())
            checkpoint()
            if offset != item['size']: raise SetupError('Download interrupted. Keyword search is still available. Choose Resume to continue.')
            if filehash(part) != item['sha256']:
                part.unlink(); raise SetupError('Model checksum failed. Choose Resume to download a fresh copy.')
            part.chmod(0o600); part.replace(target); report(offset)
        except KeyboardInterrupt:
            raise SetupError(f'Download interrupted. Run {INSTALL_COMMAND} again to resume.') from None
        except (OSError, urllib.error.URLError) as error:
            if isinstance(error, OSError) and error.errno == 28: raise SetupError('Low disk space. Free space, then choose Resume to continue the download.') from None
            message = 'Download interrupted. Keyword search is still available. Choose Resume to continue.' if part.exists() and part.stat().st_size else 'Model host unavailable. Keyword search is still available. Choose Resume when connected.'
            raise SetupError(message) from None
    return cache

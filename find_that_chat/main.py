"""Start local keyword search immediately. Model networking requires a UI action."""
import argparse, json, os, socket, sys, threading, time
from pathlib import Path
if __package__:
    from .core import ROOT, Encoder, index, secure_root, connect, discover, delete_index
    from .download import ensure_model, SetupError, DownloadCancelled, MANIFEST, CACHE, INSTALL_COMMAND, cached_model, remove_model, prepare_index
    from ._search import Search, KeywordChunks
    from .server import serve, atomic
    from .progress import ProgressWriter, update as apply_event
else:
    from core import ROOT, Encoder, index, secure_root, connect, discover, delete_index
    from download import ensure_model, SetupError, DownloadCancelled, MANIFEST, CACHE, INSTALL_COMMAND, cached_model, remove_model, prepare_index
    from _search import Search, KeywordChunks
    from server import serve, atomic
    from progress import ProgressWriter, update as apply_event

from . import __version__ as VERSION
from .core import private_open
from .errors import error_message

DOWNLOAD_NETWORK=threading.local()

def network_guard():
    original=socket.socket.connect
    def connect(sock,address):
        if sock.family in (socket.AF_INET,socket.AF_INET6) and address[0] not in ('127.0.0.1','::1') and not getattr(DOWNLOAD_NETWORK,'allowed',False):raise OSError('Outbound networking disabled')
        return original(sock,address)
    socket.socket.connect=connect
    original_ex=socket.socket.connect_ex
    def connect_ex(sock,address):
        if sock.family in (socket.AF_INET,socket.AF_INET6) and address[0] not in ('127.0.0.1','::1') and not getattr(DOWNLOAD_NETWORK,'allowed',False):return 13
        return original_ex(sock,address)
    socket.socket.connect_ex=connect_ex
    def audit(event,args):
        if event=='socket.getaddrinfo' and args[0] not in ('127.0.0.1','::1',None) and not getattr(DOWNLOAD_NETWORK,'allowed',False):raise OSError('DNS disabled')
        if event=='socket.connect' and args[0].family in (socket.AF_INET,socket.AF_INET6) and args[1][0] not in ('127.0.0.1','::1') and not getattr(DOWNLOAD_NETWORK,'allowed',False):raise OSError('Outbound networking disabled')
    sys.addaudithook(audit)

class Indexer:
    """Independent keyword watcher and explicitly enabled semantic worker."""
    def __init__(self, runtime):
        self.root=ROOT; self.runtime=runtime; self.gate=threading.Event(); self.gate.set(); self.stop=threading.Event()
        self.cancel=threading.Event(); self.model_thread=None; self.model_lock=threading.Lock()
        self.remove_pending=False; self.older=(self.root/'include-older').exists(); self.encoder=None
        self.keyword_root=self.root/'keyword'; self.keyword=None; self.semantic=None
        self.preferences=self.root/'search-mode.json'
        try:preferences=json.loads(self.preferences.read_text())
        except (OSError,ValueError):preferences={}
        # An explicit local model download also opts a new API/terminal user
        # into finishing that scan on the page. Preserve an explicit UI cancel.
        try:available=cached_model() if 'meaning' not in preferences else False
        except SetupError:available=False
        self.cached_resume=available
        self.enabled=preferences.get('meaning') is True or available
        self.selected='keyword' if preferences.get('selection')=='keyword' else 'embed'
        try:
            import math
            rate=float(json.loads((self.root/'scan-rate.json').read_text())['files_per_second'])
            if math.isfinite(rate) and rate>0:runtime['files_per_second']=rate
        except (OSError,ValueError,KeyError,TypeError):pass
        partial=any((CACHE/(item['name']+'.part')).is_file() for item in MANIFEST['files'])
        runtime.update(mode='keyword',meaning_available=False,model_state='cancelled' if partial else 'off',model_label='Download paused. Keyword search is available. Resume when you choose.' if partial else '',model_mb=round(sum(x['size'] for x in MANIFEST['files'])/1e6),older_enabled=self.older,older_count=0,older_eta_seconds=None,chat_count=0)
    def remember(self, enabled, selection=None):
        self.enabled=enabled
        if selection is not None:self.selected=selection
        atomic(self.preferences,{'meaning':enabled,'selection':self.selected})
    def keyword_mode(self):
        self.runtime.update(mode='keyword',search=self.keyword,searchable=self.keyword is not None,meaning_available=False)
    def ready_label(self):
        from ._indexing import saved_status
        root=self.root if self.runtime.get('mode')=='embed' else self.keyword_root
        status=saved_status(root)
        last=self.runtime.get('_meaning_result',{}) if self.runtime.get('mode')=='embed' else self.runtime.get('last_run',{})
        note=last.get('note') if last.get('reason')=='space' and status.get('reason')!='space' else status.get('note') or last.get('note')
        total=status.get('files_found',self.runtime.get('chat_count',0)+(self.runtime.get('older_count',0) if self.older else 0))
        return note or ('Search ready. New and changed chats are added automatically.' if total else 'No chats found. Open a Claude Code or Codex conversation on this laptop, then come back. Website and app chats cannot be found.')
    def action(self, name):
        if name=='pause':
            self.gate.clear(); self.runtime.update(state='pausing',label='Pausing after the current batch is saved…')
        elif name=='resume':self.gate.set(); self.runtime.update(state='indexing',label='Resuming the scan…')
        elif name=='older':
            (self.root/'include-older').touch(mode=0o600);self.older=True;self.runtime.update(older_enabled=True);self.gate.set()
        elif name in ('use-embed','use-keyword'):
            with self.model_lock:
                if not self.runtime.get('meaning_available') or self.semantic is None:return {'accepted':False,'mode':self.runtime['mode']}
                mode='embed' if name=='use-embed' else 'keyword'
                self.remember(True,mode)
                self.runtime.update(mode=mode,search=self.semantic if mode=='embed' else self.keyword)
                self.runtime['label']=self.ready_label()
            return {'accepted':True,'mode':mode}
        elif name=='enable-model':return self.start_model(True)
        elif name in ('cancel-model','remove-model'):
            with self.model_lock:
                self.remember(False,'embed');self.cancel.set();self.keyword_mode()
                self.remove_pending=name=='remove-model'
                if self.model_thread and self.model_thread.is_alive():
                    self.runtime.update(model_state='removing' if self.remove_pending else 'cancelling',model_label='Stopping model work. Keyword search is available.')
                elif self.remove_pending:self.finish_remove()
                else:self.runtime.update(model_state='cancelled',model_label='Cancelled. Keyword search is available. Resume when you choose.')
        return {'accepted':True}
    def finish_remove(self):
        remove_model();self.encoder=None;self.semantic=None;self.remove_pending=False
        self.runtime.update(model_state='off',model_label='Model removed. Your chats were kept.',model_done=0,model_total=0)
    def checkpoint(self):
        if not self.gate.is_set():self.runtime.update(state='paused',label='Scan paused. Search the chats already added, or resume below.')
        while not self.gate.wait(.2):
            if self.stop.is_set():raise DownloadCancelled('Stopping scan')
        if self.stop.is_set():raise DownloadCancelled('Stopping scan')
        if self.runtime['state']=='paused':self.runtime['state']='indexing'
    def sources(self):
        from .api import source_groups
        recent,older=source_groups()
        speed=self.runtime.get('files_per_second')
        self.runtime.update(chat_count=len(recent),older_count=len(older),older_eta_seconds=round(len(older)/speed) if speed else None)
        return recent+older if self.older else recent
    def fingerprint(self,sources):
        out=[]
        for app,p in sources:
            try:out.append((app,str(p),p.stat().st_size,p.stat().st_mtime_ns))
            except FileNotFoundError:continue
        return out
    def start_model(self, allow_download):
        with self.model_lock:
            if self.model_thread and self.model_thread.is_alive():return {'accepted':False}
            self.cancel.clear();self.remove_pending=False
            self.runtime.update(model_state='checking',model_label='Checking saved model files…')
            self.model_thread=threading.Thread(target=self.model_worker,args=(allow_download,),daemon=True)
            self.model_thread.start()
        return {'accepted':True}
    def model_worker(self, allow_download):
        try:
            if not allow_download and not cached_model():
                raise SetupError('Saved model is missing or damaged. Keyword search is available. Choose Resume to download it.')
            if allow_download:
                def progress(event):
                    self.runtime.update(model_state=event['state'],model_label=event['label'],model_done=event['done'],model_total=event['total'])
                DOWNLOAD_NETWORK.allowed=True
                try:cache=ensure_model(progress=progress,cancel=self.cancel)
                finally:DOWNLOAD_NETWORK.allowed=False
            else:cache=CACHE
            if self.cancel.is_set() or self.stop.is_set():raise DownloadCancelled('Cancelled')
            prepare_index(self.root)
            encoder=Encoder(cache)
            def checkpoint():
                if self.cancel.is_set() or self.stop.is_set():raise DownloadCancelled('Cancelled')
                while not self.gate.wait(.2):
                    if self.cancel.is_set() or self.stop.is_set():raise DownloadCancelled('Cancelled')
            self.runtime.update(model_state='scanning',model_label='Adding chats to search by meaning. Keyword search is available.',model_done=0,model_total=0)
            def publish(**kwargs):
                checkpoint()
                snapshot=Search(encoder,self.root)
                with self.model_lock:
                    self.semantic=snapshot
                    if self.runtime['mode']=='embed':self.runtime['search']=snapshot
            scan_state={'scan_started':time.monotonic()}
            def progress(event):
                apply_event(scan_state,event)
                self.runtime.update(model_label=scan_state.get('label','Adding chats to search by meaning. Keyword search is available.'),model_done=scan_state.get('done',0),model_total=scan_state.get('total',0))
            result=index(encoder,self.sources(),self.root,on_publish=publish,checkpoint=checkpoint,progress=progress)
            from ._readiness import state as auto_state
            auto_state(self.root,self.sources(),commit=True)
            with self.model_lock:
                if self.cancel.is_set() or self.stop.is_set():raise DownloadCancelled('Cancelled')
                self.encoder=encoder;self.remember(True)
                self.runtime.update(search=self.semantic if self.selected=='embed' else self.keyword,mode=self.selected,meaning_available=True,searchable=True,model_state='ready',model_label=result.get('note') or 'Search by meaning is ready.')
                self.runtime['_meaning_result']=result
                self.runtime['label']=self.ready_label()
        except DownloadCancelled:
            self.keyword_mode();self.runtime.update(model_state='cancelled',model_label='Cancelled. Keyword search is available. Resume when you choose.')
        except Exception as error:
            self.keyword_mode();self.runtime.update(model_state='error',model_label=error_message(error))
        finally:
            with self.model_lock:
                if self.remove_pending:
                    try:self.finish_remove()
                    except SetupError as error:self.runtime.update(model_state='error',model_label=str(error))
                elif self.cancel.is_set():
                    self.keyword_mode();self.runtime.update(model_state='cancelled',model_label='Cancelled. Keyword search is available. Resume when you choose.')
    def run(self, once=False, serve_only=False):
        self.keyword=Search(None,self.keyword_root);self.keyword_mode();last=None;restored=False
        def publish(**kwargs):
            snapshot=Search(None,self.keyword_root)
            with self.model_lock:
                self.keyword=snapshot
                if self.runtime['mode']=='keyword':self.runtime['search']=snapshot
            self.runtime.update(searchable=True,published_vectors=time.monotonic_ns())
        while not self.stop.is_set():
            self.checkpoint();sources=self.sources();fingerprint=self.fingerprint(sources)
            previous=self.runtime.get('last_run',{})
            import shutil
            reclaimed=previous.get('reason')=='space' and shutil.disk_usage(self.root).free>=previous.get('retry_free',150_000_000)
            if not serve_only and (fingerprint!=last or reclaimed):
                self.runtime.update(state='indexing',label=f'Adding {len(sources):,} saved chats to keyword search…',done=0,total=len(sources),eta_seconds=None,scan_started=time.monotonic())
                result=index(KeywordChunks(),sources,self.keyword_root,on_publish=publish,checkpoint=self.checkpoint,embed=False,budget_root=self.root,progress=lambda event:apply_event(self.runtime,event))
                if result.get('files_read'):
                    self.runtime['files_per_second']=result['files_read']/max(result['seconds'],.001)
                    atomic(self.root/'scan-rate.json',{'files_per_second':self.runtime['files_per_second']})
                self.sources();self.runtime.update(last_run=result);last=fingerprint
                if self.enabled and restored:self.start_model(False)
            publish();self.runtime.update(state='ready',label=self.ready_label(),eta_seconds=0)
            if not restored:
                restored=True
                if self.enabled and not (serve_only and self.cached_resume):self.start_model(False)
            if once or serve_only:return
            self.stop.wait(2)

def main():
    from .api import _platform
    _platform()
    if len(sys.argv)>1 and sys.argv[1] in ('search','download-model','remove-model'):
        network_guard()
        from .terminal import main as terminal
        DOWNLOAD_NETWORK.allowed=sys.argv[1]=='download-model'
        try:return terminal(sys.argv[1:])
        finally:DOWNLOAD_NETWORK.allowed=False
    parser=argparse.ArgumentParser(prog=INSTALL_COMMAND,formatter_class=argparse.RawDescriptionHelpFormatter,epilog='Requires uv and git. Run again with: '+INSTALL_COMMAND,description='Find your local Claude Code and Codex chats. Starts with the last 30 days; no exports or uploads.')
    parser.add_argument('--version',action='version',version=f'find-that-chat {VERSION}')
    parser.add_argument('--delete-index',action='store_true',help='Ask before deleting only this tool’s index; keep chats and model')
    parser.add_argument('--no-browser',action='store_true',help='Print the local URL without opening a browser')
    parser.add_argument('--port',type=int,default=8765,help='Preferred loopback port (chooses another if busy)')
    parser.add_argument('--index-only',action='store_true',help='Update recent chats and exit')
    parser.add_argument('--serve-only',action='store_true',help='Search the existing index without scanning')
    parser.add_argument('--test',action='store_true',help='Open the optional local human evaluation')
    parser.add_argument('--search',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args()
    if not 0<=args.port<=65535:parser.error('--port must be between 0 and 65535')
    secure_root()
    import fcntl
    guard=private_open(ROOT/'process.lock')
    try:fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        if args.delete_index:raise SetupError('The tool is running. Close it before deleting its index.')
        try:port=json.loads((ROOT/'instance.json').read_text())['port']
        except (OSError,ValueError,KeyError):raise SetupError('Another instance is starting. Try again in a moment.') from None
        url=f'http://127.0.0.1:{int(port)}/';print(f'Already running: {url}',flush=True)
        if not args.no_browser:
            import webbrowser
            webbrowser.open(url)
        return
    if args.delete_index:
        try:answer=input('Delete only this tool’s local index? Chats and downloaded model stay. [y/N] ')
        except EOFError:answer=''
        if answer.strip().lower() in ('y','yes'):delete_index();print('Index deleted. Your original chats and model were kept.')
        else:print('Kept the index.')
        return
    network_guard()
    runtime={'state':'starting','label':'Preparing your local search…','done':0,'total':0,'searchable':False}
    indexer=Indexer(runtime);runtime['_action']=indexer.action
    if args.index_only:indexer.run(once=True);return
    def worker():
        try:indexer.run(serve_only=args.serve_only)
        except (SetupError,RuntimeError) as error:
            runtime.update(state='error',label=error_message(error))
        except BaseException:runtime.update(state='error',label=f'Indexing interrupted. Run {INSTALL_COMMAND} again to resume. Your saved progress is safe.')
    thread=threading.Thread(target=worker,daemon=True);thread.start()
    try:serve(None,args.port,'/test' if args.test else '/',not args.no_browser,runtime)
    finally:
        indexer.stop.set();indexer.cancel.set();indexer.gate.set();thread.join(timeout=5)
        if indexer.model_thread:indexer.model_thread.join(timeout=5)

def cli():
    try:
        main()
        sys.stdout.flush()
    except KeyboardInterrupt:print('Stopped. Run again to resume saved progress.',file=sys.stderr)
    except BrokenPipeError:
        # Prevent Python's final stdout flush from producing a second traceback.
        with open(os.devnull,'w') as sink:os.dup2(sink.fileno(),sys.stdout.fileno())
    except SetupError as error:print(str(error),file=sys.stderr);raise SystemExit(1)
    except Exception as error:print(error_message(error),file=sys.stderr);raise SystemExit(1)

if __name__=='__main__':cli()

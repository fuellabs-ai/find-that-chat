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

from . import __version__ as VERSION, _locks
from ._indexing import Paused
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
        try:available=cached_model()
        except SetupError:available=False
        self.cached_resume=False
        self.enabled=False
        self.selected='keyword' if preferences.get('selection')=='keyword' else 'embed'
        try:
            import math
            rate=float(json.loads((self.root/'scan-rate.json').read_text())['files_per_second'])
            if math.isfinite(rate) and rate>0:runtime['files_per_second']=rate
        except (OSError,ValueError,KeyError,TypeError):pass
        partial=any((CACHE/(item['name']+'.part')).is_file() for item in MANIFEST['files'])
        runtime.update(mode='keyword',meaning_available=False,model_saved=available,model_state='saved' if available else 'cancelled' if partial else 'off',model_label='Model saved. Start a scan when you choose.' if available else 'Download paused. Keyword search is available. Resume when you choose.' if partial else '',model_mb=round(sum(x['size'] for x in MANIFEST['files'])/1e6),older_enabled=self.older,older_count=0,older_eta_seconds=None,chat_count=0)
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
        return note or ('Search ready. New chats are added to exact-word search automatically.' if total else 'No chats found. Open a Claude Code or Codex conversation on this laptop, then come back. Website and app chats cannot be found.')
    def action(self, name):
        if name=='shutdown':
            self.stop.set();self.cancel.set();self.gate.set()
            if self.model_thread:self.model_thread.join(timeout=5)
            return {'accepted':True}
        if name=='pause':
            self.gate.clear(); self.runtime.update(state='pausing',label='Pausing after the current batch is saved…')
        elif name=='resume':
            self.gate.set(); self.runtime.update(state='indexing',label='Resuming the scan…')
            from . import _scan
            if _scan.status().get('state') in ('stopped','crashed','failed','paused'):_scan.start()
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
        elif name=='scan-model':
            from . import _scan
            result=_scan.start()
            self.runtime.update(model_state='scanning',model_label='Scanning in the background. Exact-word search is available.')
            return {'accepted':True,'scan':result}
        elif name in ('cancel-model','remove-model'):
            from . import _scan
            if _scan.status().get('state') in _scan.ACTIVE:
                _scan.stop()
                if name=='remove-model':return {'accepted':False,'note':'Scan is stopping. Remove the model after it stops.'}
            if name=='cancel-model' and self.runtime.get('meaning_available'):
                with self.model_lock:
                    self.runtime['_paused_job']=_scan.status().get('job')
                    self.runtime.update(model_state='paused',model_label='Scan paused. Saved meaning search is still available.')
                return {'accepted':True}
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
        self.runtime.update(model_state='off',model_saved=False,model_label='Model removed. Your chats were kept.',model_done=0,model_total=0)
    def checkpoint(self):
        if not self.gate.is_set():self.runtime.update(state='paused',label='Scan paused. Search the chats already added, or resume below.')
        while not self.gate.wait(.05):
            # A paused app must not keep exact words from a terminal search.
            if _locks.words_wanted(self.root):raise Paused('yield')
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
                try:
                    from .api import writer_lock
                    with writer_lock() as acquired:
                        if not acquired:raise SetupError('Another scan is running. Search saved matches; download after it stops.')
                        cache=ensure_model(progress=progress,cancel=self.cancel)
                finally:DOWNLOAD_NETWORK.allowed=False
                self.runtime.update(model_saved=True,model_state='saved',model_label='Model saved. Start a meaning scan when you choose.')
                return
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
                    self.runtime['_meaning_search']=snapshot
                    if self.runtime['mode']=='embed':self.runtime['search']=snapshot
            scan_state={'scan_started':time.monotonic()}
            def progress(event):
                apply_event(scan_state,event)
                self.runtime.update(model_label=scan_state.get('label','Adding chats to search by meaning. Keyword search is available.'),model_done=scan_state.get('done',0),model_total=scan_state.get('total',0))
            from .api import writer_lock
            with writer_lock() as acquired:
                if not acquired:
                    self.runtime.update(model_state='saved',model_label='Another scan is running. Exact-word search is available.')
                    return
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
        published=[None];meaning_published=None
        def publish(**kwargs):
            path=self.keyword_root/'index.sqlite3'
            try:stat=path.stat();stamp=(stat.st_size,stat.st_mtime_ns)
            except FileNotFoundError:stamp=None
            if stamp==published[0] and self.keyword is not None:return
            published[0]=stamp
            snapshot=Search(None,self.keyword_root,selected=self.runtime.get('_selected_files'))
            with self.model_lock:
                self.keyword=snapshot
                if self.runtime['mode']=='keyword':self.runtime['search']=snapshot
            self.runtime.update(searchable=snapshot.ready,published_vectors=time.monotonic_ns())
        def refresh_words():
            # A query must see arrivals now, rather than wait for the page's
            # two-second watcher. The scan retains its separate meaning owner.
            from .api import SEARCH_SECONDS, update_words
            update_words(self.sources,time_budget=SEARCH_SECONDS)
            selected={str(path) for _,path in self.sources()}
            self.runtime['_selected_files']=selected
            publish();self.keyword.selected=selected
        if not serve_only:self.runtime['_refresh_words']=refresh_words
        while not self.stop.is_set():
            self.checkpoint();sources=self.sources();fingerprint=self.fingerprint(sources)
            selected={str(path) for _,path in sources};self.runtime['_selected_files']=selected
            self.keyword.selected=selected
            previous=self.runtime.get('last_run',{})
            import shutil
            reclaimed=previous.get('reason')=='space' and shutil.disk_usage(self.root).free>=previous.get('retry_free',150_000_000)
            if not serve_only and (fingerprint!=last or reclaimed):
                self.runtime.update(state='indexing',label=f'Adding {len(sources):,} saved chats to keyword search…',done=0,total=len(sources),eta_seconds=None,scan_started=time.monotonic())
                from .api import update_words
                result=update_words(self.sources,lambda event:apply_event(self.runtime,event),checkpoint=self.checkpoint,on_publish=publish)
                acquired=not result.get('skipped')
                if result.get('files_read'):
                    self.runtime['files_per_second']=result['files_read']/max(result['seconds'],.001)
                    atomic(self.root/'scan-rate.json',{'files_per_second':self.runtime['files_per_second']})
                self.sources();self.runtime.update(last_run=result)
                if acquired:last=fingerprint
            publish();self.runtime.update(state='ready',label=self.ready_label(),eta_seconds=0)
            try:available=cached_model()
            except SetupError:available=False
            if available and not self.runtime.get('model_saved'):self.runtime.update(model_saved=True,model_state='saved')
            elif not available and self.runtime.get('model_saved'):
                self.keyword_mode();self.runtime.update(model_saved=False,model_state='off')
            if self.runtime.get('model_saved'):
                from ._readiness import state as auto_state
                from ._scan import status, ACTIVE
                scan=status();self.runtime['scan']=scan
                if scan.get('state') in ACTIVE:
                    with self.model_lock:
                        if self.runtime.get('_paused_job')==scan.get('job'):
                            self.runtime.update(model_state='paused',model_label='Scan paused. Saved meaning search is still available.')
                        else:self.runtime.update(model_state='scanning',model_label=f"Meaning scan: {scan.get('files_done',0)} chats read; {scan.get('pieces_done',0)} passages embedded.")
                elif scan.get('state') in ('stopped','crashed','paused'):
                    self.runtime.update(model_state='paused',model_label=scan.get('note') or 'Scan paused. Saved progress is safe.')
                elif scan.get('state')=='failed':
                    self.runtime.update(model_state='error',model_label=scan.get('note') or 'Scan stopped. Run ftc scan to continue.')
                elif scan.get('state')=='finished' and self.runtime.get('meaning_available'):
                    self.runtime.update(model_state='ready',model_label='Search by meaning is ready.')
                if not self.runtime.get('meaning_available') and scan.get('state') not in ACTIVE:
                    from .api import _get_encoder,writer_lock
                    with writer_lock() as acquired:
                        info=auto_state(self.root,sources) if acquired else {}
                        if info.get('mode')=='meaning' and (info['covered']>=info['total'] or info['capacity']):
                            self.semantic=Search(_get_encoder(),self.root)
                            self.runtime.update(meaning_available=True,model_state='ready',model_label='Search by meaning is ready.',mode=self.selected,search=self.semantic if self.selected=='embed' else self.keyword)
            if self.runtime.get('meaning_available'):
                path=self.root/'index.sqlite3'
                stat=path.stat();stamp=(stat.st_size,stat.st_mtime_ns)
                if stamp!=meaning_published:
                    from .api import _get_encoder
                    self.semantic=Search(_get_encoder(),self.root);meaning_published=stamp
                    self.runtime['_meaning_search']=self.semantic
                    if self.runtime.get('mode')=='embed':self.runtime['search']=self.semantic
                    self.runtime['published_vectors']=time.monotonic_ns()
                self.semantic.selected=selected
            restored=True
            if once or serve_only:return
            self.stop.wait(2)

def main():
    from .api import _platform
    _platform()
    argv=sys.argv[1:]
    commands=('search','download-model','remove-model','scan')
    if argv and argv[0]=='--':argv=['search',*argv]
    elif argv and not argv[0].startswith('-') and argv[0] not in commands:argv=['search',*argv]
    if argv and argv[0] in commands:
        network_guard()
        from .terminal import main as terminal
        DOWNLOAD_NETWORK.allowed=argv[0]=='download-model'
        try:return terminal(argv)
        finally:DOWNLOAD_NETWORK.allowed=False
    parser=argparse.ArgumentParser(prog='ftc',formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='Commands: search QUESTION, scan [--background | --status | --stop], download-model, remove-model.\nUse ftc scan --help or ftc search --help for command options.\nThe find-that-chat command is an identical alias.',
        description='Find saved Claude Code and Codex conversations. ftc opens the app; ftc "question" searches saved progress. Starts with the last 30 days; no exports or uploads.')
    parser.add_argument('--version',action='version',version=f'find-that-chat {VERSION}')
    parser.add_argument('--delete-index',action='store_true',help='Ask before deleting only this tool’s index; keep chats and model')
    parser.add_argument('--no-browser',action='store_true',help='Print the local URL without opening a browser')
    parser.add_argument('--port',type=int,default=8765,help='Preferred loopback port (chooses another if busy)')
    parser.add_argument('--index-only',action='store_true',help='Update recent chats and exit')
    parser.add_argument('--serve-only',action='store_true',help='Search the existing index without scanning')
    parser.add_argument('--test',action='store_true',help='Open the optional local human evaluation')
    parser.add_argument('--search',action='store_true',help=argparse.SUPPRESS)
    args=parser.parse_args(argv)
    if not 0<=args.port<=65535:parser.error('--port must be between 0 and 65535')
    secure_root()
    import fcntl
    guard=private_open(ROOT/'app.lock','a')
    try:fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        if args.delete_index:raise SetupError('The tool is running. Close it before deleting its index.')
        import urllib.request
        for attempt in range(30):
            try:
                instance=json.loads((ROOT/'instance.json').read_text());port=int(instance['port'])
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/session',timeout=.2) as response:session=json.load(response)
                if session.get('token')!=instance.get('token'):raise ValueError('Different local server')
                break
            except (OSError,ValueError,KeyError):time.sleep(.05)
        else:raise SetupError('The app is still starting. Run ftc again in a moment.') from None
        url=f'http://127.0.0.1:{int(port)}/';print(f'Already running: {url}',flush=True)
        if not args.no_browser:
            import webbrowser
            webbrowser.open(url)
        return
    if args.delete_index:
        from .api import delete_lock
        with delete_lock() as acquired:
            if not acquired:raise SetupError('A scan is running. Run ftc scan --stop before deleting the index.')
            return confirm_delete()

    network_guard()
    runtime={'state':'starting','label':'Preparing your local search…','done':0,'total':0,'searchable':False}
    indexer=Indexer(runtime);runtime['_action']=indexer.action
    if args.index_only:indexer.run(once=True);return
    def worker():
        try:indexer.run(serve_only=args.serve_only)
        except (SetupError,RuntimeError) as error:
            runtime.update(state='error',label=error_message(error))
        except BaseException:runtime.update(state='error',label=f'Indexing interrupted. Run ftc again to resume. Your saved progress is safe.')
    thread=threading.Thread(target=worker,daemon=True);thread.start()
    try:serve(None,args.port,'/test' if args.test else '/',not args.no_browser,runtime)
    finally:
        indexer.stop.set();indexer.cancel.set();indexer.gate.set();thread.join(timeout=5)
        if indexer.model_thread:indexer.model_thread.join(timeout=5)

def confirm_delete():
    try:answer=input('Delete only this tool’s local index? Chats and downloaded model stay. [y/N] ')
    except EOFError:answer=''
    if answer.strip().lower() in ('y','yes'):delete_index();print('Index deleted. Your original chats and model were kept.')
    else:print('Kept the index.')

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

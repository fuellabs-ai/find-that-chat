import argparse, json, os, resource, socket, sys, time
from pathlib import Path
from core import ROOT, MODEL, REVISION, Encoder, index, disk_size, secure_root, align_refs

def network_guard():
    # Deny outbound sockets even if a dependency tries telemetry. Local browser/server traffic only.
    original=socket.socket.connect
    def connect(sock,address):
        if sock.family in (socket.AF_INET,socket.AF_INET6) and address[0] not in ('127.0.0.1','::1'):raise OSError('Outbound networking disabled')
        return original(sock,address)
    socket.socket.connect=connect
    original_ex=socket.socket.connect_ex
    def connect_ex(sock,address):
        if sock.family in (socket.AF_INET,socket.AF_INET6) and address[0] not in ('127.0.0.1','::1'):return 13
        return original_ex(sock,address)
    socket.socket.connect_ex=connect_ex
    def audit(event,args):
        if event=='socket.getaddrinfo' and args[0] not in ('127.0.0.1','::1',None):raise OSError('DNS disabled')
        if event=='socket.connect' and args[0].family in (socket.AF_INET,socket.AF_INET6) and args[1][0] not in ('127.0.0.1','::1'):raise OSError('Outbound networking disabled')
    sys.addaudithook(audit)

def main():
    parser=argparse.ArgumentParser(description='Index private local chats and open local retrieval. No LLM.')
    parser.add_argument('--test',action='store_true',help='Open the optional human test page')
    parser.add_argument('--serve-only',action='store_true',help='Open the existing index without indexing or changing vectors')
    parser.add_argument('--search',action='store_true',help='Open ordinary search')
    parser.add_argument('--index-only',action='store_true')
    parser.add_argument('--no-browser',action='store_true')
    parser.add_argument('--port',type=int,default=8765)
    args=parser.parse_args()
    network_guard();secure_root()
    # Serialize indexers and server instances; releases on Ctrl+C or process exit.
    import fcntl
    guard=(ROOT/'process.lock').open('w')
    try:fcntl.flock(guard,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:
        url=f'http://127.0.0.1:{args.port}'+('/test' if args.test else '/')
        print(json.dumps({'local_url':url,'existing_instance':True}))
        if not args.no_browser:
            import webbrowser
            webbrowser.open(url)
        return
    from search import Search
    from server import serve, atomic
    runtime=None
    def build():
        encoder=Encoder();last_publication=0
        def publish(force=False):
            nonlocal last_publication
            if runtime is None:return
            now=time.monotonic()
            if not force and runtime.get('searchable') and now-last_publication<2:return
            snapshot=Search(encoder,ROOT)
            runtime.update(search=snapshot,searchable=bool(len(snapshot.ids)),published_vectors=len(snapshot.ids))
            last_publication=now
        if runtime is not None:publish(force=True)
        result=index(encoder,on_publish=publish if runtime is not None else None)
        result['excerpt_refs_aligned']=align_refs()
        result['peak_memory_bytes']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if sys.platform=='darwin' else resource.getrusage(resource.RUSAGE_SELF).ru_maxrss*1024
        if not result.get('frozen_for_human_test'):
            history=ROOT/'run-stats.json'
            runs=json.loads(history.read_text()) if history.exists() else []
            runs.append(result);atomic(history,runs)
        print(json.dumps(result),flush=True)
        return Search(encoder,ROOT)
    if args.serve_only:
        serve(Search(Encoder(),ROOT),args.port,'/test' if args.test else '/',not args.no_browser)
    elif args.index_only:build()
    else:
        # Existing index transactions and retrieval stay unchanged. The page observes
        # only the aggregate events the indexer already writes to the terminal.
        import threading
        from progress import ProgressWriter
        runtime={'state':'indexing','label':'Checking source files…','done':0,'total':0}
        original=sys.stdout;sys.stdout=ProgressWriter(original,runtime)
        def worker():
            try:runtime.update(search=build(),state='ready',label='Index ready')
            except BaseException as error:runtime.update(state='error',label='Indexing stopped; text omitted',error_type=type(error).__name__)
        thread=threading.Thread(target=worker,daemon=True);thread.start()
        try:serve(None,args.port,'/test' if args.test else '/',not args.no_browser,runtime)
        finally:sys.stdout=original

if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:print('Stopped. Committed files and vectors are safe; rerun to continue.')
    except Exception as e:
        # Never print exception text/tracebacks: dependencies can include input data.
        print(json.dumps({'error_type':type(e).__name__,'error':'Local operation stopped; no chat text logged. Check model cache, free space and index limit.'}),flush=True)
        sys.exit(1)

"""Validate README commands and archive contents using one disposable env at a time.

Usage: python tests/validate_release.py --uv /path/to/uv --model-dir /path/to/onnx
Build wheel/sdist into .validation/dist first. HOME/CODEX_HOME must already be temporary.
"""
import argparse
import functools
import hashlib
import http.server
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.request
import zipfile

parser=argparse.ArgumentParser()
parser.add_argument('--uv',required=True)
parser.add_argument('--model-dir',required=True)
args=parser.parse_args()
repo=Path(__file__).resolve().parents[1]
project_before=(repo/'pyproject.toml').read_bytes()
uv=str(Path(args.uv).resolve())
wheel=next((repo/'.validation/dist').glob('*.whl'))
sdist=next((repo/'.validation/dist').glob('*.tar.gz'))

# Check every archive entry and content, not just filenames.
for archive in (wheel,sdist):
    if archive.suffix=='.whl':
        with zipfile.ZipFile(archive) as source: entries={name:source.read(name) for name in source.namelist() if not name.endswith('/')}
    else:
        with tarfile.open(archive) as source: entries={m.name:source.extractfile(m).read() for m in source.getmembers() if m.isfile()}
    for name,data in entries.items():
        assert not any(part in name.split('/') for part in ('.validation','__pycache__','.venv','.cache','.claude','.codex','build')),(archive,name)
        assert not name.endswith(('.onnx','.pyc','.onnx.data')),(archive,name)
        assert not name.endswith('tokenizer.json'),(archive,name)
        assert re.search(rb'/(?:Users|private/var/folders)/[^/\s]+/',data) is None,(archive,name)
    assert any(name.endswith('py.typed') for name in entries)
    print('ARCHIVE PASS',archive.name,len(entries),hashlib.sha256(archive.read_bytes()).hexdigest())

class Host(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args): pass
host=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Host,directory=args.model_dir))
thread=threading.Thread(target=host.serve_forever,daemon=True);thread.start()
try:
    with tempfile.TemporaryDirectory(dir=repo/'.validation') as directory:
        base=Path(directory).resolve();home=base/'home';home.mkdir()
        project=base/'work';project.mkdir()
        environment=dict(os.environ,HOME=str(home),CODEX_HOME=str(home/'.codex'),
                         FIND_THAT_CHAT_MODEL_URL=f'http://127.0.0.1:{host.server_port}/',
                         UV_CACHE_DIR=str(base/'uv-cache'),UV_PYTHON_INSTALL_DIR=str(repo/'.validation/pythons'),
                         UV_TOOL_DIR=str(base/'tools'),UV_TOOL_BIN_DIR=str(base/'bin'),UV_PYTHON='3.12')
        def run(command,**kwargs):
            result=subprocess.run(command,env=environment,cwd=project,capture_output=True,text=True,timeout=180,**kwargs)
            assert result.returncode==0,(command,result.stdout[-3000:],result.stderr[-3000:])
            return result
        def local_url(page):
            for _ in range(5):
                line=page.stdout.readline()
                try: return json.loads(line)['local_url']
                except (ValueError,KeyError): pass
            raise AssertionError('page did not publish its loopback URL')
        assert shutil.disk_usage(base).free>1_000_000_000
        run([uv,'venv','--seed','--python','3.12',str(base/'env')])
        environment['PATH']=str(base/'env/bin')+':'+str(Path(uv).parent)+':'+os.environ['PATH']
        # One made-up chat per source app; source bytes are checked after all commands.
        sources=[]
        for app in ('claude','codex'):
            root=home/('.claude/projects/invented' if app=='claude' else '.codex/sessions');root.mkdir(parents=True)
            source=root/'10000000-0000-4000-8000-000000000001.jsonl'
            records=([{'type':'user','sessionId':source.stem,'timestamp':'2026-12-01T00:00:00Z','message':{'content':'The browser session expires after sixty minutes.'}}] if app=='claude' else
                     [{'type':'session_meta','payload':{'id':source.stem,'timestamp':'2026-12-01T00:00:00Z'}},
                      {'type':'event_msg','payload':{'type':'user_message','message':'The browser session needs recovery.'}}])
            source.write_text('\n'.join(json.dumps(r) for r in records)+'\n');sources.append(source)
        before=[p.read_bytes() for p in sources]
        blocks=re.findall(r'```sh\n([\s\S]*?)```',(repo/'README.md').read_text())
        git_url='git+https://github.com/fuellabs-ai/find-that-chat@v0.2.0'
        browser_log=base/'browser.log'
        fake=base/'browser';fake.write_text('#!/bin/sh\nprintf "%s\\n" "$1" >> "'+str(browser_log)+'"\n');fake.chmod(0o700)
        environment['BROWSER']=str(fake)+' %s'
        uv_blocks=[]
        for block in blocks:
            if block.startswith('uv ' ) or block.startswith('uvx '):
                uv_blocks.append(block);continue
            if block.strip()=='find-that-chat':
                page=subprocess.Popen(['find-that-chat'],env=environment,cwd=project,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                try:
                    url=local_url(page)
                    with urllib.request.urlopen(url) as response: assert response.status==200
                    for _ in range(50):
                        if browser_log.exists(): break
                        time.sleep(.05)
                    assert browser_log.exists(),'default command did not open browser'
                finally:
                    page.send_signal(signal.SIGINT);out,err=page.communicate(timeout=15)
                    assert page.returncode==0,err
            else:
                command=block.replace(git_url,wheel.as_uri())
                # shell input is the user's literal README block, never chat content.
                executed=run(['/bin/sh','-c',command],input='y\ny\n')
                if block.strip()=='find-that-chat download-model':
                    notice='The first scan for search by meaning can take an hour or more if you have a lot of chats. Exact-word search works while it runs, and you can stop and continue later.'
                    assert notice in executed.stderr
                    confirmed=run(['find-that-chat','download-model','--yes'])
                    assert notice in confirmed.stderr
                    benchmark_home=base/'benchmark-home';benchmark_home.mkdir()
                    benchmark_env=dict(environment,HOME=str(benchmark_home),CODEX_HOME=str(benchmark_home/'.codex'))
                    measured=subprocess.run(['python',str(repo/'tests/benchmark.py')],env=benchmark_env,cwd=project,
                                            capture_output=True,text=True,timeout=120)
                    assert measured.returncode==0,measured.stderr
                    print('BENCHMARK',measured.stdout.strip())
            print('README PASS',block.splitlines()[0])
        # The optional v0.1.0 human-test page remains available.
        # Reinstall after the README's final uninstall so this smoke check is isolated.
        run(['pip','install','find-that-chat @ '+wheel.as_uri()])
        page=subprocess.Popen(['find-that-chat','--test','--no-browser','--port','0'],env=environment,cwd=project,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            url=local_url(page)
            assert url.endswith('/test')
            with urllib.request.urlopen(url) as response: assert response.status==200
        finally:
            page.send_signal(signal.SIGINT);out,err=page.communicate(timeout=15)
            assert page.returncode==0,err
        assert [p.read_bytes() for p in sources]==before
        shutil.rmtree(base/'env')
        environment['PATH']=str(Path(uv).parent)+':'+os.environ['PATH']
        run([uv,'init','--bare','--no-workspace','--python','3.12','--name','invented-example'])
        # This example project targets the Python versions supported by the package.
        manifest=project/'pyproject.toml'
        manifest.write_text(manifest.read_text().replace('requires-python = ">=3.12"',
                                                        'requires-python = ">=3.12,<3.15"'))
        for block in uv_blocks:
            if block.startswith('uvx '):
                shutil.rmtree(project/'.venv')
            run(['/bin/sh','-c',block.replace(git_url,wheel.as_uri())])
            print('README PASS',block.splitlines()[0])
            if block.startswith('uv add '):
                run([uv,'pip','install','--python',str(project/'.venv/bin/python'),
                     '--reinstall-package','find-that-chat',str(sdist)])
                run([str(project/'.venv/bin/find-that-chat'),'search','session','--by','words'])
                print('SDIST PASS install and terminal search')
        assert [p.read_bytes() for p in sources]==before
        assert (repo/'pyproject.toml').read_bytes()==project_before
        print('README PASS all commands and complete Python examples; sources byte-identical')
finally:
    host.shutdown();host.server_close();thread.join()

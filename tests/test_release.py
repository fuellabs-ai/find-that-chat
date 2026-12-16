"""Fictional chats and loopback bytes only: python -m unittest discover -s tests -v.

Run with HOME and CODEX_HOME pointing to disposable directories.
"""
import hashlib
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.request

from find_that_chat import core, download, main, _search as search


class Release(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name).resolve()
        self.environment = patch.dict(os.environ, HOME=str(self.home), CODEX_HOME=str(self.home / '.codex'))
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.temp.cleanup()

    def test_release_url_and_bad_tags(self):
        with patch.dict(os.environ, FIND_THAT_CHAT_MODEL_URL=''):
            self.assertEqual(download.model_base_url(), 'https://github.com/fuellabs-ai/find-that-chat/releases/download/model-int8-v1/')
            for tag in (None, '', '../main', 'bad tag', 'v1?x', 'v1#x', 'v1..2', 'v1.lock', 'v1.'):
                with self.subTest(tag=tag), patch.dict(download.MANIFEST, release_tag=tag):
                    with self.assertRaisesRegex(download.SetupError, 'valid GitHub release tag'):
                        download.model_base_url()

    def test_redirects_require_https_at_every_hop(self):
        request = urllib.request.Request('https://github.com/example/repo/releases/download/v1/model')
        handler = download.ModelRedirects()
        redirected = handler.redirect_request(request, None, 302, 'Found', {}, 'https://release-assets.githubusercontent.com/model')
        self.assertTrue(redirected.full_url.startswith('https://release-assets.githubusercontent.com/'))
        for target in ('http://release-assets.githubusercontent.com/model', 'http://127.0.0.1/model', 'file:///model'):
            with self.assertRaises(download.SetupError):
                handler.redirect_request(request, None, 302, 'Found', {}, target)

    def test_local_override_refuses_remote_http(self):
        with patch.dict(os.environ, FIND_THAT_CHAT_MODEL_URL='http://example.invalid/'):
            with self.assertRaises(download.SetupError):
                download.model_base_url()

    def test_keyword_search_and_source_preservation(self):
        source = self.home / 'invented.jsonl'
        source.write_text(json.dumps({'type': 'user', 'sessionId': 'fictional-widget', 'message': {'content': 'repair the purple sprocket'}}))
        before = source.read_bytes()
        root = self.home / '.find-that-chat'
        core.index(search.KeywordChunks(), [('claude', source)], root, embed=False)
        results, _ = search.Search(None, root).run('sprocket', 'bm25')
        self.assertEqual(len(results), 1)
        with patch.object(core, 'ROOT', root):
            core.delete_index(root)
        self.assertEqual(source.read_bytes(), before)

    def test_cancel_resume_checksum_and_removal(self):
        body = b'invented model bytes' * 20000
        item = {'name': 'fixture.onnx', 'size': len(body), 'sha256': hashlib.sha256(body).hexdigest()}
        ranges = []
        corrupt = [False]
        class Host(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                offset = int(self.headers.get('Range', 'bytes=0-').split('=')[1].split('-')[0])
                ranges.append(offset)
                data = (b'x' * len(body) if corrupt[0] else body)[offset:]
                self.send_response(206 if offset else 200)
                if offset:
                    self.send_header('Content-Range', f'bytes {offset}-{len(body)-1}/{len(body)}')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass
        host = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Host)
        thread = threading.Thread(target=host.serve_forever, daemon=True)
        thread.start()
        cache = self.home / 'model'
        cancel = threading.Event()
        def progress(event):
            if event['done']:
                cancel.set()
        try:
            with patch.dict(download.MANIFEST, files=[item]), patch.dict(os.environ, FIND_THAT_CHAT_MODEL_URL=f'http://127.0.0.1:{host.server_port}/'):
                with self.assertRaises(download.DownloadCancelled):
                    download.ensure_model(cache, progress, cancel)
                partial = cache / 'fixture.onnx.part'
                self.assertTrue(partial.exists())
                offset = partial.stat().st_size
                cancel.clear()
                download.ensure_model(cache, lambda event: None, cancel)
                self.assertTrue(download.cached_model(cache))
                self.assertIn(offset, ranges)
                download.remove_model(cache)
                self.assertFalse(cache.exists())
                corrupt[0] = True
                with self.assertRaisesRegex(download.SetupError, 'checksum'):
                    download.ensure_model(cache, lambda event: None)
                self.assertFalse(partial.exists())
        finally:
            host.shutdown()
            host.server_close()
            thread.join()

    def test_github_network_permission_is_worker_only(self):
        # Separate process: audit hooks cannot be uninstalled from a test runner.
        script = '''
import socket, sys, threading
from pathlib import Path
from unittest.mock import patch
from find_that_chat import main
main.network_guard()
hosts = ('github.com', 'release-assets.githubusercontent.com', 'example.invalid')
thread_failures = []
threading.excepthook = lambda args: thread_failures.append(args.exc_value)
def check(allowed):
    for host in hosts:
        try: sys.audit('socket.getaddrinfo', host, 443, 0, 0, 0)
        except OSError: assert not allowed
        else: assert allowed
    sock = socket.socket()
    try:
        try: sys.audit('socket.connect', sock, ('192.0.2.1', 443))
        except OSError: assert not allowed
        else: assert allowed
        if not allowed:
            assert sock.connect_ex(('192.0.2.1', 443)) == 13
            try: sock.connect(('192.0.2.1', 443))
            except OSError: pass
            else: raise AssertionError('Outbound socket allowed')
    finally: sock.close()
check(False)
def download(**kwargs):
    check(True)
    child = threading.Thread(target=lambda: check(False)); child.start(); child.join()
    return Path.home() / 'model'
def encoder(*args):
    check(False)
    raise RuntimeError('End synthetic worker check')
root = Path.home() / 'index'; root.mkdir()
with patch.object(main, 'ROOT', root), patch.object(main, 'ensure_model', download), patch.object(main, 'prepare_index'), patch.object(main, 'Encoder', encoder):
    controller = main.Indexer({})
    controller.start_model(True); controller.model_thread.join(5)
    assert not controller.model_thread.is_alive()
check(False)
assert not thread_failures, thread_failures
'''
        result = subprocess.run([sys.executable, '-c', script], env=os.environ.copy(), capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()

"""Exercise the standalone demo server with fictional input and a fake embedder."""
import http.server
import importlib.util
import json
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request

repo = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('public_demo', repo / 'website/serve.py')
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)
calls = []

class Embedder(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        calls.append(payload)
        data = json.dumps({'vectors': [[0.0] * 512]}).encode()
        self.send_response(200)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

upstream = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Embedder)
website = http.server.ThreadingHTTPServer(('127.0.0.1', 0), demo.Handler)
host = '127.0.0.1:' + str(website.server_port)
website.hosts = {host}
website.upstream = 'http://127.0.0.1:' + str(upstream.server_port) + '/api/embed'
for server in (upstream, website):
    threading.Thread(target=server.serve_forever, daemon=True).start()
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
url = 'http://' + host
fictional = {'kind': 'query', 'texts': ['A fictional lavender umbrella on a tram.']}
def request(route='/', data=None, headers=None):
    body = json.dumps(data).encode() if data is not None else None
    default = {'Origin': url, 'Content-Type': 'application/json'}
    default.update(headers or {})
    req = urllib.request.Request(url + route, body, default)
    try:
        with opener.open(req) as response:
            return response.status, response.read(), response.headers
    except urllib.error.HTTPError as error:
        return error.code, error.read(), error.headers

try:
    for route in ('/', '/embedtools/find-that-chat/', '/embedtools/find-that-chat/workspace.js', '/embedtools/find-that-chat/sample.json', '/assets/fern.jpg', '/api/health'):
        assert request(route)[0] == 200, route
    assert request('/embedtools/find-that-chat/sample.json')[1] == (demo.SITE / 'sample.json').read_bytes()
    for route in ('/serve.py', '/../serve.py', '/missing.js'):
        assert request(route)[0] == 404, route
    assert request('/', headers={'Host': 'invalid.example'})[0] == 403
    assert request(demo.EMBED_ROUTE, fictional, {'Origin': 'https://invalid.example'})[0] == 403
    assert request(demo.EMBED_ROUTE, {'kind': 'query', 'texts': ['a', 'b']})[0] == 400
    assert request(demo.EMBED_ROUTE, {'kind': 'query', 'texts': ['a' * 2001]})[0] == 400
    assert request('/api/search', fictional)[0] == 404
    code, body, _ = request(demo.EMBED_ROUTE, fictional)
    assert code == 200 and len(json.loads(body)['vectors'][0]) == 512
    assert calls == [fictional]
    demo.GATE.acquire()
    try:
        assert request(demo.EMBED_ROUTE, fictional)[0] == 429
    finally:
        demo.GATE.release()
    with demo.RATE_LOCK:
        demo.CLIENTS[host.split(':')[0]] = demo.deque([time.monotonic()] * 20)
    assert request(demo.EMBED_ROUTE, fictional)[0] == 429
    with demo.RATE_LOCK:
        demo.CLIENTS.clear()
    website.upstream = 'http://127.0.0.1:1/api/embed'
    assert request(demo.EMBED_ROUTE, fictional)[0] == 503
    print('PASS public website routes, private-route exclusion, origins, input limits, embedding shape, concurrency, rate limit and unavailable upstream')
finally:
    website.shutdown()
    upstream.shutdown()
    website.server_close()
    upstream.server_close()


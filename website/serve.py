"""Serve the public fictional demo. Private chat search runs in the installed app."""
import argparse
from collections import OrderedDict, deque
import http.server
import json
import math
import mimetypes
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

SITE = Path(__file__).resolve().parent
EMBED_ROUTE = '/embedtools/api/embed'
ROOT_ROUTE = '/embedtools/find-that-chat/'
GATE = threading.BoundedSemaphore(1)
CLIENTS = OrderedDict()
RATE_LOCK = threading.Lock()
PUBLIC_EXTENSIONS = {'.html', '.js', '.css', '.json', '.woff2', '.jpg', '.png', '.txt'}

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, value, kind='application/json', extra=None):
        data = json.dumps(value).encode() if kind == 'application/json' else value
        self.send_response(code)
        self.send_header('Content-Type', kind + ('; charset=utf-8' if kind.startswith('text/') or kind == 'application/json' else ''))
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; script-src 'self'; style-src 'self'; "
                         "font-src 'self'; img-src 'self' data:; connect-src 'self'; "
                         "frame-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'self'")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def permitted_host(self):
        hosts = self.headers.get_all('Host') or []
        return len(hosts) == 1 and hosts[0] in self.server.hosts

    def do_GET(self):
        if not self.permitted_host():
            return self.reply(403, {'error': 'Unknown website host.'})
        route = urlsplit(self.path).path
        if route == '/api/health':
            return self.reply(200, {'ok': True, 'service': 'find-that-chat public demo'})
        if route in ('/embedtools/find-that-chat', ROOT_ROUTE):
            route = '/'
        elif route.startswith(ROOT_ROUTE):
            route = '/' + route[len(ROOT_ROUTE):]
        relative = route.lstrip('/') or 'index.html'
        file = SITE / relative
        if (file.is_symlink() or SITE not in file.resolve().parents or
                file.suffix not in PUBLIC_EXTENSIONS or not file.is_file()):
            return self.reply(404, {'error': 'Not found.'})
        kind = {'.js': 'text/javascript', '.woff2': 'font/woff2'}.get(
            file.suffix, mimetypes.guess_type(file.name)[0] or 'application/octet-stream')
        self.reply(200, file.read_bytes(), kind)

    def do_POST(self):
        host = self.headers.get('Host', '')
        origin = self.headers.get_all('Origin')
        if (not self.permitted_host() or origin != ['https://' + host] and origin != ['http://' + host]
                or self.headers.get('Sec-Fetch-Site') == 'cross-site'):
            return self.reply(403, {'error': 'Use the search on this website.'})
        if urlsplit(self.path).path != EMBED_ROUTE:
            return self.reply(404, {'error': 'Not found.'})
        if self.headers.get('Content-Type') != 'application/json':
            return self.reply(415, {'error': 'JSON is required.'})
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 12000 or self.headers.get('Transfer-Encoding'):
                return self.reply(413, {'error': 'Use a question of up to 2,000 characters.'})
            data = json.loads(self.rfile.read(size))
            texts = data.get('texts') if isinstance(data, dict) else None
            if (data.get('kind') != 'query' or not isinstance(texts, list) or len(texts) != 1
                    or not isinstance(texts[0], str) or not 0 < len(texts[0].strip()) <= 2000):
                raise ValueError()
        except (ValueError, TypeError, AttributeError, UnicodeError):
            return self.reply(400, {'error': 'Use one nonempty search question, up to 2,000 characters.'})
        # This server binds only to loopback. The reverse proxy supplies the client address.
        client = self.headers.get('X-Forwarded-For', self.client_address[0]).split(',')[-1].strip()
        now = time.monotonic()
        with RATE_LOCK:
            while CLIENTS and (len(CLIENTS) >= 4096 or now - next(iter(CLIENTS.values()))[-1] > 60):
                CLIENTS.popitem(last=False)
            recent = CLIENTS.pop(client, deque())
            while recent and now - recent[0] >= 60:
                recent.popleft()
            if len(recent) >= 20:
                CLIENTS[client] = recent
                return self.reply(429, {'error': 'Please wait before searching again.'}, extra={'Retry-After': '60'})
            recent.append(now)
            CLIENTS[client] = recent
        if not GATE.acquire(blocking=False):
            return self.reply(429, {'error': 'The demo is busy. Try again shortly.'}, extra={'Retry-After': '2'})
        try:
            request = urllib.request.Request(self.server.upstream, json.dumps(
                {'texts': texts, 'kind': 'query'}).encode(), {'Content-Type': 'application/json'})
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(request, timeout=12) as response:
                raw = response.read(100000)
            vectors = json.loads(raw).get('vectors')
            if (not isinstance(vectors, list) or len(vectors) != 1 or
                    not isinstance(vectors[0], list) or len(vectors[0]) != 512 or
                    not all(isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n)
                            for n in vectors[0])):
                raise ValueError()
            return self.reply(200, {'vectors': vectors})
        except Exception:
            return self.reply(503, {'error': 'The sample server is unavailable. Exact-word search is available.'})
        finally:
            GATE.release()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=18776)
    parser.add_argument('--host', action='append', required=True)
    parser.add_argument('--upstream', default='http://127.0.0.1:8790/api/embed')
    args = parser.parse_args()
    upstream = urlsplit(args.upstream)
    if upstream.scheme != 'http' or upstream.hostname != '127.0.0.1':
        parser.error('The embedding service must be on loopback.')
    server = http.server.ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    server.hosts = set(args.host)
    server.upstream = args.upstream
    print('Public fictional demo listening on loopback.', flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()

if __name__ == '__main__':
    main()


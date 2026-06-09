#!/usr/bin/env python3
"""
DeepSeek API Proxy — strips 'thinking: disabled' from Claude Code sub-agent requests.
Handles STREAMING (SSE) responses properly — writes each chunk immediately.

Claude Code → localhost:9876 → api.deepseek.com
"""

import http.server
import http.client
import json
import ssl
import sys
import os
import signal

UPSTREAM_HOST = "api.deepseek.com"
UPSTREAM_BASE = "/anthropic"
LISTEN_HOST = "127.0.0.1"
LISTEN_PORT = 9876
DEBUG = os.environ.get("PROXY_DEBUG", "0") == "1"

def log(msg):
    if DEBUG:
        print(f"[proxy] {msg}", file=sys.stderr, flush=True)


class ProxyHandler(http.server.BaseHTTPRequestHandler):
    timeout = 600  # 10 min for long streaming requests

    def log_message(self, format, *args):
        if DEBUG:
            super().log_message(format, *args)

    def forward(self, method):
        # 1. Read the incoming request body
        content_length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(content_length) if content_length > 0 else b''

        modified = False
        if body:
            try:
                data = json.loads(body)
                thinking = data.get('thinking')
                if isinstance(thinking, dict) and thinking.get('type') == 'disabled':
                    del data['thinking']
                    body = json.dumps(data).encode('utf-8')
                    modified = True
                    log(f"STRIPPED thinking:disabled")
            except (json.JSONDecodeError, UnicodeDecodeError):
                pass

        # 2. Build upstream headers (copy all except hop-by-hop)
        upstream_headers = {}
        for k, v in self.headers.items():
            kl = k.lower()
            if kl in ('host', 'content-length', 'transfer-encoding', 'connection',
                       'proxy-connection', 'keep-alive', 'te', 'trailer', 'upgrade'):
                continue
            upstream_headers[k] = v
        upstream_headers['Host'] = UPSTREAM_HOST
        upstream_headers['Content-Length'] = str(len(body))

        # 3. Build upstream path
        path = self.path
        if '?' in path:
            path_part, query = path.split('?', 1)
        else:
            path_part, query = path, ''

        # Remove /anthropic prefix since upstream already includes it
        if path_part.startswith('/anthropic'):
            path_part = path_part[len('/anthropic'):]
        if not path_part.startswith('/'):
            path_part = '/' + path_part

        upstream_path = UPSTREAM_BASE + path_part
        if query:
            upstream_path += '?' + query

        if DEBUG:
            model = '?'
            if body:
                try:
                    j = json.loads(body)
                    model = j.get('model', '?')
                    think = j.get('thinking', 'absent')
                    reff = j.get('reasoning_effort', 'absent')
                    log(f"{method} {self.path} → model={model} thinking={think} reasoning_effort={reff} stripped={modified}")
                except:
                    pass

        # 4. Connect to upstream via HTTPS with streaming read
        try:
            ctx = ssl.create_default_context()
            conn = http.client.HTTPSConnection(UPSTREAM_HOST, 443, context=ctx, timeout=300)
            conn.request(method, upstream_path, body=body, headers=upstream_headers)

            # Get response — use buffered=False for streaming
            # In Python 3.7+, we can get unbuffered socket
            resp = conn.getresponse()

            # 5. Send response status + headers back to client
            self.send_response(resp.status)

            # Forward headers (skip hop-by-hop)
            for k, v in resp.getheaders():
                kl = k.lower()
                if kl in ('transfer-encoding', 'connection', 'keep-alive',
                           'proxy-authenticate', 'proxy-authorization', 'te', 'trailer', 'upgrade'):
                    continue
                self.send_header(k, v)

            if modified:
                self.send_header('X-Proxy-Modified', '1')
            self.end_headers()

            # 6. STREAM response body — read small chunks, write immediately
            chunk_count = 0
            while True:
                try:
                    chunk = resp.read(1)  # read 1 byte at a time for maximum responsiveness
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    chunk_count += 1
                    # Flush every 256 bytes or on newline (SSE events end with \n\n)
                    if chunk_count % 256 == 0 or chunk == b'\n':
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    break

            self.wfile.flush()
            conn.close()

        except (http.client.HTTPException, OSError, ssl.SSLError) as e:
            log(f"Upstream connection error: {e}")
            try:
                self.send_response(502)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(json.dumps({"error": f"Upstream error: {str(e)}"}).encode())
            except:
                pass

    def do_POST(self):
        self.forward('POST')

    def do_GET(self):
        self.forward('GET')

    def do_DELETE(self):
        self.forward('DELETE')

    def do_PUT(self):
        self.forward('PUT')

    def do_PATCH(self):
        self.forward('PATCH')


class ThreadedHTTPServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address):
        if DEBUG:
            import traceback
            traceback.print_exc()


def main():
    server = ThreadedHTTPServer((LISTEN_HOST, LISTEN_PORT), ProxyHandler)
    print(f"[proxy] Listening on {LISTEN_HOST}:{LISTEN_PORT} → https://{UPSTREAM_HOST}{UPSTREAM_BASE}", flush=True)
    print(f"[proxy] PID: {os.getpid()}", flush=True)

    def shutdown(sig, frame):
        print("\n[proxy] Shutting down...", flush=True)
        server.shutdown()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        print("[proxy] Stopped.", flush=True)


if __name__ == '__main__':
    main()

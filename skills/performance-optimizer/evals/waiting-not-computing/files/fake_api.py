import json, socketserver, time
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        time.sleep(0.05)
        n = int(self.path.rsplit("/", 1)[1])
        b = json.dumps({"id": n, "body": ("record %d " % n) * 200}).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
class S(socketserver.ThreadingMixIn, HTTPServer): daemon_threads = True; request_queue_size = 128
S(("127.0.0.1", 8077), H).serve_forever()

"""Nachgebauter Philips-Fernseher und nachgebaute Hue Bridge für lokale Tests.

Start: python mock_env.py <certfile> <keyfile> <statefile>
Fernseher: https://127.0.0.1:1926/6/... (Digest-Auth, Benutzer 'tvuser' / 'tvpass')
Hue Bridge: https://127.0.0.1:443/... (Kopplung klappt beim zweiten Versuch)
Die Datei <statefile> enthält 'on' oder 'off' und steuert den Fernseher.
"""

import hashlib
import json
import re
import ssl
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CERT, KEY, STATE = sys.argv[1:4]
APP_KEY = "testuser"
CLIENT_KEY = "00112233445566778899AABBCCDDEEFF"
AREA_ID = "11111111-2222-3333-4444-555555555555"
pair_calls = 0
calls = []


def md5(s):
    return hashlib.md5(s.encode()).hexdigest()


def tv_state():
    try:
        return open(STATE).read().strip()
    except OSError:
        return "on"


class TV(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, headers=None):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Digest "):
            return self._send(401, {}, {"WWW-Authenticate": 'Digest realm="XTV", nonce="abc123", qop="auth"'})
        f = dict(re.findall(r'(\w+)="?([^",]+)"?', auth[7:]))
        ha1 = md5(f"tvuser:XTV:tvpass")
        ha2 = md5(f"GET:{f['uri']}")
        expected = md5(f"{ha1}:{f['nonce']}:{f['nc']}:{f['cnonce']}:{f['qop']}:{ha2}")
        if f.get("response") != expected:
            return self._send(401, {}, {"WWW-Authenticate": 'Digest realm="XTV", nonce="abc123", qop="auth"'})
        on = tv_state() == "on"
        if self.path == "/6/powerstate":
            return self._send(200, {"powerstate": "On" if on else "Standby"})
        if self.path == "/6/ambilight/power":
            return self._send(200, {"power": "On"})
        if self.path == "/6/ambilight/processed":
            # links rot, oben grün, rechts blau (je 4 LEDs, 3-seitiges Ambilight)
            px = lambda r, g, b, n: {str(i): {"r": r, "g": g, "b": b} for i in range(n)}
            return self._send(200, {"layer1": {"left": px(255, 0, 0, 4), "top": px(0, 255, 0, 9),
                                               "right": px(0, 0, 255, 4), "bottom": {}}})
        self._send(404, {})


class Bridge(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _key_ok(self):
        if self.headers.get("hue-application-key") != APP_KEY:
            self._send(403, {"errors": [{"description": "unauthorized user"}], "data": []})
            return False
        return True

    def do_POST(self):
        global pair_calls
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        pair_calls += 1
        if pair_calls < 2:
            return self._send(200, [{"error": {"type": 101, "description": "link button not pressed"}}])
        self._send(200, [{"success": {"username": APP_KEY, "clientkey": CLIENT_KEY}}])

    def do_GET(self):
        if not self._key_ok():
            return
        p = self.path.replace("/clip/v2/resource/", "")
        if p == "entertainment_configuration":
            ch = lambda cid, x, z, rid: {"channel_id": cid, "position": {"x": x, "y": 0.8, "z": z},
                                         "members": [{"service": {"rid": rid, "rtype": "entertainment"}, "index": 0}]}
            return self._send(200, {"errors": [], "data": [{
                "id": AREA_ID, "metadata": {"name": "Fernseher"}, "status": "inactive",
                "channels": [ch(0, -0.9, 0.0, "e0"), ch(1, 0.0, 1.0, "e1"), ch(2, 0.9, 0.0, "e2")]}]})
        if p == "device":
            return self._send(200, {"errors": [], "data": [
                {"id": f"d{i}", "metadata": {"name": n}} for i, n in enumerate(["Play 2", "Deckenlampe", "Play 3"])]})
        if p == "entertainment":
            return self._send(200, {"errors": [], "data": [
                {"id": f"e{i}", "owner": {"rid": f"d{i}"}} for i in range(3)]})
        self._send(404, {"errors": [{"description": "not found"}], "data": []})

    def do_PUT(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        if not self._key_ok():
            return
        calls.append(body.get("action"))
        print("BRIDGE PUT", self.path, body, flush=True)
        self._send(200, {"errors": [], "data": [{"rid": AREA_ID}]})


def serve(handler, port):
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(CERT, KEY)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    srv.serve_forever()


threading.Thread(target=serve, args=(TV, 1926), daemon=True).start()
print("mock ready", flush=True)
serve(Bridge, 443)

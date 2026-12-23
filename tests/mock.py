import http.server
import json
import ssl
import subprocess
import threading
import time


def openssl(*args):
    subprocess.run(["openssl", *map(str, args)], check=True, capture_output=True)


def make_certificates(folder):
    ca, ca_key = folder / "ca.pem", folder / "ca.key"
    curve = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes"]
    openssl(
        "req", "-x509", *curve, "-keyout", ca_key, "-out", ca, "-days", 30, "-subj", "/CN=test-ca",
        "-addext", "keyUsage=critical,keyCertSign",
    )
    dates = {
        "expired": ["-not_before", "20200101000000Z", "-not_after", "20200201000000Z"],
    }
    names = {"wronghost": "DNS:elsewhere.test"}
    for name in ("valid", "expired", "wronghost"):
        key, request, chain = (folder / f"{name}.{end}" for end in ("key", "csr", "pem"))
        extensions = folder / f"{name}.ext"
        extensions.write_text(
            f"subjectAltName={names.get(name, 'DNS:localhost,IP:127.0.0.1')}\n"
            "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
            "extendedKeyUsage=serverAuth\nauthorityKeyIdentifier=keyid\nsubjectKeyIdentifier=hash\n"
        )
        openssl("req", *curve, "-keyout", key, "-out", request, "-subj", "/CN=localhost")
        openssl(
            "x509", "-req", "-in", request, "-CA", ca, "-CAkey", ca_key, "-CAcreateserial",
            "-out", chain, "-extfile", extensions, *dates.get(name, ["-days", 30]),
        )
    return folder


def answer(question):
    kind = question["type"]
    if kind == "noul":
        return {"type": kind, "noul": 0.75}
    if kind == "choice":
        ids = sorted(question["criteria"])
        return {"type": kind, "choice": ids[0], "probabilities": {i: 0.5 for i in ids}}
    return {"type": kind, "score": 1.5, "legend": {"0": "low"}, "confidence": 0.25}


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def setup(self):
        super().setup()
        with self.server.mock.lock:
            self.server.mock.connections += 1

    def do_POST(self):
        mock = self.server.mock
        raw = self.rfile.read(int(self.headers["content-length"]))
        kept = ("authorization", "content-type", "accept", "host")
        mock.requests.append(
            [self.path, {name: self.headers.get(name) for name in kept}, raw.decode()]
        )
        body = json.loads(raw)
        state = body["state"]
        plan = state if isinstance(state, dict) else {}
        with mock.lock:
            mock.active += 1
            mock.peak = max(mock.peak, mock.active)
        time.sleep(plan.get("sleep", 0))
        with mock.lock:
            mock.active -= 1
        payload = {
            "id": "decision-1",
            "model": "answering-model",
            "provider": "mock",
            "answers": {name: answer(q) for name, q in body["questions"].items()},
            "usage": {"z": 1, "a": 2.0, "cost": 0.00012},
            "extra": True,
        }
        for name, change in plan.get("answers", {}).items():
            payload["answers"][name] = change
        for name, value in plan.get("set", {}).items():
            payload[name] = value
        for name in plan.get("drop", []):
            payload.pop(name, None)
        out = plan["raw"].encode() if "raw" in plan else json.dumps(payload).encode()
        out += b" " * plan.get("pad", 0)
        try:
            self.send_response(plan.get("status", 200))
            for name, value in plan.get("headers", {}).items():
                self.send_header(name, value)
            if plan.get("chunked"):
                self.send_header("transfer-encoding", "chunked")
                self.end_headers()
                for at in range(0, len(out), 7):
                    part = out[at : at + 7]
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part))
                self.wfile.write(b"0\r\n\r\n")
                return
            self.send_header("content-length", str(len(out) + plan.get("missing", 0)))
            self.end_headers()
            self.wfile.write(out + b"x" * plan.get("trail", 0))
            if plan.get("missing") or plan.get("hangup"):
                self.close_connection = True
        except OSError:
            self.close_connection = True


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def handle_error(self, *_):
        pass


class Mock:
    def __init__(self, certificates, certificate="valid", tls=None):
        self.requests = []
        self.lock = threading.Lock()
        self.active = self.peak = self.connections = 0
        self.server = Server(("127.0.0.1", 0), Handler)
        self.server.mock = self
        self.port = self.server.server_port
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        if tls:
            context.minimum_version = context.maximum_version = tls
        context.load_cert_chain(
            certificates / f"{certificate}.pem", certificates / f"{certificate}.key"
        )
        self.server.socket = context.wrap_socket(
            self.server.socket, server_side=True, do_handshake_on_connect=False
        )
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()


class Proxy:
    def __init__(self):
        import socketserver

        proxy = self
        self.seen = []

        class Tunnel(socketserver.BaseRequestHandler):
            def handle(self):
                import select
                import socket

                head = b""
                while b"\r\n\r\n" not in head:
                    part = self.request.recv(4096)
                    if not part:
                        return
                    head += part
                lines = head.decode().split("\r\n")
                auth = [x for x in lines if x.lower().startswith("proxy-authorization")]
                proxy.seen.append([lines[0], [x.split(": ", 1)[1] for x in auth]])
                host, port = lines[0].split()[1].rsplit(":", 1)
                if host == "refused.test":
                    self.request.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
                    return
                with socket.create_connection((host, int(port))) as upstream:
                    self.request.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
                    pair = {self.request: upstream, upstream: self.request}
                    while True:
                        for ready in select.select(list(pair), [], [], 10)[0]:
                            data = ready.recv(65536)
                            if not data:
                                return
                            pair[ready].sendall(data)

        class Listener(socketserver.ThreadingTCPServer):
            daemon_threads = True

            def handle_error(self, *_):
                pass

        self.server = Listener(("127.0.0.1", 0), Tunnel)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()

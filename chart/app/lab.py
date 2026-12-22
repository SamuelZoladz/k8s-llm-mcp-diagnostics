import http.client
import json
import os
import socket
import sqlite3
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

POD = os.environ["HOSTNAME"]


def log(**fields):
    print(json.dumps({"pod": POD, **fields}), flush=True)


def fetch(url):
    target = urlsplit(url)
    port = target.port or 80
    try:
        addresses = socket.getaddrinfo(target.hostname, port, type=socket.SOCK_STREAM)
    except OSError as error:
        return 0, {"stage": "dns", "error": str(error), "host": target.hostname}
    connection = http.client.HTTPConnection(addresses[0][4][0], port, timeout=1)
    try:
        connection.request("GET", target.path or "/")
        response = connection.getresponse()
        return response.status, json.loads(response.read())
    except (OSError, http.client.HTTPException, ValueError) as error:
        return 0, {"stage": "http", "error": str(error), "host": target.hostname}
    finally:
        connection.close()


def client():
    url = os.environ["URL"]
    expected = os.getenv("EXPECTED", "")
    while True:
        code, result = fetch(url)
        ok = code == 200 and (not expected or result.get("value") == expected)
        log(event="sample", url=url, status=code, ok=ok, response=result)
        time.sleep(0.5)


def server():
    port = int(os.environ["PORT"])
    dependency = os.getenv("UPSTREAM", "")
    delay = int(os.getenv("START_SECONDS", "0"))
    value = os.getenv("RESPONSE", "ok")
    database = os.getenv("SQLITE_PATH")
    started = time.monotonic()
    if database and os.getenv("SEED_SQLITE") == "yes":
        with sqlite3.connect(database) as db:
            db.execute("CREATE TABLE IF NOT EXISTS records (value TEXT PRIMARY KEY)")
            db.execute("INSERT OR IGNORE INTO records VALUES (?)", (value,))
    log(event="listen", port=port, upstream=dependency, startup_seconds=delay)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            code, body = 200, {"backend": POD, "value": value}
            if self.path == "/healthz":
                if time.monotonic() - started < delay:
                    code = 503
            elif self.path != "/work":
                code = 404
            elif database:
                try:
                    with closing(sqlite3.connect(f"file:{database}?mode=ro", uri=True)) as db:
                        row = db.execute("SELECT value FROM records").fetchone()
                    if row is None:
                        raise LookupError("missing seed record")
                    body["value"] = row[0]
                except (sqlite3.Error, LookupError) as error:
                    code, body = 500, {"backend": POD, "error": str(error)}
            elif dependency:
                status, result = fetch(dependency)
                body["upstream"] = result
                if status != 200:
                    code = 500
                else:
                    body["value"] = result["value"]
            if self.path == "/work":
                log(event="request", status=code, **body)
            payload = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_):
            pass

    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    if "URL" in os.environ:
        client()
    else:
        server()

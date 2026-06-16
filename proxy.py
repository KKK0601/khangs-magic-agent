"""Local proxy server to bypass CORS when using chat.html in browser."""
import json
import urllib.request
import urllib.error
from http.server import HTTPServer, SimpleHTTPRequestHandler

AGENT_URL = "https://endpoint-7b7b3a4d-45fc-43de-a69c-a9a37390fca3.agentbase-runtime.aiplatform.vngcloud.vn/invocations"


def _json_response(handler, status, payload: dict):
    body = json.dumps(payload).encode()
    handler.send_response(status)
    handler._cors()
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class ProxyHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        print(f"  {args[0]} {args[1]}")

    def do_GET(self):
        if self.path == "/health":
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
        else:
            self.send_response(404)
            self.end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self._cors()
        self.end_headers()

    def do_POST(self):
        if self.path != "/proxy":
            self.send_response(404)
            self.end_headers()
            return

        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)

        # Extract user_id/session_id from body (supports text/plain from browser simple requests)
        try:
            parsed = json.loads(body)
        except Exception:
            parsed = {}
        user_id = (self.headers.get("X-GreenNode-AgentBase-User-Id")
                   or parsed.get("user_id", "khang"))
        session_id = (self.headers.get("X-GreenNode-AgentBase-Session-Id")
                      or parsed.get("session_id", "session-1"))

        req = urllib.request.Request(
            AGENT_URL,
            data=body,
            headers={
                "Content-Type": "application/json",
                "X-GreenNode-AgentBase-User-Id": user_id,
                "X-GreenNode-AgentBase-Session-Id": session_id,
            },
            method="POST",
        )

        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                result = resp.read()
            # Forward raw response from agent (already JSON)
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(result)))
            self.end_headers()
            self.wfile.write(result)

        except urllib.error.HTTPError as e:
            raw = e.read()
            # Try to forward agent error body as-is, fall back to JSON wrapper
            try:
                json.loads(raw)
                self.send_response(e.code)
                self._cors()
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except Exception:
                _json_response(self, e.code, {"status": "error", "error": f"Agent HTTP {e.code}: {raw.decode(errors='replace')[:300]}"})

        except urllib.error.URLError as e:
            reason = str(e.reason)
            if "timed out" in reason.lower() or "time out" in reason.lower():
                print(f"  [Timeout] {reason}")
                _json_response(self, 504, {"status": "error", "error": "Agent timeout sau 300 giây. Thử câu hỏi ngắn hơn hoặc đợi agent warm up."})
            else:
                print(f"  [URLError] {reason}")
                _json_response(self, 502, {"status": "error", "error": f"Không kết nối được tới agent: {reason}"})

        except TimeoutError:
            print("  [Timeout] Request timed out after 300s")
            _json_response(self, 504, {"status": "error", "error": "Agent timeout sau 300 giây. Thử câu hỏi ngắn hơn hoặc đợi agent warm up."})

        except Exception as e:
            print(f"  [Error] {e}")
            _json_response(self, 500, {"status": "error", "error": str(e)})

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")


if __name__ == "__main__":
    import os
    port = int(os.environ.get("PORT", 8080))
    host = "0.0.0.0"
    server = HTTPServer((host, port), ProxyHandler)
    print(f"  Khang's CORS Proxy running on {host}:{port}")
    server.serve_forever()

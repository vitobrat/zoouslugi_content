"""Exercise the installed Codex app-server against a loopback Responses fixture."""

import base64
import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image


class Responses(BaseHTTPRequestHandler):
    """Return one deterministic image, without contacting OpenAI."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_error(426 if self.path.endswith("/responses") else 404)

    def do_POST(self):
        if "/images/" in self.path:
            data = self.rfile.read(int(self.headers["Content-Length"]))
            self.server.images.append(json.loads(data))
            if self.server.mode == "failure":
                self.send_error(400, "Fixture image rejected")
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(json.dumps({"created": 123, "data": [{"b64_json": self.server.png}]}).encode())
            return
        if not self.path.endswith("/responses"):
            self.send_error(404)
            return
        data = self.rfile.read(int(self.headers["Content-Length"]))
        request = json.loads(data)
        self.server.requests.append(request)
        if self.server.mode == "inline" and len(self.server.requests) == 1:
            # Make the CLI's image save fail after the host has checked the directory.
            self.server.generated.chmod(0o500)
        args = {"prompt": "private fixture"}
        if self.server.mode == "reference":
            args["num_last_images_to_include"] = 1
        item = {"type": "custom_tool_call", "id": "ct_local", "call_id": "call_local", "name": "exec",
                "input": f"generatedImage(await tools.image_gen__imagegen({json.dumps(args)}))"}
        if len(self.server.requests) > 1 or self.server.mode == "no-call":
            item = {"type": "message", "id": "msg_local", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": "finished"}]}
        events = [
            {"type": "response.created", "response": {"id": "resp_local"}},
            {"type": "response.output_item.added", "output_index": 0,
             "item": item},
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.completed", "response": {"id": "resp_local", "status": "completed"}},
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        for event in events:
            self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())


def fixture(root, server):
    """Provide an isolated CLI profile and route the real binary to this server."""
    home = root / ".codex"
    home.mkdir()
    claims = {"exp": int(time.time()) + 3600, "email": "test@example.invalid",
              "https://api.openai.com/auth": {"chatgpt_account_id": "test", "chatgpt_plan_type": "plus"}}
    encoded = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    token = f"e30.{encoded}.fixture"
    (home / "auth.json").write_text(json.dumps({
        "auth_mode": "chatgpt", "tokens": {"access_token": token, "id_token": token, "refresh_token": "fixture",
                                          "account_id": "test"},
        "last_refresh": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }))
    url = f"http://127.0.0.1:{server.server_port}"
    wrapper = root / "codex"
    wrapper.write_text(f"""#!/bin/sh
exec {shutil.which("codex")} "$@" -c 'openai_base_url="{url}/v1"' -c 'chatgpt_base_url="{url}"' -c 'model="gpt-5.6-luna"' --disable enable_request_compression
""")
    wrapper.chmod(0o700)
    data = io.BytesIO()
    Image.new("RGB", (32, 24), "orange").save(data, format="PNG")
    server.png = base64.b64encode(data.getvalue()).decode()
    server.requests = []
    server.images = []
    server.mode = "success"
    server.generated = home / "generated_images"
    return {"PATH": f"{root}:{os.environ['PATH']}", "HOME": str(root), "CODEX_HOME": str(home)}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir="/app/data") as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Responses) as server:
        root = Path(tmp)
        env = fixture(root, server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        for mode, code in (("success", None), ("reference", None), ("failure", "IMAGE_TOOL_FAILED"),
                           ("no-call", "IMAGE_TOOL_NOT_CALLED"), ("inline", None)):
            server.requests.clear()
            server.images.clear()
            server.mode = mode
            if mode == "inline":
                data = io.BytesIO()
                Image.frombytes("RGB", (1024, 1024), os.urandom(3 << 20)).save(data, format="PNG")
                server.png = base64.b64encode(data.getvalue()).decode()
            result = subprocess.run(["node", "--input-type=module", "-", mode], env=env, cwd=root,
                                    capture_output=True, timeout=30, check=True, text=True, input="""
import {generateCodexImage} from "/app/.pi/lib/codex-image.mjs";
const audit = {};
try {
  const {path} = await generateCodexImage({
    cwd:process.cwd(), prompt:"orange", audit,
    reference:process.argv[2] === "reference" ? "reference.png" : undefined,
  });
  console.log(JSON.stringify({path,audit}));
} catch (error) {
  console.log(JSON.stringify({code:error.code,audit}));
}
""")
            if mode == "inline":
                server.generated.chmod(0o700)
            reply = json.loads(result.stdout)
            print(mode, reply["audit"], flush=True)
            assert reply.get("code") == code
            assert len(server.images) == (0 if mode == "no-call" else 1)
            assert len(server.requests) == (1 if mode == "no-call" else 2)
            request = server.requests[0]
            tools = request.get("tools", []) + [
                tool for item in request["input"] if item.get("type") == "additional_tools" for tool in item["tools"]
            ]
            assert any("image_gen__imagegen" in t.get("description", "") for t in tools)
            if mode == "reference":
                assert server.images[0]["images"][0]["image_url"].startswith("data:image/")
            if not code:
                assert reply["audit"]["source"] == ("result" if mode == "inline" else "result+file")
                assert Path(reply["path"]).read_bytes() == base64.b64decode(server.png)
                shutil.copyfile(reply["path"], root / "reference.png")

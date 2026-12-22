"""Optional loopback-only integration fixture for referrer.cjs. Not application code."""

import json
import os
import sys
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import patch

from molweave import cnjournals
from molweave.__main__ import main
from molweave.literature import online


class LocalModel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.path == "/v1/chat/completions"
        assert "Authorization" not in self.headers
        assert request["model"] == "local-test-only"
        assert len(request["messages"]) == 2
        answer = {"explanation": "本机接口测试。", "terms": ["water dimer"], "warnings": []}
        response = {"choices": [{"message": {"content": json.dumps(answer)}}]}
        data = json.dumps(response).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def block_remote(event, args):
    if event == "socket.connect" and args[1][0] != "127.0.0.1":
        raise RuntimeError("Only loopback connections are allowed in this test")
    if event == "socket.getaddrinfo" and args[0] != "127.0.0.1":
        raise RuntimeError("Unexpected resolver request in offline test")


def serve():
    sys.addaudithook(block_remote)
    os.environ.pop("MOLWEAVE_AI_API_KEY", None)
    with HTTPServer(("127.0.0.1", 0), LocalModel) as model:
        os.environ["MOLWEAVE_AI_BASE_URL"] = f"http://127.0.0.1:{model.server_port}/v1"
        os.environ["MOLWEAVE_AI_MODEL"] = "local-test-only"
        Thread(target=model.serve_forever, daemon=True).start()
        sample = {
            "title": "测试样本（非真实论文）",
            "journal": "仅供测试刊名",
            "year": date.today().year,
            "date": date.today().isoformat(),
            "authors": ["测试作者"],
            "language": "zh",
            "country": "CN",
            "source": "cnjournals",
        }
        with (
            patch.object(online, "_request", side_effect=TimeoutError),
            patch.object(online, "_request_europe_pmc", return_value=[]),
            patch.object(online, "_request_openalex", return_value=[]),
            patch.object(cnjournals, "search", return_value=[sample]),
        ):
            main()


if __name__ == "__main__":
    serve()

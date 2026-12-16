"""Regression checks for ephemeral isolated-copy browser access."""

import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
from pathlib import Path
import socket
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "plane_login_relay", Path(__file__).resolve().parents[2] / "stacks/plane/maintenance/runtime/browser_bridge.py")
plane_login_relay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plane_login_relay)


class UpstreamHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        self.reply(b"restored page")

    def do_POST(self):
        self.reply(self.rfile.read(int(self.headers["Content-Length"])))

    def reply(self, payload):
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_):
        pass


class RelayTest(unittest.TestCase):
    def setUp(self):
        self.upstream = ThreadingHTTPServer(("127.0.0.1", 0), UpstreamHandler)
        self.upstream.daemon_threads = True
        self.upstream_thread = threading.Thread(target=self.upstream.serve_forever)
        self.upstream_thread.start()
        real_popen = subprocess.Popen

        def local_exec(command, **kwargs):
            self.assertEqual(command[:3], ["docker", "exec", "-i"])
            return real_popen([sys.executable, "-u", "-c", command[-1]], **kwargs)

        self.mock = patch.object(plane_login_relay.subprocess, "Popen", local_exec)
        self.mock.start()
        self.relay = plane_login_relay.make_server(
            "isolated-fixture", "127.0.0.1", self.upstream.server_port, 0)
        self.thread = threading.Thread(target=self.relay.serve_forever)
        self.thread.start()
        self.clients = []

    def tearDown(self):
        for client in self.clients:
            client.close()
        self.relay.shutdown()
        self.relay.close_connections()
        self.relay.server_close()
        self.thread.join()
        self.upstream.shutdown()
        self.upstream.server_close()
        self.upstream_thread.join()
        self.mock.stop()

    def client(self):
        client = http.client.HTTPConnection("127.0.0.1", self.relay.server_address[1], timeout=5)
        self.clients.append(client)
        return client

    def test_twenty_idle_keepalives_do_not_block_new_requests(self):
        for _ in range(20):
            client = self.client()
            client.request("GET", "/")
            self.assertEqual(client.getresponse().read(), b"restored page")
        extra = self.client()
        extra.request("GET", "/new-browser")
        self.assertEqual(extra.getresponse().read(), b"restored page")

    def test_binary_post_body_and_reused_connection(self):
        client = self.client()
        payload = bytes(range(256)) * 1024
        client.request("POST", "/fixture", body=payload)
        self.assertEqual(client.getresponse().read(), payload)
        client.request("GET", "/second")
        self.assertEqual(client.getresponse().read(), b"restored page")

    def test_loopback_bind_and_half_closed_client(self):
        self.assertEqual(self.relay.server_address[0], "127.0.0.1")
        client = socket.create_connection(self.relay.server_address, timeout=5)
        try:
            client.sendall(b"GET / HTTP/1.1\r\nHost: restore\r\nConnection: close\r\n\r\n")
            client.shutdown(socket.SHUT_WR)
            response = b""
            while chunk := client.recv(4096):
                response += chunk
            self.assertTrue(response.endswith(b"restored page"))
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()

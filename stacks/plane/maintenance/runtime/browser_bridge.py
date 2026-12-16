"""Owned HP loopback bridge for standard SSH forwarding, never HTTP rewriting."""

import argparse
import os
from pathlib import Path
import re
import select
import signal
import socket
import socketserver
import subprocess
import threading
import time


REMOTE_RELAY = """
import os, select, socket, sys
s = socket.create_connection(TARGET, timeout=15)
s.settimeout(None)
inputs = [sys.stdin.buffer, s]
while inputs:
    ready, _, _ = select.select(inputs, [], [], 120)
    if not ready:
        break
    for source in ready:
        data = s.recv(65536) if source is s else os.read(source.fileno(), 65536)
        if not data:
            if source is s:
                sys.exit(0)
            inputs.remove(source)
            s.shutdown(socket.SHUT_WR)
        elif source is s:
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        else:
            s.sendall(data)
s.close()
"""


def make_server(container, target_host, target_port, port):
    remote = REMOTE_RELAY.replace("TARGET", repr((target_host, target_port)))
    command = ["docker", "exec", "-i", container, "python", "-u", "-c", remote]
    active = {}
    guard = threading.Lock()

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            with guard:
                # Refuse overload immediately; never queue behind idle connections.
                if len(active) >= 64:
                    return
                process = subprocess.Popen(command, stdin=subprocess.PIPE,
                                           stdout=subprocess.PIPE,
                                           stderr=subprocess.DEVNULL)
                active[self.request] = process
            try:
                inputs = [self.request, process.stdout]
                while inputs:
                    ready, _, _ = select.select(inputs, [], [], 120)
                    if not ready:
                        break
                    for source in ready:
                        data = (self.request.recv(65536) if source is self.request
                                else os.read(source.fileno(), 65536))
                        if not data:
                            if source is process.stdout:
                                return
                            inputs.remove(source)
                            process.stdin.close()
                        elif source is self.request:
                            process.stdin.write(data)
                            process.stdin.flush()
                        else:
                            self.request.sendall(data)
            except (OSError, ValueError):
                pass
            finally:
                if process.stdin and not process.stdin.closed:
                    process.stdin.close()
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                process.stdout.close()
                with guard:
                    active.pop(self.request, None)

    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True
        allow_reuse_address = True
        request_queue_size = 128

        def close_connections(self):
            with guard:
                for client, process in list(active.items()):
                    try:
                        client.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    if process.poll() is None:
                        process.terminate()

    return Server(("127.0.0.1", port), Handler)


def process_identity(pid):
    folder = Path('/proc') / str(pid)
    return {'argv': (folder / 'cmdline').read_bytes().decode().split('\0'),
            'start_ticks': (folder / 'stat').read_text().rsplit(')', 1)[1].split()[19]}


def stop_owned(marker):
    from common import MaintenanceError, write_json
    from family import load
    value = load(marker)
    try:
        current = process_identity(value['pid'])
    except FileNotFoundError:
        raise MaintenanceError('Owned bridge already absent; inspect before changing its evidence') from None
    if current != value['process']:
        raise MaintenanceError('Bridge process identity changed; never signal a reused PID')
    os.kill(value['pid'], signal.SIGTERM)
    for _ in range(20):
        folder = Path('/proc') / str(value['pid'])
        if not folder.exists() or 'State:\tZ' in (folder / 'status').read_text():
            write_json(marker.with_suffix('.stopped.json'), {'owned_bridge_stopped': True, 'pid': value['pid']})
            return
        time.sleep(.5)
    raise MaintenanceError('Owned bridge shutdown did not finish within its bound')


def main():
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'scripts/maintenance'))
    from common import MaintenanceError, lock, write_json
    from family import Family
    from browser_origin import validate
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['serve', 'stop'])
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--actor', required=True)
    parser.add_argument('--session', required=True)
    parser.add_argument('--port', required=True, type=int)
    args = parser.parse_args()
    os.umask(0o077)
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,30}', args.session):
        raise MaintenanceError('Bridge session requires a fresh safe basename')
    origin = validate('http://localhost:' + str(args.port))
    family = Family(args.root, args.actor)
    marker = family.folder / ('browser-bridge-' + args.session + '.json')
    if args.action == 'stop':
        stop_owned(marker)
        print('Owned loopback bridge stopped', flush=True)
        return
    with lock(Path.home() / '.local/state/ops-board/maintenance.lock'):
        if marker.exists() or family.config()['services']['api']['environment']['WEB_URL'] != origin:
            raise MaintenanceError('Bridge session already exists or origin differs from the actor')
        values = family.inspect(complete=True)
        if any(not values[n]['State']['Running'] for n in ['api', 'proxy']):
            raise MaintenanceError('Bridge requires its running owned API and proxy')
        family.wait_api()
        server = make_server(values['api']['Id'], 'proxy', 80, args.port)
        write_json(marker, {'pid': os.getpid(), 'process': process_identity(os.getpid()),
                   'container': values['api']['Id'], 'origin': origin, 'project': family.project})
    stopping = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: stopping.set())

    with server:
        server.timeout = 0.5
        print(f"Isolated restore relay: http://localhost:{args.port}", flush=True)
        try:
            while not stopping.is_set():
                server.handle_request()
        finally:
            server.close_connections()


if __name__ == "__main__":
    main()

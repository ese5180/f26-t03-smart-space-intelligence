"""Receive gateway UDP traffic, retain raw records, and serve a local display."""
import argparse
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import threading
import time

import protocol

HERE = Path(__file__).resolve().parent


class Monitor:
    def __init__(self, gateway, output, transport="tcp"):
        self.gateway = gateway
        self.transport = transport
        self.socket = None
        self.send_lock = threading.Lock()
        self.connected = threading.Event()
        self.pending = deque()
        self.stream = protocol.StreamDecoder()
        self.lock = threading.Lock()
        self.state = {"gateway": gateway, "transport": transport, "packets": 0, "invalid": 0, "gateway_gaps": 0,
                      "duplicates": 0, "out_of_order": 0,
                      "gateway_restarts": 0, "last_packet_ms": 0, "last_frame_ms": 0,
                      "frame": None, "node": None, "health": None, "ble": {}, "light_ack": None,
                      "error": "Waiting for gateway"}
        self.previous = None
        output.mkdir(parents=True, exist_ok=True)
        self.log = (output / (datetime.now(timezone.utc).strftime("gateway-%Y%m%dT%H%M%SZ") + ".jsonl")).open("a", encoding="utf-8")
        self.stop = threading.Event()

    def snapshot(self):
        with self.lock:
            return {**self.state, "ble": dict(self.state["ble"])}

    def connect(self):
        with self.send_lock:
            if self.transport == "tcp":
                self.socket = socket.create_connection((self.gateway, 7402), timeout=3)
                self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            else:
                self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self.socket.connect((self.gateway, 7401))
            self.socket.settimeout(.5)
            self.pending.clear()
            self.stream = protocol.StreamDecoder()

    def disconnect(self):
        self.connected.clear()
        with self.send_lock:
            if self.socket:
                self.socket.close()
            self.socket = None
        self.pending.clear()

    def send(self, data):
        with self.send_lock:
            if self.socket is None:
                raise ConnectionError("Gateway disconnected")
            if self.transport == "tcp":
                self.socket.sendall(data)
            else:
                self.socket.send(data)

    def next_packet(self):
        if self.pending:
            return self.pending.popleft()
        data = self.socket.recv(4096)
        if self.transport == "tcp":
            if not data:
                raise ConnectionError("Gateway closed the TCP stream")
            self.pending.extend(self.stream.feed(data))
            if not self.pending:
                return None
            return self.pending.popleft()
        return protocol.decode(data)

    def receive(self):
        next_hello = 0
        while not self.stop.is_set():
            if self.socket is None:
                try:
                    self.connect()
                    next_hello = 0
                except OSError as exc:
                    with self.lock:
                        self.state["error"] = str(exc)
                    time.sleep(1)
                    continue
            now = time.monotonic()
            if now >= next_hello:
                try:
                    self.send(protocol.envelope(protocol.HELLO))
                    self.connected.set()
                except OSError as exc:
                    with self.lock:
                        self.state["error"] = str(exc)
                    self.disconnect()
                    continue
                next_hello = now + 10
            try:
                packet = self.next_packet()
                if packet is None:
                    continue
            except socket.timeout:
                continue
            except OSError as exc:
                with self.lock:
                    self.state["error"] = str(exc)
                self.disconnect()
                time.sleep(1)
                continue
            except ValueError as exc:
                with self.lock:
                    self.state["invalid"] += 1
                    self.state["error"] = str(exc)
                if self.transport == "tcp":
                    self.disconnect()
                continue
            received = int(time.time() * 1000)
            packet["received_unix_ms"] = received
            with self.lock:
                boot, seq = packet["gateway_boot_id"], packet["gateway_seq"]
                advance = True
                if self.previous is not None:
                    old_boot, old_seq = self.previous
                    if boot != old_boot:
                        self.state["gateway_restarts"] += 1
                        self.state.update(frame=None, node=None, health=None, ble={}, light_ack=None, last_frame_ms=0)
                    else:
                        delta = (seq - old_seq) & 0xFFFFFFFF
                        if 1 < delta < 0x80000000:
                            self.state["gateway_gaps"] += delta - 1
                        elif delta == 0:
                            self.state["duplicates"] += 1
                            advance = False
                        elif delta >= 0x80000000:
                            self.state["out_of_order"] += 1
                            advance = False
                if advance:
                    self.previous = (boot, seq)
                self.state.update(packets=self.state["packets"] + 1, last_packet_ms=received, error="")
                if packet["kind"] == protocol.TARGETS and advance:
                    self.state.update(frame=packet, last_frame_ms=received)
                elif packet["kind"] == protocol.NODE_STATUS and advance:
                    self.state["node"] = packet
                elif packet["kind"] == protocol.GATEWAY_STATUS and advance:
                    self.state["health"] = packet
                elif packet["kind"] == protocol.BLE_DIAGNOSTICS and advance:
                    self.state["ble"][packet["role"]] = packet
                    if packet["role"] == "radar" and packet["link"] == "disconnected" and self.state["frame"] and self.state["frame"]["source"] == "live_radar":
                        self.state.update(frame=None, last_frame_ms=0)
                elif packet["kind"] == protocol.LIGHT_ACK and advance:
                    self.state["light_ack"] = packet
                self.log.write(json.dumps(packet, separators=(",", ":")) + "\n")
                self.log.flush()

    def replay(self, path, hz):
        # Replay stays explicitly tagged, even when the original recording was live.
        if not self.connected.wait(15):
            with self.lock:
                self.state["error"] = "Replay did not start: gateway connection unavailable"
            return
        with path.open(encoding="utf-8") as stream:
            for seq, line in enumerate(stream):
                if self.stop.is_set():
                    break
                if not line.strip():
                    continue
                frame = json.loads(line)
                data = protocol.encode_targets(frame, seq=seq & 0xFFFF, source=1)
                try:
                    self.send(protocol.envelope(protocol.TEST_INPUT, data))
                except OSError as exc:
                    with self.lock:
                        self.state["error"] = "Replay interrupted: " + str(exc)
                    return
                time.sleep(1 / hz)


RETIRED = ("This monitor speaks the gateway's protocol from before 0.3.16. Against a gateway today its TCP link drops "
           "every second and the radar node's status is drawn as a person. Use S2I Hub instead (software/hub). Start this "
           "with --old-gateway only to read a gateway that still runs software from before 0.3.16.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-gateway", action="store_true", help="The gateway runs software from before 0.3.16")
    parser.add_argument("--gateway", required=True, help="Gateway IPv4 address from its console")
    parser.add_argument("--transport", choices=["tcp", "udp"], default="tcp")
    parser.add_argument("--output", type=Path, required=True, help="Records directory outside the repository")
    parser.add_argument("--port", type=int, default=8780)
    parser.add_argument("--replay", type=Path, help="JSONL using frame + targets in integer mm and mm/s")
    parser.add_argument("--hz", type=float, default=10)
    args = parser.parse_args()
    if not args.old_gateway:
        raise SystemExit(RETIRED)   # review of 11/23, B-090
    if not 0 < args.hz <= 30:
        parser.error("hz must be in (0, 30]")
    monitor = Monitor(args.gateway, args.output, args.transport)
    receiver = threading.Thread(target=monitor.receive, daemon=True)
    receiver.start()
    if args.replay:
        # Give the gateway time to register this receiver before replay starts.
        def delayed_replay():
            time.sleep(2)
            monitor.replay(args.replay, args.hz)
        threading.Thread(target=delayed_replay, daemon=True).start()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/api/state":
                body = json.dumps(monitor.snapshot()).encode()
                content_type = "application/json"
            elif self.path in ("/", "/index.html"):
                body = (HERE / "index.html").read_bytes()
                content_type = "text/html; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Monitor: http://127.0.0.1:{args.port}/ — records: {monitor.log.name}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        monitor.stop.set()
        server.server_close()
        monitor.disconnect()
        receiver.join(timeout=2)
        monitor.log.close()


if __name__ == "__main__":
    main()

# FallSentry computer monitor

**Retired.** This monitor speaks the gateway protocol from before 0.3.16. With a gateway running newer software its TCP link drops every second and the radar node's status is drawn as a person. Use FallSentry Hub (`software/hub`) instead. `receiver.py` now stops at once unless started with `--old-gateway`, for a gateway that still runs software from before 0.3.16.

Python 3.10 or newer; no external packages required.

```sh
python receiver.py --old-gateway --gateway GATEWAY_IP --output /path/outside-repo/records
```

Open **http://127.0.0.1:8780/**. The computer and gateway must be on a network that permits communication between clients.

The default is a TCP client connecting to gateway port **7402**. It reconnects automatically; the computer does not need an inbound TCP data port. `--transport udp` selects the older UDP 7401 path for compatibility. The display reports which transport is active.

The display shows all received candidate tracks in an isometric room view, with raw sensor X/Y positions and reported Z labels. It does not classify activity or remove extra targets. Frames expire after two seconds without new target data. Live radar, replay and synthetic data have distinct labels.

Records are JSONL files containing reception time, gateway boot ID and sequence, source, node sequence, TI frame number and every received target. Use a records directory outside Git.

## Replay through the gateway

First enable `s2i_test_input on` in the gateway's local shell. Then run:

```sh
python receiver.py --old-gateway --gateway GATEWAY_IP --output /path/outside-repo/records \
  --replay /path/converted-recording.jsonl --hz 10
```

Each input line has this shape. Positions and velocities are integers in millimetres and millimetres per second:

```json
{"frame":512,"targets":[{"id":0,"x_mm":-800,"y_mm":2200,"z_mm":0,"vx_mm_s":100,"vy_mm_s":0,"vz_mm_s":0}]}
```

The input travels over the selected Wi-Fi transport to the gateway and returns through its normal output queue. TCP is the default. The source remains `replay`, even if the recording originally came from a live radar. Disable test input after the run. Only run one receiver against a gateway at a time. If its connection fails during replay, the sender stops that run instead of silently restarting the sequence.

## LAN format v1

The 20-byte header uses network byte order: magic `S2IG`, version u8, kind u8, gateway boot ID u32, gateway sequence u32, uptime u32, payload length u16. Kinds are HELLO 0, targets 1, node status 2, gateway health 3, BLE diagnostics 4, light ACK 5 and replay input 129.

Targets and node status use the little-endian BLE v1 format in `firmware/common/s2i_ble.h`. The targets payload is `9 + 13*n` bytes, with up to 12 targets. Node status is exactly 38 bytes. Invalid versions, lengths, source values and duplicate track IDs are rejected.

BLE diagnostics use the gateway-owned 40-byte `!4BHH8I` format documented in `firmware/gateway/README.md`. The page displays each role's connection state, MTU, missing sequence values, duplicates, late packets, malformed packets and queue drops. Link epochs count HCI connections, including connections that fail before subscription. This payload does not change the node BLE format. A light ACK is exactly three little-endian bytes, `<HB`.

TCP uses the same envelopes, with a bounded stream decoder for split and combined reads. UDP sequences reveal missing packets but do not recover them. A successful socket send does not prove reception or durable storage by the computer; compare both records during testing. The display clears old frames rather than holding stale positions when data stops.

Run protocol tests with:

```sh
python -m unittest discover -s software/monitor/tests -v
```

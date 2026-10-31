# S²I Hub

The local backend for one S²I room. Everything from the gateway enters the Hub first. The Hub records it, tracks device state, judges zones and serves a live page. Service rules and actuator commands will run here as well.

Python 3.12. The Hub only listens on the computer's loopback interface; it has no user accounts yet.

```sh
python -m venv ~/.s2i/venvs/hub
~/.s2i/venvs/hub/Scripts/python -m pip install -r software/hub/requirements.txt
~/.s2i/venvs/hub/Scripts/python software/hub/app.py
```

`app.py` starts the Hub and opens it in a window of its own, and stops the Hub a few seconds after the last window closes. It has no console, so the Hub's output goes to `~/.s2i/hub/hub.log`. `icon.ico` is its desktop icon. `run.py` starts the Hub alone, for **http://127.0.0.1:8785/** in a browser. The gateway accepts one TCP receiver, so stop `software/monitor` first. Other tools should read from the Hub rather than from the gateway.

With no options the Hub searches the computer's own networks for a gateway. It tries TCP 7402 on the /24 around each private address and accepts only a reply in LAN v1, so it finds the gateway again on a new hotspot without a configured address. If a found gateway stops answering, it searches again.

| Option | Purpose |
| --- | --- |
| `--gateway HOST[:PORT]` | Connect to this gateway, or `auto` to search. Repeat for more. Port 7402 by default |
| `--simulate` | Add a built-in gateway. Its data is tagged synthetic and it can rehearse a firmware update |
| `--recordings DIR` | Offer another folder of JSONL recordings for replay |
| `--data-dir DIR` | Timeline database and raw records. Default `~/.s2i/hub`. These hold room positions, so keep them outside Git |

## The room

The window opens on a 3D wooden model of the room with the radar on its south wall, in the radar's own coordinates. The furniture is a design model. Figures and areas are measured. Walls facing the camera drop out of the way as the view turns.

A sentence at the top says what is happening, such as "Someone is by the bed". Each radar track is a wooden figure, and the floor glows warm in any area someone is standing in. Without fresh frames an area reads Not sure, never Empty. A figure is drawn from smoothed positions for display only. Records keep the raw values.

The interface uses plain words. An area is a zone in the API and the records, someone is a track, an update is a radar frame, and software is firmware.

| Page | Purpose |
| --- | --- |
| Home | The live room, its areas, what is coming next and recent activity. During a restart a card follows the update step by step |
| Areas | Draw and edit areas on the floor plan, and go back to an older layout |
| Devices | Every device on one string, the details of the selected one, radar updates over the last minute and software history |
| History | What happened, with a filter, and the recordings to play back |

## Sources stay labelled

Live radar, recordings and practice data use the same pipeline and never share a label. A recording stays `replay` even if it was live when recorded. The label at the top right names the frames on screen as Live, Recording or Practice, and it reads **Not connected** when there are none. A position older than 2 seconds is not drawn.

## Following a firmware update

The Hub times each restart from the packets alone, without help from the phone:

| Phase | From | To |
| --- | --- | --- |
| Bootloader | Last packet of the old boot | Start of the new boot, from the new image's uptime |
| Boot to Wi-Fi | Start of the new boot | First packet of the new boot |
| Wi-Fi to first radar frame | First packet of the new boot | First target frame |

Version comes from a request the Hub sends after connecting. Firmware older than 0.2.1 rejects that request and adds one to its rejected-packet counter, and the page shows the version as not reported. An image running as a test appears as **Test image** until it confirms itself.

## Device states

| State | Meaning |
| --- | --- |
| Online | Link subscribed and reporting |
| Connecting | BLE setup in progress |
| Not connected | The gateway reports no link |
| Stale | Subscribed, but no report for 5 seconds (SRS-03) |
| Unknown | The Hub cannot reach the gateway, so it knows nothing about the node. Never treated as offline or empty |

## Link quality and alerts

Alerts come from the same packets as everything else and use their time, so a recording of a bad link raises the same alerts when replayed.

| Alert | Raised when |
| --- | --- |
| Frames low | Below 8 of the radar's 10 frames each second, 15 seconds after subscribing. Clears at 9 |
| Frames dropped | The node could not send 5 or more frames in a minute |
| Repeated reconnects | 3 or more connection attempts in a minute |
| Radar not connected | The link is down for 30 seconds while the gateway is up |
| Radar silent | Stale, as defined above |
| Gateway silent | No packets for 2 minutes. A firmware swap is shorter, so an update does not raise it |

## Zones and occupancy

A zone is a rectangle in radar coordinates, in metres: x to the radar's right, y away from it. Draw on the **Areas** page, or use the form for exact edges. A new room starts with zones that fit the demo model. Each different layout is kept as a numbered file that never changes. Going back makes an earlier one current without adding a file, and saving a layout that already exists uses that one again. Unsaved changes stay in the window until they are saved or undone, so going back waits for that.

| State | Meaning |
| --- | --- |
| Occupied | A track stayed in the zone for 0.3 seconds. It is a track, not a confirmed person |
| Empty | Fresh frames for 10 seconds with no track in the zone |
| Unknown | No fresh frames, or not yet observed for long enough |

A track leaves when it is 0.15 m past the edge for 1 second. When frames stop, every zone becomes Unknown, including an Occupied one, and Empty must be observed again afterwards (SRS-03). Zones run on replays and simulated data too, under that source's label.

## Command line

`software/hub/s2i.py` talks to a running Hub and needs only the Python standard library.

```sh
python software/hub/s2i.py status
python software/hub/s2i.py check
```

`check` exits 0 only when every gateway is connected, the radar is online and nothing is alerting, so a test script can wait on it. The other commands are `timeline`, `history`, `recordings`, `replay`, `stop`, `zones` and `restore`.

## API

| Route | Purpose |
| --- | --- |
| `GET /api/state` | All gateways with link quality, alerts and zones, current replay, layout version |
| `GET /api/windows` | How many pages are connected. `app.py` stops the Hub when this stays at 0 |
| `GET /api/devices` | Version, states, link quality and alerts for each gateway |
| `GET /api/devices/{gateway}/history` | Firmware versions and restarts, from the stored timeline |
| `GET /api/rooms/default/layout` | Current layout |
| `PUT /api/rooms/default/layout` | Save `{"zones": [...]}` and make it current |
| `GET /api/rooms/default/versions` | Each saved layout once, and which is in use |
| `POST /api/rooms/default/restore` | `{"version": 2}` makes that layout current and adds nothing |
| `POST /api/rooms/default/template` | Makes the demo room zones current |
| `GET /api/timeline?gateway=&after_id=&limit=` | Connections, restarts, versions, alerts and zone events |
| `GET /api/recordings` | Recordings available to replay |
| `POST /api/replay` | `{"recording": "name.jsonl", "speed": 1}` |
| `DELETE /api/replay` | Stop the replay |
| `POST /api/sim/update` | Rehearse an update on the built-in gateway |
| `WS /ws/live` | `state` every second, plus `frame` and `timeline` as they happen |

Interactive documentation is at `/api/docs`. Requests carrying a foreign `Origin` or `Host` are refused, because room positions are private.

## LAN format additions

These extend LAN v1 in [`software/monitor`](../monitor/README.md). The gateway only sends `GATEWAY_INFO` when asked, so `software/monitor`, which rejects unknown kinds, keeps working.

| Kind | Direction | Payload |
| --- | --- | --- |
| 130 `INFO_REQUEST` | Hub to gateway | None |
| 6 `GATEWAY_INFO` | Gateway to Hub | 16 bytes: format 1, major, minor, patch, flags (bit 0 = image confirmed), 3 reserved, first 8 bytes of the Memfault build ID |

## Layout

| Path | Contents |
| --- | --- |
| `s2i_hub/protocol.py` | LAN and BLE payload encoding |
| `s2i_hub/state.py` | One gateway's state, derived only from packets. Every change becomes a timeline note |
| `s2i_hub/health.py` | Link quality and alerts. Pure logic |
| `s2i_hub/zones.py` | Zone events and occupancy. Pure logic |
| `s2i_hub/rooms.py` | Numbered room layouts |
| `s2i_hub/hub.py` | Connects sources to the state, the records and the subscribers |
| `s2i_hub/discover.py` | Finds a gateway on the local networks |
| `s2i_hub/sources/` | Gateway TCP client, replay, and the built-in gateway |
| `s2i_hub/store.py` | SQLite timeline and JSONL records |
| `s2i_hub/api.py` | REST, WebSocket and the page |
| `web/` | The application window. No build step |
| `web/stage/` | The 3D room: model, lines, tracks and camera |
| `web/vendor/` | Three.js 0.160.0 and its licence, so the window needs no network |
| `app.py` | Desktop launcher |
| `s2i.py` | Command line |

A new data source feeds `Hub.on_packet`. A new page reads `/api/state` or `/ws/live`. Replay runs recordings through the same path as a live gateway, so a recording can serve as a test.

Actuator commands are not in the Hub yet: the gateway has no path for them.

## Tests

No hardware needed. The built-in gateway is a real TCP server speaking LAN v1.

```sh
cd software/hub
python -m unittest discover -s tests
```

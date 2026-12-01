# FallSentry room gateway

Board: nRF7002 DK, application core `nrf7002dk/nrf5340/cpuapp`.
SDK: nRF Connect SDK **v3.4.0**, built with sysbuild.

The live data path is radar → XIAO over 3.3 V UART → BLE → gateway → Wi-Fi → computer. The BLE profile implements the node receiver on top of the G1 Wi-Fi transport. Its scanner is off at boot. The gateway's UART is for local provisioning and diagnostics.

## Build profiles

| Profile | Configuration |
|---|---|
| G0 | `prj.conf` + `sysbuild.conf`: signed startup and external Flash |
| G2 | G0 + `g2.conf` + `sysbuild-g2.conf`: Wi-Fi, two BLE central slots, one SMP peripheral slot, Memfault |
| G1 | G2 + `g1.conf`: TCP data transport, UDP compatibility and explicitly tagged replay input |
| BLE | G2 + `ble.conf`: radar targets/status and light ACK receiver, with manual scan control |

Keep source and build paths free of spaces on Windows. The adjacent `firmware/common/s2i_ble.h` is shared with the XIAO firmware. A copied source tree can pass `-Ds2i-gateway_S2I_COMMON_DIR=<path>` through sysbuild to locate that header.

Example from an initialized NCS v3.4.0 workspace, using absolute paths without spaces:

```sh
west build --sysbuild -b nrf7002dk/nrf5340/cpuapp -d /path/build /path/firmware/gateway -- \
  -DSB_EXTRA_CONF_FILE="/private/signing.conf;/path/firmware/gateway/sysbuild-g2.conf" \
  -DEXTRA_CONF_FILE="/path/firmware/gateway/g2.conf;/path/firmware/gateway/g1.conf"
```

The local signing configuration contains `SB_CONFIG_BOOT_SIGNATURE_KEY_FILE="/private/team-key.pem"`. Generate an ECDSA P-256 key with MCUboot imgtool and keep it outside the repository. Use that same key for MCUboot and update images. A different key cannot update an existing gateway.

## Memory layout

| Memory | Partition | Offset | Size |
|---|---|---:|---:|
| Internal | MCUboot | `0x00000` | 128 KiB |
| Internal | Primary application | `0x20000` | 832 KiB |
| Internal | Settings | `0xf0000` | 16 KiB |
| Internal | Memfault coredump | `0xf4000` | 48 KiB |
| SPI NOR | Secondary application | `0x00000` | 832 KiB |
| SPI NOR | Swap scratch | `0xd0000` | 4 KiB |

The external `mx25r64` is SPI Flash, not the QSPI peripheral used by the Wi-Fi chip. MCUboot and the application share the partition definitions. MCUboot links into `boot_partition`; the application links into `slot0_partition`.

On the nRF7002 DK the short-range radio shares the Wi-Fi antenna. The separate-antenna path measured 36 dB weaker on our board and failed connections at 10 cm. The application configures the SR RF switch before Bluetooth startup, and configures nRF70 non-PTA/PTA registers when Wi-Fi starts and again for the connected band. MPSL coexistence is enabled on both cores, following NCS 3.4.0 `samples/wifi/ble_coex`. The controller reserves eight ACL TX buffers to match the host's TX contexts. Disabling the general network shell saves Flash while retaining Wi-Fi provisioning, S2I commands and stack diagnostics.

## Provision and run

Add Wi-Fi credentials using the Gateway Wi-Fi card in the [Hub](../../software/hub/README.md), or the local UART shell. Credentials are stored in NVS, two networks at most. From version 0.2.4 the gateway tries the first, and moves to the next each time one fails. Zephyr's own stored connect stops at the first network that accepts the request, so older images never reach the second. Do not put passwords in source or build configuration committed to Git. The console reports the assigned IPv4 address after DHCP.

Start the [Hub](../../software/hub/README.md) or the older [computer monitor](../../software/monitor/README.md). The main connection is **TCP 7402**, started after the gateway receives an IPv4 address. The receiver reconnects automatically and registers with a HELLO; only one TCP receiver is active at a time. UDP **7401** remains a compatibility option with a 30-second HELLO lease. A registered TCP client takes priority over UDP. The HTTP display binds to the computer's loopback interface.

Replay input is disabled at boot. `s2i_test_input on` enables explicitly tagged replay or synthetic frames from the registered receiver; `s2i_test_input off` disables it. A `live_radar` tag is rejected on this test-input path. This test exercises Wi-Fi transport; it does not establish a live radar-to-gateway BLE link. TCP handles fragmentation and retransmission within an online session. It does not provide persistent storage of target frames while the computer is disconnected. Send failures close the stream and increment the error count; queues remain bounded.

## Device diagnostics

Version **0.2.0** supports Memfault uploads over Wi-Fi HTTPS. Keep `CONFIG_MEMFAULT_NCS_PROJECT_KEY="UNCONFIGURED"` in the repository. Supply the real value through an additional configuration file outside the source tree, after `g2.conf`. Keep that file and builds containing it private. The CI build uses the placeholder and cannot upload.

| Command | Purpose |
|---|---|
| `s2i diagnostics` | Show the device serial, firmware version, Build ID, uptime and coredump state |
| `s2i upload` | Collect a heartbeat and upload queued diagnostics through Wi-Fi |
| `s2i network` | Check IPv4 routing, DNS and TCP reachability to the cloud |
| `s2i crypto` | Check temporary P-256 key operations; reports status codes only |

Uploads run on a separate thread. They require an IPv4 connection and are started manually. The heartbeat includes real gateway uptime, Wi-Fi reconnects and transport counts. Transport counts cover the active source, including tagged replay; they are not a count of guests. Target coordinates, bed readings and bathroom histories are not metric fields.

The TLS configuration retains certificate and hostname verification. It enables ECDHE-RSA with P-256 key generation, public-key export and agreement. The tested nRF7002 DK build uploaded heartbeats and one deliberate assertion coredump over HTTPS. Its upload thread retained more than 3 KiB of unused stack. This test did not exercise simultaneous live radar traffic and cloud upload.

For a fault demonstration, upload the **application's** `zephyr.elf` from the exact flashed build to Memfault Symbol Files. Match its GNU Build ID with `s2i diagnostics`; a version label alone is not enough. Then `mflt test assert` deliberately reboots the gateway and saves a coredump. After Wi-Fi returns, run `s2i upload` and check the decoded issue and device report in Memfault. The dump captures the faulting stack; full data, BSS, other task regions and full thread stacks are disabled. This is a diagnostic test build, not a production privacy assessment.

## Firmware updates over BLE

The image version comes from `VERSION`; increase it for every image you distribute. The build produces `zephyr.signed.bin`, signed with the team key.

1. In nRF Device Manager, connect to `S2I-Gateway`, open **Image**, select the signed `.bin` and start with **Test and Confirm**.
2. The image is written to the secondary slot in external SPI NOR (about one minute). The gateway then resets and MCUboot swaps the slots, which takes about 90 seconds; the app may report a timeout during the swap.
3. From version 0.2.4 a three-minute watchdog resets an image that hangs, and MCUboot feeds it during the swap. The new image confirms itself 10 seconds after startup if the external Flash and network services are ready. In the app's advanced view, **Read** shows the new version in slot 0 as Active and Confirmed.

Tested failure handling:
- An image signed with another key, or whose contents do not match its hash, is rejected by MCUboot; the running image stays.
- An interrupted upload resumes from the last received offset when restarted.
- An image that does not confirm itself is reverted to the previous image at the next reset.

Only the application core is updated over BLE; the network core image stays fixed.

## Serial recovery

MCUboot also accepts signed images over the UART. Hold Button 1 while pressing RESET; LED 1 stays on while MCUboot waits. It enters the same mode when the primary slot has no valid image. Upload with `nrfutil mcu-manager serial image-upload --image-number 0 --firmware zephyr.signed.bin`, then `nrfutil mcu-manager serial reset`. The image goes straight into the primary slot and is checked against the team key at the next boot. A full image takes about three minutes at 115200 baud.

Because recovery uses the UART, MCUboot logs over RTT. MCUboot changes need a wired programmer; BLE updates replace only the application.

## BLE receiver

`s2i_ble nearby` listens for 4 s and prints each connected node as `LINK` and up to 16 devices it heard as `HEARD`, keeping the closest.

`s2i_ble status` shows mode, scanning and setup phases. `s2i_ble stop` stops scanning and disconnects only connections owned by this client. SMP peripheral connections remain independent.

From version 0.2.1 the gateway starts radar-only matching (`s2i_ble live_radar`) by itself the first time it receives an IPv4 address after boot. `s2i_ble stop` turns this off until the next reboot.

`s2i_ble live` explicitly enables matching the agreed radar and light service UUIDs. Subscribing to radar targets starts sensing in the current XIAO firmware, so coordinate this command with the node developer. Nodes are identified by service UUID, not name or a hard-coded MAC address. One node per role is selected; deployments with multiple same-role nodes will need explicit enrollment.

Connection setup is serialized: connect, MTU exchange, service discovery, initial radar status read (38 bytes from nodes before 11/2, 41 after; 38 to 64 accepted), status subscription, then targets subscription. The radar link requires MTU ≥168 so a 12-target frame fits without truncation. The light link subscribes to ACKs. From 0.3.12 the gateway writes each light command from the Hub (LAN kind 131) to the light node's command characteristic, one at a time, and answers with a *busy* ACK of its own when it cannot; from 0.3.13 it passes on 13-byte effects as well as 7-byte steady colours. Disconnects retry after at least two seconds. Control-event overflow disables the receiver until reboot.

Callbacks copy into bounded queues. The transport worker validates exact length, source, count and unique IDs. Empty frames are valid; all targets in a valid frame are retained. Sequence accounting handles 16-bit wrap, gaps, duplicates and late packets. A reconnect, changed node boot ID or changed source starts a new sequence baseline. These resets do not count as missing packets. Duplicate/late packets are counted and do not overwrite current data.

The LAN v1 envelope preserves the BLE payload unchanged. Kind 4 adds a gateway-owned 40-byte diagnostics payload (`!4BHH8I`): version, role, link state, source, MTU, reserved, node boot ID, link epoch, valid packets, missing sequence values, duplicates, late packets, malformed packets and queue drops. Role 0 is radar and 1 is light; link states are 0 disconnected, 1 connecting and 2 subscribed. Source 255 means unknown. Kind 5 carries the unchanged three-byte light ACK. Diagnostics do not change the shared BLE interface.

From version 0.2.1 a registered receiver can send kind 130 with no payload. The gateway answers with kind 6, 16 bytes: format 1, major, minor, patch, flags (bit 0 set once the image is confirmed), three reserved bytes and the first eight bytes of the Memfault build ID. Kind 6 is never sent unprompted, so receivers that reject unknown kinds are unaffected.

From version 0.3.14 the registered receiver can send kind 132 for each check-in and staff alert: 4 bytes, format 1, event (1 check-in, 2 alert), kind of concern (1 on the floor, 2 a bed or sofa wait, 3 not moving) and flags (bit 0 = fast drop). The gateway adds one to the Memfault metric `room_care_checks` or `room_care_alerts`. An alert is also a `room_care_alert` trace event, with the kind of concern as its status plus 8 after a fast drop, and about 3 s later the gateway uploads what is queued, without closing a heartbeat or checking for a release, at most once a minute. Anything else in a kind 132 message is refused and counted as rejected.

`s2i_ble test` selects private fixture services `68d5f001-760d-4b95-a9c4-790ade7bd708` and `68d5f101-760d-4b95-a9c4-790ade7bd708`. This mode cannot match the real radar or light service UUID. It is for PC peripheral fixtures with synthetic/replay tags, not proof of a live radar connection. Firmware tests under `tests/rx_stream` cover sequence boundaries and reset accounting; run with Zephyr Twister on `qemu_cortex_m3` where QEMU is installed.

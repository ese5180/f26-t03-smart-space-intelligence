# Device health and local communication

[Back to the project](../README.md)

## Our choice: Memfault

Memfault helps us find firmware and connection problems across the Nordic devices. It records information such as software version, uptime and reboot reason. Its firmware SDK is already included in nRF Connect SDK, with an official Nordic integration guide. We use the course's nRF Connect SDK 3.4.x release.

The first integration is on the nRF7002 DK gateway. After that, XIAO nodes can send their own diagnostic packets over BLE for the gateway to forward. Each board keeps its own device ID so a failed curtain controller can be distinguished from a failed sensor. The TI radar retains TI firmware. Gateway counters can report a lost radar UART stream.

| Information | Purpose |
| --- | --- |
| Device ID and firmware version | Find the board and build involved |
| Uptime and reboot reason | Spot restarts and unstable firmware |
| BLE disconnect count and reconnect failures | Find wireless faults |
| Radar UART errors and missing frames | Diagnose the radar link |
| Actuator timeouts and end-switch faults | Diagnose an unfinished command |

Only technical health fields enter these reports. Position tracks, bed pressure and bathroom activity stay in the room. Full RAM crash dumps remain disabled in builds processing guest data because a dump could contain those values. Synthetic development data can support separate crash-debugging tests.

Memfault uploads use HTTPS. If the Internet is unavailable, the gateway continues local rules and BLE control. The health uploader uses a bounded queue and reports any dropped diagnostic records after reconnecting. Cloud access is outside the path used to turn on a light.

## Room communication

| Link | Selected transport | Data |
| --- | --- | --- |
| TI radar to gateway | Short voltage-matched UART | Processed radar positions and movement |
| Bed, bathroom and entry to gateway | Encrypted BLE GATT | State changes, pressure-change events and health |
| Gateway to lights and curtain | Encrypted BLE GATT | Numbered commands and acknowledgements |
| Gateway to PC | MQTT over TLS on local Wi-Fi | Engineering room state, track updates and room-profile changes |
| Local broker to browser | Secure WebSockets | Live dashboard updates |
| Gateway to Memfault | HTTPS | Firmware and reliability records |

The PC hosts the local broker and dashboard. A Wi-Fi access point provides the room network. Authentication limits who can publish a room profile or subscribe to live engineering data. TLS certificates are checked. A private demonstration network avoids relying on a hotel's production network.

Live track messages are not retained by the broker. Each message includes a sequence number and freshness information. The dashboard marks a lost stream rather than leaving an old person marker looking live. A room profile has one version shared with the gateway. The gateway stores the active profile and continues its rules when the PC disconnects. The browser needs the PC and local network for live viewing.

## Firmware updates

Nordic devices use signed MCUboot images. A staged update must pass signature checks and boot successfully before becoming permanent. BLE nodes use an authenticated update path through the gateway or an authorized maintenance tool. Firmware version and reboot results appear in Memfault. This update mechanism needs its own implementation and failure tests. Memfault does not replace image verification.

## First integration checks

Start with a gateway reboot event and firmware-version record in Memfault. Add one connection-error counter, then test a loss of Internet while local lighting still works. Forward a diagnostic record from one XIAO before extending that path to every node. Inspect the fields sent to the cloud and test that an altered Nordic firmware image is rejected.

## Why this fits the prototype

Our dashboard and room rules run locally. Memfault adds firmware diagnostics to that design. AWS IoT Core would be useful for a later cloud message broker or fleet-command service. It would add a second application backend before we need one.

References: [Nordic integration](https://docs.memfault.com/docs/mcu/nordic-nrf-connect-sdk-guide), [diagnostic data transport](https://docs.memfault.com/docs/mcu/data-from-firmware-to-the-cloud), [AWS IoT Core](https://docs.aws.amazon.com/iot/latest/developerguide/what-is-aws-iot.html).

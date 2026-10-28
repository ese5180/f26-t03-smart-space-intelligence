# S²I — Smart Space Intelligence

## Understand Spaces Without Cameras

**PRIVATE · INTELLIGENT · ADAPTIVE**

Premium room experiences need more context than a motion sensor can provide. Private spaces need a better option than video.

![S²I hotel room concept](docs/assets/hotel-concept.png)

*Concept illustration from our pitch deck. The room model is a design, not a radar scan.*

S²I combines mmWave sensing with small wireless nodes and a local context engine. Our first market is large U.S. luxury hotels, especially new properties and hotels planning a renovation.

[Sensor selection and wiring](docs/sensing-nodes.md) · [Hardware BOM](docs/bom.md) · [Room services](docs/room-services.md) · [Device health](docs/device-management.md)

| Customer question | Our answer |
| --- | --- |
| Why would a hotel care? | Offer gentle night lighting and useful room controls without video in bedrooms or bathrooms. |
| What makes S²I different? | Combine approximate location with bed, bathroom and door observations, then run service rules inside the room. |
| Why is it a platform? | The room map and context engine stay the same. Each service uses the observations it needs. |

**ESE 5180, Team T03, Velo**

| Team member | Email |
| --- | --- |
| Jiaan Zhang | jiaanz7@engineering.upenn.edu |
| Weiye Zhai | zhaiwy@engineering.upenn.edu |
| Fengyu Wu | ericwu77@engineering.upenn.edu |

## Concept Development

### Product Function

S²I gives indoor spaces camera-free awareness of occupancy, approximate zones and movement. Four sensing nodes report to a local gateway that combines their observations and controls wireless room devices. We focus on hotels, where this context can support night guidance lighting while detailed sensing stays inside the room.

### Product and classroom demonstration

| | Full hotel design | Portable classroom demo |
| --- | --- | --- |
| Sensing | Main mmWave, bed, bathroom and entry nodes | One TI IWRL6432BOOST in the visible demo area |
| Gateway | nRF7002 DK with local context engine | The same Nordic gateway |
| Connections | Short radar-to-gateway UART, BLE for the other sensors and actuators, Wi-Fi dashboard | The same connections, with the additional sensing nodes left out of the portable setup |
| Services | Night guidance using several sensors | Four light sections and a miniature curtain |
| Visualization | Engineering room states | Approximate XY position in an editable 3D room model |

The demo is a portable way to show the sensing and control chain. Bed occupancy and presence in an enclosed bathroom need their own sensors. Naming a classroom corner Bathroom Zone does not make it a measurement behind a wall.

The nRF7002 DK is available and the TI radar has been ordered. XIAO nRF52840 boards are available from the course lab for the sensing and actuator nodes. The prototype uses 5V NeoPixel RGB strips, an FS90R curtain servo and two roller limit switches. The bed, bathroom and entry sensors below extend the same BOM. Ten hotel emails are awaiting replies.

### Target Market & Demographics

**Primary market: large U.S. luxury hotels.** We would approach owners and operators before a new build or renovation, when room controls, mounting positions and low-voltage power can still be planned. The first step would be one sample room, followed by an agreed installation and maintenance plan.

| Question | Our answer |
| --- | --- |
| Who uses it? | Guests use room services. Facilities, housekeeping and maintenance staff see approved service and device information. |
| Who buys it? | Hotel operators, owners and management groups. A room-controls integrator may help specify and install it. |
| Who benefits first? | Guests who want a gentle path light at night and room controls that do not require a camera. We have not chosen an age group. |
| Where does it start? | A sample guest room in a large luxury property, with a path to repeating the setup across similar rooms. |

#### Examples of hotel brands

JW Marriott and The Ritz-Carlton are examples of luxury hotel brands. Both logos come from [Marriott's brands page](https://www.marriott.com/brands.mi).

| JW Marriott | The Ritz-Carlton |
| :---: | :---: |
| <img src="docs/assets/jw-marriott.jpg" alt="JW Marriott logo" width="150"> | <img src="docs/assets/ritz-carlton.jpg" alt="The Ritz-Carlton logo" width="150"> |

Our first installation would be one sample room in this type of property.

#### Market size and expected capture

CoStar's March 2026 report lists rooms under construction and their share of existing rooms. Dividing the count by that share gives an approximate room base. The percentages are rounded, so the estimates are rounded too. [1]

| Category | Rooms under construction | Share of existing rooms | Estimated existing rooms |
| --- | ---: | ---: | ---: |
| Luxury | 8,039 | 4.5% | 179,000 |
| Upper Upscale | 13,932 | 2.0% | 697,000 |
| Upscale | 31,204 | 3.3% | 946,000 |
| **Broader expansion pool** | | | **About 1.82 million** |

```mermaid
pie showData
    title Estimated U.S. rooms, thousands
    "Luxury" : 179
    "Upper Upscale" : 697
    "Upscale" : 946
```

Luxury is our starting category. The large properties ready to install new room technology form a smaller subset that we have not counted. Upper Upscale and Upscale are expansion categories, rather than equally strong initial customers. AHLA's 5.7 million rooms cover all U.S. lodging and are not our initial market. [2]

We keep $250 per room as an **illustrative selling-price assumption**, not a finished package quote or a proven installed cost. The production radar, integration work, enclosure and installation could change it substantially. Development-board costs cannot establish a commercial margin.

| Scenario at $250 per room | Rooms | One-time revenue |
| --- | ---: | ---: |
| All rooms in the Luxury category | About 179,000 | About $45 million |
| Broader category pool | About 1.82 million | About $455 million |
| Early adoption example: 10 hotels with 200 rooms each | 2,000 | $500,000 |

The early adoption example would cover about 1.1% of the estimated Luxury room base within three years of a commercial launch. It is a planning scenario. Installation cost, hotel willingness to pay and any software fee need separate evidence.

#### Competitors and positioning

| Competitor | Existing strengths | What we would compare in a pilot |
| --- | --- | --- |
| [Honeywell INNCOM](https://buildings.honeywell.com/us/en/brands/our-brands/hospitality/what-we-do/inncom-system/inncom-premium) | Hotel energy management and connected guest room controls | Whether spatial and bed context improves a chosen service beyond occupancy control |
| [Schneider Electric Connected Room](https://www.se.com/ca/en/work/solutions/hotels/guest-room-management/) | Connected room comfort, lighting and building integration | Installation effort and the value of adding room zones |
| [Lutron myRoom](https://www.lutron.com/us/en/controls/systems/hospitality-systems) | Hospitality lighting, shades and room controls | Local service behavior and compatibility with existing equipment |
| [Aqara Presence Sensor FP2](https://aqara.com/en/product/presence-sensor-fp2/) | Camera-free mmWave presence and configured zones | Whether separate bed and bathroom observations help in occluded areas |

Smart hotel controls and camera-free sensing already exist in the U.S. Our proposed difference is the combination of distributed observations, a configurable room map and local service rules. A successful pilot must show why that combination is worth the extra installation and maintenance.

<img src="https://honeywell.scene7.com/is/image/Honeywell65/ba-bms-D1-528-6V-Front" alt="Honeywell INNCOM D1 thermostat" width="150">

*An existing hotel-room product: [Honeywell INNCOM D1 thermostat](https://buildings.honeywell.com/us/en/products/by-category/control-panels/building-controls/thermostats/honeywell-inncom-d1-thermostat). Image from Honeywell.*

### Stakeholders

We will focus our outreach on large luxury hotels that already use digital guest services or in-room controls. At those hotels, we hope to speak with a hotel manager, facilities manager, housekeeping manager, or maintenance staff member. We want to ask what information would actually help, whether night guidance lighting would be useful, and whether several sensors in each room would be practical to install and maintain. We also want to hear how guests feel about camera-free sensing.

Our outreach targets are below. We ask each hotel team to forward the questions to Rooms Operations or Engineering.

| Hotel | Why we chose it | Public email and team |
| --- | --- | --- |
| [ARIA Resort & Casino](https://newsroom.mgmresorts.com/download/ARIA%2BResort%2BCasino%2BFact%2BSheet%2B2026%2B%281%29.pdf) | 4,002 rooms; guests can control lights and curtains from the room. | [frontdesk@aria.com](https://aria.mgmresorts.com/en/contact-us.html), front desk |
| [The Venetian Resort](https://www.venetianlasvegas.com/content/dam/vlv/meetings/downloadable-pdfs/csr-report.pdf) | More than 7,000 suites; its [published room standards](https://www.venetianlasvegas.com/content/dam/venetian/resort/about/business/sustainable-development-standards.pdf) discuss occupancy, door sensors, and lighting controls. | [LV_Hotel_GuestRelationsTeam@VenetianLasVegas.com](https://www.venetianlasvegas.com/resort/contact.html), guest relations |
| [Bellagio](https://newsroom.mgmresorts.com/download/Bellagio%2BFact%2BSheet%2B2026%2B%281%29.pdf) | 3,933 rooms; some renovated rooms have [motion-sensor bathroom lights](https://newsroom.mgmresorts.com/2023-03-30-Bellagio-Embarks-On-110-Million-Transformation-Of-Spa-Tower-Rooms-And-Suites). | [guestexperience@bellagioresort.com](https://bellagio.mgmresorts.com/en/amenities/guest-services.html), guest experience |
| [Wynn Las Vegas and Encore](https://press.wynnlasvegas.com/) | About 4,700 rooms across two luxury towers; the hotel lists [voice-based room controls](https://www.wynnlasvegas.com/luxurymagazine). | [hotelsales@wynnlasvegas.com](https://www.wynnlasvegas.com/about-us/contact-information), hotel sales |
| [Fontainebleau Las Vegas](https://www.fontainebleaulasvegas.com/rooms-and-suites/) | 3,644 rooms; some rooms have [electronic drapes and a service-request system](https://www.fontainebleaulasvegas.com/rooms-and-suites/all-accommodations/platinum-rooms/). | [salesinquiries@fblasvegas.com](https://www.fontainebleaulasvegas.com/uploads/2025/07/Sales-Brochure-December-2024-Update_20250716.pdf), sales |
| [Resorts World Las Vegas](https://www.rwlasvegas.com/wp-content/uploads/2025/05/SLE-00294_SalesKit_Updates_042825_WithBleed.pdf) | 3,506 rooms across three hotel brands; rooms have keyless entry. | [HotelSales@rwlasvegas.com](https://www.rwlasvegas.com/wp-content/uploads/2025/03/CCW-00050_Update_UniqueVenuesGuide_v2_Digital_B-1-1.pdf), hotel sales |
| [The Cosmopolitan of Las Vegas](https://newsroom.mgmresorts.com/press-releases?item=122992) | More than 3,000 rooms; guests can use the [Rose digital concierge](https://cosmopolitanlasvegas.mgmresorts.com/en.html). | [resortservices@cosmopolitanlasvegas.com](https://cosmopolitanlasvegas.mgmresorts.com/en/contact.html), resort services |
| [Caesars Palace](https://newsroom.caesars.com/Property-Fact-Sheets/Caesars-Palace/) | 3,980 rooms; Caesars has [documented digital guest messaging](https://investor.caesars.com/node/22441). We will ask whether it is still used. | [luxurysales@caesars.com](https://newsroom.caesars.com/press-releases/press-release-details/2026/Caesars-Palace-Welcomes-a-New-Era-of-Opulence-as-it-Unveils-All-New-Presidential-Villas-and-Sky-Villas/default.aspx), luxury sales |
| [W Las Vegas](https://newsroom.mgmresorts.com/2024-12-18-W-LAS-VEGAS-DEBUTS-AT-MANDALAY-BAY) | 1,117 suites; [MGM lists it as supporting digital room keys](https://www.mgmresorts.com/en/app.html). | [WInsider@wlasvegas.com](https://wlasvegas.mgmresorts.com/en/contact-us.html), hotel concierge |
| [Encore Boston Harbor](https://press.encorebostonharbor.com/press-releases/hotel-spa/encore-boston-harbor-now-open/s/9fa65d8a-3434-4f9b-827a-3c09cb0f9246) | 671 rooms; rooms have iPad and voice controls for lights and other settings. | [info@encorebostonharbor.com](https://www.encorebostonharbor.com/about-us/contact-information), general inquiries |

We emailed all ten hotel contacts on **September 24, 2026**. We are waiting for replies.

Hotel owners, developers and room-controls integrators influence renovation budgets and installation choices. We want to understand their room specifications, preferred interfaces and sample-room process.

### Sensor selection

| Node | Selected prototype part | Signal and power | Observation |
| --- | --- | --- | --- |
| Main spatial node | TI IWRL6432BOOST | 5V USB. Short voltage-matched UART directly to the nRF7002 DK | Approximate XY, zone and movement |
| Bed | Two Interlink FSR 408 strips, 609.6mm version | 3.3V dividers into two XIAO ADC inputs. XIAO receives 5V USB | Bed Occupied or Empty, plus pressure changes for a Bed Exit event |
| Bathroom | DFRobot SEN0557, LD2410 | 5V sensor power, 3.3V presence GPIO to XIAO. UART for configuration | Bathroom Occupied or Empty |
| Entry | Adafruit magnetic contact switch, product 375 | Reed contact to XIAO GPIO with 3.3V pull-up. XIAO receives 5V USB | Door Open or Closed |

Each added sensor uses its own **XIAO nRF52840** running Zephyr through the nRF Connect SDK. Three lab boards serve the bed, bathroom and entry sensors. Two more serve the NeoPixel lights and curtain. The main TI radar connects directly to the gateway over UART in both the hotel prototype and classroom setup. It needs no separate BLE bridge. The radar and gateway sit together, while the other devices communicate over BLE. [3–6]

The bed, bathroom and entry sensors cost **$27.83** at the checked single-unit prices. Their three XIAO controllers come from the lab and add $0 to the project purchase cost. Passives and installation supplies are listed separately in the [BOM](docs/bom.md). The [node document](docs/sensing-nodes.md) gives their connections and manufacturer references.

### System-Level Diagrams

#### Device block diagram

This diagram shows sensor signals and local power. BLE carries node data. USB cables supply power rather than sending readings to the PC.

```mermaid
flowchart TB
    subgraph BED["Bed node"]
        BP["5V USB"] --> BX["XIAO nRF52840"]
        BX -->|"3.3V"| FSR["Two FSR 408 dividers"]
        FSR -->|"Two ADC channels"| BX
    end
    subgraph BATH["Bathroom node"]
        HP["Regulated 5V"] --> HX["XIAO nRF52840"]
        HP --> LD["SEN0557 LD2410"]
        LD -->|"3.3V OUT"| HX
        HX <-->|"Configuration UART"| LD
    end
    subgraph ENTRY["Entry node"]
        EP["5V USB"] --> EX["XIAO nRF52840"]
        REED["Reed switch and 10k pull-up"] -->|"GPIO"| EX
    end
    subgraph SPATIAL["Main spatial node and room gateway"]
        RP["5V USB"] --> TI["TI IWRL6432BOOST"]
        GP["5V USB"] --> GW["nRF7002 DK<br/>nRF5340 context engine<br/>nRF7002 Wi-Fi"]
        TI <-->|"Short voltage-matched UART"| GW
    end
```

The bathroom module uses the 5V supply, not the XIAO 3.3V rail. The three added nodes start with regulated USB power. Battery operation needs measured current and a suitable power design.

---

#### Communication diagram

```mermaid
flowchart TB
    MM["TI IWRL6432BOOST"] <-->|"Short UART"| GW["nRF7002 DK gateway<br/>Local context engine"]
    BED["Bed node"] -->|"BLE"| GW
    BATH["Bathroom node"] -->|"BLE"| GW
    ENTRY["Entry node"] -->|"BLE"| GW
    GW -->|"BLE command and acknowledgement"| LED["XIAO light controller<br/>Four NeoPixel sections"]
    GW -->|"BLE command and acknowledgement"| CURTAIN["XIAO curtain controller<br/>Motor and end switches"]
    GW <-->|"Wi-Fi and MQTT over TLS"| UI["PC local broker and dashboard<br/>Editable room map"]
    GW -->|"HTTPS, device health only"| CLOUD["Memfault<br/>Firmware and reliability"]
```

The gateway makes real-time decisions and sends actuator commands. Internet loss must not stop local lighting. The dashboard needs the local network to display live data, even when the Internet is unavailable.

The physical UART link is local to the radar and gateway. It does not send data to the PC through USB serial. Wi-Fi carries dashboard updates and BLE carries the remote sensing and actuator traffic. The PC hosts the local MQTT broker. Its browser dashboard receives updates through WebSockets. Room rules remain on the gateway if the PC or Internet disconnects.

**Privacy:** no video and no facial recognition. The local engineering dashboard shows approximate tracks for testing. A hotel view exposes the room information needed for an agreed service. Memfault receives device health, such as firmware version and reboot reason. Guest tracks, pressure readings and bathroom histories stay out of those reports. [7]

#### Device health

We use **Memfault** as the device reliability platform for the Nordic firmware. The first integration covers the gateway's firmware version, uptime and reboot reason. Node connection errors and actuator timeouts help staff find faults without viewing a guest's movement. BLE nodes can later forward their own diagnostic packets through the gateway. The [device-health document](docs/device-management.md) describes the data and integration steps.

#### First service: Night Guidance Lighting

1. The bed node detects a stable pressure decrease from its recent occupied reading.
2. Fresh radar movement out of the bed zone and toward the bathroom confirms a Bed Exit event and starts a dim light ahead of the guest.
3. The path sections follow position. Bathroom presence confirms arrival and holds the entrance light briefly.
4. The service fades after the return path or an inactivity timeout.

**Bed Exit and Bed Empty are different observations.** One guest can leave while the other stays in bed. The pressure change and radar movement can trigger the path light while the dashboard still shows Bed Occupied. The rule does not need a person count or a name. Bathroom presence confirms arrival after the path has already lit.

In the classroom, movement and the editable path drive the lights. The bed signal belongs to the hotel prototype. NeoPixel brightness uses digital pixel values, with a starting cap of 10% that we adjust for the chosen strip and room.

#### Room services to develop

| Idea | Guest or hotel benefit | Practical next test |
| --- | --- | --- |
| Lights ahead of the guest | The route is visible before the next step, with a return path too | Test direction changes, pauses and two people crossing |
| Deliberate curtain interaction | A gesture in one chosen zone controls the curtain | Compare intentional waves with ordinary walking and require an actuator acknowledgement |
| Repeatable room setup | Similar hotel rooms reuse a map and rule configuration | Clone a room profile, then check every node and boundary in the new room |
| Guest-selected service settings | Guests choose automatic lighting, brightness and enabled gestures | Test a physical override and confirm disabled services issue no automatic commands |

These ideas reuse the same observations and context engine. The [service document](docs/room-services.md) defines behavior and tests. Locks, assistance alerts and a permanent room panel would require additional interfaces and stakeholder input. We do not claim fall detection or a medical safety service.

### Security Requirements Specification

| ID | Requirement |
| --- | --- |
| SEC-01 | Only approved nodes can report or receive control commands. BLE links use encryption. Backend links use TLS with certificate checks. |
| SEC-02 | Raw tracks and detailed sensing histories stay local by default. Health uploads use an explicit field list and exclude guest sensing and credentials. Full RAM crash dumps remain disabled in guest-data builds. |
| SEC-03 | Dashboard users have the right permissions. Only an authorized user can change room maps or services. |
| SEC-04 | Devices supporting remote updates verify signed firmware and reject altered images. |

### Hardware Requirements Specification

| ID | Requirement |
| --- | --- |
| HRS-01 | The hotel prototype uses four sensing nodes and a Nordic room gateway. The portable classroom setup uses the radar, gateway and two actuator boards. |
| HRS-02 | The main radar supplies approximate planar movement and zones inside its tested field of view. A 3D software model displays that position. |
| HRS-03 | The bed, bathroom and entry nodes use the selected sensors and power connections described above. Each includes its own BLE controller. |
| HRS-04 | Four LED sections respond separately. The miniature curtain has two end switches and a motor supply independent of the MCU regulator. |
| HRS-05 | UART and GPIO levels match the receiving board. LED and motor currents do not pass through MCU power pins. |

### Software Requirements Specification

These timing values are prototype targets, with measurements to follow.

| ID | Requirement |
| --- | --- |
| SRS-01 | Nordic application firmware uses Zephyr through the nRF Connect SDK. The TI radar uses compatible TI firmware. |
| SRS-02 | A pressure decrease combined with fresh movement out of the bed zone toward the bathroom starts lighting within 1 second. A Bed Exit event can occur while Bed Occupied remains true. The starting event window is 10 seconds, with movement at most 1 second old. |
| SRS-03 | Nodes send state changes and a heartbeat at least every 2 seconds. After 5 seconds without a report, the gateway marks that node Stale. Unknown and Stale never become Empty automatically. |
| SRS-04 | The local MQTT dashboard displays a received state within 2 seconds and flags lost gateway updates. Editing a layout saves one version shared by gateway and dashboard. Memfault records firmware version and device health separately from room data. |
| SRS-05 | Actuator commands have sequence numbers and acknowledgements. Curtain firmware stops on an end switch, a travel timeout or lost command authority. Manual stop overrides automation. Nordic updates use signed MCUboot images and reject altered firmware. |

**Occupancy rule:** any fresh positive presence reading makes the room Occupied. Empty requires current negative readings from the main, bed and bathroom sensors after a settling interval. Missing or conflicting evidence gives Unknown. Door state alone does not establish occupancy or identity.

**Validation:** measure detection and response timing with ground-truth observations. Include a still guest, bed pressure redistribution, luggage, a closed bathroom door, moving curtains, wrong-way motion and BLE interruption. Test local control without Internet or the PC, the curtain end switches, unauthorized nodes and altered firmware. The radar tracking and gesture functions need a combined firmware test before the live demo.

### References

1. [CoStar, March 2026 U.S. hotel construction report](https://www.costar.com/products/str-benchmark/resources/press-releases/us-hotel-construction-down-15-consecutive-months). Inputs for room-count estimates.
2. [AHLA, Our Industry](https://www.ahla.com/about/our-industry). National room-count context.
3. [Texas Instruments, IWRL6432BOOST](https://www.ti.com/tool/IWRL6432BOOST) and [user guide](https://www.ti.com/lit/pdf/SWRU596). Main radar development board.
4. [Interlink FSR 408](https://buyinterlinkelectronics.com/products/fsr-model-408-609-6mm-length), [DFRobot SEN0557](https://www.dfrobot.com/product-2648.html), [Adafruit 375](https://www.adafruit.com/product/375). Selected sensor specifications and prices.
5. [Seeed XIAO nRF52840](https://www.seeedstudio.com/Seeed-XIAO-BLE-nRF52840-p-5201.html), [pin map](https://wiki.seeedstudio.com/XIAO_BLE/), [Zephyr board documentation](https://docs.zephyrproject.org/latest/boards/seeed/xiao_ble/doc/index.html). Controllers and software support.
6. [Nordic nRF7002 DK](https://www.nordicsemi.com/Products/Development-hardware/nrf7002-dk). nRF5340 host and nRF7002 Wi-Fi gateway.
7. [Memfault nRF Connect SDK integration](https://docs.memfault.com/docs/mcu/nordic-nrf-connect-sdk-guide). Device health integration.

Competitor and stakeholder references appear beside the relevant entries. Hardware prices checked October 11, 2026. Wiring details and protocol references are in [Sensor selection and wiring](docs/sensing-nodes.md).

## Wireless Demo & Secure Firmware Updates

All Nordic firmware uses Zephyr through nRF Connect SDK **v3.4.0**. Source: [radar node](https://github.com/ese5180/ese5180f26-iot-venture-t03/tree/main/firmware/radar_node) · [gateway](https://github.com/ese5180/ese5180f26-iot-venture-t03/tree/main/firmware/gateway) · [shared BLE interface](https://github.com/ese5180/ese5180f26-iot-venture-t03/blob/main/firmware/common/s2i_ble.h) · [computer monitor](https://github.com/ese5180/ese5180f26-iot-venture-t03/tree/main/software/monitor)

### Wireless demo

| Wireless feature | Devices | Result |
| --- | --- | --- |
| Radar targets over BLE | XIAO nRF52840 radar node → nRF7002 DK gateway | Oct 24 live test: 602 radar frames in 60 s |
| Room data over Wi-Fi | Gateway → computer monitor (TCP) | Same test: gateway and computer fields matched |
| Firmware update over BLE | Phone → gateway | See the tests below |
| Device health over Wi-Fi HTTPS | Gateway → Memfault | Oct 25: heartbeats and a deliberate test coredump uploaded |

The concept design connects the radar to the gateway by UART. The nRF7002 DK UART uses 1.8 V logic and the radar uses 3.3 V, so this build adds a XIAO that reads the radar UART and forwards targets over BLE. BLE commands to the light and curtain nodes come with the next milestone.

### Bootloading process

```mermaid
flowchart TB
    PHONE["Phone: nRF Device Manager"] -->|"BLE SMP: signed image"| APP["Running gateway application<br/>MCUmgr image manager"]
    APP -->|"Writes the image"| SLOT1["Secondary slot<br/>external SPI NOR Flash"]
    APP -->|"Marks it for test, resets"| BOOT["MCUboot in internal Flash<br/>checks team signature and SHA-256 hash"]
    BOOT -->|"Invalid"| KEEP["Reject the update<br/>boot the current image"]
    BOOT -->|"Valid"| SWAP["Swap slots using the scratch area<br/>new image runs as a test"]
    SWAP -->|"Flash and network ready after 10 s"| CONFIRM["Image confirmed"]
    SWAP -->|"Crash or reset before confirming"| REVERT["MCUboot restores<br/>the previous image"]
    BOOT -->|"Button 1 held, or no valid image"| SERIAL["Serial recovery over UART<br/>signed image written to the primary slot"]
    SERIAL -->|"Reset"| BOOT
```

On every boot, MCUboot also checks the signature of the image in the primary slot before starting it.

1. **Bootloader size.** MCUboot, including serial recovery, is 52,780 bytes (51.5 KiB) in a 128 KiB partition of internal Flash.
2. **Application size.** The gateway application is 809,776 bytes (790.8 KiB), or 809,927 bytes after signing. It uses 95% of the 832 KiB primary slot. The network core's Bluetooth controller (133,920 bytes) is flashed over USB and is not updated wirelessly. Sizes are from version 0.2.0, the image running on our gateway.
3. **Who downloads the image.** The application. Its MCUmgr SMP server receives the image and writes it to the secondary slot while the gateway keeps running. MCUboot only checks and installs the image after a reset.
4. **Wireless link.** Bluetooth LE, using SMP over GATT from the nRF Device Manager phone app.
5. **Why BLE.** The gateway has both Wi-Fi and BLE. A BLE update works next to the device without a router, Internet access or a cloud account, which suits installation in a hotel room and the classroom. NCS 3.4.0 includes an SMP server sample for the nRF5340 with external Flash, which we adapted. The NCS 3.4.0 Wi-Fi update sample for this board uses AWS IoT with device certificates and hosted images. We will revisit Wi-Fi updates for remote fleet updates.
6. **Image storage.** The secondary slot (832 KiB) is at offset 0 of the DK's external 8 MB mx25r64 SPI NOR Flash, followed by a 4 KiB swap scratch area. The running image stays in the internal primary slot.
7. **Failure handling.**
   - Every image is signed with our team's ECDSA P-256 key. MCUboot holds the public key and rejects images signed with another key. The private key stays outside the repository.
   - MCUboot checks the image's SHA-256 hash, so a corrupted download is not installed.
   - A new image first runs as a test. It confirms itself 10 seconds after startup only if the external Flash and network services are ready. If it crashes or is reset before confirming, MCUboot restores the previous image. A hardware watchdog is not enabled yet, so a hung image needs a manual reset.
   - An interrupted upload leaves the running image unchanged and resumes from the last received offset.
   - If no valid image remains, MCUboot stays in serial recovery so a signed image can be restored over UART.

### Update tests (October 24, 2026)

| Test | Result |
| --- | --- |
| Signed update 0.1.0 → 0.1.1 from a phone | 793,062 bytes uploaded in 57 s; the MCUboot swap took 91 s; 0.1.1 confirmed itself and Wi-Fi reconnected |
| Image signed with a different key | MCUboot: `Image in the secondary slot is not valid!`; 0.1.1 kept running |
| Team-signed image with 16 corrupted bytes | Rejected by MCUboot; 0.1.1 kept running |
| Upload cancelled part-way | The gateway kept running 0.1.1; the restarted upload resumed and finished in about 40 s |
| Valid image built without self-confirmation | Ran once as a test; the next reset restored 0.1.1 |
| Radar data after the update | 602 frames in 60 s through BLE and Wi-Fi |

![Phone image list after the update](docs/assets/fota-slots-after-update.png)

*nRF Device Manager after the update: 0.1.1 is active and confirmed in slot 0, and the previous 0.1.0 remains in slot 1.*

### Serial recovery over UART (extra credit)

MCUboot accepts signed images over the DK's UART as a failsafe. Hold Button 1 while pressing RESET; LED 1 stays on while MCUboot waits. MCUboot also enters this mode when the primary slot has no valid image. The upload writes the primary slot directly, so it works without a running application:

```sh
nrfutil mcu-manager serial image-upload --serial-port COMx --image-number 0 --firmware zephyr.signed.bin
nrfutil mcu-manager serial reset --serial-port COMx
```

Serial recovery uses the UART, so MCUboot writes its log to RTT. Tests on October 28, 2026, with gateway 0.2.0:

| Test | Result |
| --- | --- |
| Button 1 held during reset | LED 1 on; MCUboot listed the 0.2.0 image over UART |
| Image signed with a different key, uploaded over UART | 793,063 bytes in 2 min 47 s. After reset, MCUboot logged `Image in the primary slot is not valid!` and `Unable to find bootable image`, then stayed in serial recovery |
| Team-signed 0.2.0, uploaded over UART | 809,927 bytes in 2 min 50 s. After reset, 0.2.0 started, Wi-Fi reconnected and the image confirmed itself |

### FOTA implementation

| Requirement | Implementation |
| --- | --- |
| MCUboot bootloader | [`sysbuild.conf`](https://github.com/ese5180/ese5180f26-iot-venture-t03/blob/main/firmware/gateway/sysbuild.conf) enables MCUboot with ECDSA P-256 signatures and swap using scratch. [`sysbuild/mcuboot.conf`](https://github.com/ese5180/ese5180f26-iot-venture-t03/blob/main/firmware/gateway/sysbuild/mcuboot.conf) adds the SPI NOR driver and primary-slot validation. |
| External Flash storage | [`app.overlay`](https://github.com/ese5180/ese5180f26-iot-venture-t03/blob/main/firmware/gateway/app.overlay) places the secondary slot and scratch area in the mx25r64 SPI NOR Flash. |
| Images signed with our own key | We generated the key with MCUboot imgtool. The build signs `zephyr.signed.bin` with it. The key file is passed in at build time from outside the repository. |
| FOTA over a wireless protocol | [`g2.conf`](https://github.com/ese5180/ese5180f26-iot-venture-t03/blob/main/firmware/gateway/g2.conf) enables the MCUmgr image and OS groups over BLE. [`main.c`](https://github.com/ese5180/ese5180f26-iot-venture-t03/blob/main/firmware/gateway/src/main.c) confirms a healthy image. |
| Serial recovery (extra credit) | [`sysbuild/mcuboot.conf`](https://github.com/ese5180/ese5180f26-iot-venture-t03/blob/main/firmware/gateway/sysbuild/mcuboot.conf) enables MCUboot serial recovery on the UART, entered with Button 1 or when no valid image exists. |

Commit [c76c145](https://github.com/ese5180/ese5180f26-iot-venture-t03/commit/c76c1454bf22d024b6afff8c76b9ff4bb505e54c) added the gateway with signed BLE updates. The [gateway README](https://github.com/ese5180/ese5180f26-iot-venture-t03/blob/main/firmware/gateway/README.md) gives the build commands, memory layout and update steps. On every push, [GitHub Actions](https://github.com/ese5180/ese5180f26-iot-venture-t03/actions) builds the radar node and gateway from a clean checkout with a temporary signing key.

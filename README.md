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

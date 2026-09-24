# S²I — Smart Space Intelligence

**Understand Spaces Without Cameras**

PRIVATE · INTELLIGENT · ADAPTIVE

**ESE 5180 | Team T03 | Velo**

| Team member | Email |
| --- | --- |
| Jiaan Zhang | jiaanz7@engineering.upenn.edu |
| Weiye Zhai | zhaiwy@engineering.upenn.edu |
| Fengyu Wu | ericwu77@engineering.upenn.edu |

## Concept Development

### Product Function

S²I helps a room understand where people are without using cameras. Four wireless nodes, including the main radar node, send information to a gateway that makes decisions inside the room. We want to start with large U.S. luxury hotels that invest in guest-room technology, where this room awareness could support services such as gentle lighting on the way to the bathroom at night.

### Target Market & Demographics

**Why hotels?** A basic motion sensor or door switch can tell a hotel very little about where a guest is in the room. A camera could provide more detail, but it is a poor fit for bedrooms and bathrooms. We want to give hotels enough information to offer useful services while keeping detailed sensing inside the room.

| Question | Our answer |
| --- | --- |
| Who uses it? | Guests benefit from room services. Facilities, housekeeping, and maintenance staff may use approved service and device information. |
| Who buys it? | Hotel operators and hotel ownership or management groups. |
| Where would it be used? | Guest rooms in large U.S. luxury hotels first. Our first prototype will use a simulated hotel room. |

#### Examples of hotel brands

JW Marriott and The Ritz-Carlton are examples of luxury hotel brands. Both logos come from [Marriott's luxury brands page](https://www.marriott.com/luxury/about-us).

| JW Marriott | The Ritz-Carlton |
| :---: | :---: |
| <img src="https://cache.marriott.com/content/dam/marriott-digital/luxury-group/global/en_us/logo/unlimited/assets/pdt-Logo-Square-JW-Marriott-532341475912162.png" alt="JW Marriott logo" width="110"> | <img src="https://cache.marriott.com/content/dam/marriott-digital/luxury-group/global/en_us/logo/unlimited/assets/pdt-Logo-Square-Ritz-Carlton-397027555716071.png" alt="The Ritz-Carlton logo" width="110"> |

#### Market size and expected capture

Our first customer profile is a large luxury hotel that already invests in guest-room technology. For a wider U.S. market estimate, we use three STR and CoStar categories: **Luxury, Upper Upscale, and Upscale**. We leave out Midscale and Upper Midscale hotels.

CoStar reported how many rooms were under construction in each category in March 2026. It also gave that number as a share of existing rooms. We divided the construction count by the share to estimate the existing room count. [6]

| Hotel category | Rooms under construction | Share of existing rooms | Our estimate of existing rooms |
| --- | ---: | ---: | ---: |
| Luxury | 8,039 | 4.5% | About 179,000 |
| Upper Upscale | 13,932 | 2.0% | About 697,000 |
| Upscale | 31,204 | 3.3% | About 946,000 |
| **Total** | | | **About 1.82 million** |

```mermaid
pie showData
    title Estimated rooms in our target hotel categories, thousands
    "Luxury" : 179
    "Upper Upscale" : 697
    "Upscale" : 946
```

The chart uses our estimates from [CoStar's March 2026 report](https://www.costar.com/products/str-benchmark/resources/press-releases/us-hotel-construction-down-15-consecutive-months). It is a visual summary of the table, not a separate market estimate.

These room counts are approximate because CoStar rounded the percentages. For context, AHLA reports 5.7 million guest rooms across all U.S. lodging properties. The **1.82 million rooms** are a wider expansion market, not a count of large tech-ready luxury hotel rooms. [1]

We use **$250 per equipped room** as a starting price assumption. This would cover the four sensing nodes, a share of the gateway cost, power supplies, housing, a lighting control connection, and basic installation. It does not include a recurring software fee. We still need to check this price against actual parts, installation work, and what hotels would pay.

| Price scenario | Assumed revenue per room | One-time opportunity across about 1.82 million rooms |
| --- | ---: | ---: |
| Low | $150 | About $273 million |
| **Base** | **$250** | **About $455 million** |
| High | $400 | About $728 million |

At our base price, the roughly **179,000 U.S. Luxury rooms** alone represent about **$45 million**. The number of rooms in large, tech-ready luxury hotels would be smaller, but we do not have a reliable count for that subset yet.

For an early sales example, suppose we equip **200 rooms in each of 10 hotels** within three years of a commercial launch. That is **2,000 rooms**, or about **1.1%** of the estimated Luxury room count. At $250 per room, it would bring in **$500,000 once**. This is a sizing scenario for early adoption.

#### Competitors and our idea

| Existing product | What it already does |
| --- | --- |
| Honeywell INNCOM | Uses occupancy information to manage energy and connect guest room controls. [2] |
| Schneider Electric EcoStruxure Connected Room | Connects occupancy sensing with lighting, comfort controls, and hotel systems. [3] |

Product examples from the competitors' sites and product coverage:

| Honeywell INNCOM D1 thermostat | Schneider Electric SpaceLogic room controller |
| :---: | :---: |
| <img src="https://honeywell.scene7.com/is/image/Honeywell65/ba-bms-D1-528-6V-Front" alt="Honeywell INNCOM D1 thermostat" width="150"> | <img src="https://img.interempresas.net/fotos/P4689585.jpg" alt="Schneider Electric SpaceLogic touchscreen room controller" width="180"> |
| [Honeywell product page](https://buildings.honeywell.com/us/en/products/by-category/control-panels/building-controls/thermostats/honeywell-inncom-d1-thermostat) | [Schneider product page](https://www.se.com/us/en/product-range/246074143-spacelogic-touchscreen-room-controller/) · [Photo source](https://www.interempresas.net/Electricidad/563150-Schneider-Electric-lanza-su-nuevo-dispositivo-control-salas-Touchscreen-Room-Controller.html) |

These companies already offer smart hotel rooms. Our idea is to combine **approximate room zones, several small sensors, and decisions made inside the room**. We need to learn whether that extra room awareness solves a problem that current systems do not solve well enough.

The same sensing and decision system could support more than lighting. Homes, offices, senior living, and smart buildings are possible future uses. **Hotels are the focus of this project.**

### Stakeholders

We will focus our outreach on large luxury hotels that already use digital guest services or in-room controls. At those hotels, we hope to speak with a hotel manager, facilities manager, housekeeping manager, or maintenance staff member. We want to ask what information would actually help, whether night guidance lighting would be useful, and whether several sensors in each room would be practical to install and maintain. We also want to hear how guests feel about camera-free sensing.

These ten hotels are possible contacts. Their email addresses are public hotel inboxes, not direct addresses for the people we want to interview. We will ask the team receiving each email to forward our questions to Rooms Operations or Engineering.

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

### System-Level Diagrams

Our first prototype has **four separate wireless sensing nodes and one room gateway**. The gateway also controls four small lights and sends limited information to a dashboard.

| Node | Proposed sensor | What it tells us |
| --- | --- | --- |
| Main room node | Radar that reports position data | Presence, approximate zone, and movement. |
| Bed node | Pressure pad | Bed Occupied or Empty. |
| Bathroom node | Local presence sensor | Bathroom Occupied or Empty. |
| Entry node | Door contact switch | Door Open or Closed. |

Each sensing node uses a Nordic microcontroller and Bluetooth Low Energy. Firmware will run on Zephyr through the nRF Connect SDK. We plan to use an **nRF7002 DK** for the gateway. It has an nRF5340 host chip and an nRF7002 Wi-Fi chip. [4] We have not chosen the final radar module. LD2450 class and TI IWR6843 class modules are possible options. We also need to choose the bed and bathroom sensors.

**Parts needed for the prototype:** Four Nordic Bluetooth development boards, one gateway board, four sensors, four low-voltage light segments, a light driver, and suitable USB and light power supplies. We will check the available boards and the selected parts' electrical needs before building. The first prototype will not use batteries.

#### Device block diagram

The sensing-node block below represents **one node**. We will build four of them, with a different sensor on each. Power and signal connections will depend on the parts we choose.

```mermaid
flowchart TB
    subgraph NODE["One sensing node, repeated four times"]
        USB["USB power"] --> REG["Board regulation and sensor power"]
        REG --> MCU["Nordic MCU, Bluetooth, Zephyr"]
        REG --> SENSOR["Radar, bed, bathroom, or door sensor"]
        SENSOR -->|"Sensor data"| MCU
    end
    subgraph GATEWAY["Room gateway and lighting"]
        PWR["USB power"] --> RAIL["Board regulation"]
        RAIL --> HOST["nRF5340 and local context engine"]
        RAIL --> WIFI["nRF7002 Wi-Fi chip"]
        HOST <-->|"Board connection"| WIFI
        HOST -->|"Control signal"| DRIVER["Light driver"]
        LIGHTPOWER["Light power supply"] --> DRIVER
        DRIVER --> LIGHTS["Four separate low-voltage lights"]
    end
    MCU -.->|"Bluetooth link"| HOST
```

---

#### Communication diagram

The device diagram above shows what is inside each unit. This second diagram shows how the units share information and where it goes.

```mermaid
flowchart LR
    MM["Main room node"] -->|"Bluetooth"| GW["Room gateway and context engine"]
    BED["Bed node"] -->|"Bluetooth"| GW
    BATH["Bathroom node"] -->|"Bluetooth"| GW
    ENTRY["Entry node"] -->|"Bluetooth"| GW
    GW -->|"Local control"| LIGHT["Four-stage lighting"]
    GW -->|"Wi-Fi"| WEB["Backend and dashboard"]
    GW -->|"Wi-Fi"| MF["Memfault device monitoring"]
```

The gateway combines the sensor readings and controls the lights **inside the room**. The lighting can keep working if the Internet goes down, as long as the room has power and the Bluetooth links still work.

**Privacy plan:** Raw radar reports, continuous tracks, and detailed histories of room zones, bed use, bathroom use, and sensor decisions stay inside the room by default. The backend mainly needs device health, firmware version, connection status, and whether a service is running. We would send an extra room state only if a specific service or approved hotel task needs it. This reduces exposure, though room information can still be sensitive.

**Detailed sensing → local decisions → only the needed information → backend.**

For testing, our engineering dashboard may show current bed, bathroom, door, zone, and occupancy states. Hotel staff would see only the information needed for an approved service or task. Memfault will track gateway health, such as firmware version, reboot reason, and uptime. It will not receive guest room sensing data. [5]

**Initial test settings:** The numbers below are starting points for our prototype. We will adjust them after testing the hardware and talking with stakeholders.

Nodes will report changes and send a check-in message at least every **2 seconds**. While online, the gateway will send only approved data at least every **2 seconds**. If a node has not reported for **5 seconds**, its state becomes Stale. The gateway uses new movement reports rather than old ones to start lighting. It clears any unfinished lighting trigger when a node reconnects. The room is Occupied if a current sensor sees someone. It is Empty only if all three presence sensors give current negative readings. Otherwise, it is Unknown. A door opening by itself does not prove that the room is occupied.

#### MVP service: Night Guidance Lighting

**Bed Occupied → Bed Empty → movement toward bathroom → four lights turn on in order → bathroom sensor confirms arrival.**

The bed must change from Occupied to Empty, and the radar must then show movement from the bed area toward the bathroom. The bed change alone will not turn on the lights. The bathroom sensor confirms arrival; it does not start the lighting.

The four lights follow this path: **Bed edge → Path → Wall or hallway edge → Bathroom entrance**. Our first test will turn on each light **0.5 seconds** after the previous one. We will start with a **10% PWM duty cycle**, a dimming control setting, and adjust it to suit the actual lights. The lights turn off **30 seconds** after the last qualifying movement or bathroom presence update. The demo will use one participant and room zones we have marked out.

### Security Requirements Specification

These are the main security goals for the prototype.

| ID | Requirement |
| --- | --- |
| SEC-01 | The gateway shall accept reports only from approved sensing nodes over encrypted Bluetooth links. Internet connections shall use TLS, check the server certificate, and identify the gateway to the service. |
| SEC-02 | Raw radar reports and continuous tracks shall stay in the room. Detailed sensing history shall stay local by default. The system shall send only approved data needed for device health, a chosen service, an authorized hotel task, or an engineering test. Diagnostic logs shall not include guest room sensing data or passwords. |
| SEC-03 | A user shall sign in and have the right permission to view dashboard data or change settings. |
| SEC-04 | A device that supports remote firmware updates shall reject an unsigned or changed firmware image. |

### Hardware Requirements Specification

| ID | Requirement |
| --- | --- |
| HRS-01 | The prototype shall have four separate Nordic sensing nodes that use Bluetooth and a separate Nordic gateway that connects to Wi-Fi. |
| HRS-02 | The main radar node shall report presence, movement, and approximate bed, path, and bathroom approach zones. |
| HRS-03 | The other three nodes shall report bed occupancy, bathroom presence, and door open or closed state. |
| HRS-04 | The lighting hardware shall control four low-voltage lights separately, using power and signal levels that are safe for the chosen parts. |

### Software Requirements Specification

The timing numbers are starting points for testing. We may change them after measuring the prototype.

| ID | Requirement |
| --- | --- |
| SRS-01 | All Nordic application firmware shall run on Zephyr using the nRF Connect SDK. |
| SRS-02 | The gateway shall start the lights within **1 second** when new movement toward the bathroom follows a bed exit within **10 seconds**. The movement report shall be at most **1 second** old, and the bed state shall still be Empty. This shall work without Internet access. |
| SRS-03 | The gateway shall mark a node Stale after **5 seconds** without an update. The engineering dashboard shall show a new state within **2 seconds** of receiving it and mark the room data Stale after **5 seconds** without a gateway update. Unknown and Stale shall not be shown as Empty. |
| SRS-04 | The gateway shall use Memfault to report its firmware version, reboot reason, and uptime without sharing guest room sensing data. |

**How we will check it:** We will connect all four nodes, watch their states on the engineering dashboard, and try the lighting sequence with and without Internet access. We will also try a bed exit without bathroom movement, a late movement report, and a disconnected node. We will check all four lights, the timing values, the data sent online, and the Memfault health report. We will test that an unapproved node, an unauthorized dashboard user, and a changed firmware image are rejected where those features are supported.

### References

1. American Hotel & Lodging Association, [Our Industry](https://www.ahla.com/about/our-industry). U.S. hotel property and room counts.
2. Honeywell, [INNCOM](https://buildings.honeywell.com/us/en/brands/our-brands/hospitality/what-we-do/inncom-system). Hotel room energy management and automation.
3. Schneider Electric, [Connected Room Solutions for Hotels](https://www.se.com/us/en/work/solutions/hotels/guest-room-management/). Hotel room controls and building systems.
4. Nordic Semiconductor, [nRF7002 DK](https://www.nordicsemi.com/Products/Development-hardware/nrf7002-dk). Gateway board and chips.
5. Memfault, [nRF Connect SDK Integration Guide](https://docs.memfault.com/docs/mcu/nordic-nrf-connect-sdk-guide). Device health monitoring.
6. CoStar, [U.S. hotel construction down for 15 consecutive months](https://www.costar.com/products/str-benchmark/resources/press-releases/us-hotel-construction-down-15-consecutive-months). March 2026 hotel construction data.

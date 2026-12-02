# FallSentry

*S2I (Smart Space Intelligence) is our internal code name. The code, the repository, the device names (`S2I-Radar`, `S2I-Light`, `S2I-Audio`, `S2I-Gateway`) and the voice wake word "hi S2I" still use it.*

## Fall Alerts Without Cameras

**PRIVATE · INTELLIGENT · ADAPTIVE**

When someone falls alone, every minute on the floor matters. FallSentry looks for falls with radar instead of a camera, so it can watch the bedroom and the bathroom too.

FallSentry puts two radar nodes, two night-path light nodes and a small gateway in each room. The Hub, our software on the site's own computer, reads each person's posture, checks in when someone is on the floor and does not get up, and then tells staff which room to go to. It is a safety service for nursing homes, assisted living, hospital rooms and older people who live alone.

[Concept Refinement](#concept-refinement) · [Fleet Management](#fleet-management) · [Closed Loop Development](#closed-loop-development) · [MVP Demo](#mvp-demo) · [Hub software](software/hub/README.md) · [Gateway firmware](firmware/gateway/README.md) · [Device health](docs/device-management.md)

| Question | Our answer |
| --- | --- |
| Why would a site care? | Someone who falls alone may wait on the floor until the next round. FallSentry alerts staff one to two minutes after a fall, without a pendant to press or a camera in the room, and lights the path at night to help prevent falls. |
| What makes FallSentry different? | Posture comes from radar heights, not from where someone is. Being on the floor is a concern anywhere, and beds and sofas have their own, longer waits. Everything runs on the site's own network; staff messages name only the room, and the cloud sees only device health and how many check-ins and alerts each room had. |
| What works today? | One radar node, one light node, one speaker node, one gateway and the Hub on a laptop read posture and the floor, check in and alert staff in rehearsals. The speaker node asks "Are you OK?" out loud and hears the answer, the light strip breathes amber while the Hub checks in and blinks red while it calls staff, staff get a push message on their phone, and each check-in and alert is counted in Memfault. It has not been tested on a real fall or with several people. |

**ESE 5180, Team T03, Velo**

| Team member | Email |
| --- | --- |
| Jiaan Zhang | jiaanz7@engineering.upenn.edu |
| Weiye Zhai | zhaiwy@engineering.upenn.edu |
| Fengyu Wu | ericwu77@engineering.upenn.edu |

## Concept Refinement

On November 4 we met the teaching team and narrowed the project to one job: **a safety service that tells staff when someone has fallen and has not got up**. It is for places where people may fall alone: nursing homes, assisted-living and senior communities, hospital rooms, and apartments of older people who live alone. The hotel night-lighting concept from September is kept below under [Concept Development](#concept-development) as a record.

The cost model, power budget and both BOMs are in one spreadsheet: [BOM and Cost Model, Concept Refinement](https://docs.google.com/spreadsheets/d/1FOURmsZ8csOElpEdlmBFF7V7viEgE_pXyGKMJwUGfog/edit?usp=sharing) (view only). Every price links to a saved screenshot, and every current to a datasheet page.

### Description

**FallSentry** watches a room with 60 GHz radar instead of a camera. Two **radar nodes** high on the wall, one in the living or sleeping area and one in the bathroom, follow each person as a moving point and tell whether they are standing, sitting or on the floor. Two **light nodes** light a low path from the bed to the bathroom at night. A **gateway** in the room links the nodes to the **Hub**, our software on the site's own computer. When someone is on the floor and does not get up, or stays still in bed or on a sofa far longer than usual, FallSentry checks in first and then tells staff which room to go to.

The radar records no images and no sound, so it can cover the bathroom. The spoken check-in needs a microphone: the speaker node sends sound only while someone is speaking, through the gateway to the site's computer, which recognises it there and does not save the sound. Everything runs on the site's network. Only device health, and how many check-ins and staff alerts each room had, leave the building; positions, radar points, sound and names do not. Radar recordings stay on the site's computer and are kept 90 days by default; the Hub asks before it deletes older ones. Larger rooms can add radar or light nodes.

### Product Function

```mermaid
flowchart LR
    RN["Radar nodes x2<br/>position and height of each person"] -->|"BLE"| G["Gateway<br/>relays data, plays the check-in"]
    G -->|"BLE"| LN["Light nodes x2<br/>night path, alert flash"]
    G -->|"Wi-Fi"| H["Hub on the site's computer<br/>people, posture, fall rules, light schedule"]
    H -->|"push message or nurse call"| ST["Staff"]
    G -->|"HTTPS: device health, check-in and alert counts"| M["Memfault"]
```

1. **Sense.** Each radar node runs TI's people tracking on the radar chip and sends tracks and points 12.5 times a second.
2. **Relay.** The gateway receives every node over Bluetooth LE and forwards the data over Wi-Fi. It reports its own health and the room's check-in and alert counts to Memfault, and installs signed firmware updates.
3. **Decide.** The Hub counts people, reads posture from the height of their points, and runs the fall rules. Drawn areas only mark a bed or sofa; posture never comes from where someone is.
4. **Respond.** The Hub checks in first, then alerts staff. A message names the room and the kind of concern, never a position or a recording.
5. **Light.** The light nodes follow a brightness schedule by time of day and routine that staff set in the Hub, light the path when someone gets up at night, breathe amber while the Hub checks in, and blink red while it calls staff.

| Situation | Check in after | Alert staff after |
| --- | ---: | ---: |
| On the floor after a fast drop, anywhere in the room | 20 s | 60 s |
| On the floor with no drop seen (a slow slide), anywhere | 40 s | 120 s |
| A fast drop onto a bed or sofa by day, then still | 20 s | 5 min after the check-in |
| Still on a bed or sofa by day | 30 min | 5 min after the check-in |
| In bed into the night (21:00 to 09:00) | 8.5 h after going to bed | 10 min after the check-in |
| Up in the night and not back in bed | 30 min | 10 min after the check-in |
| On a sofa, at any time | A reminder to the person at 90 min, then every 30 min | Never |
| Sitting or standing still, however long | Never | Never |

The two night rows are about sleep, so they are off until the person agrees (SEC-06). The waits in bed and on a sofa are learned for each person, within limits set in the Hub (8 to 9 h in bed, 30 to 60 min still by day, 90 to 120 min on a sofa). The floor waits are never learned or relaxed.

Floor times count from when the Hub first reads someone on the floor. Getting up and staying up for 3 seconds ends a concern, and so does a staff member pressing **They are OK** on the Hub. Moving about on the floor does not end it, and a wave from the floor is passed on to staff as a call for help. If the radar loses a motionless person on the floor, the timer keeps running.

#### What works today and what is planned

| Function | Status on December 2 | Evidence or note |
| --- | --- | --- |
| Radar node → BLE → gateway → Wi-Fi → Hub | Working prototype | IWRL6432BOOST and XIAO nRF52840 radar node, nRF7002 DK gateway, Hub on a Windows laptop. 602 radar frames in 60 s on Oct 24; recorded daily since Nov 4 |
| Hub → gateway → light node | Working prototype | XIAO nRF52840 and a WS2812B strip: 1 m with 30 LEDs until Nov 30, 8 groups of 7 (56 LEDs) since. 11 test commands from the Hub all answered OK in 106–204 ms on Nov 16 (see [MVP Demo](#mvp-demo)) |
| Posture and floor reading, fall rules | Working in rehearsals | Fifth guided rehearsal, Nov 4: posture 97%, on the floor 100%, no extra people; check-in 20 s and staff alert 60 s after the floor reading. One team member lying down on purpose on a mat, and the thresholds were tuned on these same recordings, so these are not independent test results |
| Daily use without false alerts | Partly checked | One person, one living room. Over 2.8 hours on Nov 5 nothing was read as on the floor. One false alert on Nov 5, when the user walked out and the radar left a still track behind, led to a fix: a replay of that evening no longer alerts, and 15 other recordings from Nov 4–5 gave the same results as before |
| Beds and sofas: long stillness, sleep and getting up at night | Built on Nov 10 | Waits as in the table above, learned within limits. No real bed or sofa measured yet |
| Several people in one room | Rules built, not proven | In two class recordings of three people standing close together, all three were shown in only 6–14% of frames. Needs a 2–3 person recording on the current radar profile |
| Night path and alert light | Built | The Hub picks what the strip shows: red blink while it calls staff, amber breathing while it checks in, a scene chosen on its Lights page, or a warm night path that follows the person along the strip. The schedule by time of day is planned |
| Check-in prompt | On the Hub screen, the light strip and the speaker node | Since Nov 21 the speaker node asks out loud and the Hub understands the answer; "I'm OK" ends the check-in (Nov 27). Since Nov 30 the speaker node is on the Hub computer's USB port. In the product the speaker sits in the gateway |
| Staff alert | Working on one phone | Push message (ntfy) from the Hub, marked urgent for a real alert. A test message reached a team member's phone on Nov 28. Webhook built. Nurse-call integration is planned |
| Device health and signed updates | Working on the gateway | Memfault heartbeats and a test coredump (Oct 25); signed BLE updates with rollback (Oct 24 and 28) and a watchdog (Oct 31); signed updates from the Hub over Bluetooth to both gateways (Nov 22 to Dec 1; see [MVP Demo](#mvp-demo)) |
| Check-ins and alerts in the cloud | Working | From gateway 0.3.14 each check-in and alert is counted in Memfault, and each alert arrives within seconds (Nov 17) |
| Single radar board, product cases, add-on nodes | Planned | Product design in the BOM below |

During development a camera with pose detection served as an answer key for the radar. It recorded body keypoints only and is not part of the product.

We have not tested a real fall. FallSentry is a prompt for staff to go and check. It is not a medical device, it does not diagnose anything, and it cannot notice every fall.

### Target Market & Demographics

**Why it matters.** We looked for a national count of people who fall alone, are not found in time, and are badly hurt, disabled or killed as a result, and found none. The closest published numbers:

- More than 41,000 adults 65 and older died from falls in 2023, over half of them 85 or older; the death rate was 69.9 per 100,000. (CBS News, Jun 18 2025, reporting NCHS Data Brief 532; CDC NCHS Data Brief 532: [1](https://www.cbsnews.com/news/americans-fall-deaths-prevention/), [2](https://www.cdc.gov/nchs/products/databriefs/db532.htm))
- About 4.5 million ER visits and 1.4 million hospitalizations a year come from older adults' falls, and nearly 319,000 older people are hospitalized for hip fractures. (CDC, Facts About Older Adult Falls: [source](https://www.cdc.gov/falls/data-research/facts-stats/index.html))
- In a one-year study of people over 90, 82% of falls happened when the person was alone; 80% of those who fell could not get up at least once, and 30% lay on the floor for an hour or more. Lying that long was strongly associated with serious injury, hospital admission and moving into long-term care, and call alarms were not used in most of those cases. (Fleming and Brayne, BMJ 2008;337:a2227: [source](https://pmc.ncbi.nlm.nih.gov/articles/PMC2590903/))
- Among community-living people 72 and older, 47% of those who fell without serious injury could not get up without help at least once, and they were more likely to lose daily-living abilities afterwards (35% vs 26%). (Tinetti et al., JAMA 1993;269(1):65-70: [source](https://pubmed.ncbi.nlm.nih.gov/8416408/))
- Hospitals: an estimated 700,000 to 1 million inpatients fall each year. Nursing homes: about half of the 1.6 million residents fall each year. (AHRQ PSNet, Falls primer (2024): [source](https://psnet.ahrq.gov/primer/falls))
- About 16.2 million Americans 65 and older live alone (28% of those in the community); among women 75 and older, 42% live alone. (ACL, 2023 Profile of Older Americans, p.6 (Pew Research puts the 2023 share at 26%): [1](https://acl.gov/sites/default/files/Profile%20of%20OA/ACL_ProfileOlderAmericans2023_508.pdf), [2](https://www.pewresearch.org/short-reads/2025/12/04/a-smaller-share-of-older-us-adults-live-alone-today-than-in-1990/))

**Who buys and who benefits.**

| Question | Our answer |
| --- | --- |
| Who benefits? | People who may fall when nobody is in the room: residents of nursing homes and assisted living, hospital patients, and older people living alone. In 2022, 53% of assisted-living residents were 85 or older and 71% needed help walking ([NCHS Data Brief 506](https://www.cdc.gov/nchs/products/databriefs/db506.htm)). |
| Who uses it? | Aides and nurses on shift receive the alerts; supervisors see device status, alert history and the light schedule |
| Who buys it? | Facility operators (administrator, director of nursing or wellness, regional operations), hospital nursing and patient-safety leaders, and, for people living alone, families or senior-living landlords |
| Where do we start? | Assisted living and nursing homes, because staff are on site to respond. Hospitals and people living alone come next, once alerts can reach a nurse-call system or an outside responder |

#### Market size

| Segment | Size (2022–2024) | Units | Source |
| --- | --- | ---: | --- |
| Nursing homes | 14,700 facilities, 1.6 million licensed beds, 1.2 million residents (2022) | 1,600,000 | [link](https://www.cdc.gov/nchs/fastats/nursing-home-care.htm) |
| Assisted living (residential care) | 32,200 communities, 1,313,600 licensed beds, 988,800 residents (2022) | 1,313,600 | [link](https://www.cdc.gov/nchs/fastats/residential-care-communities.htm) |
| Hospitals | 6,100 hospitals, 907,216 staffed beds (AHA Fast Facts 2026, from the 2024 survey) | 907,216 | [link](https://www.aha.org/statistics/fast-facts-us-hospitals) |
| Older adults living alone at home | About 16.2 million people 65+ (28% of those living in the community) in 2023 | 16,200,000 | [link](https://acl.gov/sites/default/files/Profile%20of%20OA/ACL_ProfileOlderAmericans2023_508.pdf) |

| Level | Definition | Rooms, beds or homes | Kits at $749 | Service at $25/month, per year |
| --- | --- | ---: | ---: | ---: |
| TAM | All four segments above | 20,020,816 | $15.0 billion | $6.0 billion |
| SAM | Nursing homes and assisted living, where staff are on site to respond | 2,913,600 | $2.18 billion | $874 million |
| SOM | 25 sites of 80 apartments within three years (planning example, not orders) | 2,000 | $1.50 million | $0.60 million |

Beds and homes stand in for rooms; some rooms hold two people. The SOM is 0.07% of the SAM. Hospitals and people living alone need alerts to reach a nurse-call system or an outside responder, so they come after the first care-facility pilots.

#### Competitors and positioning

| Product | What is published | What we would compare in a pilot |
| --- | --- | --- |
| [SafelyYou](https://www.safely-you.com/solutions) | Camera-based fall detection with video review; vendor reports 1,000+ communities. A 2019 pilot in 6 facilities found 80% fewer fall-related ER visits ([AJMC](https://www.ajmc.com/journals/issue/2019/2019-vol25-n7/realtime-video-detection-of-falls-in-dementia-care-facility-and-reduced-emergency-care)). No public price | FallSentry sends no video, so it can cover bathrooms; is radar accurate enough without a person reviewing footage? |
| [Vayyar Care](https://vayyar.com/care-docs/b2c/) | Wall-mounted radar fall detection; one device covers about 13 ft ahead and 6.5 ft to each side. Facility price not published. Its predecessor, Walabot Home, sold for $150 plus $5/month in 2019 ([Digital Trends](https://digitaltrends.com/home/walabot-home-fall-detecting-bot)) | Bed and sofa rules, the check-in before an alert, night-path lights, and how alerts reach staff |
| [Nobi](https://www.nobi.life/) | Ceiling lamp with fall detection sold through care providers; vendor reports 330+ communities. No public price | Installation: a lamp replaces a fixture, our nodes plug in |
| [Aqara FP2](https://www.aqara.com/us/product/presence-sensor-fp2/specs/) | Consumer 60 GHz presence sensor with fall detection on a ceiling mount; list price $86 | A consumer device has no staff workflow, acknowledgement or fleet management |
| Pendants and pull cords | The person has to press or pull | In the study of people over 90, call alarms were not used in most long lies ([BMJ 2008](https://pmc.ncbi.nlm.nih.gov/articles/PMC2590903/)) |

Our position: camera-free like Vayyar and Aqara, built around a care team's workflow like SafelyYou, with night-path lighting to prevent falls as well as report them, and everything on the site's network.

### Stakeholders

| Stakeholder | Status | What we need from them |
| --- | --- | --- |
| Teaching team | Met on Nov 4; the meeting moved our focus to fall alerts | Review of this refinement |
| Melanie Herbert, working on a senior-care venture | Our instructor suggested her in October and introduced us by email on Nov 4. No meeting yet | How falls are found today, how alerts should reach staff, and what an operator would pay |
| Vihaan Ravishankar, ESE 5180 classmate | Recommended by the instructor after Pitch 1 because he worked at a related startup last summer. We emailed him in October; no feedback recorded yet | Lessons from selling sensing products to care providers |
| Nursing home, assisted-living and hospital staff (to contact) | Not yet contacted | Night-shift routine, acceptable false alerts per week, privacy rules for bathrooms, Wi-Fi and power in rooms, existing nurse-call systems |
| Residents, patients and families (to contact) | Not yet contacted | Whether a radar in the bedroom and bathroom feels acceptable when there is no camera, and how bright a night light should be |

The ten luxury hotels we emailed on September 24 are no longer our market, and none of them gave feedback. **We have no stakeholder feedback on the fall-alert concept yet.** The Stakeholder Meeting due November 23 will be our first.

Questions for our first interviews:

1. How is a fall found today, at night in particular, and how long can someone stay on the floor before anyone comes?
2. How do alerts reach staff now (pendant, nurse call, phones, pagers), and which system would FallSentry have to join?
3. How many false alerts per room per week would staff accept before they start ignoring them?
4. Who would approve a sensor in a bathroom, and what would residents and families need to hear first?
5. Who pays, and is hardware bought once or a service paid every month?

### System-Level Diagrams

#### What a room and a site contain

```mermaid
flowchart TB
    subgraph ROOM["One apartment or room"]
        RN1["Radar node<br/>living / sleeping area"]
        RN2["Radar node<br/>bathroom"]
        LN1["Light node<br/>path, 2 m"]
        LN2["Light node<br/>path, 2 m"]
        GW["Gateway<br/>plug-in, with speaker"]
        RN1 -->|"BLE"| GW
        RN2 -->|"BLE"| GW
        GW -->|"BLE commands"| LN1
        GW -->|"BLE commands"| LN2
    end
    subgraph SITE["Site"]
        WIFI["Site Wi-Fi"]
        HUB["Hub software<br/>on the site's computer"]
        PH["Staff phones<br/>or nurse-call system"]
    end
    GW -->|"Wi-Fi"| WIFI --> HUB
    HUB -->|"Push message or webhook"| PH
    GW -->|"HTTPS: health, check-in and alert counts"| MF["Memfault"]
```

#### Radar node block diagram

The prototype is a TI IWRL6432BOOST wired to a XIAO nRF52840. The product puts the radar chip on our own board and solders the same XIAO onto it.

```mermaid
flowchart LR
    PSU["5 V USB-C adapter"] --> PM["TPS628502 bucks<br/>1.2, 1.8, 3.3 V"]
    PSU --> X["XIAO nRF52840<br/>SGM2040 3.3 V regulator<br/>BLE"]
    PM --> RAD["TI IWRL6432<br/>60 GHz radar, tracking on chip"]
    FL["QSPI flash<br/>radar firmware"] <-->|"QSPI"| RAD
    RAD -->|"UART 500 kbaud: tracks and points"| X
    X -->|"Configuration and reset"| RAD
    X -->|"BLE 2.4 GHz"| OUT["To the gateway"]
```

#### Light node block diagram

```mermaid
flowchart LR
    PSU["5 V USB-C adapter"] --> X["XIAO nRF52840<br/>BLE"]
    PSU --> CAP["1000 uF at the strip input"] --> LED["2 m WS2812B strip<br/>60 LEDs"]
    X -->|"3.3 V data"| BUF["SN74AHCT125<br/>5 V buffer"] -->|"5 V data through 330 ohm"| LED
```

#### Gateway block diagram

```mermaid
flowchart LR
    PSU["5 V USB-C adapter"] --> PM["3.3 V buck"]
    PM --> APP["Raytac MDBT53<br/>nRF5340: BLE central, application"]
    PM --> WIFI["Raytac AN7002Q<br/>nRF7002 Wi-Fi 6"]
    APP <-->|"SPI"| WIFI
    APP <-->|"SPI"| FL["8 MB flash<br/>update slot"]
    APP --> SPK["Speaker and amplifier<br/>check-in prompt, planned"]
    APP --> LEDS["Status light and button"]
```

#### Data flow during a fall

```mermaid
sequenceDiagram
    participant R as Radar node
    participant G as Gateway
    participant H as Hub
    participant L as Light node
    participant P as Person
    participant S as Staff
    participant M as Memfault
    R->>G: Tracks and points, 12.5 per second
    G->>H: Same frames over Wi-Fi
    H->>H: Person reads as on the floor
    H->>G: After 20 s: check in
    G->>P: Chime and "Are you all right?" (planned)
    G->>L: Breathe amber
    G->>M: Check-in counted, sent with the hourly heartbeat
    alt Person gets up within 60 s
        H->>H: Concern ends
        G->>L: Back to what it showed before
    else No change after 60 s
        H->>S: "Room 214 may need help"
        G->>L: Blink red
        G->>M: Alert counted and sent within seconds
        S->>H: They are OK
    end
```

Today the check-in shows on the Hub screen and as amber breathing on the light strip; the gateway speaker is planned.

### Power Budget

All three devices run from 5 V USB-C wall adapters. Every current comes from a datasheet, Nordic's Online Power Profiler or a vendor rating, with the file, page and table in the spreadsheet; how long each part stays in each state comes from our radar configuration, the radar busy time we measured on November 4, or a labelled estimate. **No current has been measured with a meter yet**; we will measure the nodes with a Power Profiler Kit II for the HIL Testing milestone.

| Device | Per apartment | Typical at 5 V | Worst average at 5 V | Average current | Largest share |
| --- | ---: | ---: | ---: | ---: | --- |
| Radar node | 2 | 0.17 W | 0.26 W | 34 mA | Radar chirping and processing (TI datasheet Table 7-11) |
| Light node | 2 | 0.23 W | 0.64 W | 45 mA | LED quiescent current: 180 mW even with the lights off (WS2812B datasheet, 0.6 mA per LED) |
| Gateway | 1 | 0.07 W | 0.18 W | 15 mA | Wi-Fi receive (nRF7002 datasheet Table 20) |
| **Apartment** | | **0.87 W** | **1.97 W** | | 7.6 kWh a year |

- The radar node's peak, from the radar's peak rail currents (TI Table 7-14) through the supply plus the XIAO, is about 2.5 W, well inside the 15 W adapter.
- A light node at full white draws 10.8 W by the WS2812B datasheet but 18.0 W by Adafruit's 60 mA-per-LED rating, so the firmware caps brightness at 83% to stay within 15 W.
- The strip's standby draw is the largest avoidable load. A transistor that switches the strip off when it is dark would save about 0.18 W per light node; we plan to add one to the light-node board.
- Battery power is not practical for continuous tracking: a radar node needs about 4.1 Wh a day.

### Security Requirements Specification

| ID | Requirement | Status on November 28 |
| --- | --- | --- |
| SEC-01 | Only paired devices join a room. BLE links use LE Secure Connections with bonding, the gateway-to-Hub link uses TLS, and cloud links check certificates. | Memfault uses HTTPS with certificate checks. Since Nov 21 a gateway connects only to the nodes the Hub has certified for it, by Bluetooth address, and keeps that list in flash; the Hub drops data from any other board. A board that copies a certified address is not stopped, which needs pairing. The BLE links and the gateway-to-Hub TCP link are not encrypted yet |
| SEC-02 | No camera in the product. The speaker's microphone sends sound only while someone is speaking, and only to the site's computer, which does not save it. Positions, radar points and sound stay on the site network. Staff messages carry only the room and the kind of concern. Memfault receives device health, and for each room the number of check-ins and staff alerts and the kind of each alert; never a position, a name or how long someone lay still. | Built in the Hub and gateway |
| SEC-03 | Staff sign in to the Hub with their own accounts. Only a supervisor can change bed and sofa areas, alert settings or the light schedule, and every alert and acknowledgement is logged. | Planned. The Hub listens only on its own computer and has no accounts yet |
| SEC-04 | Every device accepts only firmware signed with our key, tests a new image before confirming it, and goes back to the old one if the new one fails. | Built for the gateway (MCUboot, ECDSA P-256, watchdog). The radar node still updates over a USB bootloader without a signature |
| SEC-05 | A device that stops reporting is never read as an empty room. Staff are told within 5 minutes when a room's nodes stop reporting. | Built in the Hub |
| SEC-06 | Watching a bathroom or bed is off until the person, or their representative, agrees. | Built as switches in the Hub; the consent process is not designed yet |

### Hardware Requirements Specification

| ID | Requirement |
| --- | --- |
| HRS-01 | Each apartment or room kit has two radar nodes, two light nodes and one gateway; larger rooms can add nodes. The Hub software runs on the site's computer. The prototype is one radar node (IWRL6432BOOST and XIAO nRF52840), one nRF7002 DK and a Windows laptop. |
| HRS-02 | The radar node uses a 57–64 GHz radar with elevation, so it reports the height of a person's points as well as their position. It covers a room up to 4 m deep at 12.5 frames a second with range steps of about 6.5 cm. |
| HRS-03 | The radar node mounts about 2.1 m high, tilted 20–25° down, so a person lying on the floor is in view. On the desk at 1.63 m the prototype cannot see someone lying within about 1.6 m of it; the higher mount is a geometry estimate and has not been tested. |
| HRS-04 | Every device runs from a 5 V, 3 A USB-C adapter. Each node's peak power stays within the adapter rating: the light-node firmware caps LED brightness at the share in the Power Budget. |
| HRS-05 | The bathroom radar node resists splashes and steam (IP54 target). |
| HRS-06 | The light node drives a 2 m WS2812B strip (60 LEDs) through a 5 V buffer with a 330 Ω series resistor and a 1000 µF capacitor at the strip input. |
| HRS-07 | The gateway has BLE for up to eight nodes, dual-band Wi-Fi, 8 MB of flash for a second firmware image, and a speaker loud enough for a check-in in the next room (planned). |
| HRS-08 | Radar UART levels match the MCU: 3.3 V on the radar board. The prototype uses a XIAO because the nRF7002 DK UART runs at 1.8 V. |

### Software Requirements Specification

Timing values are requirements for the product. Those already met on the prototype are marked.

| ID | Requirement |
| --- | --- |
| SRS-01 | Nordic firmware uses Zephyr through nRF Connect SDK v3.4.0. The radar runs TI's people-tracking firmware with our 6.5 cm, 12.5 frames-a-second profile. |
| SRS-02 | One person is one track. A new track that starts within 1 m of a person belongs to that person until it walks 0.8 m upright and stays more than 1 m away for 3 s. A position older than 2 s is never drawn. *(Built.)* |
| SRS-03 | Standing, sitting and on the floor are read from the height of a person's points, never from a drawn area. Bed and sofa areas only choose which waits apply. *(Built.)* |
| SRS-04 | Someone on the floor, anywhere, gets a check-in at 20 s and a staff alert at 60 s after a fast drop, or 40 s and 120 s with no drop seen. Three seconds up ends the concern; moving or waving on the floor does not. In bed or on a sofa the longer waits in the table above apply. *(Built; floor timing met in rehearsals.)* |
| SRS-05 | A staff alert leaves the Hub within 5 s of the decision, works without the Internet, and repeats until someone acknowledges it. *(Push message and webhook built; repeats and the offline path planned.)* |
| SRS-06 | Light nodes follow a brightness schedule set in the Hub by time of day and routine, light the path within 1 s of someone getting out of bed at night, and never exceed the brightness cap. *(Night path and alert light built; the schedule is planned.)* |
| SRS-07 | Each device sends a heartbeat with its firmware version and reboot reason. The Hub flags a room as not reporting after 5 minutes without radar frames. *(Built.)* |
| SRS-08 | Firmware updates are signed, run as a test first and confirm themselves only when healthy; a 3-minute watchdog resets a hung image. *(Built for the gateway.)* |
| SRS-09 | Before a pilot: rehearsed falls by several people onto mats, a real bed and sofa, 2–3 people in a room, and a week of daily use per room. Targets: at least 95% of rehearsed falls alerted within 60 s, and at most one false staff alert per room per week. *(Targets, not results.)* |

### Hardware BOM

We sell three devices; one apartment kit has two radar nodes, two light nodes and one gateway. Costs are for 1,000 units, before assembly and test, and are in the [spreadsheet](https://docs.google.com/spreadsheets/d/1FOURmsZ8csOElpEdlmBFF7V7viEgE_pXyGKMJwUGfog/edit?usp=sharing).

| Product | Per apartment | Unit cost, 1K | Main parts (price evidence) |
| --- | ---: | ---: | --- |
| Radar node | 2 | $57.49 | TI IWRL6432 $14.20 at 1,000 (DigiKey), XIAO nRF52840 $8.99 (Seeed, 10+), our radar board, case and tilt bracket, 15 W adapter |
| Light node | 2 | $51.23 | Two 1 m Adafruit NeoPixel strips $7.96 each (100+), XIAO nRF52840 $8.99, SN74AHCT125 $0.19 (DigiKey, 1,000), diffuser channel, 15 W adapter |
| Gateway | 1 | $42.91 | Raytac MDBT53 nRF5340 module $7.00, Raytac AN7002Q nRF7002 module $6.30 (DigiKey), flash, speaker, case, 15 W adapter |
| **Apartment kit** | | **$260.35** | Material only, before assembly, test, freight and installation |

Prices from DigiKey, Seeed Studio and Adafruit were read on November 7 and saved as screenshots. Lines marked *estimate* (custom boards, assembly, passives, packaging) have no quote yet. The 15 W USB-C adapter is the largest single cost: five per kit at $17.52 each, so a cheaper adapter is the first cost-down step.

### Software BOM

Only the costs of running devices in the field are counted, not development tools.

| ID | Item | Provider | Devices | Per month | Per year | Note |
| --- | --- | --- | ---: | ---: | ---: | --- |
| SW-001 | Embedded runtime licenses | Zephyr / nRF Connect SDK / TI mmWave SDK | 400 | $0.00 | $0.00 | No recurring license fee for these runtimes. Development labor is in the Cost Model. |
| SW-002 | Hub software | Our Hub (open-source Python, Mosquitto, ntfy) on the community's own computer | 1 | $0.00 | $0.00 | No license fee; the community supplies the computer at the care station. |
| SW-003 | Device health beyond the one-time license | nRF Cloud / Memfault | 400 | $40.00 | $480.00 | Allowance at the nRF Cloud starting rate read on Oct 12; the pricing page did not load on Nov 7. The one-time license is in the product BOMs. |
| SW-004 | Staff text-message backup | Twilio SMS | 80 | $10.24 | $122.88 | Push messages go over the community network for free; SMS is the backup. Twilio price plus carrier fee. |
| SW-005 | Phone number for sending alerts | Twilio | 1 | $1.15 | $13.80 | Local number rental. |
| SW-006 | Remote support link and off-site backup | AWS Lightsail, smallest Linux plan | 1 | $5.00 | $60.00 | Backs up settings, not radar data. |
| SW-007 | Firmware update distribution | Hub (local) + one-time license | 400 | $0.00 | $0.00 | Signed images are served from the Hub. |
| SW-008 | Network: Wi-Fi, Internet, cellular, LoRaWAN | Community network; no cellular or LoRaWAN | 80 | $0.00 | $0.00 | The community already pays for Wi-Fi and Internet. |
| | **One site of 80 apartments** | | | **$56.39** | **$676.68** | |
| | **Per apartment** | | | **$0.70** | **$8.46** | |

Push alerts go over the site network to staff phones at no cost; text messages are only a backup. Running costs come to about $0.70 per apartment per month.

### Financial Model and Pricing

**What it costs us.** One apartment kit, two radar nodes, two light nodes and one gateway, costs $260.35 in materials at 1,000 units: $57.49 per radar node, $51.23 per light node and $42.91 for the gateway. With assembly, test and yield it costs $294.28 to make, and $448.11 delivered and installed. Spreading support, warranty, molds, certification and our own engineering and sales over 2,000 apartments brings the fully allocated cost to $629.84.

**Sale price.**

| What the customer buys | Price |
| --- | ---: |
| FallSentry apartment kit: 2 radar nodes, 2 light nodes, 1 gateway | $749 once |
| Add-on radar node, for a large room or a second bathroom | $149 |
| Add-on light node, for a longer path | $129 |
| Installation and setup | $75 per apartment |
| Shipping | $15 per apartment |
| FallSentry Care service: alert software, device health, signed updates, support | $25 per apartment per month |

A standard apartment costs $839 up front and $25 a month: $1,139 in the first year, $1,739 over three years, or $1.59 a day. Without an up-front payment, the same total spread over 36 months is $48.31 a month.

**Pricing strategy.**

1. **Hardware a little above 2.5x manufacturing cost**, the rule of thumb from the course reading. $749 is 2.55x the $294.28 manufacturing cost; $699 would have been only 2.4x. Hardware earns 22% after every allocated cost, with room for a 15% integrator discount. A 30% hardware margin would need $851.
2. **Add-on nodes for bigger rooms**, priced at 2.6x (radar) and 2.5x (light) their own material cost, so a customer pays only for the coverage a room needs.
3. **The monthly service carries the business.** Running costs are about $0.70 per apartment per month in software and network fees, plus support time, so the plan keeps a 93% gross margin and pays for updates, monitoring and support for as long as the nodes are installed.
4. **Checked against what customers pay today.** Vayyar, SafelyYou and Nobi do not publish facility prices; the consumer Walabot Home sold for $150 plus $5 a month in 2019. Our first stakeholder interviews will ask what sites pay now for pendants, nurse call and fall detection, because willingness to pay is the largest unknown in this model.

**Program result (illustration).** 2,000 apartments in 25 sites within three years, installed evenly, so each apartment is billed 18 months on average inside the program. Revenue $2,516,729, profit before tax $1,168,072 (46% margin) after every modeled cost. Hardware alone breaks even after 732 apartments.

Prices, costs and volumes are planning numbers: no supplier quote has been requested and no customer has seen these prices yet.

### References

Market and safety: [CDC NCHS Data Brief 532](https://www.cdc.gov/nchs/products/databriefs/db532.htm); [CBS News, June 18 2025](https://www.cbsnews.com/news/americans-fall-deaths-prevention/); [CDC, Facts About Older Adult Falls](https://www.cdc.gov/falls/data-research/facts-stats/index.html); [Fleming and Brayne, BMJ 2008](https://pmc.ncbi.nlm.nih.gov/articles/PMC2590903/); [Tinetti et al., JAMA 1993](https://pubmed.ncbi.nlm.nih.gov/8416408/); [AHRQ PSNet, Falls](https://psnet.ahrq.gov/primer/falls); [ACL, 2023 Profile of Older Americans](https://acl.gov/sites/default/files/Profile%20of%20OA/ACL_ProfileOlderAmericans2023_508.pdf); [Pew Research, Dec 4 2025](https://www.pewresearch.org/short-reads/2025/12/04/a-smaller-share-of-older-us-adults-live-alone-today-than-in-1990/); [CDC NCHS, Residential care communities](https://www.cdc.gov/nchs/fastats/residential-care-communities.htm); [CDC NCHS, Nursing home care](https://www.cdc.gov/nchs/fastats/nursing-home-care.htm); [AHA Fast Facts](https://www.aha.org/statistics/fast-facts-us-hospitals).

Prices (read November 7, 2026, screenshots saved): [IWRL6432 at DigiKey](https://www.digikey.com/en/products/detail/texas-instruments/IWRL6432BDQGAMFR/22518153), [XIAO nRF52840 at Seeed](https://www.seeedstudio.com/Seeed-XIAO-BLE-nRF52840-p-5201.html), [Adafruit NeoPixel strip 2538](https://www.adafruit.com/product/2538), [SN74AHCT125 at DigiKey](https://www.digikey.com/en/products/detail/texas-instruments/SN74AHCT125PWR/276752), [Raytac MDBT53](https://www.digikey.com/en/products/detail/raytac/MDBT53-1M/16603005), [Raytac AN7002Q](https://www.digikey.com/en/products/result?keywords=AN7002Q), [NRF7002 IC](https://www.digikey.com/en/products/detail/nordic-semiconductor-asa/NRF7002-QFAA-R7/17738487), [GlobTek 5 V 15 W adapter](https://www.digikey.com/en/products/detail/globtek-inc/WR9QA3000USBC3MNA-CIMR6B/12341421), [nRF Cloud lifetime license](https://www.nordicsemi.com/Nordic-news/2026/03/Lifetime-flat-rate-FOTA-solution-readies-customers-for-Cyber-Resilience-Act).

Power: TI IWRL6432 datasheet (SWRS298B) Tables 7-11 to 7-14; Nordic nRF52840 PS v1.11, nRF5340 PS v1.6, nRF7002 PS v1.3; Worldsemi WS2812B V5; TI SN74AHCT125 and TPS628502-Q1; SGMICRO SGM2040; P25Q16H flash; Seeed XIAO nRF52840 schematic; GlobTek adapter specification; [Nordic Online Power Profiler](https://devzone.nordicsemi.com/power/w/opp/2/online-power-profiler-for-bluetooth-le).

Pricing rule of thumb: [EEVblog #887, The Economics of Selling Hardware](https://www.youtube.com/watch?v=UwrkfHadeQQ).

Earlier references for the hotel concept are in [Concept Development](#concept-development).

## Concept Development

*This is our concept as submitted on September 24, 2026, when the first market was luxury hotels. [Concept Refinement](#concept-refinement) replaces it.*

![Hotel room concept](docs/assets/hotel-concept.png)

*Concept illustration from our first pitch deck. The room model is a design, not a radar scan.*

### Product Function

This concept gives indoor spaces camera-free awareness of occupancy, approximate zones and movement. Four sensing nodes report to a local gateway that combines their observations and controls wireless room devices. We focus on hotels, where this context can support night guidance lighting while detailed sensing stays inside the room.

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

These ideas reuse the same observations and context engine. The [service document](docs/room-services.md) defines behavior and tests. Locks, assistance alerts and a permanent room panel would require additional interfaces and stakeholder input. In November we made fall alerts our main service; see [Concept Refinement](#concept-refinement). They prompt staff to check and are not a medical device.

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

All Nordic firmware uses Zephyr through nRF Connect SDK **v3.4.0**. Source: [radar node](https://github.com/ese5180/f26-t03-smart-space-intelligence/tree/main/firmware/radar_node) · [gateway](https://github.com/ese5180/f26-t03-smart-space-intelligence/tree/main/firmware/gateway) · [shared BLE interface](https://github.com/ese5180/f26-t03-smart-space-intelligence/blob/main/firmware/common/s2i_ble.h) · [computer monitor](https://github.com/ese5180/f26-t03-smart-space-intelligence/tree/main/software/monitor)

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
5. **Why BLE.** The gateway has both Wi-Fi and BLE. A BLE update works next to the device without a router, Internet access or a cloud account, which suits installation in a hotel room and the classroom. NCS 3.4.0 includes an SMP server sample for the nRF5340 with external Flash, which we adapted. The NCS 3.4.0 Wi-Fi update sample for this board uses AWS IoT with device certificates and hosted images. Since November 2 the gateway also installs releases from Memfault over Wi-Fi (see [Fleet Management](#fleet-management)).
6. **Image storage.** The secondary slot (832 KiB) is at offset 0 of the DK's external 8 MB mx25r64 SPI NOR Flash, followed by a 4 KiB swap scratch area. The running image stays in the internal primary slot.
7. **Failure handling.**
   - Every image is signed with our team's ECDSA P-256 key. MCUboot holds the public key and rejects images signed with another key. The private key stays outside the repository.
   - MCUboot checks the image's SHA-256 hash, so a corrupted download is not installed.
   - A new image first runs as a test. It confirms itself 10 seconds after startup only if the external Flash and network services are ready. If it crashes or is reset before confirming, MCUboot restores the previous image. Since October 31 a 3-minute hardware watchdog resets an image that hangs before confirming, and MCUboot restores the previous image then as well.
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
| MCUboot bootloader | [`sysbuild.conf`](https://github.com/ese5180/f26-t03-smart-space-intelligence/blob/main/firmware/gateway/sysbuild.conf) enables MCUboot with ECDSA P-256 signatures and swap using scratch. [`sysbuild/mcuboot.conf`](https://github.com/ese5180/f26-t03-smart-space-intelligence/blob/main/firmware/gateway/sysbuild/mcuboot.conf) adds the SPI NOR driver and primary-slot validation. |
| External Flash storage | [`app.overlay`](https://github.com/ese5180/f26-t03-smart-space-intelligence/blob/main/firmware/gateway/app.overlay) places the secondary slot and scratch area in the mx25r64 SPI NOR Flash. |
| Images signed with our own key | We generated the key with MCUboot imgtool. The build signs `zephyr.signed.bin` with it. The key file is passed in at build time from outside the repository. |
| FOTA over a wireless protocol | [`g2.conf`](https://github.com/ese5180/f26-t03-smart-space-intelligence/blob/main/firmware/gateway/g2.conf) enables the MCUmgr image and OS groups over BLE. [`main.c`](https://github.com/ese5180/f26-t03-smart-space-intelligence/blob/main/firmware/gateway/src/main.c) confirms a healthy image. |
| Serial recovery (extra credit) | [`sysbuild/mcuboot.conf`](https://github.com/ese5180/f26-t03-smart-space-intelligence/blob/main/firmware/gateway/sysbuild/mcuboot.conf) enables MCUboot serial recovery on the UART, entered with Button 1 or when no valid image exists. |

Commit [c76c145](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/c76c1454bf22d024b6afff8c76b9ff4bb505e54c) added the gateway with signed BLE updates. The [gateway README](https://github.com/ese5180/f26-t03-smart-space-intelligence/blob/main/firmware/gateway/README.md) gives the build commands, memory layout and update steps. On every push, [GitHub Actions](https://github.com/ese5180/f26-t03-smart-space-intelligence/actions) builds the radar node and gateway from a clean checkout with a temporary signing key.

## Fleet Management

We manage the gateways with Memfault, which is now part of nRF Cloud. Each gateway reports its health over Wi-Fi HTTPS, keeps a coredump when it crashes, records why it restarted, and installs firmware released to it in Memfault. Our fleet today is one nRF7002 DK gateway (device `F4CE36001658`, software type `s2i-gateway`, hardware version `nrf7002dk`, cohort `default`); a second gateway joined on November 18 (see [Two gateways, one Hub](#two-gateways-one-hub)). The radar and light nodes are not Memfault devices yet; the gateway reports how much radar data reaches it.

| Feature (manual 3.6) | Status on November 10 | What Memfault shows |
| --- | --- | --- |
| OTA management with version information | Working on the gateway | Releases 0.3.7, 0.3.8 and 0.3.9 were activated for the `default` cohort on November 2 and installed over Wi-Fi. Every heartbeat, reboot and coredump carries the software version. The gateway now runs 0.3.10, written over USB |
| Coredump collection | Working | A deliberate assert on 0.2.0 (October 25), decoded to function and line. Six real stack overflows on 0.3.5 (November 2), which led to a fix the same evening. No crash yet on 0.3.10 |
| MCU reboot reasons | Working | 25 restarts: software reset, hardware watchdog, pin reset and stack overflow |
| Metrics: battery SoC or power status | **Not built** | Every FallSentry device runs from a 5 V USB-C adapter and has no battery. We have not added a power-status metric |
| Metrics: Zephyr default metrics | Working | CPU use, free heap and stack, Wi-Fi and Bluetooth link statistics, uptime and crash-free hours, every hour |
| Critical device information to the cloud | Working | `room_frames_with_tracks` and `room_tracks_peak`: in how many radar frames the room had a track, and the most tracks at once, every hour |
| Extra credit: A/B testing or staged rollout | Not done | One gateway in one cohort |

### How the gateway works with Memfault

```mermaid
flowchart TB
    CD["Coredump partition<br/>48 KiB internal flash"]
    APP["Our application on the gateway<br/>metrics and reboot tracking"]
    MF["Memfault<br/>project S2I Gateway"]
    S1["Slot 1<br/>external SPI NOR flash"]
    BOOT["MCUboot<br/>signature and hash check"]
    CD -->|"After the restart"| APP
    APP -->|"HTTPS: heartbeats, reboots, coredumps<br/>60 s after joining Wi-Fi, then hourly"| MF
    MF -->|"Newer release for this cohort?"| APP
    MF -->|"HTTPS download of the signed image"| S1
    S1 --> BOOT
    BOOT -->|"Trial run, confirmed after 10 s if healthy"| APP
```

1. **Report.** A minute after the gateway gets an IPv4 address, and every hour after that, the upload thread closes the current heartbeat and posts everything queued to Memfault over HTTPS: heartbeats, reboot events and any coredump (`upload_worker` in [`services.c`](firmware/gateway/src/services.c)). `s2i upload` on the USB shell, or **Send report** on the Hub's Software page, does the same at once.
2. **Check for a release.** Right after each upload the gateway asks Memfault whether a newer release is deployed to its cohort (`memfault_zephyr_fota_start()`). If one is, it downloads the image into slot 1 and restarts.
3. **Install.** MCUboot checks the ECDSA P-256 signature and SHA-256 hash, decrypts the image while it swaps it in, and runs it as a trial. [`main.c`](firmware/gateway/src/main.c) confirms the image 10 s after start if flash and services are ready. An unhealthy trial restarts itself and a hung one is reset by the 3-minute watchdog; either way MCUboot puts the old image back.
4. **Guard against a crash loop.** If the last restart was unexpected (a crash or the watchdog), the first release check after boot waits for the hourly upload. A release that crashes the gateway while it downloads cannot try again every minute.

### OTA releases with version information

Memfault matches a release to the version the device reports, so `firmware/gateway/VERSION` and `CONFIG_MEMFAULT_NCS_FW_VERSION` in [`g2.conf`](firmware/gateway/g2.conf) must agree. The repository keeps 0.3.0. **Build and sign here** on the Hub's Software page writes the next free version into both, in a copy of the sources, and builds and signs it. To release a build:

1. Build and sign it on the Hub, or with the `west build` command in the [gateway README](firmware/gateway/README.md), adding the private `memfault.conf` that holds the project key after `g2.conf`. The key stays out of Git.
2. In Memfault, **OTA Releases → Create release**: the same version, hardware version `nrf7002dk`, software type `s2i-gateway`, and the build's `zephyr.signed.encrypted.bin` as the payload. Upload the same build's `zephyr.elf` under **Symbol Files**.
3. Activate the release for the `default` cohort. The gateway finds it at its next upload; `s2i upload` makes that happen now.
4. Watch the version change under **Devices** in Memfault, and on the Hub's Devices page, where the gateway goes from *On trial* to *Permanent*.

Upload the ELF before any update, over Bluetooth too. Memfault drops heartbeats that arrive before the ELF of their build; it goes back over traces and coredumps once the ELF is there, but not over heartbeats. The first two heartbeats of 0.3.14 were lost that way on November 17. From then on the Hub's build leaves `zephyr.elf` in the release folder next to the signed image.

Every image carries security counter 1, so MCUboot accepts any of our versions, and an image signed with another key or changed in transit is refused as before (see [Update tests](#update-tests-october-24-2026)). The gateway reports its version, Build ID and whether the image is confirmed to the Hub as well (`send_gateway_info()` in [`transport.c`](firmware/gateway/src/transport.c)).

Releases on November 2, 2026:

| Time | What happened | Evidence |
| --- | --- | --- |
| 19:53–20:00 | 0.3.5 started downloading the first 0.3.6 release and overflowed the download thread's 4 KB stack six times. We aborted that release | Memfault: six *Stack Overflow* restarts and coredumps on 0.3.5 |
| 20:13 | 0.3.6, with an 8 KB download stack ([f9f9aae](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/f9f9aaed57f4f44b0517bf81d76f16517e3d2bf9)), installed over Bluetooth from the Hub | Hub request log (`POST /api/updates/start` with image 0.3.6, 20:08) and History page (0.3.5 to 0.3.6 at 20:13) |
| 20:19 | Release 0.3.7 downloaded over Wi-Fi, swapped in and confirmed | Gateway log: `Memfault release check result=1`, then 0.3.7 boots and `Image confirmation result: 0` |
| 20:45 | Release 0.3.8 installed. The first try, on 0.3.7, ran out of network buffers while the radar stream to the Hub was running; with the Hub stopped it finished. 0.3.8 enlarges the send pool and pauses point clouds during an upload ([bca8fab](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/bca8fab64d4a79a72478d5b97934a1b432c96937)) | Gateway log: 0.3.8 boots and confirms |
| 20:56 | Release 0.3.9 installed with the Hub stream running | Gateway log: `release check result=1`, 0.3.9 boots and confirms |
| 21:04 | 0.3.10 written over USB. It is not a Memfault release; its first release check returned 0, so Memfault does not move it back to 0.3.9 | Gateway log; Memfault shows 0.3.10 on the device |

### Coredumps

- `CONFIG_MEMFAULT_NCS_INTERNAL_FLASH_BACKED_COREDUMP` in [`g2.conf`](firmware/gateway/g2.conf) stores a dump in the 48 KiB `memfault_coredump` partition at `0xf4000` ([`app.overlay`](firmware/gateway/app.overlay)).
- The dump keeps the registers and the faulting stack only. Data, BSS, other threads and full thread stacks are turned off (`CONFIG_MEMFAULT_COREDUMP_COLLECT_*=n`), so room data cannot end up in a dump.
- After the restart the dump goes up with the next upload. `s2i diagnostics` shows `coredump=1` while one is waiting.
- Memfault turns addresses into functions and lines with the `zephyr.elf` of the same build, matched by GNU Build ID. Every build since 0.3.7 keeps its ELF next to the signed image; the ELFs for 0.3.6 and 0.3.10 are uploaded.
- To show it: `mflt test assert` on the gateway's USB shell (Memfault's own test, from `CONFIG_MEMFAULT_SHELL`), wait for Wi-Fi, then `s2i upload`.

| Date | Software | Crash | In Memfault |
| --- | --- | --- | --- |
| October 25 | 0.2.0 | `mflt test assert` on purpose | Issue *Assert at memfault_demo_cli_cmd_assert*, stack decoded to `memfault_demo_cli_cmd_assert` and the shell call that ran it |
| November 2 | 0.3.5 | Real: the download thread's stack overflowed during the TLS handshake, six times | Issue *Stack Overflow*, six traces. The 0.3.5 ELF was not kept, so the stack is not decoded |

### Reboot reasons

Memfault's reboot tracking reads the nRF5340 reset reason register at boot. Before a reset that software asks for (an assert, an update), it saves the reason in RAM that survives the reset. Each restart becomes a reboot event in the next upload. Memfault has 25 for our gateway; those of November 2:

| Reason in Memfault | Cause |
| --- | --- |
| Software Reset | A restart asked for in software: after the updates to 0.3.6, 0.3.8, 0.3.9 and 0.3.10 that evening (the 0.3.7 restart is not in Memfault's list), and during the update tests (0.3.99, 18:03) |
| Hardware Watchdog | Our *faulty software goes back* test (17:57 and 18:08): test image 0.3.99 hangs on purpose, the 3-minute watchdog resets it, and MCUboot goes back to 0.3.5 |
| Pin Reset | The RESET button, in the serial recovery test (18:20) |
| Stack Overflow | The download crash loop on 0.3.5 (19:53–20:00) |

The firmware uses the reason as well: `memfault_reboot_tracking_get_unexpected_reboot_occurred()` in [`services.c`](firmware/gateway/src/services.c) holds back the first release check after an unexpected restart. The Hub also logs every gateway restart on its timeline.

### Metrics

The Memfault SDK closes a heartbeat every hour, and the gateway closes one more just before each upload. Our metrics are declared in [`memfault_metrics_heartbeat_config.def`](firmware/gateway/config/memfault_metrics_heartbeat_config.def):

| Metric | Counted in | Meaning |
| --- | --- | --- |
| `gateway_frames_rx` | `transport.c` | Radar frames received from the radar node |
| `gateway_frames_rejected` | `transport.c` | Node messages the gateway could not decode |
| `gateway_wifi_sends`, `gateway_wifi_errors` | `transport.c` | Messages sent to the Hub over Wi-Fi, and failed sends |
| `gateway_uptime_s`, `gateway_wifi_reconnects` | `services.c` | Seconds since boot and Wi-Fi reconnects, set at each upload |
| `room_frames_with_tracks` | `transport.c` | Live radar frames with at least one track |
| `room_tracks_peak` | `transport.c` | Most tracks in one frame since the last upload |
| `room_care_checks`, `room_care_alerts` | `transport.c` | Check-ins and staff alerts the Hub reported for the room, from 0.3.14 (see [MVP Demo](#check-ins-and-alerts-in-memfault)) |

The Zephyr default metrics need no code of ours. `CONFIG_MEMFAULT_NCS_STACK_METRICS` adds the unused stack of NCS threads (`ncs_bt_rx_unused_stack` and others). The SDK adds `cpu_usage_pct`, `Heap_BytesFree`, `TimerTaskFreeStack`, `uptime_s`, `operational_crashfree_hours` and upload success counts, with Wi-Fi (`wifi_sta_rssi`, `wifi_connected_time_ms`, `wifi_disconnect_count`) and Bluetooth link metrics (`bt_connection_rssi`, `bt_disconnect_count`). Memfault lists 50 metric names for our gateway.

The 59-minute heartbeat that ended at 07:42 on November 10, as Memfault shows it: 44,058 radar frames (12.5 a second), 37,685 of them with a track, at most 2 tracks at once, 102,258 messages to the Hub, CPU 6.56%, 16,756 bytes of heap free, and Wi-Fi and Bluetooth connected for the whole time.

Power status is not built. All three devices run from 5 V USB-C adapters (see [Power Budget](#power-budget)), so there is no battery charge to report, and we have not added a metric for the supply.

### Critical device information

`room_frames_with_tracks` and `room_tracks_peak` tell us each hour whether a room's radar is following anyone and how busy the room was, without positions. A room whose frames keep arriving but never have a track for days points to a blocked or moved radar node; `gateway_frames_rx` at zero means the radar node has stopped. These are radar tracks, not people: the Hub on the site decides who is a person, and positions and radar points never leave the site network.

From 0.3.14 the Hub also tells the gateway each time it checks in on someone and each time it alerts staff, and Memfault receives those counts with each heartbeat and every alert within seconds. [Check-ins and alerts in Memfault](#check-ins-and-alerts-in-memfault) describes this.

### Code

| Part | Files |
| --- | --- |
| Memfault, release download, coredump and metric settings | [`g2.conf`](firmware/gateway/g2.conf) |
| Upload, release check, crash-loop guard, `s2i` shell commands | [`src/services.c`](firmware/gateway/src/services.c) |
| Metric counting, version report to the Hub | [`src/transport.c`](firmware/gateway/src/transport.c) |
| Metric list | [`config/memfault_metrics_heartbeat_config.def`](firmware/gateway/config/memfault_metrics_heartbeat_config.def) |
| Coredump partition | [`app.overlay`](firmware/gateway/app.overlay) |
| Image confirmation and watchdog | [`src/main.c`](firmware/gateway/src/main.c) |
| MCUboot signature, encryption, downgrade check | [`sysbuild.conf`](firmware/gateway/sysbuild.conf), [`sysbuild/mcuboot.conf`](firmware/gateway/sysbuild/mcuboot.conf) |
| Hub: build and sign, Send report | [`workshop.py`](software/hub/s2i_hub/workshop.py), [`gateway_wifi.py`](software/hub/s2i_hub/gateway_wifi.py) |

Main commits: [fc1f895](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/fc1f89575323fcd4ad39cc5ce6bfdd78a2410bfa) health uploads and coredumps, [b20e5de](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/b20e5defae62d832004157502f6855a6c3319ef1) hourly uploads and room track counts, [1a844dd](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/1a844dda54146518e3c53c45199e00c49cee843d) updates from Memfault releases, [f9f9aae](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/f9f9aaed57f4f44b0517bf81d76f16517e3d2bf9) download stack and crash-loop guard.

## Closed Loop Development

For this milestone an AI coding agent ran the closed loop on the light node. From a written requirement it wrote the pass test, changed the firmware, built and flashed it, measured the board with a Saleae Logic 8 and a Nordic Power Profiler Kit II (PPK2), and judged the result against the test. The board is a Seeed Studio XIAO nRF52840 Sense driving a 30-pixel WS2812B strip, which has its own 5 V supply: the [light node](#light-node-block-diagram) of our system. We followed the macOS route of the [course starter kit](https://github.com/SolidPD/closed-loop-starter), where the agent drives Logic 2 through its MCP server and the PPK2 through `ppk2-api`. The radar node, gateway and Hub were not changed.

| Requirement (manual 3.7) | Result on November 14 | Evidence |
| --- | --- | --- |
| A peripheral feature built from a requirements prompt, flashed and checked with the Saleae | **Passed.** One `ALERT` command flashes pixels 0–7 red three times. Frames start 499.3 to 500.1 ms apart; the test allowed 500 ± 25 ms | [Prompt and pass test](validation/hil-3.7/saleae-alert/requirements.md) · [Saleae report](validation/hil-3.7/saleae-alert/alert-verification.txt) · [Logic 2 capture](validation/hil-3.7/saleae-alert/neopixel-alert.sal) · [CSV](validation/hil-3.7/saleae-alert/digital.csv) |
| A low-power mode built from a prompt, flashed and measured with the PPK2 before and after | **Measured; below our target.** Standby fell from 3.079 mA to 2.999 mA, 2.6%. The test asked for 10% | [Prompt and pass test](validation/hil-3.7/ppk2/requirements.md) · [Procedure](validation/hil-3.7/ppk2/tools/README.md) · [Firmware](validation/hil-3.7/power-firmware/README.md) |

### Peripheral feature: a WS2812B alert

**Requirement.** One `ALERT` line sent over USB makes the XIAO set pixels 0–7 to red (R = 25) with pixels 8–29 off, then turn all 30 pixels off, three times. The XIAO times all six frames itself, and the first data edges of consecutive frames must be 500 ± 25 ms apart. The older commands `1`–`4` (one steady region each) and `OFF` must still work.

**Pass test, written before the firmware.**

1. Saleae CH0 on the strip's DIN, after the 330 Ω series resistor, at 25 MS/s. The strip, XIAO and Saleae share ground.
2. Start the capture, then send exactly one `ALERT`. One `ACK ALERT` must come back within 5 s.
3. Decode every frame as 30 GRB pixels and check every pixel.
4. Exactly six frames, five intervals each between 475 and 525 ms, and no further edge for at least 500 ms after the last frame.

**Firmware.** [`alert-firmware`](validation/hil-3.7/alert-firmware/README.md) is a separate Zephyr application. It reads commands from USB CDC ACM, and an LED thread sends each frame through Zephyr's WS2812 I2S driver on D0 (P0.02).

**Result.** `verify_alert.py` decoded the exported capture:

| Frame | Start (s) | Interval (ms) | Pixels on |
| ---: | ---: | ---: | --- |
| 1 | 0.438955 | | 0–7 red |
| 2 | 0.938263 | 499.308 | none |
| 3 | 1.438175 | 499.912 | 0–7 red |
| 4 | 1.938157 | 499.982 | none |
| 5 | 2.438233 | 500.076 | 0–7 red |
| 6 | 2.938126 | 499.893 | none |

The board sent one `ACK ALERT`, and DIN stayed low for the remaining 2.139 s of the capture after the last frame. Every check in the pass test held.

![Frame starts and the first 36 µs of frame 1](validation/hil-3.7/saleae-alert/alert-waveform.png)

*Plotted from the Saleae CSV export (`digital.csv`); open `neopixel-alert.sal` in Logic 2 to see the capture itself.*

### Low-power mode: System OFF with a wake button

**Requirement.** Lower the light node's standby current without changing what it does. At power-up and at each press of a button on D3 (P0.29, active low), the board LED and pixels 0–7 light red for about one second, then turn off, and the board returns to standby. To pass, the new build's mean standby current must be at least 10% below the reference, measured the same way, and both builds must still answer the button.

**Two builds of one application** ([`power-firmware`](validation/hil-3.7/power-firmware/README.md)). Both have USB, UART and logging turned off. The reference waits in System ON for an edge interrupt on D3. The low-power build adds [`system-off.conf`](validation/hil-3.7/power-firmware/system-off.conf) (`CONFIG_POWEROFF`): it arms D3 as a level wake source and calls `sys_poweroff()`, and the button press restarts the chip.

**Measurement.** The PPK2 in source-meter mode supplied 5.0 V to the XIAO's 5V (VBUS) pin and was its only supply. The USB cable, strip and Saleae were disconnected. [`measure.py`](validation/hil-3.7/ppk2/tools/measure.py) recorded 22 s at a nominal 100 kS/s and averaged the same 3–8 s window for both builds, before the button was pressed.

| Build | Mean standby current at 5.0 V | Button press |
| --- | ---: | --- |
| Reference, System ON | 3.079 mA | Current rises, then returns to standby |
| Low power, System OFF | 2.999 mA | Current rises, then returns to standby |

Standby current fell by 0.080 mA, or 2.6%, so the build did not meet our 10% target. In a separate check with the strip on its own supply, a press in System OFF lit pixels 0–7 red for about a second, as required.

![PPK2 current of both builds: standby window and button press](validation/hil-3.7/ppk2/current-comparison-5v.png)

*PPK2 samples averaged over 100 ms.*

**Why the saving is small.** The nRF52840 Product Specification ([Sleep table](https://docs.nordicsemi.com/r/bundle/ps_nrf52840/page/_tmp/nrf52840/autodita/current/parameters.i_sleep.html)) gives a typical 17.37 µA for System ON while the chip waits on a GPIOTE input event, which is how Zephyr's nRF GPIO driver serves the reference build's edge interrupt. For System OFF it gives 0.40 µA without RAM retention and 1.86 µA with full RAM retention. Both figures are under 1% of the 3 mA we measured, so almost all of that current comes from the rest of the XIAO on its 5 V input, which both builds share. System OFF removes what the chip draws, but at this supply point the board hides it.

**Next.** Measure both builds again with the PPK2 at 3.7 V on BAT+ and BAT− and USB unplugged, as the starter kit wires a XIAO. The kit notes that XIAO owners report 2 to 5 µA asleep when it is powered that way. We will also measure the light node's normal firmware, with its USB console and BLE advertising on, as the starting point.

### Code

| Part | Files |
| --- | --- |
| Alert firmware: USB commands, frame timing, WS2812 over I2S | [`src/main.c`](validation/hil-3.7/alert-firmware/src/main.c), [`src/protocol.c`](validation/hil-3.7/alert-firmware/src/protocol.c), [`app.overlay`](validation/hil-3.7/alert-firmware/app.overlay) |
| Command parser tests on the host | [`tests/test_protocol.c`](validation/hil-3.7/alert-firmware/tests/test_protocol.c), [`tests/test_sender.py`](validation/hil-3.7/alert-firmware/tests/test_sender.py) |
| Sending `ALERT` and checking the Saleae export | [`tools/send_command.py`](validation/hil-3.7/alert-firmware/tools/send_command.py), [`tools/verify_alert.py`](validation/hil-3.7/alert-firmware/tools/verify_alert.py) |
| Standby firmware, both builds | [`src/main.c`](validation/hil-3.7/power-firmware/src/main.c), [`system-off.conf`](validation/hil-3.7/power-firmware/system-off.conf) |
| PPK2 capture and comparison | [`tools/measure.py`](validation/hil-3.7/ppk2/tools/measure.py) |

The firmware, tools and evidence were added in commit [63d47bb](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/63d47bbfd9ffe4f97a4f46ace51a0a7c8d8814ce).

## MVP Demo

For the MVP the radar node, light node, speaker node and gateway run in one room with the Hub on a laptop. The radar node finds the person, the Hub decides, the speaker node asks out loud, the light node shows it in the room, staff get a push message, and Memfault receives device health and the room's check-ins and alerts. A second gateway runs the same firmware on the same Hub.

| Requirement (manual 3.11) | Status on December 2 | Evidence |
| --- | --- | --- |
| At least two devices showing the functions below | Two gateways run our signed firmware, report to Memfault and took signed updates over the air. Since November 26 one Hub connects to both. In the room, the radar node, the light node, the speaker node and Gateway 1 work together | [Two gateways, one Hub](#two-gateways-one-hub), [Product Function](#product-function), [Light node](#light-node-the-rooms-light-strip), [Speaker node](#speaker-node-asking-out-loud) |
| Key data from the devices to a cloud server | Working | Memfault counts every check-in and staff alert and receives each alert within seconds, beside the room's track counts and device health every hour. Tested on November 17 with gateway 0.3.14; alerts from the Hub reached Memfault's Issues page up to November 27, on 0.3.26: [Check-ins and alerts in Memfault](#check-ins-and-alerts-in-memfault) |
| Over-the-air updates with signed images | Working on both gateways | Built and signed on the Hub, installed from it over Bluetooth at the address the gateway reports: Gateway 2 from 0.3.26 to 0.3.27 on November 27 (4 min 36 s), from 0.3.28 to 0.3.29 on November 28 (4 min 25 s) and from 0.3.34 to 0.3.35 on November 29 (5 min 43 s); Gateway 1 from 0.3.34 to 0.3.35 on December 1. Release 0.3.15 from Memfault over Wi-Fi to both gateways on November 18: [Signed updates over Bluetooth](#signed-updates-over-bluetooth), [Wireless Demo](#wireless-demo--secure-firmware-updates), [OTA releases](#ota-releases-with-version-information) |
| Git hooks or CI running unit tests | CI working until November 21; not run since | Firmware CI builds the three firmware applications and runs their unit tests on every push; its last run passed on November 21. Pushes were then paused until December 1, and the later commits have not run in GitHub Actions. The Hub's 2,901 tests ran on our computer on December 2 with no failure: [Tests and CI](#tests-and-ci) |
| Closed Loop AI development | Done on the light node | [Closed Loop Development](#closed-loop-development) |
| Memfault for managing devices | Working on both gateways, one cohort | On November 28 Memfault received heartbeats from Gateway 1 at 19:54 and from Gateway 2 at 20:07. On November 29 the ELFs of 0.3.34 and 0.3.35 went to Symbol Files, and Memfault listed Gateway 1 on 0.3.34 and Gateway 2 on 0.3.35. Both gateways have run 0.3.35 since December 1: [Two gateways, one Hub](#two-gateways-one-hub), [Fleet Management](#fleet-management) |
| Peripheral devices | Working | The light strip and the speaker node: [Light node](#light-node-the-rooms-light-strip), [Speaker node](#speaker-node-asking-out-loud) |

### Light node: the room's light strip

The light node is a XIAO nRF52840 Sense driving a WS2812B strip. Until November 30 it was a 1 m, 30-LED strip (Adafruit 2538) on pin D0 through a 330 Ω resistor, with its own 5 V supply, a USB-C power-delivery sink board that we measured at 4.97 V, sharing ground with the XIAO; the tests below used it. Since the demonstration on November 30 the node drives a strip of 8 groups of 7 LEDs (56 in all) on D1, with the I2S clocks on D2 and D3 ([5490a63](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/5490a634a9ad0a3de57dd96b8c5a90102558a299)).

```mermaid
flowchart LR
    H["Hub<br/>decides what the strip shows"] -->|"Wi-Fi, LIGHT_COMMAND 131"| G["Gateway<br/>one command at a time"]
    G -->|"BLE write: 7 or 13 bytes"| N["Light node<br/>draws the effect itself"]
    N -->|"BLE notify: 3-byte ACK"| G
    G -->|"LIGHT_ACK 5"| H
    N -->|"WS2812B data on D1"| S["56-LED strip"]
```

| Part | What it does |
| --- | --- |
| Light node firmware | A BLE peripheral named `S2I-Light`. A 7-byte command sets a steady colour on any of four segments; a 13-byte command starts an effect: static, breathe, blink, spectrum, wave, chase, twinkle or spot, with a second colour, a speed and a value of its own. The node draws the effect by itself, so a change is one command, and it answers each command with a 3-byte ACK: OK, bad length, bad value or busy |
| Gateway | From 0.3.12 it connects to the light node by its service UUID and writes each command from the Hub to it, one at a time, answering *busy* when it cannot. From 0.3.13 it passes on effects as well |
| Hub | `lights.py` decides what the strip shows, first match wins: a red blink while the Hub is calling staff, amber breathing while it checks in, a scene chosen on the Lights page, then the night path. With the strip drawn on a wall, the night path is a warm glow that follows the person along it. Each command waits for the last one's ACK |

**Lights page.** An on and off switch, the eight effects (each tile plays a preview), a colour wheel with swatches and a second colour, brightness, speed or glow width, direction and the four segments. Three switches decide whether the strip is used during alerts, whether the night light follows the person, and whether the data line enters from the other end. A change goes out at once, and the strip in the 3D room shows the colour of each LED from the command that was sent.

**Where the strip is.** The Room page places the strip on a wall: which wall, how far along it, length, height and LED count. **Find the light strip** on the Devices page measures it with the radar instead: the person stands still for 5 s at points along the strip, and the Hub fits a line to the stops and moves it onto the wall within 1 m that runs the same way.

Measured on November 16:

| Test | Result |
| --- | --- |
| Commands from a computer straight to the light node over BLE | Every command answered within 20 to 135 ms; three malformed commands refused |
| Hub → gateway → light node | 11 commands, all answered OK, 106 to 204 ms from the Hub to the ACK back. The radar ran at 12.3 frames a second with no missing frame at the same time |
| The eight effects | All answered OK. A Saleae Logic 8 on the data line for 2 s saw one frame for a steady colour, 92 for breathe and 94 for wave, about 47 a second |
| A fall in the Hub's practice room | Amber breathing at the check-in, a red blink at the alert, and the chosen scene again once the person got up |

### Speaker node: asking out loud

The speaker node is a XIAO nRF52840 Sense with its own PDM microphone, a MAX98357A amplifier and a 4 Ω, 3 W speaker, powered over USB. From November 21 it was the gateway's third Bluetooth node, beside the radar and light nodes, and the gateway carried its sound to and from the Hub, as drawn below. The sound over that link still broke up at times, so since November 30 the demonstration Hub takes the speaker node's sound over USB serial on the same computer (voice setting `port` set to `usb`); the gateway link remains the default. In the product the speaker sits in the gateway (HRS-07); the prototype keeps it on a node of its own.

```mermaid
flowchart LR
    N["Speaker node<br/>microphone, amplifier, speaker"] -->|"BLE notify: 20 ms sound frames,<br/>only while someone speaks"| G["Gateway<br/>relays, does not decode"]
    G -->|"Wi-Fi"| H["Hub<br/>name, words, meaning, reply"]
    H -->|"Wi-Fi"| G
    G -->|"BLE write: speech, chime, alarm"| N
```

| Part | What it does |
| --- | --- |
| Speaker node firmware | Sends the microphone as 16 kHz IMA ADPCM, 20 ms to a frame, only while someone is speaking: it starts 8 dB above the room's level, keeps 0.5 s from before, and stops 0.8 s after the speech ends. While it plays, it sends everything, so the Hub can cancel its own voice. It starts a reply once 300 ms of it has arrived, and makes its chime and alarm itself. Until November 30 its watchdog was fed only between sounds, so the node restarted 13 s into the alarm; it is now fed while a sound plays ([8224d1f](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/8224d1f7f0fabea9587c00dbf0d66ca9bbe63e93)) |
| Gateway | From 0.3.17 it relays the node's frames both ways without decoding them, on a link at a 15 ms interval and the 1M PHY |
| Hub | Listens for its names ("hi S2I", "你好小i"), finds where a sentence ends, writes it down and decides what it means: rules first, then a language model on the same computer. It answers in a voice of its own and keeps its usual replies ready on disk |

| Step | Model or method | Runs on |
| --- | --- | --- |
| Its name | sherpa-onnx keyword spotter, zh-en, 3M | Processor |
| End of a sentence | Silero VAD 6.2 | Processor |
| Recognition | Qwen3-ASR-0.6B, int8 | Processor |
| Meaning | Rules, then Qwen3.5-4B (Q4_K_M) with llama.cpp, 8 s at most | Graphics card |
| Reply | Qwen3-TTS 1.7B | Graphics card |
| Echo cancelling | WebRTC AEC3 | Processor |

**In a check-in.** When the Hub checks in, the speaker node asks "Are you OK?". An answer such as "我没事" or "I'm OK" ends the check-in and the alert, as **They are OK** does on the Hub, whoever in the room says it. If the person is still on the floor, it asks again 2 minutes later. A call for help, such as "help" or "I can't get up", tells staff at once. Called by name, it also turns the light strip on and off or to a colour, and answers questions about the room.

**Since November 30.** The demonstration Hub answers in English and, once called, keeps listening until it is sent away or nobody has spoken to it for 2 minutes (voice setting `listen_after` set to `until_bye`). It gives no answer to talk that is not meant for it, and talk to someone else does not shorten the time it keeps listening. "I'm OK" with a cough or a filler word beside it still ends an alarm, and a call for help is heard at any loudness.

Measured on November 28:

| Test | Result |
| --- | --- |
| 173 written sentences: fine, help, lights, chat | Rules alone placed 162, rules and the model 167. No call for help was taken as fine |
| 20 replies through gateway 0.3.28: 10 made on the spot, 10 kept ready | No break in the sound. The gateway dropped 4 sound frames. With Wi-Fi power saving on and a 120 ms start, the 10 made on the spot broke up 515 times and the gateway dropped 84 frames |
| From the Hub's request to the first sound | 0.20 s for a reply kept ready, 0.52 s for one made on the spot (medians) |

### Check-ins and alerts in Memfault

Memfault already showed how each gateway was doing. From gateway 0.3.14 it also shows what the product is for: how often the Hub checked in on someone in a room, and how often it called staff.

```mermaid
sequenceDiagram
    participant H as Hub
    participant G as Gateway 0.3.14
    participant M as Memfault
    H->>G: CARE_EVENT 132: check-in
    G->>G: room_care_checks + 1
    H->>G: CARE_EVENT 132: alert
    G->>G: room_care_alerts + 1, trace event room_care_alert
    G->>M: About 3 s later: the trace event
    G->>M: Every hour: the heartbeat with both counts
```

1. **What the Hub sends.** `_send_care_event()` in [`hub.py`](software/hub/s2i_hub/hub.py) sends 4 bytes for each check-in and each alert: format 1, the event (1 check-in, 2 alert), the kind of concern (1 on the floor, 2 a bed or sofa wait, 3 not moving) and a flag for a fast drop. Only the real room sends them; recordings and the practice room do not.
2. **What the gateway counts.** `note_care()` in [`transport.c`](firmware/gateway/src/transport.c) adds one to `room_care_checks` or `room_care_alerts`, which go up with the heartbeat. Each alert is also a trace event, `room_care_alert`. Its status is the kind of concern, plus 8 after a fast drop, so Memfault's Issues page groups alerts by kind.
3. **Within seconds.** An alert starts an upload about 3 s later (`s2i_services_upload_soon()` in [`services.c`](firmware/gateway/src/services.c)). This upload sends only what is queued. It does not close a heartbeat or check for a release, because Memfault takes at most 100 heartbeats and 100 release checks a day from each device ([rate limits](https://docs.memfault.com/docs/platform/rate-limiting)). Alerts close together share one upload, and there is at most one such upload a minute. Without Wi-Fi the alert goes with the next report.

Where the person was, who they are, how long they lay still and the room's timeline stay on the site. The night rules count as a bed or sofa wait, so sleep is not named.

**Test on November 17.** The gateway ran 0.3.14. With the Hub stopped, [`send_test_events.py`](validation/mvp/care-events/send_test_events.py) took its place on the gateway's TCP port and sent one check-in (not moving) and one alert (on the floor after a fast drop), at 23:08 and again at 23:12. These were test events, not alerts about a person.

| Check | Result at 23:12 |
| --- | --- |
| Gateway log | `Care check cause=3 sudden=0`, then `Care alert cause=1 sudden=1` |
| 3 s after the alert | `Alert upload: queued events only`, 67 bytes sent |
| A message with an unknown event | Refused: the gateway's count of refused messages went from 1 to 2 |
| Memfault, Issues | *Room Care Alert at process_input [Status: 9]* on 0.3.14 |
| Memfault, the heartbeat sent with `s2i upload` at 23:13 | `room_care_checks: 1`, `room_care_alerts: 1` |

The heartbeat of the 23:08 test was lost because the ELF of 0.3.14 reached Memfault after it (see [OTA releases](#ota-releases-with-version-information)); its trace event was kept. Evidence: [gateway log 23:08](validation/mvp/care-events/gateway-log-2308.txt), [gateway log 23:12](validation/mvp/care-events/gateway-log-2312.txt), [Memfault heartbeat](validation/mvp/care-events/memfault-heartbeat-2313.jpg), [Memfault issue](validation/mvp/care-events/memfault-issue-2311.png).

### Two gateways, one Hub

On November 18 a second nRF7002 DK (Memfault serial F4CE360016BC) was given the same 0.3.14 image as the first (F4CE36001658) over USB. It joined the Wi-Fi through the Hub's Gateway Wi-Fi card and appeared in Memfault's `default` cohort at its first upload. The Hub connected to both, with `--gateway` given once for each. The radar node stayed with the first gateway, so the second one's Bluetooth receiver was stopped with `s2i_ble stop`.

Release 0.3.15 was built and signed on the Hub. Its ELF went to Symbol Files first, then it was released to the `default` cohort as in [OTA releases](#ota-releases-with-version-information). Each gateway found it at its next upload, downloaded it over Wi-Fi, restarted and confirmed itself:

| Gateway | Release found | Running 0.3.15 | Confirmed |
| --- | --- | --- | --- |
| F4CE360016BC | 21:28:33 | 21:32:01 | 21:32:10 |
| F4CE36001658 | 21:32:44 | 21:36:09 | 21:36:19 |

Memfault then listed both devices on 0.3.15, with Build ID 64c71eac…, and the release at 100% (2 of 2). 0.3.15 carries the same firmware as 0.3.14 under a new version number, so what this tested is the update itself. Evidence: gateway logs for [F4CE360016BC](validation/mvp/two-gateways/gw2-F4CE360016BC-log.txt) and [F4CE36001658](validation/mvp/two-gateways/gw1-F4CE36001658-log.txt), and Memfault's [release](validation/mvp/two-gateways/memfault-release-0.3.15-2of2.png) and [devices](validation/mvp/two-gateways/memfault-devices-both-0.3.15.png) pages.

Since November 26 the Hub finds both gateways by itself and shows each as a room of its own, with Gateway 1, Gateway 2 and Practice at the top of every page. Each gateway reports which board it is (from 0.3.16), and the Hub keeps each room to the board it first heard there, so the two cannot swap places on a new network. Gateway 2 has no radar node, so the fall demonstration uses Gateway 1's room.

### Signed updates over Bluetooth

The Hub builds the gateway from the repository's sources with the next version number, signs it with the team's key and installs it over Bluetooth (Software page, **Signed update over Bluetooth**). Since November 24 it connects only to the Bluetooth address the gateway reports over Wi-Fi, never to a name, so a board that copies the gateway's name cannot take the update. Gateway software before 0.3.21 reports no address and is updated over USB instead. MCUboot checks the signature as for any update, the new image runs as a trial, and the Hub marks the update done only when the gateway returns with the new version and has confirmed itself.

| Date | Gateway | Update | Connect and upload | Restart, back on Wi-Fi | Confirmed | Total |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Nov 22, 20:55 | Gateway 1 | 0.3.18 → 0.3.20 | about 2 min 04 s | 142 s | | 4 min 44 s |
| Nov 27, 13:43 | Gateway 2 | 0.3.26 → 0.3.27 | 12 s + 114 s | 143 s | 2 s | 4 min 36 s |
| Nov 28, 17:02 | Gateway 2 | 0.3.28 → 0.3.29 | 119 s | 144 s | 2 s | 4 min 25 s |
| Nov 29, 15:42 | Gateway 2 | 0.3.34 → 0.3.35 | 193 s | 143 s | 2 s | 5 min 43 s |
| Dec 1, 22:44 | Gateway 1 | 0.3.34 → 0.3.35 | | 143 s | 2 s | |

The gateway stays on Wi-Fi, connected to the Hub, while the image uploads; on November 22, with Gateway 1's radar running, the room's data kept flowing until the restart. 0.3.27, 0.3.29 and 0.3.35 differ from 0.3.26, 0.3.28 and 0.3.34 only in the version number, so these runs test the update itself. The update of November 22 was made before the Hub reached gateways by address. For December 1 the Hub's timeline has the restart (22:44:14), the return with 0.3.35 (22:46:37) and the confirmation (22:46:39), but not the start of the upload.

### Gateway releases since 0.3.15

Each release was built from the repository's sources and signed with the team's key. The ELFs of 0.3.18, of 0.3.20 to 0.3.29, and of 0.3.34 and 0.3.35 are in Memfault's Symbol Files. Both gateways run 0.3.35.

| Version | Date | What changed |
| --- | --- | --- |
| 0.3.16 | Nov 21 | Reports which board it is and connects only to the nodes the Hub certified for it |
| 0.3.17, 0.3.18 | Nov 21 | The speaker node is its third node; its sound is relayed between the node and the Hub. Up to four Bluetooth links, so 0.3.17 also changed the network core and went in over USB. The speaker link runs at a 15 ms interval on the 1M PHY: a 2M PHY build (0.3.19) made Wi-Fi fail 27 times in 30 s and cut the radar to 11.3 frames a second, so it was dropped |
| 0.3.20 | Nov 22 | A send to the Hub that times out part-way finishes in the next round instead of closing the Hub's session. In the next hour the Hub saw no closed session, where 0.3.18 had 1 to 16 an hour |
| 0.3.21 | Nov 24 | Reports its own Bluetooth address, so the Hub can reach it only there; keeps the Hub's radar switch over restarts |
| 0.3.22 | Nov 26 | Installs a Memfault release by itself only when the Hub's switch allows it, off by default; a Memfault download and an update from the Hub take turns at the second slot |
| 0.3.26 | Nov 27 | Network self-check fixed, below |
| 0.3.28 | Nov 28 | Wi-Fi power saving off. With it on, the speaker node's sound arrived late and broke up |
| 0.3.34 | Nov 29 | The Wi-Fi chip is no longer reset as hung while the gateway is idle, and a gateway whose Wi-Fi stays down restarts, below |
| 0.3.23, 0.3.27, 0.3.29, 0.3.35 | Nov 26 to 29 | The same firmware as the release before, with a new version number, for update tests |

0.3.24 was the first fix for the network self-check below. It ran on Gateway 1 for 50 minutes on November 27 and was replaced by 0.3.26 after review; 0.3.25 never ran. 0.3.30 to 0.3.33 were steps toward 0.3.34 that did not pass review. Only 0.3.30 ran, on Gateway 2, for the comparison below.

### Gateway network self-check

On November 16 the gateway stayed joined to Wi-Fi, with an address, for hours while nothing reached it or left it, until it was restarted. From 0.3.13 it pings the router every 30 s while joined. Four missed answers in a row make it rejoin Wi-Fi, which also fetches a new address lease, and ten restart it. `s2i diagnostics` shows `router_misses` and `router_rejoins`.

On November 27 Gateway 1 lost Wi-Fi during a voice conversation and did not come back: four missed pings made it rejoin while the Hub's session was still busy, the rejoin hung, and the restart counted only while it was joined. From 0.3.26 a round in which the Hub's session was heard counts as an answer, no check runs during an update over Bluetooth, and a rejoin the check started that gets no address within about 90 s restarts the gateway.

On November 29 both gateways dropped off Wi-Fi within a minute of each Hub restart, and Gateway 1 sometimes did not come back. With power saving off (0.3.28) the Wi-Fi chip stays awake, and the Wi-Fi driver's recovery took it for hung whenever the gateway had a few seconds with nothing to send, then reset it. With the Hub stopped, both gateways on 0.3.28 and 0.3.29 were reset about every 70 s, and Gateway 1 then failed to rejoin. From 0.3.34 that recovery is off, and a gateway that had an address this boot and has had none for 2 minutes restarts; a new association first gets 60 s to obtain its address. With the Hub stopped for about 3 minutes, Gateway 2 on 0.3.34 and Gateway 1 on 0.3.34, with its three nodes, were not reset and stayed on Wi-Fi. Commits: [472c3d1](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/472c3d148fc2502f6ad520d7f03f1e291da22f2b) to [216726d](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/216726d659a5c9a1c19d56f93921223d1be931ac).

### Tests and CI

**Firmware CI.** Every push and pull request that changes `firmware/`, `software/`, `tests/` or `.github/` runs [`firmware-ci.yml`](.github/workflows/firmware-ci.yml) in GitHub Actions, inside the official Zephyr CI container. A stage that fails fails the run, and the HEX files, logs and a summary are kept as an artifact.

| Stage | What it does |
| --- | --- |
| CI checks | Unit tests of the CI's own failure handling (`.github/ci/tests`) |
| setup | Fetches nRF Connect SDK v3.4.0 at the revisions pinned in `.github/ci/west.yml` |
| radar_node, light_node | Builds both XIAO applications |
| gateway | Builds the gateway with MCUboot, signs it with a key made for that run, and checks the signature with `imgtool verify` |
| zephyr-unit-tests | Twister runs our ztest suites on QEMU: the gateway's parser for the radar stream (`rx_stream`), the radar node's TI frame parser (`ti_frame`) and the light strip (`light_strip`) |
| python-unit-tests | The computer monitor's protocol tests |

The last run, [#148](https://github.com/ese5180/f26-t03-smart-space-intelligence/actions/runs/44948039525) on commit 2ad21c6 (November 21), passed all six stages in 18 min 1 s. Runs #124 to #147 show as cancelled: each was replaced by the next push, because the workflow cancels a run still going on the same branch.

**The Hub's tests.** `software/hub/tests` holds 75 test files run with Python's `unittest`: the care and fall rules, posture, people counting, the gateway protocol, updates over Bluetooth, voice and the page scripts, and property tests that try many random rooms and timelines. We run them all before each code review. On commit [848059a](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/848059a421b86d72d124ebae114559bdeeca6b90) (December 2), whose Hub code is what the demonstration laptop runs, the full run of 2,901 tests took 6 min 9 s with no failure or error: 2,851 passed, 48 were skipped and 2 failed as expected. The 55 property tests need the `hypothesis` package; without it they are skipped as one.

**Since November 21.** The course staff asked us on November 21 to pause GitHub work that is billed, so pushes stopped until December 1. The commits of those days reached `main` together on December 2, marked `[skip ci]`, and GitHub Actions cannot run on the repository at present, so CI has not run on them. They also widen CI: Firmware CI builds the radar node's deployed profiles and the speaker node and requires the light-effects suite as well, and a second workflow, Hub CI, runs the Hub's tests on Windows on every change to `software/hub`.

We use no Git hooks.

### Code

| Part | Files |
| --- | --- |
| Light node: BLE service, commands, effects, WS2812B over I2S | [`firmware/light_node/src`](firmware/light_node/src) |
| Light node: driving it from a computer over BLE | [`tools/drive_over_ble.py`](firmware/light_node/tools/drive_over_ble.py) |
| Gateway: light node link, commands and ACKs | [`src/ble_receiver.c`](firmware/gateway/src/ble_receiver.c), [`src/transport.c`](firmware/gateway/src/transport.c) |
| Gateway: check-ins and alerts, the quick upload, the router check | [`src/transport.c`](firmware/gateway/src/transport.c), [`src/services.c`](firmware/gateway/src/services.c), [`config/`](firmware/gateway/config) |
| Shared command and ACK format | [`firmware/common/s2i_ble.h`](firmware/common/s2i_ble.h) |
| Hub: what the strip shows, the strip on the wall, sending check-ins and alerts | [`lights.py`](software/hub/s2i_hub/lights.py), [`strips.py`](software/hub/s2i_hub/strips.py), [`hub.py`](software/hub/s2i_hub/hub.py), [`protocol.py`](software/hub/s2i_hub/protocol.py) |
| Hub: Lights page | [`web/`](software/hub/web) |
| Speaker node: microphone, speaker, Bluetooth sound | [`firmware/audio_node`](firmware/audio_node) |
| Gateway: speaker relay, certified nodes, network self-check, power saving | [`src/ble_receiver.c`](firmware/gateway/src/ble_receiver.c), [`src/transport.c`](firmware/gateway/src/transport.c), [`src/services.c`](firmware/gateway/src/services.c) |
| Hub: voice | [`s2i_hub/voice`](software/hub/s2i_hub/voice), [`care.py`](software/hub/s2i_hub/care.py) |
| Hub: certified nodes, two gateways, updates over Bluetooth | [`boards.py`](software/hub/s2i_hub/boards.py), [`ota.py`](software/hub/s2i_hub/ota.py) |

Main commits: [1c03841](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/1c038418acd0264ff391237d3d0f478a63c182ce) light node firmware, [fafee28](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/fafee28aa2998b955796c557c146b3e0bc79de0f) gateway link to the light node, [bf653f7](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/bf653f7bdaca0c8b5968a6b8cb0b402be70425d1) Hub light commands, [60bb401](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/60bb4015d33902592657131f5a92a4e378f8f619) effects on the node, [b92371d](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/b92371d26d1bae3be4142ffc8c9f165053986edb) gateway 0.3.13, [0e37146](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/0e3714663697d80dc3fe3369ad5918907ec3ed3f) what the strip shows, [d938b0a](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/d938b0a4c3a9e89ac681c12c7f2cad380b033adf) Lights page, [83c562c](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/83c562c58403a7126e390f10098a8305e46207bc) the strip on the wall, [060d920](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/060d9205d4ae2a00eb614c55e6723444d4b4ebab) and [d458b8f](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/d458b8f0f1414e4d46d9bbcfb13c3a6d970f5706) check-ins and alerts in Memfault.

## Credits

The final report website is at https://ese5180.github.io/f26-t03-smart-space-intelligence/. Its [Credits page](https://ese5180.github.io/f26-t03-smart-space-intelligence/credits.html) lists the same third-party work as this section.

FallSentry brings together embedded firmware, a Windows Hub and models that run at the site.

Firmware versions below refer to the project SDK. Hub model and runtime versions refer to the Windows package built on November 26 from commit [cd1d54c](https://github.com/ese5180/f26-t03-smart-space-intelligence/commit/cd1d54cd040a2ff2fa0bb5ed9cbfbf46bcf7e762). Distribution notices are included in the package and in the components' upstream releases.

### Firmware and radio

| Component and version | Where it is used | License |
|---|---|---|
| [nRF Connect SDK v3.4.0](https://github.com/nrfconnect/sdk-nrf/tree/v3.4.0) and [nrfxlib v3.4.0](https://github.com/nrfconnect/sdk-nrfxlib/tree/v3.4.0) | Nordic boards, build manifest and radio libraries | Module-specific terms, including Nordic 5-Clause License |
| [Zephyr ncs-v3.4.0](https://github.com/nrfconnect/sdk-zephyr/tree/ncs-v3.4.0) | Embedded OS, Bluetooth stack and drivers | Apache-2.0 |
| [MCUboot ncs-v3.4.0](https://github.com/nrfconnect/sdk-mcuboot/tree/ncs-v3.4.0) | Gateway image verification and rollback | Apache-2.0 |
| [Memfault Firmware SDK 1.40.0](https://github.com/memfault/memfault-firmware-sdk/tree/1.40.0) | Gateway device health, coredumps and release integration | Memfault Firmware SDK License |
| [TI mmWave-L SDK 05.05.03.00](https://www.ti.com/tool/MMWAVE-L-SDK), Presence Demo and GTRACK | People tracking on the TI radar chip | TI SDK component manifest; BSD-style terms in GTRACK source |

A November 9 dependency audit counted about 1.20 million lines across third-party source files read by the compiler for four images: gateway 0.3.10 application, bootloader and network core, plus the XIAO radar node. Each file was counted once across the audit. These are dependency-file lines. Our own source count is on the [Source & Build](https://ese5180.github.io/f26-t03-smart-space-intelligence/source.html) page.

Source: team firmware dependency audit, November 9, 2026, using `ninja -t deps`.

### The Windows Hub

| Component and version | Where it is used | License |
|---|---|---|
| [CPython 3.12.10](https://www.python.org/downloads/release/python-31210/) | Hub and voice runtimes | PSF License 2.0 |
| [FastAPI 0.115.6](https://github.com/fastapi/fastapi); [Uvicorn 0.34.0](https://github.com/Kludex/uvicorn) | Hub API and server | MIT; BSD-3-Clause |
| [websockets 14.1](https://github.com/python-websockets/websockets); [HTTPX 0.28.1](https://github.com/encode/httpx) | Streaming updates and HTTP client | BSD-3-Clause |
| [smpclient 7.3.0](https://github.com/intercreate/smpclient); [Bleak 3.0.2](https://github.com/hbldh/bleak); [pySerial 3.5](https://github.com/pyserial/pyserial) | Firmware update transport and board connection | Apache-2.0; MIT; BSD-3-Clause |
| [Paho MQTT 2.1.0](https://github.com/eclipse-paho/paho.mqtt.python) | Optional MQTT integration | EPL-2.0 OR BSD-3-Clause |
| [three.js r160](https://github.com/mrdoob/three.js/tree/r160) (0.160.0) | Room visualization in the browser | MIT |
| [llama.cpp b12211](https://github.com/ggml-org/llama.cpp/releases/tag/b12211) and its Windows Vulkan runtime | Local language-model inference | MIT; LLVM OpenMP and bundled vendor notices apply |
| [sherpa-onnx 2.0.2](https://github.com/k2-fsa/sherpa-onnx); [ONNX Runtime 1.32.0](https://github.com/microsoft/onnxruntime) | Local speech and voice inference | Apache-2.0; MIT |
| [pywebrtc-audio 0.2.0](https://pypi.org/project/pywebrtc-audio/0.2.0/) with WebRTC AEC3 | Reduces the speaker node's echo in the microphone signal | Apache-2.0 bindings; bundled WebRTC BSD-3-Clause. See package notices. |
| [PyTorch 2.15.0+cu132](https://github.com/pytorch/pytorch); [Transformers 5.15.1](https://github.com/huggingface/transformers) | Voice model execution | BSD-3-Clause and bundled notices; Apache-2.0 |
| [qwen-tts-hf 0.1.1.post1](https://github.com/andimarafioti/Qwen3-TTS/tree/distribution/qwen-tts-hf); [faster-qwen3-tts 0.5.4](https://github.com/andimarafioti/faster-qwen3-tts) | Speech synthesis runtime | Apache-2.0; MIT |
| [NumPy 2.5.5](https://github.com/numpy/numpy); [SciPy 1.18.1](https://github.com/scipy/scipy); [SoundFile 0.14.0](https://github.com/bastibe/python-soundfile) | Audio arrays, processing and file I/O | BSD-3-Clause and bundled component terms |

#### Libraries bundled with llama.cpp

The b12211 release includes cpp-httplib, nlohmann JSON and rotate-bits (MIT), xxHash (BSD-2-Clause), and public-domain code for SHA-1 and SHA-256. The released Windows bundle also credits miniaudio, stb_image and subprocess.h under their public-domain options, and includes the LLVM OpenMP notice.

Sources: Hub requirements and the package's `THIRD-PARTY.txt`, `licenses/` and Python package metadata. The runtime directories carry the component-specific notices for bundled and transitive packages.

### Local models

| Model and release | Job | License |
|---|---|---|
| [Qwen3.5-4B](https://huggingface.co/Qwen/Qwen3.5-4B), Q4_K_M GGUF by lmstudio-community | Conversation and fallback intent classification | Apache-2.0 |
| [Qwen3-ASR-0.6B-hf](https://huggingface.co/Qwen/Qwen3-ASR-0.6B-hf) and [sherpa-onnx int8 conversion](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models), 2026-03-25 | Speech recognition, two packaged variants | Apache-2.0 |
| [SenseVoice Small](https://huggingface.co/FunAudioLLM/SenseVoiceSmall), [ASLP-lab Cantonese fine-tune](https://huggingface.co/ASLP-lab/WSYue-ASR), sherpa-onnx int8 release 2025-09-09 | Fast multilingual recognition | FunASR Model Open Source License 1.1 |
| [Qwen3-TTS-12Hz-1.7B-CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice) | Prepared speech and synthesis | Apache-2.0 |
| [Kokoro-82M v1.1-zh](https://huggingface.co/hexgrad/Kokoro-82M-v1.1-zh), sherpa-onnx conversion | Spoken replies on the processor when graphics-card speech synthesis is off or unavailable | Apache-2.0; see bundled text resources below |
| [sherpa-onnx Zipformer zh-en 3M](https://github.com/k2-fsa/sherpa-onnx/releases/tag/kws-models), 2025-12-20 | Wake-word detection | Apache-2.0 |
| [3D-Speaker CAM++](https://github.com/modelscope/3D-Speaker), sherpa-onnx zh-en 16 kHz Common Advanced conversion | Speaker features | Apache-2.0 |
| [Silero VAD 6.2.3](https://github.com/snakers4/silero-vad), ONNX | Voice activity detection | MIT |

#### Kokoro's text resources

- [eSpeak NG 1.52-dev](https://github.com/csukuangfj/espeak-ng/tree/f6fed6c58b5e0998b8e68c6610125e2d07d595a7), GPL-3.0. The installer includes source and build instructions for the phoneme data it ships.
- [CppJieba dictionary bundle 2024-04-19](https://github.com/csukuangfj/cppjieba/releases/tag/sherpa-onnx-2024-04-19), MIT, for Chinese word segmentation.
- [Icefall AISHELL3 text rules, revision 57345c00](https://huggingface.co/csukuangfj/icefall-tts-aishell3-vits-low-2024-04-06/tree/57345c00), Apache-2.0, for dates, numbers and phone numbers.

Sources: model cards and the Windows release's file manifest and third-party notices. The team's optional radar presence classifier is documented on the [Hub Software](https://ese5180.github.io/f26-t03-smart-space-intelligence/hub.html) page.

### This website

| Typeface | Where it is used | License |
|---|---|---|
| [Instrument Sans](https://github.com/Instrument/instrument-sans) 1.000, The Instrument Sans Project Authors | Body text, headings and chart labels | [SIL Open Font License 1.1](https://ese5180.github.io/f26-t03-smart-space-intelligence/assets/fonts/InstrumentSans-OFL.txt) |
| [Instrument Serif](https://github.com/Instrument/instrument-serif) 1.000, The Instrument Serif Project Authors | Italic accents on the home page: the team name, a quotation and the spoken lines | [SIL Open Font License 1.1](https://ese5180.github.io/f26-t03-smart-space-intelligence/assets/fonts/InstrumentSerif-OFL.txt) |
| [Geist Mono](https://github.com/vercel/geist-font) 1.401, The Geist Project Authors | Code, timers and live readouts | [SIL Open Font License 1.1](https://ese5180.github.io/f26-t03-smart-space-intelligence/assets/fonts/GeistMono-OFL.txt) |

The font files are served with the site from `assets/fonts/`, each with its license text. The version after each name is the one in that font file’s own name table.

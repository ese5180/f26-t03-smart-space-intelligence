# Sensor selection and wiring

[Back to the project](../README.md)

The hotel design uses the main TI radar plus bed, bathroom and entry nodes. The radar connects directly to the room gateway. The other three nodes use XIAO controllers and BLE. Their parts also appear in the [project BOM](bom.md).

## Parts and cost

| Item | Quantity | Unit price USD | Subtotal USD | Purpose and reference |
| --- | ---: | ---: | ---: | --- |
| Interlink FSR 408, 609.6mm version | 2 | $6.99 | $13.98 | Two pressure channels for the bed. [Manufacturer store](https://buyinterlinkelectronics.com/products/fsr-model-408-609-6mm-length) |
| DFRobot SEN0557, LD2410 | 1 | $9.90 | $9.90 | Presence inside the bathroom. [Product](https://www.dfrobot.com/product-2648.html) |
| Adafruit magnetic contact, product 375 | 1 | $3.95 | $3.95 | Door contact and magnet. [Product specifications](https://www.adafruit.com/product/375) |
| XIAO nRF52840, standard or Sense lab board | 3 | $0 project cost | $0 | One Nordic BLE controller per added node. [Board documentation](https://wiki.seeedstudio.com/XIAO_BLE/) |
| **Sensor purchase subtotal** | | | **$27.83** | Controllers come from the lab. Passives and installation supplies are below |

Prices checked October 11, 2026, before shipping and tax. The FSR store shows $6.99 for the listed version. Its connection options may change the price. Choose housed contacts or solder tabs and check the cart rather than soldering directly to the bare film.

| Additional item | Quantity | Specification | Where it goes |
| --- | ---: | --- | --- |
| R-B1 and R-B2 | 2 | 10kΩ, 5% or better, at least 0.125W | Bed divider resistors to ground |
| R-B3 and R-B4 | 2 | 1kΩ, 5% or better, at least 0.125W | Bed ADC series resistors |
| C-B1 and C-B2 | 2 | 100nF ceramic, at least 10V | Bed ADC inputs to ground |
| C-H1 | 1 | 100nF ceramic, at least 10V | Bathroom module supply bypass |
| C-H2 | 1 | 100µF electrolytic, at least 10V | Bathroom 5V input, with correct polarity |
| R-E1 | 1 | 10kΩ, 5% or better, at least 0.125W | Entry GPIO pull-up to 3.3V |
| R-E2 | 1 | 1kΩ, at least 0.125W | Entry input series protection |
| C-E1 | 1 | 100nF ceramic, at least 10V | Entry GPIO to ground |
| USB power supply | 3 ports or 3 adapters | Regulated 5V, at least 1A available per node | Node power, not a measured current requirement |
| USB-C cable | 3 | Match the XIAO connector | One per controller |
| Power and signal connections | 1 set per node | Insulated connections with strain relief | Sensor wiring and common ground within each node |
| Mounts and covers | 3 sets | Bed load spreader, dry bathroom enclosure, entry mounting tape or screws | Mechanical installation |

Look for resistors and capacitors in the lab first. Record the actual part and quantity before counting them as available. The price subtotal excludes these items because stock and purchase choices are not confirmed.

The three sensor controllers are separate from the two XIAO boards controlling the lights and curtain. The course lab can supply these boards. The TI radar uses a short UART to the existing nRF7002 DK, so the design has no additional radar BLE bridge.

## Main radar and gateway

Mount the IWRL6432BOOST and nRF7002 DK together. The radar runs TI firmware and sends processed position or movement data to the gateway over a short UART connection. The gateway runs Zephyr through nRF Connect SDK 3.4.x and combines radar observations with BLE reports from the other sensors.

Both boards receive 5V USB input power. Their GPIO voltage is a separate matter: the USB-powered Nordic board uses 1.8V logic. Keep the BOM's Adafruit 395 TXB0108 module for voltage matching when the radar UART rail differs. Connect its A rail to the gateway VDD and B rail to the radar's verified VIO, with A no higher than B. Cross TX and RX and connect common ground. Keep the lines short and account for any onboard debug UART driver on the same pins.

Confirm the board revision, header routing and TI firmware's data UART before fixing pin numbers or baud rate. The TI guide describes a UART for configuration and processed output, plus expansion connectors. Do not assume that the Nordic and TI headers can plug into each other. USB remains available for power and initial programming. Live PC data goes over Wi-Fi.

References: [TI board guide](https://www.ti.com/lit/pdf/SWRU596), [Nordic board power](https://docs.nordicsemi.com/r/bundle/ug_nrf7002_dk/page/ug/nrf7002_dk/vdd_power_sources.html), [Adafruit TXB0108](https://www.adafruit.com/product/395).

## Common controller and power

Use the XIAO nRF52840 boards provided by the course lab. The standard and Sense versions can serve these GPIO and ADC roles. The Sense microphone and IMU stay unused. [Seeed's pin map](https://wiki.seeedstudio.com/XIAO_BLE/) identifies D0 and D1 as analog-capable pins, D6 as TX and D7 as RX. GPIO signals stay at 3.3V. [Zephyr lists ADC, GPIO and UART support](https://docs.zephyrproject.org/latest/boards/seeed/xiao_ble/doc/index.html) for this board. Match the firmware board target to the lab board and the selected nRF Connect SDK version.

Use regulated 5V USB for the first build. Each node has common ground between its sensor and controller. The bathroom sensor takes its power from the 5V supply, never from the XIAO 3.3V pin. Use a fused or current-limited 5V distribution connection when splitting power. Do not connect independent 5V supplies together or power a board through two sources at once.

Our starting supply budgets are 100mA for the bed node, 250mA for the bathroom node and 100mA for the entry node. These are design allowances, not measured consumption. The selected 1A-per-node supply provides margin. Measure startup and steady current before changing supplies. An ordinary power bank may switch off a small load, so continuous USB power is preferable for a sample room. Battery life is not claimed.

## Bed node

Two long FSR strips give us two pressure channels rather than one small contact point. They provide a qualitative load change, not a guest's weight or a sleep state. Interlink explains mounting sensitivity, drift and the importance of repeatable force distribution in its [FSR integration guide](https://www.pololu.com/file/download/fsr_datasheet.pdf?file_id=0J383). The store's short dimensions field conflicts with the 609.6mm product title. Confirm the ordered drawing rather than using that field for a mount.

For each channel, wire 3.3V through the FSR to a divider junction. Connect 10kΩ from that junction to ground. Connect the junction through 1kΩ to an ADC pin, with 100nF from the ADC pin to ground. Use D0 and D1 for the two channels. Configure the ADC to cover the 0–3.3V signal range. [Adafruit's FSR guide](https://learn.adafruit.com/force-sensitive-resistor-fsr/using-an-fsr) explains the voltage-divider approach.

Start with a flat support and a thin compliant load spreader beneath the mattress contact area. The mounting must transfer a small, repeatable part of the load onto each strip. A guest's entire load must not concentrate on the sensing film. Protect the tail from bending and leave the sensor vent clear.

Save an empty-mattress baseline. Use separate occupied and empty thresholds with a settling interval so small movements do not chatter between states. During occupancy, keep a recent stable pressure reading for each channel. A sustained drop is a candidate Bed Exit event. The gateway pairs it with fresh radar movement out of the bed zone toward the bathroom before lighting the path.

The whole bed can remain Occupied when one guest leaves. Keep the occupancy state and exit event separate. A rise on one strip and fall on the other can be a change of position, so evaluate both channels together and check radar movement. ADC readings show load changes, not a reliable person count. Radar helps locate movement and supports bed-zone presence when coverage allows it. This first rule does not need to identify which guest left.

| Check | What we record |
| --- | --- |
| Empty mattress, then repeated entry and exit | Baseline, saturation, drift and switching delay |
| Sitting at the edge and lying in different positions | Whether either strip still detects useful pressure change |
| Luggage on the bed | False occupancy and whether radar helps resolve it |
| One guest leaving while another stays | Pressure-drop event, outward radar movement and path lighting while Bed Occupied stays true |

A bed that saturates both channels even when empty needs a different mounting or a different sensing method. A tabletop pressure test cannot establish performance in a hotel mattress.

## Bathroom node

SEN0557 provides a 3.3V presence output and accepts 5V power. Its listed average sensor current is 80mA, while the protocol guide calls for a supply capable of more than 200mA. These are different quantities. [DFRobot specifications](https://wiki.dfrobot.com/sen0557/) and [protocol PDF](https://dfimg.dfrobot.com/nobody/wiki/3b1c7de28d8343b114c3ab6057f817e2.pdf).

Connect OUT to XIAO D0. For setup, connect sensor TX to D7 and sensor RX to D6. The documentation lists 57600 baud as default and recommends 256000. Confirm the supplied firmware's setting before configuration. Range gates and sensitivity can restrict the active area. The first runtime interface uses OUT, so it does not depend on parsing target-distance packets.

Place the node inside the bathroom in a dry location away from splash. Tune it with the real door and wall layout. This module's presence signal is not a position tracker. Its enclosure is not certified for a wet area.

Test a still person, a closed door, someone outside the bathroom, the fan and shower. Also run it beside the main TI radar and look for interference. Record false positives and negatives before connecting it to an automatic service. A low output is not enough to label the bathroom Empty after a lost BLE connection.

## Entry node

Adafruit 375 is a reed switch with a separate magnet. The contact closes when the magnet is near it. Start with a closed-door gap no larger than 10mm, then check reliable switching in the actual mount. [Vendor specifications](https://www.adafruit.com/product/375).

Connect one switch lead to ground. Connect the other through 1kΩ to D0. Add 10kΩ from D0 to 3.3V and 100nF from D0 to ground. A closed contact produces a low signal. An open contact produces a high signal. Start with 10ms software debounce and verify it with repeated door movement.

The dry contact needs no separate sensor supply. Its closed-state pull-up current is approximately 0.33mA, excluding the controller. A broken wire can look like an open door. This simple circuit does not provide independent tamper or wire-fault detection.

Door Open is the observation. Entering or leaving requires radar movement through the entry zone as well. Neither a door contact nor anonymous radar identifies a guest or proves that a room is ready for housekeeping.

## Reports and acceptance

BLE reports contain a node ID, sequence number, observed state and health flags. The gateway records receipt time. Synchronized sensor clocks are not required for the first state-based version. It rejects older sequence numbers and marks missing nodes Stale.

Run at least 20 repeats of each normal transition and include the failure cases above. Keep raw counts of correct, missed and false events with the test setup. The goal is to decide whether the selected parts and mounts are suitable, not to infer a reliability percentage from a single successful demonstration.

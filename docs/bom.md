# Hardware BOM

[Back to the project](../README.md)

[Download the Excel BOM](S2I_T03_MVP_BOM.xlsx)

The BOM keeps the current radar, gateway, NeoPixel lights and miniature curtain design. The bed, bathroom and entry sensors extend it. A complete room uses one TI board, one nRF7002 DK and five lab-provided XIAO boards. The PC and display are outside this BOM.

**Priced subtotal: $258.52**, before tax and shipping. This includes the ordered radar. Lab-provided and owned parts add $0. Four supply or passive lines still need a stock check or quote.

## Radar and gateway

| Part | Qty | Unit cost USD | Line cost USD | Source and use |
| --- | ---: | ---: | ---: | --- |
| [mmWave radar board, 1 pc](https://www.ti.com/tool/IWRL6432BOOST) | 1 | $170.50 | $170.50 | Ordered Oct 8. Sends radar data to the gateway over UART. |
| [Local gateway board, 1 pc](https://www.mouser.com/ProductDetail/Nordic-Semiconductor/nRF7002-DK?qs=By6Nw2ByBD0%252BSM8z8aXnyQ%3D%3D) | 1 | $0.00 | $0.00 | Already owned. Gateway for radar data, BLE control and the dashboard. |
| [UART level-shifter module, 1 pc](https://www.adafruit.com/product/395) | 1 | $7.95 | $7.95 | Short UART. Use TXB0108 if VIO differs. A rail to gateway VDD and B rail to verified radar VIO. Common ground. |
| USB power bank | 1 | $0.00 | $0.00 | Radar and gateway power. Check the actual output rating. USB supplies power; live PC data uses Wi-Fi. |

## Actuators

| Part | Qty | Unit cost USD | Line cost USD | Source and use |
| --- | ---: | ---: | ---: | --- |
| [XIAO nRF52840 Sense, LED controller](https://www.seeedstudio.com/Seeed-XIAO-BLE-Sense-nRF52840-p-5253.html) | 1 | $0.00 | $0.00 | Lab-provided. BLE light controller with 3.3V data into a 5V AHCT buffer. |
| [XIAO nRF52840 Sense, curtain controller](https://www.seeedstudio.com/Seeed-XIAO-BLE-Sense-nRF52840-p-5253.html) | 1 | $0.00 | $0.00 | Lab-provided. BLE curtain controller, PWM and two end-switch inputs. |
| [5V NeoPixel RGB strip, 1m section](https://learn.adafruit.com/adafruit-neopixel-uberguide/powering-neopixels) | 3 | $0.00 | $0.00 | Three 1m strips from existing stock. Software maps them to four path sections. Record exact strip model and LED count. |
| [Continuous-rotation servo, 1 pc](https://www.adafruit.com/product/2442) | 1 | $7.50 | $7.50 | Moves the curtain about 10-15cm. |
| [Roller limit switches, 2 pcs](https://www.adafruit.com/product/819) | 2 | $1.95 | $3.90 | Two end stops. COM to GND and NC to a 3.3V input with a pull-up resistor. |
| [5V signal buffers, 2 pcs](https://www.digikey.com/en/products/detail/texas-instruments/SN74AHCT125N/375798) | 2 | $0.95 | $1.90 | One buffer for NeoPixel data and one for FS90R PWM. 5V supply. Check lab stock first. |
| [330-ohm resistor, 1 pc](https://www.digikey.com/en/products/detail/yageo/CFR-25JR-52-330R/18092379) | 1 | $0.11 | $0.11 | 0.25W, 5%. LED data resistor. Check lab stock first. |
| [10k-ohm resistors, 4 pcs](https://www.digikey.com/en/products/detail/yageo/CFR-25JR-52-10K/11998) | 4 | $0.10 | $0.40 | 0.25W, 5%. Two buffer pull-downs and two limit-switch pull-ups. Check lab stock first. |
| [100nF ceramic capacitors, 4 pcs](https://www.digikey.com/en/products/detail/kemet/C315C104K5R5TA/12701330) | 4 | $0.79 | $3.16 | 50V, X7R. Two buffer decoupling caps and two limit-switch filter caps. Check lab stock first. |
| [470uF 10V capacitor, 1 pc](https://www.digikey.com/en/products/detail/panasonic-industry/EEU-FR1A471/9921021) | 1 | $0.71 | $0.71 | Polarized. Connect across the servo supply. Check lab stock first. |
| [1000uF 10V capacitor, 1 pc](https://www.digikey.com/en/products/detail/panasonic-industry/EEU-FR1A102/9921022) | 1 | $1.15 | $1.15 | Polarized. Connect at the LED power input. Check lab stock first. |
| [5V 10A enclosed power supply, 1 pc](https://www.adafruit.com/product/658) | 1 | $29.95 | $29.95 | External LED and servo power. Select load from LED count, brightness test and servo stall margin. Never route load current through MCU pins. |

## Hotel sensing nodes

| Part | Qty | Unit cost USD | Line cost USD | Source and use |
| --- | ---: | ---: | ---: | --- |
| [Bed pressure strip, 609.6mm](https://buyinterlinkelectronics.com/products/fsr-model-408-609-6mm-length) | 2 | $6.99 | $13.98 | Two pressure channels. Mount and calibrate for the mattress. Pressure drop supports a Bed Exit event. |
| [Bathroom presence module](https://www.dfrobot.com/product-2648.html) | 1 | $9.90 | $9.90 | 5V power and 3.3V presence signal. Mount inside the bathroom in a dry location. |
| [Entry magnetic contact](https://www.adafruit.com/product/375) | 1 | $3.95 | $3.95 | Reed contact, 10k pull-up and debounce. |
| [XIAO nRF52840 sensor controller](https://wiki.seeedstudio.com/XIAO_BLE/) | 3 | $0.00 | $0.00 | Course lab supplies one board per bed, bathroom and entry node. Match the firmware target to the board. |
| [10k-ohm resistor](https://www.digikey.com/en/products/detail/yageo/CFR-25JR-52-10K/11998) | 3 | $0.10 | $0.30 | Two bed divider resistors and one entry pull-up. Check lab stock first. |
| [1k-ohm resistor](https://learn.adafruit.com/force-sensitive-resistor-fsr/using-an-fsr) | 3 | Quote needed | Quote needed | Two ADC series resistors and one entry input resistor. Check lab stock first. |
| [100nF ceramic capacitor](https://www.digikey.com/en/products/detail/kemet/C315C104K5R5TA/12701330) | 4 | $0.79 | $3.16 | Two bed ADC filters, bathroom bypass and entry filter. Check lab stock first. |
| [100uF electrolytic capacitor](https://wiki.dfrobot.com/sen0557/) | 1 | Quote needed | Quote needed | Bathroom supply bypass. Check lab stock first. |
| [Regulated USB node power](https://wiki.seeedstudio.com/XIAO_BLE/) | 3 | Quote needed | Quote needed | One port per added node. 1A is supply capacity, not measured node current. Confirm available adapters. |
| [USB-C cable](https://wiki.seeedstudio.com/XIAO_BLE/) | 3 | Quote needed | Quote needed | One cable per added node. Check existing stock. |

The existing BOM supplied the demo-part prices. Hotel sensor prices were checked October 11, 2026. Resistor and capacitor equivalents should meet the stated values and voltage ratings. Check lab stock before buying them. The NeoPixel model and LED count determine the final power load.

Connections and component roles are in [Sensor selection and wiring](sensing-nodes.md). Room rules and data transport are in [Device health and local communication](device-management.md).

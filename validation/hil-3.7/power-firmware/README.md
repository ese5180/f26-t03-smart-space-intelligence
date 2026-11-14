# XIAO light node standby test

The two builds show the same visible behavior on a Seeed Studio XIAO nRF52840
Sense. The red LED on the board and the first eight pixels of an attached
30-pixel WS2812B strip turn on for about one second at power-on and after each
wake. The app clears both indicators, waits for button release, and enters
standby. D3 (P0.29) uses an internal pull-up. A normally open button connected
between D3 and ground pulls the input low when pressed.

The reference build waits in System ON idle for a GPIO interrupt. The System OFF
build uses an active-low GPIO sense wake source and powers down the MCU. Pressing
the button restarts the app and repeats the same visible indication. The two
builds use the same board configuration apart from the System OFF option.

## Build and flash

From a build shell with the course Zephyr workspace and toolchain active, set
`APP` to the absolute path of the directory containing this file.

```sh
west build -b xiao_ble/nrf52840/sense -d build/standby-reference "$APP"
west build -b xiao_ble/nrf52840/sense -d build/standby-system-off "$APP" -- -DEXTRA_CONF_FILE=system-off.conf
```

For each build, power the XIAO over a USB data cable and double-press RESET to
open its UF2 boot drive. Copy that build's `zephyr/zephyr.uf2` to the drive.
The board's red LED turns on briefly when the app starts. The application has
no USB serial console, so use the LED to observe each boot and button wake.

## Measure and demonstrate

During PPK2 captures, connect only its 5.0 V Source Meter output to the XIAO
`5V/VBUS` and `GND`, and the normally open button to `D3` and `GND`. Remove the
XIAO USB connection, strip and logic analyzer. Use the same idle window for
both builds and record the current excursion after pressing the button.

For the separate strip check, reconnect strip DIN through 330 Ω to XIAO D0
(P0.02), power the strip from its independent 5 V supply, and connect the
grounds. Power the XIAO from only one source. Observe the first eight pixels
briefly turn red when the button wakes the board, then return to black.

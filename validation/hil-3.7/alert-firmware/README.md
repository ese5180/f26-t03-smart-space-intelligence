# XIAO NeoPixel HIL firmware

This Zephyr application runs the T03 light node's §3.7 Saleae demonstration on a Seeed Studio
XIAO nRF52840 and a 30-pixel WS2812B strip. The Mac sends commands over USB CDC ACM. The
XIAO LED thread sends each pixel frame through the Zephyr WS2812 I2S driver.

Use an external 5 V supply for the strip and connect the supply, XIAO and Saleae grounds.
Connect XIAO D0 (P0.02) to strip DIN through the existing 330 Ω series resistor. Connect
Saleae CH0 at the strip side of the resistor. Leave D1 and D2 open at the board.

From a Zephyr workspace, build the application and copy the resulting
`build/light-hil/zephyr/zephyr.uf2` to the XIAO UF2 drive after double-tapping RESET.

```sh
west build -b xiao_ble/nrf52840 -d build/light-hil /path/to/validation/hil-3.7/alert-firmware
```

With Logic 2 armed on CH0, run the sender once. It uses `pyserial`. Replace
`/dev/cu.usbmodemXXXX` with the XIAO port from the list.

```sh
python3 tools/send_command.py --list
python3 tools/send_command.py --port /dev/cu.usbmodemXXXX ALERT
```

One `ALERT` command starts six frames. The first, third and fifth frames set pixels 0–7
to RGB (25, 0, 0) and leave pixels 8–29 black. The second, fourth and sixth frames set all
30 pixels black. The XIAO schedules the frames at 500 ms intervals and replies
`ACK ALERT` after frame six. Later commands in the same session wait in the LED queue.
Commands `1`–`4` set one steady region, and `OFF` clears the strip.

For the Saleae pass test, check the pixel data in all six frames and verify that each
of the five consecutive frame start intervals is between 475 and 525 ms. Continue
capturing for at least 500 ms after the last frame to check that the pattern stopped.

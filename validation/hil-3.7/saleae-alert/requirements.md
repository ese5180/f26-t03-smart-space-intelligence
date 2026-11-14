# T03 §3.7 peripheral feature acceptance test

## Requirement prompt

Implement an `ALERT` command in the XIAO nRF52840 NeoPixel firmware. Send a single
`ALERT` line over USB CDC ACM. The XIAO shall drive pixels 0–7 red (R=25, G=B=0)
and leave pixels 8–29 off, then switch all 30 pixels off. Repeat for three red
pulses and leave the strip off. The XIAO shall schedule all six updates itself.
The five successive intervals between the first data edges of the six frames
shall each be 500 ± 25 ms. Preserve the behavior of `1`–`4` and `OFF`.

## Hardware pass test

1. Use the already verified XIAO, 30-pixel WS2812B, external 5 V supply and common
   ground. Probe the strip's DIN after the series resistor with Saleae CH0.
2. Arm a physical Logic 8 digital acquisition. Open the serial session and write
   exactly one `ALERT` line. Require `ACK ALERT` within 5 seconds.
3. Export the raw CH0 transitions and save the .sal capture. Decode the wire
   data as 30 GRB pixels per frame and check all pixels in all six frames.
4. Require exactly six frames with five intervals in [475, 525] ms. Continue
   capture for at least 500 ms after the final all-black frame to detect extra
   frames. Confirm a legacy zone and OFF still respond on the board.

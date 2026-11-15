# T03 §3.7 low-power acceptance test

Implement a battery-free bench test of the idle behavior of the XIAO light node.
Build the same app in two variants with the same XIAO, 5.0 V VBUS input, pinout,
indicator and wake behavior. The reference waits in System ON idle. The optimized
variant enters Nordic System OFF and wakes by GPIO sense on D3 (P0.29, active low).
On each cold boot and each button wake, drive a visible indication for about one
second, clear it, and return to standby. A wake must be visible on the XIAO and in
the PPK2 trace. With the independently powered strip reconnected during a separate
functional check, the wake shall also briefly light the first eight pixels red.

Power the XIAO with PPK2 Source Meter mode alone. Unplug the XIAO USB cable and
disconnect the strip and Saleae probes during the current measurements. Keep the
same board, button, 5.0 V source, cabling, application behavior and elapsed sample
window across variants. Calculate the board-wide mean current for the same
5-second idle window, nominally 3–8 s after measurement begins. Confirm from the
trace that boot activity has ended and the button was released in that window.
Then trigger one wake and check for a current rise followed by a return to idle.
The optimized mean shall be at least 10% lower than the reference, and both
variants shall respond to the button. Keep raw CSVs, measurement summaries and
the exact build configuration for both variants.

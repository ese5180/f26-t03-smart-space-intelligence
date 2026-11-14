# PPK2 capture and comparison

Use Python with `ppk2-api==0.9.2`. Connect PPK2 through **USB DATA/POWER** and
close any other app using its serial port. The 5.0 V source must be the XIAO's
only supply. Use `VOUT → 5V/VBUS` and `GND → GND`, with a normally open button
between `D3` and `GND`. During current capture disconnect the XIAO USB cable,
LED strip and Saleae. Keep these conditions fixed across both firmware builds.

Use a fresh CSV path for each run. Keep the button released until the press
prompt, then tap once and observe whether the board LED turns on and off. The
macOS `--speak` flag adds a spoken prompt. The capture commands the PPK2 output
off before writing the raw CSV to disk.

```sh
python3 tools/measure.py capture --speak baseline.csv
python3 tools/measure.py inspect baseline.csv
python3 tools/measure.py capture --speak optimized.csv
python3 tools/measure.py compare baseline.csv optimized.csv
```

Both traces use the same 3–8 s idle window. Sample timestamps are derived from
the nominal 100 kS/s rate. The script checks total sample count against measured
capture duration. A current rise of at least 250 µA or 15% above idle, whichever
is larger, must persist for three 100 ms bins. Five later bins must return
within 30 µA or 20% of idle, whichever is larger. Confirm that the measured
rise coincides with the operator's button press and LED indication, and record
that observation next to both traces. The comparison checks for at least 10%
lower mean idle current in the optimized run.

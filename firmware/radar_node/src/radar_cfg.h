/*
 * TI CLI configuration sent to the radar when the gateway subscribes.
 *
 * Starts from the frozen 03-Tools/radar-data-kit/configs/baseline-sdk553-v1.cfg.
 * The UART rate is 500000 = 40 MHz / 16 / 5 on the radar and an exact UARTE
 * register value on the XIAO (1.25 Mbaud is above the nRF52840 UARTE limit;
 * 921600 and 1000000 do not divide the radar clock).
 *
 * Elevation is on, so the Hub can tell standing, sitting and the floor apart.
 * An N point elevation FFT reports height in steps of about range * 2 / N, so
 * sigProcChainCfg asks for 16 16 where the baseline has 32 2. The accelerator
 * keeps Doppler * azimuth * elevation * 4 bytes in two 16 KB banks, and more
 * than that starts with every command answered Done and no frames. So frameCfg
 * has half the bursts at twice the period, which keeps the velocity resolution
 * and halves the top speed, and trackingCfg and the minor motion chirps follow.
 * trackingCfg allows 6 tracks: with 3, three people and one false track left
 * someone out, and 6 tracks with a summary each still fill one BLE frame.
 * stateParam holds a still person for about 30 s, and the boxes reach below
 * the radar so that someone low in the room is not dropped.
 *
 * With CONFIG_S2I_RADAR_FINE the chirp is TI's HighBw slope of 75 MHz/us over
 * the same 128 samples: range bins of about 10 cm, out to about 5.3 m (TI's
 * profiles reach about 80% of the last of 64 bins, here 6.66 m). TI's own
 * HighBw profile drops RX1 to save memory, and RX1 is the only antenna in the
 * second row, so it would lose height altogether; this keeps all six. The
 * sweep starts 0.5 GHz lower, which leaves the middle of the sampled part at
 * 61.08 GHz as before, so trackingCfg's velocities hold. Range stops at 6 m.
 *
 * sensorStop is sent separately before this list; sensorStart comes last.
 */

#ifndef RADAR_CFG_H_
#define RADAR_CFG_H_

#include <zephyr/toolchain.h>
#include <zephyr/sys/util.h>

#define RADAR_BOOT_BAUD   115200
#define RADAR_STREAM_BAUD 500000

/* Kconfig S2I_RADAR_NEAR says why */
#if defined(CONFIG_S2I_RADAR_NEAR)
#define RADAR_CHIRP_COMN   "chirpComnCfg 15 0 0 128 4 28 0"
#define RADAR_CHIRP_TIMING "chirpTimingCfg 6 32 0 120 59.35"
#define RADAR_RANGE_SEL    "rangeSelCfg 0.1 4.0"
#elif defined(CONFIG_S2I_RADAR_FINE)
#define RADAR_CHIRP_COMN   "chirpComnCfg 15 0 0 128 4 28 0"
#define RADAR_CHIRP_TIMING "chirpTimingCfg 6 32 0 75 60.0"
#define RADAR_RANGE_SEL    "rangeSelCfg 0.1 6.0"
#else
#define RADAR_CHIRP_COMN   "chirpComnCfg 15 0 0 128 4 28 0"
#define RADAR_CHIRP_TIMING "chirpTimingCfg 6 32 0 40 60.5"
#define RADAR_RANGE_SEL    "rangeSelCfg 0.1 10.0"
#endif

/* Kconfig S2I_RADAR_TALL says why */
#ifdef CONFIG_S2I_RADAR_TALL
#define RADAR_SIG_PROC     "sigProcChainCfg 8 32 3 2 8 4 1 0.3"
#define RADAR_GUI_MONITOR  "guiMonitor 2 0 0 0 0 1 0 0 1 0 0"
#else
#define RADAR_SIG_PROC     "sigProcChainCfg 16 16 3 2 8 4 1 0.3"
#define RADAR_GUI_MONITOR  "guiMonitor 2 3 0 0 0 1 0 0 1 1 1"
#endif

/* Kconfig S2I_RADAR_LITE says why */
#ifdef CONFIG_S2I_RADAR_LITE
#define RADAR_MICRO_DOPPLER "microDopplerCfg 0 0 0.5 0 1 1 12.5 87.5 1"
#define RADAR_CLASSIFIER    "classifierCfg 0 3 4"
#else
#define RADAR_MICRO_DOPPLER "microDopplerCfg 1 0 0.5 0 1 1 12.5 87.5 1"
#define RADAR_CLASSIFIER    "classifierCfg 1 3 4"
#endif

/*
 * The bursts must hold their chirps, two to a burst, all of them added up, and the frame its 32 bursts: built otherwise
 * the radar sent no frames and the node stalled, reset and configured it again every 3 s for good (review C6-12,
 * B-134). A chirp takes about 31 us; what was seen to work and not gives the bound here: four added up in bursts
 * 400 us apart gave frames (max.conf, 11/3), two in bursts 200 us apart none. The frame needs as long again as its
 * bursts for the radar's processing and sending, and 66 ms is the shortest tried (fast15.conf).
 */
#define RADAR_CHIRP_US      45
#define RADAR_BURST_EDGE_US 40
BUILD_ASSERT(2 * MAX(1, CONFIG_S2I_RADAR_CHIRPS_ACCUM) * RADAR_CHIRP_US + RADAR_BURST_EDGE_US <= CONFIG_S2I_RADAR_BURST_US,
	     "the bursts are too close for their chirps (S2I_RADAR_CHIRPS_ACCUM, S2I_RADAR_BURST_US)");
BUILD_ASSERT(CONFIG_S2I_RADAR_FRAME_MS * 1000 >= 2 * 32 * CONFIG_S2I_RADAR_BURST_US && CONFIG_S2I_RADAR_FRAME_MS >= 50,
	     "the frame period is too short for its bursts (S2I_RADAR_FRAME_MS, S2I_RADAR_BURST_US)");

static const char *const radar_cfg_lines[] = {
	"channelCfg 7 3 0",
	RADAR_CHIRP_COMN,
	RADAR_CHIRP_TIMING,
	"frameCfg 2 " STRINGIFY(CONFIG_S2I_RADAR_CHIRPS_ACCUM) " " STRINGIFY(CONFIG_S2I_RADAR_BURST_US) " 32 " STRINGIFY(CONFIG_S2I_RADAR_FRAME_MS) " 0",
	"antGeometryCfg 0 0 1 1 0 2 0 1 1 2 0 3 2.418 2.418",
	RADAR_GUI_MONITOR,
	RADAR_SIG_PROC,
	"cfarCfg 2 8 4 3 0 " STRINGIFY(CONFIG_S2I_RADAR_CFAR_DB) ".0 0 0.5 0 1 1 1",
	/* Elevation: 40 degrees up, 55 down. The 4th number limits the downward side (TI SDK 5.5.3, cfarprochwa.c). At
	 * -40 the floor within about 1.6 m of the point under a level radar at 1.59 m was out of view, a person lying
	 * there too, so a fall right under it gave no question (B-037). At -55 that edge is about 0.9 m. */
	"aoaFovCfg -70 70 -40 55",
	RADAR_RANGE_SEL,
	"clutterRemoval 1",
	"compRangeBiasAndRxChanPhase 0.00 1.00 0.00 -1.00 0.00 1.00 0.00 -1.00 0.00 1.00 0.00 "
	"-1.00 0.00",
	"adcDataSource 0 adcData_1_000.bin",
	"adcLogging 0",
	"lowPowerCfg 0",
	"factoryCalibCfg 1 0 40 0 0x1ff000",
	"boundaryBox -3.5 3.5 0 9 -0.5 3",
	"sensorPosition 0 0 " CONFIG_S2I_RADAR_HEIGHT_M " 0 0",
	"staticBoundaryBox -3 3 0.5 7.5 -0.5 3",
	"gatingParam 3 2 2 2 4",
	"stateParam " CONFIG_S2I_RADAR_STATE_PARAM,
	"allocationParam 6 10 0.1 " STRINGIFY(CONFIG_S2I_RADAR_ALLOC_POINTS) " 0.5 20",
	"maxAcceleration 0.4 0.4 0.1",
	"trackingCfg 1 2 100 6 " CONFIG_S2I_RADAR_TRACKING_SPEEDS " " STRINGIFY(CONFIG_S2I_RADAR_FRAME_MS),
	"presenceBoundaryBox -3 3 0.5 7.5 -0.5 3",
	RADAR_MICRO_DOPPLER,
	RADAR_CLASSIFIER,
};

#define RADAR_CFG_BAUD_LINE "baudRate 500000"
#define RADAR_CFG_START_LINE "sensorStart 0 0 0 0"

#endif /* RADAR_CFG_H_ */

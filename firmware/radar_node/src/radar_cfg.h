/*
 * TI CLI configuration sent to the radar when the gateway subscribes.
 *
 * Copy of the frozen 03-Tools/radar-data-kit/configs/baseline-sdk553-v1.cfg
 * with only the UART rate changed: 500000 = 40 MHz / 16 / 5 on the radar and
 * an exact UARTE register value on the XIAO (1.25 Mbaud is above the nRF52840
 * UARTE limit; 921600 and 1000000 do not divide the radar clock).
 * sensorStop is sent separately before this list; sensorStart comes last.
 */

#ifndef RADAR_CFG_H_
#define RADAR_CFG_H_

#define RADAR_BOOT_BAUD   115200
#define RADAR_STREAM_BAUD 500000

static const char *const radar_cfg_lines[] = {
	"channelCfg 7 3 0",
	"chirpComnCfg 15 0 0 128 4 28 0",
	"chirpTimingCfg 6 32 0 40 60.5",
	"frameCfg 2 0 200 64 100 0",
	"antGeometryCfg 0 0 1 1 0 2 0 1 1 2 0 3 2.418 2.418",
	"guiMonitor 2 3 0 0 0 1 0 0 1 1 1",
	"sigProcChainCfg 32 2 3 2 8 8 1 0.3",
	"cfarCfg 2 8 4 3 0 12.0 0 0.5 0 1 1 1",
	"aoaFovCfg -70 70 -40 40",
	"rangeSelCfg 0.1 10.0",
	"clutterRemoval 1",
	"compRangeBiasAndRxChanPhase 0.00 1.00 0.00 -1.00 0.00 1.00 0.00 -1.00 0.00 1.00 0.00 "
	"-1.00 0.00",
	"adcDataSource 0 adcData_1_000.bin",
	"adcLogging 0",
	"lowPowerCfg 0",
	"factoryCalibCfg 1 0 40 0 0x1ff000",
	"boundaryBox -3.5 3.5 0 9 -0.5 3",
	"sensorPosition 0 0 0.85 0 0",
	"staticBoundaryBox -3 3 0.5 7.5 0 3",
	"gatingParam 3 2 2 2 4",
	"stateParam 3 3 12 40 5 150",
	"allocationParam 6 10 0.1 4 0.5 20",
	"maxAcceleration 0.4 0.4 0.1",
	"trackingCfg 1 2 100 3 61.4 191.8 100",
	"presenceBoundaryBox -3 3 0.5 7.5 0 3",
	"microDopplerCfg 1 0 0.5 0 1 1 12.5 87.5 1",
	"classifierCfg 1 3 4",
};

#define RADAR_CFG_BAUD_LINE "baudRate 500000"
#define RADAR_CFG_START_LINE "sensorStart 0 0 0 0"

#endif /* RADAR_CFG_H_ */

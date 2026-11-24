/*
 * What the audio node does when it fails. On 11/21 a build stopped after a fatal error with its USB port attached and
 * no longer answering, and the next stopped answering on USB and Bluetooth alike: both times only a hand on its reset
 * button brought it back. Now a fatal error is kept, the node restarts, and a second one before the node has run
 * FAULT_GOOD_S without one sends it into its UF2 bootloader instead: USB and a drive, so the computer can load a
 * working build with no button. What failed goes up in the status (audio_link.h), for the Hub to show.
 */

#ifndef AUDIO_FAULT_H_
#define AUDIO_FAULT_H_

#include <stdbool.h>
#include <stdint.h>

#define FAULT_DFU_AFTER 2     /* fatal errors in a row: the next restart is into the bootloader */
#define FAULT_GOOD_S    600   /* run this long without one, and the count starts again */

struct fault_info {
	uint32_t reset_cause; /* hwinfo RESET_* flags of this start */
	uint8_t count;        /* fatal errors in a row before this start */
	uint8_t reason;       /* K_ERR_* of the last: 0 a CPU exception, 2 a stack overflow, 3 an assertion, 4 an oops */
	uint32_t pc;          /* where it failed, and where that was called from: look them up in zephyr.map */
	uint32_t lr;
	char thread[8];
};

/* Called first thing in main: what the last start ended with, if it ended with a fatal error. */
void fault_boot(void);

/* What fault_boot found, for the status. */
const struct fault_info *fault_last(void);

/* The node has run FAULT_GOOD_S without a fatal error. */
void fault_good(void);

/* Whether a computer has set the USB port up since it was plugged in (usb_device.c). Without one, a second fatal error
 * restarts the node rather than sending it into its bootloader: on a charger it stayed there, with no question and no
 * siren, until it was unplugged (review C4-09, B-070). */
bool usb_host_attached(void);

#endif /* AUDIO_FAULT_H_ */

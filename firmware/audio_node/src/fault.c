/*
 * SPDX-License-Identifier: Apache-2.0
 *
 * The node's fatal errors, see fault.h. The count is kept in GPREGRET2, which a reset leaves alone, the bootloader
 * does not use and power-on clears; the details in RAM a reset leaves alone (which the bootloader might not).
 */

#include "fault.h"

#include <string.h>

#include <hal/nrf_power.h>
#include <zephyr/arch/cpu.h>
#include <zephyr/drivers/hwinfo.h>
#include <zephyr/fatal.h>
#include <zephyr/kernel.h>
#include <zephyr/logging/log.h>
#include <zephyr/sys/reboot.h>

LOG_MODULE_REGISTER(fault, LOG_LEVEL_INF);

#define FAULT_MAGIC        0x53324946u
#define COUNT_REG          1      /* GPREGRET2 */
#define BOOT_REG           0      /* GPREGRET: what the UF2 bootloader reads */
#define UF2_BOOTLOADER_MAGIC 0x57U /* as usb_device.c */

struct fault_record {
	uint32_t magic;
	uint32_t reason;
	uint32_t pc;
	uint32_t lr;
	char thread[8];
};

static __noinit struct fault_record kept;
static struct fault_info last;

void k_sys_fatal_error_handler(unsigned int reason, const struct arch_esf *esf)
{
	const char *name = k_thread_name_get(k_current_get());
	uint32_t count = nrf_power_gpregret_get(NRF_POWER, COUNT_REG);

	kept.reason = reason;
	kept.pc = esf != NULL ? esf->basic.pc : 0;
	kept.lr = esf != NULL ? esf->basic.lr : 0;
	memset(kept.thread, 0, sizeof(kept.thread));
	if (name != NULL) {
		strncpy(kept.thread, name, sizeof(kept.thread));
	}
	kept.magic = FAULT_MAGIC;
	count = count < 0xFF ? count + 1 : count;
	nrf_power_gpregret_set(NRF_POWER, COUNT_REG, count);
	if (count >= FAULT_DFU_AFTER && usb_host_attached()) {
		nrf_power_gpregret_set(NRF_POWER, BOOT_REG, UF2_BOOTLOADER_MAGIC);
	}
	/* No log flush: the log goes out over USB, which needs interrupts, and waiting on it here is how a build hung */
	sys_reboot(SYS_REBOOT_COLD);
	CODE_UNREACHABLE;
}

void fault_boot(void)
{
	uint32_t cause = 0;

	if (nrf_power_gpregret_get(NRF_POWER, BOOT_REG) == UF2_BOOTLOADER_MAGIC) {
		nrf_power_gpregret_set(NRF_POWER, BOOT_REG, 0);   /* the bootloader started this build: not again */
	}
	(void)hwinfo_get_reset_cause(&cause);
	(void)hwinfo_clear_reset_cause();
	last.reset_cause = cause;
	last.count = (uint8_t)nrf_power_gpregret_get(NRF_POWER, COUNT_REG);
	if (last.count >= FAULT_DFU_AFTER) {
		/* Back from the bootloader, a build loaded or not: it gets another chance */
		nrf_power_gpregret_set(NRF_POWER, COUNT_REG, 0);
	}
	if (last.count > 0 && kept.magic == FAULT_MAGIC) {
		last.reason = (uint8_t)kept.reason;
		last.pc = kept.pc;
		last.lr = kept.lr;
		memcpy(last.thread, kept.thread, sizeof(last.thread));
		LOG_ERR("started again after fatal error %u (%u in a row) at pc 0x%08x lr 0x%08x", last.reason, last.count,
			last.pc, last.lr);
	}
	kept.magic = 0;
	LOG_INF("reset cause 0x%08x", cause);
}

const struct fault_info *fault_last(void)
{
	return &last;
}

void fault_good(void)
{
	nrf_power_gpregret_set(NRF_POWER, COUNT_REG, 0);
}

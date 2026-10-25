#pragma once

#include <stdbool.h>
#include <stdint.h>

/* Gateway-owned bookkeeping; independent of the BLE wire format. */
struct s2i_rx_stream {
	uint32_t boot_id, epoch, packets, gaps, duplicates, old_packets, malformed;
	uint16_t last_seq, mtu;
	uint8_t source, link;
	bool boot_known, seq_known;
};

static inline void s2i_rx_link(struct s2i_rx_stream *s, uint8_t link, uint16_t mtu)
{
	if (link == 1 && s->link != 1) {
		s->epoch++;
		s->boot_known = false;
		s->seq_known = false;
		s->source = 255;
	}
	if (link == 0) {
		s->seq_known = false;
	}
	s->link = link;
	s->mtu = mtu;
}

static inline void s2i_rx_boot(struct s2i_rx_stream *s, uint32_t boot, uint8_t source)
{
	if (!s->boot_known || s->boot_id != boot || s->source != source) {
		s->seq_known = false;
	}
	s->boot_id = boot;
	s->boot_known = true;
	s->source = source;
}

/* Reject duplicate/late packets, never individual targets. Modulo-16-bit sequence. */
static inline bool s2i_rx_sequence(struct s2i_rx_stream *s, uint8_t source, uint16_t seq)
{
	s->packets++;
	if (!s->seq_known || s->source != source) {
		s->source = source;
		s->seq_known = true;
		s->last_seq = seq;
		return true;
	}
	uint16_t delta = (uint16_t)(seq - s->last_seq);
	if (delta == 0) {
		s->duplicates++;
		return false;
	}
	if (delta >= 0x8000) {
		s->old_packets++;
		return false;
	}
	s->gaps += delta - 1;
	s->last_seq = seq;
	return true;
}

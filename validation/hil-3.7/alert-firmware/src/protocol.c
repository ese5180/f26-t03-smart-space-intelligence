#include "protocol.h"
#include <string.h>

bool np_parse_command(const char *bytes, size_t length, enum np_command *command)
{
	enum np_command parsed;
	if (length == 1 && bytes[0] >= '1' && bytes[0] <= '4') {
		parsed = (enum np_command)(bytes[0] - '0');
	} else if (length == 3 && memcmp(bytes, "OFF", 3) == 0) {
		parsed = NP_OFF;
	} else if (length == 5 && memcmp(bytes, "ALERT", 5) == 0) {
		parsed = NP_ALERT;
	} else {
		return false;
	}
	*command = parsed;
	return true;
}

bool np_render(enum np_command command, struct np_pixel pixels[NP_LED_COUNT])
{
	static const size_t first[] = {0, 0, 8, 16, 23};
	static const size_t end[] = {0, 8, 16, 23, 30};
	static const struct np_pixel colors[] = {
		{0, 0, 0}, {NP_CHANNEL_LEVEL, 0, 0}, {0, NP_CHANNEL_LEVEL, 0},
		{0, 0, NP_CHANNEL_LEVEL}, {NP_CHANNEL_LEVEL, NP_CHANNEL_LEVEL, 0}
	};
	if (command < NP_OFF || command > NP_ZONE_4) {
		return false;
	}
	memset(pixels, 0, NP_LED_COUNT * sizeof(*pixels));
	for (size_t i = first[command]; i < end[command]; ++i) {
		pixels[i] = colors[command];
	}
	return true;
}

const char *np_command_name(enum np_command command)
{
	static const char *const names[] = {"OFF", "1", "2", "3", "4", "ALERT"};
	return command >= NP_OFF && command <= NP_ALERT ? names[command] : "?";
}

void np_line_reset(struct np_line_reader *reader)
{
	memset(reader, 0, sizeof(*reader));
}

enum np_line_event np_line_feed(struct np_line_reader *reader, unsigned char byte,
			      enum np_command *command)
{
	if (byte == '\n' && reader->previous_cr) {
		reader->previous_cr = false;
		return NP_LINE_NONE;
	}
	reader->previous_cr = false;
	if (byte == '\r' || byte == '\n') {
		enum np_line_event event = NP_LINE_NONE;
		if (reader->overflow) {
			event = NP_LINE_TOO_LONG;
		} else if (reader->length != 0) {
			event = np_parse_command(reader->bytes, reader->length, command)
				? NP_LINE_COMMAND : NP_LINE_INVALID;
		}
		reader->length = 0;
		reader->overflow = false;
		reader->previous_cr = byte == '\r';
		return event;
	}
	if (!reader->overflow) {
		if (reader->length < sizeof(reader->bytes)) {
			reader->bytes[reader->length++] = (char)byte;
		} else {
			reader->overflow = true;
		}
	}
	return NP_LINE_NONE;
}

#ifndef NEOPIXEL_PROTOCOL_H
#define NEOPIXEL_PROTOCOL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define NP_LED_COUNT 30U
#define NP_CHANNEL_LEVEL 25U
#define NP_MAX_LINE_LENGTH 8U

enum np_command { NP_OFF = 0, NP_ZONE_1, NP_ZONE_2, NP_ZONE_3, NP_ZONE_4, NP_ALERT };
struct np_pixel { uint8_t r, g, b; };
enum np_line_event { NP_LINE_NONE, NP_LINE_COMMAND, NP_LINE_INVALID, NP_LINE_TOO_LONG };
struct np_line_reader {
	char bytes[NP_MAX_LINE_LENGTH];
	size_t length;
	bool overflow;
	bool previous_cr;
};

bool np_parse_command(const char *bytes, size_t length, enum np_command *command);
bool np_render(enum np_command command, struct np_pixel pixels[NP_LED_COUNT]);
const char *np_command_name(enum np_command command);
void np_line_reset(struct np_line_reader *reader);
enum np_line_event np_line_feed(struct np_line_reader *reader, unsigned char byte,
			      enum np_command *command);

#endif

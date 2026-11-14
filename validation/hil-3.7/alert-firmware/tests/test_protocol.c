#include "protocol.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(condition) do { \
	if (!(condition)) { \
		fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #condition); \
		exit(EXIT_FAILURE); \
	} \
} while (0)

static void test_commands(void)
{
	const char *const valid[] = {"OFF", "1", "2", "3", "4", "ALERT"};
	const char *const invalid[] = {
		"", "0", "5", "off", "ON", "1 ", " 1", "12", "OFFF", "1\n", "alert", "ALERT ",
	};
	enum np_command command;
	for (size_t i = 0; i < sizeof(valid) / sizeof(valid[0]); ++i) {
		command = NP_OFF;
		CHECK(np_parse_command(valid[i], strlen(valid[i]), &command));
		CHECK(command == (enum np_command)i);
		CHECK(strcmp(np_command_name(command), valid[i]) == 0);
	}
	for (size_t i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
		command = NP_ZONE_3;
		CHECK(!np_parse_command(invalid[i], strlen(invalid[i]), &command));
		CHECK(command == NP_ZONE_3);
	}
	const char embedded_nul[] = {'1', '\0', '2'};
	CHECK(!np_parse_command(embedded_nul, sizeof(embedded_nul), &command));
}

static void test_frames(void)
{
	const size_t first[] = {0, 0, 8, 16, 23};
	const size_t end[] = {0, 8, 16, 23, 30};
	const struct np_pixel colors[] = {{0,0,0}, {25,0,0}, {0,25,0}, {0,0,25}, {25,25,0}};
	struct np_pixel pixels[NP_LED_COUNT];
	memset(pixels, 0xA5, sizeof(pixels));
	for (int cmd = 4; cmd >= 0; --cmd) {
		CHECK(np_render((enum np_command)cmd, pixels));
		for (size_t i = 0; i < NP_LED_COUNT; ++i) {
			struct np_pixel expected = {0, 0, 0};
			if (i >= first[cmd] && i < end[cmd]) { expected = colors[cmd]; }
			CHECK(pixels[i].r == expected.r);
			CHECK(pixels[i].g == expected.g);
			CHECK(pixels[i].b == expected.b);
		}
	}
	CHECK(np_render(NP_ZONE_2, pixels));
	struct np_pixel saved[NP_LED_COUNT];
	memcpy(saved, pixels, sizeof(saved));
	CHECK(!np_render(NP_ALERT, pixels));
	CHECK(memcmp(saved, pixels, sizeof(saved)) == 0);
	CHECK(!np_render((enum np_command)-1, pixels));
	CHECK(memcmp(saved, pixels, sizeof(saved)) == 0);
}

static enum np_line_event feed(struct np_line_reader *reader, const char *bytes,
			       size_t size, enum np_command *command)
{
	enum np_line_event event = NP_LINE_NONE;
	for (size_t i = 0; i < size; ++i) {
		event = np_line_feed(reader, (unsigned char)bytes[i], command);
		if (i + 1 < size) { CHECK(event == NP_LINE_NONE); }
	}
	return event;
}

static void test_lines(void)
{
	struct np_line_reader reader;
	enum np_command command = NP_OFF;
	np_line_reset(&reader);
	CHECK(feed(&reader, "1\r", 2, &command) == NP_LINE_COMMAND);
	CHECK(command == NP_ZONE_1);
	CHECK(feed(&reader, "\n", 1, &command) == NP_LINE_NONE);
	CHECK(feed(&reader, "2\n", 2, &command) == NP_LINE_COMMAND);
	CHECK(command == NP_ZONE_2);
	CHECK(feed(&reader, "OFF\r", 4, &command) == NP_LINE_COMMAND);
	CHECK(command == NP_OFF);
	CHECK(feed(&reader, "\r", 1, &command) == NP_LINE_NONE);
	CHECK(feed(&reader, "\n", 1, &command) == NP_LINE_NONE);
	CHECK(feed(&reader, "bad\n", 4, &command) == NP_LINE_INVALID);
	CHECK(command == NP_OFF);
	/* Exactly eight content bytes: invalid command, not overflow. */
	CHECK(feed(&reader, "12345678\n", 9, &command) == NP_LINE_INVALID);
	/* Once overflow occurs, a trailing valid suffix must not execute. */
	CHECK(feed(&reader, "123456789OFF\r", 13, &command) == NP_LINE_TOO_LONG);
	CHECK(command == NP_OFF);
	CHECK(feed(&reader, "\n", 1, &command) == NP_LINE_NONE);
	CHECK(feed(&reader, "4\n", 2, &command) == NP_LINE_COMMAND);
	CHECK(command == NP_ZONE_4);
	CHECK(feed(&reader, "ALERT\r", 6, &command) == NP_LINE_COMMAND);
	CHECK(command == NP_ALERT);
	CHECK(feed(&reader, "\n", 1, &command) == NP_LINE_NONE);
	const char nul_line[] = {'1', '\0', '\n'};
	CHECK(feed(&reader, nul_line, sizeof(nul_line), &command) == NP_LINE_INVALID);
	CHECK(command == NP_ALERT);
	/* A partial pre-disconnection command must not survive reader reset. */
	CHECK(feed(&reader, "OF", 2, &command) == NP_LINE_NONE);
	np_line_reset(&reader);
	CHECK(feed(&reader, "F\n", 2, &command) == NP_LINE_INVALID);
}

int main(void)
{
	test_commands();
	test_frames();
	test_lines();
	puts("PASS: commands, all 30 pixel boundaries, OFF, invalid-state preservation, CR/LF/CRLF, overflow recovery, connection reset");
	return EXIT_SUCCESS;
}

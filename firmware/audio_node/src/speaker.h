/*
 * The speaker: a MAX98357A on I2S0, fed either speech the Hub streams down or
 * a sound made here (so the alarm still sounds with the Hub gone).
 */

#ifndef AUDIO_SPEAKER_H_
#define AUDIO_SPEAKER_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define SPEAKER_RATE_HZ 16000U

enum speaker_sound {
	SOUND_CHIME = 0, /* rising C5 E5 G5 C6, before a question */
	SOUND_ALARM = 1, /* two-tone siren, 3.2 s */
	SOUND_TEST = 2,  /* 1 kHz for 1 s */
	SOUND_HEARD = 3, /* two short high notes: an answer was understood */
	SOUND_COUNT
};

#define SPEAKER_FOREVER 255

enum speaker_state {
	SPEAKER_IDLE = 0,
	SPEAKER_STREAM = 1, /* playing what the Hub sends */
	SPEAKER_SOUND = 2,  /* playing a sound of its own */
};

struct speaker_stats {
	uint8_t state;         /* enum speaker_state */
	uint8_t sound;         /* the sound, while SPEAKER_SOUND */
	uint8_t volume;        /* 0..100 */
	bool ok;               /* I2S configured */
	uint16_t buffered_ms;  /* streamed speech waiting to play */
	uint32_t underruns;    /* blocks the stream did not fill in time */
	uint32_t overruns;     /* samples dropped: the Hub sent faster than real time */
	uint32_t played;       /* sounds and streams finished */
};

int speaker_init(void);

/* Appends streamed speech (16 kHz mono). It starts once a little is buffered. Safe from the USB callback. */
void speaker_stream(const int16_t *samples, size_t count);

/* The stream has no more to come: play out what is buffered, then stop. */
void speaker_stream_end(void);

/* Plays a sound of its own, `repeat` more times after the first (SPEAKER_FOREVER until stopped), replacing anything playing. */
void speaker_sound(enum speaker_sound sound, uint8_t repeat);

void speaker_stop(void);

void speaker_volume(uint8_t volume);

/* True while sound is coming out, and for a short echo tail after. */
bool speaker_sounding(void);

void speaker_stats(struct speaker_stats *stats);

#define SPEAKER_HUNG_MS 3000

/* Whether the speaker's thread is going, for the watchdog (main.c): its loop came round within SPEAKER_HUNG_MS. */
bool speaker_alive(void);

/* Called from the speaker thread whenever playback starts or stops. */
typedef void (*speaker_change_cb)(void);
void speaker_on_change(speaker_change_cb cb);

#endif /* AUDIO_SPEAKER_H_ */

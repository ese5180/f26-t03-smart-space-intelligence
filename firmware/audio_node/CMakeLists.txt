cmake_minimum_required(VERSION 3.20.0)
find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(s2i_audio_node)

target_include_directories(app PRIVATE src ../common)
target_sources(app PRIVATE
	src/main.c
	src/usb_device.c
	src/audio_link.c
	src/speaker.c
	src/adpcm.c
	src/ble_audio.c
	src/fault.c
)

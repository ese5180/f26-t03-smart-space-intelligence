cmake_minimum_required(VERSION 3.20.0)
find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(s2i_light_node)

target_include_directories(app PRIVATE src ../common)
target_sources(app PRIVATE
	src/main.c
	src/ble_svc.c
	src/light_strip.c
	src/light_effects.c
)

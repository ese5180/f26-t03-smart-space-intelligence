cmake_minimum_required(VERSION 3.20.0)
find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(s2i_radar_node)

target_include_directories(app PRIVATE src ../common)
target_sources(app PRIVATE
	src/main.c
	src/ti_frame.c
	src/radar_ctrl.c
	src/rx_gaps.c
	src/ble_svc.c
)

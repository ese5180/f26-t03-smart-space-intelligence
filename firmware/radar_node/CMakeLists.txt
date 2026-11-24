cmake_minimum_required(VERSION 3.20.0)
find_package(Zephyr REQUIRED HINTS $ENV{ZEPHYR_BASE})
project(s2i_radar_node)

# The frame's timing settings checked against each other here (review C6-12, B-134): the tracker's top speed and
# speed step follow the burst spacing, and its counts of frames keep the same times whatever the frame period. Built
# wrong, the node ran with a tracker on the wrong scale. The bursts and the frame period are checked in radar_cfg.h.
string(REPLACE " " ";" s2i_speeds "${CONFIG_S2I_RADAR_TRACKING_SPEEDS}")
list(LENGTH s2i_speeds s2i_n)
if(NOT s2i_n EQUAL 2)
  message(FATAL_ERROR "S2I_RADAR_TRACKING_SPEEDS must be two numbers, top speed and speed step: ${CONFIG_S2I_RADAR_TRACKING_SPEEDS}")
endif()
foreach(s2i_i 0 1)
  list(GET s2i_speeds ${s2i_i} s2i_value)
  if(NOT s2i_value MATCHES "^[0-9]+\\.[0-9]$")
    message(FATAL_ERROR "S2I_RADAR_TRACKING_SPEEDS takes numbers with one decimal: ${s2i_value}")
  endif()
  string(REPLACE "." "" s2i_tenths "${s2i_value}")
  # at 400 us apart, 30.7 (0.1 m/s) and 191.8 mm/s, and twice that at 200
  if(s2i_i EQUAL 0)
    math(EXPR s2i_want "122800 / ${CONFIG_S2I_RADAR_BURST_US}")
  else()
    math(EXPR s2i_want "767200 / ${CONFIG_S2I_RADAR_BURST_US}")
  endif()
  math(EXPR s2i_off "${s2i_tenths} - ${s2i_want}")
  if(s2i_off GREATER 3 OR s2i_off LESS -3)
    message(FATAL_ERROR "S2I_RADAR_TRACKING_SPEEDS does not go with bursts ${CONFIG_S2I_RADAR_BURST_US} us apart: "
                        "${CONFIG_S2I_RADAR_TRACKING_SPEEDS}")
  endif()
endforeach()
string(REPLACE " " ";" s2i_state "${CONFIG_S2I_RADAR_STATE_PARAM}")
list(LENGTH s2i_state s2i_n)
if(NOT s2i_n EQUAL 6)
  message(FATAL_ERROR "S2I_RADAR_STATE_PARAM must be six counts of frames: ${CONFIG_S2I_RADAR_STATE_PARAM}")
endif()
# after the hits and misses, these times in ms: a moving track dropped, a still one, an outgoing one, the longest a
# still one lives; each within a tenth whatever the frame period
foreach(s2i_pair "2;1200" "3;30000" "4;500" "5;300000")
  list(GET s2i_pair 0 s2i_at)
  list(GET s2i_pair 1 s2i_ms)
  list(GET s2i_state ${s2i_at} s2i_frames)
  math(EXPR s2i_got "${s2i_frames} * ${CONFIG_S2I_RADAR_FRAME_MS}")
  math(EXPR s2i_low "${s2i_ms} * 9 / 10")
  math(EXPR s2i_high "${s2i_ms} * 11 / 10")
  if(s2i_got LESS s2i_low OR s2i_got GREATER s2i_high)
    message(FATAL_ERROR "S2I_RADAR_STATE_PARAM (${CONFIG_S2I_RADAR_STATE_PARAM}) at ${CONFIG_S2I_RADAR_FRAME_MS} ms "
                        "frames is ${s2i_got} ms where ${s2i_ms} is kept")
  endif()
endforeach()

target_include_directories(app PRIVATE src ../common)
target_sources(app PRIVATE
	src/main.c
	src/ti_frame.c
	src/radar_ctrl.c
	src/rx_gaps.c
	src/ble_svc.c
)

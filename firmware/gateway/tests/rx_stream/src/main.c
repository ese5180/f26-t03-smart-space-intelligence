#include <zephyr/ztest.h>
#include "rx_stream.h"

ZTEST(rx_stream, test_wrap_and_gap)
{
	struct s2i_rx_stream s = {0};
	zassert_true(s2i_rx_sequence(&s, 0, 65534));
	zassert_true(s2i_rx_sequence(&s, 0, 65535));
	zassert_true(s2i_rx_sequence(&s, 0, 0));
	zassert_true(s2i_rx_sequence(&s, 0, 3));
	zassert_equal(s.gaps, 2);
	zassert_equal(s.packets, 4);
}
ZTEST(rx_stream, test_duplicate_and_late_do_not_regress)
{
	struct s2i_rx_stream s = {0};
	zassert_true(s2i_rx_sequence(&s, 0, 10));
	zassert_false(s2i_rx_sequence(&s, 0, 10));
	zassert_false(s2i_rx_sequence(&s, 0, 9));
	zassert_true(s2i_rx_sequence(&s, 0, 11));
	zassert_equal(s.duplicates, 1);
	zassert_equal(s.old_packets, 1);
	zassert_equal(s.gaps, 0);
}
ZTEST(rx_stream, test_reconnect_is_new_baseline)
{
	struct s2i_rx_stream s = {0};
	s2i_rx_link(&s, 1, 23); s2i_rx_link(&s, 2, 247);
	s2i_rx_boot(&s, 100, 0);
	zassert_true(s2i_rx_sequence(&s, 0, 500));
	s2i_rx_link(&s, 0, 0); s2i_rx_link(&s, 1, 23);
	s2i_rx_boot(&s, 100, 0);
	zassert_true(s2i_rx_sequence(&s, 0, 800));
	zassert_equal(s.gaps, 0);
	zassert_equal(s.epoch, 2);
}
ZTEST(rx_stream, test_boot_and_source_changes)
{
	struct s2i_rx_stream s = {0};
	s2i_rx_boot(&s, 100, 0);
	zassert_true(s2i_rx_sequence(&s, 0, 500));
	s2i_rx_boot(&s, 100, 0);
	zassert_true(s2i_rx_sequence(&s, 0, 501));
	s2i_rx_boot(&s, 101, 0);
	zassert_true(s2i_rx_sequence(&s, 0, 0));
	zassert_true(s2i_rx_sequence(&s, 1, 40000));
	zassert_equal(s.gaps, 0);
}
ZTEST(rx_stream, test_half_range_and_empty_initialization)
{
	struct s2i_rx_stream s = {0};
	zassert_true(s2i_rx_sequence(&s, 2, 0));
	zassert_false(s2i_rx_sequence(&s, 2, 32768));
	zassert_true(s2i_rx_sequence(&s, 2, 1));
	zassert_equal(s.old_packets, 1);
	zassert_equal(s.last_seq, 1);
}
ZTEST_SUITE(rx_stream, NULL, NULL, NULL, NULL, NULL);

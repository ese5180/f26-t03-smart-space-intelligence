"""The practice shell answers in the gateway's exact words, captured from the real one on 2026-10-31."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub.gateway_wifi import GatewayWifi, Network, PracticeShell, WifiError, add_command, parse, quoted

HOME = Network("Home-Base", "WPA2-PSK", "12345678", 5, 44, "MFP_DISABLED")
REAL_LINE = '\r\n\x1b[1;32muart:~$ \x1b[m\r\n  network ssid: "Home-Base", ssid_len: 9, type: WPA2-PSK, password: "12345678", password_len: 8, band: 5GHz, channel: 44, MFP_DISABLED\r\n\x1b[1;32muart:~$ \x1b[m'


def wifi(*networks):
    shell = PracticeShell(networks)
    return GatewayWifi(lambda: shell), shell


class Parsing(unittest.TestCase):
    def test_reads_a_real_line(self):
        self.assertEqual(parse(REAL_LINE), [HOME])

    def test_a_network_with_no_password(self):
        networks = parse('  network ssid: "Cafe", ssid_len: 4, type: OPEN, MFP_OPTIONAL\r\n')
        self.assertEqual((networks[0].kind, networks[0].password), ("OPEN", ""))

    def test_quotes_inside_a_name_or_password_survive(self):
        line = PracticeShell._line(Network("My \"Net\"", "WPA2-PSK", 'pa"ss, word'))
        self.assertEqual(parse(line)[0].password, 'pa"ss, word')

    def test_a_garbled_line_is_refused_rather_than_dropped(self):
        with self.assertRaises(WifiError):
            parse('  network ssid: "Home-Base", ssid_len: 12, type: WPA2-PSK, password: "x", password_len: 1, MFP_OPTIONAL\r\n')

    def test_the_command_puts_the_type_before_the_protection(self):
        command = add_command(HOME)
        self.assertLess(command.index("-k"), command.index("-w"))
        self.assertIn("-b 5 -c 44 -w 0", command)

    def test_quoting(self):
        self.assertEqual(quoted('a"b\\c'), '"a\\"b\\\\c"')


class Choosing(unittest.TestCase):
    def test_lists_without_any_password(self):
        hub, _ = wifi(HOME)
        self.assertEqual(hub.list(), [{"ssid": "Home-Base", "open": False, "first": True}])
        self.assertNotIn("12345678", str(hub.list()))

    def test_not_plugged_in(self):
        self.assertIsNone(GatewayWifi(lambda: None).list())

    def test_a_new_network_goes_first_because_only_the_first_is_tried(self):
        hub, shell = wifi(HOME)
        shown = hub.add("Phone", "hotspot-pass")
        self.assertEqual([n["ssid"] for n in shown], ["Phone", "Home-Base"])
        self.assertTrue(shown[0]["first"])
        self.assertEqual(shell.networks[1], HOME)
        self.assertEqual(shell.commands[-2], "wifi disconnect")

    def test_a_moved_network_keeps_everything_it_had(self):
        hub, shell = wifi(Network("Phone", "WPA2-PSK", "hotspot-pass"), HOME)
        hub.use("Home-Base")
        self.assertEqual(shell.networks[0], HOME)
        self.assertEqual(shell.networks[1].password, "hotspot-pass")

    def test_using_the_first_network_rewrites_nothing(self):
        hub, shell = wifi(HOME)
        hub.use("Home-Base")
        self.assertFalse([c for c in shell.commands if "cred add" in c or "cred delete" in c])

    def test_adding_a_known_name_replaces_its_password(self):
        hub, shell = wifi(HOME, Network("Phone", "WPA2-PSK", "old-password"))
        hub.add("Phone", "new-password")
        self.assertEqual((shell.networks[0].ssid, shell.networks[0].password), ("Phone", "new-password"))
        self.assertEqual(len(shell.networks), 2)

    def test_a_full_gateway_says_so_and_loses_nothing(self):
        hub, shell = wifi(HOME, Network("Phone", "WPA2-PSK", "hotspot-pass"))
        with self.assertRaises(WifiError):
            hub.add("Third", "third-pass")
        self.assertEqual(len(shell.networks), 2)

    def test_the_last_network_cannot_be_forgotten(self):
        hub, shell = wifi(HOME)
        with self.assertRaises(WifiError):
            hub.forget("Home-Base")
        self.assertEqual(shell.networks, [HOME])

    def test_forgetting_leaves_the_other(self):
        hub, shell = wifi(HOME, Network("Phone", "WPA2-PSK", "hotspot-pass"))
        hub.forget("Phone")
        self.assertEqual(shell.networks, [HOME])

    def test_refuses_what_the_shell_would_mangle(self):
        hub, shell = wifi(HOME)
        for ssid, password in (("咖啡", "12345678"), ("Phone", "short"), ("", "12345678"), ("x" * 33, "12345678"), ("Tab\tName", "12345678")):
            with self.assertRaises(WifiError):
                hub.add(ssid, password)
        self.assertEqual(shell.networks, [HOME])

    def test_nothing_is_deleted_if_a_network_could_not_be_put_back(self):
        hub, shell = wifi(HOME, Network("Corp", "WPA2-PSK", "12345678"))
        shell.networks[1].kind = "EAP-TLS"
        with self.assertRaises(WifiError):
            hub.use("Corp")
        self.assertEqual(len(shell.networks), 2)
        self.assertFalse([c for c in shell.commands if "delete" in c])

    def test_the_password_stays_out_of_a_traceback(self):
        self.assertNotIn("12345678", repr(HOME))

    def test_silence_is_not_an_empty_list(self):
        class Silent(PracticeShell):
            def run(self, command):
                return "" if command == "wifi cred list" else PracticeShell.run(self, command)

        shell = Silent([HOME])
        with self.assertRaises(WifiError):
            GatewayWifi(lambda: shell).add("Phone", "hotspot-pass")
        self.assertEqual(shell.networks, [HOME])

    def test_a_network_it_never_read_is_never_deleted(self):
        class Forgets(PracticeShell):
            def run(self, command):
                answer = PracticeShell.run(self, command)
                return "uart:~$" if command == "wifi cred list" and self.commands.count(command) == 1 else answer

        shell = Forgets([HOME])
        with self.assertRaises(WifiError):
            GatewayWifi(lambda: shell).add("Phone", "hotspot-pass")
        self.assertIn(HOME, shell.networks)
        self.assertFalse([c for c in shell.commands if "delete" in c and "Home-Base" in c])

    def test_forgetting_a_name_it_does_not_hold_sends_nothing(self):
        hub, shell = wifi(HOME, Network("Phone", "WPA2-PSK", "hotspot-pass"))
        for name in ("Nobody", "x\r\nkernel reboot", "咖啡"):
            with self.assertRaises(WifiError):
                hub.forget(name)
        self.assertFalse([c for c in shell.commands if "delete" in c])

    def test_a_write_that_does_not_stick_is_tried_again_then_reported(self):
        class Forgetful(PracticeShell):
            def run(self, command):
                return PracticeShell.run(self, command) if "add" not in command else "uart:~$"

        shell = Forgetful([HOME, Network("Phone", "WPA2-PSK", "hotspot-pass")])
        with self.assertRaises(WifiError):
            GatewayWifi(lambda: shell).use("Phone")


if __name__ == "__main__":
    unittest.main()

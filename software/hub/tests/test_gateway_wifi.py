"""The practice shell answers in the gateway's exact words, captured from the real one on 2026-10-31."""
import inspect
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from s2i_hub import gateway_wifi
from s2i_hub.gateway_wifi import GatewayWifi, Network, PracticeShell, WifiError, add_command, joined, parse, parse_nearby, parse_scan, quoted

HOME = Network("Home-Base", "WPA2-PSK", "12345678", 5, 44, "MFP_DISABLED")
REAL_LINE = '\r\n\x1b[1;32muart:~$ \x1b[m\r\n  network ssid: "Home-Base", ssid_len: 9, type: WPA2-PSK, password: "12345678", password_len: 8, band: 5GHz, channel: 44, MFP_DISABLED\r\n\x1b[1;32muart:~$ \x1b[m'
REAL_SCAN = '''Scan requested
Num  | SSID                             (len) | Chan (Band)   | RSSI | Security             | BSSID             | MFP
1    | Alpha                            5     | 36   (5GHz  ) | -38  | WPA3-SAE-AUTO        | 02:00:00:00:00:01 | Required
2    | Home-Base                        9     | 44   (5GHz  ) | -53  | WPA2-PSK             | 02:00:00:00:00:02 | Disable
3    | Corporate Guest                  15    | 44   (5GHz  ) | -54  | WPA2 Enterprise      | 02:00:00:00:00:03 | Disable
4    |                                  0     | 100  (5GHz  ) | -69  | WPA2-PSK             | 02:00:00:00:00:04 | Disable
10   | Open Cafe Guests                 16    | 100  (5GHz  ) | -70  | OPEN                 | 02:00:00:00:00:10 | Disable
12   | Alpha                            5     | 8    (2.4GHz) | -72  | WPA3-SAE-AUTO        | 02:00:00:00:00:12 | Required
26   |                                  17    | 44   (5GHz  ) | -83  | WPA2-PSK             | 02:00:00:00:00:26 | Optional
Scan request done
'''


def wifi(*networks):
    shell = PracticeShell(networks)
    return GatewayWifi(lambda: shell), shell


class Port:
    vid = gateway_wifi.SEGGER_VID
    device = "COM9"
    serial_number = "001050764645"


class OtherPort(Port):
    device = "COM6"
    serial_number = "001050785123"


class Board:
    """A gateway's J-Link port: its prompt to anything typed, and its device serial when asked for diagnostics."""

    def __init__(self, port, serial):
        self.port, self.serial, self.typed, self.out, self.heard = port, serial, b"", b"uart:~$ ", b""
        self.close = mock.Mock()

    def reset_input_buffer(self):
        pass

    def write(self, data):
        self.heard += data
        self.typed += data
        if self.typed.endswith(b"\r\n"):
            said = f"Device={self.serial}\r\n" if b"s2i diagnostics" in self.typed else ""
            self.out += said.encode() + b"uart:~$ "
            self.typed = b""

    def read(self, size):
        out, self.out = self.out, b""
        return out


class ComputerNetworkTests(unittest.TestCase):
    @staticmethod
    def answer(text):
        return lambda *args, **kwargs: SimpleNamespace(stdout=text.encode("utf-8"))

    def test_it_reads_the_network_and_not_the_access_point(self):
        text = "  BSSID                  : 26:1a:22:0f:70:e3\r\n  SSID                   : Home-Base\r\n"
        self.assertEqual(gateway_wifi.computer_network(self.answer(text)), "Home-Base")

    def test_a_computer_on_no_wifi_is_on_none(self):
        self.assertIsNone(gateway_wifi.computer_network(self.answer("There is 1 interface on the system:\r\n  State : disconnected\r\n")))

    def test_a_computer_that_cannot_say_is_on_none(self):
        def broken(*args, **kwargs):
            raise OSError("no netsh")
        self.assertIsNone(gateway_wifi.computer_network(broken))


class Finding(unittest.TestCase):
    def link(self, *answers):
        replies = iter(answers)
        link = mock.Mock()
        link.read.side_effect = lambda size: next(replies, b"")
        return link

    def found(self, link):
        with mock.patch("serial.tools.list_ports.comports", return_value=[Port()]), mock.patch("serial.Serial", return_value=link):
            return gateway_wifi.usb_shell()

    def test_two_gateways_on_usb_are_not_guessed_between(self):
        link = self.link(b"uart:~$ ")
        two = mock.patch("serial.tools.list_ports.comports", return_value=[Port(), OtherPort()])
        with two, mock.patch("serial.Serial", return_value=link) as opened:
            with self.assertRaises(WifiError) as said:
                gateway_wifi.usb_shell()
            self.assertIn("Two gateways", str(said.exception))
            self.assertFalse(opened.called, "neither port is opened")
            self.assertIsInstance(gateway_wifi.usb_shell("COM6"), gateway_wifi.Shell, "a port named is still opened")

    def told_which(self):
        if "expect" not in inspect.signature(gateway_wifi.usb_shell).parameters:
            self.fail("usb_shell cannot be told which gateway is wanted")

    def test_two_gateways_on_usb_the_one_expected_is_used(self):
        """The user, 11/26: a customer with many gateways cannot unplug all but one. Each J-Link is asked which
        gateway it is, and only the one chosen is used."""
        self.told_which()
        links = {"COM9": Board("COM9", "F4CE36001658"), "COM6": Board("COM6", "F4CE360016BC")}
        two = mock.patch("serial.tools.list_ports.comports", return_value=[Port(), OtherPort()])
        with two, mock.patch("serial.Serial", side_effect=lambda name, *a, **k: links[name]):
            shell = gateway_wifi.usb_shell(expect="F4CE36001658")
        self.assertIs(shell.link, links["COM9"])
        self.assertFalse(links["COM9"].close.called)
        with two, mock.patch("serial.Serial", side_effect=lambda name, *a, **k: links[name]):
            shell = gateway_wifi.usb_shell(expect="F4CE360016BC")
        self.assertIs(shell.link, links["COM6"])
        self.assertTrue(links["COM9"].close.called, "the other gateway's port is let go")

    def test_one_gateway_on_usb_is_used_only_if_it_is_the_one_expected(self):
        """Review of P3BV: the gateway chosen unplugged and another plugged in, a crash test went to that other one."""
        self.told_which()
        other = Board("COM6", "F4CE360016BC")
        with mock.patch("serial.tools.list_ports.comports", return_value=[OtherPort()]), \
                mock.patch("serial.Serial", side_effect=lambda name, *a, **k: other), \
                mock.patch.object(gateway_wifi, "CRASH_BACK_S", .2), mock.patch.object(gateway_wifi, "CRASH_TRY_S", .05):
            with self.assertRaises(WifiError) as said:
                GatewayWifi().crash(expect="F4CE36001658")
        self.assertIn("not the one chosen", str(said.exception))
        self.assertNotIn(b"mflt", other.heard)
        self.assertTrue(other.close.called)
        mine = Board("COM9", "F4CE36001658")
        with mock.patch("serial.tools.list_ports.comports", return_value=[Port()]), \
                mock.patch("serial.Serial", side_effect=lambda name, *a, **k: mine):
            self.assertIs(gateway_wifi.usb_shell(expect="F4CE36001658").link, mine)

    def test_a_change_goes_to_the_board_shown_or_nowhere(self):
        """Review of P3BW: a room with no board known, the panel showed A; with only B plugged in, Forget went to B."""
        if "jlink" not in inspect.signature(gateway_wifi.usb_shell).parameters:
            self.fail("usb_shell cannot be told which J-Link")
        other = Board("COM6", "F4CE360016BC")
        with mock.patch("serial.tools.list_ports.comports", return_value=[OtherPort()]), \
                mock.patch("serial.Serial", side_effect=lambda name, *a, **k: other):
            with self.assertRaises(WifiError) as said:
                GatewayWifi().forget("Home", jlink="001050764645")
        self.assertIn("not plugged in", str(said.exception))
        self.assertNotIn(b"wifi cred", other.heard)
        mine = Board("COM9", "F4CE36001658")
        with mock.patch("serial.tools.list_ports.comports", return_value=[Port(), OtherPort()]), \
                mock.patch("serial.Serial", side_effect=lambda name, *a, **k: {"COM9": mine, "COM6": other}[name]):
            self.assertIs(gateway_wifi.usb_shell(jlink="001050764645").link, mine)

    def test_what_one_board_heard_is_never_used_to_write_another(self):
        """Review of P3BY: B heard "Shared" as open; A, given "Shared" with a password, did not listen again and
        stored it open, from B's scan."""
        class Heard(PracticeShell):
            def __init__(self, serial, kind):
                super().__init__([])
                self.serial, self.kind = serial, kind

            def run(self, command, answer_s=None, until=None):
                if command == "s2i diagnostics":
                    return f"Device={self.serial} type=s2i-gateway version=0.3.22\r\nuart:~$ "
                if command == "wifi scan":
                    return ("Scan requested\r\n" + self.scan_row(1, "Shared", 36, "5GHz", -40, self.kind)
                            + gateway_wifi.SCAN_DONE + "\r\n")
                return super().run(command, answer_s, until)
        boards = {"A": Heard("AAAA0001", "WPA2-PSK"), "B": Heard("BBBB0002", "OPEN")}
        plugged = ["B"]
        wifi = GatewayWifi(lambda: boards[plugged[0]])
        self.assertEqual([n["ssid"] for n in wifi.scan()], ["Shared"])
        plugged[0] = "A"
        wifi.add("Shared", "a-password")
        stored = [n for n in boards["A"].networks if n.ssid == "Shared"]
        self.assertEqual([n.kind for n in stored], ["WPA2-PSK"])

    def test_a_port_that_says_nothing_is_told_from_one_held(self):
        no_answer = getattr(gateway_wifi, "NoAnswer", None)
        self.assertIsNotNone(no_answer, "a board that says nothing is told from a port another program holds")
        quiet = mock.Mock()
        quiet.read.return_value = b""
        with mock.patch.object(gateway_wifi, "PROBE_S", .01), mock.patch.object(gateway_wifi, "BUSY_PROBE_S", .01), \
                mock.patch("serial.tools.list_ports.comports", return_value=[Port()]), \
                mock.patch("serial.Serial", return_value=quiet):
            with self.assertRaises(no_answer):
                gateway_wifi.usb_shell()

    def test_two_gateways_on_usb_neither_expected_changes_nothing(self):
        self.told_which()
        links = {"COM9": Board("COM9", "F4CE36001658"), "COM6": Board("COM6", "F4CE360016BC")}
        two = mock.patch("serial.tools.list_ports.comports", return_value=[Port(), OtherPort()])
        with two, mock.patch("serial.Serial", side_effect=lambda name, *a, **k: links[name]):
            with self.assertRaises(WifiError) as said:
                gateway_wifi.usb_shell(expect="F4CE36007777")
        self.assertIn("None of the gateways", str(said.exception))
        self.assertTrue(all(link.close.called for link in links.values()))

    def test_nothing_plugged_in(self):
        with mock.patch("serial.tools.list_ports.comports", return_value=[]):
            self.assertIsNone(gateway_wifi.usb_shell())

    def test_a_gateway_that_answers(self):
        self.assertIsInstance(self.found(self.link(b"uart:~$ ")), gateway_wifi.Shell)

    def test_a_silent_gateway_is_not_called_unplugged(self):
        with mock.patch.object(gateway_wifi, "PROBE_S", .01), mock.patch.object(gateway_wifi, "BUSY_PROBE_S", .01):
            with self.assertRaises(WifiError) as said:
                self.found(self.link())
        self.assertIn("plugged in", str(said.exception))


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


class Joined(unittest.TestCase):
    REAL = 'Status: successful\r\n==================\r\nState: COMPLETED\r\nInterface Mode: STATION\r\nSSID: Home-Base\r\nBSSID: 02:00:00:00:00:02\r\nBand: 5GHz\r\n'

    def test_reads_the_network_it_is_on(self):
        self.assertEqual(joined(self.REAL), "Home-Base")

    def test_a_name_with_a_space_survives(self):
        self.assertEqual(joined("State: COMPLETED\r\nSSID: Open Cafe Guests\r\n"), "Open Cafe Guests")

    def test_still_looking_is_not_joined(self):
        self.assertIsNone(joined("Status: successful\r\n==================\r\nState: SCANNING\r\n"))

    def test_the_list_marks_it(self):
        class Elsewhere(PracticeShell):
            def run(self, command, answer_s=None, until=None):
                return "State: COMPLETED\r\nSSID: Phone\r\nuart:~$ " if command == "wifi status" else PracticeShell.run(self, command)

        shell = Elsewhere([HOME, Network("Phone", "WPA2-PSK", "hotspot-pass")])
        self.assertEqual([n["connected"] for n in GatewayWifi(lambda: shell).list()], [False, True])


class Hearing(unittest.TestCase):
    def test_reads_a_real_scan(self):
        heard = parse_scan(REAL_SCAN)
        self.assertEqual([n["ssid"] for n in heard], ["Alpha", "Home-Base", "Corporate Guest", "Open Cafe Guests"])
        self.assertEqual(heard[0], {"ssid": "Alpha", "kind": "WPA3-SAE-AUTO", "protection": "Required", "signal": -38, "bands": ["5", "2.4"]})

    def test_a_name_with_a_number_in_it_stays_whole(self):
        self.assertEqual(parse_scan(PracticeShell.scan_row(1, "Net 5", 6, "2.4GHz", -40, "OPEN"))[0]["ssid"], "Net 5")

    def test_the_strongest_row_of_a_name_wins_whatever_the_order(self):
        rows = PracticeShell.scan_row(1, "Same", 6, "2.4GHz", -80, "OPEN") + PracticeShell.scan_row(2, "Same", 44, "5GHz", -50, "WPA2-PSK")
        self.assertEqual(parse_scan(rows)[0]["kind"], "WPA2-PSK")

    def test_reads_what_bluetooth_heard(self):
        found = parse_nearby('LINK radar AA:BB:CC:DD:EE:01\r\nHEARD AA:BB:CC:DD:EE:02 -71 \r\nHEARD AA:BB:CC:DD:EE:03 -80 S2I-Light\r\nNearby done\r\n')
        self.assertEqual(found["links"], [{"role": "radar", "address": "AA:BB:CC:DD:EE:01"}])
        self.assertEqual([d["name"] for d in found["heard"]], ["S2I-Light", ""])

    def test_a_scan_it_could_not_finish_is_an_error_not_an_empty_room(self):
        class Busy(PracticeShell):
            def run(self, command, answer_s=None, until=None):
                return "Scan request failed\r\nuart:~$ "

        with self.assertRaises(WifiError):
            GatewayWifi(lambda: Busy()).scan()

    def test_a_help_line_folded_by_the_shell_still_shows_the_command(self):
        class Real(PracticeShell):
            def run(self, command, answer_s=None, until=None):
                if command == "s2i_ble":
                    return ('\r\n\x1b[1;31ms2i_ble: wrong parameter count\r\n\x1b[ms2i_ble - status|test|live|live_radar|targets_off|'
                            'targets_on|reconnect|stop|near\r\n\x1b[10Cby\r\n\x1b[1;32muart:~$ \x1b[m')
                return PracticeShell.run(self, command)

        self.assertTrue(GatewayWifi(lambda: Real()).bluetooth()["supported"])

    def test_older_gateway_software_cannot_list_bluetooth(self):
        class Older(PracticeShell):
            def run(self, command, answer_s=None, until=None):
                return "s2i_ble - status|test|live|stop\r\nuart:~$ "

        self.assertEqual(GatewayWifi(lambda: Older()).bluetooth(), {"supported": False, "links": [], "heard": []})

    def test_shows_what_cannot_be_joined_and_why(self):
        hub, _ = wifi(HOME)
        shown = {n["ssid"]: n for n in hub.scan()}
        self.assertIsNone(shown["Home Wi-Fi"]["blocked"])
        self.assertIn("sign-in", shown["Office"]["blocked"])
        self.assertTrue(shown["Cafe Guest"]["open"])

    def test_nothing_is_heard_without_the_cable(self):
        self.assertIsNone(GatewayWifi(lambda: None).scan())
        self.assertIsNone(GatewayWifi(lambda: None).bluetooth())


class Choosing(unittest.TestCase):
    def test_lists_without_any_password(self):
        hub, _ = wifi(HOME)
        self.assertEqual(hub.list(), [{"ssid": "Home-Base", "open": False, "first": True, "connected": True}])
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

    def test_nothing_is_written_to_a_board_that_is_not_the_one_chosen(self):
        """B-064: a Wi-Fi change went to whichever board was on the USB cable."""
        class SaysWhich(PracticeShell):
            def run(self, command, answer_s=None, until=None):
                if command == "s2i diagnostics":
                    return "Device=GW-B type=s2i-gateway version=0.3.21\r\nuart:~$ "
                return super().run(command, answer_s, until)
        shell = SaysWhich([HOME])
        hub = GatewayWifi(lambda: shell)
        for change in (lambda: hub.add("Phone", "hotspot-pass", "GW-A"), lambda: hub.use("Home-Base", "GW-A"),
                       lambda: hub.forget("Home-Base", "GW-A")):
            with self.assertRaisesRegex(WifiError, "not the one chosen"):
                change()
        self.assertFalse([c for c in shell.commands if "cred add" in c or "cred delete" in c or "disconnect" in c])
        self.assertEqual([n["ssid"] for n in hub.add("Phone", "hotspot-pass", "GW-B")], ["Phone", "Home-Base"])
        quiet, _ = wifi(HOME)   # a board that does not say which it is, with one expected
        with self.assertRaisesRegex(WifiError, "does not say which gateway"):
            quiet.add("Phone", "hotspot-pass", "GW-A")

    def test_adding_a_known_name_replaces_its_password(self):
        hub, shell = wifi(HOME, Network("Phone", "WPA2-PSK", "old-password"))
        hub.add("Phone", "new-password")
        self.assertEqual((shell.networks[0].ssid, shell.networks[0].password), ("Phone", "new-password"))
        self.assertEqual(len(shell.networks), 2)

    def test_a_full_gateway_says_so_and_loses_nothing(self):
        held = [HOME] + [Network(f"Net-{i}", "WPA2-PSK", f"pass-{i}") for i in range(1, gateway_wifi.MAX_NETWORKS)]
        hub, shell = wifi(*held)
        with self.assertRaises(WifiError):
            hub.add("One-Too-Many", "too-many-pass")
        self.assertEqual(len(shell.networks), gateway_wifi.MAX_NETWORKS)

    def test_a_third_network_fits_from_0_3_0(self):
        """11/2: moving to a new flat, the gateway already held home and the hotspot and turned the third away."""
        hub, shell = wifi(HOME, Network("Phone", "WPA2-PSK", "hotspot-pass"))
        hub.add("Third", "third-pass")
        self.assertEqual(len(shell.networks), 3)

    def test_the_last_network_cannot_be_forgotten(self):
        hub, shell = wifi(HOME)
        with self.assertRaises(WifiError):
            hub.forget("Home-Base")
        self.assertEqual(shell.networks, [HOME])

    def test_forgetting_leaves_the_other(self):
        hub, shell = wifi(HOME, Network("Phone", "WPA2-PSK", "hotspot-pass"))
        hub.forget("Phone")
        self.assertEqual(shell.networks, [HOME])

    def test_a_network_it_heard_is_stored_the_way_it_asks_to_be_joined(self):
        hub, shell = wifi(HOME)
        hub.scan()
        hub.add("Phone hotspot", "hotspot-pass")
        self.assertEqual((shell.networks[0].kind, shell.networks[0].protection), ("WPA3-SAE-AUTO", "MFP_REQUIRED"))
        self.assertEqual(shell.networks[1], HOME)

    def test_a_typed_name_is_looked_up_first(self):
        hub, shell = wifi(HOME)
        hub.add("Phone hotspot", "hotspot-pass")
        self.assertEqual(shell.networks[0].kind, "WPA3-SAE-AUTO")

    def test_a_typed_name_it_cannot_hear_goes_in_as_wpa2(self):
        hub, shell = wifi(HOME)
        hub.add("Not here", "12345678")
        self.assertEqual(shell.networks[0].kind, "WPA2-PSK")

    def test_a_failed_look_does_not_stop_a_typed_name(self):
        class Deaf(PracticeShell):
            def run(self, command, answer_s=None, until=None):
                return "Scan request failed\r\nuart:~$ " if command == "wifi scan" else PracticeShell.run(self, command)

        shell = Deaf([HOME])
        GatewayWifi(lambda: shell).add("Phone", "hotspot-pass")
        self.assertEqual(shell.networks[0].ssid, "Phone")

    def test_a_heard_open_network_needs_no_password(self):
        hub, shell = wifi(HOME)
        hub.scan()
        hub.add("Cafe Guest", "")
        self.assertEqual(shell.networks[0].kind, "OPEN")

    def test_a_heard_secured_network_asks_for_its_password(self):
        hub, shell = wifi(HOME)
        hub.scan()
        with self.assertRaises(WifiError):
            hub.add("Home Wi-Fi", "")
        self.assertEqual(shell.networks, [HOME])

    def test_a_company_network_is_refused_in_words(self):
        hub, shell = wifi(HOME)
        hub.scan()
        with self.assertRaises(WifiError):
            hub.add("Office", "12345678")
        self.assertEqual(shell.networks, [HOME])

    def test_a_password_the_shell_never_shows_is_not_lost_by_moving(self):
        hotspot = Network("Phone", "WPA3-SAE-AUTO", "hotspot-pass", protection="MFP_REQUIRED")
        hub, shell = wifi(hotspot, HOME)
        with self.assertRaises(WifiError) as refused:
            hub.use("Home-Base")
        self.assertIn("Forget", str(refused.exception))
        self.assertEqual(shell.networks, [hotspot, HOME])
        self.assertFalse([c for c in shell.commands if "delete" in c])

    def test_such_a_network_can_still_be_forgotten_to_go_home(self):
        hub, shell = wifi(Network("Phone", "WPA3-SAE-AUTO", "hotspot-pass", protection="MFP_REQUIRED"), HOME)
        hub.forget("Phone")
        hub.use("Home-Base")
        self.assertEqual(shell.networks, [HOME])

    def test_adding_it_in_front_is_not_reported_as_a_failure(self):
        hub, shell = wifi(HOME)
        hub.scan()
        self.assertTrue(hub.add("Phone hotspot", "hotspot-pass")[0]["first"])
        self.assertEqual(shell.commands.count("wifi disconnect"), 1)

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
            def run(self, command, answer_s=None, until=None):
                return "" if command == "wifi cred list" else PracticeShell.run(self, command)

        shell = Silent([HOME])
        with self.assertRaises(WifiError):
            GatewayWifi(lambda: shell).add("Phone", "hotspot-pass")
        self.assertEqual(shell.networks, [HOME])

    def test_a_network_it_never_read_is_never_deleted(self):
        class Forgets(PracticeShell):
            def run(self, command, answer_s=None, until=None):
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
            def run(self, command, answer_s=None, until=None):
                return PracticeShell.run(self, command) if "add" not in command else "uart:~$"

        shell = Forgetful([HOME, Network("Phone", "WPA2-PSK", "hotspot-pass")])
        with self.assertRaises(WifiError):
            GatewayWifi(lambda: shell).use("Phone")


class PanelBoard(unittest.TestCase):
    def test_another_board_lets_go_of_what_was_heard_and_the_form(self):
        """Review of P3BY: the same room, A read, a network heard on A and its password asked for; B plugged in and
        Devices opened again: the list and the form were still A's, and Join went to B with B's J-Link."""
        from tests.test_care_words import runtime
        if runtime() is None:
            self.skipTest("no Node here (nor VS Code to borrow it from)")
        from tests.test_review15 import run_js
        self.assertEqual(run_js("wifi_board_change.js", "wifi-panel.js"), {
            "another_board": {"near": None, "asking": None, "said": True, "seen": {"serial": None, "jlink": "102"}},
            "same_board": {"near": 1, "asking": "B-only"},
            "unplugged": {"near": None, "asking": None, "seen": None}})


if __name__ == "__main__":
    unittest.main()

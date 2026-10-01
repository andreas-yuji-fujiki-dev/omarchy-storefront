"""Run with: python3 -m unittest discover -s test"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import backend  # noqa: E402

PACMAN_SEARCH = """extra/browserpass-firefox 3.12.0-1 (firefox-addons)
    Firefox extension for Browserpass, browser extension for zx2c4's pass (password manager)
extra/firefox 155.0.1-1 [installed]
    Fast, Private & Safe Web Browser
core/pacman 7.0.0-1 [installed: 6.9.0-1]
    A library-based package manager
    with a second description line
"""

PACMAN_QI = """Name            : bash
Version         : 5.3.15-1
Description     : The GNU Bourne Again shell
Install Reason  : Explicitly installed

Name            : neovim
Version         : 0.12.0-1
Description     : Fork of Vim aiming to improve user experience
Install Reason  : Explicitly installed
"""

AUR_JSON = {"resultcount": 2, "type": "search", "results": [
    {"Name": "low", "Version": "1-1", "Description": "less popular", "NumVotes": 1, "Popularity": 0.1, "OutOfDate": None},
    {"Name": "high", "Version": "2-1", "Description": None, "NumVotes": 90, "Popularity": 5.0, "OutOfDate": 1700000000}]}

FLATPAK_SEARCH = "org.mozilla.firefox\tFirefox\tFast browser\t155.0\tflathub\norg.x.NoRemote\tNo remote\t\t\t\n\n"
FLATPAK_LIST = "org.mozilla.firefox\tFirefox\t155.0\tsystem\tflathub\ncom.user.App\tUser App\t1\tuser\tflathub\n"

SNAPD_FIND = {"type": "sync", "result": [
    {"name": "vlc", "version": "3.0.20", "summary": "Media player", "confinement": "strict",
     "publisher": {"display-name": "VideoLAN"}},
    {"name": "core22", "type": "base", "version": "1", "summary": "base"},
    {"name": "code", "version": "1.9", "summary": "Editor", "confinement": "classic"}]}


class ParserTests(unittest.TestCase):
    def test_pacman_search(self):
        items = backend.parse_pacman_search(PACMAN_SEARCH)
        self.assertEqual([i["id"] for i in items], ["browserpass-firefox", "firefox", "pacman"])
        self.assertFalse(items[0]["installed"])
        self.assertTrue(items[1]["installed"])
        self.assertTrue(items[2]["installed"], "'[installed: old]' still counts as installed")
        self.assertEqual(items[1]["description"], "Fast, Private & Safe Web Browser")
        self.assertEqual(items[2]["description"], "A library-based package manager with a second description line")
        self.assertEqual(items[1]["repo"], "extra")
        self.assertTrue(items[2]["protected"])
        self.assertFalse(items[1]["protected"])

    def test_pacman_info_blocks(self):
        items = backend.parse_pacman_info(PACMAN_QI, "pacman")
        self.assertEqual([(i["id"], i["version"]) for i in items], [("bash", "5.3.15-1"), ("neovim", "0.12.0-1")])
        self.assertTrue(items[0]["protected"])
        self.assertTrue(all(i["installed"] for i in items))

    def test_aur_sorted_by_popularity(self):
        items = backend.parse_aur_results(AUR_JSON)
        self.assertEqual([i["id"] for i in items], ["high", "low"])
        self.assertEqual(items[0]["description"], "")
        self.assertTrue(items[0]["outOfDate"])

    def test_aur_error(self):
        with self.assertRaises(backend.BackendError):
            backend.parse_aur_results({"type": "error", "error": "Query arg too small"})

    def test_flatpak(self):
        items = backend.parse_flatpak_search(FLATPAK_SEARCH)
        self.assertEqual([i["id"] for i in items], ["org.mozilla.firefox", "org.x.NoRemote"])
        self.assertEqual(items[1]["remote"], "flathub", "missing remote falls back to flathub")
        listed = backend.parse_flatpak_list(FLATPAK_LIST)
        self.assertEqual([i["installation"] for i in listed], ["system", "user"])

    def test_update_lines(self):
        items = backend.parse_update_lines("linux 6.1-1 -> 6.2-1\nnot a line\nfoo 1 -> 2\n", "pacman")
        self.assertEqual([(i["id"], i["version"]) for i in items], [("linux", "6.1-1 → 6.2-1"), ("foo", "1 → 2")])
        self.assertTrue(all(i["update"] for i in items))

    def test_snapd_skips_bases(self):
        items = backend.parse_snapd_results(SNAPD_FIND)
        self.assertEqual([i["id"] for i in items], ["vlc", "code"])
        self.assertEqual(items[0]["publisher"], "VideoLAN")


class ValidationTests(unittest.TestCase):
    def test_ids(self):
        for source, good in (("pacman", "gtk3+x11"), ("aur", "yay-bin"), ("flatpak", "org.mozilla.firefox"), ("snap", "vlc")):
            self.assertTrue(backend.valid_id(source, good), (source, good))
        for source in backend.SOURCES:
            for bad in ("", "-rf", "--help", "a b", "x;id", "$(id)", "../x", "a\nb", "x" * 201):
                self.assertFalse(backend.valid_id(source, bad), (source, bad))
        self.assertFalse(backend.valid_id("snap", "Vlc"))
        self.assertFalse(backend.valid_id("apt", "vlc"))

    def test_query(self):
        self.assertEqual(backend.clean_query("  a\x00b\n"), "a b")
        self.assertEqual(len(backend.clean_query("x" * 500)), 100)
        self.assertEqual(backend.regex_escape("c++ [a].b"), r"c\+\+ \[a\]\.b")


class PlanTests(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(backend.plan("install", "pacman", "neovim")["mode"], "pkexec")
        self.assertEqual(backend.plan("install", "aur", "yay-bin")["mode"], "terminal")
        self.assertEqual(backend.plan("install", "aur", "yay-bin")["steps"], [["yay", "-S", "--needed", "aur/yay-bin"]])
        self.assertEqual(backend.plan("install", "flatpak", "org.a.B", "flathub")["mode"], "direct")

    def test_update_all_and_one(self):
        self.assertEqual(backend.plan("update", "pacman")["steps"], [["pacman", "-Syu", "--noconfirm"]])
        self.assertEqual(backend.plan("update", "flatpak", "org.a.B")["steps"][0][-1], "org.a.B")
        self.assertEqual(backend.plan("update", "snap")["steps"], [["snap", "refresh"]])

    def test_every_step_is_argv(self):
        for action, source, ident in (("install", "pacman", "x"), ("remove", "pacman", "x"),
                                      ("source-install", "snap", None), ("source-remove", "flatpak", None)):
            for step in backend.plan(action, source, ident)["steps"]:
                self.assertIsInstance(step, list)
                self.assertTrue(all(isinstance(part, str) for part in step))

    def test_rejections(self):
        for args in (("install", "pacman", "--help"), ("install", "apt", "x"), ("source-enable", "pacman", None),
                     ("remove", "pacman", "base"), ("remove", "aur", "omarchy-nvim"), ("remove", "pacman", "pacman")):
            with self.assertRaises(backend.BackendError, msg=args):
                backend.plan(*args)
        with self.assertRaises(backend.BackendError):
            backend.plan("install", "flatpak", "org.a.B", "--user")

    def test_protected_only_for_arch_sources(self):
        self.assertFalse(backend.is_protected("flatpak", "base"))
        self.assertTrue(backend.is_protected("pacman", "omarchy-settings"))


class RankTests(unittest.TestCase):
    def test_exact_then_prefix_then_rest(self):
        entries = [backend.item("pacman", n) for n in ("zfirefox", "firefox-esr", "firefox", "afirefox")]
        self.assertEqual([e["id"] for e in backend.rank(entries, "firefox")],
                         ["firefox", "firefox-esr", "zfirefox", "afirefox"])


if __name__ == "__main__":
    unittest.main()

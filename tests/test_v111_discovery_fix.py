"""Vault 111 discovered at the exit (ArrivalDiscoveryFix, 12 Dec 2026).

The silent arrival path showed a marker with AddToMap(True) and never marked it discovered, and it acted on the new-game
plugin's dedicated marker while the Pip-Boy map reads the core world's own Vault 111 marker. These tests run the
production Papyrus bodies through the tests.test_exit_arrival translator against marker stand-ins that keep the three
marker states the natives change (visible, can travel, discovered). The stand-ins model only what the Papyrus natives
are documented to do; whether the game then shows anything is a game row, not an offline one.
"""
import re
import unittest

from tests.test_exit_arrival import translated_functions
from tests.test_newgame import PSC, read

CORE_ID = 0x0A775B
DEDICATED_ID = 0x000827


class Marker:
    """A map-marker reference: AddToMap shows it (and allows travel when asked), SetMarkerDiscovered marks it found."""

    def __init__(self, name, world, pos, disabled=False):
        self.name = name
        self.world = world
        self.pos = pos
        self.disabled = disabled
        self.visible = False
        self.can_travel = False
        self.discovered = False
        self.calls = []

    def __repr__(self):
        return "[ObjectReference <%s>]" % self.name

    def Enable(self, *_):
        self.calls.append("Enable")
        self.disabled = False

    def Disable(self, *_):
        self.calls.append("Disable")
        self.disabled = True

    def IsDisabled(self):
        return self.disabled

    def AddToMap(self, allow_travel=False):
        self.calls.append("AddToMap(%s)" % bool(allow_travel))
        self.visible = True
        if allow_travel:
            self.can_travel = True

    def SetMarkerDiscovered(self):
        self.calls.append("SetMarkerDiscovered")
        self.discovered = True

    def MoveTo(self, *_):
        self.calls.append("MoveTo")

    def SetPosition(self, *_):
        self.calls.append("SetPosition")

    def IsMapMarkerVisible(self):
        return self.visible

    def CanFastTravelToMarker(self):
        return self.can_travel

    def GetWorldSpace(self):
        return self.world

    def GetPositionX(self):
        return self.pos[0]

    def GetPositionY(self):
        return self.pos[1]

    def GetPositionZ(self):
        return self.pos[2]

    def GetParentCell(self):
        return None

    def left_for_the_game_to_discover(self):
        """An enabled marker that is not both visible and discovered is one the game discovers itself, with its own
        banner and reward, the next time it lists the world's markers and the player is in range."""
        return not self.disabled and not (self.visible and self.discovered)


class World:
    def __repr__(self):
        return "[WorldSpace <Commonwealth>]"


def build(mode, notice="", source=None, core_is_dedicated=False):
    psc = source if source is not None else read(PSC)
    funcs = ("RequestArrivalDiscovery", "ResolveArrivalDiscoveryMarker", "DiscoverMarkerViaMapMarkers", "ApplyArrivalDiscoveryFix",
             "CoreVault111Marker")
    variables = "arrivalWorld, discoveryMarkerMoved, discoveryAttachPending"
    compiled = compile(translated_functions(psc, funcs, variables), PSC, "exec")
    world = World()
    merged = (-10.0 - 1200.0, -20.0 - 2700.0, 127.0)
    dedicated = Marker("FO4SF_ArrivalDiscoveryMarkerRef", world, merged)
    core = dedicated if core_is_dedicated else Marker("FO4Core_CommonwealthMapMarkerVault111", world, (-1275.0, 1305.0, 127.2))
    core.visible = True                                       # the ride's whole-map setup already showed it, undiscovered
    logs, notes = [], []

    class Player:
        loaded = True

        def Is3DLoaded(self):
            return self.loaded

        def IsInInterior(self):
            return False

        def GetWorldSpace(self):
            return world

        def GetPositionX(self):
            return -1210.0

        def GetPositionY(self):
            return -2720.0

        def GetPositionZ(self):
            return 127.0

    def get_form_from_file(fid, plugin):
        if (fid, plugin) == (DEDICATED_ID, "FO4SFNewGame.esm"):
            return dedicated
        if (fid, plugin) == (CORE_ID, "FO4TerrainCore.esm"):
            return core
        return None

    game = type("G", (), {
        "GetFormFromFile": staticmethod(get_form_from_file),
        "IsFastTravelEnabled": staticmethod(lambda: True),
    })()
    debug = type("D", (), {
        "Notification": staticmethod(lambda text: notes.append(str(text))),
        "TraceUser": staticmethod(lambda *_: True),
    })()
    ns = dict(
        arrivalWorld=world, discoveryMarkerMoved=False, discoveryAttachPending=False, h00SkipDiscovery=False,
        CorePlugin="FO4TerrainCore.esm", ExitAnchorId=CORE_ID, ArrivalDiscoveryId=DEDICATED_ID,
        ArrivalDiscoveryPlugin="FO4SFNewGame.esm", SilentArrivalDiscovery=True, ArrivalDiscoveryMethod="add_to_map",
        ArrivalDiscoveryFix=mode, ArrivalDiscoveryNotice=notice,
        FallbackX=-10.0, FallbackY=-20.0, FallbackZ=127.0, MergeOffsetX=-1200.0, MergeOffsetY=-2700.0,
        MapMarkerQuestIds=[], LogName="fo4sf_newgame",
        Game=game, Debug=debug, Trace=lambda m: logs.append(str(m)),
    )
    exec(compiled, ns)
    return ns, Player(), dedicated, core, logs, notes


class ArrivalDiscoveryFixTests(unittest.TestCase):
    def test_default_is_the_game_discovery_mode_and_the_notice_is_off(self):
        psc = read(PSC)
        self.assertIn("int Property ArrivalDiscoveryFix = 3 Auto Const", psc)      # D-WORLD-22; 0, 1 and 2 kept below
        self.assertIn('string Property ArrivalDiscoveryNotice = "" Auto Const', psc)

    def test_old_path_leaves_both_markers_for_a_late_banner(self):
        """Mode 0 is the build before: the dedicated marker is shown but not discovered and the core marker is not
        touched, so both are left for the game to discover later. This is the row that fails on the installed build."""
        ns, player, dedicated, core, logs, notes = build(0)
        self.assertTrue(ns["RequestArrivalDiscovery"](player))
        self.assertEqual(dedicated.calls, ["Enable", "AddToMap(True)"])
        self.assertEqual(core.calls, [])
        self.assertFalse(dedicated.discovered)
        self.assertFalse(core.discovered)
        self.assertTrue(dedicated.left_for_the_game_to_discover())
        self.assertTrue(core.left_for_the_game_to_discover())
        self.assertIn("arrival discovery fix mode=0 path=old discovered_flag=not_set", logs)
        self.assertEqual(notes, [])

    def test_mode_1_discovers_the_marker_the_pipboy_reads_and_leaves_none_behind(self):
        ns, player, dedicated, core, logs, notes = build(1)
        self.assertTrue(ns["RequestArrivalDiscovery"](player))
        self.assertEqual(dedicated.calls, ["Enable", "AddToMap(True)", "SetMarkerDiscovered"])
        self.assertEqual(core.calls, ["AddToMap(True)", "SetMarkerDiscovered"])
        self.assertTrue(core.visible and core.can_travel and core.discovered)          # D-WORLD-05, D-WORLD-07
        self.assertTrue(dedicated.visible and dedicated.can_travel and dedicated.discovered)
        self.assertFalse(core.left_for_the_game_to_discover())                         # no late banner, no second reward
        self.assertFalse(dedicated.left_for_the_game_to_discover())
        self.assertFalse(dedicated.disabled)                                           # add-only: nothing disabled
        for m in (dedicated, core):
            self.assertNotIn("MoveTo", m.calls)                                        # add-only: nothing moved
            self.assertNotIn("SetPosition", m.calls)
            self.assertNotIn("Disable", m.calls)
        line = [l for l in logs if l.startswith("arrival discovery fix ")]
        self.assertEqual(len(line), 1, logs)
        self.assertIn("mode=1 path=new", line[0])
        self.assertIn("core_done=True core_visible=True core_can_travel=True", line[0])
        self.assertIn("core_world=[WorldSpace <Commonwealth>] core_same_world=True", line[0])   # review defect 2
        self.assertIn("dedicated_discover_called=True dedicated_hidden=False", line[0])          # review defect 3
        self.assertNotIn("dedicated_discovered=", line[0])
        self.assertEqual(notes, [])                                                    # no text of ours by default

    def test_mode_1_enables_a_disabled_core_marker_first(self):
        ns, player, dedicated, core, logs, _ = build(1)
        core.disabled = True
        self.assertTrue(ns["RequestArrivalDiscovery"](player))
        self.assertEqual(core.calls, ["Enable", "AddToMap(True)", "SetMarkerDiscovered"])
        self.assertFalse(core.left_for_the_game_to_discover())

    def test_mode_2_also_disables_the_duplicate(self):
        ns, player, dedicated, core, logs, _ = build(2)
        self.assertTrue(ns["RequestArrivalDiscovery"](player))
        self.assertEqual(dedicated.calls[-2:], ["SetMarkerDiscovered", "Disable"])
        self.assertTrue(dedicated.disabled)
        self.assertTrue(core.discovered and core.can_travel)
        self.assertFalse(core.disabled)
        self.assertTrue(any("mode=2 path=new" in l and "dedicated_hidden=True" in l for l in logs), logs)

    def test_mode_2_keeps_the_duplicate_when_the_core_marker_is_missing(self):
        ns, player, dedicated, core, logs, _ = build(2)
        ns["ExitAnchorId"] = 0
        self.assertTrue(ns["RequestArrivalDiscovery"](player))
        self.assertFalse(dedicated.disabled)                                           # never hide the only discovered marker
        self.assertTrue(dedicated.discovered)
        self.assertEqual(core.calls, [])
        self.assertTrue(any("core_done=False" in l and "dedicated_hidden=False" in l for l in logs), logs)

    def test_a_shared_marker_is_handled_once(self):
        ns, player, dedicated, core, logs, _ = build(1, core_is_dedicated=True)
        ns["ApplyArrivalDiscoveryFix"](dedicated)
        self.assertEqual(dedicated.calls, ["SetMarkerDiscovered"])
        self.assertTrue(any("core_done=False" in l for l in logs), logs)

    def test_notice_is_ours_and_only_when_set(self):
        ns, player, dedicated, core, logs, notes = build(1, notice="Vault 111 discovered")
        self.assertTrue(ns["RequestArrivalDiscovery"](player))
        self.assertEqual(notes, ["Vault 111 discovered"])
        self.assertIn("arrival discovery notice shown text=Vault 111 discovered source=ours_stand_in", logs)
        ns0, player0, _, _, _, notes0 = build(0, notice="Vault 111 discovered")
        self.assertTrue(ns0["RequestArrivalDiscovery"](player0))
        self.assertEqual(notes0, [])                                                   # the old path shows nothing of ours

    def fix_lines(self, logs):
        return [l for l in logs if l.startswith("arrival discovery fix ")]

    def test_the_attach_retry_writes_no_fix_line_yet(self):
        """First pass with the dedicated marker away from its spot: it is moved and the landing waits one more pass."""
        ns, player, dedicated, core, logs, _ = build(1)
        dedicated.pos = (0.0, 0.0, -10.0)
        self.assertFalse(ns["RequestArrivalDiscovery"](player))
        self.assertTrue(ns["discoveryAttachPending"])
        self.assertEqual(self.fix_lines(logs), [])
        self.assertFalse(core.discovered)

    def test_not_attached_still_discovers_the_core_marker(self):
        """Review defect 1: the landing ends with the dedicated marker not attached. The marker the Pip-Boy reads still
        gets its half, the dedicated one is left alone, and the log says which exit it was."""
        ns, player, dedicated, core, logs, _ = build(1)
        dedicated.pos = (0.0, 0.0, -10.0)
        ns["discoveryMarkerMoved"] = True                     # already moved once: this pass only reports not attached
        self.assertFalse(ns["RequestArrivalDiscovery"](player))
        self.assertFalse(ns["discoveryAttachPending"])        # so CheckLanding goes on to "landed"
        self.assertFalse(dedicated.discovered)
        self.assertEqual(core.calls, ["AddToMap(True)", "SetMarkerDiscovered"])
        lines = self.fix_lines(logs)
        self.assertEqual(len(lines), 1, logs)
        self.assertIn("path=new", lines[0])
        self.assertIn("core_done=True", lines[0])
        self.assertIn("dedicated=None dedicated_discover_called=False dedicated_hidden=False dedicated_why=marker_not_attached", lines[0])

    def test_marker_missing_still_discovers_the_core_marker(self):
        ns, player, dedicated, core, logs, _ = build(2)
        ns["ArrivalDiscoveryId"] = 0x000999                   # resolves to nothing
        self.assertFalse(ns["RequestArrivalDiscovery"](player))
        self.assertTrue(core.discovered and core.can_travel)
        self.assertEqual(dedicated.calls, [])                 # mode 2 hides nothing it did not discover
        lines = self.fix_lines(logs)
        self.assertEqual(len(lines), 1, logs)
        self.assertIn("mode=2 path=new", lines[0])
        self.assertIn("dedicated_hidden=False dedicated_why=marker_missing", lines[0])

    def test_h00_skip_writes_a_not_run_line(self):
        ns, player, dedicated, core, logs, _ = build(1)
        ns["h00SkipDiscovery"] = True
        self.assertTrue(ns["RequestArrivalDiscovery"](player))
        self.assertEqual(self.fix_lines(logs), ["arrival discovery fix mode=1 path=not_run reason=h00_skip"])
        self.assertEqual(core.calls + dedicated.calls, [])

    def test_discovery_switched_off_writes_a_not_run_line(self):
        ns, player, dedicated, core, logs, _ = build(1)
        ns["ArrivalDiscoveryId"] = 0
        self.assertTrue(ns["RequestArrivalDiscovery"](player))
        self.assertEqual(self.fix_lines(logs), ["arrival discovery fix mode=1 path=not_run reason=discovery_disabled"])
        self.assertEqual(core.calls + dedicated.calls, [])

    def test_state_changed_writes_a_not_run_line(self):
        ns, player, dedicated, core, logs, _ = build(1)
        player.loaded = False                                 # the player's 3D went away before the discovery
        self.assertFalse(ns["RequestArrivalDiscovery"](player))
        self.assertEqual(self.fix_lines(logs), ["arrival discovery fix mode=1 path=not_run reason=state_changed_before_discover"])
        self.assertFalse(core.discovered)

    def test_every_exit_of_the_request_writes_a_fix_line_or_waits(self):
        """Review defects 1 and 5, in the source: each return of RequestArrivalDiscovery is the attach retry or follows a
        line that starts "arrival discovery fix" (written there or by the function it calls)."""
        psc = read(PSC)
        body = psc[psc.index("bool Function RequestArrivalDiscovery"):]
        body = body[:body.index("EndFunction")]
        lines = [l.strip() for l in body.splitlines() if l.strip()]
        returns = [i for i, l in enumerate(lines) if l.startswith("return")]
        self.assertEqual(len(returns), 7, lines)
        for i in returns:
            before = lines[i - 1].split(";")[0].strip()
            ok = before.startswith('Trace("arrival discovery fix mode=') or before.startswith("ApplyArrivalDiscoveryFix(") \
                or lines[i].startswith("return FinishArrivalDiscoveryByGame(") or before == "endif"
            self.assertTrue(ok, (lines[i - 1], lines[i]))
        # the one "endif" before a return closes the moved-or-not-attached block: its two arms are the retry (no line,
        # discoveryAttachPending) and the not-attached exit (ApplyArrivalDiscoveryFix)
        self.assertEqual(sum(1 for i in returns if lines[i - 1] == "endif"), 1)

    def test_removing_the_call_brings_the_fault_back(self):
        psc = read(PSC)
        without = psc.replace('    ApplyArrivalDiscoveryFix(marker, "")\n', "")
        self.assertNotEqual(without, psc)
        ns, player, dedicated, core, logs, _ = build(1, source=without)
        self.assertTrue(ns["RequestArrivalDiscovery"](player))
        self.assertTrue(core.left_for_the_game_to_discover())
        self.assertTrue(dedicated.left_for_the_game_to_discover())

    def test_source_order_and_single_call_site(self):
        psc = read(PSC)
        body = psc[psc.index("bool Function RequestArrivalDiscovery"):psc.index("Function ApplyArrivalDiscoveryFix")]
        self.assertLess(body.index("DiscoverMarkerViaMapMarkers(marker)"), body.index('ApplyArrivalDiscoveryFix(marker, "")'))
        # one call after a real discovery, two for the exits that end the landing without the dedicated marker
        self.assertEqual(len(re.findall(r"(?m)^\s+ApplyArrivalDiscoveryFix\(marker, ", psc)), 1)
        self.assertEqual(len(re.findall(r"(?m)^\s+ApplyArrivalDiscoveryFix\(None, ", psc)), 2)
        self.assertEqual(len(re.findall(r"(?m)^\s+ApplyArrivalDiscoveryFix\(", psc)), 3)
        fix = psc[psc.index("Function ApplyArrivalDiscoveryFix"):]
        fix = fix[:fix.index("EndFunction")]
        self.assertLess(fix.index("core.AddToMap(True)"), fix.index("core.SetMarkerDiscovered()"))
        self.assertNotIn("MoveTo", fix)
        self.assertNotIn("SetPosition", fix)

    def test_mode_3_never_reaches_the_script_discovery(self):
        """Mode 3 leaves the discovery to the game: called directly, the flag-setting function does nothing but log."""
        ns, player, dedicated, core, logs, _ = build(3)
        ns["ApplyArrivalDiscoveryFix"](dedicated)
        self.assertEqual(dedicated.calls + core.calls, [])
        self.assertEqual(self.fix_lines(logs), ["arrival discovery fix mode=3 path=not_run reason=game_discovery_mode"])


if __name__ == "__main__":
    unittest.main()

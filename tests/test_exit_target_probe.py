"""D-LIFT-18 exit target (29 Nov): the Vault 111 exit moves the player to FO4TerrainCore.esm 0x0A773F.

The D-LIFT-18 test build moved only the paired lift ride there; candidate 2i fix 1 (D-PROC-43) moves every path to the
surface there (ExitTargetRef) and keeps 0x0A775B as the Vault 111 map marker only. These tests were the probe's; they
now hold the fix-1 rule for the paths the probe looked at. The other paths (return lift, descent failure, no fallback to
the map marker) are in tests/test_exit_build_2i.py ExitTargetEveryPathTests.

Synthetic execution of the production Surface / FinishSurface / fallback bodies (the translator of
tests/test_exit_arrival.py, native calls substituted). It is not an engine model: whether MoveTo to 0x0A773F leaves the
vault is a game-run question (rows X1-X3 of the probe build: 3 of 3 lift rides).
"""
import re
import unittest

import tests.test_exit_arrival as exit_arrival          # the module, so its test classes are not collected here again
from tests.test_newgame import PSC, read

PROBE_ID = 0x0A773F
PROBE_LINE = "surface exit_target rule=D-LIFT-18 target=FO4TerrainCore.esm:0A773F ref="


class ExitTargetProbeTests(unittest.TestCase):
    EXIT_FUNCTIONS = exit_arrival.ExitRetryAndFallbackExecutionTests.EXIT_FUNCTIONS
    EXIT_VARS = exit_arrival.ExitRetryAndFallbackExecutionTests.EXIT_VARS

    def setUp(self):
        exit_arrival.ExitRetryAndFallbackExecutionTests.setUp(self)
        # the installed record: XMarker, persistent, FO4Core_Commonwealth's persistent cell, raw (267.923, 888.810, 16.431)
        self.probe_anchor = exit_arrival.Reference(self.surface_world, (267.923, 888.810286, 16.43064), form_id=0x030A773F)
        self.probe_anchor.interior = False
        self.probe_anchor.cell = self.exit_anchor.cell
        self.probe_resolves = True
        base_get_form = self.ns["Game"].GetFormFromFile

        def get_form(fid, plg):
            if plg == "FO4TerrainCore.esm" and fid == PROBE_ID:
                return self.probe_anchor if self.probe_resolves else None
            return base_get_form(fid, plg)

        self.ns["Game"].GetFormFromFile = get_form

    def probe_lines(self):
        return [t for t in self.traces if t.startswith("surface exit_target ")]

    def ride_to_the_transfer(self):
        """The prompt's Continue, the lift's Play01 and its Done at the top: the next tick transfers (calls Surface)."""
        self.ns["InVault"](self.player, 30)
        self.assertTrue(self.ns["liftPairActive"])
        self.now += 10.0
        self.player.pos = (-77.742, -3.958, 19.88)
        self.ns["OnAnimationEvent"](self.lift, "Done")
        self.ns["CheckPairedLiftRide"](self.player)
        self.assertTrue(any(t.startswith("lift_pair transfer dir=up ") for t in self.traces), self.traces)

    def test_the_ride_moves_to_the_probe_marker_and_lands_on_the_merged_arrival(self):
        self.ride_to_the_transfer()
        self.assertEqual([c[0] for c in self.player.moveto_calls], [self.probe_anchor])
        self.assertEqual(self.probe_anchor.enables, [False])
        self.assertEqual(self.exit_anchor.enables, [])
        self.assertEqual(len(self.probe_lines()), 1)
        self.assertTrue(self.probe_lines()[0].startswith(PROBE_LINE), self.probe_lines())
        self.assertTrue(self.probe_lines()[0].endswith(" try=1"), self.probe_lines())
        # the unchanged lines now carry the probe marker's own raw spot, outside the merged footprint
        self.assertTrue(any(t.startswith("surface moveto_target source=fo4_0009f272_div70 pos=267.923 888.810286 16.43064 ")
                            and t.endswith("inside_footprint=False") for t in self.traces), self.traces)
        self.assertTrue(any(t.startswith("place move=surface target=267.923 888.810286 16.43064 frame=raw inside_footprint=False")
                            for t in self.traces), self.traces)
        self.assertFalse(self.player.interior)
        self.assertEqual(self.player.pos, (267.923, 888.810286, 16.43064))
        self.assertEqual(self.ns["surfaceMoves"], 1)
        # the next tick: the existing set-position rescue to the merged arrival, then stage 40 (core cell judged
        # against the exit target's plugin index)
        self.now += 1.0
        self.ns["CheckPairedLiftRide"](self.player)
        self.assertEqual(self.player.moves[-1], (-1200.0, -2700.0, 100.0))
        self.assertEqual(self.stages, [40])
        self.assertEqual(self.ns["exitFailures"], 0)
        self.assertEqual(self.fast_travels, [])
        self.assertEqual(self.core_anchor.enables, [])

    def test_the_rides_moving_again_retry_and_the_last_fallback_leg_target_the_probe_marker(self):
        self.player.take_move = False                      # a locked load: no MoveTo leaves the vault
        self.ride_to_the_transfer()
        self.assertEqual([c[0] for c in self.player.moveto_calls], [self.probe_anchor])
        self.assertTrue(self.player.interior)
        self.now += 11.0
        self.ns["CheckPairedLiftRide"](self.player)
        self.assertIn("surface still inside 10.0 s after the moveto: moving again", self.traces)
        self.assertEqual([c[0] for c in self.player.moveto_calls], [self.probe_anchor, self.probe_anchor])
        self.assertEqual(self.ns["surfaceMoves"], 2)
        self.assertEqual(len(self.probe_lines()), 2)
        self.assertTrue(self.probe_lines()[1].endswith(" try=2"), self.probe_lines())
        self.assertEqual(self.exit_anchor.enables, [])
        # third look: the fallback legs: 0x000800, fast travel to 0x0008F2, then fast travel to the exit target
        self.now += 11.0
        self.ns["CheckPairedLiftRide"](self.player)
        self.assertEqual([c[0] for c in self.player.moveto_calls],
                         [self.probe_anchor, self.probe_anchor, self.core_anchor, self.land_marker, self.probe_anchor])
        self.assertEqual(self.core_anchor.enables, [False])
        self.assertEqual(self.fast_travels, [self.land_marker, self.probe_anchor])
        self.assertEqual(self.exit_anchor.enable_fast_travel_calls, [])
        self.assertEqual(self.probe_anchor.enable_fast_travel_calls, [True])
        self.assertEqual(len(self.probe_lines()), 2)
        self.assertIn("exit retry n=1 reason=lift_surface_missed stage=30", self.traces)
        self.assertFalse(self.ns["liftPairTransferPending"])
        self.assertFalse(self.ns["liftPairTransferred"])

    def test_a_probe_marker_that_does_not_resolve_fails_the_ride_and_never_uses_the_map_marker(self):
        self.probe_resolves = False
        self.ride_to_the_transfer()
        self.assertEqual(self.player.moveto_calls, [])
        self.assertEqual(self.exit_anchor.enables, [])
        self.assertEqual(self.probe_lines(), [PROBE_LINE + "None try=1"])
        self.assertIn("exit anchor FO4TerrainCore.esm:0A773F does not resolve", self.traces)
        self.assertTrue(any("lift_exit_anchor_unavailable" in t for t in self.traces), self.traces)

    def test_every_other_caller_of_surface_also_takes_the_probe_marker(self):
        # a direct call (no ride in progress)
        self.ns["Surface"](self.player)
        self.assertEqual([c[0] for c in self.player.moveto_calls], [self.probe_anchor])
        self.assertEqual(len(self.probe_lines()), 1)
        self.assertEqual(self.exit_anchor.enables, [])
        # the lift refuses Play01: lift_pair fallback_move
        self.setUp()
        self.lift.accepted = False
        self.ns["InVault"](self.player, 30)
        self.assertIn("lift_pair fallback_move dir=up reason=play_refused", self.traces)
        self.assertEqual([c[0] for c in self.player.moveto_calls], [self.probe_anchor])
        self.assertEqual(len(self.probe_lines()), 1)
        self.now += 1.0
        self.ns["FinishSurface"](self.player)
        self.assertEqual(self.stage, 40)
        # the way up offered after three failures: exit fallback by=move
        self.setUp()
        self.ns["exitFailures"] = 3
        self.fallback_button = 0
        self.ns["InVault"](self.player, 30)
        self.assertIn("exit fallback by=move", self.traces)
        self.assertEqual([c[0] for c in self.player.moveto_calls], [self.probe_anchor])
        self.assertEqual(len(self.probe_lines()), 1)
        self.assertEqual(self.exit_anchor.enables, [])

    def test_the_source_names_the_target_once_and_logs_it_once(self):
        psc = read(PSC)
        code = "\n".join(line.split(";")[0] for line in re.sub(r"\{[^}]*\}", "", psc).splitlines())
        self.assertEqual(code.count("0x0A773F"), 1)                     # ExitTargetRef's lookup
        self.assertIn("    return Game.GetFormFromFile(0x0A773F, CorePlugin) as ObjectReference\n", psc)
        self.assertEqual(psc.count("probe_target"), 0)
        self.assertEqual(psc.count("surface exit_target rule=D-LIFT-18"), 1)
        surface = psc[psc.index("Function Surface(Actor player)"):psc.index("Function FinishSurface")]
        self.assertIn("ObjectReference anchor = ExitTargetRef()", surface)
        self.assertNotIn("ExitAnchorId, CorePlugin", surface)
        finish = psc[psc.index("Function FinishSurface"):psc.index("Function CheckLanding")]
        self.assertIn("ObjectReference fbAnchor = ExitTargetRef()\n"
                      "                TrySurfaceExteriorFallbacks(player, fbAnchor)", finish)
        self.assertIn("int Property ExitAnchorId Auto Const Mandatory", psc)


if __name__ == "__main__":
    unittest.main()

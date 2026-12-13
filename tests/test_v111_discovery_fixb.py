"""Vault 111 discovered by the game itself at the lift exit (ArrivalDiscoveryFix 3, D-WORLD-22, 12 Dec 2026).

Mode 3 marks nothing by script. During the ride, under the held black, it puts the core world's Vault 111 marker at its
spot in the world the player arrived in, sends the player once to our own empty start room and back so the game lists the
marker, and holds the game's location discovery off until the landing is confirmed.

These tests run the production Papyrus bodies through the tests.test_exit_arrival translator, on the end-to-end exit
harness of tests.test_exit_build_2i (ride, Surface, FinishSurface, stage 40). The game's side is a small stand-in
(Engine below) of three rules read in the game program (citations are in the private lane notes, not here):
  1. the list of map markers the game checks is rebuilt when the player's cell becomes an interior (from the world it
     last listed, with what is in that world then) or when the player enters a world other than the one it last listed;
  2. a marker is discovered, with banner, sound and experience, when it is listed, enabled, not already shown and
     discovered, the player is within its radius, and location discovery is allowed on the input layers;
  3. an interior that has map markers of its own may replace the list and forget the world (both variants are run).
The stand-in is not the game: whether the banner shows in game is a game row.
"""
import math
import re
import unittest

from tests import test_exit_arrival as exit_arrival
from tests.test_exit_arrival import Reference, translated_functions
from tests.test_exit_build_2i import ExitTargetEveryPathTests
from tests.test_newgame import PSC, read

CORE_ID = 0x0A775B
DEDICATED_ID = 0x000827
HOP_FUNCTIONS = (
    "BeginArrivalDiscoveryHop", "ContinueArrivalDiscoveryHop", "NoteArrivalDiscoveryHopBack",
    "FinishArrivalDiscoveryByGame", "SkipArrivalDiscoveryHop", "ResetArrivalDiscoveryHop", "HoldArrivalDiscoveryInput",
    "ReleaseArrivalDiscoveryInput", "CoreVault111Marker", "RequestArrivalDiscovery", "ResolveArrivalDiscoveryMarker",
    "ApplyArrivalDiscoveryFix", "DiscoverMarkerViaMapMarkers", "StandsInStartRoom", "EnterStartRoom",
    "PrepareArrivalMarkerDuringRide", "PreAttachArrivalMarker",
)
HOP_VARS = ", rideMarkerPrepared, startRoomMoves"
CORE_RECORD = (-10.0, -20.0, 95.0)                            # the exit harness's FallbackX/Y/Z
CORE_MERGED = (-10.0 - 1200.0, -20.0 - 2700.0, 95.0)          # plus its MergeOffsetX/Y


class Marker(Reference):
    """A map-marker reference with the three states the game keeps, and its discovery radius."""

    def __init__(self, name, world, pos, radius, disabled=False, form_id=0):
        Reference.__init__(self, world, pos, form_id=form_id)
        self.name, self.radius = name, radius
        self.disabled = disabled
        self.shown = self.travel = self.discovered = False
        self.script_calls = []

    def __repr__(self):
        return "[ObjectReference <%s>]" % self.name

    def IsInInterior(self):
        return self.interior

    def AddToMap(self, allow_travel=False):
        self.script_calls.append("AddToMap(%s)" % bool(allow_travel))
        self.shown = True
        self.travel = self.travel or bool(allow_travel)

    def SetMarkerDiscovered(self):
        self.script_calls.append("SetMarkerDiscovered")
        self.discovered = True

    def IsMapMarkerVisible(self):
        return self.shown

    def CanFastTravelToMarker(self):
        return self.travel


class Layers:
    """The input layers: location discovery is allowed only while no layer holds it off.

    live and created count the layers that touched location discovery (Fix B's hold). Since the pip-exit lane
    (13 Dec 2026) the script has a second layer of its own, the scripted hold of the lift ride; it only switches player
    controls and is counted apart (scene_live, scene_created), so the Fix B assertions keep their meaning."""

    def __init__(self):
        self.live = []
        self.created = 0
        self.scene_live = []
        self.scene_created = 0

    def Create(self):
        layers = self

        class Layer:
            discovery = True

            def EnableLocationDiscovery(self, on=True):
                if self not in layers.live:
                    layers.live.append(self)
                    layers.created += 1
                self.discovery = bool(on)

            def DisablePlayerControls(self, *flags):
                if self not in layers.scene_live:
                    layers.scene_live.append(self)
                    layers.scene_created += 1

            def EnablePlayerControls(self, *flags):
                pass

            def Delete(self):
                if self in layers.live:
                    layers.live.remove(self)
                if self in layers.scene_live:
                    layers.scene_live.remove(self)

        return Layer()

    def discovery_allowed(self):
        return all(l.discovery for l in self.live)


class Engine:
    """The game's side: see the module text. banners holds (marker name, where the test was when it fired)."""

    def __init__(self, player, markers, layers, interior_markers_replace):
        self.player, self.markers, self.layers = player, markers, layers
        self.interior_markers_replace = interior_markers_replace
        self.listed_world = None
        self.listed = []
        self.rebuilds = []
        self.banners = []
        self.experience = 0
        self.when = "start"

    def cell_changed(self):
        p = self.player
        if p.interior:
            if self.listed_world is not None:
                self.listed = [m for m in self.markers if m.world is self.listed_world and not m.interior]
                self.rebuilds.append(("interior", len(self.listed)))
            own = [m for m in self.markers if m.interior and m.cell is p.cell]
            if own and self.interior_markers_replace:
                self.listed = own
                self.listed_world = None
        elif p.world is not None and p.world is not self.listed_world:
            self.listed_world = p.world
            self.listed = [m for m in self.markers if m.world is p.world and not m.interior]
            self.rebuilds.append(("world", len(self.listed)))
        elif self.listed_world is not None and not self.listed:
            self.listed = [m for m in self.markers if m.world is p.world and not m.interior]
            self.rebuilds.append(("empty", len(self.listed)))

    def tick(self):
        if not self.layers.discovery_allowed():
            return
        p = self.player
        for m in self.listed:
            if m.disabled or (m.shown and m.discovered):
                continue
            if m.interior != p.interior or (m.interior and m.cell is not p.cell) or (not m.interior and m.world is not p.world):
                continue
            if math.dist(m.pos, p.pos) <= m.radius:
                m.shown = m.travel = m.discovered = True
                self.banners.append((m.name, self.when))
                self.experience += 1


class FixBRideTests(ExitTargetEveryPathTests):
    """The whole first exit in mode 3, on the exit harness. The inherited exit tests are not run again here."""

    EXIT_FUNCTIONS = ExitTargetEveryPathTests.EXIT_FUNCTIONS + HOP_FUNCTIONS
    EXIT_VARS = ExitTargetEveryPathTests.EXIT_VARS + HOP_VARS
    MODE = 3
    INTERIOR_MARKERS_REPLACE = False
    SOURCE = None

    def setUp(self):
        if self.SOURCE is not None:
            real_read = exit_arrival.read
            exit_arrival.read = lambda path: self.SOURCE if path == PSC else real_read(path)
            self.addCleanup(setattr, exit_arrival, "read", real_read)
        ExitTargetEveryPathTests.setUp(self)
        if self.SOURCE is not None:
            exit_arrival.read = real_read
        self.own_world = object()                             # the core plugin's own world: where its markers start
        self.start_room = object()
        self.room_marker = Reference(None, (0.0, 0.0, 0.0), form_id=0x0300081D)
        self.room_marker.interior = True
        self.room_marker.cell = self.start_room
        # the marker's record position is the harness's FallbackX/Y/Z, as in the build (the installed values are equal);
        # its merged spot is inside the marker's 30 m radius of the pad
        self.core = Marker("Vault 111 (core)", self.own_world, CORE_RECORD, 30.0, form_id=0x030A775B)
        self.core.cell = self.core_cell
        self.core.shown = True                                # the ride's whole-map setup: shown, not discovered
        self.sanctuary = Marker("Sanctuary Hills", self.own_world, (95.0, 85.0, 100.0), 30.0)
        self.far = Marker("a marker already in the arrival world", self.surface_world, (-200.0, -1700.0, 100.0), 100.0)
        self.dedicated = Marker("Vault 111 (dedicated)", None, (0.0, 0.0, -10.0), 14.0, disabled=True, form_id=0x03000827)
        self.dedicated.interior = True
        self.dedicated.cell = self.start_room
        self.layers = Layers()
        self.engine = Engine(self.player, [self.core, self.sanctuary, self.dedicated, self.far], self.layers, self.INTERIOR_MARKERS_REPLACE)
        base_get_form = self.ns["Game"].GetFormFromFile

        def get_form(fid, plg):
            if plg == "FO4TerrainCore.esm" and fid == CORE_ID:
                return self.core
            if plg == "FO4SFNewGame.esm" and fid == DEDICATED_ID:
                return self.dedicated
            return base_get_form(fid, plg)

        self.ns["Game"].GetFormFromFile = get_form
        self.ns["Game"].IsFastTravelEnabled = lambda: True
        move_to, set_position = self.player.MoveTo, self.player.SetPosition

        def player_move_to(*args, **kwargs):
            move_to(*args, **kwargs)
            self.engine.cell_changed()
            self.engine.tick()

        def player_set_position(*pos):
            set_position(*pos)
            self.engine.cell_changed()
            self.engine.tick()

        self.player.MoveTo = player_move_to
        self.player.SetPosition = player_set_position
        self.player.GetDistance = lambda ref: math.dist(ref.pos, self.player.pos)
        self.ns.update(
            ArrivalDiscoveryFix=self.MODE, ArrivalHopWait=6.0, ArrivalHopSettle=1.5, ArrivalDiscoveryNotice="",
            ArrivalDiscoveryId=DEDICATED_ID, ArrivalDiscoveryPlugin="FO4SFNewGame.esm", ExitAnchorId=CORE_ID,
            SilentArrivalDiscovery=True, ArrivalDiscoveryMethod="add_to_map", MapMarkerQuestIds=[],
            StartRoomMarkerRef=self.room_marker, InputEnableLayer=self.layers, h00SkipDiscovery=False,
            rideMarkerPrepared=False, startRoomMoves=1,
        )

    def tick(self, seconds=0.15):
        self.now += seconds
        self.ns["CheckPairedLiftRide"](self.player)
        self.engine.tick()

    def ride_out(self, max_ticks=80):
        """The ride from the vault until stage 40, then the landing's discovery request, as CheckLanding makes it."""
        self.engine.when = "ride"
        self.ride_to_the_transfer()
        self.engine.tick()
        n = 0
        while self.stage < 40 and n < max_ticks:
            self.tick()
            n += 1
        self.assertEqual(self.stage, 40, self.traces[-12:])
        self.engine.when = "landing"
        self.assertTrue(self.ns["RequestArrivalDiscovery"](self.player))
        self.engine.tick()
        return n

    def dedicated_at_its_spot(self):
        """Modes 0 to 2 use the dedicated marker at its merged spot (the ride's pre-attach; a stand-in here)."""
        self.dedicated.interior, self.dedicated.world = False, self.surface_world
        self.dedicated.pos, self.dedicated.disabled = (-1210.0, -2720.0, 95.0), False
        self.dedicated.shown = self.dedicated.discovered = True      # so the stand-in game leaves it alone

    def lines(self, prefix):
        return [t for t in self.traces if str(t).startswith(prefix)]

    def room_moves(self):
        return [c for c in self.player.moveto_calls if c[0] is self.room_marker]

    def check_one_banner_at_the_landing(self):
        self.ride_out()
        self.assertEqual(self.engine.banners, [("Vault 111 (core)", "landing")])       # the game's, once, on a visible screen
        self.assertEqual(self.engine.experience, 1)
        self.assertTrue(self.core.shown and self.core.travel and self.core.discovered) # the Pip-Boy's row; D-WORLD-07
        self.assertEqual(self.core.script_calls, [])                                   # nothing marked by script
        self.assertFalse(self.sanctuary.discovered)                                    # D-WORLD-05
        self.assertFalse(self.far.discovered)
        self.assertTrue(self.dedicated.disabled)                                       # never a second banner
        self.assertFalse(self.dedicated.shown or self.dedicated.discovered)
        self.assertEqual(self.dedicated.script_calls, [])
        self.assertEqual(self.dedicated.enables, [])
        self.assertEqual(self.layers.live, [])                                         # the hold is gone
        self.assertEqual(self.layers.created, 1)
        self.assertEqual(len(self.room_moves()), 1)                                    # one trip
        self.assertEqual(self.moved_to(), [self.target, self.room_marker, self.target])
        self.assertNotIn(self.core, self.moved_to())                                   # the player never goes to the map marker
        self.assertEqual(self.core.world, self.surface_world)
        self.assertEqual(self.core.pos, CORE_MERGED)                                   # record position + merge offset
        self.assertEqual(self.ns["arrivalHopPhase"], 3)
        self.assertEqual(self.ns["surfaceMoves"], 1)                                   # the way back spent no retry
        self.assertEqual(self.failures_logged(), [])

    def failures_logged(self):
        return self.lines("exit retry ")

    def test_one_game_banner_at_the_landing_and_only_vault_111(self):
        self.check_one_banner_at_the_landing()
        self.assertEqual(len(self.lines("arrival discovery hop out stop=")), 1)
        self.assertEqual(len(self.lines("arrival discovery hop at_stop=True")), 1)
        back = self.lines("arrival discovery hop back ")
        self.assertEqual(len(back), 1)
        self.assertIn("same=True core_same_world=True hop_s=", back[0])
        fix = self.lines("arrival discovery fix ")
        self.assertEqual(len(fix), 1, fix)
        self.assertIn("mode=3 path=game hop=done hop_phase=3 hop_same_world=True", fix[0])
        self.assertIn("core_same_world=True core_dist=22.9", fix[0])
        self.assertIn("discovery_input_was_held=True", fix[0])
        self.assertIn("dedicated_off=True script_discovered=none banner=game_only", fix[0])
        self.assertEqual(self.lines("arrival discovery input released why="), ["arrival discovery input released why=landing"])

    def test_an_empty_list_at_arrival_changes_nothing(self):
        """Unknown until a logged game row: whether the game's list is empty when the player arrives. If it is, the game
        lists the world again at the next cell change by itself; the result is the same one banner at the landing."""
        self.engine.markers.remove(self.far)
        self.check_one_banner_at_the_landing()

    def test_order_hold_then_marker_then_trip(self):
        """The hold is on before the marker enters the world and before the player leaves: nothing can fire under the
        black. The marker is in the world before the player's cell becomes the interior: that is the rebuild that lists it."""
        self.ride_to_the_transfer()
        seen = {}
        move_to = self.player.MoveTo

        def watch(target, *args, **kwargs):
            if target is self.room_marker:
                seen["held"] = not self.layers.discovery_allowed()
                seen["core_world"] = self.core.world
                seen["dedicated_disabled"] = self.dedicated.disabled
            move_to(target, *args, **kwargs)

        self.player.MoveTo = watch
        self.tick(1.0)
        self.assertEqual(seen, {"held": True, "core_world": self.surface_world, "dedicated_disabled": True})
        self.assertEqual(self.ns["arrivalHopPhase"], 1)
        self.assertIn(("interior", 2), self.engine.rebuilds)                            # listed again, now with Vault 111
        self.assertIn(self.core, self.engine.listed)
        self.assertEqual(self.engine.banners, [])
        self.assertEqual(self.stage, 30)

    def test_a_dedicated_marker_enabled_by_an_earlier_ride_is_switched_off(self):
        self.dedicated.disabled = False
        self.dedicated.shown = True
        self.check_one_banner_at_the_landing_with_enabled_duplicate()

    def check_one_banner_at_the_landing_with_enabled_duplicate(self):
        self.ride_out()
        self.assertEqual(self.engine.banners, [("Vault 111 (core)", "landing")])
        self.assertTrue(self.dedicated.disabled)
        self.assertEqual(self.dedicated.disables, [False])
        self.assertFalse(self.dedicated.discovered)

    def test_the_trip_takes_few_passes(self):
        """Not noticeably longer: with loads that take no time in this harness, the exit needs three more passes of the
        ride's 0.15 s timer than it does without the trip (out, at the stop, back), and no wait of its own."""
        with_trip = self.ride_out()
        self.setUp()
        self.ns["ArrivalDiscoveryFix"] = 1
        self.dedicated_at_its_spot()
        without = self.ride_out()
        self.assertEqual(self.room_moves(), [])
        self.assertLessEqual(with_trip - without, 3)

    def test_modes_below_3_make_no_trip_and_no_hold(self):
        for mode in (0, 1, 2):
            self.setUp()
            self.ns["ArrivalDiscoveryFix"] = mode
            self.dedicated_at_its_spot()
            self.ride_out()
            self.assertEqual(self.room_moves(), [], mode)
            self.assertEqual(self.layers.created, 0, mode)
            self.assertEqual(self.ns["arrivalHopPhase"], 0, mode)
            self.assertEqual(self.lines("arrival discovery hop "), [], mode)
            self.assertEqual(self.engine.banners, [], mode)                             # no banner at the exit in 0, 1, 2
            self.assertEqual(self.core.world, self.own_world, mode)                     # the marker is not moved

    def test_no_start_room_no_trip_and_the_ride_still_lands(self):
        self.ns["StartRoomMarkerRef"] = None
        self.ride_out()
        self.assertEqual(self.room_moves(), [])
        self.assertEqual(self.engine.banners, [])
        self.assertEqual(self.lines("arrival discovery hop skipped "), ["arrival discovery hop skipped reason=no_start_room banner=not_at_exit"])
        self.assertEqual(self.layers.live, [])
        self.assertFalse(self.core.discovered)                                          # left for the game, as the build before
        self.assertEqual(self.core.script_calls, [])
        self.assertIn("hop=no_start_room hop_phase=4", self.lines("arrival discovery fix ")[0])

    def test_a_marker_the_game_will_not_move_means_no_trip(self):
        self.core.take_move = False                           # "still in its own world after the move"
        self.ride_out()
        self.assertEqual(self.room_moves(), [])
        self.assertEqual(self.lines("arrival discovery hop skipped "), ["arrival discovery hop skipped reason=core_marker_not_in_world banner=not_at_exit"])
        self.assertEqual(self.layers.live, [])
        self.assertEqual(self.engine.banners, [])

    def test_a_trip_that_never_reaches_the_room_gives_up_after_the_wait(self):
        self.ride_to_the_transfer()
        move_to = self.player.MoveTo
        self.player.MoveTo = lambda target, *a, **k: None if target is self.room_marker else move_to(target, *a, **k)
        self.tick(1.0)
        self.assertEqual(self.ns["arrivalHopPhase"], 1)
        self.tick(3.0)
        self.assertEqual(self.ns["arrivalHopPhase"], 1)       # still waiting
        self.assertEqual(self.stage, 30)
        self.tick(3.5)                                        # past ArrivalHopWait
        self.assertEqual(self.ns["arrivalHopPhase"], 4)
        self.assertEqual(self.lines("arrival discovery hop skipped "), ["arrival discovery hop skipped reason=stop_not_reached banner=not_at_exit"])
        self.tick()
        self.assertEqual(self.stage, 40)                      # the exit goes on from where the player stands
        self.assertEqual(self.failures_logged(), [])
        self.assertTrue(self.ns["RequestArrivalDiscovery"](self.player))
        self.assertEqual(self.layers.live, [])

    def test_the_room_without_3d_is_left_after_the_settle_time(self):
        self.ride_to_the_transfer()
        self.tick(1.0)
        self.player.loaded = False
        self.tick(0.5)
        self.assertEqual(self.ns["arrivalHopPhase"], 1)
        self.tick(1.6)                                        # past ArrivalHopSettle
        self.assertEqual(self.ns["arrivalHopPhase"], 2)
        self.assertEqual(self.moved_to()[-1], self.target)

    def test_a_failed_exit_ends_the_hold_and_frees_the_trip(self):
        self.ride_to_the_transfer()
        self.tick(1.0)
        self.assertEqual(self.ns["arrivalHopPhase"], 1)
        self.assertFalse(self.layers.discovery_allowed())
        self.ns["FailExit"]("test")
        self.assertTrue(self.layers.discovery_allowed())
        self.assertEqual(self.layers.live, [])
        self.assertEqual(self.ns["arrivalHopPhase"], 0)
        self.assertTrue(self.player.interior)
        self.assertEqual(self.player.cell, self.vault_cell)   # back on the vault's lift, not left in the start room
        self.assertEqual(self.engine.banners, [])

    def test_a_load_in_mid_ride_ends_the_hold(self):
        self.ride_to_the_transfer()
        self.tick(1.0)
        self.ns["RecoverPairedLiftOnLoad"](self.player)
        self.assertEqual(self.layers.live, [])
        self.assertEqual(self.ns["arrivalHopPhase"], 0)

    def test_a_later_ascent_makes_no_trip(self):
        self.stage = 200
        self.ride_to_the_transfer_at_stage_200()

    def ride_to_the_transfer_at_stage_200(self):
        self.ns["surfaceMovedAt"] = self.now
        self.ns["surfaceMoves"] = 1
        self.player.MoveTo(self.target, 0.0, 0.0, 0.0, True, False)
        self.ns["FinishSurface"](self.player)
        self.assertEqual(self.room_moves(), [])
        self.assertEqual(self.lines("arrival discovery hop skipped "), ["arrival discovery hop skipped reason=not_first_exit banner=not_at_exit"])
        self.assertEqual(self.layers.created, 0)

    def test_a_marker_left_at_its_merged_spot_by_an_earlier_run_gets_the_offset_once(self):
        """An exit that failed after the trip began, a save, a relaunch: the marker's saved position is already the
        merged one and the world it was moved into is gone. The target is still the written record position plus the
        offset, once: the same spot, the same banner."""
        self.core.world = object()                            # the arrival world of the earlier session
        self.core.pos = CORE_MERGED
        self.check_one_banner_at_the_landing()
        self.assertEqual(self.core.pos, CORE_MERGED)
        self.assertIn("core_moved=True core_pos=%s %s %s " % CORE_MERGED, self.lines("arrival discovery hop out ")[0])
        self.assertEqual(self.lines("arrival discovery hop skipped "), [])

    def test_a_marker_whose_live_position_is_anywhere_still_goes_to_the_written_spot(self):
        self.core.pos = (1234.0, -567.0, 8.0)                 # whatever another script or an old save left
        self.check_one_banner_at_the_landing()

    def test_a_world_made_again_on_the_way_back_is_logged(self):
        """If the trip makes the arrival world again, the marker is not in the new one: no banner at the exit, nothing
        marked, and the log says so (hop_same_world=False)."""
        self.ride_to_the_transfer()
        self.tick(1.0)
        self.target.world = object()                          # the way back lands in another instance
        self.exit_anchor.world = self.target.world
        n = 0
        while self.stage < 40 and n < 20:
            self.tick()
            n += 1
        self.assertEqual(self.stage, 40)
        self.assertTrue(self.ns["RequestArrivalDiscovery"](self.player))
        self.engine.tick()
        self.assertEqual(self.engine.banners, [])
        self.assertIn("same=False core_same_world=False", self.lines("arrival discovery hop back ")[0])
        self.assertIn("hop_same_world=False", self.lines("arrival discovery fix ")[0])
        self.assertEqual(self.core.script_calls, [])


class FixBRideInteriorListTests(FixBRideTests):
    """The same ride when the start room's own (disabled) marker replaces the list and the game forgets the world: the
    way back then lists the world again, with the marker in it."""

    INTERIOR_MARKERS_REPLACE = True

    def test_order_hold_then_marker_then_trip(self):
        self.ride_to_the_transfer()
        self.tick(1.0)
        self.assertEqual(self.engine.listed, [self.dedicated])
        self.assertEqual(self.engine.banners, [])
        self.tick()
        self.assertEqual(self.engine.listed, [self.core, self.far])  # listed again on the way back


def mutated(old, new, count=1):
    psc = read(PSC)
    if psc.count(old) != count:
        raise AssertionError("mutation target not found %d time(s): %s" % (count, old))
    return psc.replace(old, new)


class WithoutTheHold(FixBRideTests):
    """Mutation: without the input hold the game discovers the marker during the ride, under the black."""

    SOURCE = None

    @classmethod
    def setUpClass(cls):
        cls.SOURCE = mutated("    arrivalDiscoveryLayer.EnableLocationDiscovery(false)\n", "")

    def test_one_game_banner_at_the_landing_and_only_vault_111(self):
        self.ride_out()
        self.assertEqual(self.engine.banners, [("Vault 111 (core)", "ride")])           # too early: not what D-WORLD-22 asks


class WithoutTheMarkerMove(FixBRideTests):
    """Mutation: without putting the marker into the arrival world there is nothing to list and no trip is made."""

    @classmethod
    def setUpClass(cls):
        cls.SOURCE = mutated('        FO4SF_Placement.RelocateDiscoveryMarker(core, player, mx, my, mz, "arrival_hop_core_marker", LogName)\n', "")

    def test_one_game_banner_at_the_landing_and_only_vault_111(self):
        self.ride_out()
        self.assertEqual(self.engine.banners, [])
        self.assertEqual(self.room_moves(), [])


class WithoutTheTrip(FixBRideTests):
    """Mutation: the marker moved in and the hold released, but no trip: the game never lists the marker (the fault of
    the build before: a banner only after some later interior)."""

    @classmethod
    def setUpClass(cls):
        cls.SOURCE = mutated("    EnterStartRoom(player)                                   ; the new game's own move into FO4SF_StartRoomCell\n", "")

    def test_one_game_banner_at_the_landing_and_only_vault_111(self):
        self.ride_to_the_transfer()
        self.tick(1.0)
        self.tick(7.0)                                        # the wait runs out: the player never left
        self.tick()
        self.assertEqual(self.stage, 40)
        self.assertTrue(self.ns["RequestArrivalDiscovery"](self.player))
        self.engine.tick()
        self.assertEqual(self.engine.banners, [])


class WithTheDuplicateLeftOn(FixBRideTests):
    """Mutation: a dedicated marker left enabled is a second "Vault 111" the game can discover (in the room here)."""

    @classmethod
    def setUpClass(cls):
        cls.SOURCE = mutated("            dedicated.Disable(False)                         ; a ride on an earlier build enabled it: it would be a second banner\n",
                             "            dedicated.IsDisabled()\n")

    def test_a_dedicated_marker_enabled_by_an_earlier_ride_is_switched_off(self):
        self.dedicated.disabled = False
        self.ride_out()
        self.assertFalse(self.dedicated.disabled)             # the guard is gone: the duplicate stays a live marker


for _cls in (WithoutTheHold, WithoutTheMarkerMove, WithoutTheTrip, WithTheDuplicateLeftOn):
    # each mutation class runs its own test only, not the whole inherited set
    _keep = {n for n, v in vars(_cls).items() if n.startswith("test_")}
    for _name in [n for n in dir(_cls) if n.startswith("test_") and n not in _keep]:
        setattr(_cls, _name, None)
for _name in [n for n in dir(FixBRideTests) if n.startswith("test_") and n not in vars(FixBRideTests)]:
    setattr(FixBRideTests, _name, None)                       # the inherited exit tests run in their own file


class FixBSourceTests(unittest.TestCase):
    def setUp(self):
        self.psc = read(PSC)
        self.code = re.sub(r"\{[^}]*\}", "", self.psc)
        self.code = "\n".join(line.split(";")[0] for line in self.code.splitlines())

    def body(self, name):
        m = re.search(r"(?ms)^(?:[\w\[\]]+[ \t]+)?Function[ \t]+" + re.escape(name) + r"\(.*?^EndFunction\b", self.code)
        self.assertIsNotNone(m, name)
        return m.group(0)

    def test_the_modes(self):
        self.assertIn("int Property ArrivalDiscoveryFix = 3 Auto Const", self.psc)
        fix = self.body("ApplyArrivalDiscoveryFix")
        self.assertIn("if ArrivalDiscoveryFix <= 0", fix)                               # 0: the build before
        self.assertIn("if ArrivalDiscoveryFix == 2 && coreDone && dedicated != None", fix)   # 2 only: hide the duplicate
        self.assertIn("if ArrivalDiscoveryFix >= 3", fix)                               # 3 never sets flags here
        req = self.body("RequestArrivalDiscovery")
        self.assertLess(req.index("if ArrivalDiscoveryFix >= 3"), req.index("ResolveArrivalDiscoveryMarker()"))

    def test_mode_3_marks_nothing_by_script(self):
        for name in ("BeginArrivalDiscoveryHop", "ContinueArrivalDiscoveryHop", "NoteArrivalDiscoveryHopBack", "FinishArrivalDiscoveryByGame"):
            body = self.body(name)
            for call in ("SetMarkerDiscovered", "AddToMap", "Debug.Notification", "EnableFastTravel"):
                self.assertNotIn(call, body, name)

    def test_the_stop_is_our_start_room_and_never_the_map_markers_stop(self):
        """FO4SF_MapMarkers' first quest sends anyone standing in its stop back by its own anchor, every 2 s."""
        begin = self.body("BeginArrivalDiscoveryHop")
        self.assertIn("EnterStartRoom(player)", begin)        # the new game's own mover, already on the placement allowlist
        self.assertNotIn("player.MoveTo(", begin)
        self.assertIn("player.MoveTo(StartRoomMarkerRef, 0.0, 0.0, 0.0, False, False)", self.body("EnterStartRoom"))
        for name in ("BeginArrivalDiscoveryHop", "ContinueArrivalDiscoveryHop"):
            body = self.body(name)
            self.assertNotIn("HopMarker", body)
            self.assertNotIn("FO4SFMapMarkers.esm", body)
            self.assertNotIn("CallFunction", body)                                      # FO4SF_MapMarkers is not touched
        self.assertNotIn('"Reload"', self.code)

    def test_the_trip_sits_between_the_first_surface_move_and_the_position_set(self):
        fs = self.body("FinishSurface")
        wait = fs.index("if arrivalHopPhase == 1")
        timeout = fs.index('FailExit("lift_surface_timeout")')
        begin = fs.index("BeginArrivalDiscoveryHop(player, w)")
        loaded = fs.index("if !player.Is3DLoaded()")
        setpos = fs.index("FO4SF_Placement.SetPlayerMergedPosition(")
        note = fs.index("NoteArrivalDiscoveryHopBack(afterWorld)")
        self.assertLess(wait, timeout)                        # the trip's wait is never a surface timeout or a missed move
        self.assertLess(wait, fs.index("if player.IsInInterior()"))
        self.assertLess(loaded, begin)                        # outdoors with the 3D in before the trip begins
        self.assertLess(begin, setpos)
        self.assertLess(fs.index("arrivalWorld = afterWorld"), note)
        self.assertLess(note, fs.index("AdvanceTo(40)"))      # CheckLanding (stage 40) never sees the player indoors

    def test_the_dedicated_marker_is_left_alone_in_mode_3(self):
        self.assertIn("ArrivalDiscoveryId == 0 || ArrivalDiscoveryFix >= 3", self.body("PrepareArrivalMarkerDuringRide"))
        self.assertIn("arrivalWorld == None || ArrivalDiscoveryFix >= 3", self.body("PreAttachArrivalMarker"))

    def test_every_way_out_of_a_ride_ends_the_hold(self):
        for name in ("FailExit", "FailPairedLift", "RecoverPairedLiftOnLoad"):
            self.assertIn("ResetArrivalDiscoveryHop(", self.body(name), name)
        self.assertIn('ReleaseArrivalDiscoveryInput("landing")', self.body("FinishArrivalDiscoveryByGame"))
        self.assertIn('ReleaseArrivalDiscoveryInput("h00_skip")', self.body("RequestArrivalDiscovery"))

    def test_the_marker_target_is_the_written_record_position(self):
        begin = self.body("BeginArrivalDiscoveryHop")
        self.assertIn("FO4SF_Placement.ToMergedX(FallbackX, MergeOffsetX)", begin)
        self.assertIn("FO4SF_Placement.ToMergedY(FallbackY, MergeOffsetY)", begin)
        self.assertIn("float mz = FallbackZ", begin)
        target = begin[:begin.index("RelocateDiscoveryMarker(")]
        self.assertNotIn("GetPosition", target)               # the live position never feeds the target

    def test_the_ride_marker_helpers_do_nothing_in_mode_3(self):
        funcs = ("PrepareArrivalMarkerDuringRide", "PreAttachArrivalMarker", "ResolveArrivalDiscoveryMarker")
        dedicated = Marker("Vault 111 (dedicated)", None, (0.0, 0.0, -10.0), 14.0, disabled=True)
        world = object()
        player = Reference(world, (-1200.0, -2700.0, 100.0))
        ns = dict(
            h00SkipDiscovery=False, rideMarkerPrepared=False, discoveryMarkerMoved=False, arrivalWorld=world,
            ArrivalDiscoveryId=DEDICATED_ID, ArrivalDiscoveryPlugin="FO4SFNewGame.esm", ArrivalDiscoveryFix=3,
            CorePlugin="FO4TerrainCore.esm", ExitAnchorId=CORE_ID, FallbackX=-10.0, FallbackY=-20.0, FallbackZ=95.0,
            MergeOffsetX=-1200.0, MergeOffsetY=-2700.0, LogName="fo4sf_newgame", Trace=lambda *_: None,
            Game=type("G", (), {"GetFormFromFile": staticmethod(lambda *_: dedicated)})(),
        )
        exec(compile(translated_functions(self.psc, funcs, "rideMarkerPrepared, discoveryMarkerMoved"), PSC, "exec"), ns)
        ns["PrepareArrivalMarkerDuringRide"]()
        ns["PreAttachArrivalMarker"](player)
        self.assertTrue(dedicated.disabled)
        self.assertEqual(dedicated.enables, [])
        self.assertEqual(dedicated.moveto_calls, [])
        ns["ArrivalDiscoveryFix"] = 1                         # the older modes still prepare it
        ns["PrepareArrivalMarkerDuringRide"]()
        self.assertFalse(dedicated.disabled)


if __name__ == "__main__":
    unittest.main()

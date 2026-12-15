"""Map markers after the owner's run of 13 Dec 2026, 18:03 (fix1, world lane; scripts/mapmarkers/PARITY.md).

What that run showed, as synthetic cases:
  1. Concord's marker stayed undiscovered with the player 2 m from it and the museum's at 2.4 m: both were moved into
     the world after the ride's hidden trip had listed the world's markers;
  2. about 300 markers were moved in while the new game's ride was still landing;
  3. three script errors a session: AddToMap and MoveTo on the landing spot's pad, trigger and heading (not map
     markers), and a cell id read while a load door was moving the player.

The production Papyrus bodies run through tests/psc_mini.py. The game's side is the stand-in of
tests/test_trace_world_markers.py (a list rebuilt at interior entry, discovery by radius) plus references that raise
where the game logged an error. The stand-in is not the game.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import psc_mini  # noqa: E402
import test_trace_world_markers as tw  # noqa: E402

OFFSET = tw.OFFSET
CONCORD = (-860.0, 1040.0, 89.0)                             # synthetic written (local) positions, metres: two places
MUSEUM = (-815.0, 1005.0, 90.0)                              # about 170 m and 230 m from the middle of the opening walk
FAR_PLACE = (300.0, -900.0, 10.0)                            # and one far outside it
PAD_BASE = object()
PAD_ID = 0x007145
QUEST_ID = 0x11000800


def script():
    return psc_mini.read_script("mapmarkers", "FO4SF_MapMarkers.psc")


def has(text, name):
    return "Function " + name + "(" in text


class Ref(tw.Ref):
    def __init__(self, fid, pos, name="", is_marker=True, movable=True, base=None):
        super().__init__(fid, pos, name=name)
        self.is_marker, self.movable, self.base, self.added = is_marker, movable, base, 0

    def GetBaseObject(self): return self.base
    def IsDisabled(self): return not self.enabled

    def AddToMap(self, travel=False):
        if not self.is_marker:
            raise RuntimeError("AddToMap on a reference that is not a map marker: " + self.name)
        self.added += 1
        super().AddToMap(travel)

    def MoveTo(self, target, dx=0.0, dy=0.0, dz=0.0, match=True, rot=False):
        if not self.movable:
            raise RuntimeError("cannot be moved: " + self.name)
        super().MoveTo(target, dx, dy, dz, match, rot)


class DeadCell:
    def GetFormID(self):
        raise RuntimeError("Unable to call GetFormID - no native object bound to the script object")


class LiveCell:
    def GetFormID(self): return 0x04000000


class QuestObject:
    """What `Game.GetForm(id + k) as FO4SF_MapMarkers` and `Self` are to the script: an object with its functions."""

    def __init__(self, ns):
        self.ns = ns

    def PlaceArrivalNear(self, *args):
        return self.ns["PlaceArrivalNear"](*args)

    def PrepareKnownUndiscoveredSingle(self):
        return self.ns["PrepareKnownUndiscoveredSingle"]()


class World:
    """One plugin: its quests in a row from QUEST_ID, one player, one clock, one log."""

    def __init__(self, marker_lists, **over):
        self.player = tw.Ref(0x14, (0.0, 0.0, 0.0), world=None)
        self.player.interior = True
        self.cell = LiveCell()
        self.player.GetParentCell = lambda: self.cell
        self.log, self.timers, self.clock = [], [], [100.0]
        self.new_game = {"installed": True, "stage": 200, "reads": 0}
        self.door = {"busy": False}
        self.quests = []
        text = script()
        world = self

        class Game:
            @staticmethod
            def GetPlayer(): return world.player

            @staticmethod
            def GetForm(fid):
                if fid == PAD_ID:
                    return PAD_BASE
                k = fid - QUEST_ID
                return QuestObject(world.quests[k]) if 0 <= k < len(world.quests) else None

            @staticmethod
            def IsPluginInstalled(name):
                return name == "FO4SFMission.esm" or world.new_game["installed"]

            @staticmethod
            def GetFormFromFile(fid, plugin):
                if (fid, plugin) == (0x000800, "FO4SFNewGame.esm"):
                    return world
                if (fid, plugin) == (0x000BDE, "FO4SFMission.esm"):
                    return world
                return None

        for k, markers in enumerate(marker_lists):
            ns = {
                "Markers": markers, "LocalX": [m.x for m in markers], "LocalY": [m.y for m in markers],
                "LocalZ": [m.z for m in markers], "MergeOffsetX": OFFSET[0], "MergeOffsetY": OFFSET[1],
                "Tolerance": 5.0, "ZTolerance": 0.05, "SameWorld": 100000.0,
                "MinX": -4400.0, "MaxX": 2000.0, "MinY": -5900.0, "MaxY": 500.0,
                "ArrivalSetIdA": 0x0A775A, "ArrivalSetIdB": 0x0A7759, "ArrivalWatchSeconds": 90.0,
                "ArrivalWatchInterval": 0.1, "arrivalIdxA": -1, "arrivalIdxB": -1, "arrivalResolved": False,
                "arrivalWatch": False, "arrivalRefused": False, "arrivalWatchAt": 0.0,
                "ArrivalNearX": -2200.0, "ArrivalNearY": -1560.0, "ArrivalNearRadius": 600.0,
                "ArrivalLeaveId": 0x0A775B, "LandingPadID": PAD_ID, "landingLooked": False, "landingAt": 0,
                "NewGamePlugin": "FO4SFNewGame.esm", "NewGameQuestId": 0x000800, "ArrivalStageFrom": 30,
                "ArrivalStageDone": 200, "ArrivalDeferMax": 90.0, "deferDone": False, "deferring": False,
                "deferAt": 0.0, "newGameLooked": False, "newGameQuest": None,
                "LoadDoorPlugin": "FO4SFMission.esm", "LoadDoorQuestId": 0x000BDE, "loadDoorLooked": False,
                "loadDoorCtl": None, "borderSkipLogged": False,
                "refused": [False] * 128, "moves": 0, "MaxMoves": 40, "late": False, "seenWorld": None,
                "enteredAt": 0.0, "heldEntry": False, "suppressNextDarkHold": False, "holding": False,
                "settledWorld": None, "HopMarker": None, "HoldDark": False, "BorderSignal": True, "hops": 0,
                "HopLimit": 1, "ourWorld": None, "HoldWindow": 15.0, "border": -1, "lastRealTime": 0.0,
                "LogName": "fo4sf_map",
                "Trace": self.log.append, "Release": lambda why: None, "NewSession": lambda: False,
                "ResetBudget": lambda: None, "ShowLanding": lambda: None, "HoldCheck": lambda *a: None,
                "Probe": lambda player: True, "Reload": lambda player, w: None, "Hold": lambda: None,
                "SignalQuest": (lambda low: (lambda: low == 0))(k),
                "GetFormID": (lambda low: (lambda: QUEST_ID + low))(k),
                "StartTimer": lambda seconds, timer_id: self.timers.append((seconds, timer_id)),
                "Utility": type("U", (), {"GetCurrentRealTime": staticmethod(lambda: self.clock[0])}),
                "Debug": type("D", (), {"OpenUserLog": staticmethod(lambda name: None)}),
                "Game": Game,
            }
            ns.update(over)
            ns["Self"] = QuestObject(ns)
            names = ["SuppressArrivalDarkHold", "ArmArrivalSet", "ArrivalWatchTick", "ResolveArrivalSet",
                     "PlaceArrivalSet", "PlaceArrivalOne", "Place", "Border", "PrepareKnownUndiscoveredSingle",
                     "PrepareKnownUndiscoveredAll"]
            names += [n for n in ("PlaceArrivalNearAll", "PlaceArrivalNear", "IsRefused", "LandingAt",
                                  "IsMapMarkerEntry", "LoadDoorBusy", "ArrivalDefers") if has(text, n)]
            psc_mini.load(text, names, ns)
            self.quests.append(ns)

    # the new game's quest and the load doors' controller, as the script reaches them
    def GetStage(self):
        self.new_game["reads"] += 1
        return self.new_game["stage"]

    def CastAs(self, name):
        return self if name == "FO4SF_LoadDoorQuest" else None

    def CallFunction(self, name, args):
        return self.door["busy"] if name == "IsBusy" else None

    def outdoors(self, pos, world="runtime"):
        self.player.interior, self.player.world = False, world
        self.player.x, self.player.y, self.player.z = pos


def opening_walk():
    rr = Ref(0x040A7759, tw.RED_ROCKET, name="Red Rocket")
    sanct = Ref(0x040A775A, tw.SANCTUARY, name="Sanctuary Hills")
    v111 = Ref(0x040A775B, tw.VAULT111, name="Vault 111")
    concord = Ref(0x040A775C, CONCORD, name="Concord")
    museum = Ref(0x110009EC, MUSEUM, name="Museum of Freedom")
    far = Ref(0x110009ED, FAR_PLACE, name="A far place")
    return World([[rr, sanct, v111, concord], [museum, far]]), (rr, sanct, v111, concord, museum, far)


class ArrivalNearTests(unittest.TestCase):
    def test_concord_and_the_museum_are_in_the_world_before_the_trip_and_discover_on_foot(self):
        world, (rr, sanct, v111, concord, museum, far) = opening_walk()
        first = world.quests[0]
        engine = tw.Engine([rr, sanct, v111, concord, museum, far])
        first["SuppressArrivalDarkHold"]()                     # the ride is about to surface
        world.outdoors(tw.EXIT_ANCHOR)
        first["ArrivalWatchTick"]()
        self.assertEqual([m.world for m in (rr, sanct, concord, museum)], ["runtime"] * 4)
        self.assertEqual((concord.x, concord.y), (CONCORD[0] + OFFSET[0], CONCORD[1] + OFFSET[1]))
        self.assertEqual((museum.x, museum.y), (MUSEUM[0] + OFFSET[0], MUSEUM[1] + OFFSET[1]))
        self.assertEqual((v111.world, v111.moves), ("core", 0))     # the new game's own marker is never touched
        self.assertEqual((far.world, far.moves), ("core", 0))       # and nothing outside the radius
        self.assertTrue(any("arrival near: moved=2 quests=2 stopped=False" in line for line in world.log), world.log)
        engine.enter_interior(world.player)                    # the ride's hidden trip: the world's markers are listed
        engine.leave_interior(world.player, "runtime", tw.merged(tw.EXIT_SPOT))
        engine.walk(world.player, (CONCORD[0] + OFFSET[0] + 2.0, CONCORD[1] + OFFSET[1], CONCORD[2]))
        engine.walk(world.player, (MUSEUM[0] + OFFSET[0] + 2.4, MUSEUM[1] + OFFSET[1], MUSEUM[2]))
        self.assertEqual(engine.banners, ["Concord", "Museum of Freedom"])
        self.assertFalse(any(m.discovered_by_script for m in (concord, museum)))

    def test_the_second_call_on_the_way_back_moves_nothing(self):
        world, (rr, sanct, v111, concord, museum, far) = opening_walk()
        first = world.quests[0]
        first["SuppressArrivalDarkHold"]()
        world.outdoors(tw.EXIT_ANCHOR)
        first["ArrivalWatchTick"]()
        before = [m.moves for m in (rr, sanct, v111, concord, museum, far)]
        first["SuppressArrivalDarkHold"]()
        first["ArrivalWatchTick"]()
        self.assertEqual([m.moves for m in (rr, sanct, v111, concord, museum, far)], before)
        self.assertTrue(any("arrival near: moved=0" in line for line in world.log))

    def test_it_stops_the_moment_the_player_has_left(self):
        world, (rr, sanct, v111, concord, museum, far) = opening_walk()
        first = world.quests[0]
        plain = concord.MoveTo

        def move_and_leave(*args):
            plain(*args)
            world.player.interior = True                       # the trip to the start room begins right here
        concord.MoveTo = move_and_leave
        world.outdoors(tw.EXIT_ANCHOR)
        got = first["PlaceArrivalNearAll"](world.player)
        self.assertEqual(museum.moves, 0)                      # the next quest's share is not started
        self.assertEqual(got, 2)                               # Red Rocket and Sanctuary went in before Concord's move
        self.assertTrue(any("stopped=True" in line for line in world.log), world.log)

    def test_radius_zero_switches_it_off_and_only_the_first_quest_runs_it(self):
        world, refs = opening_walk()
        world.quests[0]["ArrivalNearRadius"] = 0.0
        world.outdoors(tw.EXIT_ANCHOR)
        world.quests[0]["PlaceArrivalSet"](world.player)
        self.assertEqual((refs[3].moves, refs[4].moves), (0, 0))
        world, refs = opening_walk()
        world.outdoors(tw.EXIT_ANCHOR)
        world.quests[1]["PlaceArrivalSet"](world.player)       # a later quest asked directly: its own share only never
        self.assertEqual((refs[3].moves, refs[4].moves), (0, 0))


def landing_quest():
    m0 = Ref(0x04000000, (-900.0, 1100.0, 50.0), name="A place")
    pad = Ref(0x110008F0, (441.0, 4907.0, 20.0), name="pad", is_marker=False, movable=False, base=PAD_BASE)
    trigger = Ref(0x110008F1, (441.0, 4907.0, 20.0), name="trigger", is_marker=False)
    marker = Ref(0x110008F2, (441.0, 4907.0, 20.0), name="Red Rocket North landing")
    heading = Ref(0x110008F3, (441.0, 4907.0, 20.0), name="heading", is_marker=False)
    return [m0, pad, trigger, marker, heading]


class LandingRefsTests(unittest.TestCase):
    def test_the_map_setup_adds_only_map_markers(self):
        """13 Dec, Papyrus log 18:05:15: three errors from AddToMap on the pad, the trigger and the heading."""
        refs = landing_quest()
        world = World([refs])
        self.assertEqual(world.quests[0]["PrepareKnownUndiscoveredSingle"](), 2)
        self.assertEqual([r.added for r in refs], [0, 0, 0, 0, 0])   # fix3b: counted and enabled, never added
        self.assertEqual(sum("prepare: skipped 3 landing references" in line for line in world.log), 1)

    def test_a_quest_without_the_landing_spot_counts_every_marker(self):
        world, refs = opening_walk()
        self.assertEqual(world.quests[0]["PrepareKnownUndiscoveredSingle"](), 4)
        self.assertFalse(any("prepare: skipped" in line for line in world.log))
        self.assertEqual(sum(r.added for r in refs), 0)

    def test_the_new_games_map_setup_tells_the_player_about_no_place(self):
        """Owner's run of 14 Dec: every place was on the map at a new game. D-MAP note: a place shows only when
        discovered, told about, or through the perk. The setup the new game queues must enable, not reveal."""
        world, refs = opening_walk()
        for r in refs:
            r.enabled = False
        self.assertEqual(world.quests[0]["PrepareKnownUndiscoveredAll"](), len(refs))
        self.assertEqual(sum(r.added for r in refs), 0)
        self.assertTrue(all(r.enabled for r in refs))
        self.assertEqual(sum("prepare_all done count=6" in line for line in world.log), 1)

    def test_the_script_adds_to_the_map_only_in_the_silent_discovery(self):
        calls = [line.strip() for line in script().splitlines()
                 if ".AddToMap(" in line and not line.strip().startswith((";", "{"))]
        self.assertEqual(calls, ["target.AddToMap(True)"])

    def test_place_never_asks_the_game_to_move_the_pad(self):
        """13 Dec, Papyrus log 18:08:54: "cannot be moved" from MoveTo on the pad, every session."""
        refs = landing_quest()
        world = World([refs])
        world.outdoors(tw.merged(tw.EXIT_SPOT))
        world.quests[0]["Place"](world.player)                 # the pad's MoveTo raises in this stand-in
        world.quests[0]["Place"](world.player)
        self.assertEqual([r.world for r in refs], ["runtime", "core", "runtime", "runtime", "runtime"])
        self.assertEqual(sum("landing pad 1:" in line for line in world.log), 1)


class ArrivalDeferTests(unittest.TestCase):
    def placing(self, **new_game):
        world, refs = opening_walk()
        world.new_game.update(new_game)
        world.outdoors(tw.merged(tw.EXIT_SPOT))
        return world, refs

    def moved(self, refs):
        return sum(r.world == "runtime" for r in refs)

    def test_nothing_is_moved_in_while_the_ride_lands_and_everything_after(self):
        world, refs = self.placing(stage=40)
        for _ in range(3):
            for quest in world.quests:
                quest["Place"](world.player)
        self.assertEqual(self.moved(refs), 0)
        self.assertEqual(sum("place deferred: new game arrival stage=40" in line for line in world.log), 2)   # one a quest
        world.new_game["stage"] = 200
        world.clock[0] += 17.0
        for quest in world.quests:
            quest["Place"](world.player)
        self.assertEqual(self.moved(refs), 6)
        self.assertEqual(sum("place resumes: why=stage" in line for line in world.log), 2)
        reads = world.new_game["reads"]
        for quest in world.quests:
            quest["Place"](world.player)
        self.assertEqual(world.new_game["reads"], reads)       # landed: the stage is not read again

    def test_the_hold_has_a_safety_timer(self):
        world, refs = self.placing(stage=40)
        world.quests[0]["Place"](world.player)
        world.clock[0] += 89.0
        world.quests[0]["Place"](world.player)
        self.assertEqual(self.moved(refs), 0)
        world.clock[0] += 2.0
        world.quests[0]["Place"](world.player)
        self.assertEqual(self.moved(refs), 4)
        self.assertEqual(sum("place resumes: why=safety_timer" in line for line in world.log), 1)

    def test_no_wait_before_the_lift_without_the_new_game_or_when_switched_off(self):
        for over, new_game in (({}, {"stage": 20}), ({}, {"installed": False, "stage": 40}),
                               ({"ArrivalDeferMax": 0.0}, {"stage": 40})):
            world, refs = opening_walk()
            for quest in world.quests:
                quest.update(over)
            world.new_game.update(new_game)
            world.outdoors(tw.merged(tw.EXIT_SPOT))
            world.quests[0]["Place"](world.player)
            self.assertEqual(self.moved(refs), 4, (over, new_game))
            self.assertFalse(any("place deferred" in line for line in world.log))


class BorderTests(unittest.TestCase):
    def border(self):
        m0 = Ref(0x04000000, (-900.0, 1100.0, 50.0), name="A place")
        world = World([[m0]])
        world.outdoors(tw.merged(tw.EXIT_SPOT))
        world.cell = LiveCell()
        world.player.GetParentCell = lambda: world.cell
        return world

    def test_the_cell_is_not_read_while_a_door_moves_the_player(self):
        """13 Dec, Papyrus log 18:13:22: GetFormID on a dead cell, in the second step of the roof door's move."""
        world = self.border()
        first = world.quests[0]
        first["Border"](world.player)
        self.assertEqual(first["border"], 0)                   # in our world: border=off
        world.cell, world.door["busy"] = DeadCell(), True
        first["Border"](world.player)                          # raises on the code before fix1
        first["Border"](world.player)
        self.assertEqual(first["border"], 0)                   # the state is kept
        self.assertEqual(sum("border check skipped" in line for line in world.log), 1)
        world.cell, world.door["busy"] = LiveCell(), False
        first["Border"](world.player)
        self.assertEqual(first["border"], 0)

    def test_nor_while_the_players_body_is_not_loaded(self):
        world = self.border()
        world.cell, world.player.loaded = DeadCell(), False
        world.quests[0]["Border"](world.player)
        self.assertEqual(world.quests[0]["border"], -1)


class MoveLinesTests(unittest.TestCase):
    def test_every_move_of_the_player_has_a_line_before_it(self):
        text = script()
        reload_body = psc_mini.function_text(text, "Reload")[1]
        back = psc_mini.function_text(text, "ComeBack")[1]
        self.assertLess(reload_body.index("player_move by=mapmarkers_reload kind=MoveTo"),
                        reload_body.index("player.MoveTo(HopMarker)"))
        self.assertLess(back.index("player_move by=mapmarkers_comeback kind=MoveTo"), back.index("player.MoveTo(anchor"))
        self.assertLess(back.index("player_move by=mapmarkers_comeback kind=SetPosition"),
                        back.index("player.SetPosition(hopX"))
        self.assertEqual(text.count("player.MoveTo(") + text.count("player.SetPosition("), 3)


if __name__ == "__main__":
    unittest.main()

Scriptname FO4SF_NewGameQuest extends Quest
{A Fallout 4 new game in Starfield (fo4-to-starfield, docs/newgame/vault111-start.md): this quest is Starfield's startup
 quest (the plugin overrides the DefaultObject StartupQuest_DO, Starfield.esm 00562D, which names MQ101 in vanilla). On
 a NEW game it moves the player in front of their cryo pod in the converted Vault 111 (FO4Port.esm) during the first
 load, fades the screen in once the vault has loaded, holds off Starfield's start quests, opens the cog door from its
 console, and takes the player up the elevator onto the Commonwealth at Fallout 4's surface arrival. Every step and a
 status line every 5 s go to the user log "fo4sf_newgame" (My Games\Starfield\Logs\Script\User\fo4sf_newgame.0.log).
 Stages are the published contract (NG-14) other scripts and mods may listen to; make_newgame.py STAGE_CONTRACT lists
 the same numbers with the same meanings (tests/test_newgame.py) and the doc's stage table explains them:
   0 started: as Starfield's startup quest, the guard, the move into the vault and the hold-off
   1 stood down: not a new game, or no move into the vault (Starfield's opening is asked to start if the game still loads)
   5 mode chosen: start mode and survival choice stored
   10 in the vault: the player stands at their pod
   15 pod exited: safe spawn or cryopod exit hook complete
   20 looks done: character creation closed, or LooksWait passed
   30 cog door opened: from its console
   40 on the surface: the elevator ride is over
   200 complete: landed, or put on the fallback spot
   210 warfare complete: landed at the faction start spot}
; KEEP EVERY DOC COMMENT AND STRING OF THIS SCRIPT SHORT: tests/test_papyrus_strings.py holds each at or under 3,072.
; newgame_v11 crashed the game while it loaded its data files, before the main menu, on every launch (29 to 31 Oct
; 2026), and v10 did not: the crash dump's register held this script's doc comment bytes 4,096 to 4,103, from a doc
; comment of 4,196 bytes (v10's was 2,745). So Starfield's script loader copies a doc comment into a 4 KB buffer and
; a longer one overwrites what follows it (supported hypothesis, from that dump). The notes below are ";" comments,
; which the compiler leaves out of the .pex. Name calls in them in words, with no opening bracket after the name:
; tests/test_newgame.py counts the calls in this file's text, these notes included.
;
; Why the start must move the player itself (records, PC 21 Oct; the three runs of 28 Oct): the startup quest is what
; moves the player into the game. MQ101's stage 0 picks its start by the GLOB MQ101Debug and the matching entry's
; fragment does the move (the intro's: MoveTo CharGenStartMarker, then WaitFor3dLoad); a value no entry matches moves
; nobody, and the new game never left its loading screen (run 2). Roleplayers' Alternate Start, the open-source mod that
; also replaces StartupQuest_DO, moves the player from its startup quest's OnQuestStarted (Game.FastTravel) and, once
; its start cell has loaded, calls FadeOutGame with (False, True, 0.0, 0.1, False) (";finishes main menu loading"). In
; run 2 our quest, start-game enabled then, never got its OnQuestInit while the version alias's OnInit did, so
; OnQuestInit waits for that first load (supported hypothesis); the start therefore runs from OnQuestStarted, with
; OnQuestInit as a second route, once, from whichever comes first (Begin). A start that finds no new game (a New Game+)
; or cannot move the player at all stands down and, when either of its readings says the game is still loading (the
; player's 3D not in, or no parent cell yet), first asks Starfield's opening to start (HandBack, which waits for
; nothing), so that its stage 0 moves the player and the first load does not wait on a move nobody makes (unverified:
; whether MQ101 started by a script during that load starts up then and moves the player). The temporary-anchor mode,
; whose centering during that load is unverified and hands nothing back when it moves nobody, is built only on request
; since newgame_v11 (the writer's --allow-temporary-anchor).
;
; MQ101 never runs, so the plugin overrides no MQ101Debug: right after the hold-off's first pass the quest writes
; DebugAfterHold (two, the value the main quests' developer skip-start stages write) into the global itself, which opens
; PEO_SustenanceAllowed, whose normal route (MQ101 stage 310) is never reached. The guard logs the value the game read
; (the "guard" line) and the write logs its own line ("mq101debug written").
;
; The places come from other plugins by their plugin-local form ids (the FO4SF_LoadDoor contract): this plugin has no
; master but Starfield.esm, so a rebuilt port or core never needs this plugin rebuilt while those ids stay (stable ids).
; The vault anchor has two modes (AnchorTemporary): a persistent reference, which resolves before the vault loads, or the
; temporary COC marker, which the script must load the cell for (Debug.CenterOnCell) before the same MoveTo (on request
; only since newgame_v11, see above).

GlobalVariable Property GameDaysPassed Auto Const Mandatory
{Starfield.esm 000039 (the record's value is 0; in game it reads about 0.3335 one second into a new game, the 8:00 clock,
 28 Oct). Part of the new-game guard (IsNewGame).}

Quest Property Opening Auto Const Mandatory
{Starfield's MQ101, the opening StartupQuest_DO names in vanilla. With the override nothing starts it on a New Game: the
 guard line logs its stage and whether it runs (0 and false expected), and HandBack asks it to start when our start
 stands down while the game is still loading, so that its stage 0 moves the player as it would have without this
 plugin (unverified: no run has stood down during the first load yet).}

GlobalVariable Property DebugGlobal Auto Const Mandatory
{Starfield's MQ101Debug (Starfield.esm 0A7D31). MQ101's stage 0 has 12 log entries, ten of whose conditions read it
 (records, PC 21 Oct): 0 is the normal intro (entry 2); 1 and 3 to 10 are developer starts; entry 0 is the NG+ start
 (PlayerUnityTimesEntered >= 1, whatever the global holds); entry 11 has no condition and only ghosts Lin, Heller and
 Barrett. Each matching entry's fragment moves the player into the game (entry 2:
 moves PlayerREF to CharGenStartMarker and waits for its 3D; entry 10: SetStage 210 and 250, the pirate fight the first
 build's override of 10 sent the owner to, run 1 of 28 Oct). A value no entry matches (the second build's 2) moves
 nobody, so Starfield's first load never completes (run 2 of 28 Oct). The plugin overrides the record no more; this
 property is read for the guard line and written after the hold-off's first pass, and HandBack never follows a write.}
int Property DebugAfterHold = 2 Auto Const
{Written into DebugGlobal with SetValueInt (the call MQ102's own fragment makes) right after hold-off pass 1, once the
 player has been moved; 0 writes nothing (the writer's --debug-after-hold). 2 is the value the main quests' developer
 skip-start fragments write (MQ102 to MQ305, FFLodge01, City_NA_Viewport02; each then jumps MQ101 to its end, 1800 and
 1810 or 2000; fragment sources, PC 19 Oct);
 a normally finished intro leaves the global at 0. It matches no start entry and opens PEO_SustenanceAllowed's
 "MQ101Debug != 0", whose normal route (MQ101 stage 310 done) is never reached when MQ101 never runs (records, PC 21
 Oct): the owner's decision NG-2 (we set it ourselves). Only after the move: a hand back to MQ101 must find the global
 as the game left it, or its stage 0 would match no entry.}

Quest[] Property HoldOff Auto Const Mandatory
{Starfield start quests stopped on a new game (the writer's --hold list, default MQ00, MQ101, MQ101PostQuest and
 MQ_TutorialQuest_Misc04: the main-quest start, the opening, and the two its stop starts; SQ_ENV, S13 row 2b; then
 S13 row 5's groups, the writer's HoldCompanions, HoldAudioTutorials, HoldCityFaction, HoldGenericDialogue,
 HoldActivities, HoldRadiant, HoldShips and HoldSystem lists, named with their ids in docs/newgame/vault111-start.md
 sections 4e to 4i). Walked twice: in the start,
 right after the move, and again once the vault has loaded, for a quest that started meanwhile (MQ00 is start-game
 enabled, and whether it starts before our start is unverified) and for what MQ101's stage 9000 starts if something had
 started MQ101. Each is stopped only if it runs; each stop is logged with its pass.}

CustomEvent LiftPairArrived

Message Property ExitMessage Auto Const Mandatory
{The elevator prompt (FO4SFNewGame.esm 0x801): 0 Continue, 1 S.P.E.C.I.A.L., 2 Stay.}

Message Property ExitNeedAttrMsg Auto Const
{H00(b) modal notice (FO4SFNewGame.esm 0x81F): shown when Continue is picked before S.P.E.C.I.A.L. is confirmed.}

Message Property ExitFallbackMessage Auto Const Mandatory
{The lift fallback prompt (FO4SFNewGame.esm 0x81A): 0 Go up to the Commonwealth, 1 Retry lift.}

Message Property ReturnMessage Auto Const Mandatory
{The surface lift pad return prompt (FO4SFNewGame.esm 0x80B): button 0 rides back down to Vault 111, button 1 stays.}

Message Property ModePickMsg Auto Const Mandatory
{S4 Box 1 (0x806): 0 Story, 1 Warfare.}
Message Property StoryLineMsg Auto Const
{N2 Story choice (0x81E): available story campaigns from start_places.json.}
Message Property SurvivalPickMsg Auto Const Mandatory
{S4 Box 2 (0x807): 0 Survival: No, 1 Survival: Yes.}
Message Property WarfareDiffMsg Auto Const Mandatory
{S4 Box 3 (0x808): 0..3 starting difficulty.}
Message Property WarfareGroupMsg Auto Const Mandatory
{S4 Box 4 (0x809): starting Warfare faction.}
Message Property WarfareSpotMsg Auto Const Mandatory
{S4 Box 5 (0x80A): starting Warfare deployment spot.}
Message Property StartPickMsg Auto Const
{N2 pre-world appearance prompt (0x802): 0 Use preset look, 1 Create character.}
Message Property NoPipboyMsg Auto Const Mandatory
{X2 / A16 (0x817): shown when activating the Vault 111 console before picking up the Pip-Boy.}
; ---- pip-exit lane (13 Dec 2026): scripted holds. No hold depends on a mission stage (D-WORLD-21); every hold has a
; ---- safety timer (timer 11) and is dropped on a load. Times are Fallout 4's, from the 13 Dec reference run (PARITY.md).
float Property PipboyPickupHold = 2.0 Auto Const
{Seconds the player is held after the pickup before the first open is asked for. Stand-in for Fallout 4's hand animation.}
float Property PipboyFirstOpenWait = 12.0 Auto Const
{Seconds to wait for the Pip-Boy menu to open after the plugin TOOK the script's request. fix1: 12, was 6: Fallout 4's
 boot film runs 8.5 s and whether our menu reports "open" at the film's start or its end is not known yet.}
float Property PipboyCloseSettle = 1.0 Auto Const
{Seconds a close must last before it counts as the first close (the boot film closes and reopens the menu).}
float Property PipboyPickupSafety = 150.0 Auto Const
{Safety timer: the pickup hold never outlives this many seconds.}
string Property PipboyMenuName = "FO4SF_PipboyMenu" Auto Const
{The Pip-Boy plugin's menu name, watched for the first open and the first close.}
int Property PipboyOpenRequestId = 0x000869 Auto Const
{HOOK pipboy-plugin-request: form id of the global the Pip-Boy plugin watches for script requests. 0 = no such route.
 fix1 integration: FO4SF_PipboyOpenRequest in FO4SFCoreValues.esm, bound here by its id (no plugin row needed).}
string Property PipboyOpenRequestPlugin = "FO4SFCoreValues.esm" Auto Const
GlobalVariable Property PipboyRequestGlobal Auto Const
{fix1 HOOK pipboy-plugin-request, the preferred binding: the global the Pip-Boy plugin polls for script requests and
 sets back to 0 when it takes one (2 = boot film and open on STAT, 3 = the door console's two lines on the glass).
 None = not bound; PipboyOpenRequestId is tried next; with neither there is no route and the callers fall back.}
GlobalVariable Property PipboyKeyHoldGlobal Auto Const
{fix1 HOOK pipboy-plugin-key-hold: the global the Pip-Boy plugin reads as "a scripted scene holds the player" (1 while
 one of our holds runs, 0 otherwise). None = not bound; PipboyKeyHoldId is tried next.}
int Property PipboyKeyHoldId = 0x00086A Auto Const
{fix1: form id of that global in PipboyOpenRequestPlugin. 0 = not bound. fix1 integration: FO4SF_PipboyKeyHold.}
float Property PipboyKeyHoldRefresh = 24.0 Auto Const
{fix1 integration: the plugin gives its keys back 30 s after it first read the hold, whatever the script does, and
 starts counting again only after it has read 0. Our lift hold runs about 36 s and the pickup up to 150 s. So a hold
 that is still running after this many seconds drops the global to 0 for PipboyKeyHoldRefreshGap and sets it again.
 0 or less = no refresh (the plugin's 30 s then stands).}
float Property PipboyKeyHoldRefreshGap = 0.4 Auto Const
{fix1 integration: seconds the global stays 0 in a refresh (the plugin reads it about every 0.15 s). The Pip-Boy key
 can open in this gap; that is the price of keeping the plugin's own safety timer.}
float Property PipboyRequestAckWait = 0.6 Auto Const
{fix1: seconds the script waits for the plugin to take a request (the global back at 0) before it takes the request back
 and falls back to the behaviour without a route.}
float Property ConsoleArmLead = 3.5 Auto Const
{Door console: seconds from the press to the screen coming on (Fallout 4: the plug is pulled meanwhile).}
float Property ConsoleReadyDelay = 1.0 Auto Const
{Seconds the first screen line stands alone before the second.}
float Property ConsoleScreenSeconds = 4.7 Auto Const
{Seconds the two screen lines are up.}
float Property ConsoleButtonDelay = 0.6 Auto Const
{Seconds from the screen closing to the red button.}
float Property ConsoleDoorDelay = 0.8 Auto Const
{Seconds from the red button to the door starting.}
float Property ConsoleDoorCheckWait = 1.6 Auto Const
{Seconds from the door starting to the check of its state and the controls coming back.}
float Property ConsoleHoldSafety = 25.0 Auto Const
{Safety timer: the console hold never outlives this many seconds.}
bool Property ConsoleAnimGraph = true Auto Const
{fix1: the ported door console has an animation graph, so its cover and button clips may be asked for. fix3b (15 Dec
 2026): true, because FO4SFDoorConsole.esm gives the console its animated model and graph; the events are "Play01"
 (cover, Fallout 4's Stage2) and "StateC_Play" (button, Fallout 4's Stage3). Set it back to false if that plugin is not
 installed: asking without a graph is a Papyrus error.}
bool Property ConsoleBlockAfterDoor = true Auto Const
{fix3 (owner run 14 Dec, A6): once the door has started (stage 30) the console takes no more presses and shows no
 "Activate" prompt (BlockActivation(true, true) on the console and the ported console), as Fallout 4's console is done.}
bool Property ConsoleFaceLevel = true Auto Const
{fix3 (A6 framing): before the console raise the player is turned to face the console and the view is levelled (pitch 0),
 so the raised wrist is framed against a level view, not a view pitched down at the console at point-blank range.}
string Property ConsoleScreenLine1 = "VAULT DOOR REMOTE ACCESS" Auto Const
string Property ConsoleScreenLine2 = "READY" Auto Const
float Property LiftHoldSafety = 120.0 Auto Const
{Safety timer: the lift ride's hold never outlives this many seconds.}
float Property LiftPlatformReadback = 1.5 Auto Const
{fix1: seconds after stepping on the lift platform at which the weapon state is read back and logged. 0 = no read-back.}
float Property ArrivalBeatSeconds = 8.9 Auto Const
{First exit: seconds the player stays locked in first person after the black lifts at the top. 0 = no beat.}
float Property ArrivalBeatSafety = 30.0 Auto Const
{Safety timer: the arrival hold ends this many seconds after the beat should have, whatever the landing check does.}
bool Property ArrivalBeatLockLook = true Auto Const
{The beat also locks looking around, as Fallout 4's clip does.}
bool Property ArrivalLandDuringRise = true Auto Const
{fix1: on the first exit the landing (banner release, objective, radio lines, controls) comes at the END OF THE BEAT even
 when our platform is still rising under the player's floor box, as Fallout 4 gives control about a second before its
 own clip ends. False = the build before: the landing waits for the rise to finish (15.7 s locked in the 13 Dec run).}
float Property ArrivalRiseLead = 0.0 Auto Const
{fix1: seconds the platform rise runs under the black before the fade in is asked (Fallout 4: 1.5 s). 0 = the black is
 not held for it: ours is already longer than Fallout 4's because of the hidden trip (D-WORLD-22).}
float Property LandingFadeClosedSettle = 0.3 Auto Const
{fix1: seconds the LoadingMenu must have stayed closed before the landing's fade in is asked: the last set-position of the
 ride closes one loading menu and opens the next in the same instant.}
float Property LandingFadeLoadingWait = 6.0 Auto Const
{fix1 safety: the fade in is asked this many seconds after it was first due, whatever the LoadingMenu flag says.}
string Property ArrivalRadioLine1 = "Diamond City Radio signal found." Auto Const
string Property ArrivalRadioLine2 = "Classical Radio signal found." Auto Const

string Property VaultPlugin = "FO4Port.esm" Auto Const
int Property VaultAnchorId Auto Const Mandatory
{A reference in FO4Port_Vault111Cryo (the cell's COC marker, or the port's persistent reference nearest to it): MoveTo it
 with the pod's offset puts the player at their pod. Persistent when the port has one (the preferred mode); else the
 temporary COC marker with AnchorTemporary set (the installed port, PC 21 Oct: no persistent reference in the cell).}
bool Property AnchorTemporary = false Auto Const
{True when the anchor is a temporary reference (the writer found no persistent one): it resolves to None while the vault
 is unloaded (verified 16 Oct), so EnterVault first loads the cell with Debug.CenterOnCell on VaultCell, once, and the
 next tick's retry resolves the marker and does the same MoveTo. False is the persistent mode, which centers never.}
string Property VaultCell = "FO4Port_Vault111Cryo" Auto Const
{The vault cell's EditorID, what Debug.CenterOnCell takes in the temporary-anchor mode.}
int Property CenterTicks = 30 Auto Const
{The temporary-anchor mode's bound: after this many tries without the anchor resolving, one more centering at most,
 then a failure line every 10 tries ("vault anchor ... does not resolve after <n> ticks ..."), never a centering loop.
 The tries after the first are the timer's, which come only once the player's 3D is in (CenterOnVault).}
float Property AnchorX Auto Const Mandatory
float Property AnchorY Auto Const Mandatory
float Property AnchorZ Auto Const Mandatory
{The anchor's position in the cell (metres, FO4 position / 70, as the port writes it).}
float Property PodX Auto Const Mandatory
float Property PodY Auto Const Mandatory
float Property PodZ Auto Const Mandatory
float Property PodHeading Auto Const Mandatory
{Where the player stands up from their pod (Fallout 4's pod position plus a step out of it; heading in degrees).}
float Property PodLift = 0.3 Auto Const
{Metres above PodZ the player is put at, so they drop onto the floor. The pod's z is under the floor: run 3 of 28 Oct
 put the player at it (read back -1.045), the bridge saw them 0.69 m lower once the vault had loaded, and 0.64 s later they stood on the
 cell's COC marker 8 m away, moved there by the game (no script line, Papyrus.0.log). On that marker (z -0.738) they
 stood at -0.852; 0.3 above the pod's -1.029 is the marker's own height. The "pod settle" line judges it.}
float Property PodRadius = 1.0 Auto Const
float Property PodDrop = 0.5 Auto Const
{The "pod settle" check, the first tick the player is loaded after the move: within PodRadius (m) of the pod's x and y,
 and at most PodDrop under the start's z (PodZ + PodLift), is ok=true. Evidence only: nothing is moved again.}
int Property CogDoorId = 0 Auto Const
{The cog door VltGearDoor01 (FO4 000330C3) in the port, 0 when the port has none: opened from its console (no Pip-Boy).}
int Property ConsoleRefId = 0 Auto Const
{The gear door console MQ102GearDoorConsoleREF (FO4 00091A49) in the port, 0 when absent: activated with E to open the cog door.}
int Property PortPipboyStaticId = 0 Auto Const
{The ground Pip-Boy static MQ102PipboyTakeFurnitureREF (FO4 00075039) in the port, disabled when picked up.}
float Property ConsoleX Auto Const Mandatory
float Property ConsoleY Auto Const Mandatory
float Property ConsoleZ Auto Const Mandatory
float Property PlatformX Auto Const Mandatory
float Property PlatformY Auto Const Mandatory
float Property PlatformZ Auto Const Mandatory
{The stand spot RespecMoveMarker (FO4 0001B29E) on the floor of V111ElevatorREF (FO4 000244EB) at the bottom of its
 shaft: standing inside the open cage offers the ride up.}
int Property LiftId = 0 Auto Const
int Property LiftBaseId = 0 Auto Const
{Opt-in animated exit: the writer resolves the port's original V111ElevatorREF and its ACTI base. Zero keeps the
 earlier exit. Requires the separately staged production floor-start model, never the animation probe quest.}
string Property ActiveLiftPairId = "fo4.vault111_exit" Auto Const
string[] Property LiftPairIds Auto Const
float Property LiftRise = 0.0 Auto Const
float Property LiftSeconds = 0.0 Auto Const
float Property LiftResetSeconds = 0.0 Auto Const
float Property LiftResetMotionSeconds = 9.9 Auto Const
string Property LiftPlayEvent = "Play01" Auto Const
string Property LiftResetEvent = "Play02" Auto Const
float Property LiftFadeLead = 1.4 Auto Const
float Property LiftDoneMargin = 0.25 Auto Const
{Interior lift contract populated by dotnet/NewGame from lift_pairs.json (rise_m, duration_s, reset_duration_s,
 reset_motion_s, play_event, reset_event, fade_lead_s, done_margin_s).}

string Property CorePlugin = "FO4TerrainCore.esm" Auto Const
string Property NewGamePlugin = "FO4SFNewGame.esm" Auto Const
int Property ExitAnchorId Auto Const Mandatory
{A persistent reference in the core world (FO4 Vault 111 map marker 0009F272/70 at (-1275.31, 1305.28, 127.21), outside
 the merged footprint): MoveTo lands in a procedural cell first, then FinishSurface SetPositions to 04000CF0 under held black.}
int Property ArrivalDiscoveryId = 0 Auto Const
{Dedicated silent Vault 111 map marker reference ID (never ExitAnchorId); zero disables discovery for a custom exit anchor.
 The call is made once on first confirmed exterior arrival. Never moved at runtime on later arrivals.}
string Property ArrivalDiscoveryPlugin = "FO4SFNewGame.esm" Auto Const
{Plugin owning the dedicated silent ArrivalDiscoveryId MapMarker reference (defaults to CorePlugin when empty).}
float Property ArrivalX Auto Const Mandatory
float Property ArrivalY Auto Const Mandatory
float Property ArrivalZ Auto Const Mandatory
float Property ArrivalHeading Auto Const Mandatory
{Fallout 4's surface arrival of the elevator ride (the XTEL of Vault111InteriorAutoLoadDoorREF 0001F180), core-local
 metres, heading in degrees.}
float Property FallbackX Auto Const Mandatory
float Property FallbackY Auto Const Mandatory
float Property FallbackZ Auto Const Mandatory
{The exit anchor's own position (core-local): where the player goes if the surface arrival drops them.}
float Property MergeOffsetX = -1200.0 Auto Const
float Property MergeOffsetY = -2700.0 Auto Const
{The core world's measured merge offset (vmad_patch.MERGE_MEASURED): the merged spot = local + this, z unchanged.}

float Property MaxNewGameDays = 1.0 Auto Const
{The guard: a new game has passed less than this many game days. Starfield's clock starts at GameHour 8 (the record's
 value, docs/ai/test-queue.md) and GameDaysPassed carries the hour, so a new game reads about 0.3335 a second in
 (verified in game 28 Oct, two runs: 0.333530 with MQ101 at stage 0, 0.333537 at 250; both read a second into the game,
 not during the first load, where the start reads it now); the first build's 0.25 stood every new game down on this
 test alone. A save the player made should never start this quest at all (supported hypothesis: only a New Game starts
 the startup quest, and the quest is not start-game enabled)...}
int Property MaxNewGameLevel = 1 Auto Const
{...and the player is at most this level: a New Game+ keeps the player's level, so its start stands down (stage 1)
 and, during the first load, asks MQ101 to start, whose entry 0 is the NG+ start (HandBack; that this moves the player
 is unverified). Supported hypothesis: that a New Game+ starts the startup quest, and that the kept level already reads
 during the first load; MQ101's own NG+ test is PlayerUnityTimesEntered >= 1.}
float Property ConsoleRadius = 2.5 Auto Const
float Property PlatformRadius = 2.0 Auto Const
float Property FallDrop = 3.0 Auto Const
{A landing this far below its target z (m) counts as a fall: the player is put on the fallback spot.}
float Property SurfaceWait = 10.0 Auto Const
{Seconds after the ride's MoveTo the player may still be inside before it counts as missed: one more MoveTo, then the
 elevator prompt again.}
int Property SurfaceTries = 3 Auto Const
{SetPositions on the merged arrival, one a tick. Exhaustion stops this exit with failure, without stage 40 or discovery.}
float Property LooksWait = 120.0 Auto Const
{Seconds stage 10 waits for the looks script (FO4SF_NewGameLooks, optional) to set stage 20 (the creator closed, or the
 quick start) before moving on: the fallback when the creator's close event never comes. 0 in a --no-looks build.}

bool Property ClearInventory = true Auto Const
{The starting inventory reset (NG-K8; on by default since S13 row 2, the strip-down of Starfield's own new-game
 items; the writer's --keep-inventory writes false). True: once the player is in the vault, RemoveAllItems (whether
 quest items stay is unverified, ResetInventory) and the count removed logged as "inventory cleared removed=<n>
 left=<n>"; then VaultSuitId.}
int Property VaultSuitId = 0 Auto Const
{With ClearInventory, the vault suit ARMO of the port (FO4Port.esm, resolved by the writer's --vault-suit <EditorID>),
 added and equipped after the reset; 0 is none. Logged as "vault suit equipped <armor> worn=<bool>".}
ActorValue Property O2Capacity Auto Const
{Starfield.esm 0002E2, the O2 capacity a spacesuit's pack adds (an engine value with no record; the writer links it by
 id). With no suit it is 0, Oxygen reads 0 and the O2/CO2 dial is red; +100 clears the dial (PC, 15 Nov). S13 row 2b.}
float Property O2CapacityAmount = 0.0 Auto Const
{With ClearInventory, what FillO2 tops O2Capacity up to, once, right after the reset (the writer's default 100;
 --no-o2-fill and --keep-inventory write 0: nothing). Logged as "o2 capacity added=<n> value=<read back>".}
GlobalVariable Property TestModeGlobal Auto Const
{FO4SFCoreValues.esm FO4SF_TestModeEnabled (0x860), linked by the writer so FO4SFNewGame.esm masters FO4SFCoreValues.esm.}
GlobalVariable Property StartCardOpenGlobal Auto Const
{FO4SFCoreValues.esm FO4SF_StartCardOpen (0x866), drives non-modal FO4SF_StartCardMenu when StartChoiceBackdrop is 2.}
GlobalVariable Property GameModeGlobal Auto Const Mandatory
{FO4SFCoreValues.esm FO4SF_GameMode (0x870): 0 unset, 1 Story, 2 Warfare.}
GlobalVariable Property SurvivalStartGlobal Auto Const Mandatory
{FO4SFCoreValues.esm FO4SF_SurvivalStart (0x871): 0 or 1.}
GlobalVariable Property SurvivalLockedGlobal Auto Const Mandatory
{FO4SFCoreValues.esm FO4SF_SurvivalLocked (0x872): 0 or 1.}
GlobalVariable Property StartDifficultyGlobal Auto Const Mandatory
{FO4SFCoreValues.esm FO4SF_StartDifficulty (0x873): 0..3.}
GlobalVariable Property WarfareFactionGlobal Auto Const Mandatory
{FO4SFCoreValues.esm FO4SF_WarfareFaction (0x874): -1 or 0..7.}
GlobalVariable Property WarfareStartIndexGlobal Auto Const Mandatory
{FO4SFCoreValues.esm FO4SF_WarfareStartIndex (0x875): -1 or row index.}
GlobalVariable Property StartChoiceDoneGlobal Auto Const Mandatory
{FO4SFCoreValues.esm FO4SF_StartChoiceDone (0x876): 0 or 1.}
GlobalVariable Property StartNeutralSpotGlobal Auto Const Mandatory
{FO4SFCoreValues.esm FO4SF_StartNeutralSpot (0x877): 0 default, >= 0.5 logs neutral-room hold during pre-world mode choice.}
GlobalVariable Property StoryLineGlobal Auto Const
{FO4SFCoreValues.esm FO4SF_StoryLine (0x878): selected Story campaign index.}
GlobalVariable Property StartPlaceRowGlobal Auto Const
{FO4SFCoreValues.esm FO4SF_StartPlaceRow (0x879): selected active row in StartPlaceIds.}
GlobalVariable Property PipboyAcquiredGlobal Auto Const Mandatory
{FO4SFCoreValues.esm FO4SF_PipboyAcquired (0x865), set to 1 once the Pip-Boy 3000 is picked up beside the Vault 111 console.}
GlobalVariable Property H00SkipLoadingHookGlobal Auto Const
GlobalVariable Property H00ClearChargenGlobal Auto Const
GlobalVariable Property H00SkipArrivalDiscoveryGlobal Auto Const
GlobalVariable Property H00SkipMapSetupGlobal Auto Const
GlobalVariable Property H00SkipRouteLootGlobal Auto Const
GlobalVariable Property H00SkipMissionActorsGlobal Auto Const
GlobalVariable Property H00SkipLandingQuestsGlobal Auto Const
GlobalVariable Property H00SkipSurfaceSetPosGlobal Auto Const
Armor Property PipboyWristArmor Auto Const Mandatory
{FO4SFNewGame.esm FO4SF_PipboyWrist (0x80D), playable left-wrist Pip-Boy 3000 equipped on pickup.}
string Property PipboyWristSlotLabel = "55" Auto Const
{Biped slot index (bit 55, off bit 54 SSChronoMark) supplied by NewGame builder data for pickup logging.}
ObjectReference Property PipboyCorpseRef Auto Const Mandatory
{FO4SFNewGame.esm FO4SF_PipboyCorpsePickupRef (0x80F), placed persistent pickup beside the Vault-Tec scientist skeleton.}
ObjectReference Property GearDoorConsoleRef Auto Const Mandatory
{FO4SFNewGame.esm FO4SF_GearDoorConsoleRef (0x819), placed persistent named activator at the gear-door console.}
ObjectReference Property StartRoomMarkerRef Auto Const
{FO4SFNewGame.esm FO4SF_StartRoomMarkerRef (0x81D), persistent marker in owned empty FO4SF_StartRoomCell (0x81C).}
Weapon Property VaultPistolBase Auto Const Mandatory
{Vault 111 pistol WEAP bound from game_start_config.json (or 0x822 fallback), filtered for OnItemAdded.}
Ammo Property VaultAmmoBase Auto Const
{Vault 111 ammo AMMO bound from game_start_config.json (or Starfield.esm fallback), filtered for OnItemAdded.}
int Property VaultPistolId = 0 Auto Const
{Plugin-local FormID of VaultPistolBase, logged when adding the inventory event filter.}
int Property VaultAmmoCount = 48 Auto Const
{Target round count granted by the Vault 111 10mm ammo pickup (0x821); tops up world pickups if the engine grants fewer.}
bool Property FadeHold = false Auto Const
{W1 / T3: false by default so New Game enters Vault 111 Story mode directly (--fade-hold opts in to pre-world start setup).}
int Property StartChoiceBackdrop = 1 Auto Const
{N2 / S1 / R5 backdrop variant: 1 empty_cell (default), 2 title_card (FO4SF_StartCardMenu), 3 setup_menu (FO4SF_SetupMenu), 0 none.}
float Property StartLoadTimeout = 15.0 Auto Const
{H0 / R10 hard ceiling (seconds) waiting for LoadingMenu close before forcing fade lift and showing set-up prompts.}
bool Property SilentArrivalDiscovery = true Auto Const
string Property ArrivalDiscoveryMethod = "add_to_map" Auto Const
int Property ArrivalDiscoveryFix = 3 Auto Const
{Vault 111 discovered at the exit (12 Dec 2026; D-WORLD-05, D-WORLD-07, D-WORLD-22). The silent path's AddToMap(True)
 shows a marker and allows fast travel but never marks it discovered, and it acts on the dedicated marker
 (ArrivalDiscoveryId) while the Pip-Boy map reads the core world's own Vault 111 marker (ExitAnchorId).
 0: the build before (AddToMap only). 1 (add-only: sets marker flags, moves and disables nothing): after the silent
 discovery also mark the dedicated marker discovered, and show, allow travel to and mark discovered the core Vault 111
 marker, so neither marker is left for the game to discover later with a late banner; the game shows no banner on this
 path, ever. 2: as 1, then disable the dedicated duplicate marker.
 3 (default, D-WORLD-22): the game's own discovery. No script marks anything discovered. During the ride, under the held
 black, the core Vault 111 marker is put at its spot in the world the player arrived in and the player takes one hidden
 trip to our own empty start room and back (BeginArrivalDiscoveryHop), so the game lists the marker; location discovery
 is held off on an input layer until the landing is confirmed and then released, so the game itself discovers the one
 marker in range with its own banner, sound and experience. The dedicated marker is never enabled, shown or moved in
 this mode (it would be a second banner). If the trip cannot run, nothing is marked: the game may still discover the
 marker later, as in the build before.}
float Property ArrivalHopWait = 6.0 Auto Const
{Mode 3: the longest the ride waits for the player to stand in the start room, in seconds. Past it the ride goes on
 without the trip (no banner at the exit; one log line says so).}
float Property ArrivalHopSettle = 1.5 Auto Const
{Mode 3: once the player stands in the start room, the longest wait for their 3D there before going back.}
; ---- fix2 (14 Dec 2026, loads lane): fewer loading menus under the lift's black ----
; DON'T REPEAT (owner run 13 Dec: six "loading menu opened" in about 15 s at the lift exit, black 16.1 s; Fallout 4: one
; black of 11.65 s with one loading menu of 6.6 s). Read from the log, each call on the player was a loading menu:
; (1) MoveTo the exit target, (2) MoveTo the start room, (3) the SetAngle that followed it there, (4) MoveTo the exit
; target again, (5) the SetPosition to the pad, (6) the SetAngle that followed it. (1), (2) and (4) are the hidden trip
; itself (D-WORLD-22, kept). (3) and (6) were turns nobody needed twice: the heading now rides along from the start
; room. (5) goes only with one move straight to the pad, which rests on a guess about the engine next to a known hang
; (2h-4): built, read back, with the old way as its fallback, and OFF until a game probe passes (owner rule).
bool Property ArrivalHopCarriesHeading = true Auto Const
{true (default): on the hidden trip the start room's marker is turned to ArrivalHeading (the marker, not the player)
 and the player takes its rotation with the move in; the move back keeps the player's own heading, and the turn at the
 top is made only when the heading is off by more than ArrivalHeadingTolerance. If the heading did not come along, the
 player is turned once in the start room. false: the three turns as before.}
float Property ArrivalHeadingTolerance = 2.0 Auto Const
{Degrees: the player is turned only when their heading is farther than this from ArrivalHeading.}
bool Property ArrivalDirectBack = false Auto Const
{true: the trip's way back is ONE move to the pad (MoveTo the core Vault 111 marker, which the trip has just put into
 this world, plus the offset to the pad), instead of the exit target and then a SetPosition. Read back: a miss (still
 in the start room after ArrivalDirectWait) goes the old way; a landing off the pad is put right by the SetPosition.
 false (default, until the probe row passes): the old way.}
float Property ArrivalDirectWait = 2.0 Auto Const
{Seconds after the direct move's call returned that the player may still be in the start room before the old way is taken.}
float Property ArrivalDirectTolerance = 0.5 Auto Const
{Metres: a direct landing farther than this from the pad is put right by the SetPosition.}
string Property ArrivalDiscoveryNotice = "" Auto Const
{Our own stand-in text shown once when ArrivalDiscoveryFix applies (the game shows no discovery banner on this path).
 Empty (default): no text.}
bool Property SilentStarterStrip = true Auto Const
string Property LandingHandoff = "single_quest" Auto Const
Form[] Property StarterStripItems Auto Const
bool Property SinglePassLandingFade = true Auto Const
int Property ArrivalWeatherId = 0x001034AB Auto Const
string Property ArrivalWeatherPlugin = "Starfield.esm" Auto Const
bool Property ArrivalWeatherOverride = true Auto Const
int Property VaultSuitFallbackId = 0x0001D1D7 Auto Const
string Property VaultSuitFallbackPlugin = "Starfield.esm" Auto Const
string Property PodExitMode = "cryopod_anim" Auto Const
float Property PodEntryStep = -2.5 Auto Const
float Property PodSafeStep = -3.2 Auto Const
float Property PodSafeHeading = 270.0 Auto Const
float Property PodOriginX = 0.0 Auto Const
float Property PodOriginY = 0.0 Auto Const
float Property PodOriginZ = 0.0 Auto Const
float Property PodSeatX = 0.0 Auto Const
float Property PodSeatY = 0.0 Auto Const
float Property PodSeatZ = 0.0 Auto Const
string Property PodAnimPlugin = "FO4SFVaultPod.esm" Auto Const
int Property PodAnimRefId = 0x000801 Auto Const
string Property PodStaticRefPlugin = "FO4Port.esm" Auto Const
int Property PodStaticRefId = 0x001617 Auto Const
string Property PodOpenEvent = "Play01" Auto Const
float Property PodOpenSeconds = 5.3333 Auto Const
float Property PodDoneMargin = 0.25 Auto Const
float Property PodOpenTimeoutS = 8.0 Auto Const
float Property PodSeatStepM = -0.55 Auto Const
float Property PodSeatHeadingDeg = 180.0 Auto Const
float Property PodStepOutToM = -2.5 Auto Const
float Property PodPushToleranceM = 0.35 Auto Const
float Property PodExitTimeoutS = 20.0 Auto Const
bool Property PodCreatorInPod = false Auto Const
string[] Property SurfaceCogPlugins Auto Const
float[] Property SurfaceCogLocalX Auto Const
float[] Property SurfaceCogLocalY Auto Const
float[] Property SurfaceCogLocalZ Auto Const
float[] Property SurfaceCogPadRadius Auto Const
float[] Property SurfaceLiftDrop Auto Const
float[] Property SurfaceLiftSeconds Auto Const
float[] Property SurfaceLiftFadeAt Auto Const
float[] Property SurfaceLiftDoneMargin Auto Const
string[] Property SurfaceLiftPlayEvents Auto Const
string[] Property SurfaceLiftResetEvents Auto Const
string[] Property SurfaceLiftAscendClips Auto Const
float[] Property SurfaceLiftAscendSeconds Auto Const
float[] Property SurfaceLiftAscendRise Auto Const
int[] Property SurfaceCoreStaticBaseIds Auto Const
int Property RaceMenuMode = 2 Auto Const
{Looks-only creator mode (2 = body and face) shared with FO4SF_NewGameLooks.}
int[] Property CoreMarkerIds Auto Const
{Persistent map marker FormIDs in FO4TerrainCore.esm prepared during shared map setup.}
int[] Property RouteLootRefIds Auto Const
{Exterior corridor container REFR FormIDs in FO4TerrainCore.esm overridden by FO4SFRouteLoot.esm, nearest to exit anchor first.}
int[] Property MapMarkerQuestIds Auto Const
{Optional FO4SFMapMarkers.esm quest FormIDs resolved during shared map setup.}
string[] Property WarfareKeys Auto Const
int[] Property WarfareFactionSlots Auto Const
int[] Property WarfareDistinctFactionSlots Auto Const
int[] Property WarfareMarkerIds Auto Const
float[] Property WarfareMarkerX Auto Const
float[] Property WarfareMarkerY Auto Const
float[] Property WarfareMarkerZ Auto Const
float[] Property WarfareHeadings Auto Const
int[] Property WarfareMinDiffs Auto Const
int[] Property WarfareMaxDiffs Auto Const
int[] Property WarfareBgIndices Auto Const
float[] Property WarfareFames Auto Const
float[] Property WarfareInfamies Auto Const
float[] Property WarfareKarmas Auto Const
int[] Property WarfareSquadCaps Auto Const
int[] Property WarfareGearRowIndices Auto Const
string[] Property WarfareGearPlugins Auto Const
int[] Property WarfareGearIds Auto Const
int[] Property WarfareGearCounts Auto Const
bool[] Property WarfareGearEquips Auto Const
string[] Property StoryChoiceIds Auto Const
string[] Property StartPlaceIds Auto Const
int[] Property StartPlaceModes Auto Const
string[] Property StartPlaceStories Auto Const
string[] Property StartPlacePlugins Auto Const
int[] Property StartPlaceMarkerIds Auto Const
float[] Property StartPlaceX Auto Const
float[] Property StartPlaceY Auto Const
float[] Property StartPlaceZ Auto Const
float[] Property StartPlaceHeadings Auto Const
bool[] Property StartPlaceIsInterior Auto Const
int[] Property StartPlaceQuestMasks Auto Const
int[] Property StartPlaceWarfareRows Auto Const

string LogName = "fo4sf_newgame"
int ticks = 0
float startedAt = 0.0
float arrivedAt = 0.0
bool asked = false
int applied = 0
int centerTries = 0
int centered = 0
bool begun = false                                           ; Begin ran (from OnQuestStarted or OnQuestInit)
bool routed = false                                          ; the start's "start route=" line is written
string lateRoute = ""                                        ; the other start event, when it came before that line
int startRoomMoves = 0                                       ; MoveTo calls onto FO4SF_StartRoomMarkerRef
bool startRoomEntered = false                                ; the player stands in FO4SF_StartRoomCell after a move
bool startRoomUiPrepared = false                             ; fade lifted + body/HUD hidden in FO4SF_StartRoomCell
int vaultMoves = 0                                           ; MoveTo calls onto the vault anchor
bool entered = false                                         ; the player stands in the vault anchor's cell after a move
bool faded = false
int warfareFadeTicks = 0
int storyFadeTicks = 0
bool loadingMenuOpen = false
bool loadingMenuClosedSeen = false
bool loadingHookRegistered = false
bool landingLoadingMode = false
bool landingAwaitingFadeIn = false
bool landingFadeGuardRan = false
bool startUiReady = false
bool h00SuspectsRead = false
bool h00SkipLoading = false
bool h00ClearChargen = false
bool h00SkipDiscovery = false
bool h00SkipMap = false
bool h00SkipLoot = false
bool h00SkipActors = false
bool h00SkipQuests = false
bool h00SkipSetPos = false
bool modeChoiceRan = false
bool modeBoxWaiting = false
int modeBoxWaitSeconds = 0
bool preworldLooksDone = false
string preworldLooksHow = ""
string preworldLooksBy = "Trigger"
bool setupWaitingCreator = false
int pendingStage = -1
string pendingStageBy = "other"
bool looksSetStage20 = false
bool loadHookRegistered = false
bool podChecked = false
float surfaceMovedAt = 0.0                                   ; the ride's MoveTo (real time); 0 while none is pending
int surfaceMoves = 0
int surfaceSets = 0
WorldSpace arrivalWorld = None
int exitFailures = 0
bool exitUsedFallback = false
bool fallbackPending = false
bool discoveryMarkerMoved = false
bool discoveryAttachPending = false
; ArrivalDiscoveryFix 3, the hidden trip of the first exit: 0 not begun, 1 out (waiting to stand in the start room),
; 2 on the way back (Surface called again), 3 back and confirmed, 4 not run (arrivalHopNote says why)
int arrivalHopPhase = 0
float arrivalHopAt = 0.0
float arrivalHopInRoomAt = 0.0
; fix2 (false / 0 are the safe states; a save from before these brings them in unset)
bool arrivalHopHeadingCarried = false                        ; the player left for the start room with the marker's rotation
bool arrivalHopTurned = false                                ; the one fallback turn in the start room was made
bool arrivalHopHeadingRead = false                           ; the heading was read back in the start room on this trip
bool arrivalHopLoadingLogged = false
float surfaceDirectAt = 0.0                                  ; the direct way back was asked (real time); 0 while not pending
bool surfaceDirectMissed = false                             ; the direct way back missed on this ride: the old way only
bool surfaceKeptHeading = false                              ; the last move to the surface kept the player's heading
WorldSpace arrivalHopWorld = None
bool arrivalHopSameWorld = false
string arrivalHopNote = "not_begun"
InputEnableLayer arrivalDiscoveryLayer = None                ; holds the game's location discovery off until the landing
int landingChecks = 0
InputEnableLayer scannerLayer = None
bool consoleRegistered = false
ObjectReference consoleWatchedRef = None
bool portConsoleRegistered = false
ObjectReference portConsoleWatchedRef = None
bool consoleOpening = false
bool cogDoorRegistered = false
ObjectReference cogDoorWatchedRef = None
bool pipboyRegistered = false
bool pipboyEquipWatchRegistered = false
bool pipboyPickedUp = false
bool pipboyGranted = false
bool pipboyPickupAutosaved = false
InputEnableLayer sceneHoldLayer = None                       ; pip-exit lane: the one scripted hold (pickup, console, lift)
string sceneHoldWhy = ""
float sceneHoldStartedAt = 0.0
bool pipboyFirstOpenPending = false                          ; pickup done, first close not yet seen
bool pipboyFirstOpenSeen = false
bool pipboyMenuOpenNow = false
bool consoleSceneDone = false                                ; the door console's held scene has played and the door started
bool consoleClipSkipLogged = false                           ; fix1: the "no animation graph" line is written once
bool consoleBlocked = false                                  ; fix3: the console's activation has been blocked after the door
bool pipboyKeyHoldNoRouteLogged = false                      ; fix1: the "no key-hold route" line is written once
bool pipboyKeyHoldWanted = false                             ; fix1 integration: a hold of ours has the key-hold global at 1 (refresh timers 16, 17)
float liftPlatformPreparedAt = 0.0                           ; fix1: real time of the step onto the lift platform (read-back clock)
bool landingFadePrepared = false                             ; fix1: the landing's fade in has been asked for and is held or due
string landingFadePath = ""                                  ; fix1: the path name of the held fade in (for its log lines)
float landingFadeHeldAt = 0.0                                ; fix1: real time the fade in was first asked for
string landingFadeHoldWhy = ""                               ; fix1: why the fade in is held right now ("" = not held)
float loadingMenuClosedAt = 0.0                              ; fix1: real time of the last LoadingMenu close on the ride; 0 = open or none
bool arrivalFirstExitNoted = false                           ; fix1: arrivalFirstExit was read before the rise changed its flags
bool landedDuringRise = false                                ; fix1: the landing ran while the platform was still rising
bool checkLandingBusy = false                                ; fix1: a CheckLanding pass is running (timer 1 and timer 13 may meet)
float checkLandingBusyAt = 0.0
float arrivalBeatStartedAt = 0.0                             ; real time the arrival beat began; 0 while none runs
bool arrivalFirstExit = false                                ; this arrival is the first exit from the vault
bool arrivalObjectivePending = false                         ; objective 10 is ticked at stage 200, not at stage 40
bool arrivalRadioShown = false
bool itemWatchRegistered = false
bool pistolPickedLogged = false
bool ammoPickedLogged = false
bool deathReloadPlainBlackActive = false
bool liftSpecConfirmed = false
bool warfareWaitingCreator = false
bool mapSetupDone = false
bool rideMarkerPrepared = false
bool leftArrivalPad = false
bool returnLiftArmed = false
int returnArmTicks = 0
bool returnHasExteriorSample = false
float returnLastExteriorX = 0.0
float returnLastExteriorY = 0.0
bool returnAsked = false
bool returnVaultAsked = false
bool returnSurfacePending = false
int returnSurfaceWaitTicks = 0
int returnSurfaceTries = 0
bool dyingHookRegistered = false
bool vaultPodAutosaved = false
bool vaultSavingRelocked = false
bool vaultRecoveryTriggered = false
int vaultPodAutosaveSkips = 0
bool surfaceFadeInDone = false
bool podExitDone = false
bool podExitStarted = false
InputEnableLayer podHoldLayer = None
ObjectReference podAnimRef = None
bool podDoorDone = false
bool podAnimOpened = false
bool podFellBack = false
int podExitPhase = 0
float podOpenStartedAt = 0.0
float podStepOutStartedAt = 0.0
float podLastOpenDuration = 0.0
bool podLooksDone = false
string podLooksHow = ""
string podLooksBy = "Trigger"
float ascentGapStartedAt = 0.0
ObjectReference[] surfaceCogRefs = None
bool[] surfaceCogActivationReg = None
bool[] surfaceCogLogged = None
string[] surfaceCogStates = None
bool surfaceCogRisePending = false
bool surfaceCogRising = false
float surfaceCogRiseStartedAt = 0.0
bool surfaceCogDone = false
bool surfaceCogCarryLogged = false
bool surfaceCogCarryArmed = false                            ; candidate 2i fix 2: the player was placed on the rising cog
float surfaceCogCarryTopZ = 0.0                              ; candidate 2i fix 2: highest player z seen while carried
bool surfaceCogWaiting3D = false
float surfaceCogWaitStartedAt = 0.0
int surfaceCogWaitTicks = 0
string surfaceCogWaitPath = "loading_close"
bool surfaceCogPollBusy = false
int surfaceCogTopTries = 0
float surfaceCogTopFirstAt = 0.0
float surfaceCogTopLastAt = 0.0
bool surfaceCogTopAccepted = false
float surfaceCogTopAcceptedAt = 0.0
bool surfaceCogSettle5Logged = true
bool surfaceCogSettle15Logged = true
bool surfaceCogSettle30Logged = true
bool loadingBlackCoverEnabled = false
string loadingBlackCoverWhy = ""
bool surfaceTriggeredLoad = false
bool mapSetupQueued = false
bool mapSetupRunning = false                         ; D-LIFT-16: true from the queued map setup's start until it has returned
bool vaultAutosaveAfterMapSetup = false              ; the pod autosave waits for the running map setup (not yet requested)
bool pickupAutosaveAfterMapSetup = false             ; the Pip-Boy pickup autosave waits for the running map setup
string interiorLiftState = "A"
bool interiorLiftControlReleased = false
bool interiorBusyLogged = false
string lastLiftRefusalReason = ""
bool interiorLiftDescending = false
float interiorLiftDescendAt = 0.0
bool interiorLiftDescendDone = false
bool liftPairUpArriveEventPending = false
bool liftPairActive = false
bool liftPairDescending = false
bool liftPairDone = false
bool liftPairTransferred = false
bool liftPairTransferPending = false
bool liftPairFadeStarted = false
ObjectReference liftPairActiveRef = None
Cell liftPairStartCell = None
WorldSpace liftPairStartWorld = None
float liftPairStartedAt = 0.0
float liftPairStartX = 0.0
float liftPairStartY = 0.0
float liftPairStartZ = 0.0
int liftPairTransferRetries = 0
float liftPairTransferRetryAt = 0.0
bool podPreDefrostAutosaved = false                          ; Fix 4 (D-V111-12): pre-defrost in-pod autosave written once
bool firstExitSurfaceRiseDone = false                        ; Fix 1 (D-LIFT-19, D-LIFT-20): first-exit StateB_Play rise ran once
bool laterSurfaceAscent = false                              ; Fix 1 (D-LIFT-19): true on later rides up (StateA_Idle behind black)
bool hilltopFloorBoxPlaced = false                           ; Fix 1: persistent floor box moved onto hilltop pad in live world
bool batonFilterRegistered = false                           ; Fix 3 (D-COMBAT-08): inventory filter registered for FO4_Baton
bool playerHasEquippedBaton = false                          ; Fix 3 (V-18): first baton pickup auto-equip + FavoriteSlot=2 + DrawWeapon
bool vatsUnlockedByBaton = false                             ; Fix 3 (V-18): VATS unlock flag on baton pickup
ObjectReference surfaceCallButtonRef = None                  ; Fix 5 (V-49, D-LIFT-04): hilltop control-pod call button ref
bool surfaceCallButtonReg = false                            ; Fix 5: OnActivate registered on hilltop control-pod call button

Event OnQuestStarted()
    Begin("OnQuestStarted")
EndEvent

Event OnQuestInit()
    Begin("OnQuestInit")
EndEvent

Function Begin(string route)
{The start, once, from whichever start event comes first; the other only logs that it came, after the start's route
 line (it can arrive while the start is in a call, which releases the script's lock). It runs while the game is still
 on its first loading screen: the guard; on a new game the move into the vault (EnterVault), then the hold-off's first
 pass and the MQ101Debug write; then the timer starts and the start waits for the player's 3D (WaitFor3DLoad, as
 MQ101's own intro entry does after its move) and, if the 3D is in when the wait returns, fades the screen in
 (FadeIn); otherwise, or if the timer sees the 3D first, the timer does. The order is the safety: nothing is held off
 or written before the player has been moved, so a HandBack always finds Starfield's start as the game left it.}
    if begun
        if routed
            Trace("start event " + route + " came after the start: nothing to do")
        else
            lateRoute = route                                ; written right after the start's route line
        endif
        return
    endif
    begun = true
    Debug.OpenUserLog(LogName)
    Trace("init holdoff=" + HoldOff.Length + " vault=" + VaultPlugin + ":" + VaultAnchorId + " anchor_temporary=" + AnchorTemporary + " core=" + CorePlugin + ":" + ExitAnchorId)
    Actor player = Game.GetPlayer()
    bool loaded = player.Is3DLoaded()
    Cell startCell = player.GetParentCell()
    ; still on the first load if either reading says so: a stand-down hands back then (StandDown)
    bool loading = !loaded || startCell == None
    Trace("start route=" + route + " player_loaded=" + loaded + " cell=" + startCell + " loading=" + loading)
    routed = true
    if lateRoute != ""
        Trace("start event " + lateRoute + " came after the start: nothing to do")
    endif
    ; every reading the guard judges, and the debug global as the game read it (the 28 Oct runs: the cause of a stand-down
    ; had to come from the records until this line carried it)
    float days = GameDaysPassed.GetValue()
    int level = player.GetLevel()
    Trace("guard days=" + days + " level=" + level + " opening_stage=" + Opening.GetStage() + " opening_running=" + Opening.IsRunning() + " mq101debug=" + DebugGlobal.GetValue() + " write_after_hold=" + DebugAfterHold)
    if !IsNewGame(days, level)
        Trace("not a new game: days=" + days + " level=" + level + " loading=" + loading + ": standing down")
        StandDown(loading, "not a new game")
        return
    endif
    if UsePreworldRoom()
        startRoomEntered = EnterStartRoom(player)
    else
        entered = EnterVault(player)
    endif
    if startRoomMoves == 0 && vaultMoves == 0 && centered == 0
        ; nothing moved the player, so the first load would never end (28 Oct run 2)
        Trace("no move into the vault: anchor " + VaultPlugin + ":" + VaultAnchorId + " does not resolve; standing down")
        StandDown(loading, "no move into the vault")
        return
    endif
    HoldOffPass(1)
    DisableHandScanner()
    if DebugAfterHold != 0
        ; MQ101 never runs, so its stage 0 never reads this; the write opens the sustenance condition (DebugAfterHold)
        float was = DebugGlobal.GetValue()
        DebugGlobal.SetValueInt(DebugAfterHold)
        Trace("mq101debug written=" + DebugGlobal.GetValue() + " was=" + was)
    endif
    EnsureLoadHookRegistered(player)
    loadingMenuOpen = loading
    if UsePreworldRoom() || FadeHold
        RegisterStartLoadingHook()
    endif
    StartTimer(1.0, 1)
    player.WaitFor3DLoad()                                   ; latent: returns once the 3D is in, or will not load
    bool ready = player.Is3DLoaded()
    Trace("3d wait over loaded=" + ready)
    if ready
        if UsePreworldRoom()
            PrepareStartRoomUi("start")
            Game.ShowFirstPersonGeometry(false)
        elseif !PodAnimReady()
            FadeIn("start")                                  ; else the timer fades in once the 3D is in (cryopod_anim fades in right before StartMessage.Show)
        endif
    endif
EndFunction

Function StandDown(bool loading, string why)
{While the game is still loading (either reading of the start: the player's 3D not in, or no parent cell yet),
 Starfield's opening is asked to start first (HandBack), since nothing else would move the player: before our own
 stage, whose SetStage is latent (Quest.psc: it waits for the quest to start up if it needed to be started) while Begin
 may run from OnQuestInit, our quest still starting up. That this SetStage returns is a supported hypothesis:
 MQ101Script, the startup quest's own script in vanilla, sets stage 400 from its OnQuestInit when MQ101Debug is 1
 (ContentResources.zip, read 29 Oct). Then stage 1 and the quest stops. A stand-down on a running game (startquest from
 the console on a played save: a game day or more, or above level 1) moves nothing and hands nothing back.}
    if loading
        HandBack(why)
    endif
    AdvanceTo(1)
    Stop()
EndFunction

Function HandBack(string why)
{Starfield's opening is asked to start as it would have without this plugin, so that its stage 0 moves the player
 (New Game+'s entry 0, whatever MQ101Debug holds; the intro at 0). Unverified: whether MQ101 started by a script during
 the first load starts up then and moves the player; no run has stood down during that load yet. StartNoWait returns at
 once (Quest.psc: it does not wait for aliases to fill or fragments to run), so nothing of ours waits on MQ101's
 start-up and the "handed back" line always follows: the request's result and MQ101's state at that moment (starting,
 not yet running, is a start under way, not a verdict). The verdict is the screen: Starfield's intro, or a loading
 screen that stays up. Papyrus.0.log cannot tell: MQ101's own Debug.Trace lines are not in run 3's, though its stage 0
 ran then. Called only from StandDown, before anything of ours was held off or written.}
    Trace("handing back to Starfield's start: " + why + "; mq101debug=" + DebugGlobal.GetValue())
    bool requested = Opening.StartNoWait()
    Trace("handed back: requested=" + requested + " opening starting=" + Opening.IsStarting() + " running=" + Opening.IsRunning() + " stage=" + Opening.GetStage())
EndFunction

Function FadeIn(string by)
{Once, from the start's wait or the timer, whichever sees the player's 3D first: each caller checks Is3DLoaded before it
 calls, so the fade never comes while the 3D is still out (the start's wait can return before it is in, and the
 precedent fades only once its start cell has loaded). A player the start moved into the vault is turned to the pod's
 heading again first (EnterVault's turn came during the load; whether it holds then is unverified, and the screen is
 still dark now). Game.FadeOutGame(False, True, 0.0, 0.1, False) then fades in from black over 0.1 s, the call
 Roleplayers' Alternate Start makes once its start cell has loaded. Whether the loading menu can still be up once the
 3D is in is unverified. MQ101's own fragments wait 0.1 s before they fade (with Utility's Wait, which does not run in
 menu mode), since a fade requested while it is up "would be bashed when the loading menu goes away and tells the
 fade menu to fade in" (QF_MQ101_00003448), and its intro entry (Item_02) makes no fade call at all: so a fade of ours
 that comes that early gives way to the loading menu's own fade in, and the screen still comes in (supported
 hypothesis, from that fragment). Then saving and the HUD are turned on: MQ101 never ran, so nothing should have
 turned them off (its stage 0 does, and newgame_v9 had to turn them back on), but a run must not depend on that.}
    if faded
        return
    endif
    faded = true
    UnregisterStartLoadingHook()
    Actor player = Game.GetPlayer()
    if vaultMoves > 0 && StandsInVault(player)
        if PodAnimReady() && !podFellBack && !podExitDone
            player.SetAngle(0.0, 0.0, PodSeatHeadingDeg)
        else
            player.SetAngle(0.0, 0.0, PodHeading)
        endif
    endif
    Game.ShowFirstPersonGeometry(true)
    Game.FadeOutGame(False, True, 0.0, 0.1, False)
    if GetStage() < 20 && !podExitDone && player != None && StandsInVault(player)
        Game.SetInChargen(true, true, false)
        Trace("fade in by=" + by + " loaded=" + player.Is3DLoaded() + " cell=" + player.GetParentCell() + "; pod saving locked")
    else
        Game.SetInChargen(false, false, false)
        Trace("fade in by=" + by + " loaded=" + player.Is3DLoaded() + " cell=" + player.GetParentCell() + "; saving and HUD on")
    endif
    Game.SetCharGenHUDMode(0)
    DisableHandScanner()
EndFunction

Function DisableHandScanner()
{Disable Starfield's Chronomark hand scanner (F / MonocleMenu) on a Fallout 4 new game.}
    if scannerLayer == None
        scannerLayer = InputEnableLayer.Create()
        if scannerLayer != None
            scannerLayer.EnableHandscanner(false)
            Trace("blocked input=handscanner")
        endif
    endif
EndFunction

bool Function PodAnimReady()
    if PodExitMode != "cryopod_anim"
        return false
    endif
    return Game.GetFormFromFile(0x000800, PodAnimPlugin) != None
EndFunction

bool Function ShouldSkipMenuDelay()
    return PodAnimReady() && !podFellBack
EndFunction

Function EnsureFadedInForChoice()
    if !faded
        FadeIn("stage10_choice")
    endif
EndFunction

Function PrepareBeforeCreator()
    if !PodAnimReady() || PodCreatorInPod || podFellBack
        return
    endif
    Actor player = Game.GetPlayer()
    if player == None
        return
    endif
    Game.FadeOutGame(True, True, 0.0, 0.25, False)
    Utility.Wait(0.3)
    ReleasePodHold()
    float entryX = PodEntryX()
    float entryY = PodEntryY()
    float entryZ = PodZ + PodLift
    if player.IsInInterior() && StandsInVault(player)
        player.SetPosition(entryX, entryY, entryZ)
        player.SetAngle(0.0, 0.0, PodHeading)
    else
        ObjectReference anchor = Game.GetFormFromFile(VaultAnchorId, VaultPlugin) as ObjectReference
        if anchor != None
            player.MoveTo(anchor, entryX - AnchorX, entryY - AnchorY, entryZ - AnchorZ, False, False)
            player.SetAngle(0.0, 0.0, PodHeading)
        endif
    endif
EndFunction

Function NoteLooksDone(string how)
    string by = "Trigger"
    if how == "creator closed"
        by = "scene"
    endif
    podLooksDone = true
    podLooksHow = how
    podLooksBy = by
    looksSetStage20 = true
    Actor player = Game.GetPlayer()
    if how == "creator closed" && PodAnimReady() && !PodCreatorInPod && !podFellBack && player != None
        float seatX = PodSeatPosX()
        float seatY = PodSeatPosY()
        float seatZ = PodZ + PodLift
        if player.IsInInterior() && StandsInVault(player)
            player.SetPosition(seatX, seatY, seatZ)
            player.SetAngle(0.0, 0.0, PodSeatHeadingDeg)
        else
            ObjectReference anchor = Game.GetFormFromFile(VaultAnchorId, VaultPlugin) as ObjectReference
            if anchor != None
                player.MoveTo(anchor, seatX - AnchorX, seatY - AnchorY, seatZ - AnchorZ, False, False)
                player.SetAngle(0.0, 0.0, PodSeatHeadingDeg)
            endif
        endif
        HoldInPod(player)
        Utility.Wait(0.15)
        Game.FadeOutGame(False, True, 0.0, 0.1, False)
    endif
    StartPodOpen(player)
EndFunction

Function NoteLooksStage20()
    looksSetStage20 = true
    RunPodExitHook(Game.GetPlayer())
    if applied < 20
        applied = 20
    endif
    if GetStage() < 20
        SetStage(20)
    endif
    TriggerVaultPodRecoveryAutosave(20)
EndFunction

bool Function IsPreworldLooksHandled()
    if !FadeHold
        return looksSetStage20 || podLooksDone
    endif
    return preworldLooksDone || looksSetStage20 || podLooksDone || UsePreworldRoom()
EndFunction

float Function PodEntryX()
    if PodOriginX != 0.0 || PodOriginY != 0.0
        return PodOriginX + PodEntryStep * Math.sin(PodHeading)
    endif
    return PodX
EndFunction

float Function PodEntryY()
    if PodOriginX != 0.0 || PodOriginY != 0.0
        return PodOriginY + PodEntryStep * Math.cos(PodHeading)
    endif
    return PodY + (PodEntryStep + 2.5)
EndFunction

float Function PodSafeX()
    if PodOriginX != 0.0 || PodOriginY != 0.0
        return PodOriginX + PodSafeStep * Math.sin(PodHeading)
    endif
    return PodX
EndFunction

float Function PodSafeY()
    if PodOriginX != 0.0 || PodOriginY != 0.0
        return PodOriginY + PodSafeStep * Math.cos(PodHeading)
    endif
    return PodEntryY() + (PodSafeStep - PodEntryStep)
EndFunction

float Function PodSeatPosX()
    if PodSeatX != 0.0 || PodSeatY != 0.0
        return PodSeatX
    endif
    if PodOriginX != 0.0 || PodOriginY != 0.0
        return PodOriginX + PodSeatStepM * Math.sin(PodHeading)
    endif
    return PodX
EndFunction

float Function PodSeatPosY()
    if PodSeatX != 0.0 || PodSeatY != 0.0
        return PodSeatY
    endif
    if PodOriginX != 0.0 || PodOriginY != 0.0
        return PodOriginY + PodSeatStepM * Math.cos(PodHeading)
    endif
    return PodY
EndFunction

Function HoldInPod(Actor player)
    if podHoldLayer == None
        podHoldLayer = InputEnableLayer.Create()
        if podHoldLayer != None
            podHoldLayer.DisablePlayerControls(true, true, true, true, true, false, true, false, true, true, true)
        endif
    endif
    Game.SetInChargen(true, true, false)
    Game.ForceFirstPerson()
    ObjectReference pod = Game.GetFormFromFile(PodAnimRefId, PodAnimPlugin) as ObjectReference
    if pod != None && pod.Is3DLoaded()
        pod.BlockActivation(true, true)
    endif
    Trace("pod_hold on seat=" + PodSeatPosX() + " " + PodSeatPosY() + " " + (PodZ + PodLift) + " heading=" + PodSeatHeadingDeg + " saving=locked")
EndFunction

Function RequestPreDefrostInPodAutosave(Actor player)
{D-V111-12: request an in-pod recovery autosave at defrost start while standing in the pod, never while mapSetupRunning.}
    if IsFix1OnlyPortTest() || podPreDefrostAutosaved || mapSetupRunning
        return
    endif
    if GameModeGlobal != None && (GameModeGlobal.GetValue() as int) == 2
        return
    endif
    if player == None || player.IsDead() || !player.Is3DLoaded() || !StandsInVault(player)
        return
    endif
    EnsureLoadHookRegistered(player)
    podPreDefrostAutosaved = true
    Game.SetInChargen(false, false, false)
    Game.RequestAutoSave()
    Trace("pod_start_save_written=true stage=" + GetStage() + " mapSetupRunning=" + mapSetupRunning)
    if !podExitDone && podHoldLayer != None
        Game.SetInChargen(true, true, false)
    endif
EndFunction

Function ReleasePodHold()
    if podHoldLayer != None
        podHoldLayer.Delete()
        podHoldLayer = None
        Game.SetInChargen(false, false, false)
    endif
    Trace("pod_hold off")
EndFunction

Function CompleteLooksStage20AfterPodExit()
    if !podExitDone
        return
    endif
    string by = podLooksBy
    if by == ""
        by = "Trigger"
    endif
    AdvanceTo(20, by)
    TriggerVaultPodRecoveryAutosave(20)
EndFunction

Function PodFallback(Actor player, string reason)
    ReleasePodHold()
    podExitPhase = 0
    if podAnimRef != None
        UnregisterForAnimationEvent(podAnimRef, "Done")
    endif
    bool preChoice = !podExitStarted && GetStage() <= 10
    podFellBack = true
    if preChoice
        float entryX = PodEntryX()
        float entryY = PodEntryY()
        float entryZ = PodZ + PodLift
        if player != None && player.IsInInterior() && StandsInVault(player)
            player.SetPosition(entryX, entryY, entryZ)
            player.SetAngle(0.0, 0.0, PodHeading)
        elseif player != None
            ObjectReference anchor = Game.GetFormFromFile(VaultAnchorId, VaultPlugin) as ObjectReference
            if anchor != None
                player.MoveTo(anchor, entryX - AnchorX, entryY - AnchorY, entryZ - AnchorZ, False, False)
                player.SetAngle(0.0, 0.0, PodHeading)
            endif
        endif
        Trace("pod_exit mode=safe_spawn fallback_from=cryopod_anim reason=" + reason)
        return
    endif
    float safeX = PodSafeX()
    float safeY = PodSafeY()
    float safeZ = PodZ + PodLift
    if player != None && player.IsInInterior() && StandsInVault(player)
        player.SetPosition(safeX, safeY, safeZ)
        player.SetAngle(0.0, 0.0, PodSafeHeading)
    elseif player != None
        ObjectReference anchor = Game.GetFormFromFile(VaultAnchorId, VaultPlugin) as ObjectReference
        if anchor != None
            player.MoveTo(anchor, safeX - AnchorX, safeY - AnchorY, safeZ - AnchorZ, False, False)
            player.SetAngle(0.0, 0.0, PodSafeHeading)
        endif
    endif
    podExitDone = true
    if applied < 15
        applied = 15
        Trace("stage 15 by=safe_spawn")
    endif
    if GetStage() < 15
        SetStage(15)
    endif
    Trace("pod_exit mode=safe_spawn fallback_from=cryopod_anim reason=" + reason)
    CompleteLooksStage20AfterPodExit()
EndFunction

Function StartPodOpen(Actor player)
    if podExitDone || podExitStarted
        return
    endif
    if PodExitMode != "cryopod_anim"
        RunPodExitHook(player)
        CompleteLooksStage20AfterPodExit()
        return
    endif
    if !PodAnimReady()
        podExitStarted = true
        PodFallback(player, "no_pod_plugin")
        return
    endif
    if podFellBack
        podExitStarted = true
        float safeX = PodSafeX()
        float safeY = PodSafeY()
        float safeZ = PodZ + PodLift
        if player != None && player.IsInInterior() && StandsInVault(player)
            player.SetPosition(safeX, safeY, safeZ)
            player.SetAngle(0.0, 0.0, PodSafeHeading)
        endif
        podExitDone = true
        if applied < 15
            applied = 15
            Trace("stage 15 by=safe_spawn")
        endif
        if GetStage() < 15
            SetStage(15)
        endif
        CompleteLooksStage20AfterPodExit()
        return
    endif
    podExitStarted = true
    if applied < 15
        applied = 15
        Trace("stage 15 by=cryopod_anim")
    endif
    if GetStage() < 15
        SetStage(15)
    endif
    podAnimRef = Game.GetFormFromFile(PodAnimRefId, PodAnimPlugin) as ObjectReference
    if podAnimRef == None
        PodFallback(player, "no_pod_ref")
        return
    endif
    if !podAnimRef.Is3DLoaded()
        podAnimRef.WaitFor3DLoad()
        if !podAnimRef.Is3DLoaded()
            PodFallback(player, "not_loaded")
            return
        endif
    endif
    ObjectReference staticPod = Game.GetFormFromFile(PodStaticRefId, PodStaticRefPlugin) as ObjectReference
    if staticPod != None && !staticPod.IsDisabled()
        staticPod.DisableNoWait()
    endif
    if podHoldLayer == None
        HoldInPod(player)
    endif
    RequestPreDefrostInPodAutosave(player)
    RegisterForAnimationEvent(podAnimRef, "Done")
    bool accepted = podAnimRef.PlayAnimation(PodOpenEvent)
    Trace("pod_open play=" + PodOpenEvent + " accepted=" + accepted)
    if !accepted
        UnregisterForAnimationEvent(podAnimRef, "Done")
        PodFallback(player, "play_refused")
        return
    endif
    podDoorDone = false
    podExitPhase = 1
    podOpenStartedAt = Utility.GetCurrentRealTime()
    StartTimer(0.1, 8)
EndFunction

Function HandlePodAnimTimer(Actor player)
    if podExitDone || !podExitStarted
        return
    endif
    if podExitPhase == 1
        if !podDoorDone && player != None
            float curDx = player.GetPositionX() - PodSeatPosX()
            float curDy = player.GetPositionY() - PodSeatPosY()
            if Math.sqrt(curDx * curDx + curDy * curDy) > PodPushToleranceM
                UnregisterForAnimationEvent(podAnimRef, "Done")
                PodFallback(player, "pushed")
                return
            endif
        endif
        if podDoorDone
            if podAnimRef != None
                UnregisterForAnimationEvent(podAnimRef, "Done")
            endif
            podAnimOpened = true
            ReleasePodHold()
            Trace("pod_step_out by=walk")
            podExitPhase = 2
            podStepOutStartedAt = Utility.GetCurrentRealTime()
            StartTimer(0.1, 8)
            return
        endif
        float openElapsed = Utility.GetCurrentRealTime() - podOpenStartedAt
        if openElapsed >= PodOpenTimeoutS
            if podAnimRef != None
                UnregisterForAnimationEvent(podAnimRef, "Done")
            endif
            PodFallback(player, "open_timeout")
            return
        endif
        StartTimer(0.1, 8)
        return
    endif
    if podExitPhase == 2
        if player != None
            float px = player.GetPositionX()
            float py = player.GetPositionY()
            float pz = player.GetPositionZ()
            float dx = px - PodSeatPosX()
            float dy = py - PodSeatPosY()
            float walked = Math.sqrt(dx * dx + dy * dy)
            if walked >= 1.0
                podExitDone = true
                podExitPhase = 0
                Trace("pod_exit mode=cryopod_anim hook_stage=15 moved=true pos=" + px + " " + py + " " + pz + " heading=" + player.GetAngleZ() + " open_s=" + podLastOpenDuration + " by=walk")
                CompleteLooksStage20AfterPodExit()
                return
            endif
            float walkElapsed = Utility.GetCurrentRealTime() - podStepOutStartedAt
            if walkElapsed >= PodExitTimeoutS
                podExitDone = true
                podExitPhase = 0
                Trace("pod_exit mode=cryopod_anim hook_stage=15 moved=false pos=" + px + " " + py + " " + pz + " heading=" + player.GetAngleZ() + " open_s=" + podLastOpenDuration + " by=timeout")
                CompleteLooksStage20AfterPodExit()
                return
            endif
        endif
        StartTimer(0.1, 8)
    endif
EndFunction

Function RunPodExitHook(Actor player)
{Stage 15 pod-exit seam: places the player clear of the cryo pod facing PodSafeHeading (safe_spawn) or invokes StartPodOpen for cryopod_anim.}
    if podExitDone
        return
    endif
    if PodExitMode == "cryopod_anim" && PodAnimReady() && !podFellBack
        if !podExitStarted
            float animX = PodSeatPosX()
            float animY = PodSeatPosY()
            float animZ = PodZ + PodLift
            float animHdg = PodSeatHeadingDeg
            if player != None
                animX = player.GetPositionX()
                animY = player.GetPositionY()
                animZ = player.GetPositionZ()
                animHdg = player.GetAngleZ()
            endif
            if applied < 15
                applied = 15
                Trace("stage 15 by=" + PodExitMode)
            endif
            if GetStage() < 15
                SetStage(15)
            endif
            Trace("pod_exit mode=cryopod_anim_hook hook_stage=15 moved=false pos=" + animX + " " + animY + " " + animZ + " heading=" + animHdg)
        endif
        return
    endif
    podExitDone = true
    if applied < 15
        applied = 15
        Trace("stage 15 by=" + PodExitMode)
    endif
    if GetStage() < 15
        SetStage(15)
    endif
    if PodExitMode == "safe_spawn" || podFellBack
        float safeX = PodSafeX()
        float safeY = PodSafeY()
        float safeZ = PodZ + PodLift
        bool moved = false
        if player != None && player.IsInInterior() && StandsInVault(player)
            player.SetPosition(safeX, safeY, safeZ)
            player.SetAngle(0.0, 0.0, PodSafeHeading)
            moved = true
        endif
        float outX = safeX
        float outY = safeY
        float outZ = safeZ
        if player != None
            outX = player.GetPositionX()
            outY = player.GetPositionY()
            outZ = player.GetPositionZ()
        endif
        Trace("pod_exit mode=" + PodExitMode + " hook_stage=15 moved=" + moved + " pos=" + outX + " " + outY + " " + outZ + " heading=" + PodSafeHeading)
        return
    endif
    float curX = PodX
    float curY = PodY
    float curZ = PodZ + PodLift
    float curHdg = PodHeading
    if player != None
        curX = player.GetPositionX()
        curY = player.GetPositionY()
        curZ = player.GetPositionZ()
        curHdg = player.GetAngleZ()
    endif
    Trace("pod_exit mode=" + PodExitMode + " hook_stage=15 moved=false pos=" + curX + " " + curY + " " + curZ + " heading=" + curHdg)
EndFunction

Function ApplyStage(int n, string by)
    if n <= applied
        return
    endif
    if n == 20 && !podExitDone && PodAnimReady() && !podFellBack
        if !podExitStarted
            podLooksDone = true
            podLooksHow = "stage_20"
            podLooksBy = by
            StartPodOpen(Game.GetPlayer())
        endif
        return
    endif
    applied = n
    Trace("stage " + n + " by=" + by)
    if n == 10
        SetObjectiveDisplayed(10)
        SetActive(True)
    elseif n == 15
        RunPodExitHook(Game.GetPlayer())
    elseif n == 20
        RunPodExitHook(Game.GetPlayer())
        QueueSharedMapSetup("stage_20")
        TriggerVaultPodRecoveryAutosave(n)               ; D-LIFT-16: waits for the setup just queued (RunQueuedMapSetup requests it)
    elseif n == 40
        ClearVaultSaveLock()
        if ArrivalBeatSeconds > 0.0
            arrivalObjectivePending = true                   ; pip-exit lane: ticked at the END of the arrival beat (stage 200)
        else
            SetObjectiveCompleted(10)
        endif
    elseif n == 200
        if arrivalObjectivePending
            arrivalObjectivePending = false
            SetObjectiveCompleted(10)
        endif
        if LandingHandoff != "single_quest"
            CompleteQuest()
        else
            SetObjectiveDisplayed(10, False)
            SetActive(False)
        endif
        StartLandingQuests()
        ClearVaultSaveLock()
        ReleaseStoryLandingFade()
    elseif n == 210
        CompleteQuest()
        StartLandingQuests()
        ClearVaultSaveLock()
    endif
EndFunction

Function ClearVaultSaveLock()
    ; D-V111-13: the vault save relock is gone, so nothing starts timer 6 or sets vaultSavingRelocked any more; both are
    ; still cleared here for a save written by an older build.
    CancelTimer(6)
    CancelTimer(7)
    if vaultSavingRelocked
        vaultSavingRelocked = false
        Game.SetInChargen(false, false, false)
    endif
EndFunction

Function AdvanceTo(int n, string by = "Trigger")
{SetStage, then the stage's actions with explicit B6 cause (OnStageSet never fired on the mission's quest, 18 Oct, so nothing relies on it).}
    string cause = by
    if n == 40 && exitUsedFallback
        cause = "fallback"
    endif
    pendingStage = n
    pendingStageBy = cause
    SetStage(n)
    ApplyStage(n, cause)
EndFunction

Event OnStageSet(int auiStageID, int auiItemID)
    if auiStageID == 20
        TriggerVaultPodRecoveryAutosave(20)
    endif
    if auiStageID == 20 && looksSetStage20
        return
    endif
    string cause = "other"
    if auiStageID == pendingStage
        cause = pendingStageBy
    endif
    ApplyStage(auiStageID, cause)
EndEvent

; Shared OnTimer ownership: IDs 1=stage/lift tick, 2=mode box wait trace, 4=Warfare fade, 5=Story landing guard/fade, 6=unused (was the vault save relock, removed by D-V111-13; an id 6 ends at the id != 1 return), 7=pod autosave retry, 8=pod open/walk-out, 9=wrist 3D HasNode log, 10=baton 0.5 s auto-draw, 11=scene hold safety, 12=Pip-Boy first open/close, 13=arrival beat end (fix1), 14=landing fade in held for a loading menu (fix1), 15=lift platform read-back (fix1), 16=Pip-Boy key-hold refresh: global to 0 (fix1 integration), 17=Pip-Boy key-hold refresh: global back to 1 (fix1 integration).
Event OnTimer(int aiTimerID)
    if aiTimerID == 11
        SceneHoldSafetyRelease()                             ; pip-exit lane: no scripted hold outlives its safety timer
        return
    endif
    if aiTimerID == 12
        HandlePipboyOpenTimer()
        return
    endif
    if aiTimerID == 16
        RefreshPipboyKeyHold(1)                              ; fix1 integration: key-hold global to 0 for the gap
        return
    endif
    if aiTimerID == 17
        RefreshPipboyKeyHold(2)                              ; fix1 integration: and back to 1
        return
    endif
    if aiTimerID == 15
        LogLiftPlatformReadback()                            ; fix1: real read-back for the lift platform row
        return
    endif
    if aiTimerID == 13
        HandleArrivalBeatTimer()                             ; fix1: the end of the arrival beat runs the landing check
        return
    endif
    if aiTimerID == 14
        HandleLandingFadeTimer()                             ; fix1: a fade in held for a loading menu asks again
        return
    endif
    if aiTimerID == 10
        DrawEquippedBatonAfterPickup(Game.GetPlayer())
        return
    endif
    if aiTimerID == 8
        HandlePodAnimTimer(Game.GetPlayer())
        return
    endif
    if aiTimerID == 9
        LogPipboyWrist3DNodes(Game.GetPlayer())
        return
    endif
    if aiTimerID == 7
        TriggerVaultPodRecoveryAutosave(GetStage())
        return
    endif
    if aiTimerID == 5
        if SinglePassLandingFade
            if loadingMenuClosedSeen || landingFadeGuardRan || !landingAwaitingFadeIn || surfaceFadeInDone || surfaceCogWaiting3D
                return
            endif
            landingFadeGuardRan = true
            BeginSurfaceCogWait3D(Game.GetPlayer(), "guard")
            return
        endif
        Actor storyPlayer = Game.GetPlayer()
        if storyPlayer == None || storyPlayer.IsInInterior()
            return
        endif
        storyFadeTicks += 1
        if storyPlayer.Is3DLoaded()
            Game.ShowFirstPersonGeometry(true)
            Game.FadeOutGame(False, True, 0.0, 0.1, False)
            Game.SetInChargen(false, false, false)
            Game.SetCharGenHUDMode(0)
            Trace("story fade reassert tick=" + storyFadeTicks)
        endif
        if storyFadeTicks < 3
            StartTimer(2.5, 5)
        endif
        return
    endif
    if aiTimerID == 4
        warfareFadeTicks += 1
        Game.ShowFirstPersonGeometry(true)
        Game.FadeOutGame(False, True, 0.0, 0.1, False)
        Game.SetInChargen(false, false, false)
        Game.SetCharGenHUDMode(0)
        Trace("warfare fade reassert tick=" + warfareFadeTicks)
        if warfareFadeTicks < 2
            StartTimer(2.5, 4)
        endif
        return
    endif
    if aiTimerID == 2
        if modeBoxWaiting
            modeBoxWaitSeconds += 60
            Trace("mode box waiting s=" + modeBoxWaitSeconds)
            StartTimer(60.0, 2)
        endif
        return
    endif
    if aiTimerID != 1
        return
    endif
    Actor player = Game.GetPlayer()
    EnsureLoadHookRegistered(player)
    int stage = GetStage()
    if stage > applied && !(stage == 20 && looksSetStage20)
        string extCause = "other"
        if stage == pendingStage
            extCause = pendingStageBy
        endif
        ApplyStage(stage, extCause)
    endif
    ticks += 1
    if stage == 0
        ; Starfield's Utility.psc has no IsInMenuMode (PC precheck, 19 Oct): loaded 3D is the only wait
        if !player.Is3DLoaded()
            if ticks % 10 == 0
                ; a wait that does not end (a move or a centering that moved nobody) leaves this line, not silence
                Trace("waiting for the 3d tick=" + ticks + " vault_moves=" + vaultMoves + " centered=" + centered + " cell=" + player.GetParentCell())
            endif
            StartTimer(1.0, 1)                               ; the game is still loading
            return
        endif
        if UsePreworldRoom()
            PrepareStartRoomUi("timer")
            if !startRoomEntered
                if startRoomMoves > 0 && StandsInStartRoom(player)
                    startRoomEntered = true
                    Trace("enter start room confirmed after the load pos=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ() + " cell=" + player.GetParentCell())
                else
                    startRoomEntered = EnterStartRoom(player)
                endif
            endif
            if !startRoomEntered
                StartTimer(1.0, 1)
                return
            endif
        else
            if !PodAnimReady()
                FadeIn("timer")                                  ; once: the start may still be in its 3D wait
            endif
            if !entered
                if vaultMoves > 0 && StandsInVault(player)
                    ; the start's move took once the load was through (the cell check right after a MoveTo during the first
                    ; load is unverified): no second move, which would be a second loading screen
                    entered = true
                    Trace("enter vault confirmed after the load pos=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ() + " cell=" + player.GetParentCell())
                else
                    entered = EnterVault(player)             ; the temporary-anchor mode after its centering, or a missed move
                endif
            endif
            if !entered
                StartTimer(1.0, 1)                           ; retried each second
                return
            endif
        endif
        HoldOffPass(2)                                       ; once the game runs: a quest that started after the first pass
        int chosenMode = RunModeChoiceChain(player)
        if chosenMode == 2
            return
        elseif GetStage() < 10
            if ClearInventory
                ResetInventory(player)
                FillO2(player)
            endif
            if PodAnimReady() && !podFellBack
                HoldInPod(player)
                if !podChecked && player.Is3DLoaded()
                    CheckPod(player)
                endif
            endif
            AdvanceTo(10)
            startedAt = Utility.GetCurrentRealTime()
            if PodAnimReady() && !podFellBack
                EnsureFadedInForChoice()
            endif
        endif
    elseif stage == 5
        if GameModeGlobal != None && (GameModeGlobal.GetValue() as int) == 1
            if !entered
                entered = EnterVault(player)
            endif
            if !entered
                StartTimer(1.0, 1)
                return
            endif
            if ClearInventory
                ResetInventory(player)
                FillO2(player)
            endif
            AdvanceTo(10)
            startedAt = Utility.GetCurrentRealTime()
        endif
    elseif stage == 10
        if !podChecked && player.Is3DLoaded()
            CheckPod(player)
        endif
        EnsureVaultInteractivesRegistered()
        if !podExitStarted
            if preworldLooksDone
                preworldLooksDone = false
                looksSetStage20 = true
                podLooksDone = true
                podLooksHow = preworldLooksHow
                podLooksBy = preworldLooksBy
                Trace("looks done: " + preworldLooksHow)
            elseif !podLooksDone
                looksSetStage20 = true
                podLooksDone = true
                podLooksHow = "pod start choice=none rule=D-V111-10"
                podLooksBy = "Trigger"
                Trace("pod start choice=none rule=D-V111-10")
            endif
            EnsureFadedInForChoice()
            StartPodOpen(player)
        endif
    elseif stage == 20 || stage == 30
        if !podChecked && player.Is3DLoaded() && StandsInVault(player)
            CheckPod(player)
        endif
        if liftPairActive || liftPairTransferPending || surfaceMovedAt > 0.0 || landingAwaitingFadeIn || surfaceCogWaiting3D || surfaceCogRising || interiorLiftDescending
            if liftPairActive
                PrepareArrivalMarkerDuringRide()
            endif
            CheckPairedLiftRide(player)
            if GetStage() >= 40
                PreAttachArrivalMarker(player)
            endif
        else
            InVault(player, stage)
        endif
    elseif stage == 40
        GuardedCheckLanding(player)                          ; fix1: timer 13 (the beat's end) runs the same check
    elseif stage == 200
        if arrivedAt > 0.0 && (!surfaceCogSettle5Logged || !surfaceCogSettle15Logged || !surfaceCogSettle30Logged)
            float settleT = Utility.GetCurrentRealTime() - arrivedAt
            bool doSettle5 = !surfaceCogSettle5Logged && settleT >= 5.0
            bool doSettle15 = !surfaceCogSettle15Logged && settleT >= 15.0
            bool doSettle30 = !surfaceCogSettle30Logged && settleT >= 30.0
            if doSettle5 || doSettle15 || doSettle30
                float sxSettle = 0.0
                float sySettle = 0.0
                float szSettle = 0.0
                float sPadDist = 0.0
                if player != None
                    sxSettle = player.GetPositionX()
                    sySettle = player.GetPositionY()
                    szSettle = player.GetPositionZ()
                    float sdx = sxSettle - (ArrivalX + MergeOffsetX)
                    float sdy = sySettle - (ArrivalY + MergeOffsetY)
                    sPadDist = Math.sqrt(sdx * sdx + sdy * sdy)
                endif
                string sCogSt = GetPairCogState(ActiveLiftPairId)
                if doSettle5
                    surfaceCogSettle5Logged = true
                    Trace("lift_pair surface_cog settle t=" + settleT + " pos=" + sxSettle + " " + sySettle + " " + szSettle + " pad_dist=" + sPadDist + " state=" + sCogSt)
                endif
                if doSettle15
                    surfaceCogSettle15Logged = true
                    Trace("lift_pair surface_cog settle t=" + settleT + " pos=" + sxSettle + " " + sySettle + " " + szSettle + " pad_dist=" + sPadDist + " state=" + sCogSt)
                endif
                if doSettle30
                    surfaceCogSettle30Logged = true
                    Trace("lift_pair surface_cog settle t=" + settleT + " pos=" + sxSettle + " " + sySettle + " " + szSettle + " pad_dist=" + sPadDist + " state=" + sCogSt)
                endif
            endif
        endif
        if liftPairActive || liftPairTransferPending || surfaceMovedAt > 0.0 || landingAwaitingFadeIn || surfaceCogWaiting3D || surfaceCogRising || interiorLiftDescending
            CheckPairedLiftRide(player)
        else
            CheckReturnLift(player)
        endif
        ReleaseLiftHoldAfterLaterRide()                      ; pip-exit second reader: CheckLanding never runs at stage 200
    endif
    if GetStage() < 200 && ticks % 5 == 0
        Trace("status stage=" + GetStage() + " pos=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ() + " cell=" + player.GetParentCell() + " world=" + player.GetWorldSpace())
    endif
    int curStage = GetStage()
    if curStage < 200 && curStage != 1
        if liftPairActive || liftPairTransferPending || surfaceMovedAt > 0.0 || landingAwaitingFadeIn || surfaceCogWaiting3D || surfaceCogRising || interiorLiftDescending || curStage == 40
            StartTimer(0.15, 1)
        else
            StartTimer(1.0, 1)
        endif
    elseif curStage == 200
        if liftPairActive || liftPairTransferPending || returnSurfacePending || surfaceMovedAt > 0.0 || landingAwaitingFadeIn || surfaceCogWaiting3D || surfaceCogRising || interiorLiftDescending
            StartTimer(0.15, 1)
        elseif player.IsInInterior() || Near(player, ArrivalX + MergeOffsetX, ArrivalY + MergeOffsetY, ArrivalZ, 20.0)
            StartTimer(1.0, 1)
        else
            StartTimer(5.0, 1)
        endif
    endif
EndEvent

bool Function IsNewGame(float days, int level)
{The new-game guard (make_newgame.py is_new_game is the same rule, tested there). Only the engine's New Game (and New
 Game+) should start the startup quest (supported hypothesis: the precedent's start, and MQ101's NG+ entry); a save the
 player made, or one that gains this plugin, should never start it, and a session started with coc from the main menu
 does not either (Install's map test, 28 Oct, found MQ101, the startup quest then, not running; supported hypothesis).
 So days and level are the whole guard: they keep out a New Game+ and a console start on a played save (a game day or
 more, or above level 1). A console start in a session under a day at level 1 (a coc session from the main menu: the
 map test read days=0.333532 level=1) passes it and runs the whole start, as a New Game does: the move into the vault,
 the hold-off, the write and the fade. The opening-stage test of newgame_v9 (21 Oct review on #393) has nothing left to
 judge: MQ101 never runs.}
    return days < MaxNewGameDays && level <= MaxNewGameLevel
EndFunction

Function HoldOffPass(int pass)
{Pass 1 runs in the start, right after the move; pass 2 once the vault has loaded, at least a tick later. With MQ101
 never started, pass 2 is for a quest that started meanwhile (MQ00 is start-game enabled) and, if something had started
 MQ101 and pass 1 stopped it, for what its stage 9000 starts: MQ101PostQuest and (unless the player has entered the
 Unity) MQ_TutorialQuest_Misc04 (PC read 19 Oct, NG-N1; Stop() does not wait for that). What each pass stopped is in the
 log (make_newgame.py log, held_off_by_pass).}
    int stopped = 0
    int i = 0
    while i < HoldOff.Length
        Quest q = HoldOff[i]
        if q != None && q.IsRunning()
            q.Stop()
            stopped += 1
            Trace("held off " + q + " running_after=" + q.IsRunning() + " pass=" + pass)
        else
            Trace("not running " + q + " pass=" + pass)
        endif
        i += 1
    endwhile
    Trace("hold-off pass " + pass + " stopped=" + stopped + " of " + HoldOff.Length)
EndFunction

bool Function EnterVault(Actor player)
    ObjectReference anchor = Game.GetFormFromFile(VaultAnchorId, VaultPlugin) as ObjectReference
    if anchor == None
        if AnchorTemporary
            return CenterOnVault()
        endif
        Trace("vault anchor " + VaultPlugin + ":" + VaultAnchorId + " does not resolve")
        return false
    endif
    bool useSeat = PodAnimReady() && !podFellBack
    float targetX = PodEntryX()
    float targetY = PodEntryY()
    float targetZ = PodZ + PodLift
    float targetHdg = PodHeading
    string enterMode = "entry_point"
    if useSeat
        targetX = PodSeatPosX()
        targetY = PodSeatPosY()
        targetHdg = PodSeatHeadingDeg
        enterMode = "pod_seat"
    endif
    player.MoveTo(anchor, targetX - AnchorX, targetY - AnchorY, targetZ - AnchorZ, False, False)
    vaultMoves += 1
    player.SetAngle(0.0, 0.0, targetHdg)
    bool ok = player.GetParentCell() == anchor.GetParentCell()
    Trace("enter vault ok=" + ok + " pos=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ() + " target=" + targetX + " " + targetY + " " + targetZ + " cell=" + player.GetParentCell() + " mode=" + enterMode)
    if ok && useSeat
        HoldInPod(player)
    endif
    if ok && TestModeGlobal != None && TestModeGlobal.GetValue() != 0.0
        Debug.Notification("Vault 111")
    endif
    return ok
EndFunction

Function CheckPod(Actor player)
{Where the player stands the first tick they are loaded after the move into the pod: the "pod settle" line (PodRadius,
 PodDrop). In run 3 of 28 Oct that tick came after the game had already put the sunk player on the COC marker.}
    podChecked = true
    float sampleStart = Utility.GetCurrentRealTime()
    float sampleX = player.GetPositionX()
    float sampleY = player.GetPositionY()
    float sampleZ = player.GetPositionZ()
    bool checkSeat = PodAnimReady() && !podFellBack && !podExitStarted && GetStage() < 15
    float targetX = PodEntryX()
    float targetY = PodEntryY()
    if checkSeat
        targetX = PodSeatPosX()
        targetY = PodSeatPosY()
    endif
    float targetZ = PodZ + PodLift
    float dx = sampleX - targetX
    float dy = sampleY - targetY
    float distXY = Math.sqrt(dx * dx + dy * dy)
    float drop = targetZ - sampleZ
    bool pushed = false
    bool ok = false
    if checkSeat
        pushed = distXY > PodPushToleranceM
        ok = !pushed && drop <= PodDrop
    else
        ok = dx * dx + dy * dy <= PodRadius * PodRadius && drop <= PodDrop
    endif
    float sampledHeading = player.GetAngleZ()
    bool sampledLoaded = player.Is3DLoaded()
    Cell sampledCell = player.GetParentCell()
    WorldSpace sampledWorld = player.GetWorldSpace()
    float sampleEnd = Utility.GetCurrentRealTime()
    Trace("pod settle ok=" + ok + " pos=" + sampleX + " " + sampleY + " " + sampleZ + " dx=" + dx + " dy=" + dy + " drop=" + drop + " target=" + targetX + " " + targetY + " " + targetZ + " heading=" + sampledHeading + " loaded=" + sampledLoaded + " cell=" + sampledCell + " world=" + sampledWorld + " sample_start=" + sampleStart + " sample_end=" + sampleEnd + " pushed=" + pushed)
    if pushed && checkSeat
        PodFallback(player, "pushed")
    endif
EndFunction

bool Function StandsInVault(Actor player)
{True when the vault anchor resolves and the player stands in its cell.}
    ObjectReference anchor = Game.GetFormFromFile(VaultAnchorId, VaultPlugin) as ObjectReference
    return anchor != None && player.GetParentCell() == anchor.GetParentCell()
EndFunction

bool Function CenterOnVault()
{The temporary-anchor mode (AnchorTemporary): the COC marker resolves to None while the vault is unloaded, so the cell is
 loaded with Debug.CenterOnCell on VaultCell (CenterOnCell(string asCellname), FO4's signature and Starfield's: its
 Debug.psc in ContentResources.zip, read 29 Oct; whether it works in retail is unverified: the log line "centered on
 ..." and the "enter vault ok=" line after it are the proof) and false is returned, so the caller's 1 s retry resolves
 the now-loaded marker and does the MoveTo. Bounded once the player's 3D is in: the first call centers; after
 CenterTicks tries without the anchor resolving one more centering at most; past that a failure line every 10 tries,
 never a loop. The tries after the first are the timer's, which waits for the player's 3D before it tries, so a
 centering during the first load that moves nobody leaves the 3D out and none of this follows: the timer's "waiting
 for the 3d" line every 10 ticks is then the only trace. The guard has run before the first call (Begin's order), so
 a centering never re-judges it. Whether a centering during the first load ends that load in the vault, as a MoveTo
 does, is unverified: the installed port's anchor is persistent.}
    centerTries += 1
    if centered == 0 || (centered == 1 && centerTries > CenterTicks)
        centered += 1
        Debug.CenterOnCell(VaultCell)
        Trace("centered on " + VaultCell + " attempt=" + centered + " tick=" + centerTries + ": temporary anchor " + VaultPlugin + ":" + VaultAnchorId + " does not resolve before the cell loads")
    elseif centerTries > CenterTicks && centerTries % 10 == 0
        Trace("vault anchor " + VaultPlugin + ":" + VaultAnchorId + " does not resolve after " + centerTries + " ticks and " + centered + " centerings on " + VaultCell + ": the temporary-anchor start failed")
    endif
    return false
EndFunction

Function ResetInventory(Actor player)
{The starting inventory reset (NG-K8), once, when the player is confirmed in the vault: strips Starfield starter
 armor/watch silently via StripStarterItemsSilently when SilentStarterStrip is true before RemoveAllItems(None, false,
 false) — written with FO4's arguments; whether quest items stay is unverified: the count before and after is logged
 — then adds and equips the vault suit when the build names one.}
    StripStarterItemsSilently(player)
    if VaultSuitId > 0
        Armor suit = Game.GetFormFromFile(VaultSuitId, VaultPlugin) as Armor
        if suit == None
            Trace("vault suit " + VaultPlugin + ":" + VaultSuitId + " does not resolve")
            return
        endif
        player.AddItem(suit, 1, true)
        player.EquipItem(suit, false, true)
        Trace("vault suit equipped " + suit + " worn=" + player.IsEquipped(suit))
    else
        if VaultSuitFallbackId > 0 && VaultSuitFallbackPlugin != ""
            Armor fallbackSuit = Game.GetFormFromFile(VaultSuitFallbackId, VaultSuitFallbackPlugin) as Armor
            if fallbackSuit != None
                player.AddItem(fallbackSuit, 1, true)
                player.EquipItem(fallbackSuit, false, true)
                Trace("vault suit fallback equipped " + fallbackSuit + " worn=" + player.IsEquipped(fallbackSuit) + " id=" + VaultSuitFallbackId)
            else
                Trace("vault suit fallback " + VaultSuitFallbackPlugin + ":" + VaultSuitFallbackId + " does not resolve")
            endif
        endif
    endif
EndFunction

int Function StripStarterItemsSilently(Actor player)
{Shared silent starter strip + RemoveAllItems helper called by both Story ResetInventory and Warfare RunWarfareBranch.}
    int before = player.GetItemCount(None)
    int stripped = 0
    if SilentStarterStrip
        bool useExplicit = StarterStripItems != None && StarterStripItems.Length > 0
        int[] fallbackIds = new int[12]
        int loopLen = 0
        if useExplicit
            loopLen = StarterStripItems.Length
        else
            fallbackIds[0] = 0x001E2B17
            fallbackIds[1] = 0x001E2B18
            fallbackIds[2] = 0x001E2B19
            fallbackIds[3] = 0x0001D1E7
            fallbackIds[4] = 0x0001D1D7
            fallbackIds[5] = 0x000D4893
            fallbackIds[6] = 0x00052792
            fallbackIds[7] = 0x0005278E
            fallbackIds[8] = 0x002EDF1F
            fallbackIds[9] = 0x00029C7A
            fallbackIds[10] = 0x00104631
            fallbackIds[11] = 0x00104632
            loopLen = fallbackIds.Length
        endif
        int si = 0
        while si < loopLen
            Form item = None
            if useExplicit
                item = StarterStripItems[si]
            else
                item = Game.GetFormFromFile(fallbackIds[si], "Starfield.esm")
            endif
            if item != None
                bool worn = player.IsEquipped(item)
                if worn
                    player.UnequipItem(item, false, true)
                endif
                int count = player.GetItemCount(item)
                if count > 0
                    player.RemoveItem(item, count, true)
                    stripped += count
                elseif worn
                    stripped += 1
                endif
            endif
            si += 1
        endwhile
    endif
    player.RemoveAllItems(None, false, false)
    int after = player.GetItemCount(None)
    Trace("inventory starter_strip silent=" + SilentStarterStrip + " stripped=" + stripped + " left=" + after)
    Trace("inventory cleared removed=" + (before - after) + " left=" + after)
    return after
EndFunction

Function FillO2(Actor player)
{The O2/CO2 dial without a suit (S13 row 2b), once, right after the reset: ModValue (what console modav does) tops
 O2Capacity up to O2CapacityAmount, so a second call adds nothing. The value stays in the save. Starfield's hazards
 themselves are switched off by holding off SQ_ENV (the HoldOff list), not here.}
    if O2Capacity == None || O2CapacityAmount <= 0.0
        return
    endif
    float added = O2CapacityAmount - player.GetValue(O2Capacity)
    if added > 0.0
        player.ModValue(O2Capacity, added)
    else
        added = 0.0
    endif
    Trace("o2 capacity added=" + added + " value=" + player.GetValue(O2Capacity))
EndFunction

Function InVault(Actor player, int stage)
    if !player.IsInInterior()
        return
    endif
    EnsureVaultInteractivesRegistered()
    if stage == 20 && CogDoorId > 0 && TestModeGlobal != None && TestModeGlobal.GetValue() != 0.0
        ObjectReference cogDoor = Game.GetFormFromFile(CogDoorId, VaultPlugin) as ObjectReference
        if Near(player, ConsoleX, ConsoleY, ConsoleZ, ConsoleRadius)
            if cogDoor != None
                int before = cogDoor.GetOpenState()
                if before != 1 && before != 2
                    cogDoor.SetOpen(True)
                endif
                Trace("cog door open_state before=" + before + " after=" + cogDoor.GetOpenState())
            else
                Trace("cog door " + VaultPlugin + ":" + CogDoorId + " does not resolve")
            endif
            stage = 30
            AdvanceTo(30)
        elseif cogDoor != None
            int doorState = cogDoor.GetOpenState()
            if doorState == 1 || doorState == 2
                Trace("cog door opened directly open_state=" + doorState)
                stage = 30
                AdvanceTo(30, "other")
            endif
        endif
    endif
    if CogDoorId > 0 && stage < 30
        asked = false
        return
    endif
    bool onPlatform = Near(player, PlatformX, PlatformY, PlatformZ, PlatformRadius)
    if !onPlatform
        asked = false
        return
    endif
    if asked
        return
    endif
    PromptVaultExitLift(player)
EndFunction

int Function UnspentSpecialPool(Actor player)
    int total = 0
    int resolved = 0
    int i = 0
    while i < 7
        ActorValue sAv = Game.GetFormFromFile(0x000810 + i, "FO4SFCoreValues.esm") as ActorValue
        float v = 0.0
        bool have = false
        if player != None && sAv != None
            v = player.GetValue(sAv)
            if v >= 1.0 && v <= 10.0
                have = true
            endif
        endif
        if !have
            GlobalVariable pGlob = Game.GetFormFromFile(0x000880 + i, "FO4SFCoreValues.esm") as GlobalVariable
            if pGlob != None
                float gv = pGlob.GetValue()
                if gv >= 1.0 && gv <= 10.0
                    v = gv
                    have = true
                endif
            endif
        endif
        if have
            total += v as int
            resolved += 1
        endif
        i += 1
    endwhile
    if resolved < 7
        return 0
    endif
    int rem = 40 - total
    if rem < 0
        return 0
    endif
    return rem
EndFunction

int Function ShowPausedExitLiftMenu(Actor player, bool descending = false)
{Opens paused FO4SF_LiftMenu (FO4SF_StartCardOpen 4.0/4.2->5.0->6.0/7.0/8.0) with 40-pt S.P.E.C.I.A.L. sync; returns 0=Ride, 2=Stay, or -1 to fall back.}
    if StartCardOpenGlobal == None || (TestModeGlobal != None && TestModeGlobal.GetValue() != 0.0)
        return -1
    endif
    int si = 0
    while si < 7
        GlobalVariable pGlob = Game.GetFormFromFile(0x000880 + si, "FO4SFCoreValues.esm") as GlobalVariable
        ActorValue sAv = Game.GetFormFromFile(0x000810 + si, "FO4SFCoreValues.esm") as ActorValue
        if pGlob != None && sAv != None && player != None
            float curVal = player.GetValue(sAv)
            if curVal >= 1.0 && curVal <= 10.0
                pGlob.SetValue(curVal)
            endif
        endif
        si += 1
    endwhile
    GlobalVariable reqGlob = Game.GetFormFromFile(0x000887, "FO4SFCoreValues.esm") as GlobalVariable
    if reqGlob != None
        if liftSpecConfirmed
            reqGlob.SetValue(1.0)
        else
            reqGlob.SetValue(0.0)
        endif
    endif
    if descending
        StartCardOpenGlobal.SetValue(4.2)
    else
        StartCardOpenGlobal.SetValue(4.0)
    endif
    float ackWait = 0.0
    float gVal = StartCardOpenGlobal.GetValue()
    while gVal > 0.5 && gVal < 4.5 && ackWait < 2.0
        Utility.Wait(0.1)
        ackWait += 0.1
        gVal = StartCardOpenGlobal.GetValue()
    endwhile
    if gVal < 4.5
        StartCardOpenGlobal.SetValue(0.0)
        Trace("lift menu fallback reason=unavailable gval=" + gVal)
        return -1
    endif
    Trace("lift menu open=1")
    float menuWait = 0.0
    while gVal >= 3.5 && gVal < 5.5 && menuWait < 3600.0
        Utility.Wait(0.1)
        menuWait += 0.1
        gVal = StartCardOpenGlobal.GetValue()
    endwhile
    StartCardOpenGlobal.SetValue(0.0)
    if reqGlob != None && reqGlob.GetValue() >= 0.5
        int ai = 0
        while ai < 7
            GlobalVariable pGlob2 = Game.GetFormFromFile(0x000880 + ai, "FO4SFCoreValues.esm") as GlobalVariable
            ActorValue sAv2 = Game.GetFormFromFile(0x000810 + ai, "FO4SFCoreValues.esm") as ActorValue
            if pGlob2 != None && sAv2 != None && player != None
                float chosen = pGlob2.GetValue()
                if chosen >= 1.0 && chosen <= 10.0
                    player.SetValue(sAv2, chosen)
                endif
            endif
            ai += 1
        endwhile
        reqGlob.SetValue(0.0)
        if UnspentSpecialPool(player) == 0
            liftSpecConfirmed = true
            Trace("lift menu special confirmed=1")
        else
            liftSpecConfirmed = false
        endif
    endif
    if gVal >= 7.5
        Trace("lift menu action=change_appearance")
        if player != None
            RegisterForMenuOpenCloseEvent("ChargenMenu")
            setupWaitingCreator = true
            Game.ShowRaceMenu(player, 1)
            float waitedCreator = 0.0
            while setupWaitingCreator && waitedCreator < LooksWait
                Utility.Wait(0.5)
                waitedCreator += 0.5
            endwhile
            UnregisterForMenuOpenCloseEvent("ChargenMenu")
            setupWaitingCreator = false
        endif
        asked = false
        return 2
    elseif gVal >= 5.5 && gVal < 6.5
        int remPool = UnspentSpecialPool(player)
        if remPool > 0
            liftSpecConfirmed = false
            Trace("lift menu ride_refused pool=" + remPool)
            return 1
        endif
        liftSpecConfirmed = true
        Trace("lift menu action=ride")
        return 0
    endif
    Trace("lift menu action=stay gval=" + gVal)
    return 2
EndFunction

Function PromptVaultExitLift(Actor player)
{Shows paused FO4SF_LiftMenu (or falls back to ExitMessage in test mode) on the Vault 111 elevator platform.}
    if liftPairActive || liftPairTransferred || liftPairTransferPending
        return
    endif
    asked = true                                             ; asked once per visit to the platform
    PrepareForLiftPlatform(player)
    Trace("lift platform waiting cage_door=open")
    int pausedBtn = ShowPausedExitLiftMenu(player, false)
    int button = pausedBtn
    if button < 0
        button = ExitMessage.Show()
    endif
    Trace("elevator prompt button=" + button)
    if button == 0
        int remVaultPool = UnspentSpecialPool(player)
        if (remVaultPool > 0 || (pausedBtn != 0 && !liftSpecConfirmed)) && (TestModeGlobal == None || TestModeGlobal.GetValue() == 0.0)
            Trace("elevator continue refused: special unconfirmed")
            if ExitNeedAttrMsg != None
                ExitNeedAttrMsg.Show()
            else
                Debug.Notification("Confirm S.P.E.C.I.A.L. before leaving Vault 111.")
            endif
            asked = false
            StartTimer(0.1, 1)
            return
        endif
        ReadH00SuspectsOnce()
        if LiftId > 0
            if exitFailures >= 3
                int fbBtn = 0
                if ExitFallbackMessage != None
                    fbBtn = ExitFallbackMessage.Show()
                endif
                Trace("elevator fallback prompt button=" + fbBtn + " failures=" + exitFailures)
                if fbBtn == 1
                    Trace("lift cage_door=closing")
                    if !StartPairedLiftRide(player, false)
                        if lastLiftRefusalReason == "play_refused" || lastLiftRefusalReason == "lift_unavailable"
                            Trace("lift_pair fallback_move dir=up reason=" + lastLiftRefusalReason)
                            QueueSharedMapSetup("fallback_move")
                            Surface(player)
                        else
                            asked = false
                        endif
                    endif
                else
                    FallbackExitToSurface(player)
                endif
            else
                Trace("lift cage_door=closing")
                if !StartPairedLiftRide(player, false)
                    if lastLiftRefusalReason == "play_refused" || lastLiftRefusalReason == "lift_unavailable"
                        Trace("lift_pair fallback_move dir=up reason=" + lastLiftRefusalReason)
                        QueueSharedMapSetup("fallback_move")
                        Surface(player)
                    else
                        asked = false
                    endif
                endif
            endif
        else
            Trace("lift cage_door=closing")
            QueueSharedMapSetup("fallback_move")
            Surface(player)
        endif
    elseif button == 1
        OpenLiftAttributeAllocation()
    else
        Trace("elevator stay")
    endif
EndFunction

; Shared OnAnimationEvent ownership: routes "Done" solely among surfaceCogRising, interiorLiftDescending, and liftPairActive.
Event OnAnimationEvent(ObjectReference akSource, string asEventName)
    if podAnimRef != None && akSource == podAnimRef
        if asEventName == "Done" && podExitPhase == 1
            float podElapsed = Utility.GetCurrentRealTime() - podOpenStartedAt
            if podElapsed >= PodOpenSeconds - PodDoneMargin
                podDoorDone = true
                podLastOpenDuration = podElapsed
                Trace("pod_open done elapsed=" + podElapsed + " ref=" + akSource)
            else
                Trace("pod_open ignored early_done elapsed=" + podElapsed)
            endif
        endif
        return
    endif
    if asEventName != "Done"
        return
    endif
    if surfaceCogRising && akSource == GetPairSurfaceCog(ActiveLiftPairId)
        float scElapsed = Utility.GetCurrentRealTime() - surfaceCogRiseStartedAt
        if scElapsed >= PairSurfaceAscendSeconds(ActiveLiftPairId) - PairSurfaceLiftDoneMargin(ActiveLiftPairId)
            surfaceCogDone = true
            Trace("lift_pair surface_cog done elapsed=" + scElapsed + " ref=" + akSource)
        endif
        return
    endif
    if interiorLiftDescending && akSource == liftPairActiveRef
        float ilElapsed = Utility.GetCurrentRealTime() - interiorLiftDescendAt
        if ilElapsed >= LiftResetSeconds - LiftDoneMargin
            interiorLiftDescendDone = true
            Trace("lift_pair interior descend done elapsed=" + ilElapsed + " ref=" + akSource)
        endif
        return
    endif
    if !liftPairActive || akSource != liftPairActiveRef
        return
    endif
    float lpElapsed = Utility.GetCurrentRealTime() - liftPairStartedAt
    float lpDur = LiftSeconds
    float lpMargin = LiftDoneMargin
    if liftPairDescending
        lpDur = PairSurfaceLiftSeconds(ActiveLiftPairId)
        lpMargin = PairSurfaceLiftDoneMargin(ActiveLiftPairId)
    endif
    if lpElapsed >= lpDur - lpMargin
        liftPairDone = true
        Trace("lift_pair done elapsed=" + lpElapsed + " ref=" + akSource)
    else
        Trace("lift_pair ignored early_done elapsed=" + lpElapsed)
    endif
EndEvent

float Function SqrtF(float v)
    if v <= 0.0
        return 0.0
    endif
    float g = v * 0.5
    if g < 1.0
        g = 1.0
    endif
    int it = 0
    while it < 8
        g = 0.5 * (g + v / g)
        it += 1
    endwhile
    return g
EndFunction

ObjectReference Function ExitTargetRef()
{Candidate 2i fix 1 (D-PROC-43; measured in the D-LIFT-18 test build, rows X1-X3): the one place that names the exit
 target, the reference every move of the player to the surface goes through. FO4TerrainCore.esm 0x0A773F: the exterior
 arrival marker of load door FO4 0002C087 (FO4Core_door_01d931_fallout4), an XMarker, persistent, in FO4Core_Commonwealth's
 persistent cell at raw (267.92, 888.81, 16.43), outside the merged footprint, held by no quest (rows T-D15, T-D15b: no
 change form in any probe save). A stand-in: our new-game plugin carries no worldspace since Round 17 J1, so a marker made
 for the purpose waits for a later build. ExitAnchorId (0x0A775B) stays the Vault 111 map marker only: the map-marker
 quests hold it, and after a first load in a new-game session a MoveTo onto it does nothing (29 Nov, world=None).}
    return Game.GetFormFromFile(0x0A773F, CorePlugin) as ObjectReference
EndFunction

Function Surface(Actor player)
{The ride up, first half: MoveTo the exit target (ExitTargetRef, a persistent marker no quest holds) strictly outside the
 merged footprint via shared FO4SF_Placement helper; FinishSurface SetPositions into 04000CF0 under held plain-black fade.
 Every caller goes through here: the paired ride and its "moving again" retry, lift_pair fallback_move, exit fallback by=move.}
    ReadH00SuspectsOnce()
    ObjectReference anchor = ExitTargetRef()
    Trace("surface exit_target rule=D-LIFT-18 target=" + CorePlugin + ":0A773F ref=" + anchor + " try=" + (surfaceMoves + 1))
    if anchor == None
        Trace("exit anchor " + CorePlugin + ":0A773F does not resolve")
        if LiftId > 0
            FailExit("lift_exit_anchor_unavailable")
        endif
        return
    endif
    float surfAncX = anchor.GetPositionX()
    float surfAncY = anchor.GetPositionY()
    float surfAncZ = anchor.GetPositionZ()
    bool insideFootprint = FO4SF_Placement.IsInsideMergedFootprint(surfAncX, surfAncY)
    Trace("surface moveto_target source=fo4_0009f272_div70 pos=" + surfAncX + " " + surfAncY + " " + surfAncZ + " inside_footprint=" + insideFootprint)
    ApplyH00PreSurfaceOverrides()
    ClearVaultSaveLock()
    SuppressMapMarkersDarkHold()
    surfaceTriggeredLoad = false
    SetLoadingBlackCover(true, "surface")
    RegisterStartLoadingHook(true)
    if !liftPairFadeStarted
        liftPairFadeStarted = true
        FO4SF_Placement.BeginHeldTransferFade()
    endif
    if ascentGapStartedAt <= 0.0
        ascentGapStartedAt = Utility.GetCurrentRealTime()
    endif
    Game.SetInChargen(false, false, false)
    Game.SetCharGenHUDMode(0)
    surfaceSets = 0
    arrivalWorld = None
    fallbackPending = false
    discoveryMarkerMoved = false
    landingChecks = 0
    surfaceFadeInDone = false
    ResetLandingFadeHold("surface_move")                     ; fix1: no fade in is due while the player is being moved
    surfaceCogWaiting3D = false
    surfaceCogWaitTicks = 0
    surfaceCogWaitStartedAt = 0.0
    surfaceCogPollBusy = false
    surfaceCogTopTries = 0
    surfaceCogTopFirstAt = 0.0
    surfaceCogTopLastAt = 0.0
    surfaceCogTopAccepted = false
    surfaceCogTopAcceptedAt = 0.0
    surfaceCogRisePending = false
    surfaceCogRising = false
    surfaceCogDone = false
    surfaceCogCarryLogged = false
    ; fix2: the hidden trip's way back. Straight to the pad when switched on (SurfaceDirectBack); else the exit target
    ; with the player's own heading kept (it was set in the start room); else, and on every other move, as before.
    bool moveStarted = false
    surfaceDirectAt = 0.0
    surfaceKeptHeading = false
    string moveHow = "exit_target"
    if arrivalHopPhase == 2
        if ArrivalDirectBack && !surfaceDirectMissed
            moveStarted = SurfaceDirectBack(player)
            if moveStarted
                moveHow = "direct_to_pad"
                surfaceKeptHeading = true
            endif
        endif
        if !moveStarted && ArrivalHopCarriesHeading
            moveStarted = FO4SF_PlacementLive.MovePlayerToExteriorAnchorKeepHeading(player, anchor, "surface_back", LogName, false)
            if moveStarted
                moveHow = "exit_target_keep_heading"
                surfaceKeptHeading = true
            endif
        endif
    endif
    if !moveStarted
        moveStarted = FO4SF_Placement.MovePlayerToExteriorAnchor(player, anchor, "surface", LogName, false)
    endif
    if !moveStarted
        FailExit("surface_anchor_inside_footprint")
        return
    endif
    surfaceMoves += 1
    surfaceMovedAt = Utility.GetCurrentRealTime()
    if moveHow == "direct_to_pad"
        surfaceDirectAt = surfaceMovedAt
    endif
    Trace("surface move how=" + moveHow + " hop_phase=" + arrivalHopPhase + " kept_heading=" + surfaceKeptHeading + " want_heading=" + ArrivalHeading)
    Trace("surface moveto pos=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ() + " world=" + player.GetWorldSpace() + " moves=" + surfaceMoves)
EndFunction

bool Function SurfaceDirectBack(Actor player)
{fix2, only with ArrivalDirectBack on and only as the hidden trip's way back: ONE move to the pad. The target is the
 core Vault 111 marker, which BeginArrivalDiscoveryHop put into this world a few seconds ago, plus the offset from its
 spot to the pad; the player's heading is kept. UNPROVEN until the probe row: that this lands on the pad in one loading
 menu. False (one log line from the helper says why): the caller goes the old way. FinishSurface reads the landing
 back: still in the start room after ArrivalDirectWait, the old way; off the pad, the SetPosition as before.}
    ObjectReference core = CoreVault111Marker()
    if core == None || player == None
        Trace("surface direct back refused reason=core_marker_missing")
        return false
    endif
    if arrivalHopWorld == None || core.GetWorldSpace() != arrivalHopWorld
        Trace("surface direct back refused reason=core_marker_not_in_arrival_world core_world=" + core.GetWorldSpace() + " arrival_world=" + arrivalHopWorld)
        return false
    endif
    float padX = FO4SF_Placement.ToMergedX(ArrivalX, MergeOffsetX)
    float padY = FO4SF_Placement.ToMergedY(ArrivalY, MergeOffsetY)
    bool started = FO4SF_PlacementLive.MovePlayerToMergedSpot(player, core, padX, padY, ArrivalZ, "surface_direct", LogName, false, false, MergeOffsetX, MergeOffsetY)
    Trace("surface direct back started=" + started + " core=" + core + " pad=" + padX + " " + padY + " " + ArrivalZ + " interior_after_call=" + player.IsInInterior())
    return started
EndFunction

Function FinishSurface(Actor player)
{The ride up, second half: routes SetPosition into 04000CF0 through FO4SF_Placement while keeping plain-black fade held
 across both loads; runs cog wait_3d before fade-in and skips later-arrival discovery. ArrivalDiscoveryFix 3: on the first
 outdoor pass of the first exit the hidden trip to the start room begins here (BeginArrivalDiscoveryHop), and while the
 player is out this function only waits for it (ContinueArrivalDiscoveryHop), which then calls Surface again.}
    if arrivalHopPhase == 1
        ContinueArrivalDiscoveryHop(player)
        return
    endif
    if surfaceDirectAt > 0.0 && player.IsInInterior()
        float directWaited = Utility.GetCurrentRealTime() - surfaceDirectAt
        if directWaited < 0.0 || directWaited > ArrivalDirectWait
            ; fix2: the direct way back did nothing. The old way, at once, and never the direct way again on this ride.
            Trace("surface direct back missed: still inside after " + directWaited + " s cell=" + player.GetParentCell() + ": the old way")
            surfaceDirectAt = 0.0
            surfaceDirectMissed = true
            int movesBeforeMiss = surfaceMoves
            Surface(player)
            if surfaceMoves > movesBeforeMiss
                surfaceMoves = movesBeforeMiss               ; the old way after a miss is not a retry of the exit's own move
            endif
        endif
        return
    endif
    if surfaceMovedAt > 0.0 && Utility.GetCurrentRealTime() - surfaceMovedAt > SurfaceWait * 3.0
        FailExit("lift_surface_timeout")
        return
    endif
    if player.IsInInterior()
        if Utility.GetCurrentRealTime() - surfaceMovedAt > SurfaceWait
            if surfaceMoves < 2
                Trace("surface still inside " + SurfaceWait + " s after the moveto: moving again")
                Surface(player)
            else
                ObjectReference fbAnchor = ExitTargetRef()
                TrySurfaceExteriorFallbacks(player, fbAnchor)
                if player.IsInInterior()
                    if LiftId > 0
                        FailExit("lift_surface_missed")
                        return
                    endif
                    Trace("surface missed: still inside after " + surfaceMoves + " moves; the elevator asks again")
                    surfaceMovedAt = 0.0
                    surfaceMoves = 0
                    asked = false
                    liftPairFadeStarted = false
                    SetLoadingBlackCover(false, "surface_missed")
                    FO4SF_Placement.EndHeldTransferFade(0.5)
                endif
            endif
        endif
        return
    endif
    if !player.Is3DLoaded()
        return                                               ; outside, still loading: never a missed move
    endif
    WorldSpace w = player.GetWorldSpace()
    ObjectReference anchor = ExitTargetRef()                 ; the core cell is judged against the exit target's plugin
    if w == None || anchor == None
        FailExit("surface_world_or_cell_unavailable")
        return
    endif
    if arrivalHopPhase == 0 && ArrivalDiscoveryFix >= 3
        if BeginArrivalDiscoveryHop(player, w)
            return                                           ; out to the start room: the next passes wait for it
        endif
    endif
    float x = FO4SF_Placement.ToMergedX(ArrivalX, MergeOffsetX)
    float y = FO4SF_Placement.ToMergedY(ArrivalY, MergeOffsetY)
    Cell beforeCell = player.GetParentCell()
    bool coreBefore = FO4SF_Placement.IsCoreCellMatch(beforeCell, anchor)
    float preDx = player.GetPositionX() - x
    float preDy = player.GetPositionY() - y
    float preDz = player.GetPositionZ() - ArrivalZ
    float offSq = preDx * preDx + preDy * preDy
    float offDist = SqrtF(offSq)
    bool within5m = coreBefore && offSq <= 25.0 && preDz > -FallDrop && preDz < 3.0
    bool didSetPos = false
    bool wasDirect = surfaceDirectAt > 0.0
    if wasDirect
        ; fix2: the direct way back is read back against the pad itself, not against 5 m: the platform rises under the
        ; player's feet. Off the pad, the SetPosition puts it right, as on the old way.
        bool onPad = within5m && offSq <= ArrivalDirectTolerance * ArrivalDirectTolerance
        Trace("surface direct back landed on_pad=" + onPad + " off_sq=" + offSq + " dz=" + preDz + " core_cell=" + coreBefore + " pos=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ() + " waited=" + (Utility.GetCurrentRealTime() - surfaceDirectAt))
        within5m = onPad
        surfaceDirectAt = 0.0
    endif
    Trace("surface pre_setposition target=" + x + " " + y + " " + ArrivalZ + " cell=" + beforeCell + " world=" + w)
    if SinglePassLandingFade && !surfaceFadeInDone
        FO4SF_Placement.HoldPlainBlackFrame()
    endif
    if !exitUsedFallback
        EnsureHilltopFloorBoxAtPad(player, "pre_setposition")
    endif
    bool didTurn = false
    if !h00SkipSetPos
        if within5m
            if ArrivalHopCarriesHeading
                didTurn = FO4SF_PlacementLive.TurnIfNeeded(player, ArrivalHeading, ArrivalHeadingTolerance, "finish_surface_on_pad", LogName)
            else
                player.SetAngle(0.0, 0.0, ArrivalHeading)
                didTurn = true
            endif
        else
            if ArrivalHopCarriesHeading
                ; fix2: the SetPosition as before; the turn only when the heading is off (each is a loading menu)
                didTurn = FO4SF_PlacementLive.SetPlayerMergedPositionKeepHeading(player, ArrivalX, ArrivalY, ArrivalZ, ArrivalHeading, MergeOffsetX, MergeOffsetY, ArrivalHeadingTolerance, "finish_surface", LogName)
            else
                FO4SF_Placement.SetPlayerMergedPosition(player, ArrivalX, ArrivalY, ArrivalZ, ArrivalHeading, MergeOffsetX, MergeOffsetY, "finish_surface", LogName)
                didTurn = true
            endif
            if SinglePassLandingFade && !surfaceFadeInDone
                FO4SF_Placement.HoldPlainBlackFrame()
            endif
            surfaceSets += 1
            didSetPos = true
        endif
    endif
    Trace("surface place decision direct=" + wasDirect + " set_position=" + didSetPos + " set_angle=" + didTurn + " kept_heading=" + surfaceKeptHeading + " hop_phase=" + arrivalHopPhase + " carried=" + arrivalHopHeadingCarried + " room_turn=" + arrivalHopTurned)
    WorldSpace afterWorld = player.GetWorldSpace()
    Cell afterCell = player.GetParentCell()
    string cellHex = "none"
    if afterCell != None
        cellHex = "0x" + HexFormId(afterCell.GetFormID())
    endif
    bool coreCell = FO4SF_Placement.IsCoreCellMatch(afterCell, anchor)
    float dx = player.GetPositionX() - x
    float dy = player.GetPositionY() - y
    float dz = player.GetPositionZ() - ArrivalZ
    bool ok = dx * dx + dy * dy <= 25.0 && dz > -FallDrop && dz < 3.0 && !player.IsInInterior() && afterWorld != None && coreCell
    Trace("surface one_move off=" + offDist + " set=" + didSetPos + " cell=" + cellHex)
    if h00SkipSetPos
        Trace("h00 skipped surface setposition pos=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ() + " cell=" + afterCell + " world=" + afterWorld)
        ok = afterWorld != None && !player.IsInInterior()
    else
        Trace("surface setposition ok=" + ok + " set=" + surfaceSets + " pos=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ() + " target=" + x + " " + y + " " + ArrivalZ + " core_cell=" + coreCell + " cell=" + afterCell + " world=" + afterWorld)
    endif
    if ok
        arrivalWorld = afterWorld
        surfaceMovedAt = 0.0
        arrivedAt = Utility.GetCurrentRealTime()
        if arrivalHopPhase == 2
            NoteArrivalDiscoveryHopBack(afterWorld)
        endif
        surfaceCogSettle5Logged = false
        surfaceCogSettle15Logged = false
        surfaceCogSettle30Logged = false
        ApplyArrivalWeather()
        bool wasPaired = liftPairTransferPending || liftPairTransferred
        liftPairTransferPending = false
        liftPairTransferred = false
        liftPairFadeStarted = false
        liftPairActiveRef = None
        liftPairTransferRetries = 0
        liftPairTransferRetryAt = 0.0
        leftArrivalPad = false
        returnLiftArmed = false
        SetPairCogLogged(ActiveLiftPairId, false)
        bool wasAtSurfaceStage = GetStage() >= 40
        if wasAtSurfaceStage
            firstExitSurfaceRiseDone = true
            laterSurfaceAscent = true
        else
            laterSurfaceAscent = firstExitSurfaceRiseDone
        endif
        if !exitUsedFallback
            EnsureHilltopFloorBoxAtPad(player, "arrival_confirmed")
        else
            DisableHilltopFloorBox("exit_fallback_arrival")
        endif
        EnsureSurfaceCallButton(player)
        float ascendRise = PairSurfaceAscendRise(ActiveLiftPairId)
        if !exitUsedFallback && ascendRise > 0.0
            surfaceCogRisePending = true
        else
            surfaceCogRisePending = false
        endif
        liftPairUpArriveEventPending = wasPaired && surfaceCogRisePending
        if !wasAtSurfaceStage
            AdvanceTo(40)
        else
            returnAsked = true
            returnHasExteriorSample = true
            returnLastExteriorX = x
            returnLastExteriorY = y
            Trace("arrival discovery skipped reason=fo4_previsible")
        endif
        if SinglePassLandingFade
            if loadingMenuOpen && !loadingMenuClosedSeen
                landingAwaitingFadeIn = true
                if !landingFadeGuardRan
                    StartTimer(2.0, 5)
                endif
            else
                string landPath = "immediate"
                if surfaceTriggeredLoad || loadingMenuClosedSeen
                    landPath = "loading_close"
                endif
                BeginSurfaceCogWait3D(player, landPath)
            endif
        else
            EnsurePipboyWristEquipped(player, "surface")
            if surfaceCogRisePending
                surfaceCogRisePending = false
                PlaySurfaceCogRise(player)
            endif
            if wasAtSurfaceStage
                Game.FadeOutGame(False, True, 0.0, 0.5, False)
            endif
        endif
        if wasPaired && !surfaceCogWaiting3D && !surfaceCogRising && !surfaceCogRisePending && !liftPairUpArriveEventPending
            Trace("lift_pair ride arrived dir=up z=" + player.GetPositionZ() + " cell=" + player.GetParentCell() + " world=" + player.GetWorldSpace())
            EmitLiftPairArrived(ActiveLiftPairId, "up", player.GetPositionZ())
        endif
    elseif !h00SkipSetPos && !didSetPos && within5m && !coreCell
        surfaceSets += 1
        if surfaceSets >= SurfaceTries
            FailExit("surface_cell_not_core")
        endif
    elseif surfaceSets >= SurfaceTries
        if !coreCell
            FailExit("surface_cell_not_core")
        else
            FailExit("surface_position_not_confirmed")
        endif
    endif
EndFunction

; Shared surface weather ownership: pins configured Commonwealth arrival weather once on exterior landing.
Function ApplyArrivalWeather()
{Pin configured clear Commonwealth arrival weather on surface arrival when ArrivalWeatherId > 0.}
    if ArrivalWeatherId <= 0 || ArrivalWeatherPlugin == ""
        return
    endif
    Weather arrivalWthr = Game.GetFormFromFile(ArrivalWeatherId, ArrivalWeatherPlugin) as Weather
    if arrivalWthr == None
        Trace("arrival weather " + ArrivalWeatherPlugin + ":" + ArrivalWeatherId + " does not resolve")
        return
    endif
    arrivalWthr.ForceActive(ArrivalWeatherOverride)
    Trace("arrival weather id=" + ArrivalWeatherId + " plugin=" + ArrivalWeatherPlugin + " override=" + ArrivalWeatherOverride + " weather=" + arrivalWthr)
EndFunction

Function GuardedCheckLanding(Actor player)
{fix1 (14 Dec 2026): one landing check at a time. Timer 1 (every pass at stage 40) and timer 13 (the end of the arrival
 beat) both come here, and a Papyrus function gives way to other events of its own script at every game call, so
 without this two passes could both reach the landing. A flag left on for more than 5 s is not believed (a pass never
 takes that long), so the landing can never be locked out for good.}
    float busyNow = Utility.GetCurrentRealTime()
    if checkLandingBusy && busyNow - checkLandingBusyAt >= 0.0 && busyNow - checkLandingBusyAt < 5.0
        return
    endif
    checkLandingBusy = true
    checkLandingBusyAt = busyNow
    CheckLanding(player)
    checkLandingBusy = false
EndFunction

Function CheckLanding(Actor player)
{Confirm landing once fade-in and surface cog rise finish, running FallDrop watch and marker discovery before stage 200.
 fix1 (14 Dec 2026), DON'T REPEAT (owner run 13 Dec: locked 15.7 s at the top, Fallout 4 8.9 s to the end of its clip and
 9.4 s to the controls):
 1. The landing waited for our platform rise (12.2 s) before it even looked at the 8.9 s beat, so the beat never
    decided anything. With a beat (first exit) the landing now comes at the END OF THE BEAT while the rise still runs:
    the player stands on the hilltop floor box, which stays until the rise ends, as Fallout 4 gives control about a
    second before its own clip ends. Without a beat (ArrivalBeatSeconds 0, or ArrivalLandDuringRise off) the landing
    waits for the rise as before.
 2. The pass that finished the rise ended with a "return", and the 0.25 s settle after it cost one more pass: with a
    beat that is over, the same pass goes on to the landing.
 3. Fix B (D-WORLD-22) keeps its order: fade in, beat, discovery release, stage 200, radio lines, controls.}
    if player.IsInInterior() || arrivalWorld == None || player.GetWorldSpace() != arrivalWorld
        FailExit("landing_world_changed")
        return
    endif
    if surfaceCogWaiting3D
        PollSurfaceCogWait3D(player)
        return
    endif
    if SinglePassLandingFade && landingAwaitingFadeIn && !surfaceFadeInDone
        return
    endif
    if landingFadePrepared && !surfaceFadeInDone
        CompleteLandingFadeIn(player, landingFadePath)       ; fix1: a fade in held for a loading menu asks again here too
        return
    endif
    bool beatOver = ArrivalBeatOver()
    bool riseLeftRunning = false
    float riseLeft = 0.0
    if surfaceCogRising
        float riseElapsed = Utility.GetCurrentRealTime() - surfaceCogRiseStartedAt
        if !surfaceCogCarryLogged && riseElapsed >= 2.0
            surfaceCogCarryLogged = true
            Trace("lift_pair rise carry t=2.0 z=" + player.GetPositionZ())
        endif
        if !surfaceCogDone && SurfaceCogRiseDroppedPlayer(player, riseElapsed)
            return
        endif
        if surfaceCogDone || riseElapsed >= PairSurfaceAscendSeconds(ActiveLiftPairId) + 0.3333
            FinishSurfaceCogRise(player)
            if !beatOver
                return                                       ; no beat, or the beat still runs: the next pass goes on
            endif
        elseif beatOver && ArrivalLandDuringRise
            riseLeftRunning = true
            riseLeft = PairSurfaceAscendSeconds(ActiveLiftPairId) + 0.3333 - riseElapsed
        else
            return                                           ; the rise is waited for (no beat, or the beat still runs)
        endif
    endif
    if ArrivalBeatHolding()
        return                                               ; pip-exit lane: the arrival beat is not over yet
    endif
    if !beatOver                                             ; fix1: the settle is for an arrival without a beat only
        if Utility.GetCurrentRealTime() - arrivedAt < 0.25
            return
        endif
    endif
    if !player.Is3DLoaded()
        return
    endif
    if player.IsDead()
        return                                               ; Repair 2: a dead player is never moved and never lands (s4-run41)
    endif
    landingChecks += 1
    float z = player.GetPositionZ()
    if !fallbackPending && z < ArrivalZ - FallDrop
        fallbackPending = true
        player.SetPosition(FallbackX + MergeOffsetX, FallbackY + MergeOffsetY, FallbackZ + 1.0)
        Trace("fell z=" + z + ": fallback pos=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ())
        return
    endif
    bool discovered = RequestArrivalDiscovery(player)
    if !discovered && discoveryAttachPending
        discoveryAttachPending = false
        return
    endif
    if riseLeftRunning && surfaceCogRising
        landedDuringRise = true                              ; fix1: the rise ends later without touching the player
        surfaceCogCarryArmed = false                         ; a player walking off downhill is not a dropped rider
    endif
    string riseState = "none_or_done"
    if riseLeftRunning
        riseState = "running"
    endif
    Trace("landing decision beat_over=" + beatOver + " rise=" + riseState + " rise_left_s=" + riseLeft + " land_during_rise=" + ArrivalLandDuringRise + " checks=" + landingChecks)
    Trace("landed z=" + z + " confirmed=True fallback=" + fallbackPending + " world=" + arrivalWorld)
    AdvanceTo(200)
    FinishArrivalBeat()                                      ; pip-exit lane: radio lines and controls AFTER the objective update
EndFunction

; ---- pip-exit lane (13 Dec 2026): the lift ride's hold and the arrival beat at the top ----
; DON'T REPEAT:
; 1. Fix B (D-WORLD-22) stays as built: the hidden trip runs under the held black, the game's location discovery is
;    released in RequestArrivalDiscovery after the fade in and the platform rise, and stage 200 follows it. The beat
;    only makes CheckLanding wait longer BEFORE that release; it changes no step of the trip and no order.
; 2. The build before this one locked nothing on the lift and gave control, the objective tick and "Go home" as soon
;    as the platform had risen. Fallout 4 holds the player from the platform to the end of the ride-up clip.
; 3. The hold is not tied to a mission stage (D-WORLD-21): it starts with the ride and ends with the landing, a failed
;    exit, a load, or timer 11.

Function PrepareForLiftPlatform(Actor player)
{Stepping on the lift platform: first person and the weapon away, as Fallout 4 does there.}
    Game.ForceFirstPerson()
    bool wasDrawn = false
    if player != None
        wasDrawn = player.IsWeaponDrawn()
        if wasDrawn
            player.SheatheWeapon()
        endif
    endif
    ; fix1 (14 Dec 2026). DON'T REPEAT: this line used to give the first-person state as typed text ("...=True") and was
    ; scored as a pass. Papyrus has no read of the camera in Starfield, so the line now says what was ASKED and what was READ, and
    ; the weapon is read again LiftPlatformReadback seconds later (timer 15), once the sheathe has had time to play.
    Trace("lift platform first_person_asked=true first_person_read=not_readable_in_papyrus weapon_was_drawn=" + wasDrawn + " sheathe_asked=" + wasDrawn)
    liftPlatformPreparedAt = Utility.GetCurrentRealTime()
    if LiftPlatformReadback > 0.0
        StartTimer(LiftPlatformReadback, 15)
    endif
EndFunction

Function LogLiftPlatformReadback()
{fix1, timer 15: the read-back for the lift platform row. The weapon state is a real read of the game; the camera is
 not readable from script, and the line says so instead of claiming it.}
    Actor rbPlayer = Game.GetPlayer()
    if rbPlayer == None
        return
    endif
    float rbAfter = Utility.GetCurrentRealTime() - liftPlatformPreparedAt
    bool drawnNow = rbPlayer.IsWeaponDrawn()
    Trace("lift platform readback after_s=" + rbAfter + " weapon_drawn=" + drawnNow + " first_person_read=not_readable_in_papyrus proof=clip_or_plugin_log")
EndFunction

Function BeginLiftHold(Actor player)
{The ride up has started: move, fighting, camera switch, menu, activate, VATS and favourites off until the landing.}
    if sceneHoldLayer != None && sceneHoldWhy != "lift_ride"
        EndSceneHold("lift_takes_over")
    endif
    if sceneHoldLayer == None
        BeginSceneHold("lift_ride", 3, LiftHoldSafety)
    endif
    Game.ForceFirstPerson()
    if player != None
        player.SheatheWeapon()
    endif
EndFunction

Function BeginArrivalBeat(Actor player)
{The black lifts at the top. On the first exit the player stays locked in first person for ArrivalBeatSeconds: a stand-in
 for Fallout 4's ride-up clip (STAND-INS S-47). Later rides up have no beat; their hold ends at the landing.}
    arrivalBeatStartedAt = 0.0
    if !arrivalFirstExitNoted
        NoteArrivalFirstExit()
    endif
    arrivalFirstExitNoted = false
    landedDuringRise = false
    if !arrivalFirstExit || ArrivalBeatSeconds <= 0.0
        return
    endif
    int kind = 3
    if ArrivalBeatLockLook
        kind = 4
    endif
    float safety = ArrivalBeatSeconds + ArrivalBeatSafety
    if sceneHoldLayer == None
        BeginSceneHold("arrival_beat", kind, safety)
    else
        sceneHoldWhy = "arrival_beat"
        ApplySceneHoldControls(kind)
        StartTimer(safety, 11)
    endif
    Game.ForceFirstPerson()
    arrivalBeatStartedAt = Utility.GetCurrentRealTime()
    StartTimer(ArrivalBeatSeconds + 0.02, 13)                ; fix1: the beat's end has its own timer, not timer 1's next pass
    Trace("arrival beat begin s=" + ArrivalBeatSeconds + " look_locked=" + ArrivalBeatLockLook + " held=" + (sceneHoldLayer != None))
EndFunction

Function NoteArrivalFirstExit()
{fix1: "is this the first exit" is read before the platform rise starts (the rise's skip paths change the flags it is
 read from); the beat that uses the answer starts later, when the black really lifts.}
    arrivalFirstExit = !firstExitSurfaceRiseDone && !laterSurfaceAscent
    arrivalFirstExitNoted = true
EndFunction

bool Function ArrivalBeatOver()
{fix1: true once a beat was started on this arrival and its time has run out (or the clock went backwards).}
    if arrivalBeatStartedAt <= 0.0
        return false
    endif
    return !ArrivalBeatHolding()
EndFunction

Function HandleArrivalBeatTimer()
{fix1, timer 13. DON'T REPEAT: the end of the beat used to be noticed by timer 1's next pass, and those passes took
 0.5 to 1.15 s each while the map-marker quests were busy (owner run 13 Dec). The beat's own timer runs the landing
 check at the beat's end; timer 1 keeps running it as before, so a missed or late timer 13 costs one pass, no more.}
    if arrivalBeatStartedAt <= 0.0
        return
    endif
    Actor beatPlayer = Game.GetPlayer()
    float beatFor = Utility.GetCurrentRealTime() - arrivalBeatStartedAt
    Trace("arrival beat timer fired beat_s=" + beatFor + " rise_running=" + surfaceCogRising + " stage=" + GetStage())
    if beatPlayer != None && GetStage() == 40
        GuardedCheckLanding(beatPlayer)
    endif
EndFunction

Function HandleLandingFadeTimer()
{fix1, timer 14: a held fade in asks again.}
    if landingFadePrepared && !surfaceFadeInDone
        CompleteLandingFadeIn(Game.GetPlayer(), landingFadePath)
    endif
EndFunction

Function ResetLandingFadeHold(string why)
{fix1: a failed ride, a new ride or a load: no fade in is waiting any more. The callers ask for their own fade in.}
    if landingFadePrepared
        Trace("story_fade hold dropped why=" + why)
    endif
    landingFadePrepared = false
    landingFadeHoldWhy = ""
    loadingMenuClosedAt = 0.0
    landedDuringRise = false
    checkLandingBusy = false
    CancelTimer(14)
EndFunction

bool Function ArrivalBeatHolding()
{True while the arrival beat still has time to run. A clock that went backwards (a new session) ends it.}
    if arrivalBeatStartedAt <= 0.0
        return false
    endif
    float beatFor = Utility.GetCurrentRealTime() - arrivalBeatStartedAt
    return beatFor >= 0.0 && beatFor < ArrivalBeatSeconds
EndFunction

Function FinishArrivalBeat()
{The landing is confirmed and the objective update is out: the radio lines (first exit only, once), then controls back.}
    bool hadBeat = arrivalBeatStartedAt > 0.0
    float beatFor = 0.0
    if hadBeat
        beatFor = Utility.GetCurrentRealTime() - arrivalBeatStartedAt
    endif
    arrivalBeatStartedAt = 0.0
    CancelTimer(13)
    if arrivalFirstExit && !arrivalRadioShown
        arrivalRadioShown = true
        ShowArrivalRadioLines()
    endif
    arrivalFirstExit = false
    if sceneHoldWhy == "lift_ride" || sceneHoldWhy == "arrival_beat"
        EndSceneHold("landed")
    endif
    Trace("arrival beat end had_beat=" + hadBeat + " beat_s=" + beatFor)
EndFunction

Function ShowArrivalRadioLines()
{Fallout 4 announces its radio stations as control returns at the top. Ours: plain messages, a marked stand-in (STAND-INS
 S-48); the Pip-Boy RADIO page is not changed here. Keyed on the first arrival, not on a mission stage (D-WORLD-21).}
    int shown = 0
    if ArrivalRadioLine1 != ""
        Debug.Notification(ArrivalRadioLine1)
        shown += 1
    endif
    if ArrivalRadioLine2 != ""
        Debug.Notification(ArrivalRadioLine2)
        shown += 1
    endif
    Trace("arrival radio lines shown=" + shown + " stand_in=True")
EndFunction

Function ResetArrivalBeat(string why)
{A ride that failed has no beat and no hold.}
    arrivalBeatStartedAt = 0.0
    arrivalFirstExit = false
    arrivalFirstExitNoted = false
    CancelTimer(13)
    ResetLandingFadeHold(why)                                ; fix1: nor a fade in waiting for a loading menu
    if sceneHoldWhy == "lift_ride" || sceneHoldWhy == "arrival_beat"
        EndSceneHold(why)
    endif
EndFunction

Function ReleaseLiftHoldAfterLaterRide()
{Second reader, 13 Dec 2026. DON'T REPEAT: the ride's hold was released only from CheckLanding, which timer 1 runs at
 our stage 40. A later ride up lands with our stage already at 200, so its hold stood until timer 11 (up to 120 s).
 Timer 1 calls this at stage 200 after its ride check: no ride state left and no beat running = the ride is over.}
    if sceneHoldWhy != "lift_ride" && sceneHoldWhy != "arrival_beat"
        return
    endif
    if liftPairActive || liftPairTransferPending || surfaceMovedAt > 0.0 || landingAwaitingFadeIn || surfaceCogWaiting3D || surfaceCogRising || interiorLiftDescending
        return
    endif
    if landingFadePrepared && !surfaceFadeInDone
        ; fix1: the black has not lifted yet (a loading menu is still up). Second reader: CheckLanding never runs at
        ; stage 200, so on a later ride timer 14 alone would carry the held fade in and its 6 s safety; timer 1 asks too.
        CompleteLandingFadeIn(Game.GetPlayer(), landingFadePath)
        return
    endif
    if ArrivalBeatHolding()
        return
    endif
    Trace("lift hold release later_ride=True was=" + sceneHoldWhy)
    FinishArrivalBeat()
EndFunction

ObjectReference Function ResolveArrivalDiscoveryMarker()
    if ArrivalDiscoveryId <= 0
        return None
    endif
    string discPlugin = ArrivalDiscoveryPlugin
    if discPlugin == ""
        discPlugin = CorePlugin
    endif
    if discPlugin == CorePlugin && ArrivalDiscoveryId == ExitAnchorId
        Trace("arrival discovery refused reason=exit_anchor_shared id=" + ArrivalDiscoveryId)
        return None
    endif
    return Game.GetFormFromFile(ArrivalDiscoveryId, discPlugin) as ObjectReference
EndFunction

bool Function RequestArrivalDiscovery(Actor player)
    discoveryAttachPending = false
    if h00SkipDiscovery
        Trace("h00 skipped arrival discovery")
        ReleaseArrivalDiscoveryInput("h00_skip")
        Trace("arrival discovery fix mode=" + ArrivalDiscoveryFix + " path=not_run reason=h00_skip")
        return true
    endif
    if ArrivalDiscoveryFix >= 3
        return FinishArrivalDiscoveryByGame(player)          ; the game discovers; the dedicated marker is not used
    endif
    ReleaseArrivalDiscoveryInput("mode_below_3")             ; nothing held in these modes; a no-op unless a save held one
    if ArrivalDiscoveryId == 0
        Trace("arrival discovery disabled: custom exit anchor")
        Trace("arrival discovery fix mode=" + ArrivalDiscoveryFix + " path=not_run reason=discovery_disabled")
        return true
    endif
    ObjectReference marker = ResolveArrivalDiscoveryMarker()
    if marker == None
        Trace("arrival discovery failed reason=marker_missing id=" + ArrivalDiscoveryId)
        ApplyArrivalDiscoveryFix(None, "marker_missing")     ; the landing ends here: the core marker still gets its half
        return false
    endif
    float mx = FO4SF_Placement.ToMergedX(FallbackX, MergeOffsetX)
    float my = FO4SF_Placement.ToMergedY(FallbackY, MergeOffsetY)
    float mz = FallbackZ
    bool sameWorld = marker.GetWorldSpace() == arrivalWorld
    float dx = marker.GetPositionX() - mx
    float dy = marker.GetPositionY() - my
    float dz = marker.GetPositionZ() - mz
    bool atMerged = dx * dx + dy * dy <= 25.0 && dz >= -3.0 && dz <= 3.0
    if !sameWorld || !atMerged
        if !discoveryMarkerMoved && player.Is3DLoaded() && !player.IsInInterior() && player.GetWorldSpace() == arrivalWorld
            discoveryMarkerMoved = true
            discoveryAttachPending = true
            FO4SF_Placement.RelocateDiscoveryMarker(marker, player, mx, my, mz, "arrival_discovery", LogName)
            Trace("arrival discovery marker moved ref=" + marker + " world=" + marker.GetWorldSpace() + " pos=" + marker.GetPositionX() + " " + marker.GetPositionY() + " " + marker.GetPositionZ() + " target=" + mx + " " + my + " " + mz)
        else
            Trace("arrival discovery failed reason=marker_not_attached ref=" + marker + " world=" + marker.GetWorldSpace() + " same_world=" + sameWorld + " at_merged=" + atMerged)
            ApplyArrivalDiscoveryFix(None, "marker_not_attached") ; the landing ends here: the core marker still gets its half
        endif
        return false
    endif
    ; Native reads yield between calls: recheck the player after reading the marker, immediately before mutation.
    bool enabledBefore = Game.IsFastTravelEnabled()
    if !player.Is3DLoaded() || player.IsInInterior() || player.GetWorldSpace() != arrivalWorld || marker.GetWorldSpace() != arrivalWorld
        Trace("arrival discovery failed reason=state_changed_before_discover ref=" + marker)
        Trace("arrival discovery fix mode=" + ArrivalDiscoveryFix + " path=not_run reason=state_changed_before_discover")
        return false
    endif
    DiscoverMarkerViaMapMarkers(marker)
    bool visible = marker.IsMapMarkerVisible()
    bool canTravel = marker.CanFastTravelToMarker()
    Trace("arrival discovery silent=" + SilentArrivalDiscovery + " method=" + ArrivalDiscoveryMethod + " visible=" + visible + " can_travel=" + canTravel + " ref=" + marker + " world=" + marker.GetWorldSpace() + " fast_before=" + enabledBefore + " fast_after=" + Game.IsFastTravelEnabled())
    ApplyArrivalDiscoveryFix(marker, "")
    return true
EndFunction

Function ApplyArrivalDiscoveryFix(ObjectReference dedicated, string dedicatedWhy = "")
{ArrivalDiscoveryFix 1 and 2: make "Vault 111 discovered" true on the marker the Pip-Boy map reads (the core world's Vault 111
 marker, CoreVault111Marker) and leave no undiscovered Vault 111 marker behind. Only marker flags change: nothing is moved,
 and nothing is disabled unless the mode is 2. dedicated is the dedicated marker after its silent discovery, or None when
 the landing ends without one (dedicatedWhy says why): the core marker's half still runs then. Writes one log line each
 time it is called; RequestArrivalDiscovery writes a "path=not_run" line on the exits that do not call it. The log's
 "dedicated_discover_called" says the call was made, not that the game took it (Papyrus cannot read the discovered
 state): the proof is the Pip-Boy map's discovered count. Mode 3 never comes here.}
    if ArrivalDiscoveryFix <= 0
        Trace("arrival discovery fix mode=" + ArrivalDiscoveryFix + " path=old discovered_flag=not_set")
        return
    endif
    if ArrivalDiscoveryFix >= 3
        Trace("arrival discovery fix mode=" + ArrivalDiscoveryFix + " path=not_run reason=game_discovery_mode")
        return
    endif
    bool dedicatedCalled = false
    if dedicated != None
        dedicated.SetMarkerDiscovered()
        dedicatedCalled = true
    endif
    ObjectReference core = CoreVault111Marker()
    bool coreDone = false
    bool coreVisible = false
    bool coreTravel = false
    bool coreSameWorld = false
    WorldSpace coreWorld = None
    if core != None
        coreWorld = core.GetWorldSpace()
        coreSameWorld = coreWorld == arrivalWorld
    endif
    if core != None && core != dedicated
        if core.IsDisabled()
            core.Enable(False)
        endif
        core.AddToMap(True)
        core.SetMarkerDiscovered()
        coreDone = true
        coreVisible = core.IsMapMarkerVisible()
        coreTravel = core.CanFastTravelToMarker()
    endif
    bool hidden = false
    if ArrivalDiscoveryFix == 2 && coreDone && dedicated != None
        dedicated.Disable(False)
        hidden = true
    endif
    Trace("arrival discovery fix mode=" + ArrivalDiscoveryFix + " path=new core=" + core + " core_done=" + coreDone + " core_visible=" + coreVisible + " core_can_travel=" + coreTravel + " core_world=" + coreWorld + " core_same_world=" + coreSameWorld + " dedicated=" + dedicated + " dedicated_discover_called=" + dedicatedCalled + " dedicated_hidden=" + hidden + " dedicated_why=" + dedicatedWhy)
    if ArrivalDiscoveryNotice != ""
        Debug.Notification(ArrivalDiscoveryNotice)
        Trace("arrival discovery notice shown text=" + ArrivalDiscoveryNotice + " source=ours_stand_in")
    endif
EndFunction

ObjectReference Function CoreVault111Marker()
{The core world's own Vault 111 map marker (ExitAnchorId in CorePlugin): the converted Fallout 4 marker and the row the
 Pip-Boy map reads. The map only: the player is never moved to it.}
    if ExitAnchorId <= 0
        return None
    endif
    return Game.GetFormFromFile(ExitAnchorId, CorePlugin) as ObjectReference
EndFunction

bool Function HoldArrivalDiscoveryInput()
{ArrivalDiscoveryFix 3: the game's location discovery off on our own input layer, so nothing is discovered under the black.}
    if arrivalDiscoveryLayer == None
        arrivalDiscoveryLayer = InputEnableLayer.Create()
    endif
    if arrivalDiscoveryLayer == None
        return false
    endif
    arrivalDiscoveryLayer.EnableLocationDiscovery(false)
    return true
EndFunction

bool Function ReleaseArrivalDiscoveryInput(string why)
{Location discovery back on and the layer gone. True when a hold was released. Safe to call at any time.}
    if arrivalDiscoveryLayer == None
        return false
    endif
    arrivalDiscoveryLayer.EnableLocationDiscovery(true)
    arrivalDiscoveryLayer.Delete()
    arrivalDiscoveryLayer = None
    Trace("arrival discovery input released why=" + why)
    return true
EndFunction

Function SkipArrivalDiscoveryHop(string why)
    arrivalHopPhase = 4
    arrivalHopNote = why
    Trace("arrival discovery hop skipped reason=" + why + " banner=not_at_exit")
EndFunction

Function ResetArrivalDiscoveryHop(string why)
{A failed exit or a load in mid ride: the hold ends, and a trip that was not confirmed back may run on the next ride.}
    ReleaseArrivalDiscoveryInput(why)
    surfaceDirectAt = 0.0                                    ; fix2: no direct way back is pending after a failed exit or a load
    surfaceDirectMissed = false
    if arrivalHopPhase != 0 && arrivalHopPhase != 3
        arrivalHopPhase = 0
        arrivalHopNote = "not_begun"
    endif
EndFunction

bool Function BeginArrivalDiscoveryHop(Actor player, WorldSpace w)
{ArrivalDiscoveryFix 3 (D-WORLD-22), once, on the first exit, from FinishSurface's first outdoor pass with the screen held
 black: the game lists a world's map markers when the player's cell becomes an interior or the world changes, and the
 core Vault 111 marker is not in the arrival world before the player is. So: location discovery is held off, the dedicated
 duplicate is made sure to be off, the core marker is put at its own spot in this world (its record position plus the
 merge offset, the rule FO4SF_MapMarkers places it by), and the player goes to our own empty start room
 (EnterStartRoom). Not FO4SF_MapMarkers' stop: its first quest sends anyone standing there back by its own anchor.
 True when the player was sent: FinishSurface then only waits (ContinueArrivalDiscoveryHop). False: no trip, the ride
 goes on as before and one log line says why.}
    if arrivalHopPhase != 0
        return false
    endif
    ObjectReference core = CoreVault111Marker()
    string why = ""
    if GetStage() >= 40
        why = "not_first_exit"
    elseif h00SkipDiscovery
        why = "h00_skip"
    elseif StartRoomMarkerRef == None
        why = "no_start_room"
    elseif core == None
        why = "core_marker_missing"
    elseif player.IsDead()
        why = "player_dead"
    endif
    if why != ""
        SkipArrivalDiscoveryHop(why)
        return false
    endif
    if !HoldArrivalDiscoveryInput()
        SkipArrivalDiscoveryHop("no_input_layer")
        return false
    endif
    ObjectReference dedicated = ResolveArrivalDiscoveryMarker()
    bool dedicatedOff = true
    if dedicated != None && dedicated != core
        if !dedicated.IsDisabled()
            dedicated.Disable(False)                         ; a ride on an earlier build enabled it: it would be a second banner
        endif
        dedicatedOff = dedicated.IsDisabled()
    endif
    bool coreInWorld = core.GetWorldSpace() == w
    bool coreMoved = false
    if !coreInWorld
        ; The written record position (FallbackX/Y/Z), never the marker's live position: a marker moved in an earlier
        ; run and saved already stands at its merged spot, and the offset would be added a second time.
        float mx = FO4SF_Placement.ToMergedX(FallbackX, MergeOffsetX)
        float my = FO4SF_Placement.ToMergedY(FallbackY, MergeOffsetY)
        float mz = FallbackZ
        if !FO4SF_Placement.IsInsideMergedFootprint(mx, my)
            ReleaseArrivalDiscoveryInput("core_marker_off_map")
            SkipArrivalDiscoveryHop("core_marker_off_map")
            return false
        endif
        FO4SF_Placement.RelocateDiscoveryMarker(core, player, mx, my, mz, "arrival_hop_core_marker", LogName)
        coreMoved = true
        coreInWorld = core.GetWorldSpace() == w
    endif
    if !coreInWorld
        ReleaseArrivalDiscoveryInput("core_marker_not_in_world")
        SkipArrivalDiscoveryHop("core_marker_not_in_world")
        return false
    endif
    if player.IsInInterior() || player.GetWorldSpace() != w
        ReleaseArrivalDiscoveryInput("player_left_before_hop")
        SkipArrivalDiscoveryHop("player_left_before_hop")
        return false
    endif
    arrivalHopWorld = w
    arrivalHopSameWorld = false
    arrivalHopNote = "out"
    arrivalHopAt = Utility.GetCurrentRealTime()
    arrivalHopInRoomAt = 0.0
    arrivalHopHeadingCarried = false                         ; fix2: this trip's own notes
    arrivalHopTurned = false
    arrivalHopHeadingRead = false
    arrivalHopLoadingLogged = false
    surfaceDirectMissed = false
    surfaceDirectAt = 0.0
    arrivalHopPhase = 1
    FO4SF_Placement.HoldPlainBlackFrame()
    EnterStartRoom(player)                                   ; the new game's own move into FO4SF_StartRoomCell
    Trace("arrival discovery hop out stop=" + StartRoomMarkerRef + " from_world=" + w + " core=" + core + " core_moved=" + coreMoved + " core_pos=" + core.GetPositionX() + " " + core.GetPositionY() + " " + core.GetPositionZ() + " dedicated=" + dedicated + " dedicated_off=" + dedicatedOff + " discovery_input=held")
    return true
EndFunction

Function ContinueArrivalDiscoveryHop(Actor player)
{The trip's wait, from FinishSurface while arrivalHopPhase is 1: once the player stands in the start room (their cell is
 what counts; their 3D is waited for at most ArrivalHopSettle), Surface is called again and the exit goes on as it always
 did. Never in the room after ArrivalHopWait: still outdoors, the ride goes on without the trip; in some other interior,
 Surface is called anyway.}
    float now = Utility.GetCurrentRealTime()
    float waited = now - arrivalHopAt
    bool inRoom = StandsInStartRoom(player)
    if inRoom
        if arrivalHopInRoomAt <= 0.0
            arrivalHopInRoomAt = now
        endif
        if !player.Is3DLoaded() && now - arrivalHopInRoomAt < ArrivalHopSettle && waited < ArrivalHopWait
            return
        endif
    elseif waited < ArrivalHopWait
        return
    endif
    ; fix2: never the next place change under an open LoadingMenu (the start room's own load), at most ArrivalHopWait
    if inRoom && landingLoadingMode && loadingMenuOpen && waited < ArrivalHopWait
        if !arrivalHopLoadingLogged
            arrivalHopLoadingLogged = true
            Trace("arrival discovery hop waits why=loading_menu_open waited=" + waited + " safety_s=" + ArrivalHopWait)
        endif
        return
    endif
    FO4SF_Placement.HoldPlainBlackFrame()
    if !inRoom && !player.IsInInterior()
        SkipArrivalDiscoveryHop("stop_not_reached")          ; the hold stays until the landing releases it
        return
    endif
    ; fix2: the heading for the top is read back here. Not carried by the move in: one turn, here, in the room nobody
    ; sees, and one more pass (waited for at most ArrivalHopWait like everything else in this function).
    if inRoom && arrivalHopHeadingCarried && !arrivalHopHeadingRead
        arrivalHopHeadingRead = true                         ; read once per trip
        float roomHeading = player.GetAngleZ()
        float roomOff = FO4SF_PlacementLive.HeadingOff(roomHeading, ArrivalHeading)
        if roomOff > ArrivalHeadingTolerance
            arrivalHopTurned = true
            player.SetAngle(0.0, 0.0, ArrivalHeading)
            Trace("arrival discovery hop heading not_carried have=" + roomHeading + " want=" + ArrivalHeading + " off_deg=" + roomOff + ": player turned in the start room")
            if waited < ArrivalHopWait
                return
            endif
        else
            Trace("arrival discovery hop heading carried have=" + roomHeading + " want=" + ArrivalHeading + " off_deg=" + roomOff)
        endif
    endif
    arrivalHopPhase = 2
    arrivalHopNote = "back"
    Trace("arrival discovery hop at_stop=" + inRoom + " cell=" + player.GetParentCell() + " loaded=" + player.Is3DLoaded() + " waited=" + waited)
    int movesBefore = surfaceMoves
    Surface(player)
    if movesBefore > 0 && surfaceMoves > movesBefore
        surfaceMoves = movesBefore                           ; the way back is not a retry of the exit's own move
    endif
EndFunction

Function NoteArrivalDiscoveryHopBack(WorldSpace afterWorld)
{The arrival is confirmed after the trip: was the world the same one (the marker is still in it and listed), and how long
 the trip took from the move out to here.}
    arrivalHopSameWorld = afterWorld == arrivalHopWorld
    arrivalHopPhase = 3
    arrivalHopNote = "done"
    ObjectReference core = CoreVault111Marker()
    bool coreSame = core != None && core.GetWorldSpace() == afterWorld
    float took = Utility.GetCurrentRealTime() - arrivalHopAt
    Trace("arrival discovery hop back world=" + afterWorld + " same=" + arrivalHopSameWorld + " core_same_world=" + coreSame + " hop_s=" + took)
EndFunction

bool Function FinishArrivalDiscoveryByGame(Actor player)
{ArrivalDiscoveryFix 3, at the confirmed landing (fade in and platform rise done): location discovery is released, and
 the game itself discovers the listed marker in range, with its own banner, sound and experience. No script call marks
 anything shown, travel-allowed or discovered here. One log line with what the script can read; the proof of the
 discovery is the banner and the Pip-Boy map's discovered count.}
    ObjectReference core = CoreVault111Marker()
    ObjectReference dedicated = ResolveArrivalDiscoveryMarker()
    bool dedicatedOff = dedicated == None || dedicated.IsDisabled()
    bool coreSame = core != None && core.GetWorldSpace() == arrivalWorld
    float coreDist = -1.0
    if coreSame
        coreDist = player.GetDistance(core)
    endif
    bool held = ReleaseArrivalDiscoveryInput("landing")
    Trace("arrival discovery fix mode=" + ArrivalDiscoveryFix + " path=game hop=" + arrivalHopNote + " hop_phase=" + arrivalHopPhase + " hop_same_world=" + arrivalHopSameWorld + " core=" + core + " core_same_world=" + coreSame + " core_dist=" + coreDist + " discovery_input_was_held=" + held + " dedicated=" + dedicated + " dedicated_off=" + dedicatedOff + " script_discovered=none banner=game_only")
    return true
EndFunction

bool Function DiscoverMarkerViaMapMarkers(ObjectReference target)
    if target == None
        return false
    endif
    ScriptObject mm = None
    if MapMarkerQuestIds.Length > 0
        Form mmForm = Game.GetFormFromFile(MapMarkerQuestIds[0], "FO4SFMapMarkers.esm")
        if mmForm != None
            mm = mmForm.CastAs("FO4SF_MapMarkers")
        endif
    endif
    if mm != None
        if SilentArrivalDiscovery
            Var[] args = new Var[2]
            args[0] = target
            args[1] = ArrivalDiscoveryMethod
            mm.CallFunction("DiscoverSingleMarkerSilent", args)
            return true
        else
            Var[] args = new Var[1]
            args[0] = target
            mm.CallFunction("DiscoverSingleMarker", args)
            return true
        endif
    endif
    target.Enable(False)
    if SilentArrivalDiscovery && ArrivalDiscoveryMethod == "add_to_map"
        target.AddToMap(True)
    else
        target.SetMarkerDiscovered()
    endif
    return true
EndFunction

bool Function AtArrival(Actor player)
    if fallbackPending
        return Near(player, FallbackX + MergeOffsetX, FallbackY + MergeOffsetY, FallbackZ + 1.0, 5.0)
    endif
    return Near(player, ArrivalX + MergeOffsetX, ArrivalY + MergeOffsetY, ArrivalZ, 5.0)
EndFunction

Function FailExit(string reason)
    exitFailures += 1
    ResetArrivalDiscoveryHop("fail_exit")
    ResetArrivalBeat("fail_exit")
    if liftPairActiveRef != None
        UnregisterForAnimationEvent(liftPairActiveRef, "Done")
    endif
    ObjectReference failCog = GetPairSurfaceCog(ActiveLiftPairId)
    if failCog != None && failCog != liftPairActiveRef
        UnregisterForAnimationEvent(failCog, "Done")
    endif
    liftPairActive = false
    liftPairDone = false
    liftPairTransferred = false
    liftPairTransferPending = false
    liftPairTransferRetries = 0
    liftPairTransferRetryAt = 0.0
    interiorLiftDescending = false
    interiorLiftDescendDone = false
    surfaceCogRisePending = false
    surfaceCogRising = false
    surfaceCogDone = false
    surfaceCogCarryLogged = false
    surfaceCogWaiting3D = false
    surfaceCogPollBusy = false
    surfaceCogTopTries = 0
    surfaceCogTopFirstAt = 0.0
    surfaceCogTopLastAt = 0.0
    surfaceCogTopAccepted = false
    surfaceCogTopAcceptedAt = 0.0
    liftPairUpArriveEventPending = false
    landingAwaitingFadeIn = false
    interiorLiftControlReleased = false
    interiorBusyLogged = false
    ascentGapStartedAt = 0.0
    CancelTimer(5)
    UnregisterStartLoadingHook()
    SetLoadingBlackCover(false, "fail_exit")
    liftPairFadeStarted = false
    liftPairActiveRef = None
    liftPairStartCell = None
    liftPairStartWorld = None
    surfaceMovedAt = 0.0
    surfaceMoves = 0
    surfaceSets = 0
    surfaceFadeInDone = false
    exitUsedFallback = false
    asked = false
    returnAsked = false
    returnVaultAsked = false
    Actor player = Game.GetPlayer()
    if player != None && GetStage() < 40
        DisableHilltopFloorBox("fail_exit_vault")
        ArriveOnInteriorLift(player, "fail_exit_" + reason)
    else
        Game.FadeOutGame(False, True, 0.0, 0.5, False)
        if player != None && !player.IsInInterior()
            player.SetPosition(ArrivalX + MergeOffsetX, ArrivalY + MergeOffsetY, ArrivalZ)
        endif
        DisableHilltopFloorBox("fail_exit_surface")
        ResetVaultExitLift("fail_exit_" + reason)
        ResetSurfaceLiftCog()
    endif
    Trace("exit retry n=" + exitFailures + " reason=" + reason + " stage=" + GetStage())
EndFunction

bool Function Near(Actor player, float x, float y, float z, float radius)
    float dx = player.GetPositionX() - x
    float dy = player.GetPositionY() - y
    float dz = player.GetPositionZ() - z
    return dx * dx + dy * dy <= radius * radius && dz < 3.0 && dz > -3.0
EndFunction

Function SetInteriorLiftState(string newState, string why)
    interiorLiftState = newState
    Trace("lift_pair interior state=" + interiorLiftState + " why=" + why)
EndFunction

Function ArriveOnInteriorLift(Actor player, string why, bool startDescentTimer = false)
{Unified interior lift arrival/reset under held black: waits up to 5 s for vault cell and lift 3D, places at top
 and plays Play02 fading in ONLY if accepted; otherwise Reset()s, places at bottom, sets state A, logs state_mismatch.}
    if player == None
        return
    endif
    if !liftPairFadeStarted
        liftPairFadeStarted = true
        Game.FadeOutGame(True, True, 0.0, 0.2, True)
    endif
    float targetZ = PlatformZ + 0.2
    if interiorLiftState == "B" && LiftRise > 0.0
        targetZ = PlatformZ + LiftRise + 0.2
    endif
    if !player.IsInInterior() || !StandsInVault(player)
        ObjectReference vAnchor = Game.GetFormFromFile(VaultAnchorId, VaultPlugin) as ObjectReference
        if vAnchor != None
            player.MoveTo(vAnchor, PlatformX - AnchorX, PlatformY - AnchorY, targetZ - AnchorZ, False, False)
        endif
    endif
    ObjectReference vLift = None
    float waited = 0.0
    if LiftId > 0
        vLift = Game.GetFormFromFile(LiftId, VaultPlugin) as ObjectReference
    endif
    while waited < 5.0 && (!player.Is3DLoaded() || !StandsInVault(player) || (LiftId > 0 && (vLift == None || !vLift.Is3DLoaded())))
        Utility.Wait(0.25)
        waited += 0.25
        if LiftId > 0 && (vLift == None || !vLift.Is3DLoaded())
            vLift = Game.GetFormFromFile(LiftId, VaultPlugin) as ObjectReference
        endif
    endwhile
    if interiorLiftState == "B" && vLift != None && vLift.Is3DLoaded() && LiftRise > 0.0
        player.SetPosition(PlatformX, PlatformY, PlatformZ + LiftRise + 0.2)
        string downEv = LiftResetEvent
        if downEv == ""
            downEv = "Play02"
        endif
        if startDescentTimer
            liftPairActiveRef = vLift
            interiorLiftDescendDone = false
            RegisterForAnimationEvent(vLift, "Done")
        endif
        bool downAccepted = vLift.PlayAnimation(downEv)
        Trace("lift_pair interior play state=" + interiorLiftState + " event=" + downEv + " ok=" + downAccepted + " why=" + why)
        if downAccepted
            liftPairFadeStarted = false
            Game.FadeOutGame(False, True, 0.0, 0.5, False)
            if startDescentTimer
                interiorLiftDescending = true
                interiorLiftControlReleased = false
                interiorBusyLogged = false
                interiorLiftDescendAt = Utility.GetCurrentRealTime()
                Trace("lift_pair interior descend ref=" + vLift + " event=" + downEv + " z=" + player.GetPositionZ())
            else
                SetInteriorLiftState("A", why)
            endif
            return
        endif
        if startDescentTimer
            UnregisterForAnimationEvent(vLift, "Done")
            liftPairActiveRef = None
        endif
        vLift.Reset()
        Trace("lift_pair interior state_mismatch")
        player.SetPosition(PlatformX, PlatformY, PlatformZ + 0.2)
        SetInteriorLiftState("A", why + "_mismatch")
        liftPairFadeStarted = false
        Game.FadeOutGame(False, True, 0.0, 0.5, False)
        return
    endif
    if interiorLiftState == "B" && vLift != None && vLift.Is3DLoaded()
        vLift.Reset()
        Trace("lift_pair interior state_mismatch")
        SetInteriorLiftState("A", why + "_mismatch")
    endif
    if player.IsInInterior() && StandsInVault(player)
        player.SetPosition(PlatformX, PlatformY, PlatformZ + 0.2)
    endif
    liftPairFadeStarted = false
    Game.FadeOutGame(False, True, 0.0, 0.5, False)
EndFunction

Function ReturnPlayerToVaultPlatform(Actor player)
{Returns the player onto the Vault 111 lift platform via unified ArriveOnInteriorLift so InVault offers the lift prompt again.}
    ArriveOnInteriorLift(player, "return_platform")
EndFunction

Function ResetVaultExitLift(string why = "reset")
{Resets and lowers the Vault 111 exit lift toggle graph back to its floor rest pose; sets state A only when loaded and accepted or Reset ran.}
    if LiftId <= 0
        SetInteriorLiftState("A", why)
        return
    endif
    ObjectReference lift = Game.GetFormFromFile(LiftId, VaultPlugin) as ObjectReference
    if lift != None && lift.Is3DLoaded()
        string rstEv = LiftResetEvent
        if rstEv == ""
            rstEv = "Play02"
        endif
        bool lowered = lift.PlayAnimation(rstEv)
        if !lowered
            lift.Reset()
        endif
        SetInteriorLiftState("A", why)
        Trace("lift reset ref=" + lift + " event=" + rstEv + " ok=" + lowered)
    else
        Trace("lift reset skipped unloaded ref=" + lift + " state=" + interiorLiftState + " why=" + why)
    endif
EndFunction

Function TryFastTravelSurface(Actor player, ObjectReference travelTarget)
    if travelTarget == None || !player.IsInInterior()
        return
    endif
    travelTarget.Enable(False)
    travelTarget.EnableFastTravel(True)
    Game.FastTravel(travelTarget)
    Utility.Wait(0.5)
    Trace("surface fallback last_resort fasttravel target=" + travelTarget + " interior=" + player.IsInInterior() + " world=" + player.GetWorldSpace())
EndFunction

Function TrySurfaceExteriorFallbacks(Actor player, ObjectReference primaryAnchor)
{After death reload from an interior save, instantiate the exterior world via core anchor 0x000800 or Game.FastTravel if MoveTo stayed inside.
 primaryAnchor is the exit target (ExitTargetRef, held by no quest), so the last leg does not depend on a quest-held marker
 as 0x000800 and 0x0008F2 do.}
    if player == None || !player.IsInInterior()
        return
    endif
    Utility.Wait(0.25)
    if !player.IsInInterior()
        return
    endif
    ObjectReference coreAnchor = Game.GetFormFromFile(0x000800, CorePlugin) as ObjectReference
    if coreAnchor != None && coreAnchor != primaryAnchor
        coreAnchor.Enable(False)
        player.MoveTo(coreAnchor, 0.0, 0.0, 0.0, True, False)
        Utility.Wait(0.25)
        Trace("surface fallback anchor=" + coreAnchor + " interior=" + player.IsInInterior() + " world=" + player.GetWorldSpace())
    endif
    if !player.IsInInterior()
        return
    endif
    ObjectReference landMarker = Game.GetFormFromFile(0x0008F2, "FO4SFMapMarkers.esm") as ObjectReference
    TryFastTravelSurface(player, landMarker)
    if player.IsInInterior() && primaryAnchor != landMarker
        TryFastTravelSurface(player, primaryAnchor)
    endif
EndFunction

Function FallbackExitToSurface(Actor player)
{Offered after 3 lift failures: fades to black, logs exit fallback by=move, and moves directly to the surface arrival.}
    exitUsedFallback = true
    liftPairFadeStarted = true
    Game.FadeOutGame(True, True, 0.0, 0.2, False)
    Trace("exit fallback by=move")
    QueueSharedMapSetup("fallback")
    Surface(player)
EndFunction

Function Trace(string msg)
    Debug.TraceUser(LogName, "FO4SF_NEWGAME rt=" + Utility.GetCurrentRealTime() + " " + msg)
EndFunction

bool Function StartOptionalMissionQuest(int questId)
    Quest q = Game.GetFormFromFile(questId, "FO4SFMission.esm") as Quest
    if q == None
        return false
    endif
    if q.IsRunning()
        return true
    endif
    return q.StartNoWait()
EndFunction

Function StartLandingQuests()
{Stage 200 / 210 handoff: logs mission gate and starts Story quests via StartNoWait (or wakes them once in Warfare so they log mode=2 started=false and Stop).}
    if h00SkipQuests
        Trace("h00 skipped landing quests")
        return
    endif
    int gm = 1
    if GameModeGlobal != None && (GameModeGlobal.GetValue() as int) > 0
        gm = GameModeGlobal.GetValue() as int
    endif
    bool storyAllowed = gm != 2
    Trace("mission gate mode=" + gm + " started=" + storyAllowed)
    bool min00Ok = false
    Quest min00 = Game.GetFormFromFile(0x000800, "FO4SFMission.esm") as Quest
    if min00 != None
        if min00.IsRunning()
            min00Ok = storyAllowed
        else
            min00Ok = min00.StartNoWait() && storyAllowed
        endif
    endif
    bool keeperOk = false
    Quest keeper = Game.GetFormFromFile(0x000814, "FO4SFMission.esm") as Quest
    if keeper != None
        if keeper.IsRunning()
            keeperOk = storyAllowed
        else
            keeperOk = keeper.StartNoWait() && storyAllowed
        endif
    endif
    bool codsworth01Ok = StartOptionalMissionQuest(0x000816) && storyAllowed
    bool newgameCompleted = storyAllowed && LandingHandoff != "single_quest" && (GetStage() == 200 || applied == 200 || GetStageDone(200))
    bool codsworth01Displayed = codsworth01Ok
    Trace("landing handoff mode=" + LandingHandoff + " newgame_completed=" + newgameCompleted + " codsworth01_displayed=" + codsworth01Displayed)
    if storyAllowed
        Trace("landing quests started min00=" + min00Ok + " keeper=" + keeperOk + " codsworth01=" + codsworth01Ok)
    endif
EndFunction

Function EnsureLoadHookRegistered(Actor player)
    if player != None
        if !loadHookRegistered
            loadHookRegistered = true
            RegisterForRemoteEvent(player, "OnPlayerLoadGame")
        endif
        if !dyingHookRegistered
            dyingHookRegistered = true
            RegisterForRemoteEvent(player, "OnDying")
        endif
    endif
EndFunction

Function TriggerVaultPodRecoveryAutosave(int stageNum)
{Task 1b (#853 M1): Wait until player is 3D-loaded & standing in Vault 111 (retrying via Timer 7 up to 60 skips),
 autosave once after cryo pod / looks finishes. Saving then stays allowed in Vault 111 (D-V111-13, as Fallout 4's MQ101 stage 1000).
 D-LIFT-16: never requested while the map setup runs (Fallout 4's MQ03QuestScript.psc:126-168 requests its pod autosave
 only after the pod animation has ended and menu mode has cleared).}
    if vaultPodAutosaved || stageNum < 10 || stageNum >= 200 || (GameModeGlobal != None && (GameModeGlobal.GetValue() as int) == 2)
        return
    endif
    Actor player = Game.GetPlayer()
    if player == None || player.IsDead()
        CancelTimer(7)
        return
    endif
    ; D-LIFT-16: the stage-20 save never carries the map setup. From stage 20 the setup is started first (a no-op once it
    ; has been queued), and while it runs the save waits; RunQueuedMapSetup calls this again when the setup has returned.
    if stageNum >= 20 && !mapSetupDone && !mapSetupQueued && !h00SkipMap
        QueueSharedMapSetup("stage_20")
    endif
    if mapSetupRunning
        CancelTimer(7)
        if !vaultAutosaveAfterMapSetup
            Trace("vault_death_recovery=autosave_wait map_setup=running stage=" + stageNum)
        endif
        vaultAutosaveAfterMapSetup = true
        return
    endif
    vaultAutosaveAfterMapSetup = false
    if !player.Is3DLoaded() || !StandsInVault(player)
        vaultPodAutosaveSkips += 1
        Trace("vault_death_recovery=autosave_skip skips=" + vaultPodAutosaveSkips + " stage=" + stageNum)
        if vaultPodAutosaveSkips < 60
            StartTimer(1.0, 7)
        endif
        return
    endif
    CancelTimer(7)
    EnsureLoadHookRegistered(player)
    vaultPodAutosaved = true
    vaultRecoveryTriggered = false
    vaultSavingRelocked = false
    Game.SetInChargen(false, false, false)
    Game.RequestAutoSave()
    Trace("vault_death_recovery=autosave stage=" + stageNum + " skips=" + vaultPodAutosaveSkips)
EndFunction

Function TriggerVaultPickupAutosave(int stageNum)
{G5(d) / G12(a): Autosave once right after Pip-Boy pickup equips the wrist item via vault death-recovery.
 Manual saves stay allowed in Vault 111 (D-V111-13).}
    if pipboyPickupAutosaved || stageNum < 10 || stageNum >= 200 || (GameModeGlobal != None && (GameModeGlobal.GetValue() as int) == 2)
        return
    endif
    if mapSetupRunning                                   ; D-LIFT-16: as the pod autosave, wait for the running map setup
        if !pickupAutosaveAfterMapSetup
            Trace("vault_death_recovery=autosave_wait map_setup=running stage=" + stageNum + " after=pipboy_pickup")
        endif
        pickupAutosaveAfterMapSetup = true
        return
    endif
    pickupAutosaveAfterMapSetup = false
    Actor player = Game.GetPlayer()
    if player == None || player.IsDead() || !player.Is3DLoaded() || !StandsInVault(player)
        return
    endif
    pipboyPickupAutosaved = true
    EnsureLoadHookRegistered(player)
    vaultPodAutosaved = true
    vaultRecoveryTriggered = false
    vaultSavingRelocked = false
    Game.SetInChargen(false, false, false)
    Game.RequestAutoSave()
    Trace("vault_death_recovery=autosave stage=" + stageNum + " after=pipboy_pickup")
EndFunction

WorldSpace Function ResolveHostWorld()
{Task 1i (#858 F7), repaired in candidate 2i Repair 1: Resolve live host exterior worldspace dynamically without reading
 0x0A775B (D-LIFT-18). Sanctuary workbench (0x005C50, flags=0x0, exterior cell 0x04000D30) FIRST: when its cell is
 loaded it returns the live overlay worldspace (as on tick 1 of s4-run26/27). Second: arrivalWorld recorded from
 player.GetWorldSpace() on surface arrival (FinishSurface / CheckReturnLift). Third: ExitTargetRef() (0x0A773F,
 persistent in 0x04001805, held by no quest) only as last fallback when both 0x005C50 and arrivalWorld are None.}
    ObjectReference benchRef = Game.GetFormFromFile(0x005C50, CorePlugin) as ObjectReference
    if benchRef != None
        WorldSpace bws = benchRef.GetWorldSpace()
        if bws != None
            return bws
        endif
    endif
    if arrivalWorld != None
        return arrivalWorld
    endif
    ObjectReference anchor = ExitTargetRef()
    if anchor != None
        WorldSpace aws = anchor.GetWorldSpace()
        if aws != None
            return aws
        endif
    endif
    return None
EndFunction

Function SetDeathReloadPlainBlackCover(bool abEnable)
{Single-hook seam via Worker 1's shared LoadingMenu plain-black cover API (never registers a second LoadingMenu hook).}
    if deathReloadPlainBlackActive == abEnable
        return
    endif
    deathReloadPlainBlackActive = abEnable
    SetLoadingBlackCover(abEnable, "death_reload")
    Trace("death_reload plain_black_cover=" + abEnable)
EndFunction

Event Actor.OnDying(Actor akSender, ObjectReference akKiller)
    if akSender == None || akSender != Game.GetPlayer()
        return
    endif
    int st = GetStage()
    if st >= 200 || (GameModeGlobal != None && (GameModeGlobal.GetValue() as int) == 2)
        SetDeathReloadPlainBlackCover(true)
        return
    endif
    if vaultRecoveryTriggered
        return
    endif
    vaultRecoveryTriggered = true
    if podHoldLayer != None
        ReleasePodHold()
    endif
    ; D-V111-11: a death in Vault 111 is left to the engine's own death and reload, as in Fallout 4 (MQ101/MQ102 hold no
    ; player OnDying/OnDeath handler; QF_MQ101_0001ED86.psc:1779 even kills the player outright at stage 5000). The
    ; in-place pod reset (health restore + move to the pod + timer 7) went with candidate 2i; this event only covers the
    ; reload with the plain-black cover and says whether the pod autosave had been requested.
    SetDeathReloadPlainBlackCover(true)
    if vaultPodAutosaved || podPreDefrostAutosaved
        Trace("vault_death_recovery=autosave stage=" + st)
        return
    endif
    Trace("vault_death_recovery=engine_reload stage=" + st + " autosaved=false")
EndEvent

; Shared Actor.OnPlayerLoadGame ownership: reopens log, syncs Pip-Boy state, logs cog/interior state, and recovers mid-ride lifts.
Event Actor.OnPlayerLoadGame(Actor akSender)
    Debug.OpenUserLog(LogName)
    SetDeathReloadPlainBlackCover(false)
    vaultRecoveryTriggered = false
    EnsureLoadHookRegistered(akSender)
    SyncPipboyOwnedWornState(akSender)
    int st = GetStage()
    if GameModeGlobal != None && (GameModeGlobal.GetValue() as int) == 0 && st >= 10
        GameModeGlobal.SetValue(1.0)
        Trace("mode load default=story stage=" + GetStage())
    endif
    if st >= 10 && st < 40
        h00SuspectsRead = false
    endif
    if st >= 200 && returnSurfacePending
        returnSurfacePending = false
        returnVaultAsked = false
        returnSurfaceWaitTicks = 0
        returnSurfaceTries = 0
        Trace("return lift reload recovered")
    endif
    EnsurePipboyWristEquipped(akSender, "load")
    RecoverSceneHoldOnLoad()                                 ; pip-exit lane: a load never keeps a scripted hold
    RecoverVaultInteractivesOnLoad(akSender, st)
    RecoverPairedLiftOnLoad(akSender)
    if podExitDone && PodAnimReady() && !podFellBack
        ObjectReference podReloadRef = Game.GetFormFromFile(PodAnimRefId, PodAnimPlugin) as ObjectReference
        if podReloadRef != None && podReloadRef.Is3DLoaded()
            podReloadRef.PlayAnimation(PodOpenEvent)
        endif
        Trace("pod_state on_load=open")
    elseif podExitStarted && !podExitDone && PodAnimReady() && !podFellBack
        RecoverInPodDefrostOnLoad(akSender)
    endif
    if st != 1
        StartTimer(1.0, 1)
    endif
EndEvent

; Shared LoadingMenu cover API: one plain-black LoadingMenu hook during start/surface/death-reload.
Function SetLoadingBlackCover(bool enabled, string why = "script")
    if enabled && (h00SkipLoading || ReadH00Glob(H00SkipLoadingHookGlobal, 0x000890))
        Trace("h00 skipped SetLoadingBlackCover why=" + why)
        return
    endif
    loadingBlackCoverEnabled = enabled
    loadingBlackCoverWhy = why
    if enabled
        if !loadingHookRegistered
            loadingHookRegistered = true
            RegisterForMenuOpenCloseEvent("LoadingMenu")
        endif
    elseif !landingLoadingMode && (faded || modeChoiceRan)
        if loadingHookRegistered
            loadingHookRegistered = false
            UnregisterForMenuOpenCloseEvent("LoadingMenu")
        endif
    endif
EndFunction

bool Function IsLoadingBlackCoverEnabled()
    return loadingBlackCoverEnabled
EndFunction

Function RegisterStartLoadingHook(bool landingMode = false)
    if landingMode
        landingLoadingMode = true
        loadingMenuOpen = false
        loadingMenuClosedSeen = false
        loadingMenuClosedAt = 0.0
        landingAwaitingFadeIn = false
        landingFadeGuardRan = false
        if ReadH00Glob(H00SkipLoadingHookGlobal, 0x000890) || h00SkipLoading
            return
        endif
        if !loadingHookRegistered
            loadingHookRegistered = true
            RegisterForMenuOpenCloseEvent("LoadingMenu")
        endif
        return
    endif
    if loadingHookRegistered || (!loadingBlackCoverEnabled && (faded || modeChoiceRan))
        return
    endif
    if ReadH00Glob(H00SkipLoadingHookGlobal, 0x000890)
        return
    endif
    landingLoadingMode = false
    loadingHookRegistered = true
    RegisterForMenuOpenCloseEvent("LoadingMenu")
EndFunction

Function UnregisterStartLoadingHook()
    landingLoadingMode = false
    landingAwaitingFadeIn = false
    loadingBlackCoverEnabled = false
    if loadingHookRegistered
        loadingHookRegistered = false
        UnregisterForMenuOpenCloseEvent("LoadingMenu")
    endif
EndFunction

bool Function ReadH00Glob(GlobalVariable propGlob, int fallbackCoreId)
    GlobalVariable g = propGlob
    if g == None
        g = Game.GetFormFromFile(fallbackCoreId, "FO4SFCoreValues.esm") as GlobalVariable
    endif
    return g != None && g.GetValue() >= 0.5
EndFunction

int Function BoolBit(bool flag)
    if flag
        return 1
    endif
    return 0
EndFunction

Function ReadH00SuspectsOnce()
    if h00SuspectsRead
        return
    endif
    h00SuspectsRead = true
    h00SkipLoading = ReadH00Glob(H00SkipLoadingHookGlobal, 0x000890)
    h00ClearChargen = ReadH00Glob(H00ClearChargenGlobal, 0x000891)
    h00SkipDiscovery = ReadH00Glob(H00SkipArrivalDiscoveryGlobal, 0x000892)
    h00SkipMap = ReadH00Glob(H00SkipMapSetupGlobal, 0x000893)
    h00SkipLoot = ReadH00Glob(H00SkipRouteLootGlobal, 0x000894)
    h00SkipActors = ReadH00Glob(H00SkipMissionActorsGlobal, 0x000895)
    h00SkipQuests = ReadH00Glob(H00SkipLandingQuestsGlobal, 0x000896)
    h00SkipSetPos = ReadH00Glob(H00SkipSurfaceSetPosGlobal, 0x000897)
    Trace("h00 suspect FO4SF_H00_SkipLoadingHook=" + BoolBit(h00SkipLoading))
    Trace("h00 suspect FO4SF_H00_ClearChargenBeforeSurface=" + BoolBit(h00ClearChargen))
    Trace("h00 suspect FO4SF_H00_SkipArrivalDiscovery=" + BoolBit(h00SkipDiscovery))
    Trace("h00 suspect FO4SF_H00_SkipMapSetup=" + BoolBit(h00SkipMap))
    Trace("h00 suspect FO4SF_H00_SkipRouteLoot=" + BoolBit(h00SkipLoot))
    Trace("h00 suspect FO4SF_H00_SkipMissionActors=" + BoolBit(h00SkipActors))
    Trace("h00 suspect FO4SF_H00_SkipLandingQuests=" + BoolBit(h00SkipQuests))
    Trace("h00 suspect FO4SF_H00_SkipSurfaceSetPos=" + BoolBit(h00SkipSetPos))
EndFunction

Function ApplyH00PreSurfaceOverrides()
    if h00SkipLoading
        UnregisterStartLoadingHook()
    endif
    if h00ClearChargen
        UnregisterStartLoadingHook()
        Game.FadeOutGame(False, True, 0.0, 0.1, False)
        Game.SetInChargen(false, false, false)
        Game.SetCharGenHUDMode(0)
        Trace("h00 cleared chargen and fade before surface")
    endif
    if h00SkipActors
        int disabledActors = 0
        ObjectReference cods = Game.GetFormFromFile(0x000811, "FO4SFMission.esm") as ObjectReference
        if cods != None
            cods.DisableNoWait(False)
            disabledActors += 1
        endif
        ObjectReference preston = Game.GetFormFromFile(0x000802, "FO4SFMission.esm") as ObjectReference
        if preston != None
            preston.DisableNoWait(False)
            disabledActors += 1
        endif
        int rOff = 0
        while rOff < 8
            int raiderId = 0x000803 + rOff
            ObjectReference raider = Game.GetFormFromFile(raiderId, "FO4SFMission.esm") as ObjectReference
            if raider != None
                raider.DisableNoWait(False)
                disabledActors += 1
            endif
            rOff += 1
        endwhile
        Trace("h00 disabled mission exterior actors count=" + disabledActors)
    endif
    if h00SkipLoot
        int disabledLoot = 0
        int li = 0
        while RouteLootRefIds != None && li < RouteLootRefIds.Length
            ObjectReference rlRef = Game.GetFormFromFile(RouteLootRefIds[li], CorePlugin) as ObjectReference
            if rlRef != None
                rlRef.DisableNoWait(False)
                disabledLoot += 1
            endif
            li += 1
        endwhile
        Trace("h00 disabled route loot refs count=" + disabledLoot)
    endif
EndFunction

string Function BackdropName()
    if StartChoiceBackdrop == 3
        return "setup_menu"
    elseif StartChoiceBackdrop == 2
        return "title_card"
    elseif StartChoiceBackdrop == 0
        return "none"
    endif
    return "empty_cell"
EndFunction

bool Function UsePreworldRoom()
    if !FadeHold || StartChoiceBackdrop <= 0 || StartRoomMarkerRef == None
        return false
    endif
    if StartChoiceDoneGlobal != None && StartChoiceDoneGlobal.GetValue() >= 0.5
        return false
    endif
    return true
EndFunction

bool Function StandsInStartRoom(Actor player)
    return StartRoomMarkerRef != None && player != None && player.GetParentCell() == StartRoomMarkerRef.GetParentCell()
EndFunction

bool Function EnterStartRoom(Actor player)
{Moves the player into our owned empty interior cell FO4SF_StartRoomCell (0x00081C) during New Game setup so nothing of choosing happens in Vault 111 or any game location.}
    if StartRoomMarkerRef == None || player == None
        return false
    endif
    if arrivalHopPhase == 1 && ArrivalHopCarriesHeading
        ; fix2, the hidden trip only. 13 Dec: the SetAngle on the player here was a loading menu of its own, and the
        ; turn at the top was another. The marker is turned (not the player) and the player takes its rotation with
        ; the move; ContinueArrivalDiscoveryHop reads the heading back and turns the player once if it did not come.
        StartRoomMarkerRef.SetAngle(0.0, 0.0, ArrivalHeading)
        player.MoveTo(StartRoomMarkerRef, 0.0, 0.0, 0.0, True, False)
        startRoomMoves += 1
        arrivalHopHeadingCarried = true
        Trace("arrival discovery hop heading marker_heading=" + StartRoomMarkerRef.GetAngleZ() + " want=" + ArrivalHeading + " player_turned_here=false")
    else
        player.MoveTo(StartRoomMarkerRef, 0.0, 0.0, 0.0, False, False)
        startRoomMoves += 1
        player.SetAngle(0.0, 0.0, 0.0)
    endif
    bool ok = player.GetParentCell() == StartRoomMarkerRef.GetParentCell()
    Trace("enter start room ok=" + ok + " pos=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ() + " cell=" + player.GetParentCell())
    return ok
EndFunction

Function PrepareStartRoomUi(string by)
{Lifts main-menu fade immediately in FO4SF_StartRoomCell so LoadingMenu completes its close handoff and every prompt is visible, while hiding player body and Starfield HUD.}
    if startRoomUiPrepared
        return
    endif
    startRoomUiPrepared = true
    Actor player = Game.GetPlayer()
    Game.ShowFirstPersonGeometry(false)
    Game.FadeOutGame(False, True, 0.0, 0.1, False)
    Game.SetInChargen(false, false, false)
    Game.SetCharGenHUDMode(2)
    DisableHandScanner()
    Trace("start room ready by=" + by + " loaded=" + player.Is3DLoaded() + " cell=" + player.GetParentCell() + " backdrop=" + BackdropName())
EndFunction

Function SetStartCardBackdrop(bool showCard)
    if StartChoiceBackdrop != 2 || StartCardOpenGlobal == None
        return
    endif
    if showCard
        StartCardOpenGlobal.SetValue(1.0)
        Utility.Wait(0.1)
    else
        StartCardOpenGlobal.SetValue(0.0)
    endif
EndFunction

Function WaitForStartUiReady()
{H0 / N2 / T3: never show a prompt while LoadingMenu is open or under a fade; waits for LoadingMenu close plus non-menu settle delay and logs which path released it.}
    Game.FadeOutGame(False, True, 0.0, 0.1, False)
    Game.SetInChargen(false, false, false)
    float waitedLoad = 0.0
    bool wasLoading = loadingMenuOpen
    while loadingMenuOpen && !loadingMenuClosedSeen && waitedLoad < StartLoadTimeout
        Utility.Wait(0.25)
        waitedLoad += 0.25
    endwhile
    string how = "already_loaded_delay"
    if loadingMenuOpen && !loadingMenuClosedSeen
        loadingMenuOpen = false
        how = "timeout_delay"
        Trace("mode fade lifted by=timeout s=" + (StartLoadTimeout as int))
    elseif loadingMenuClosedSeen || wasLoading
        how = "loading_menu_close_delay"
    endif
    UnregisterStartLoadingHook()
    Utility.Wait(0.75)
    Game.FadeOutGame(False, True, 0.0, 0.1, False)
    Game.SetInChargen(false, false, false)
    startUiReady = true
    Trace("start ui ready released_by=" + how + " waited_s=" + waitedLoad)
EndFunction

bool Function HoldNeutralSpotForModeChoice(Actor player)
    if StartNeutralSpotGlobal == None || StartNeutralSpotGlobal.GetValue() < 0.5 || player == None
        return false
    endif
    if StartRoomMarkerRef != None
        if !StandsInStartRoom(player)
            EnterStartRoom(player)
        endif
    else
        ObjectReference vAnchor = Game.GetFormFromFile(VaultAnchorId, VaultPlugin) as ObjectReference
        if vAnchor != None
            player.MoveTo(vAnchor, 0.0, 0.0, 0.0, False, False)
        else
            player.SetPosition(AnchorX, AnchorY, AnchorZ)
        endif
    endif
    Trace("mode neutral spot active pos=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ())
    return true
EndFunction

int Function FindStoryStartPlaceRow(string storyId)
    int idx = 0
    while StartPlaceIds != None && idx < StartPlaceIds.Length
        if StartPlaceModes[idx] == 1 && StartPlaceStories[idx] == storyId
            return idx
        endif
        idx += 1
    endwhile
    return 0
EndFunction

int Function FindWarfareStartPlaceRow(int wfRowIdx, string wfKey)
    int idx = 0
    while StartPlaceIds != None && idx < StartPlaceIds.Length
        if StartPlaceModes[idx] == 2 && (StartPlaceWarfareRows[idx] == wfRowIdx || StartPlaceIds[idx] == wfKey)
            return idx
        endif
        idx += 1
    endwhile
    return 0
EndFunction

Function RunPreworldLooksChoice(Actor player, bool isWarfare)
    SetStartCardBackdrop(false)
    preworldLooksDone = true
    preworldLooksHow = "pod start choice=none rule=D-V111-10"
    preworldLooksBy = "Trigger"
    Trace("pod start choice=none rule=D-V111-10")
EndFunction

Function SpawnAtStoryStartPlace(Actor player, int placeRow)
    string placeId = "fo4_vault111"
    if StartPlaceIds != None && placeRow >= 0 && placeRow < StartPlaceIds.Length
        placeId = StartPlaceIds[placeRow]
    endif
    bool movedOk = entered && StandsInVault(player)
    if !movedOk
        if placeId == "fo4_vault111" || StartPlacePlugins == None || placeRow < 0 || placeRow >= StartPlacePlugins.Length
            int vTry = 0
            while !movedOk && vTry < 3
                vTry += 1
                movedOk = EnterVault(player)
                if !movedOk
                    Utility.Wait(0.25)
                    movedOk = StandsInVault(player)
                endif
            endwhile
        else
            ObjectReference rowMarker = Game.GetFormFromFile(StartPlaceMarkerIds[placeRow], StartPlacePlugins[placeRow]) as ObjectReference
            int rTry = 0
            while rowMarker != None && !movedOk && rTry < 3
                rTry += 1
                player.MoveTo(rowMarker, 0.0, 0.0, 0.0, True, False)
                Utility.Wait(0.25)
                movedOk = player.GetParentCell() == rowMarker.GetParentCell()
            endwhile
            if !movedOk
                Trace("start place move failed place=" + placeId + " fallback=fo4_vault111")
                movedOk = EnterVault(player)
            endif
        endif
    endif
    float w3d = 0.0
    while !player.Is3DLoaded() && w3d < StartLoadTimeout
        Utility.Wait(0.25)
        w3d += 0.25
    endwhile
    entered = movedOk || StandsInVault(player)
    if entered && PodAnimReady() && !podFellBack && StandsInVault(player)
        HoldInPod(player)
    endif
    if startRoomMoves > 0 || preworldLooksDone
        if ClearInventory
            ResetInventory(player)
            FillO2(player)
        endif
        AdvanceTo(10)
        startedAt = Utility.GetCurrentRealTime()
        FadeIn("mode_story")
        if preworldLooksDone
            preworldLooksDone = false
            looksSetStage20 = true
            podLooksDone = true
            podLooksHow = preworldLooksHow
            podLooksBy = preworldLooksBy
            Trace("looks done: " + preworldLooksHow)
            StartPodOpen(player)
        endif
    else
        FadeIn("mode_story")
    endif
EndFunction

int Function RunModeChoiceChain(Actor player)
    if modeChoiceRan
        if GameModeGlobal != None && (GameModeGlobal.GetValue() as int) == 2
            return 2
        endif
        return 1
    endif
    if StartChoiceDoneGlobal != None && StartChoiceDoneGlobal.GetValue() >= 0.5
        modeChoiceRan = true
        if GameModeGlobal != None && (GameModeGlobal.GetValue() as int) == 2
            return 2
        endif
        return 1
    endif
    if !FadeHold
        modeChoiceRan = true
        int directRow = FindStoryStartPlaceRow("fo4_commonwealth")
        string directPlace = "fo4_vault111"
        if StartPlaceIds != None && directRow >= 0 && directRow < StartPlaceIds.Length
            directPlace = StartPlaceIds[directRow]
        endif
        if GameModeGlobal != None
            GameModeGlobal.SetValue(1.0)
        endif
        if StoryLineGlobal != None
            StoryLineGlobal.SetValue(0.0)
        endif
        if SurvivalStartGlobal != None
            SurvivalStartGlobal.SetValue(0.0)
        endif
        if SurvivalLockedGlobal != None
            SurvivalLockedGlobal.SetValue(0.0)
        endif
        if StartDifficultyGlobal != None
            StartDifficultyGlobal.SetValue(1.0)
        endif
        if WarfareFactionGlobal != None
            WarfareFactionGlobal.SetValue(-1.0)
        endif
        if WarfareStartIndexGlobal != None
            WarfareStartIndexGlobal.SetValue(-1.0)
        endif
        if StartPlaceRowGlobal != None
            StartPlaceRowGlobal.SetValue(directRow as float)
        endif
        if StartChoiceDoneGlobal != None
            StartChoiceDoneGlobal.SetValue(1.0)
        endif
        Form directHcForm = Game.GetFormFromFile(0x000830, "FO4SFHardcore.esm")
        if directHcForm != None
            ScriptObject directHc = directHcForm.CastAs("FO4SF_HardcoreQuest")
            if directHc != None
                Var[] directHcArgs = new Var[1]
                directHcArgs[0] = "start_choice"
                directHc.CallFunction("EvaluateHardcore", directHcArgs)
            endif
        endif
        Trace("mode choice mode=story survival=0")
        Trace("start record mode=story story=fo4_commonwealth faction=-1 place=" + directPlace + " survival=0 difficulty=1 backdrop=none")
        return 1
    endif
    modeChoiceRan = true
    bool usedNeutralSpot = HoldNeutralSpotForModeChoice(player)
    WaitForStartUiReady()
    string effectiveBackdrop = BackdropName()
    bool usedSetupMenu = false
    int modeVal = 1
    int storyBtn = 0
    int survVal = 0
    int diff = 1
    int pickedSlot = -1
    int rowIdx = -1
    int placeRow = 0
    if StartChoiceBackdrop == 3 && StartCardOpenGlobal != None && StartChoiceDoneGlobal != None
        StartCardOpenGlobal.SetValue(2.0)
        float ackWait = 0.0
        while StartCardOpenGlobal.GetValue() < 2.5 && StartChoiceDoneGlobal.GetValue() < 0.5 && ackWait < 2.0
            Utility.Wait(0.25)
            ackWait += 0.25
        endwhile
        if StartCardOpenGlobal.GetValue() >= 2.5 || StartChoiceDoneGlobal.GetValue() >= 0.5
            usedSetupMenu = true
            if StartChoiceDoneGlobal.GetValue() < 0.5
                modeBoxWaiting = true
                modeBoxWaitSeconds = 0
                StartTimer(60.0, 2)
                while StartChoiceDoneGlobal.GetValue() < 0.5
                    Utility.Wait(0.25)
                endwhile
                modeBoxWaiting = false
            endif
            StartCardOpenGlobal.SetValue(0.0)
            if GameModeGlobal != None && (GameModeGlobal.GetValue() as int) == 2
                modeVal = 2
            endif
            if StoryLineGlobal != None
                storyBtn = StoryLineGlobal.GetValue() as int
            endif
            if SurvivalStartGlobal != None && SurvivalStartGlobal.GetValue() >= 0.5
                survVal = 1
            endif
            if SurvivalLockedGlobal != None
                SurvivalLockedGlobal.SetValue(survVal as float)
            endif
            if StartDifficultyGlobal != None
                diff = StartDifficultyGlobal.GetValue() as int
            endif
            if WarfareFactionGlobal != None
                pickedSlot = WarfareFactionGlobal.GetValue() as int
            endif
            if WarfareStartIndexGlobal != None
                rowIdx = WarfareStartIndexGlobal.GetValue() as int
            endif
            if StartPlaceRowGlobal != None
                placeRow = StartPlaceRowGlobal.GetValue() as int
            endif
            if modeVal == 2 && StartPlaceWarfareRows != None && placeRow >= 0 && placeRow < StartPlaceWarfareRows.Length
                int mappedWfRow = StartPlaceWarfareRows[placeRow]
                if mappedWfRow >= 0 && (WarfareKeys == None || mappedWfRow < WarfareKeys.Length)
                    rowIdx = mappedWfRow
                    if WarfareStartIndexGlobal != None
                        WarfareStartIndexGlobal.SetValue(rowIdx as float)
                    endif
                endif
            endif
        else
            StartCardOpenGlobal.SetValue(0.0)
            effectiveBackdrop = "empty_cell"
            Trace("setup menu unavailable: falling back to empty_cell boxes")
        endif
    endif
    if !usedSetupMenu
        SetStartCardBackdrop(true)
        int mBtn = 0
        if ModePickMsg != None
            modeBoxWaiting = true
            modeBoxWaitSeconds = 0
            StartTimer(60.0, 2)
            mBtn = ModePickMsg.Show()
            modeBoxWaiting = false
        endif
        if mBtn == 1
            modeVal = 2
        endif
        if modeVal == 1
            if StoryLineMsg != None
                storyBtn = StoryLineMsg.Show()
            endif
            string boxStoryId = "fo4_commonwealth"
            if StoryChoiceIds != None && StoryChoiceIds.Length > 0
                if storyBtn < 0 || storyBtn >= StoryChoiceIds.Length
                    storyBtn = 0
                endif
                boxStoryId = StoryChoiceIds[storyBtn]
            else
                storyBtn = 0
            endif
            placeRow = FindStoryStartPlaceRow(boxStoryId)
        else
            storyBtn = -1
            if WarfareDiffMsg != None
                diff = WarfareDiffMsg.Show()
                if diff < 0 || diff > 3
                    diff = 1
                endif
            endif
            int gBtn = 0
            if WarfareGroupMsg != None
                gBtn = WarfareGroupMsg.Show()
                if gBtn < 0 || gBtn >= WarfareDistinctFactionSlots.Length
                    gBtn = 0
                endif
            endif
            pickedSlot = 0
            if WarfareDistinctFactionSlots != None && WarfareDistinctFactionSlots.Length > 0
                pickedSlot = WarfareDistinctFactionSlots[gBtn]
            endif
            int sIdxBtn = 0
            if WarfareSpotMsg != None && WarfareKeys != None && WarfareKeys.Length > 1
                sIdxBtn = WarfareSpotMsg.Show()
                if sIdxBtn < 0 || sIdxBtn >= WarfareKeys.Length
                    sIdxBtn = 0
                endif
            endif
            int r = 0
            while WarfareKeys != None && r < WarfareKeys.Length
                if WarfareFactionSlots[r] == pickedSlot && diff >= WarfareMinDiffs[r] && diff <= WarfareMaxDiffs[r]
                    if rowIdx < 0 || r == sIdxBtn
                        rowIdx = r
                    endif
                endif
                r += 1
            endwhile
            if rowIdx < 0
                rowIdx = 0
            endif
            string wfPlaceKey = "minutemen_sanctuary"
            if WarfareKeys != None && rowIdx < WarfareKeys.Length
                wfPlaceKey = WarfareKeys[rowIdx]
            endif
            placeRow = FindWarfareStartPlaceRow(rowIdx, wfPlaceKey)
        endif
        int sBtn = 0
        if SurvivalPickMsg != None
            sBtn = SurvivalPickMsg.Show()
        endif
        if sBtn == 1
            survVal = 1
        endif
        SetStartCardBackdrop(false)
        if GameModeGlobal != None
            GameModeGlobal.SetValue(modeVal as float)
        endif
        if StoryLineGlobal != None
            StoryLineGlobal.SetValue(storyBtn as float)
        endif
        if SurvivalStartGlobal != None
            SurvivalStartGlobal.SetValue(survVal as float)
        endif
        if SurvivalLockedGlobal != None
            SurvivalLockedGlobal.SetValue(survVal as float)
        endif
        if StartDifficultyGlobal != None
            StartDifficultyGlobal.SetValue(diff as float)
        endif
        if WarfareFactionGlobal != None
            WarfareFactionGlobal.SetValue(pickedSlot as float)
        endif
        if WarfareStartIndexGlobal != None
            WarfareStartIndexGlobal.SetValue(rowIdx as float)
        endif
        if StartPlaceRowGlobal != None
            StartPlaceRowGlobal.SetValue(placeRow as float)
        endif
        if StartChoiceDoneGlobal != None
            StartChoiceDoneGlobal.SetValue(1.0)
        endif
    endif
    if diff < 0 || diff > 3
        diff = 1
    endif
    string modeTag = "story"
    string storyId = "fo4_commonwealth"
    string placeId = "fo4_vault111"
    if modeVal == 1
        pickedSlot = -1
        rowIdx = -1
        if StoryChoiceIds != None && StoryChoiceIds.Length > 0
            if storyBtn < 0 || storyBtn >= StoryChoiceIds.Length
                storyBtn = 0
            endif
            storyId = StoryChoiceIds[storyBtn]
        else
            storyBtn = 0
        endif
        if StartPlaceIds == None || placeRow < 0 || placeRow >= StartPlaceIds.Length || StartPlaceModes[placeRow] != 1
            placeRow = FindStoryStartPlaceRow(storyId)
        endif
        if StartPlaceIds != None && placeRow >= 0 && placeRow < StartPlaceIds.Length
            placeId = StartPlaceIds[placeRow]
        endif
    else
        modeTag = "warfare"
        storyBtn = -1
        storyId = "none"
        if WarfareKeys != None && (rowIdx < 0 || rowIdx >= WarfareKeys.Length)
            rowIdx = 0
        elseif rowIdx < 0
            rowIdx = 0
        endif
        if pickedSlot < 0
            if WarfareFactionSlots != None && rowIdx >= 0 && rowIdx < WarfareFactionSlots.Length
                pickedSlot = WarfareFactionSlots[rowIdx]
            else
                pickedSlot = 0
            endif
        endif
        placeId = "minutemen_sanctuary"
        if WarfareKeys != None && rowIdx >= 0 && rowIdx < WarfareKeys.Length
            placeId = WarfareKeys[rowIdx]
        endif
        if StartPlaceIds == None || placeRow < 0 || placeRow >= StartPlaceIds.Length || StartPlaceModes[placeRow] != 2
            placeRow = FindWarfareStartPlaceRow(rowIdx, placeId)
        endif
        if StartPlaceIds != None && placeRow >= 0 && placeRow < StartPlaceIds.Length
            placeId = StartPlaceIds[placeRow]
        endif
    endif
    Form hcForm = Game.GetFormFromFile(0x000830, "FO4SFHardcore.esm")
    if hcForm != None
        ScriptObject hc = hcForm.CastAs("FO4SF_HardcoreQuest")
        if hc != None
            Var[] hcArgs = new Var[1]
            hcArgs[0] = "start_choice"
            hc.CallFunction("EvaluateHardcore", hcArgs)
        endif
    endif
    Trace("mode choice mode=" + modeTag + " survival=" + survVal)
    if modeVal == 2
        Trace("warfare pick faction=" + pickedSlot + " start=" + placeId + " difficulty=" + diff)
    endif
    Trace("start record mode=" + modeTag + " story=" + storyId + " faction=" + pickedSlot + " place=" + placeId + " survival=" + survVal + " difficulty=" + diff + " backdrop=" + effectiveBackdrop)
    AdvanceTo(5)
    if modeVal == 1
        if startRoomMoves > 0 || usedNeutralSpot
            RunPreworldLooksChoice(player, false)
        endif
        SpawnAtStoryStartPlace(player, placeRow)
        return 1
    endif
    RunWarfareBranch(player, rowIdx)
    return 2
EndFunction

Function ForceFadeIn(string by)
{T5: Always re-asserts fade-in, saving, first-person geometry, and HUD even if faded was already true.}
    faded = true
    UnregisterStartLoadingHook()
    Actor player = Game.GetPlayer()
    Game.ShowFirstPersonGeometry(true)
    Game.FadeOutGame(False, True, 0.0, 0.1, False)
    Game.SetInChargen(false, false, false)
    Game.SetCharGenHUDMode(0)
    DisableHandScanner()
    Trace("fade in by=" + by + " loaded=" + player.Is3DLoaded() + " cell=" + player.GetParentCell() + "; saving and HUD on")
EndFunction

Function CompleteLandingFadeIn(Actor player, string path)
{The black lifts at the top of the ride. fix1 (14 Dec 2026), DON'T REPEAT:
 1. Owner run 13 Dec: the fade in was asked while a LoadingMenu was still up ("loading_menu_open=true", closed about
    0.5 s later). The arrival's own check read "closed" in the instant between one loading menu closing and the next
    one opening. The fade in is now asked only once no LoadingMenu is open AND the last close is LandingFadeClosedSettle
    old; until then the black is held and timer 14 (and every LoadingMenu close) comes back here.
 2. A hold needs a way out: after LandingFadeLoadingWait the fade in is asked whatever the menu flag says, and one log
    line says so ("why=safety_timer").
 3. The first call does the work that belongs under the black (wrist item, the platform rise starts); the arrival beat
    starts when the black really lifts, so its 8.9 s is counted from the picture, as Fallout 4's is.}
    if surfaceFadeInDone
        return
    endif
    if player == None
        player = Game.GetPlayer()
    endif
    float fadeNow = Utility.GetCurrentRealTime()
    if !landingFadePrepared
        landingFadePrepared = true
        landingFadePath = path
        landingFadeHeldAt = fadeNow
        landingFadeHoldWhy = ""
        landingAwaitingFadeIn = false
        surfaceCogWaiting3D = false
        CancelTimer(5)
        if player != None
            EnsurePipboyWristEquipped(player, "surface")
        endif
        NoteArrivalFirstExit()                               ; before the rise changes the first-exit flags
        if surfaceCogRisePending && player != None
            surfaceCogRisePending = false
            PlaySurfaceCogRise(player)
        endif
        ; fix1 second reader. DON'T REPEAT: the build before fix1 set surfaceFadeInDone as its first line, so a second
        ; call could never get past the top. The rise start above makes game calls, and at every one of them timer 1's
        ; landing check or timer 14 may come into this function, find the fade in due and ask for it. This call must
        ; then not ask a second time (a second beat start, a second "ascent gap_ms" line that reads 0).
        if surfaceFadeInDone || !landingFadePrepared
            Trace("story_fade first call ends: answered meanwhile done=" + surfaceFadeInDone + " prepared=" + landingFadePrepared)
            return
        endif
        fadeNow = Utility.GetCurrentRealTime()
    endif
    float fadeHeldFor = fadeNow - landingFadeHeldAt
    if fadeHeldFor < 0.0
        fadeHeldFor = LandingFadeLoadingWait                 ; the clock went backwards (a new session): no more waiting
    endif
    string fadeWhy = "no_loading_menu"
    if fadeHeldFor >= LandingFadeLoadingWait
        if loadingMenuOpen
            fadeWhy = "safety_timer"
        endif
    else
        float fadeAgainIn = 0.0
        string holdWhy = ""
        if loadingMenuOpen && landingFadePath != "guard"     ; the 2 s guard (timer 5) is the answer to a close never reported
            holdWhy = "loading_menu_open"
            fadeAgainIn = 0.1
        elseif loadingMenuClosedAt > 0.0 && fadeNow - loadingMenuClosedAt >= 0.0 && fadeNow - loadingMenuClosedAt < LandingFadeClosedSettle
            holdWhy = "loading_menu_just_closed"
            fadeAgainIn = LandingFadeClosedSettle - (fadeNow - loadingMenuClosedAt) + 0.02
        elseif arrivalFirstExit && surfaceCogRising && fadeHeldFor < ArrivalRiseLead
            holdWhy = "rise_lead"
            fadeAgainIn = ArrivalRiseLead - fadeHeldFor + 0.02
        endif
        if holdWhy != ""
            if landingFadeHoldWhy != holdWhy
                landingFadeHoldWhy = holdWhy                 ; one line each time the reason changes, not one per pass
                Trace("story_fade held why=" + holdWhy + " path=" + landingFadePath + " loading_menu_open=" + loadingMenuOpen + " held_s=" + fadeHeldFor + " safety_s=" + LandingFadeLoadingWait)
                if surfaceFadeInDone || !landingFadePrepared
                    return                                   ; fix1 second reader: another pass faded in during the log call: no black after it
                endif
            endif
            FO4SF_Placement.HoldPlainBlackFrame()
            StartTimer(fadeAgainIn, 14)
            return
        endif
        if landingFadeHoldWhy != ""
            fadeWhy = "after_" + landingFadeHoldWhy
        endif
    endif
    surfaceFadeInDone = true
    landingFadePrepared = false
    CancelTimer(14)
    loadingBlackCoverEnabled = false
    bool menuWasOpen = loadingMenuOpen
    loadingMenuOpen = false
    BeginArrivalBeat(player)                                 ; pip-exit lane; fix1: counted from the black lifting
    ForceFadeIn("story_landing")
    Trace("story_fade single_pass=true path=" + landingFadePath + " loading_menu_open=" + menuWasOpen)
    Trace("story_fade release why=" + fadeWhy + " held_s=" + fadeHeldFor + " loading_menu_open=" + menuWasOpen + " rise_running=" + surfaceCogRising)
    int gapMs = 0
    if ascentGapStartedAt > 0.0
        float gapSec = Utility.GetCurrentRealTime() - ascentGapStartedAt
        if gapSec > 0.0
            float gapMsRaw = gapSec * 1000.0
            gapMs = gapMsRaw as int
        endif
        ascentGapStartedAt = 0.0
    endif
    Trace("ascent gap_closed=true fade_in_at_surface=true")
    Trace("ascent gap_ms=" + gapMs)
EndFunction

Function BeginSurfaceCogWait3D(Actor player, string path)
    CancelTimer(5)
    landingAwaitingFadeIn = false
    if exitUsedFallback
        surfaceCogRisePending = false
        surfaceCogWaiting3D = false
        DisableHilltopFloorBox("exit_fallback")
        Trace("surface_cog rise skipped reason=fallback")
        if !ShouldPlayFirstExitSurfaceRise() && GetPairCogState(ActiveLiftPairId) != "A"
            Trace("lift_pair surface_cog top not_sent by=arrival state=" + GetPairCogState(ActiveLiftPairId) + " reason=exit_fallback")
        endif
        CompleteLandingFadeIn(player, path)
        return
    endif
    if PairSurfaceAscendRise(ActiveLiftPairId) <= 0.0
        surfaceCogRisePending = false
        surfaceCogWaiting3D = false
        DisableHilltopFloorBox("no_rise")
        Trace("surface_cog rise skipped reason=no_rise")
        CompleteLandingFadeIn(player, path)
        return
    endif
    surfaceCogWaiting3D = true
    surfaceCogWaitStartedAt = Utility.GetCurrentRealTime()
    surfaceCogWaitTicks = 0
    surfaceCogWaitPath = path
    surfaceCogPollBusy = false
    surfaceCogTopTries = 0
    surfaceCogTopFirstAt = 0.0
    surfaceCogTopLastAt = 0.0
    surfaceCogTopAccepted = false
    surfaceCogTopAcceptedAt = 0.0
    PollSurfaceCogWait3D(player)
EndFunction

Function PollSurfaceCogWait3D(Actor player)
    if !surfaceCogWaiting3D || surfaceCogPollBusy
        return
    endif
    surfaceCogPollBusy = true
    if player == None
        player = Game.GetPlayer()
    endif
    string pairId = ActiveLiftPairId
    ObjectReference cog = None
    if surfaceCogTopTries == 0
        surfaceCogWaitTicks += 1
        cog = EnsureSurfaceLiftCog(player)
        bool loaded = cog != None && cog.Is3DLoaded()
        float waited = Utility.GetCurrentRealTime() - surfaceCogWaitStartedAt
        if !loaded && waited < 3.0
            if SinglePassLandingFade && !surfaceFadeInDone
                FO4SF_Placement.HoldPlainBlackFrame()
            endif
            surfaceCogPollBusy = false
            return
        endif
        Trace("lift_pair surface_cog wait_3d n=" + surfaceCogWaitTicks + " loaded=" + loaded)
        if !loaded
            surfaceCogWaiting3D = false
            surfaceCogRisePending = false
            Trace("surface_cog rise skipped reason=not_loaded")
            if !ShouldPlayFirstExitSurfaceRise() && GetPairCogState(pairId) != "A"
                Trace("lift_pair surface_cog top not_sent by=arrival state=" + GetPairCogState(pairId) + " reason=not_loaded")
            endif
            PutPlayerOnArrivalPad(player, "not_loaded")          ; fix 2: a skipped rise leaves the player standing on the pad
            DisableHilltopFloorBox("cog_not_loaded")
            surfaceCogPollBusy = false
            CompleteLandingFadeIn(player, surfaceCogWaitPath)
            return
        endif
        if ShouldPlayFirstExitSurfaceRise() || GetPairCogState(pairId) == "A"
            if !ShouldPlayFirstExitSurfaceRise()
                DisableHilltopFloorBox("later_ascent_state_a")
            endif
            surfaceCogWaiting3D = false
            surfaceCogPollBusy = false
            CompleteLandingFadeIn(player, surfaceCogWaitPath)
            return
        endif
        if player != None && player.IsDead()
            Trace("lift_pair surface_cog top not_sent by=arrival state=" + GetPairCogState(pairId) + " reason=dead")
            DisableHilltopFloorBox("dead_arrival")
            surfaceCogWaiting3D = false
            surfaceCogPollBusy = false
            CompleteLandingFadeIn(player, surfaceCogWaitPath)
            return
        endif
        if SinglePassLandingFade && !surfaceFadeInDone
            FO4SF_Placement.HoldPlainBlackFrame()
        endif
        surfaceCogTopTries = 1
        float now1 = Utility.GetCurrentRealTime()
        surfaceCogTopFirstAt = now1
        surfaceCogTopLastAt = now1
        bool ok1 = SendSurfaceCogToTop(cog, 1, "arrival")
        if ok1
            surfaceCogTopAccepted = true
            surfaceCogTopAcceptedAt = Utility.GetCurrentRealTime()
        else
            surfaceCogTopLastAt = Utility.GetCurrentRealTime()
        endif
        surfaceCogPollBusy = false
        return
    endif
    if player != None && player.IsDead()
        Trace("lift_pair surface_cog top not_sent by=arrival state=" + GetPairCogState(pairId) + " reason=dead")
        DisableHilltopFloorBox("dead_arrival_hold")
        surfaceCogWaiting3D = false
        surfaceCogTopTries = 0
        surfaceCogTopFirstAt = 0.0
        surfaceCogTopLastAt = 0.0
        surfaceCogTopAccepted = false
        surfaceCogTopAcceptedAt = 0.0
        surfaceCogPollBusy = false
        CompleteLandingFadeIn(player, surfaceCogWaitPath)
        return
    endif
    float now = Utility.GetCurrentRealTime()
    if surfaceCogTopAccepted
        float heldFor = now - surfaceCogTopAcceptedAt
        if heldFor < 0.5
            if SinglePassLandingFade && !surfaceFadeInDone
                FO4SF_Placement.HoldPlainBlackFrame()
            endif
            surfaceCogPollBusy = false
            return
        endif
        float px = 0.0
        float py = 0.0
        float pz = 0.0
        float padDist = 0.0
        if player != None
            px = player.GetPositionX()
            py = player.GetPositionY()
            pz = player.GetPositionZ()
            float pdx = px - (ArrivalX + MergeOffsetX)
            float pdy = py - (ArrivalY + MergeOffsetY)
            padDist = Math.sqrt(pdx * pdx + pdy * pdy)
        endif
        ; Declared fixed wait (FL-05): FO4 waits 0.5 s before fade-in (Vault111AlwaysEnableControlsScript.psc:13),
        ; cog top in place within 0.6 s (fact 4), script can read no cog state. Reading only, not a verdict (fact 11).
        Trace("lift_pair surface_cog top hold t=" + heldFor + " pos=" + px + " " + py + " " + pz + " pad_dist=" + padDist)
        DisableHilltopFloorBox("later_ascent_top")
        surfaceCogWaiting3D = false
        surfaceCogTopTries = 0
        surfaceCogTopFirstAt = 0.0
        surfaceCogTopLastAt = 0.0
        surfaceCogTopAccepted = false
        surfaceCogTopAcceptedAt = 0.0
        surfaceCogPollBusy = false
        CompleteLandingFadeIn(player, surfaceCogWaitPath)
        return
    endif
    ; Declared fixed retry spacing (FL-05): >= 0.5 s between tries, up to 3 calls total.
    if now - surfaceCogTopLastAt < 0.5
        if SinglePassLandingFade && !surfaceFadeInDone
            FO4SF_Placement.HoldPlainBlackFrame()
        endif
        surfaceCogPollBusy = false
        return
    endif
    surfaceCogTopTries += 1
    cog = EnsureSurfaceLiftCog(player)
    bool okNext = SendSurfaceCogToTop(cog, surfaceCogTopTries, "arrival")
    if okNext
        surfaceCogTopAccepted = true
        surfaceCogTopAcceptedAt = Utility.GetCurrentRealTime()
        surfaceCogPollBusy = false
        return
    endif
    surfaceCogTopLastAt = Utility.GetCurrentRealTime()
    if surfaceCogTopTries >= 3
        float topWaited = surfaceCogTopLastAt - surfaceCogTopFirstAt
        Trace("lift_pair surface_cog top timeout tries=3 waited=" + topWaited + " state=" + GetPairCogState(pairId))
        DisableHilltopFloorBox("later_ascent_timeout")
        surfaceCogWaiting3D = false
        surfaceCogTopTries = 0
        surfaceCogTopFirstAt = 0.0
        surfaceCogTopLastAt = 0.0
        surfaceCogTopAccepted = false
        surfaceCogTopAcceptedAt = 0.0
        surfaceCogPollBusy = false
        CompleteLandingFadeIn(player, surfaceCogWaitPath)
        return
    endif
    surfaceCogPollBusy = false
EndFunction

Function ReleaseStoryLandingFade()
{V1: Release Starfield's interior-to-exterior LoadingMenu black fade after Story exterior arrival; single-pass skips Timer 5 re-dims.}
    Actor player = Game.GetPlayer()
    if player == None || player.IsInInterior()
        return
    endif
    if SinglePassLandingFade
        if !surfaceFadeInDone && !landingAwaitingFadeIn && !surfaceCogWaiting3D
            string relPath = "immediate"
            if surfaceTriggeredLoad || loadingMenuClosedSeen
                relPath = "loading_close"
            endif
            BeginSurfaceCogWait3D(player, relPath)
        endif
        return
    endif
    float w3d = 0.0
    while !player.Is3DLoaded() && w3d < StartLoadTimeout
        Utility.Wait(0.25)
        w3d += 0.25
    endwhile
    if player.IsInInterior() || !player.Is3DLoaded()
        return
    endif
    Utility.Wait(0.5)
    if player.IsInInterior() || !player.Is3DLoaded()
        return
    endif
    ForceFadeIn("story_landing")
    storyFadeTicks = 0
    StartTimer(1.5, 5)
EndFunction

Function RunWarfareBranch(Actor player, int rowIdx)
    Game.SetInChargen(false, false, false)
    Form progForm = Game.GetFormFromFile(0x000880, "FO4SFProgression.esm")
    ScriptObject prog = None
    if progForm != None
        prog = progForm.CastAs("FO4SF_ProgressionQuest")
    endif
    if prog != None
        Var[] allocArgs = new Var[1]
        allocArgs[0] = "warfare"
        int tries = 0
        bool allocOk = false
        while !allocOk && tries < 3
            tries += 1
            allocOk = prog.CallFunction("OpenAttributeAllocation", allocArgs) as bool
        endwhile
        if !allocOk
            Var[] spreadArgs = new Var[2]
            spreadArgs[0] = "warfare"
            spreadArgs[1] = false
            allocOk = prog.CallFunction("OfferStandardSpread", spreadArgs) as bool
        endif
        Var[] bgArgs = new Var[1]
        bgArgs[0] = WarfareBgIndices[rowIdx]
        prog.CallFunction("ApplyWarfareBackground", bgArgs)
    endif
    RunPreworldLooksChoice(player, true)
    Game.ShowFirstPersonGeometry(true)
    Game.SetCharGenHUDMode(0)
    StripStarterItemsSilently(player)
    FillO2(player)
    if PipboyWristArmor != None
        pipboyGranted = true
        player.AddItem(PipboyWristArmor, 1, true)
        player.EquipItem(PipboyWristArmor, true, true)
    endif
    EnsureVaultInteractivesRegistered()
    if !SyncPipboyOwnedWornState(player)
        if PipboyAcquiredGlobal != None
            PipboyAcquiredGlobal.SetValue(1.0)
        endif
    endif
    int gearAdded = 0
    int k = 0
    while k < WarfareGearIds.Length
        if WarfareGearRowIndices[k] == rowIdx
            Form gForm = Game.GetFormFromFile(WarfareGearIds[k], WarfareGearPlugins[k])
            if gForm != None
                player.AddItem(gForm, WarfareGearCounts[k], true)
                if WarfareGearEquips[k]
                    player.EquipItem(gForm, false, true)
                endif
                gearAdded += 1
            endif
        endif
        k += 1
    endwhile
    Trace("warfare gear n=" + gearAdded)
    string markerPlugin = CorePlugin
    int markerId = WarfareMarkerIds[rowIdx]
    int spRow = FindWarfareStartPlaceRow(rowIdx, WarfareKeys[rowIdx])
    if StartPlacePlugins != None && spRow >= 0 && spRow < StartPlacePlugins.Length && StartPlaceModes[spRow] == 2
        markerPlugin = StartPlacePlugins[spRow]
        markerId = StartPlaceMarkerIds[spRow]
    endif
    ObjectReference wMarker = Game.GetFormFromFile(markerId, markerPlugin) as ObjectReference
    float wx = WarfareMarkerX[rowIdx] + MergeOffsetX
    float wy = WarfareMarkerY[rowIdx] + MergeOffsetY
    float wz = WarfareMarkerZ[rowIdx] + 1.0
    bool moveOk = false
    float dist = 9999.0
    ObjectReference targetMarker = wMarker
    int wMoveTry = 0
    while targetMarker != None && player.IsInInterior() && wMoveTry < 3
        wMoveTry += 1
        player.MoveTo(targetMarker, 0.0, 0.0, 0.0, True, False)
        float mWait = 0.0
        while (player.IsInInterior() || !player.Is3DLoaded()) && mWait < SurfaceWait
            Utility.Wait(0.25)
            mWait += 0.25
        endwhile
    endwhile
    if player.IsInInterior()
        ObjectReference eFallback = ExitTargetRef()
        if eFallback != None
            targetMarker = eFallback
            wx = ArrivalX + MergeOffsetX
            wy = ArrivalY + MergeOffsetY
            wz = ArrivalZ + 1.0
            int fbTry = 0
            while player.IsInInterior() && fbTry < 3
                fbTry += 1
                player.MoveTo(eFallback, 0.0, 0.0, 0.0, True, False)
                float fbWait = 0.0
                while (player.IsInInterior() || !player.Is3DLoaded()) && fbWait < SurfaceWait
                    Utility.Wait(0.25)
                    fbWait += 0.25
                endwhile
            endwhile
            Trace("warfare move fallback anchor=" + eFallback + " tries=" + fbTry + " interior=" + player.IsInInterior())
        endif
    endif
    if targetMarker != None && !player.IsInInterior()
        int setTry = 0
        while !moveOk && setTry < SurfaceTries
            setTry += 1
            player.SetPosition(wx, wy, wz)
            player.SetAngle(0.0, 0.0, WarfareHeadings[rowIdx])
            Cell wc = player.GetParentCell()
            bool coreCell = false
            if wc != None
                coreCell = (wc.GetFormID() / 16777216) == (targetMarker.GetFormID() / 16777216)
            endif
            float dx = player.GetPositionX() - wx
            float dy = player.GetPositionY() - wy
            float dz = player.GetPositionZ() - wz
            dist = dx * dx + dy * dy
            moveOk = dist <= 25.0 && dz > -FallDrop && dz < 3.0 && !player.IsInInterior() && coreCell
            if !moveOk && setTry < SurfaceTries
                Utility.Wait(0.25)
            endif
        endwhile
    endif
    float wPost3d = 0.0
    while !player.Is3DLoaded() && wPost3d < StartLoadTimeout
        Utility.Wait(0.25)
        wPost3d += 0.25
    endwhile
    Utility.Wait(0.5)
    Trace("warfare move ok=" + moveOk + " marker=" + wMarker + " dist=" + dist + " z=" + player.GetPositionZ())
    RunSharedMapSetup()
    if wMarker != None
        WorldSpace pw = player.GetWorldSpace()
        if pw != None
            wMarker.Enable(False)
            if wMarker.GetWorldSpace() != pw
                wMarker.MoveTo(player, wx - player.GetPositionX(), wy - player.GetPositionY(), WarfareMarkerZ[rowIdx] - player.GetPositionZ(), False, False)
            endif
            if wMarker.GetWorldSpace() == pw
                wMarker.SetPosition(wx, wy, WarfareMarkerZ[rowIdx])
            endif
        endif
        DiscoverMarkerViaMapMarkers(wMarker)
        Trace("arrival discovery silent=" + SilentArrivalDiscovery + " method=" + ArrivalDiscoveryMethod + " visible=" + wMarker.IsMapMarkerVisible() + " can_travel=" + wMarker.CanFastTravelToMarker() + " ref=" + wMarker)
    endif
    int slot = WarfareFactionSlots[rowIdx]
    float fame = WarfareFames[rowIdx]
    float infamy = WarfareInfamies[rowIdx]
    float karma = WarfareKarmas[rowIdx]
    int squadCap = WarfareSquadCaps[rowIdx]
    Form repForm = Game.GetFormFromFile(0x000800, "FO4SFReputation.esm")
    if repForm != None
        ScriptObject rep = repForm.CastAs("FO4SF_ReputationQuest")
        if rep != None
            Var[] repFacArgs = new Var[4]
            repFacArgs[0] = player
            repFacArgs[1] = slot
            repFacArgs[2] = fame
            repFacArgs[3] = infamy
            rep.CallFunction("SetFactionScoresAbsolute", repFacArgs)
            Var[] repKarmaArgs = new Var[2]
            repKarmaArgs[0] = player
            repKarmaArgs[1] = karma
            rep.CallFunction("SetKarmaAbsolute", repKarmaArgs)
        endif
    endif
    Faction fac = Game.GetFormFromFile(0x000810 + slot, "FO4SFReputation.esm") as Faction
    if fac != None
        player.AddToFaction(fac)
    endif
    GlobalVariable sqCapGlob = Game.GetFormFromFile(0x000801, "FO4SFCompanions.esm") as GlobalVariable
    if sqCapGlob != None
        sqCapGlob.SetValue(squadCap as float)
    endif
    Trace("warfare standing slot=" + slot + " fame=" + fame + " infamy=" + infamy + " karma=" + karma + " squad_cap=" + squadCap)
    ForceFadeIn("warfare")
    warfareFadeTicks = 0
    StartTimer(1.5, 4)
    AdvanceTo(210)
EndFunction

; Shared OnMenuOpenCloseEvent ownership: single LoadingMenu handler (start UI, surface landing, and plain-black death-reload cover) + ChargenMenu close.
Event OnMenuOpenCloseEvent(string asMenuName, bool abOpening)
    if asMenuName == PipboyMenuName
        HandlePipboyMenuEvent(abOpening)                     ; pip-exit lane: first open and first close after the pickup
        return
    endif
    if asMenuName == "LoadingMenu"
        if landingLoadingMode
            if h00SkipLoading
                UnregisterStartLoadingHook()
                return
            endif
            if abOpening
                loadingMenuOpen = true
                loadingMenuClosedSeen = false
                loadingMenuClosedAt = 0.0                    ; fix1: open again: no close to settle from
                surfaceTriggeredLoad = true
                Trace("story landing loading menu opened")
                if loadingBlackCoverEnabled
                    FO4SF_Placement.BeginHeldTransferFade()
                endif
            else
                loadingMenuOpen = false
                loadingMenuClosedSeen = true
                loadingMenuClosedAt = Utility.GetCurrentRealTime()
                Trace("story landing loading menu closed")
                if SinglePassLandingFade && !surfaceFadeInDone && (surfaceMovedAt > 0.0 || surfaceSets == 0 || landingAwaitingFadeIn || surfaceCogWaiting3D || landingFadePrepared)
                    FO4SF_Placement.HoldPlainBlackFrame()
                endif
                if landingFadePrepared && !surfaceFadeInDone
                    StartTimer(LandingFadeClosedSettle + 0.02, 14)   ; fix1: the held fade in asks again once the close has settled
                elseif landingAwaitingFadeIn && !surfaceFadeInDone && !surfaceCogWaiting3D
                    BeginSurfaceCogWait3D(Game.GetPlayer(), "loading_close")
                endif
            endif
            return
        endif
        if loadingBlackCoverEnabled
            if abOpening
                loadingMenuOpen = true
                loadingMenuClosedSeen = false
                Game.FadeOutGame(True, True, 0.0, 0.1, True)
                Trace("loading cover black opened why=" + loadingBlackCoverWhy)
            else
                loadingMenuOpen = false
                loadingMenuClosedSeen = true
                loadingBlackCoverEnabled = false
                Game.FadeOutGame(False, True, 0.0, 0.35, False)
                Trace("loading cover black closed why=" + loadingBlackCoverWhy)
            endif
            return
        endif
        if faded || startUiReady || GetStage() >= 5 || h00SkipLoading
            UnregisterStartLoadingHook()
            return
        endif
        if abOpening
            loadingMenuOpen = true
        else
            loadingMenuOpen = false
            loadingMenuClosedSeen = true
            Trace("mode loading menu closed")
        endif
        return
    endif
    if asMenuName == "ChargenMenu" && !abOpening
        if warfareWaitingCreator
            warfareWaitingCreator = false
            setupWaitingCreator = false
            Trace("warfare creator closed")
        elseif setupWaitingCreator
            setupWaitingCreator = false
            Trace("setup creator closed")
        endif
    endif
EndEvent

Function QueueSharedMapSetup(string why)
{Non-blocking map setup: runs FO4SF_MapMarkers.PrepareKnownUndiscoveredAll in its own thread (RunQueuedMapSetup, started
 with CallFunctionNoWait on this quest), so the caller does not wait and mapSetupRunning says when it has returned.}
    if h00SkipMap
        Trace("h00 skipped shared map setup")
        return
    endif
    if mapSetupDone || mapSetupQueued
        return
    endif
    mapSetupQueued = true
    ScriptObject mm = None
    if MapMarkerQuestIds != None && MapMarkerQuestIds.Length > 0
        Form mmForm = Game.GetFormFromFile(MapMarkerQuestIds[0], "FO4SFMapMarkers.esm")
        if mmForm != None
            mm = mmForm.CastAs("FO4SF_MapMarkers")
        endif
    endif
    if mm != None
        ; D-LIFT-16: was mm.CallFunctionNoWait, which left no state saying when the setup had ended, so the stage-20 autosave
        ; was requested while it ran (s4-run26: queued rt=101.25, autosave rt=101.43, prepare_all done rt=112.05).
        mapSetupRunning = true
        Var[] runArgs = new Var[2]
        runArgs[0] = mm
        runArgs[1] = why
        Self.CallFunctionNoWait("RunQueuedMapSetup", runArgs)
    else
        int i = 0
        while CoreMarkerIds != None && i < CoreMarkerIds.Length
            ObjectReference cm = Game.GetFormFromFile(CoreMarkerIds[i], CorePlugin) as ObjectReference
            if cm != None
                cm.Enable(False)
            endif
            i += 1
        endwhile
    endif
    mapSetupDone = true
    Trace("map setup queued by=" + why)
EndFunction

Function RunQueuedMapSetup(ScriptObject mm, string why)
{D-LIFT-16: the queued map setup's own thread. Waits for PrepareKnownUndiscoveredAll to return, clears mapSetupRunning,
 then requests a vault autosave that waited for it (an event of the setup's end, not a timer).}
    if mm != None
        mm.CallFunction("PrepareKnownUndiscoveredAll", new Var[0])
    endif
    mapSetupRunning = false
    Trace("map setup finished by=" + why)
    if vaultAutosaveAfterMapSetup
        vaultAutosaveAfterMapSetup = false
        TriggerVaultPodRecoveryAutosave(GetStage())
    endif
    if pickupAutosaveAfterMapSetup
        pickupAutosaveAfterMapSetup = false
        TriggerVaultPickupAutosave(GetStage())
    endif
EndFunction

int Function RunSharedMapSetup()
{X4 / S5 single shared map setup function: prepares all markers as known & undiscovered, logging count and elapsed time.}
    if h00SkipMap
        Trace("h00 skipped shared map setup")
        return 0
    endif
    if mapSetupDone
        return CoreMarkerIds.Length
    endif
    mapSetupDone = true
    float t0 = Utility.GetCurrentRealTime()
    int count = 0
    ScriptObject mm = None
    if MapMarkerQuestIds.Length > 0
        Form mmForm = Game.GetFormFromFile(MapMarkerQuestIds[0], "FO4SFMapMarkers.esm")
        if mmForm != None
            mm = mmForm.CastAs("FO4SF_MapMarkers")
        endif
    endif
    if mm != None
        count = mm.CallFunction("PrepareKnownUndiscoveredAll", new Var[0]) as int
    endif
    int i = 0
    while i < CoreMarkerIds.Length
        ObjectReference cm = Game.GetFormFromFile(CoreMarkerIds[i], CorePlugin) as ObjectReference
        if cm != None
            cm.Enable(False)
            if mm == None
                count += 1
            endif
        endif
        i += 1
    endwhile
    float elapsed = Utility.GetCurrentRealTime() - t0
    Trace("map setup done markers=" + count + " elapsed=" + elapsed)
    return count
EndFunction

bool Function SyncPipboyOwnedWornState(Actor player)
{Syncs FO4SF_PipboyAcquired (1.0 iff owned AND worn; 0.0 if missing or unequipped) for pickup/equip/unequip/load.}
    if PipboyAcquiredGlobal == None || player == None || PipboyWristArmor == None
        return false
    endif
    bool owned = player.GetItemCount(PipboyWristArmor) > 0
    bool worn = owned && player.IsEquipped(PipboyWristArmor)
    if owned && worn
        PipboyAcquiredGlobal.SetValue(1.0)
    else
        PipboyAcquiredGlobal.SetValue(0.0)
    endif
    return owned && worn
EndFunction

Function LogPipboyWrist3DNodes(Actor player)
{Logs wrist housing & screen node attachment ~1 s after pickup or re-equip across all 4 staged 1P/3P NIF node prefixes.}
    if player == None
        return
    endif
    bool hasHousing = player.HasNode("FO4WristHousing1st_21") || player.HasNode("FO4WristHousing1stF_21") || player.HasNode("FO4WristHousingM_21") || player.HasNode("FO4WristHousingF_21") || player.HasNode("FO4WristHousing1st_01") || player.HasNode("FO4WristHousing1stF_01") || player.HasNode("FO4WristHousingM_11") || player.HasNode("FO4WristHousingF_11")
    bool hasScreen = player.HasNode("PipboyScreen")
    ; fix1 (14 Dec 2026). DON'T REPEAT: this line said "housing=false" twice in the owner run of 13 Dec while the whole
    ; Pip-Boy body was on the picture. The housing geometry is named <prefix>_<group number> by the stager, and the
    ; number changes from build to build, so a miss on the eight names kept here proves nothing. The screen node has a
    ; fixed name and is the read that counts; the housing read is logged as a name match only.
    string housingRead = "name_not_matched_proves_nothing"
    if hasHousing
        housingRead = "name_matched"
    endif
    Trace("pipboy wrist 3d screen=" + hasScreen + " housing_node=" + housingRead + " names_checked=8")
EndFunction

bool Function EnsurePipboyWristEquipped(Actor player, string why)
    if player == None || PipboyWristArmor == None
        return false
    endif
    bool acq = pipboyGranted || pipboyPickedUp || (PipboyAcquiredGlobal != None && PipboyAcquiredGlobal.GetValue() >= 0.5)
    if !acq && why != "pickup"
        return false
    endif
    if player.GetItemCount(PipboyWristArmor) <= 0
        player.AddItem(PipboyWristArmor, 1, true)
    endif
    if why == "load" || !player.IsEquipped(PipboyWristArmor)
        player.EquipItem(PipboyWristArmor, true, true)
    endif
    bool worn = player.IsEquipped(PipboyWristArmor)
    if PipboyAcquiredGlobal != None && (why == "pickup" || worn)
        PipboyAcquiredGlobal.SetValue(1.0)
    else
        SyncPipboyOwnedWornState(player)
    endif
    if why == "pickup"
        Trace("pipboy wrist equipped item=" + PipboyWristArmor + " worn=" + worn + " slot=" + PipboyWristSlotLabel)
        ; [HOOK:Worker1] QueueSharedMapSetup("pickup")
    else
        Trace("pipboy wrist reequip on_load=" + why + " acquired=" + acq + " worn=" + worn)
    endif
    if worn
        StartTimer(1.0, 9)
    endif
    return worn
EndFunction

Function EnsureVaultInteractivesRegistered()
    Actor player = Game.GetPlayer()
    if !itemWatchRegistered && player != None && VaultPistolBase != None
        itemWatchRegistered = true
        AddInventoryEventFilter(VaultPistolBase)
        if VaultAmmoBase != None
            AddInventoryEventFilter(VaultAmmoBase)
            Trace("pistol ammo filter added base=" + VaultAmmoBase)
        endif
        Trace("pistol filter added base=" + VaultPistolBase + " id=" + VaultPistolId)
        RegisterForRemoteEvent(player as ObjectReference, "OnItemAdded")
    endif
    RegisterVaultBatonFilter(player)
    if !pipboyEquipWatchRegistered && player != None && PipboyWristArmor != None
        pipboyEquipWatchRegistered = true
        AddInventoryEventFilter(PipboyWristArmor)
        RegisterForRemoteEvent(player, "OnItemEquipped")
        RegisterForRemoteEvent(player, "OnItemUnequipped")
        RegisterForRemoteEvent(player as ObjectReference, "OnItemRemoved")
    endif
    if !pipboyRegistered && PipboyCorpseRef != None
        pipboyRegistered = true
        RegisterForRemoteEvent(PipboyCorpseRef, "OnActivate")
        Trace("pipboy activator registered ref=" + PipboyCorpseRef + " id=" + PipboyCorpseRef.GetFormID() + " pos=" + PipboyCorpseRef.GetPositionX() + " " + PipboyCorpseRef.GetPositionY() + " " + PipboyCorpseRef.GetPositionZ())
    endif
    if !cogDoorRegistered && CogDoorId > 0
        cogDoorWatchedRef = Game.GetFormFromFile(CogDoorId, VaultPlugin) as ObjectReference
        if cogDoorWatchedRef != None
            cogDoorRegistered = true
            if TestModeGlobal == None || TestModeGlobal.GetValue() == 0.0
                if IsFix1OnlyPortTest()
                    cogDoorWatchedRef.BlockActivation(True, False)
                else
                    cogDoorWatchedRef.BlockActivation(True, True)
                endif
            endif
            RegisterForRemoteEvent(cogDoorWatchedRef, "OnActivate")
        endif
    endif
    if !consoleRegistered && GearDoorConsoleRef != None
        consoleWatchedRef = GearDoorConsoleRef
        consoleRegistered = true
        RegisterForRemoteEvent(consoleWatchedRef, "OnActivate")
        Trace("console activator registered ref=" + consoleWatchedRef + " id=" + consoleWatchedRef.GetFormID() + " pos=" + consoleWatchedRef.GetPositionX() + " " + consoleWatchedRef.GetPositionY() + " " + consoleWatchedRef.GetPositionZ())
    endif
    if !portConsoleRegistered && ConsoleRefId > 0
        portConsoleWatchedRef = Game.GetFormFromFile(ConsoleRefId, VaultPlugin) as ObjectReference
        if portConsoleWatchedRef != None
            portConsoleRegistered = true
            if portConsoleWatchedRef != consoleWatchedRef
                RegisterForRemoteEvent(portConsoleWatchedRef, "OnActivate")
                Trace("console port activator registered ref=" + portConsoleWatchedRef)
            endif
        endif
    endif
    if GetStage() >= 30
        BlockConsoleAfterDoor("registered_after_door")      ; a save from after the door (fix3, A6)
    endif
EndFunction

Function BlockConsoleAfterDoor(string why)
{fix3 (owner run 14 Dec, A6): after the door had started the console still offered "VAULT DOOR CONTROLS / ACTIVATE [E]".
 Fallout 4's console is spent once the door opens. Block activation and hide the prompt on the console activator and on
 the ported console. One line: console block after_door=true why=.. console=.. port=..}
    if !ConsoleBlockAfterDoor
        return
    endif
    ObjectReference portCon = portConsoleWatchedRef
    if portCon == None && ConsoleRefId > 0
        portCon = Game.GetFormFromFile(ConsoleRefId, VaultPlugin) as ObjectReference
    endif
    bool didConsole = false
    bool didPort = false
    if consoleWatchedRef != None
        consoleWatchedRef.BlockActivation(true, true)
        didConsole = consoleWatchedRef.IsActivationBlocked()
    endif
    if portCon != None && portCon != consoleWatchedRef
        portCon.BlockActivation(true, true)
        didPort = portCon.IsActivationBlocked()
    endif
    if !consoleBlocked
        Trace("console block after_door=true why=" + why + " console=" + didConsole + " port=" + didPort + " hide_text=true stage=" + GetStage())
    endif
    consoleBlocked = true
EndFunction

Function FaceConsoleLevel(Actor player, ObjectReference target)
{fix3 (A6 framing, FIX-PLAN S-M route): turn the player to the console and level the view before the raise. SetAngle on
 the player is the route the door and talk scripts already use (FO4SF_LoadDoorQuest, Codsworth camera_guard).}
    if !ConsoleFaceLevel || player == None || target == None
        return
    endif
    float fromZ = player.GetAngleZ()
    float fromX = player.GetAngleX()
    float toZ = fromZ + player.GetHeadingAngle(target)
    if toZ < 0.0
        toZ += 360.0
    elseif toZ >= 360.0
        toZ -= 360.0
    endif
    player.SetAngle(0.0, 0.0, toZ)
    Trace("console framing face_level=true pitch_from=" + fromX + " pitch_to=0 heading_from=" + fromZ + " heading_to=" + toZ + " target=" + target)
EndFunction

Event Actor.OnItemEquipped(Actor akSender, Form akBaseObject, ObjectReference akReference)
    if PipboyWristArmor != None && akBaseObject == PipboyWristArmor && akSender == Game.GetPlayer()
        SyncPipboyOwnedWornState(akSender)
    endif
EndEvent

Event Actor.OnItemUnequipped(Actor akSender, Form akBaseObject, ObjectReference akReference)
    if PipboyWristArmor != None && akBaseObject == PipboyWristArmor && akSender == Game.GetPlayer()
        SyncPipboyOwnedWornState(akSender)
    endif
EndEvent

Event ObjectReference.OnItemRemoved(ObjectReference akSender, Form akBaseItem, int aiItemCount, ObjectReference akItemReference, ObjectReference akDestContainer, int aiTransferReason)
    Actor player = Game.GetPlayer()
    if PipboyWristArmor != None && akBaseItem == PipboyWristArmor && player != None && akSender == (player as ObjectReference)
        SyncPipboyOwnedWornState(player)
    endif
EndEvent

Event ObjectReference.OnItemAdded(ObjectReference akSender, Form akBaseItem, int aiItemCount, ObjectReference akItemReference, ObjectReference akSourceContainer, int aiTransferReason)
    if GetStage() >= 40 || akBaseItem == None
        return
    endif
    if akBaseItem == VaultPistolBase
        if !pistolPickedLogged
            pistolPickedLogged = true
            Actor player = Game.GetPlayer()
            bool equipped = False
            if player != None
                if !player.IsEquipped(akBaseItem)
                    player.EquipItem(akBaseItem, False, False)
                endif
                equipped = player.IsEquipped(akBaseItem)
            endif
            Trace("pistol picked item=" + akBaseItem + " count=" + aiItemCount + " equipped=" + equipped + " base=" + VaultPistolBase)
        endif
    elseif VaultAmmoBase != None && akBaseItem == VaultAmmoBase
        if !ammoPickedLogged
            ammoPickedLogged = true
            int grantedCount = aiItemCount
            if akSourceContainer == None && VaultAmmoCount > aiItemCount
                int topUp = VaultAmmoCount - aiItemCount
                Actor ammoPlayer = Game.GetPlayer()
                if ammoPlayer != None
                    ammoPlayer.AddItem(VaultAmmoBase, topUp, true)
                    grantedCount = aiItemCount + topUp
                endif
            endif
            Trace("pistol ammo picked item=" + akBaseItem + " count=" + grantedCount + " base=" + VaultAmmoBase)
        endif
    else
        HandleMQ102BatonTake(akBaseItem, aiItemCount)
    endif
EndEvent

Event ObjectReference.OnActivate(ObjectReference akSender, ObjectReference akActionRef)
    Actor player = Game.GetPlayer()
    if akSender == None || player == None
        return
    endif
    if PipboyCorpseRef != None && akSender == PipboyCorpseRef && (akActionRef == player || akActionRef == None)
        HandlePipboyPickup(player)
        return
    endif
    if akActionRef != player
        return
    endif
    if surfaceCallButtonRef != None && akSender == surfaceCallButtonRef
        HandleSurfaceCallButtonActivate(player)
        return
    endif
    ObjectReference activeCog = GetPairSurfaceCog(ActiveLiftPairId)
    if activeCog != None && akSender == activeCog
        if !liftPairActive && !liftPairTransferPending && !returnAsked
            returnAsked = true
            int surfActBtn = ShowPausedExitLiftMenu(player, true)
            if surfActBtn < 0 && ReturnMessage != None
                surfActBtn = ReturnMessage.Show()
            endif
            Trace("return lift prompt button=" + surfActBtn + " source=surface_cog")
            if surfActBtn == 0
                if !StartPairedLiftRide(player, true)
                    if lastLiftRefusalReason == "play_refused" || lastLiftRefusalReason == "cog_unavailable"
                        Trace("lift_pair fallback_move dir=down reason=" + lastLiftRefusalReason)
                        ArriveOnInteriorLift(player, "fallback_move")
                    else
                        returnAsked = false
                    endif
                endif
            else
                if surfActBtn == 1
                    OpenLiftAttributeAllocation()
                endif
                returnAsked = false
            endif
        endif
        return
    endif
    if cogDoorWatchedRef != None && akSender == cogDoorWatchedRef
        if GetStage() < 30 && (TestModeGlobal == None || TestModeGlobal.GetValue() == 0.0)
            int curState = cogDoorWatchedRef.GetOpenState()
            if curState == 1 || curState == 2
                cogDoorWatchedRef.SetOpen(False)
                curState = cogDoorWatchedRef.GetOpenState()
            endif
            Trace("cog door activate blocked by=player open_state=" + curState)
        endif
        return
    endif
    bool isPortConsole = portConsoleWatchedRef != None && akSender == portConsoleWatchedRef
    if !isPortConsole && ConsoleRefId > 0
        ObjectReference portCon = Game.GetFormFromFile(ConsoleRefId, VaultPlugin) as ObjectReference
        isPortConsole = portCon != None && akSender == portCon
    endif
    if (consoleWatchedRef != None && akSender == consoleWatchedRef) || isPortConsole
        if isPortConsole
            Trace("console port ref activated ref=" + akSender)
        endif
        ActivateGearDoorConsole()
    endif
EndEvent

Function ActivateGearDoorConsole()
{Opens Vault 111's gear door from its console activation once the Pip-Boy is equipped, advancing to stage 30.}
    if consoleOpening
        return
    endif
    int stage = GetStage()
    if stage < 10 || stage >= 40
        return
    endif
    if stage >= 30 && consoleSceneDone && ConsoleBlockAfterDoor
        BlockConsoleAfterDoor("press_after_door")          ; fix3 (A6): the door is open, the console is spent
        return
    endif
    bool hasPipboy = PipboyAcquiredGlobal != None && PipboyAcquiredGlobal.GetValue() >= 0.5
    if !hasPipboy && (TestModeGlobal == None || TestModeGlobal.GetValue() == 0.0)
        if NoPipboyMsg != None
            NoPipboyMsg.Show()
        endif
        Trace("console refused: no pipboy")
        return
    endif
    ; DON'T REPEAT (pip-exit lane, 13 Dec 2026):
    ; 1. OPEN-02 (docs/quests/known-bugs/opening-sequence.md): never make the door wait on the plug-in animation or on
    ;    any animation event. Every step below is a timed wait and the door is opened by SetOpen as before.
    ; 2. The build before this one was one press and a 2 s wait with the player free. Fallout 4 holds him about 11 s.
    ; 3. The two screen lines are NOT on the Pip-Boy glass yet (no plugin call): plain messages stand in (S-46).
    if sceneHoldLayer != None
        Trace("console refused: scene hold why=" + sceneHoldWhy)
        return
    endif
    consoleOpening = true
    Actor conPlayer = Game.GetPlayer()
    bool held = false
    if !consoleSceneDone && stage < 30                       ; a press after the door has started plays no scene again
        held = BeginSceneHold("door_console", 2, ConsoleHoldSafety)
    endif
    float conStartedAt = Utility.GetCurrentRealTime()
    if held && conPlayer != None
        ObjectReference faceTarget = consoleWatchedRef
        if ConsoleRefId > 0
            ObjectReference faceCon = Game.GetFormFromFile(ConsoleRefId, VaultPlugin) as ObjectReference
            if faceCon != None
                faceTarget = faceCon
            endif
        endif
        FaceConsoleLevel(conPlayer, faceTarget)             ; fix3 (A6 framing): level view, facing the console, before the raise
        Idle armIdle = Game.GetFormFromFile(0x000C154F, "Starfield.esm") as Idle
        if armIdle != None
            conPlayer.PlayIdle(armIdle)                      ; the raise we have; Fallout 4 pulls the plug here
        endif
    endif
    ObjectReference portCon = None
    if ConsoleRefId > 0
        portCon = Game.GetFormFromFile(ConsoleRefId, VaultPlugin) as ObjectReference
    endif
    if held
        Utility.Wait(ConsoleArmLead)
    endif
    PlayConsoleClip(portCon, "Play01")                       ; the cover flips as the screen comes on (FO4: Stage2)
    if held
        ShowConsoleRemoteAccess()
        Utility.Wait(ConsoleButtonDelay)
    endif
    PlayConsoleClip(portCon, "StateC_Play")                  ; the red button goes in (FO4: Stage3; no second press)
    if held
        Utility.Wait(ConsoleDoorDelay)
    endif
    ObjectReference cogDoor = None
    if CogDoorId > 0
        cogDoor = Game.GetFormFromFile(CogDoorId, VaultPlugin) as ObjectReference
    endif
    if cogDoor != None
        cogDoor.BlockActivation(False, False)
        int before = cogDoor.GetOpenState()
        if before != 1 && before != 2
            cogDoor.SetOpen(True)
        endif
        Utility.Wait(ConsoleDoorCheckWait)
        int after = cogDoor.GetOpenState()
        Trace("cog door console activated ref=" + consoleWatchedRef + " before=" + before + " after=" + after)
        if after != 1 && after != 2
            Trace("cog door open failed state=" + after)
            if TestModeGlobal == None || TestModeGlobal.GetValue() == 0.0
                if IsFix1OnlyPortTest()
                    cogDoor.BlockActivation(True, False)
                else
                    cogDoor.BlockActivation(True, True)
                endif
            endif
            consoleOpening = false
            EndConsoleHold("door_failed", conStartedAt)
            return
        endif
    else
        Trace("cog door " + VaultPlugin + ":" + CogDoorId + " does not resolve")
        if CogDoorId > 0
            Trace("cog door open failed state=-1")
            consoleOpening = false
            EndConsoleHold("door_missing", conStartedAt)
            return
        endif
    endif
    consoleOpening = false
    consoleSceneDone = true
    EndConsoleHold("door_started", conStartedAt)
    if GetStage() < 30
        AdvanceTo(30, "vault_console")
        Trace("catwalk hint shown")
    endif
    BlockConsoleAfterDoor("door_started")                   ; fix3 (A6): no "Activate" on the console after the door opens
EndFunction

Function PlayConsoleClip(ObjectReference portCon, string clip)
{fix1 (14 Dec 2026). DON'T REPEAT: the ported console (ConsoleRefId) is loaded but carries no animation graph in
 Starfield, so PlayAnimation of ANY clip name on it is a Papyrus error and nothing moves (owner run 13 Dec: one error
 for "Stage2", one for "Stage3"). Papyrus cannot ask an object whether it has a graph, so the calls sit behind a
 switch, ConsoleAnimGraph. fix3b (15 Dec 2026): the graph now comes from FO4SFDoorConsole.esm (the console's animated
 model on Starfield's generic state graph), so the switch is on and the events are that graph's own: "Play01" for the
 cover and "StateC_Play" for the button. DON'T REPEAT: Fallout 4's names "Stage2"/"Stage3" are not events of that
 graph; "Play02" snaps the cover shut. The script and the plugin go in together: with the plugin absent the switch
 must be false. The step's place in the timed sequence does not move either way; the door never waits on a clip
 (OPEN-02).}
    if portCon == None
        return
    endif
    if !ConsoleAnimGraph
        if !consoleClipSkipLogged
            consoleClipSkipLogged = true
            Trace("console clip skipped clip=" + clip + " reason=no_anim_graph ref=" + portCon + " switch=ConsoleAnimGraph later_clips=skipped_unlogged timing=kept")
        endif
        return
    endif
    bool clipOk = portCon.PlayAnimation(clip)
    Trace("console clip asked clip=" + clip + " ok=" + clipOk + " ref=" + portCon)
EndFunction

Function HandlePipboyPickup(Actor player)
{Equips FO4SF_PipboyWrist, forces 1st person & sheathes weapon before playing IdleExamineWatch (0x000C154F),
 sets FO4SF_PipboyAcquired=1 when owned+worn, and triggers one vault pickup autosave.}
    if pipboyPickedUp
        return
    endif
    pipboyPickedUp = true
    pipboyGranted = true
    if PipboyCorpseRef != None
        UnregisterForRemoteEvent(PipboyCorpseRef, "OnActivate")
    endif
    ; DON'T REPEAT (pip-exit lane, 13 Dec 2026):
    ; 1. The build before this one equipped, played one idle and autosaved at once: no hold, autosave before the first
    ;    close. Fallout 4 holds the player from the press to the first close and saves after it (PARITY.md).
    ; 2. Do not wait on an animation event to give control back (OPEN-02): every wait here is a timer, and timer 11
    ;    drops the hold whatever happens.
    ; 3. Do not fake the first open: the plugin has no script route yet. RequestPipboyPlugin is the hook.
    bool held = BeginSceneHold("pipboy_pickup", 1, PipboyPickupSafety)
    bool worn = EnsurePipboyWristEquipped(player, "pickup")
    ; [HOOK:Worker1] Shared map setup call spot after pickup equip: QueueSharedMapSetup("pickup")
    Game.ForceFirstPerson()
    if player != None
        player.SheatheWeapon()
    endif
    bool examinePlayed = false
    Idle examineIdle = Game.GetFormFromFile(0x000C154F, "Starfield.esm") as Idle
    if examineIdle != None && player != None
        examinePlayed = player.PlayIdle(examineIdle)
    endif
    if PipboyCorpseRef != None
        PipboyCorpseRef.DisableNoWait(False)
    endif
    if PortPipboyStaticId > 0
        ObjectReference staticPipboy = Game.GetFormFromFile(PortPipboyStaticId, VaultPlugin) as ObjectReference
        if staticPipboy != None
            staticPipboy.DisableNoWait(False)
        endif
    endif
    Trace("pipboy pickup equipped flag=1 worn=" + worn)     ; this line is quoted by test cards: keep it as it is
    Trace("pipboy pickup hold held=" + held)
    QueueSharedMapSetup("pickup")
    Trace("pipboy pickup examine_idle=" + examinePlayed)
    pipboyFirstOpenPending = true
    pipboyFirstOpenSeen = false
    pipboyMenuOpenNow = false
    RegisterForMenuOpenCloseEvent(PipboyMenuName)
    if PipboyPickupHold > 0.0
        Utility.Wait(PipboyPickupHold)                       ; stand-in for the 14.7 s hand animation (STAND-INS S-45)
    endif
    if !pipboyFirstOpenPending
        return                                               ; the safety timer or a load ended the pickup meanwhile
    endif
    if pipboyFirstOpenSeen
        return                                               ; the player opened it himself: the first close ends it
    endif
    if player != None
        Trace("pipboy pickup readback weapon_drawn=" + player.IsWeaponDrawn() + " after_s=" + PipboyPickupHold)  ; fix1: a real read
    endif
    bool openAsked = RequestPipboyPlugin(2.0, "first_open_boot")
    if !pipboyFirstOpenPending
        return                                               ; fix1: ended while the request waited for the plugin's answer
    endif
    if openAsked && held
        ; fix1: the open (and even the close) may already have come while the request waited for its answer.
        if !pipboyFirstOpenSeen
            StartTimer(PipboyFirstOpenWait, 12)
            Trace("pipboy pickup waits for first open wait_s=" + PipboyFirstOpenWait + " then first close; safety_s=" + PipboyPickupSafety)
        elseif !pipboyMenuOpenNow
            StartTimer(PipboyCloseSettle, 12)
        endif
        return
    endif
    if !openAsked
        FinishPipboyPickup("no_plugin_route")
    else
        FinishPipboyPickup("no_lock")
    endif
EndFunction

Function ShowConsoleRemoteAccess()
{The door console's screen: two lines for ConsoleScreenSeconds, the second after ConsoleReadyDelay. On the Pip-Boy glass
 when the plugin answers the hook; until then two plain messages, a marked stand-in (STAND-INS S-46).}
    float reqAt = Utility.GetCurrentRealTime()
    bool onGlass = RequestPipboyPlugin(3.0, "console_remote_access")
    float reqTook = Utility.GetCurrentRealTime() - reqAt     ; fix1: the wait for the plugin's answer is part of the screen time
    if reqTook < 0.0
        reqTook = 0.0
    endif
    if !onGlass
        Debug.Notification(ConsoleScreenLine1)
    endif
    float readyAfter = ConsoleReadyDelay
    if readyAfter > ConsoleScreenSeconds
        readyAfter = ConsoleScreenSeconds
    endif
    float firstWait = readyAfter - reqTook
    float restWait = ConsoleScreenSeconds - readyAfter
    if firstWait < 0.0
        restWait = restWait + firstWait                      ; the answer took longer than the first line stands: the rest pays
        firstWait = 0.0
    endif
    if firstWait > 0.0
        Utility.Wait(firstWait)
    endif
    if !onGlass
        Debug.Notification(ConsoleScreenLine2)
    endif
    if restWait > 0.0
        Utility.Wait(restWait)
    endif
    bool standIn = !onGlass
    Trace("console screen shown on_glass=" + onGlass + " stand_in=" + standIn + " s=" + ConsoleScreenSeconds)
EndFunction

Function EndConsoleHold(string why, float conStart)
{Controls back after the door console, whatever happened to the door.}
    float total = Utility.GetCurrentRealTime() - conStart
    if sceneHoldWhy == "door_console"
        EndSceneHold("console_" + why)
    endif
    Trace("console sequence end why=" + why + " total_s=" + total)
EndFunction

bool Function RequestPipboyPlugin(float code, string what)
{HOOK pipboy-plugin-request. Asks the Pip-Boy plugin to act for a script: 2 = open on STAT with the boot film,
 3 = show the door console's two lines on the glass. The plugin has NO such route today (PipboyOpenRequestId = 0):
 this returns false and the caller carries on without it. It needs a global the plugin polls and zeroes.}
    ; fix1 (14 Dec 2026). DON'T REPEAT:
    ; 1. The route is a global the plugin polls and ZEROES when it takes a request. A record that exists while the
    ;    installed plugin does not poll it (plugin older than the .esm) must not swallow the request: the script waits
    ;    PipboyRequestAckWait for the zero, takes the request back if it never comes, and the caller falls back.
    ; 2. The global is bound by the PipboyRequestGlobal property (preferred) or by PipboyOpenRequestId; with neither
    ;    the old log line is written and the caller carries on as before.
    GlobalVariable req = PipboyRequestGlobal
    string boundBy = "property"
    if req == None
        boundBy = "form_id"
        if PipboyOpenRequestId > 0
            req = Game.GetFormFromFile(PipboyOpenRequestId, PipboyOpenRequestPlugin) as GlobalVariable
        endif
    endif
    if req == None
        Trace("pipboy plugin request=" + what + " sent=False reason=no_plugin_route hook=PipboyOpenRequestId")
        return false
    endif
    req.SetValue(code)
    float ackWaited = 0.0
    bool taken = req.GetValue() < 0.5
    while !taken && ackWaited < PipboyRequestAckWait
        Utility.Wait(0.1)
        ackWaited += 0.1
        taken = req.GetValue() < 0.5
    endwhile
    if !taken
        req.SetValue(0.0)                                    ; never leave a request standing for a later moment
        Trace("pipboy plugin request=" + what + " sent=True taken=False reason=plugin_did_not_take code=" + code + " waited_s=" + ackWaited + " bound_by=" + boundBy + " fallback=as_without_route")
        return false
    endif
    Trace("pipboy plugin request=" + what + " sent=True code=" + code + " taken=True waited_s=" + ackWaited + " bound_by=" + boundBy)
    return true
EndFunction

Function HandlePipboyMenuEvent(bool abOpening)
{First open and first close of the Pip-Boy after the pickup. A close counts only once it has lasted PipboyCloseSettle:
 the plugin's boot film hides the menu and shows it again at once.}
    if !pipboyFirstOpenPending
        UnregisterForMenuOpenCloseEvent(PipboyMenuName)
        return
    endif
    pipboyMenuOpenNow = abOpening
    if abOpening
        CancelTimer(12)
        if !pipboyFirstOpenSeen
            pipboyFirstOpenSeen = true
            Trace("pipboy first open seen held=" + (sceneHoldLayer != None))
        endif
        return
    endif
    if pipboyFirstOpenSeen
        StartTimer(PipboyCloseSettle, 12)
    endif
EndFunction

Function HandlePipboyOpenTimer()
{Timer 12: either the asked-for open never came, or a close has lasted long enough to be the first close.}
    if !pipboyFirstOpenPending
        return
    endif
    if !pipboyFirstOpenSeen
        FinishPipboyPickup("open_not_seen")
        return
    endif
    if pipboyMenuOpenNow
        return                                               ; reopened (boot film handing over to the page)
    endif
    FinishPipboyPickup("first_close")
EndFunction

Function FinishPipboyPickup(string why)
{The end of the pickup, once: controls back first, then the autosave (Fallout 4: controls at close + 0.7 s, then the save).}
    if !pipboyFirstOpenPending
        return
    endif
    pipboyFirstOpenPending = false
    CancelTimer(12)
    UnregisterForMenuOpenCloseEvent(PipboyMenuName)
    if sceneHoldWhy == "pipboy_pickup"
        EndSceneHold("pipboy_" + why)
    endif
    Trace("pipboy pickup finished why=" + why + " first_open_seen=" + pipboyFirstOpenSeen)
    TriggerVaultPickupAutosave(GetStage())
EndFunction

bool Function BeginSceneHold(string why, int kind, float safetySeconds)
{One scripted hold at a time, on our own input layer, with a safety timer. kind 1 = pickup (move, camera switch, menu),
 2 = door console (those and VATS), 3 = lift ride (those, fighting, activate, favourites), 4 = arrival (everything).
 False when another hold is running or the game gives no layer; the caller then goes on without a hold.}
    if sceneHoldLayer != None
        Trace("scene hold refused why=" + why + " held_by=" + sceneHoldWhy)
        return false
    endif
    sceneHoldLayer = InputEnableLayer.Create()
    if sceneHoldLayer == None
        Trace("scene hold failed why=" + why + " reason=no_input_layer")
        return false
    endif
    sceneHoldWhy = why
    sceneHoldStartedAt = Utility.GetCurrentRealTime()
    ApplySceneHoldControls(kind)
    SetPipboyKeyHold(true, why)                              ; fix1: the Pip-Boy keys too, when the plugin has the route
    StartTimer(safetySeconds, 11)
    Trace("scene hold begin why=" + why + " kind=" + kind + " safety_s=" + safetySeconds)
    return true
EndFunction

Function SetPipboyKeyHold(bool on, string why)
{fix1 (14 Dec 2026) HOOK pipboy-plugin-key-hold. Fallout 4's scene layer takes the Pip-Boy key away; our input layer
 cannot (the Pip-Boy key is the plugin's own). The plugin reads a second global: 0.5 or more = its Pip-Boy keys open
 nothing (the script's own requests still do; closing is not blocked); the plugin gives the key back by itself after
 30 s. Bound by the PipboyKeyHoldGlobal property or by PipboyKeyHoldId; with neither nothing is written, and one line
 says so once. Clearing is done on every end of a hold, also when a load has lost the layer.}
    GlobalVariable holdGlob = PipboyKeyHoldGlobal
    if holdGlob == None && PipboyKeyHoldId > 0
        holdGlob = Game.GetFormFromFile(PipboyKeyHoldId, PipboyOpenRequestPlugin) as GlobalVariable
    endif
    if holdGlob == None
        if on && !pipboyKeyHoldNoRouteLogged
            pipboyKeyHoldNoRouteLogged = true
            Trace("pipboy key hold sent=False reason=no_plugin_route hook=PipboyKeyHoldGlobal first_why=" + why + " later=unlogged")
        endif
        return
    endif
    float holdWas = holdGlob.GetValue()
    if on
        holdGlob.SetValue(1.0)
        pipboyKeyHoldWanted = true
        CancelTimer(17)
        if PipboyKeyHoldRefresh > 0.0
            StartTimer(PipboyKeyHoldRefresh, 16)             ; fix1 integration: the plugin's 30 s safety is re-armed before it ends
        endif
        Trace("pipboy key hold on=true why=" + why + " was=" + holdWas + " plugin_safety_s=30 refresh_s=" + PipboyKeyHoldRefresh)
    else
        pipboyKeyHoldWanted = false                          ; also when the global already reads 0 (the refresh gap)
        CancelTimer(16)
        CancelTimer(17)
        if holdWas >= 0.5
            holdGlob.SetValue(0.0)
            Trace("pipboy key hold on=false why=" + why)
        endif
    endif
EndFunction

Function RefreshPipboyKeyHold(int step)
{fix1 integration. Timer 16 (step 1): a hold of ours still runs, so the key-hold global goes to 0 and timer 17 is set.
 Timer 17 (step 2): the hold still runs, so the global goes back to 1 and timer 16 is set again. Nothing is written
 when no hold runs any more (ended, safety timer, load): every end of a hold clears the flag and both timers, and a
 timer that fires anyway finds no input layer and stops. It never holds the player: it only writes the one global.}
    if !pipboyKeyHoldWanted || sceneHoldLayer == None
        if pipboyKeyHoldWanted
            pipboyKeyHoldWanted = false
            Trace("pipboy key hold refresh stopped step=" + step + " reason=no_hold_running")
        endif
        return
    endif
    GlobalVariable holdGlob = PipboyKeyHoldGlobal
    if holdGlob == None && PipboyKeyHoldId > 0
        holdGlob = Game.GetFormFromFile(PipboyKeyHoldId, PipboyOpenRequestPlugin) as GlobalVariable
    endif
    if holdGlob == None
        pipboyKeyHoldWanted = false
        return
    endif
    if step == 1
        holdGlob.SetValue(0.0)
        StartTimer(PipboyKeyHoldRefreshGap, 17)
        Trace("pipboy key hold refresh step=1 value=0 gap_s=" + PipboyKeyHoldRefreshGap + " why=" + sceneHoldWhy)
    else
        holdGlob.SetValue(1.0)
        if PipboyKeyHoldRefresh > 0.0
            StartTimer(PipboyKeyHoldRefresh, 16)
        endif
        Trace("pipboy key hold refresh step=2 value=1 why=" + sceneHoldWhy)
    endif
EndFunction

Function ApplySceneHoldControls(int kind)
{Order of the eleven switches: move, fight, camera switch, look, sneak, menu, activate, journal, VATS, favourites, run.}
    if sceneHoldLayer == None
        return
    endif
    if kind == 1
        sceneHoldLayer.DisablePlayerControls(true, false, true, false, false, true, false, false, false, false, false)
    elseif kind == 2
        sceneHoldLayer.DisablePlayerControls(true, false, true, false, false, true, false, false, true, false, false)
    elseif kind == 3
        sceneHoldLayer.DisablePlayerControls(true, true, true, false, false, true, true, false, true, true, false)
    else
        sceneHoldLayer.DisablePlayerControls(true, true, true, true, true, true, true, false, true, true, true)
    endif
EndFunction

bool Function EndSceneHold(string why)
{Controls back and the layer gone. True when a hold was released. Safe to call at any time.}
    CancelTimer(11)
    SetPipboyKeyHold(false, why)                             ; fix1: before the early return: a load may have lost the layer
    if sceneHoldLayer == None
        return false
    endif
    float heldFor = Utility.GetCurrentRealTime() - sceneHoldStartedAt
    sceneHoldLayer.EnablePlayerControls()
    sceneHoldLayer.Delete()
    sceneHoldLayer = None
    Trace("scene hold end why=" + why + " was=" + sceneHoldWhy + " held_s=" + heldFor)
    sceneHoldWhy = ""
    return true
EndFunction

Function SceneHoldSafetyRelease()
{Timer 11. The hold goes whatever state its scene is in. A pickup whose Pip-Boy is still open keeps its autosave for the
 close; any other pickup state is finished here.}
    Trace("scene hold safety timer why=" + sceneHoldWhy)
    if pipboyFirstOpenPending && !(pipboyFirstOpenSeen && pipboyMenuOpenNow)
        FinishPipboyPickup("safety_timer")
    endif
    EndSceneHold("safety_timer")
EndFunction

Function RecoverSceneHoldOnLoad()
{A load never keeps a scripted hold: the scene that owned it is not running any more.}
    if pipboyFirstOpenPending
        FinishPipboyPickup("load")
    endif
    arrivalBeatStartedAt = 0.0
    arrivalFirstExit = false
    arrivalFirstExitNoted = false
    CancelTimer(13)                                          ; fix1: nor the beat's own timer
    EndSceneHold("load")
EndFunction

Function OpenLiftAttributeAllocation()
    Form progForm = Game.GetFormFromFile(0x000880, "FO4SFProgression.esm")
    ScriptObject prog = None
    if progForm != None
        prog = progForm.CastAs("FO4SF_ProgressionQuest")
    endif
    if prog != None
        Var[] liftArgs = new Var[1]
        liftArgs[0] = "Lift"
        bool edited = prog.CallFunction("OpenAttributeAllocation", liftArgs) as bool
        if edited
            liftSpecConfirmed = true
        endif
        Trace("elevator attribute_allocation edited=" + edited + " confirmed=" + liftSpecConfirmed)
    else
        ScriptObject specScript = (self as ScriptObject).CastAs("FO4SF_NewGameSpecial")
        if specScript != None
            Actor player = Game.GetPlayer()
            Var[] specArgs = new Var[1]
            specArgs[0] = player
            bool specEdited = specScript.CallFunction("AllocateFromLift", specArgs) as bool
            if specEdited
                liftSpecConfirmed = true
            endif
            Trace("elevator attribute_allocation fallback=FO4SF_NewGameSpecial edited=" + specEdited + " confirmed=" + liftSpecConfirmed)
        else
            liftSpecConfirmed = true
            Trace("elevator attribute_allocation missing FO4SFProgression.esm:0x000880 and FO4SF_NewGameSpecial")
        endif
    endif
    asked = false
    StartTimer(0.1, 1)
EndFunction

Function PrepareArrivalMarkerDuringRide()
{Pre-resolves and enables the dedicated silent arrival discovery marker during the lift ascent so arrival needs no extra setup tick.}
    if h00SkipDiscovery || rideMarkerPrepared || ArrivalDiscoveryId == 0 || ArrivalDiscoveryFix >= 3
        return
    endif
    rideMarkerPrepared = true
    ObjectReference marker = ResolveArrivalDiscoveryMarker()
    if marker != None
        marker.Enable(False)
        Trace("arrival marker prepared during ride ref=" + marker)
    endif
EndFunction

Function PreAttachArrivalMarker(Actor player)
    if h00SkipDiscovery || discoveryMarkerMoved || ArrivalDiscoveryId == 0 || arrivalWorld == None || ArrivalDiscoveryFix >= 3
        return
    endif
    ObjectReference marker = ResolveArrivalDiscoveryMarker()
    if marker == None || !player.Is3DLoaded() || player.IsInInterior() || player.GetWorldSpace() != arrivalWorld
        return
    endif
    float mx = FO4SF_Placement.ToMergedX(FallbackX, MergeOffsetX)
    float my = FO4SF_Placement.ToMergedY(FallbackY, MergeOffsetY)
    float mz = FallbackZ
    float dx = marker.GetPositionX() - mx
    float dy = marker.GetPositionY() - my
    float dz = marker.GetPositionZ() - mz
    bool atMerged = marker.GetWorldSpace() == arrivalWorld && dx * dx + dy * dy <= 25.0 && dz >= -3.0 && dz <= 3.0
    if !atMerged
        discoveryMarkerMoved = true
        FO4SF_Placement.RelocateDiscoveryMarker(marker, player, mx, my, mz, "preattach_discovery", LogName)
        Trace("arrival discovery marker preattached ref=" + marker + " world=" + marker.GetWorldSpace() + " pos=" + marker.GetPositionX() + " " + marker.GetPositionY() + " " + marker.GetPositionZ() + " target=" + mx + " " + my + " " + mz)
    endif
EndFunction

string Function HexDigit(int d)
    if d == 0
        return "0"
    elseif d == 1
        return "1"
    elseif d == 2
        return "2"
    elseif d == 3
        return "3"
    elseif d == 4
        return "4"
    elseif d == 5
        return "5"
    elseif d == 6
        return "6"
    elseif d == 7
        return "7"
    elseif d == 8
        return "8"
    elseif d == 9
        return "9"
    elseif d == 10
        return "A"
    elseif d == 11
        return "B"
    elseif d == 12
        return "C"
    elseif d == 13
        return "D"
    elseif d == 14
        return "E"
    endif
    return "F"
EndFunction

string Function HexFormId(int fid)
    int topBit = 0
    int work = fid
    if work < 0
        topBit = 8
        work = (work + 2147483647) + 1
    endif
    string out = ""
    int pos = 0
    while pos < 7
        int d = work % 16
        out = HexDigit(d) + out
        int nextWork = (work - d) / 16
        work = nextWork
        pos += 1
    endwhile
    int topDigit = (work % 16) + topBit
    return HexDigit(topDigit) + out
EndFunction

int Function PairIndex(string pairId)
    if LiftPairIds != None
        int i = 0
        while i < LiftPairIds.Length
            if LiftPairIds[i] == pairId
                return i
            endif
            i += 1
        endwhile
    endif
    return 0
EndFunction

Function EnsurePairCogStorage(int count)
    if surfaceCogRefs == None
        surfaceCogRefs = new ObjectReference[16]
        surfaceCogActivationReg = new bool[16]
        surfaceCogLogged = new bool[16]
        surfaceCogStates = new string[16]
        int si = 0
        while si < 16
            surfaceCogStates[si] = "A"
            si += 1
        endwhile
    endif
EndFunction

string Function GetPairCogState(string pairId)
    int idx = PairIndex(pairId)
    if surfaceCogStates != None && idx >= 0 && idx < surfaceCogStates.Length && surfaceCogStates[idx] != ""
        return surfaceCogStates[idx]
    endif
    return "A"
EndFunction

Function SetPairCogState(string pairId, string stateStr)
    int idx = PairIndex(pairId)
    int needCount = idx + 1
    if LiftPairIds != None && LiftPairIds.Length > needCount
        needCount = LiftPairIds.Length
    endif
    EnsurePairCogStorage(needCount)
    surfaceCogStates[idx] = stateStr
EndFunction

ObjectReference Function GetPairSurfaceCog(string pairId)
    int idx = PairIndex(pairId)
    if surfaceCogRefs == None || idx < 0 || idx >= surfaceCogRefs.Length
        return None
    endif
    return surfaceCogRefs[idx]
EndFunction

Function SetPairSurfaceCog(string pairId, ObjectReference cog)
    int idx = PairIndex(pairId)
    int needCount = idx + 1
    if LiftPairIds != None && LiftPairIds.Length > needCount
        needCount = LiftPairIds.Length
    endif
    EnsurePairCogStorage(needCount)
    surfaceCogRefs[idx] = cog
EndFunction

bool Function GetPairCogActivationReg(string pairId)
    int idx = PairIndex(pairId)
    if surfaceCogActivationReg == None || idx < 0 || idx >= surfaceCogActivationReg.Length
        return false
    endif
    return surfaceCogActivationReg[idx]
EndFunction

Function SetPairCogActivationReg(string pairId, bool v)
    int idx = PairIndex(pairId)
    int needCount = idx + 1
    if LiftPairIds != None && LiftPairIds.Length > needCount
        needCount = LiftPairIds.Length
    endif
    EnsurePairCogStorage(needCount)
    surfaceCogActivationReg[idx] = v
EndFunction

bool Function GetPairCogLogged(string pairId)
    int idx = PairIndex(pairId)
    if surfaceCogLogged == None || idx < 0 || idx >= surfaceCogLogged.Length
        return false
    endif
    return surfaceCogLogged[idx]
EndFunction

Function SetPairCogLogged(string pairId, bool v)
    int idx = PairIndex(pairId)
    int needCount = idx + 1
    if LiftPairIds != None && LiftPairIds.Length > needCount
        needCount = LiftPairIds.Length
    endif
    EnsurePairCogStorage(needCount)
    surfaceCogLogged[idx] = v
EndFunction

float Function PairSurfaceCogLocalX(string pairId)
    int idx = PairIndex(pairId)
    if SurfaceCogLocalX != None && idx >= 0 && idx < SurfaceCogLocalX.Length
        return SurfaceCogLocalX[idx]
    endif
    return 0.0
EndFunction

float Function PairSurfaceCogLocalY(string pairId)
    int idx = PairIndex(pairId)
    if SurfaceCogLocalY != None && idx >= 0 && idx < SurfaceCogLocalY.Length
        return SurfaceCogLocalY[idx]
    endif
    return 0.0
EndFunction

float Function PairSurfaceCogLocalZ(string pairId)
    int idx = PairIndex(pairId)
    if SurfaceCogLocalZ != None && idx >= 0 && idx < SurfaceCogLocalZ.Length
        return SurfaceCogLocalZ[idx]
    endif
    return 0.0
EndFunction

float Function PairSurfaceCogPadRadius(string pairId)
    int idx = PairIndex(pairId)
    if SurfaceCogPadRadius != None && idx >= 0 && idx < SurfaceCogPadRadius.Length
        return SurfaceCogPadRadius[idx]
    endif
    return PlatformRadius
EndFunction

float Function PairSurfaceLiftSeconds(string pairId)
    int idx = PairIndex(pairId)
    if SurfaceLiftSeconds != None && idx >= 0 && idx < SurfaceLiftSeconds.Length
        return SurfaceLiftSeconds[idx]
    endif
    return 0.0
EndFunction

float Function PairSurfaceLiftFadeAt(string pairId)
    int idx = PairIndex(pairId)
    if SurfaceLiftFadeAt != None && idx >= 0 && idx < SurfaceLiftFadeAt.Length
        return SurfaceLiftFadeAt[idx]
    endif
    return 0.0
EndFunction

float Function PairSurfaceLiftDoneMargin(string pairId)
    int idx = PairIndex(pairId)
    if SurfaceLiftDoneMargin != None && idx >= 0 && idx < SurfaceLiftDoneMargin.Length
        return SurfaceLiftDoneMargin[idx]
    endif
    return 0.25
EndFunction

string Function PairSurfacePlayEvent(string pairId)
    int idx = PairIndex(pairId)
    if SurfaceLiftPlayEvents != None && idx >= 0 && idx < SurfaceLiftPlayEvents.Length
        return SurfaceLiftPlayEvents[idx]
    endif
    return LiftPlayEvent
EndFunction

string Function PairSurfaceResetEvent(string pairId)
    int idx = PairIndex(pairId)
    if SurfaceLiftResetEvents != None && idx >= 0 && idx < SurfaceLiftResetEvents.Length
        return SurfaceLiftResetEvents[idx]
    endif
    return LiftResetEvent
EndFunction

float Function PairSurfaceAscendRise(string pairId)
    int idx = PairIndex(pairId)
    if SurfaceLiftAscendRise != None && idx >= 0 && idx < SurfaceLiftAscendRise.Length
        return SurfaceLiftAscendRise[idx]
    endif
    return 0.0
EndFunction

float Function PairSurfaceAscendSeconds(string pairId)
    int idx = PairIndex(pairId)
    if SurfaceLiftAscendSeconds != None && idx >= 0 && idx < SurfaceLiftAscendSeconds.Length
        return SurfaceLiftAscendSeconds[idx]
    endif
    return 0.0
EndFunction

string Function PairSurfaceAscendClip(string pairId)
    int idx = PairIndex(pairId)
    if SurfaceLiftAscendClips != None && idx >= 0 && idx < SurfaceLiftAscendClips.Length
        return SurfaceLiftAscendClips[idx]
    endif
    return ""
EndFunction

int Function PairCoreStaticCogBaseId(string pairId)
    int idx = PairIndex(pairId)
    if SurfaceCoreStaticBaseIds != None && idx >= 0 && idx < SurfaceCoreStaticBaseIds.Length
        return SurfaceCoreStaticBaseIds[idx]
    endif
    return 0
EndFunction

Function SuppressMapMarkersDarkHold()
    if MapMarkerQuestIds == None || MapMarkerQuestIds.Length == 0
        return
    endif
    int i = 0
    while i < MapMarkerQuestIds.Length
        Form mmForm = Game.GetFormFromFile(MapMarkerQuestIds[i], "FO4SFMapMarkers.esm")
        if mmForm != None
            ScriptObject mm = mmForm.CastAs("FO4SF_MapMarkers")
            if mm != None
                mm.CallFunction("SuppressArrivalDarkHold", new Var[0])
            endif
        endif
        i += 1
    endwhile
EndFunction

Function EmitLiftPairArrived(string pairId, string dir, float z)
    Var[] evArgs = new Var[3]
    evArgs[0] = pairId
    evArgs[1] = dir
    evArgs[2] = z
    SendCustomEvent("LiftPairArrived", evArgs)
    Trace("lift_pair event name=LiftPairArrived pair=" + pairId + " dir=" + dir + " z=" + z)
EndFunction

bool Function SendSurfaceCogToTop(ObjectReference cog, int tryNum, string by)
{Candidate 2i Repair 3 (FL-01, FL-04): put a lowered surface cog back at its top using PlayAnimation("StateA_Idle"),
 the event measured in probes 1-2 (2 Dec 2026). Takes the caller's EnsureSurfaceLiftCog result; sets state A only when
 PlayAnimation returns true; never calls Reset() and never sends Play02. PlayAnimation returning true means the event
 was accepted, not that the cog moved.}
    string pairId = ActiveLiftPairId
    string beforeState = GetPairCogState(pairId)
    if cog == None
        Trace("lift_pair surface_cog top not_sent by=" + by + " state=" + beforeState + " reason=no_cog")
        return false
    endif
    if !cog.Is3DLoaded()
        Trace("lift_pair surface_cog top not_sent by=" + by + " state=" + beforeState + " reason=not_loaded")
        return false
    endif
    bool ok = cog.PlayAnimation("StateA_Idle")
    if ok
        SetPairCogState(pairId, "A")
    endif
    Trace("lift_pair surface_cog top try=" + tryNum + " by=" + by + " state=" + beforeState + " event=StateA_Idle ok=" + ok)
    return ok
EndFunction

Function ResetSurfaceLiftCog(bool onlyIfLowered = true)
{Candidate 2i Repair 3: sends nothing on either rise-switch setting and leaves the cog state untouched.
 Failure paths run in view after fade-in and a raw set-position; a cog left in state B is put back by the next
 state-B arrival (PollSurfaceCogWait3D) or the next refused ride down (StartPairedLiftRide). onlyIfLowered stays
 in the signature unused so no caller changes.}
    string curSt = GetPairCogState(ActiveLiftPairId)
    if curSt != "A"
        Trace("lift_pair surface_cog top not_sent by=failure state=" + curSt + " reason=failure_path")
    endif
EndFunction

bool Function SurfaceCogRiseShown()
{D-LIFT-20, D-LIFT-06, D-LIFT-19: true in Phase 2 now that the persistent hilltop CollisionMarker floor box holds the
 standing player at ArrivalZ while StateB_Play rises underneath on the first exit (retiring S-37 and S-03). Later rides
 up use StateA_Idle behind black and disable the floor box before fading in.}
    return true
EndFunction

bool Function ShouldPlayFirstExitSurfaceRise()
{First exit only (D-LIFT-19, D-LIFT-20): true when SurfaceCogRiseShown is on, firstExitSurfaceRiseDone is false, not a later ascent, and cog is in state A.}
    return SurfaceCogRiseShown() && !firstExitSurfaceRiseDone && !laterSurfaceAscent && GetPairCogState(ActiveLiftPairId) == "A"
EndFunction

Function SkipSurfaceCogRiseSwitchedOff(Actor player)
{Kill-switch path when SurfaceCogRiseShown is false: ensures floor box is disabled and places an off-pad player on the pad.}
    string pairId = ActiveLiftPairId
    surfaceCogRising = false
    surfaceCogCarryArmed = false
    DisableHilltopFloorBox("stand_in_off")
    Trace("surface_cog rise skipped reason=stand_in_off")
    EnsureSurfaceLiftCog(player)
    if player == None || player.IsDead()
        return
    endif
    PutPlayerOnArrivalPad(player, "stand_in_off")
    arrivedAt = Utility.GetCurrentRealTime()
    surfaceCogSettle5Logged = false
    surfaceCogSettle15Logged = false
    surfaceCogSettle30Logged = false
    if liftPairUpArriveEventPending
        Trace("lift_pair ride arrived dir=up z=" + player.GetPositionZ() + " cell=" + player.GetParentCell() + " world=" + player.GetWorldSpace())
        EmitLiftPairArrived(pairId, "up", player.GetPositionZ())
    endif
EndFunction

Function SkipSurfaceCogRiseLaterAscent(Actor player)
{D-LIFT-19 / V-52: later rides up already raised the cog behind black with StateA_Idle and disabled the floor box after 0.5 s hold.}
    string pairId = ActiveLiftPairId
    firstExitSurfaceRiseDone = true
    surfaceCogRising = false
    surfaceCogCarryArmed = false
    DisableHilltopFloorBox("later_ascent")
    Trace("surface_cog rise skipped reason=later_ascent")
    EnsureSurfaceLiftCog(player)
    if player == None || player.IsDead()
        return
    endif
    PutPlayerOnArrivalPad(player, "later_ascent")
    arrivedAt = Utility.GetCurrentRealTime()
    surfaceCogSettle5Logged = false
    surfaceCogSettle15Logged = false
    surfaceCogSettle30Logged = false
    if liftPairUpArriveEventPending
        Trace("lift_pair ride arrived dir=up z=" + player.GetPositionZ() + " cell=" + player.GetParentCell() + " world=" + player.GetWorldSpace())
        EmitLiftPairArrived(pairId, "up", player.GetPositionZ())
    endif
EndFunction

Function PlaySurfaceCogRise(Actor player)
    if !SurfaceCogRiseShown()
        SkipSurfaceCogRiseSwitchedOff(player)
        return
    endif
    if !ShouldPlayFirstExitSurfaceRise()
        SkipSurfaceCogRiseLaterAscent(player)
        return
    endif
    string pairId = ActiveLiftPairId
    surfaceCogCarryArmed = false
    ObjectReference cog = EnsureSurfaceLiftCog(player)
    if cog == None || !cog.Is3DLoaded()
        surfaceCogRising = false
        firstExitSurfaceRiseDone = true
        Trace("surface_cog rise skipped reason=not_loaded")
        PutPlayerOnArrivalPad(player, "not_loaded")
        DisableHilltopFloorBox("rise_not_loaded")
        return
    endif
    bool boxReady = EnsureHilltopFloorBoxAtPad(player, "first_rise_play")
    PutPlayerOnArrivalPad(player, "first_rise_start")
    string st = GetPairCogState(pairId)
    float pz = 0.0
    if player != None
        pz = player.GetPositionZ()
    endif
    Trace("lift_pair surface_cog state=" + st + " player_z=" + pz)
    string rstEv = PairSurfaceResetEvent(pairId)
    string rawClip = PairSurfaceAscendClip(pairId)
    string clipEv = rstEv
    if st == "A" && rawClip != ""
        clipEv = rawClip
    endif
    surfaceCogDone = false
    surfaceCogCarryLogged = false
    surfaceCogRiseStartedAt = Utility.GetCurrentRealTime()
    surfaceCogRising = true
    RegisterForAnimationEvent(cog, "Done")
    bool played = false
    if rawClip != ""
        clipEv = rawClip
        played = cog.PlayAnimation(clipEv)
        Trace("lift_pair surface_cog play state=A event=" + clipEv + " ok=" + played)
    endif
    if !played && rstEv != "" && rstEv != clipEv
        clipEv = rstEv
        played = cog.PlayAnimation(clipEv)
        Trace("lift_pair surface_cog play state=A event=" + clipEv + " ok=" + played)
    endif
    if played
        if player != None
            surfaceCogCarryArmed = true
            surfaceCogCarryTopZ = player.GetPositionZ()
            pz = surfaceCogCarryTopZ
        endif
        Trace("surface_cog rise started mode=floor_box event=" + clipEv + " box_ready=" + boxReady + " player_z=" + pz)
        return
    endif
    UnregisterForAnimationEvent(cog, "Done")
    surfaceCogRising = false
    firstExitSurfaceRiseDone = true
    SetPairCogState(pairId, "A")
    PutPlayerOnArrivalPad(player, "rise_refused")
    DisableHilltopFloorBox("rise_refused")
    arrivedAt = Utility.GetCurrentRealTime()
    surfaceCogSettle5Logged = false
    surfaceCogSettle15Logged = false
    surfaceCogSettle30Logged = false
    Trace("surface_cog rise skipped reason=refused")
    if liftPairUpArriveEventPending && player != None
        liftPairUpArriveEventPending = false
        Trace("lift_pair ride arrived dir=up z=" + player.GetPositionZ() + " cell=" + player.GetParentCell() + " world=" + player.GetWorldSpace())
        EmitLiftPairArrived(pairId, "up", player.GetPositionZ())
    endif
    Trace("lift_pair surface_cog rise_fallback event=" + clipEv)
EndFunction

Function FinishSurfaceCogRise(Actor player)
    string pairId = ActiveLiftPairId
    ObjectReference cog = GetPairSurfaceCog(pairId)
    if cog != None
        UnregisterForAnimationEvent(cog, "Done")
    endif
    surfaceCogRising = false
    surfaceCogDone = false
    surfaceCogCarryLogged = false
    surfaceCogCarryArmed = false
    firstExitSurfaceRiseDone = true
    laterSurfaceAscent = false
    SetPairCogState(pairId, "A")
    arrivedAt = Utility.GetCurrentRealTime()
    surfaceCogSettle5Logged = false
    surfaceCogSettle15Logged = false
    surfaceCogSettle30Logged = false
    if landedDuringRise
        ; fix1: the landing already ran (the beat ended first) and the player has the controls: he is not put back on
        ; the pad, wherever he has walked. The floor box goes now that the platform is level.
        landedDuringRise = false
        Trace("surface_cog rise end after_landing=true player=not_moved")
    else
        PutPlayerOnArrivalPad(player, "rise_end")
    endif
    DisableHilltopFloorBox("first_rise_end")
    float pz = ArrivalZ
    if player != None
        pz = player.GetPositionZ()
    endif
    Trace("lift_pair surface_cog state=A player_z=" + pz)
    if liftPairUpArriveEventPending && player != None
        liftPairUpArriveEventPending = false
        Trace("lift_pair ride arrived dir=up z=" + pz + " cell=" + player.GetParentCell() + " world=" + player.GetWorldSpace())
        EmitLiftPairArrived(pairId, "up", pz)
    endif
EndFunction

bool Function SurfaceCogRiseDroppedPlayer(Actor player, float riseElapsed)
{Candidate 2i fix 2 (D-LIFT-17, D-LIFT-06): the rise never drops the player. A carried player only goes up; a player
 more than FallDrop below the highest point seen since the carry began is not on the cog (s4-run26/27: placed at
 ArrivalZ - rise + 0.3, z 97.6 / 91.9 at t=2, z 71.2 when the rise ended and the arrival was declared). Then the rise
 is skipped: the cog is reset (as the refused rise does) and the player is put on the pad. Returns true when it ended
 the rise. Fallout 4 does not trust the moving platform alone either: vaultExitCommonWealthSCRIPT.psc:12,78-80 keeps a
 collision platform enabled under the rider until the ride is over.}
    if player == None || !surfaceCogCarryArmed
        return false
    endif
    float cz = player.GetPositionZ()
    if cz > surfaceCogCarryTopZ
        surfaceCogCarryTopZ = cz
    endif
    if cz >= surfaceCogCarryTopZ - FallDrop
        return false
    endif
    surfaceCogCarryArmed = false
    Trace("surface_cog rise skipped reason=not_carried z=" + cz + " top_z=" + surfaceCogCarryTopZ + " t=" + riseElapsed)
    ObjectReference cog = GetPairSurfaceCog(ActiveLiftPairId)
    if cog != None && cog.Is3DLoaded()
        cog.Reset()
    endif
    PutPlayerOnArrivalPad(player, "not_carried")
    FinishSurfaceCogRise(player)
    return true
EndFunction

Function PutPlayerOnArrivalPad(Actor player, string why)
{Candidate 2i fix 2: the ride up ends, or its rise is skipped, with the player standing on the arrival pad. A player
 off the pad (outside its radius, or 3 m or more above or below ArrivalZ) is put there through the shared placement
 (FO4SF_Placement, as FinishSurface does); a player already on it is not moved. Repair 2: nor is a dead one (s4-run41).}
    if player == None || player.IsDead()
        return
    endif
    if Near(player, ArrivalX + MergeOffsetX, ArrivalY + MergeOffsetY, ArrivalZ, PairSurfaceCogPadRadius(ActiveLiftPairId))
        return
    endif
    float fromZ = player.GetPositionZ()
    FO4SF_Placement.SetPlayerMergedPosition(player, ArrivalX, ArrivalY, ArrivalZ, ArrivalHeading, MergeOffsetX, MergeOffsetY, "cog_pad", LogName)
    Trace("surface_cog pad placed why=" + why + " from_z=" + fromZ + " z=" + player.GetPositionZ())
EndFunction

ObjectReference Function EnsureSurfaceLiftCog(Actor player)
    string pairId = ActiveLiftPairId
    if player == None || !player.Is3DLoaded() || player.IsInInterior()
        return None
    endif
    WorldSpace hostWorld = ResolveHostWorld()
    if hostWorld == None || player.GetWorldSpace() != hostWorld
        return None
    endif
    float baseSurfX = ArrivalX + MergeOffsetX
    float baseSurfY = ArrivalY + MergeOffsetY
    float dxPlayer = player.GetPositionX() - baseSurfX
    float dyPlayer = player.GetPositionY() - baseSurfY
    ObjectReference cog = GetPairSurfaceCog(pairId)
    if dxPlayer * dxPlayer + dyPlayer * dyPlayer > 14400.0
        return cog
    endif
    int baseId = PairCoreStaticCogBaseId(pairId)
    if baseId <= 0
        return None
    endif
    float cx = PairSurfaceCogLocalX(pairId) + MergeOffsetX
    float cy = PairSurfaceCogLocalY(pairId) + MergeOffsetY
    float cz = PairSurfaceCogLocalZ(pairId)
    if cog == None || !cog.Is3DLoaded()
        Form cogBase = Game.GetFormFromFile(baseId, CorePlugin)
        if cogBase == None
            return None
        endif
        ObjectReference resolvedCog = Game.FindClosestReferenceOfType(cogBase, cx, cy, cz, 2.0)
        if resolvedCog != None
            if cog != None && cog != resolvedCog && GetPairCogActivationReg(pairId)
                UnregisterForRemoteEvent(cog, "OnActivate")
                SetPairCogActivationReg(pairId, false)
            endif
            SetPairSurfaceCog(pairId, resolvedCog)
            cog = resolvedCog
        endif
    endif
    if cog != None && !GetPairCogActivationReg(pairId)
        RegisterForRemoteEvent(cog, "OnActivate")
        SetPairCogActivationReg(pairId, true)
    endif
    if cog != None && !GetPairCogLogged(pairId)
        SetPairCogLogged(pairId, true)
        float rx = cog.GetPositionX()
        float ry = cog.GetPositionY()
        float rz = cog.GetPositionZ()
        float rrot = cog.GetAngleZ()
        string hexRef = "0x" + HexFormId(cog.GetFormID())
        string hexBase = CorePlugin + ":0x" + HexFormId(baseId)
        Trace("lift_pair surface_cog ready pair=" + pairId + " ref=" + hexRef + " base=" + hexBase + " pos=" + rx + " " + ry + " " + rz + " rotz=" + rrot)
    endif
    return cog
EndFunction

Function FailPairedLift(string reason)
    bool wasDesc = liftPairDescending
    ResetArrivalDiscoveryHop("fail_paired")
    ResetArrivalBeat("fail_paired")
    if liftPairActiveRef != None
        UnregisterForAnimationEvent(liftPairActiveRef, "Done")
    endif
    ObjectReference failCog = GetPairSurfaceCog(ActiveLiftPairId)
    if failCog != None && failCog != liftPairActiveRef
        UnregisterForAnimationEvent(failCog, "Done")
    endif
    bool countVaultFailure = !wasDesc && GetStage() < 40
    if countVaultFailure
        exitFailures += 1
    endif
    liftPairActive = false
    liftPairDone = false
    liftPairTransferred = false
    liftPairTransferPending = false
    liftPairTransferRetries = 0
    liftPairTransferRetryAt = 0.0
    interiorLiftDescending = false
    interiorLiftDescendDone = false
    interiorLiftControlReleased = false
    interiorBusyLogged = false
    surfaceCogRisePending = false
    surfaceCogRising = false
    surfaceCogDone = false
    surfaceCogCarryLogged = false
    surfaceCogWaiting3D = false
    surfaceCogPollBusy = false
    surfaceCogTopTries = 0
    surfaceCogTopFirstAt = 0.0
    surfaceCogTopLastAt = 0.0
    surfaceCogTopAccepted = false
    surfaceCogTopAcceptedAt = 0.0
    liftPairUpArriveEventPending = false
    landingAwaitingFadeIn = false
    ascentGapStartedAt = 0.0
    CancelTimer(5)
    UnregisterStartLoadingHook()
    SetLoadingBlackCover(false, "fail_paired")
    liftPairFadeStarted = false
    liftPairActiveRef = None
    liftPairStartCell = None
    liftPairStartWorld = None
    asked = false
    returnAsked = false
    returnVaultAsked = false
    Actor player = Game.GetPlayer()
    if player != None
        if !wasDesc
            DisableHilltopFloorBox("fail_paired_up")
            ArriveOnInteriorLift(player, "fail_" + reason)
        else
            Game.FadeOutGame(False, True, 0.0, 0.5, False)
            if player.IsInInterior()
                ObjectReference fbAnchor = ExitTargetRef()
                if fbAnchor != None
                    fbAnchor.Enable(False)
                    player.MoveTo(fbAnchor, 0.0, 0.0, 0.0, True, False)
                endif
            endif
            if !player.IsInInterior()
                player.SetPosition(ArrivalX + MergeOffsetX, ArrivalY + MergeOffsetY, ArrivalZ)
                player.SetAngle(0.0, 0.0, ArrivalHeading)
            endif
            DisableHilltopFloorBox("fail_paired_down")
            ResetSurfaceLiftCog()
        endif
    else
        Game.FadeOutGame(False, True, 0.0, 0.5, False)
    endif
    Trace("lift_pair fail reason=" + reason)
    if countVaultFailure
        Trace("exit retry n=" + exitFailures + " reason=" + reason + " stage=" + GetStage())
    endif
EndFunction

bool Function StartPairedLiftRide(Actor player, bool descending)
    lastLiftRefusalReason = ""
    string dir = "up"
    if descending
        dir = "down"
    endif
    if player == None
        lastLiftRefusalReason = "no_player"
        Trace("lift_pair refused reason=no_player dir=" + dir)
        return false
    endif
    if interiorLiftDescending
        Trace("lift_pair interior busy until_done")
        lastLiftRefusalReason = "interior_busy"
        Trace("lift_pair refused reason=interior_busy dir=" + dir)
        return false
    endif
    if liftPairActive || liftPairTransferred || liftPairTransferPending || surfaceCogWaiting3D || surfaceCogRising || landingAwaitingFadeIn
        lastLiftRefusalReason = "already_active"
        Trace("lift_pair refused reason=already_active dir=" + dir)
        return false
    endif
    if TestModeGlobal == None || TestModeGlobal.GetValue() == 0.0
        int remPool = UnspentSpecialPool(player)
        if remPool > 0
            lastLiftRefusalReason = "special_points_remaining"
            Trace("lift_pair refused reason=special_points_remaining dir=" + dir + " pool=" + remPool)
            return false
        endif
    endif
    string pairId = ActiveLiftPairId
    ObjectReference lift = None
    string playEv = LiftPlayEvent
    if !descending
        ReadH00SuspectsOnce()
        lift = Game.GetFormFromFile(LiftId, VaultPlugin) as ObjectReference
        Form base = Game.GetFormFromFile(LiftBaseId, VaultPlugin)
        if !player.Is3DLoaded() || !player.IsInInterior() || !StandsInVault(player)
            lastLiftRefusalReason = "not_in_vault"
            Trace("lift_pair refused reason=not_in_vault dir=up loaded=" + player.Is3DLoaded() + " interior=" + player.IsInInterior())
            return false
        endif
        if lift == None || base == None || !lift.Is3DLoaded() || lift.GetParentCell() != player.GetParentCell() || lift.GetBaseObject() != base
            lastLiftRefusalReason = "lift_unavailable"
            Trace("lift_pair refused reason=lift_unavailable dir=up ref=" + lift)
            return false
        endif
        if !Near(player, PlatformX, PlatformY, PlatformZ, PlatformRadius)
            lastLiftRefusalReason = "off_platform"
            Trace("lift_pair refused reason=off_platform dir=up radius=" + PlatformRadius)
            return false
        endif
        EnableHilltopFloorBoxIfPlaced("ascend_start")
    else
        lift = EnsureSurfaceLiftCog(player)
        playEv = PairSurfacePlayEvent(pairId)
        float cogPadR = PairSurfaceCogPadRadius(pairId)
        if !player.Is3DLoaded() || player.IsInInterior() || lift == None || !lift.Is3DLoaded()
            lastLiftRefusalReason = "cog_unavailable"
            Trace("lift_pair refused reason=cog_unavailable dir=down ref=" + lift)
            return false
        endif
        if !Near(player, ArrivalX + MergeOffsetX, ArrivalY + MergeOffsetY, ArrivalZ, cogPadR)
            lastLiftRefusalReason = "off_cog_pad"
            Trace("lift_pair refused reason=off_cog_pad dir=down radius=" + cogPadR)
            return false
        endif
        firstExitSurfaceRiseDone = true
        DisableHilltopFloorBox("before_ride_down")
    endif
    liftPairActiveRef = lift
    liftPairStartCell = player.GetParentCell()
    liftPairStartWorld = player.GetWorldSpace()
    liftPairStartX = player.GetPositionX()
    liftPairStartY = player.GetPositionY()
    liftPairStartZ = player.GetPositionZ()
    liftPairDescending = descending
    liftPairDone = false
    liftPairTransferred = false
    liftPairTransferPending = false
    liftPairFadeStarted = false
    liftPairTransferRetries = 0
    liftPairTransferRetryAt = 0.0
    ascentGapStartedAt = 0.0
    RegisterForAnimationEvent(lift, "Done")
    if !descending && (!player.Is3DLoaded() || !player.IsInInterior() || player.GetParentCell() != liftPairStartCell || !Near(player, PlatformX, PlatformY, PlatformZ, PlatformRadius))
        FailPairedLift("lift_rider_left_before_play")
        lastLiftRefusalReason = "rider_left_before_play"
        Trace("lift_pair refused reason=rider_left_before_play dir=up")
        return false
    elseif descending && (!player.Is3DLoaded() || player.IsInInterior() || player.GetWorldSpace() != liftPairStartWorld || !Near(player, ArrivalX + MergeOffsetX, ArrivalY + MergeOffsetY, ArrivalZ, PairSurfaceCogPadRadius(pairId)))
        FailPairedLift("rider_left_before_play")
        lastLiftRefusalReason = "rider_left_before_play"
        Trace("lift_pair refused reason=rider_left_before_play dir=down")
        return false
    endif
    liftPairStartedAt = Utility.GetCurrentRealTime()
    liftPairActive = true
    if descending
        Trace("lift_pair surface_cog state=" + GetPairCogState(pairId) + " player_z=" + liftPairStartZ)
    endif
    bool accepted = lift.PlayAnimation(playEv)
    if descending
        Trace("lift_pair surface_cog play state=" + GetPairCogState(pairId) + " event=" + playEv + " ok=" + accepted)
    else
        Trace("lift_pair interior play state=" + interiorLiftState + " event=" + playEv + " ok=" + accepted)
    endif
    if !accepted && lift.Is3DLoaded()
        float retryTopAt = 0.0
        if !descending
            ResetVaultExitLift("retry_play")
            Utility.Wait(0.25)
            player.SetPosition(PlatformX, PlatformY, PlatformZ + 0.2)
        else
            SetPairCogState(pairId, "B")
            SendSurfaceCogToTop(lift, 1, "ride_refused")
            retryTopAt = Utility.GetCurrentRealTime()
            ; Declared fixed wait (FL-05): no gap under 0.84 s measured, cog top in place by 0.6 s (facts 4, 7).
            Utility.Wait(1.0)
            DisableHilltopFloorBox("before_ride_down_retry")
            player.SetPosition(ArrivalX + MergeOffsetX, ArrivalY + MergeOffsetY, ArrivalZ)
        endif
        liftPairStartX = player.GetPositionX()
        liftPairStartY = player.GetPositionY()
        liftPairStartZ = player.GetPositionZ()
        liftPairStartedAt = Utility.GetCurrentRealTime()
        accepted = lift.PlayAnimation(playEv)
        if descending
            float retryGap = liftPairStartedAt - retryTopAt
            Trace("lift_pair surface_cog play state=" + GetPairCogState(pairId) + " event=" + playEv + " ok=" + accepted + " gap=" + retryGap)
            if !accepted
                SetPairCogState(pairId, "B")
            endif
        else
            Trace("lift_pair interior play state=A event=" + playEv + " ok=" + accepted)
        endif
    endif
    Trace("lift_pair ride start dir=" + dir + " accepted=" + accepted + " ref=" + lift + " from_z=" + liftPairStartZ + " stage=" + GetStage())
    if !accepted
        FailPairedLift("play_refused")
        lastLiftRefusalReason = "play_refused"
        Trace("lift_pair refused reason=play_refused dir=" + dir)
        return false
    endif
    StartTimer(0.15, 1)
    if !descending
        BeginLiftHold(player)                                ; pip-exit lane: held from the ride's start to the landing
        SetInteriorLiftState("B", "ride_up")
        QueueSharedMapSetup("ride_start")
        PrepareArrivalMarkerDuringRide()
    else
        SetPairCogState(pairId, "B")
        Trace("lift_pair surface_cog state=B player_z=" + liftPairStartZ)
    endif
    return true
EndFunction

Function CheckPairedLiftRide(Actor player)
    if player == None
        return
    endif
    string pairId = ActiveLiftPairId
    string dir = "up"
    if liftPairDescending
        dir = "down"
    endif
    if liftPairTransferPending || surfaceMovedAt > 0.0 || interiorLiftDescending
        if !liftPairDescending && !interiorLiftDescending
            FinishSurface(player)
        else
            if interiorLiftDescending
                float descElapsed = Utility.GetCurrentRealTime() - interiorLiftDescendAt
                float motionDur = LiftResetMotionSeconds
                if motionDur <= 0.0
                    motionDur = 9.9
                endif
                float descLimit = LiftResetSeconds + 2.0
                if descLimit < 5.0
                    descLimit = 26.0
                endif
                if !interiorLiftControlReleased && (interiorLiftDescendDone || descElapsed >= motionDur)
                    interiorLiftControlReleased = true
                    liftPairFadeStarted = false
                    Game.FadeOutGame(False, True, 0.0, 0.5, False)
                    liftPairTransferPending = false
                    liftPairTransferred = false
                    liftPairTransferRetries = 0
                    liftPairTransferRetryAt = 0.0
                    returnVaultAsked = true
                    returnAsked = false
                    Trace("lift_pair ride arrived dir=down z=" + player.GetPositionZ() + " cell=" + player.GetParentCell() + " world=" + player.GetWorldSpace())
                    EmitLiftPairArrived(pairId, "down", player.GetPositionZ())
                endif
                if !interiorLiftDescendDone && descElapsed < descLimit
                    if interiorLiftControlReleased && Near(player, PlatformX, PlatformY, PlatformZ, PlatformRadius)
                        if !interiorBusyLogged
                            interiorBusyLogged = true
                            Trace("lift_pair interior busy until_done")
                        endif
                    else
                        interiorBusyLogged = false
                    endif
                    return
                endif
                if liftPairActiveRef != None
                    UnregisterForAnimationEvent(liftPairActiveRef, "Done")
                endif
                interiorLiftDescending = false
                interiorLiftDescendDone = false
                interiorLiftControlReleased = false
                interiorBusyLogged = false
                SetInteriorLiftState("A", "descend_done")
                liftPairTransferPending = false
                liftPairTransferred = false
                liftPairFadeStarted = false
                liftPairActiveRef = None
                liftPairTransferRetries = 0
                liftPairTransferRetryAt = 0.0
                returnVaultAsked = true
                returnAsked = false
                return
            endif
            float waitElapsed = Utility.GetCurrentRealTime() - liftPairStartedAt
            if player.Is3DLoaded() && player.IsInInterior() && StandsInVault(player)
                ArriveOnInteriorLift(player, "descend", true)
                if interiorLiftDescending
                    return
                endif
                liftPairTransferPending = false
                liftPairTransferred = false
                liftPairActiveRef = None
                liftPairTransferRetries = 0
                liftPairTransferRetryAt = 0.0
                returnVaultAsked = true
                returnAsked = false
                Trace("lift_pair ride arrived dir=down z=" + player.GetPositionZ() + " cell=" + player.GetParentCell() + " world=" + player.GetWorldSpace())
                EmitLiftPairArrived(pairId, "down", player.GetPositionZ())
            elseif waitElapsed >= PairSurfaceLiftSeconds(pairId) + 15.0 && (liftPairTransferRetryAt <= 0.0 || Utility.GetCurrentRealTime() - liftPairTransferRetryAt >= 5.0)
                if liftPairTransferRetries < 3
                    liftPairTransferRetries += 1
                    liftPairTransferRetryAt = Utility.GetCurrentRealTime()
                    float retryZ = PlatformZ + 0.2
                    if interiorLiftState == "B" && LiftRise > 0.0
                        retryZ = PlatformZ + LiftRise + 0.2
                    endif
                    ObjectReference vRetry = Game.GetFormFromFile(VaultAnchorId, VaultPlugin) as ObjectReference
                    if vRetry != None
                        player.MoveTo(vRetry, PlatformX - AnchorX, PlatformY - AnchorY, retryZ - AnchorZ, False, False)
                    endif
                    Trace("lift_pair transfer retry n=" + liftPairTransferRetries)
                else
                    FailPairedLift("down_transfer_timeout")
                endif
            endif
        endif
        return
    endif
    if !liftPairActive
        if surfaceCogWaiting3D
            PollSurfaceCogWait3D(player)
            return
        endif
        if SinglePassLandingFade && landingAwaitingFadeIn && !surfaceFadeInDone
            return
        endif
        if surfaceCogRising
            float scWait = Utility.GetCurrentRealTime() - surfaceCogRiseStartedAt
            if !surfaceCogCarryLogged && scWait >= 2.0
                surfaceCogCarryLogged = true
                Trace("lift_pair rise carry t=2.0 z=" + player.GetPositionZ())
            endif
            if !surfaceCogDone && SurfaceCogRiseDroppedPlayer(player, scWait)
                return
            endif
            if surfaceCogDone || scWait >= PairSurfaceAscendSeconds(pairId) + 0.3333
                FinishSurfaceCogRise(player)
            endif
        endif
        return
    endif
    float elapsed = Utility.GetCurrentRealTime() - liftPairStartedAt
    float dur = LiftSeconds
    float fadeAt = LiftSeconds - LiftFadeLead
    if liftPairDescending
        dur = PairSurfaceLiftSeconds(pairId)
        fadeAt = PairSurfaceLiftFadeAt(pairId)
    endif
    if elapsed > dur + 30.0
        FailPairedLift("timeout")
        return
    endif
    if !player.Is3DLoaded() || liftPairActiveRef == None || !liftPairActiveRef.Is3DLoaded()
        return
    endif
    if !liftPairDescending && (!player.IsInInterior() || player.GetParentCell() != liftPairStartCell || liftPairActiveRef.GetParentCell() != liftPairStartCell)
        FailPairedLift("cell_changed")
        return
    endif
    if liftPairDescending && (player.IsInInterior() || player.GetWorldSpace() != liftPairStartWorld)
        FailPairedLift("world_changed")
        return
    endif
    if !liftPairFadeStarted && elapsed >= fadeAt
        liftPairFadeStarted = true
        if !liftPairDescending && ascentGapStartedAt <= 0.0
            ascentGapStartedAt = Utility.GetCurrentRealTime()
        endif
        Game.FadeOutGame(True, True, 0.0, 1.0, True)
        Trace("lift_pair fade_out dir=" + dir + " elapsed=" + elapsed + " fade_at=" + fadeAt)
    endif
    bool readyToTransfer = false
    if !liftPairDescending
        float upDx = player.GetPositionX() - liftPairStartX
        float upDy = player.GetPositionY() - liftPairStartY
        float upDz = player.GetPositionZ() - (liftPairStartZ + LiftRise)
        readyToTransfer = liftPairDone && upDx * upDx + upDy * upDy <= PlatformRadius * PlatformRadius && upDz > -0.75 && upDz < 0.75
    else
        float descFadeAt = PairSurfaceLiftFadeAt(pairId)
        readyToTransfer = (liftPairDone || elapsed >= descFadeAt + 1.5) && (player.GetPositionZ() <= liftPairStartZ - 3.0 || elapsed >= descFadeAt + 2.0)
    endif
    if !readyToTransfer
        return
    endif
    liftPairTransferred = true
    liftPairActive = false
    liftPairTransferPending = true
    if liftPairActiveRef != None
        UnregisterForAnimationEvent(liftPairActiveRef, "Done")
    endif
    if !liftPairDescending
        float dxTop = player.GetPositionX() - liftPairStartX
        float dyTop = player.GetPositionY() - liftPairStartY
        float dzTop = player.GetPositionZ() - (liftPairStartZ + LiftRise)
        if !player.Is3DLoaded() || !player.IsInInterior() || player.GetParentCell() != liftPairStartCell || dxTop * dxTop + dyTop * dyTop > PlatformRadius * PlatformRadius || dzTop <= -0.75 || dzTop >= 0.75
            FailPairedLift("lift_rider_left_before_arrival")
            return
        endif
    endif
    float transferZ = player.GetPositionZ()
    Trace("lift_pair transfer dir=" + dir + " z=" + transferZ + " drop=" + (liftPairStartZ - transferZ) + " elapsed=" + elapsed)
    if !liftPairDescending
        Surface(player)
    else
        float downPlatZ = PlatformZ + 0.2
        if interiorLiftState == "B" && LiftRise > 0.0
            downPlatZ = PlatformZ + LiftRise + 0.2
        endif
        ObjectReference vAnchor = Game.GetFormFromFile(VaultAnchorId, VaultPlugin) as ObjectReference
        if vAnchor != None
            player.MoveTo(vAnchor, PlatformX - AnchorX, PlatformY - AnchorY, downPlatZ - AnchorZ, False, False)
        endif
    endif
EndFunction

Function RecoverPairedLiftOnLoad(Actor player)
    string pairId = ActiveLiftPairId
    ; fix1: a rise that was still running AFTER the landing (the player already had the controls and may have walked
    ; off and saved) is not a ride in progress: the player is not put back on the pad; only the platform is sent up.
    bool riseAfterLanding = surfaceCogRising && landedDuringRise
    bool wasMidRide = liftPairActive || liftPairTransferred || liftPairTransferPending || surfaceMovedAt > 0.0 || interiorLiftDescending || (surfaceCogRising && !riseAfterLanding) || landingAwaitingFadeIn || landingFadePrepared
    ResetLandingFadeHold("load")
    string dir = "up"
    if liftPairDescending
        dir = "down"
    endif
    if liftPairActiveRef != None
        UnregisterForAnimationEvent(liftPairActiveRef, "Done")
    endif
    ObjectReference prevCog = GetPairSurfaceCog(pairId)
    if prevCog != None
        UnregisterForAnimationEvent(prevCog, "Done")
        if GetPairCogActivationReg(pairId)
            UnregisterForRemoteEvent(prevCog, "OnActivate")
        endif
    endif
    if surfaceCallButtonRef != None && surfaceCallButtonReg
        UnregisterForRemoteEvent(surfaceCallButtonRef, "OnActivate")
    endif
    surfaceCallButtonRef = None
    surfaceCallButtonReg = false
    CancelTimer(5)
    UnregisterStartLoadingHook()
    liftPairActive = false
    liftPairDone = false
    liftPairTransferred = false
    liftPairTransferPending = false
    liftPairFadeStarted = false
    liftPairActiveRef = None
    liftPairStartCell = None
    liftPairStartWorld = None
    liftPairTransferRetries = 0
    liftPairTransferRetryAt = 0.0
    interiorLiftDescending = false
    interiorLiftDescendDone = false
    interiorLiftControlReleased = false
    interiorBusyLogged = false
    surfaceCogRisePending = false
    surfaceCogRising = false
    surfaceCogDone = false
    surfaceCogCarryLogged = false
    surfaceCogWaiting3D = false
    surfaceCogPollBusy = false
    surfaceCogTopTries = 0
    surfaceCogTopFirstAt = 0.0
    surfaceCogTopLastAt = 0.0
    surfaceCogTopAccepted = false
    surfaceCogTopAcceptedAt = 0.0
    surfaceCogSettle5Logged = true
    surfaceCogSettle15Logged = true
    surfaceCogSettle30Logged = true
    liftPairUpArriveEventPending = false
    landingAwaitingFadeIn = false
    landingFadeGuardRan = false
    ascentGapStartedAt = 0.0
    SetPairSurfaceCog(pairId, None)
    SetPairCogActivationReg(pairId, false)
    SetPairCogLogged(pairId, false)
    laterSurfaceAscent = false
    if GetStage() >= 200
        firstExitSurfaceRiseDone = true
    endif
    Trace("lift_pair interior state=" + interiorLiftState + " why=load")
    Trace("lift_pair surface_cog state=" + GetPairCogState(pairId) + " why=load")
    if wasMidRide
        ResetArrivalDiscoveryHop("load_recover")
        surfaceMovedAt = 0.0
        surfaceMoves = 0
        surfaceSets = 0
        surfaceFadeInDone = false
        asked = false
        returnAsked = false
        returnVaultAsked = false
        SetLoadingBlackCover(false, "load_recover")
        bool isInt = false
        if player != None
            isInt = player.IsInInterior()
            if isInt
                DisableHilltopFloorBox("load_recover_interior")
                ArriveOnInteriorLift(player, "reload_" + dir)
            else
                firstExitSurfaceRiseDone = true
                Game.FadeOutGame(False, True, 0.0, 0.5, False)
                player.SetPosition(ArrivalX + MergeOffsetX, ArrivalY + MergeOffsetY, ArrivalZ)
                ObjectReference midCog = EnsureSurfaceLiftCog(player)
                if midCog != None && midCog.Is3DLoaded()
                    SendSurfaceCogToTop(midCog, 1, "load_recover")
                else
                    ResetSurfaceLiftCog(false)
                endif
                DisableHilltopFloorBox("load_recover_exterior")
            endif
        else
            Game.FadeOutGame(False, True, 0.0, 0.5, False)
        endif
        Trace("lift_pair reload recovered dir=" + dir + " stage=" + GetStage() + " interior=" + isInt)
    else
        SetLoadingBlackCover(false, "load")
        Game.FadeOutGame(False, True, 0.0, 0.5, False)
    endif
    if riseAfterLanding
        ObjectReference lateCog = None
        if player != None && !player.IsInInterior()
            lateCog = EnsureSurfaceLiftCog(player)
        endif
        bool lateSent = false
        if lateCog != None && lateCog.Is3DLoaded()
            lateSent = SendSurfaceCogToTop(lateCog, 1, "load_rise_after_landing")
        endif
        Trace("lift_pair reload rise_after_landing=true player=not_moved cog_sent_to_top=" + lateSent)
    endif
    if player != None && !player.IsInInterior() && GetStage() >= 40
        EnsureSurfaceLiftCog(player)
        DisableHilltopFloorBox("load_exterior")
        EnsureSurfaceCallButton(player)
    endif
EndFunction

Function CheckReturnLift(Actor player)
{Post-stage-200 return lift loop: prompts green paused FO4SF_LiftMenu on vault platform and surface cog pad (radius from lift_pairs.json).}
    if player == None || !player.Is3DLoaded()
        return
    endif
    float sx = ArrivalX + MergeOffsetX
    float sy = ArrivalY + MergeOffsetY
    float sz = ArrivalZ
    if returnSurfacePending
        if !player.IsInInterior()
            player.SetPosition(sx, sy, sz)
            player.SetAngle(0.0, 0.0, ArrivalHeading)
            if player.GetWorldSpace() != None
                arrivalWorld = player.GetWorldSpace()
            endif
            returnSurfacePending = false
            returnSurfaceWaitTicks = 0
            returnSurfaceTries = 0
            leftArrivalPad = false
            returnLiftArmed = false
            returnArmTicks = 0
            returnHasExteriorSample = true
            returnLastExteriorX = sx
            returnLastExteriorY = sy
            returnAsked = true
            SetPairCogLogged(ActiveLiftPairId, false)
            EnsureSurfaceLiftCog(player)
            ResetSurfaceLiftCog()
            DisableHilltopFloorBox("return_surface")
            EnsureSurfaceCallButton(player)
            EnsurePipboyWristEquipped(player, "surface")
            Trace("return lift arrived surface pos=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ())
            return
        endif
        returnSurfaceWaitTicks += 1
        if returnSurfaceWaitTicks == 5 || returnSurfaceWaitTicks == 10 || returnSurfaceWaitTicks == 15
            ObjectReference rAnchor = ExitTargetRef()
            if rAnchor != None && returnSurfaceTries < 3
                returnSurfaceTries += 1
                player.MoveTo(rAnchor, 0.0, 0.0, 0.0, True, False)
                Trace("return lift surface retry n=" + returnSurfaceTries)
            endif
        elseif returnSurfaceWaitTicks >= 20
            returnSurfacePending = false
            returnVaultAsked = false
            returnSurfaceWaitTicks = 0
            returnSurfaceTries = 0
            Trace("return lift surface retry exhausted; re-arming prompt")
        endif
        return
    endif
    if player.IsInInterior()
        returnArmTicks = 0
        returnHasExteriorSample = false
        if !StandsInVault(player)
            return
        endif
        if !Near(player, PlatformX, PlatformY, PlatformZ, PlatformRadius)
            returnVaultAsked = false
            return
        endif
        if returnVaultAsked
            return
        endif
        returnVaultAsked = true
        int ubtn = ShowPausedExitLiftMenu(player, false)
        if ubtn < 0
            ubtn = ExitMessage.Show()
        endif
        Trace("return vault lift prompt button=" + ubtn)
        if ubtn == 0
            if LiftId > 0
                if !StartPairedLiftRide(player, false)
                    if lastLiftRefusalReason == "play_refused" || lastLiftRefusalReason == "lift_unavailable"
                        Trace("lift_pair fallback_move dir=up reason=" + lastLiftRefusalReason)
                        QueueSharedMapSetup("fallback_move")
                        Surface(player)
                    else
                        returnVaultAsked = false
                    endif
                endif
                return
            endif
            ObjectReference eAnchor = ExitTargetRef()
            if eAnchor != None
                SuppressMapMarkersDarkHold()
                returnSurfacePending = true
                returnSurfaceWaitTicks = 0
                returnSurfaceTries = 0
                player.MoveTo(eAnchor, 0.0, 0.0, 0.0, True, False)
                Trace("return lift surface moveto requested")
            endif
        elseif ubtn == 1
            OpenLiftAttributeAllocation()
            returnVaultAsked = false
        elseif ubtn < 0
            returnVaultAsked = false
        endif
        return
    endif
    EnsureSurfaceLiftCog(player)
    EnsureSurfaceCallButton(player)
    float px = player.GetPositionX()
    float py = player.GetPositionY()
    float pz = player.GetPositionZ()
    Cell pCell = player.GetParentCell()
    WorldSpace pWorld = player.GetWorldSpace()
    if !player.Is3DLoaded() || player.IsInInterior() || pWorld == None || pCell == None
        returnArmTicks = 0
        returnHasExteriorSample = false
        return
    endif
    WorldSpace wantWorld = arrivalWorld
    if wantWorld == None
        wantWorld = ResolveHostWorld()
    endif
    if wantWorld != None && pWorld != wantWorld
        returnArmTicks = 0
        returnHasExteriorSample = false
        return
    endif
    float minMapX = MergeOffsetX - 3200.0
    float maxMapX = MergeOffsetX + 3200.0
    float minMapY = MergeOffsetY - 3200.0
    float maxMapY = MergeOffsetY + 3200.0
    if px < minMapX || px > maxMapX || py < minMapY || py > maxMapY
        returnArmTicks = 0
        returnHasExteriorSample = false
        return
    endif
    float prevX = sx
    float prevY = sy
    if returnHasExteriorSample
        prevX = returnLastExteriorX
        prevY = returnLastExteriorY
    endif
    returnHasExteriorSample = true
    returnLastExteriorX = px
    returnLastExteriorY = py
    float stepDx = px - prevX
    float stepDy = py - prevY
    float stepSq = stepDx * stepDx + stepDy * stepDy
    if stepSq > 40000.0
        returnArmTicks = 0
        return
    endif
    if leftArrivalPad && !returnLiftArmed
        returnLiftArmed = true
    endif
    float dx = px - sx
    float dy = py - sy
    float distSq = dx * dx + dy * dy
    if !returnLiftArmed
        if distSq > 144.0
            returnArmTicks += 1
            if returnArmTicks >= 2
                returnLiftArmed = true
                leftArrivalPad = true
                returnAsked = false
                Trace("return lift armed dist_sq=" + distSq)
            endif
        else
            returnArmTicks = 0
        endif
        return
    endif
    float cogPadR = PairSurfaceCogPadRadius(ActiveLiftPairId)
    float padDx = px - sx
    float padDy = py - sy
    float padDz = pz - sz
    if padDx * padDx + padDy * padDy > cogPadR * cogPadR || padDz <= -3.0 || padDz >= 3.0
        returnAsked = false
        return
    endif
    if returnAsked
        return
    endif
    returnAsked = true
    int rbtn = ShowPausedExitLiftMenu(player, true)
    if rbtn < 0 && ReturnMessage != None
        rbtn = ReturnMessage.Show()
    endif
    Trace("return lift prompt button=" + rbtn)
    if rbtn == 0
        if !StartPairedLiftRide(player, true)
            if lastLiftRefusalReason == "play_refused" || lastLiftRefusalReason == "cog_unavailable"
                Trace("lift_pair fallback_move dir=down reason=" + lastLiftRefusalReason)
                ArriveOnInteriorLift(player, "fallback_move")
            else
                returnAsked = false
            endif
        endif
    elseif rbtn == 1
        OpenLiftAttributeAllocation()
        returnAsked = false
    elseif rbtn < 0
        returnAsked = false
    endif
EndFunction

bool Function IsFix1OnlyPortTest()
{True when FO4SFExitFloor.esm sets constant GLOB FO4SF_ExitFix1OnlyMode (0x000802) >= 0.5 for single-system Fix 1 port testing.}
    GlobalVariable g = Game.GetFormFromFile(0x000802, "FO4SFExitFloor.esm") as GlobalVariable
    return g != None && g.GetValue() >= 0.5
EndFunction

ObjectReference Function ResolveHilltopFloorBox()
{Resolves primary FO4SFExitFloor.esm:0x000801 (FO4SF_ExitFloorBoxRef), falling back to FO4SFNewGame.esm:0x00082A (FO4SF_ExitFloorFallbackBoxRef).}
    ObjectReference box = Game.GetFormFromFile(0x000801, "FO4SFExitFloor.esm") as ObjectReference
    if box != None
        return box
    endif
    return Game.GetFormFromFile(0x00082A, NewGamePlugin) as ObjectReference
EndFunction

bool Function EnsureHilltopFloorBoxAtPad(Actor player, string why)
{Fix 1 (D-LIFT-20, V-41, V-42): enables and moves the persistent hilltop CollisionMarker box onto the Fallout 4 platform spot
 (ArrivalX - 0.957345, ArrivalY + 0.585530, ArrivalZ - 0.188700 m, rotZ 31.249283 deg) via FO4SF_Placement without editing FO4SF_Placement.}
    if player == None || player.IsInInterior() || !player.Is3DLoaded()
        return false
    endif
    WorldSpace pw = player.GetWorldSpace()
    if pw == None
        return false
    endif
    ObjectReference box = ResolveHilltopFloorBox()
    if box == None
        Trace("surface_cog floor_box missing why=" + why)
        return false
    endif
    float bx = FO4SF_Placement.ToMergedX(ArrivalX - 0.957345, MergeOffsetX)
    float by = FO4SF_Placement.ToMergedY(ArrivalY + 0.585530, MergeOffsetY)
    float bz = ArrivalZ - 0.188700
    FO4SF_Placement.RelocateDiscoveryMarker(box, player, bx, by, bz, "hilltop_floor_box", LogName)
    box.SetAngle(0.0, 0.0, 31.249283)
    hilltopFloorBoxPlaced = true
    bool isOff = box.IsDisabled()
    Trace("surface_cog floor_box enabled why=" + why + " disabled=" + isOff + " pos=" + box.GetPositionX() + " " + box.GetPositionY() + " " + box.GetPositionZ())
    return !isOff
EndFunction

Function EnableHilltopFloorBoxIfPlaced(string why)
{Fix 1 (V-42): pre-enables an already-placed hilltop floor box when a later ride up starts.}
    if !hilltopFloorBoxPlaced
        return
    endif
    ObjectReference box = ResolveHilltopFloorBox()
    if box != None && box.IsDisabled()
        box.Enable(False)
        Trace("surface_cog floor_box pre_enabled why=" + why + " disabled=" + box.IsDisabled())
    endif
EndFunction

Function DisableHilltopFloorBox(string why)
{Fix 1 (V-42, V-43, V-52): disables the hilltop CollisionMarker floor box immediately and logs read-back state (FL-04).}
    ObjectReference box = ResolveHilltopFloorBox()
    if box != None && !box.IsDisabled()
        box.Disable(False)
        Trace("surface_cog floor_box disabled why=" + why + " disabled=" + box.IsDisabled())
    endif
    ObjectReference fbBox = Game.GetFormFromFile(0x00082A, NewGamePlugin) as ObjectReference
    if fbBox != None && fbBox != box && !fbBox.IsDisabled()
        fbBox.Disable(False)
    endif
EndFunction

Weapon Function ResolveVaultBatonBase()
{Fix 3 (V-17, V-18, D-COMBAT-08): resolves FO4SFCoreValues.esm:0x00089A (FO4_Baton).}
    return Game.GetFormFromFile(0x00089A, "FO4SFCoreValues.esm") as Weapon
EndFunction

Function RegisterVaultBatonFilter(Actor player)
    if batonFilterRegistered || player == None || IsFix1OnlyPortTest()
        return
    endif
    Weapon batonBase = ResolveVaultBatonBase()
    if batonBase == None
        return
    endif
    batonFilterRegistered = true
    AddInventoryEventFilter(batonBase)
    if !itemWatchRegistered
        RegisterForRemoteEvent(player as ObjectReference, "OnItemAdded")
    endif
    Trace("baton filter added base=" + batonBase + " id=2202")
EndFunction

Function HandleMQ102BatonTake(Form akBaseItem, int aiItemCount)
{Fix 3 (V-18, D-COMBAT-08): ports MQ102BatonTakeScript + WeapAutoEquip (FavoriteSlot=2, unarmed auto-equip, 0.5 s DrawWeapon timer, VATS unlock).}
    if IsFix1OnlyPortTest() || akBaseItem == None
        return
    endif
    Weapon batonBase = ResolveVaultBatonBase()
    if batonBase == None || akBaseItem != batonBase
        return
    endif
    Actor player = Game.GetPlayer()
    if !vatsUnlockedByBaton
        vatsUnlockedByBaton = true
        Trace("BatonTutorial vats_unlocked=true stage=" + GetStage())
    endif
    bool firstPickup = false
    bool autoEquipped = false
    if !playerHasEquippedBaton && player != None
        playerHasEquippedBaton = true
        firstPickup = true
        bool unarmed = player.GetEquippedWeapon() == None && !player.IsEquipped(akBaseItem)
        player.MarkItemAsFavorite(akBaseItem, 2)
        if unarmed
            player.EquipItem(akBaseItem, False, False)
            autoEquipped = player.IsEquipped(akBaseItem)
            StartTimer(0.5, 10)
        endif
    endif
    Trace("baton picked item=" + akBaseItem + " count=" + aiItemCount + " first=" + firstPickup + " equipped=" + autoEquipped + " fav_slot=2")
EndFunction

Function DrawEquippedBatonAfterPickup(Actor player)
    if IsFix1OnlyPortTest() || player == None || player.IsDead()
        return
    endif
    if player.GetEquippedWeapon() != None
        player.DrawWeapon()
        Trace("baton auto_draw done=true")
    endif
EndFunction

Function RecoverVaultInteractivesOnLoad(Actor player, int stageNum)
{FL-02 load guard: re-applies cog-door hidden Open prompt before stage 30 and ensures baton filter is registered on reloaded vault saves.}
    if player == None || stageNum >= 40
        return
    endif
    if player.IsInInterior()
        RegisterVaultBatonFilter(player)
        if stageNum < 30 && CogDoorId > 0 && (TestModeGlobal == None || TestModeGlobal.GetValue() == 0.0)
            ObjectReference cogDoor = Game.GetFormFromFile(CogDoorId, VaultPlugin) as ObjectReference
            if cogDoor != None
                cogDoorWatchedRef = cogDoor
                if IsFix1OnlyPortTest()
                    cogDoorWatchedRef.BlockActivation(True, False)
                else
                    cogDoorWatchedRef.BlockActivation(True, True)
                endif
            endif
        endif
    endif
EndFunction

Function RecoverInPodDefrostOnLoad(Actor player)
{Fix 4 (V-06, D-V111-12, FL-02): recovers an in-pod pre-defrost save across pause-reload, death-reload, and quit-relaunch-load without GetCurrentRealTime skew.}
    float loadNow = Utility.GetCurrentRealTime()
    podOpenStartedAt = loadNow
    podStepOutStartedAt = loadNow
    podAnimRef = Game.GetFormFromFile(PodAnimRefId, PodAnimPlugin) as ObjectReference
    ObjectReference staticPod = Game.GetFormFromFile(PodStaticRefId, PodStaticRefPlugin) as ObjectReference
    if staticPod != None && !staticPod.IsDisabled()
        staticPod.DisableNoWait()
    endif
    if podExitPhase <= 1 && !podDoorDone
        if podHoldLayer == None
            HoldInPod(player)
        endif
        if podAnimRef != None && podAnimRef.Is3DLoaded()
            podExitPhase = 1
            RegisterForAnimationEvent(podAnimRef, "Done")
            bool replayOk = podAnimRef.PlayAnimation(PodOpenEvent)
            Trace("pod_open reload_replay=" + PodOpenEvent + " ok=" + replayOk)
            if !replayOk
                UnregisterForAnimationEvent(podAnimRef, "Done")
                PodFallback(player, "reload_play_refused")
                return
            endif
            StartTimer(0.1, 8)
            return
        endif
        PodFallback(player, "reload_pod_unloaded")
        return
    endif
    ReleasePodHold()
    podExitPhase = 2
    StartTimer(0.1, 8)
EndFunction

ObjectReference Function EnsureSurfaceCallButton(Actor player)
{Fix 5 (V-49, D-LIFT-04): resolves and binds OnActivate on hilltop control-pod call button FO4TerrainCore.esm:0x0101247C (base ACTI 0x010A2D6C VltElevatorConButtonStand).}
    if IsFix1OnlyPortTest() || player == None || !player.Is3DLoaded() || player.IsInInterior()
        return None
    endif
    WorldSpace hostWorld = ResolveHostWorld()
    if hostWorld == None || player.GetWorldSpace() != hostWorld
        return None
    endif
    float dx = player.GetPositionX() - (ArrivalX + MergeOffsetX)
    float dy = player.GetPositionY() - (ArrivalY + MergeOffsetY)
    if dx * dx + dy * dy > 14400.0
        return surfaceCallButtonRef
    endif
    if surfaceCallButtonRef == None || !surfaceCallButtonRef.Is3DLoaded()
        ObjectReference resolvedBtn = Game.GetFormFromFile(0x01247C, CorePlugin) as ObjectReference
        if resolvedBtn == None || !resolvedBtn.Is3DLoaded()
            Form btnBase = Game.GetFormFromFile(0x0A2D6C, CorePlugin)
            if btnBase != None
                resolvedBtn = Game.FindClosestReferenceOfType(btnBase, -1259.9692 + MergeOffsetX, 1303.9642 + MergeOffsetY, 128.6167, 2.5)
            endif
        endif
        if resolvedBtn != None
            if surfaceCallButtonRef != None && surfaceCallButtonRef != resolvedBtn && surfaceCallButtonReg
                UnregisterForRemoteEvent(surfaceCallButtonRef, "OnActivate")
                surfaceCallButtonReg = false
            endif
            surfaceCallButtonRef = resolvedBtn
        endif
    endif
    if surfaceCallButtonRef != None && !surfaceCallButtonReg
        RegisterForRemoteEvent(surfaceCallButtonRef, "OnActivate")
        surfaceCallButtonReg = true
        Trace("lift_pair call_button ready ref=0x" + HexFormId(surfaceCallButtonRef.GetFormID()) + " base=" + CorePlugin + ":0x0A2D6C")
    endif
    return surfaceCallButtonRef
EndFunction

Function HandleSurfaceCallButtonActivate(Actor player)
{Fix 5 (V-49, D-LIFT-04): ensures surface cog is raised (StateA_Idle) with floor box off, arms return lift, and offers ride-down-or-stay prompt.}
    if IsFix1OnlyPortTest() || player == None || player.IsDead() || !player.Is3DLoaded() || player.IsInInterior()
        return
    endif
    WorldSpace hostWorld = ResolveHostWorld()
    if hostWorld != None && player.GetWorldSpace() != hostWorld
        return
    endif
    if surfaceCallButtonRef != None
        float bdx = player.GetPositionX() - surfaceCallButtonRef.GetPositionX()
        float bdy = player.GetPositionY() - surfaceCallButtonRef.GetPositionY()
        if bdx * bdx + bdy * bdy > 64.0
            Trace("lift_pair call_button ignored reason=too_far")
            return
        endif
    endif
    if liftPairActive || liftPairTransferPending || surfaceCogWaiting3D || surfaceCogRising || landingAwaitingFadeIn
        Trace("lift_pair call_button busy")
        return
    endif
    string pairId = ActiveLiftPairId
    ObjectReference cog = EnsureSurfaceLiftCog(player)
    if GetPairCogState(pairId) != "A" && cog != None && cog.Is3DLoaded()
        SendSurfaceCogToTop(cog, 1, "call_button")
        Utility.Wait(0.6)
    endif
    DisableHilltopFloorBox("call_button")
    leftArrivalPad = true
    returnLiftArmed = true
    returnAsked = true
    Trace("lift_pair call_button_activated=true cog_state=" + GetPairCogState(pairId))
    int btnChoice = ShowPausedExitLiftMenu(player, true)
    if btnChoice < 0 && ReturnMessage != None
        btnChoice = ReturnMessage.Show()
    endif
    Trace("return lift prompt button=" + btnChoice + " source=call_button")
    if btnChoice == 0
        PutPlayerOnArrivalPad(player, "call_button")
        if !StartPairedLiftRide(player, true)
            if lastLiftRefusalReason == "play_refused" || lastLiftRefusalReason == "cog_unavailable"
                Trace("lift_pair fallback_move dir=down reason=" + lastLiftRefusalReason)
                ArriveOnInteriorLift(player, "fallback_move")
            else
                returnAsked = false
            endif
        endif
    else
        if btnChoice == 1
            OpenLiftAttributeAllocation()
        endif
        returnAsked = false
    endif
EndFunction

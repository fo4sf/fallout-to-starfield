Scriptname FO4SF_MapMarkers extends Quest
{Puts the Commonwealth's map markers into the world the player walks in (fo4-to-starfield, docs/terrain/map-markers.md
 "Markers in the merged world"). The markers are persistent references of FO4TerrainCore.esm's overlay world, and a
 persistent reference of that world stays at its LOCAL position in the base world (door probe (a), 16 Oct; the
 mission's actors, 18 Oct), while the player walks in a world made at run time (FF0054C8 in the mission log) that
 places the core's records at local + the merge offset: no icon showed (owner, 19 Oct, v6). Every Interval seconds,
 with the player outdoors inside the overlay's merged extent, each marker that is not at its merged spot in the
 player's world is enabled and moved there (MoveTo onto the player with the difference as the offset, the form
 FO4SF_LoadDoor and the mission's Relocate use, but keeping the reference's own rotation: the list also holds the
 landing spot's pad, whose facing is the ship's). The player is read again before every move, and a pass stops once
 they are indoors, in another world or outside the extent. A reference the game will not move (the landing pad) is
 left alone for the rest of the session. Every move goes to the user log "fo4sf_map"
 (My Games\Starfield\Logs\Script\User\fo4sf_map.0.log). The map lists only the markers that are in a world when
 the player enters it, and these are moved in after, so once every marker is in place the first quest reloads the
 world once, behind a black screen (HopMarker).}

ObjectReference[] Property Markers Auto Const Mandatory
{The core's MapMarker references (dotnet/MapMarkers fills them from the core plugin), then the plugin's own: its
 markers (--extra) and the landing spot's pad, trigger, marker and heading (--landing).}

float[] Property LocalX Auto Const Mandatory
float[] Property LocalY Auto Const Mandatory
float[] Property LocalZ Auto Const Mandatory
{Each marker's written (local) position, so the target does not depend on where a marker was last moved to.}

float Property MergeOffsetX = -1200.0 Auto Const
float Property MergeOffsetY = -2700.0 Auto Const
{vmad_patch.MERGE_MEASURED (measured in game); z unchanged.}

float Property MinX = -4400.0 Auto Const
float Property MaxX = 2000.0 Auto Const
float Property MinY = -5900.0 Auto Const
float Property MaxY = 500.0 Auto Const
{The overlay's merged extent (local -3200..3200 m + the merge offset). Coordinates alone cannot tell two exterior
 worlds apart: a player standing outdoors in another world inside this box would pull the markers there.}

float Property Tolerance = 5.0 Auto Const
{A marker within this many units of its merged spot (x, y), in the player's world, counts as placed.}

float Property ZTolerance = 0.05 Auto Const
{The same for height: a save made before a build that lifted LocalZ holds the markers at the old height, and the
 moved markers' saved positions outlive the records (docs/JOURNAL.md, changed references); a marker more than this
 far from its LocalZ is moved again. Half the lift step: dotnet/MapMarkers accepts --z-lift in steps of 0.1 m only,
 so any change between builds is at least 0.1 m and is seen, while a landed move (within 0.01 m, fo4sf_map.0.log
 22 Oct) is not moved again.}

float Property SameWorld = 100000.0 Auto Const
{GetDistance above this means the marker is in another world (it reads float max there, 18 Oct).}

float Property Interval = 2.0 Auto Const

int Property MaxMoves = 40 Auto Const
{Stop moving after this many moves in one game session (a move that never lands would otherwise repeat every
 Interval). The count is saved state; it starts over when a build changes the markers' count or their height (budgetN,
 budgetZ), so a later lift reaches a save whose budget an earlier placement spent (Codex on #483), and at every game
 session (NewSession), so markers a session left in the wrong place are put right in the next one.}

int Property LandingPadID = 0x007145 Auto Const
{ShipLandingMarker_80m_Large (Starfield.esm), the landing spot's pad. dotnet/MapMarkers lists the landing spot last, as
 pad, trigger, marker, heading, all four in one quest, so the pad is fourth from its quest's end and the marker two
 places after it.}

bool Property ShowLandingMarker = True Auto Const
{True (the default): ShowLanding discovers the landing marker and shows it on the star map, once per session (the build before 14 Nov).
 False: ShowLanding does nothing and the marker stays as the plugin wrote it. dotnet/MapMarkers --landing-undiscovered writes it false on every
 quest and the marker's flags without Discovered, because no script can clear Discovered (SetMarkerDiscovered takes no argument; PC read of the
 Papyrus sources, 14 Nov 2026), so the plugin has to start it undiscovered when a build wants it found later (FAL-489, the Vault 111 exit).}

bool Property BorderSignal = True Auto Const
{Write "border=off" / "border=on" to this log when the player enters or leaves our world, for the SFSE plugin
 FO4SFBorder (sfse/FO4SFBorder/README.md), which turns the game's border regions off only while the line says off.}

ObjectReference Property HopMarker Auto Const
{The reload's stop: the marker in this plugin's own small interior (dotnet/MapMarkers --reload, FO4SF_MapMarkersHop), on
 the first quest only. The map lists only the markers that are in a world when the player enters it, and these are moved
 in after: no marker showed on the map or could be discovered by walking past it until a trip to Cydonia and back
 (owner, 2026-10-31), and the world keeps them meanwhile (the same instance and no marker moved again after such a trip,
 fo4sf_map.0.log 24 Oct). So once every quest's markers are in place and some went in after the player entered, the
 first quest takes the player here and straight back to the same spot with the screen black, at most HopLimit times a
 session; only in our world as Border learns it, so only with BorderSignal on. None: never.}

float Property HopDelay = 10.0 Auto Const
{Seconds the player must have been outdoors in that world first: a start that places them in steps is done by then (the
 new game's arrival SetPosition, then its landing check 3 s later: FO4SF_NewGameQuest.psc CheckLanding).}

float Property HopWait = 10.0 Auto Const
{Seconds each leg of the reload waits for the player to arrive (Utility.Wait: a loading screen does not count).}

int Property HopLimit = 1 Auto Const
{Reloads per game session: one that does not help (a world made again on the way back moves every marker in again)
 would otherwise repeat.}

ObjectReference Property ReturnAnchor Auto Const
{Non-marker exterior XMarker anchor (FO4Core_CommonwealthAnchor in FO4TerrainCore.esm) used by ComeBack so the reload never lands on Markers[0] (Red Rocket).}

string Property CorePlugin = "FO4TerrainCore.esm" Auto Const
{Master core plugin queried when ReturnAnchor is unset.}

int Property ReturnAnchorId = 0x000800 Auto Const
{FormID of the non-marker exterior XMarker anchor in CorePlugin when ReturnAnchor is unset.}

bool Property HoldDark = False Auto Const
{False (default): never black-hold story landing. True: keep the screen black from a late marker arrival until the reload is back.}

float Property HoldWindow = 15.0 Auto Const
{Seconds after the player entered the world in which a late marker still starts the hold; later, they are playing. The
 new game's ride lands at its anchor, off the map, and on the arrival 4.3 s later; the first quest's first move came
 7.2 s after the ride (31 Oct retest: rt 125.8, 130.1, 133.0).}

float Property HoldMax = 60.0 Auto Const
{The longest hold, in seconds: the screen comes back then even without the reload (31 Oct retest: the reload was back
 about 14 s after the last marker went in, about 35 s after the arrival).}

; The arrival set (trace-world lane, 13 Dec 2026; scripts/mapmarkers/PARITY.md).
; DON'T REPEAT: (1) marking a place discovered by script (SetMarkerDiscovered, AddToMap(True)): the game then never
; shows its banner for it. (2) Expecting a marker moved into the world after the player to be found by walking up to it:
; the game lists a world's markers when the player enters an interior or another world, and Place moves these in after
; the landing, so Sanctuary and Red Rocket never discovered on the owner's walk of 13 Dec. (3) Waiting for the reload
; above to put that right: it is skipped when its return anchor is not in the player's world, and it comes about 35 s
; after the landing, when the player is already walking.
int Property ArrivalSetIdA = 0x0A775A Auto Const
{The core plugin's Sanctuary Hills marker (low 24 bits of its FormID). 0: none.}
int Property ArrivalSetIdB = 0x0A7759 Auto Const
{The core plugin's Red Rocket Truck Stop marker. 0: none.}
float Property ArrivalWatchSeconds = 90.0 Auto Const
{How long, after the new game's ride asked for it, the first quest watches for the player to stand outdoors.}
float Property ArrivalWatchInterval = 0.1 Auto Const

; fix1 (after the owner's run of 13 Dec 2026, 18:03; scripts/mapmarkers/PARITY.md).
; DON'T REPEAT: (4) Concord's marker stayed undiscovered with the player 2 m from it, the museum's at 2.4 m: Place moved
; both in at the landing, after the ride's hidden trip had listed the world's markers. (5) About 300 markers were moved
; in during the arrival (18:08:42 to 18:09:03) and slowed the new game's timers. (6) AddToMap and MoveTo were called on
; the landing spot's pad, trigger and heading, which are not map markers: three errors a session.
; fix3b (15 Dec 2026, owner's run of 14 Dec and the D-MAP note of that day; scripts/mapmarkers/PARITY.md).
; DON'T REPEAT: (7) AddToMap(False) on every marker in PrepareKnownUndiscoveredSingle: the game then holds every place
; as "told about" and the Pip-Boy map drew all of them at a new game. A place shows only when discovered, when a quest
; or a line of dialogue reveals it, or through the perk. Reveals belong to the quest that tells the player.
float Property ArrivalNearX = -2200.0 Auto Const
float Property ArrivalNearY = -1560.0 Auto Const
{The middle of the opening walk (Vault 111, Sanctuary, Red Rocket, Concord, the museum), in merged coordinates.}
float Property ArrivalNearRadius = 600.0 Auto Const
{Every map marker whose spot lies this near that point joins the arrival set (16 of 313 in the 13 Dec build). 0: none.}
int Property ArrivalLeaveId = 0x0A775B Auto Const
{The core's Vault 111 marker: the new game places it itself (its arrival hop), so the arrival set never touches it.}
string Property NewGamePlugin = "FO4SFNewGame.esm" Auto Const
int Property NewGameQuestId = 0x000800 Auto Const
int Property ArrivalStageFrom = 30 Auto Const
int Property ArrivalStageDone = 200 Auto Const
{The new game quest's stages from the lift's start (30) to the confirmed landing (200): Place moves nothing between them.}
float Property ArrivalDeferMax = 90.0 Auto Const
{Safety timer: Place waits for the landing at most this long, counted from its first outdoor pass of the arrival. 0: never waits.}
string Property LoadDoorPlugin = "FO4SFMission.esm" Auto Const
int Property LoadDoorQuestId = 0x000BDE Auto Const
{The load doors' controller quest (FO4SF_LoadDoorQuest.IsBusy): Border is not read while a door moves the player.}

string LogName = "fo4sf_map"
; the border signal's state: -1 none written this session, 0 off (our world), 1 on; ourWorld is the player's world
; seen while in one of the core's cells (the runtime instance changes every launch, so it is learned, not a property)
int border = -1
WorldSpace ourWorld = None
float lastRealTime = -1.0
int moves = 0
; the build the move budget was spent on: the marker count and LocalZ[0] (every lift changes it). Const properties
; read the installed records, these two the save, so a new build differs on the first pass after it.
int budgetN = -1
float budgetZ = 0.0
; this game session (Place's own clock, as Border keeps its own): the references the game refused to move, and whether
; the landing marker was shown on the star map
float placeRealTime = -1.0
bool[] refused
bool landingShown = False
; the reload (docs/terrain/map-markers.md "Reload"): settledWorld is the world this quest's markers all stood in at its
; last full pass (None while any was off), probeAt the next one a pass checks from then on, seenWorld the world of its last
; outdoor pass (the player came out, or changed worlds, when it differs) and late whether a marker went into that world
; after the player entered it. The first quest also keeps when they entered, its reloads this session, and the way back
; (saved, so a save made at the stop still brings the player back: being in the stop's cell is what says they are there)
WorldSpace settledWorld = None
int probeAt = 0
WorldSpace seenWorld = None
bool late = False
float enteredAt = 0.0
int hops = 0
bool waitLogged = False
bool travelLogged = False
int hopAnchor = -1
; the dark hold (first quest): on since holdAt; held once per entry into a world
bool holding = False
bool heldEntry = False
bool suppressNextDarkHold = False
float holdAt = 0.0
float hopX = 0.0
float hopY = 0.0
float hopZ = 0.0
float hopA = 0.0
WorldSpace hopWorld = None
int lowId = -1
; the arrival set (first quest): its two markers' places in Markers (-1 not found), whether they were looked up, and
; the watch the new game's ride starts (SuppressArrivalDarkHold) with when it started
int arrivalIdxA = -1
int arrivalIdxB = -1
bool arrivalResolved = False
bool arrivalWatch = False
bool arrivalRefused = False
float arrivalWatchAt = 0.0
; fix1: each starts in its safe state at False / 0 / None (a save from before them brings them in unset)
bool landingLooked = False
int landingAt = 0
bool deferDone = False
bool deferring = False
float deferAt = 0.0
bool newGameLooked = False
Quest newGameQuest = None
bool loadDoorLooked = False
ScriptObject loadDoorCtl = None
bool borderSkipLogged = False

Event OnInit()
    Debug.OpenUserLog(LogName)
    Trace("init markers=" + Markers.Length)
    RegisterForRemoteEvent(Game.GetPlayer(), "OnPlayerLoadGame")
    StartTimer(Interval, 1)
EndEvent

; Every save load starts a new session, for Place (the move budget, the refused list, the landing) and for Border (the
; log opened again, the signal written again). The clocks alone miss a launch whose first pass reads a later real time
; than the save's last one (Codex on #570: saved 20 s, first pass at 90 s), so the load clears them. OnPlayerLoadGame
; is declared on Actor (PC read, 19 Oct: docs/newgame/vault111-start.md); the mission's keeper registers the same way.
Event Actor.OnPlayerLoadGame(Actor akSender)
    placeRealTime = 0.0                                       ; NewSession: unset, so a new session
    lastRealTime = 1000000000.0                               ; Border: any clock is below it, so a new session
EndEvent

Function ResetBudget()
    if Markers.Length > 0 && (budgetN != Markers.Length || budgetZ != LocalZ[0])
        Trace("budget reset for markers=" + Markers.Length + " z0=" + LocalZ[0] + " (was " + budgetN + " / " + budgetZ + ", moves=" + moves + ")")
        budgetN = Markers.Length
        budgetZ = LocalZ[0]
        moves = 0
        refused = new bool[128]                                 ; a new build can list other references at those places
        landingShown = False
        settledWorld = None
        arrivalResolved = False                                 ; and the arrival set may stand at other places in the list
        landingLooked = False
    endif
EndFunction

; A new game session (the real-time clock starts over at every launch, as Border reads it): the move budget starts over,
; and so does the list of references the game refused to move. A save from before this script had these variables
; brings them in unset (0.0 or the initial -1.0), so either one counts as a new session and the list is made; a save
; load sets 0.0 (OnPlayerLoadGame).
bool Function NewSession()
    float rt = Utility.GetCurrentRealTime()
    bool fresh = placeRealTime <= 0.0 || rt < placeRealTime
    if fresh
        Debug.OpenUserLog(LogName)                              ; a load in a new launch runs no OnInit to open it
        lastRealTime = 1000000000.0                             ; Border starts over too: an old save's first load had no event
        RegisterForRemoteEvent(Game.GetPlayer(), "OnPlayerLoadGame")  ; a save from before the registration ran OnInit
        if moves > 0
            Trace("session: move budget starts over (was moves=" + moves + ")")
        endif
        moves = 0
        refused = new bool[128]                                 ; a quest lists at most PerQuest (dotnet/MapMarkers)
        landingShown = False
        settledWorld = None                                     ; a load can bring the markers back to their own world
        seenWorld = None
        late = False
        hops = 0
        waitLogged = False
        travelLogged = False
        landingLooked = False
        newGameLooked = False
        loadDoorLooked = False
        borderSkipLogged = False
        if holding
            Game.FadeOutGame(False, True, 0.0, 0.5, False)      ; a load ends a hold (its loading screen may fade in too)
            holding = False
        endif
        heldEntry = False
    endif
    placeRealTime = rt
    return fresh
EndFunction

; Once per session and quest, what Border's guards read: a coc session from the main menu at Red Rocket wrote no border
; line in 240 s while "moved 9" lines kept coming (Review, 2026-10-28), and the log could not say whether 0x800 ticked
; or its Markers[0] was None.
Function SessionLine(Actor player)
    ObjectReference first = None
    if Markers.Length > 0
        first = Markers[0]
    endif
    Trace("session id=" + GetFormID() + " signal=" + SignalQuest() + " enabled=" + BorderSignal + " markers=" + Markers.Length + " first=" + first + " interior=" + player.IsInInterior())
EndFunction

; The landing spot's map marker, found after its pad, is marked discovered and shown on the star map, so the planet
; map can offer it as a place to land (owner, 2026-10-28: Mars's map had no Commonwealth location; a vanilla landing
; site is discovered when the player lands there). Once per session, wherever the player is; one reference read per
; quest, so the border signal is not held up.
Function ShowLanding()
    if landingShown
        return
    endif
    landingShown = True
    if !ShowLandingMarker
        return
    endif
    int i = Markers.Length - 4
    if i < 0
        return
    endif
    ObjectReference pad = Markers[i]
    ObjectReference marker = Markers[i + 2]
    if pad != None && marker != None && pad.GetBaseObject() == Game.GetForm(LandingPadID)
        marker.SetMarkerDiscovered()
        marker.SetMarkerVisibleOnStarMap(True)
        Trace("landing marker " + (i + 2) + " discovered and shown on the star map")
    endif
EndFunction

Event OnTimer(int aiTimerID)
    if aiTimerID == 1
        Place(Game.GetPlayer())
        StartTimer(Interval, 1)
    elseif aiTimerID == 2
        ArrivalWatchTick()
    endif
EndEvent

Function Place(Actor player)
    if NewSession()                                           ; first, so the log is open for every line after it
        SessionLine(player)
    endif
    ResetBudget()
    Border(player)
    ShowLanding()
    if player.IsInInterior()
        if HopMarker != None && player.GetParentCell() == HopMarker.GetParentCell()
            ComeBack(player)                                  ; the stop has no door: anyone in it goes back (first quest)
        endif
        Release("the player went indoors")
        seenWorld = None                                      ; when they come out, the world loads with what is in it
        late = False
        return
    endif
    WorldSpace w = player.GetWorldSpace()
    if w != seenWorld
        seenWorld = w                                         ; came out, or into another world, since the last pass
        late = False
        enteredAt = Utility.GetCurrentRealTime()
        heldEntry = False
    endif
    if suppressNextDarkHold
        heldEntry = True
        suppressNextDarkHold = False
        Trace("dark hold suppressed for arrival")
    endif
    float px = player.GetPositionX()
    float py = player.GetPositionY()
    bool inside = !(px < MinX || px > MaxX || py < MinY || py > MaxY)
    if holding
        HoldCheck(player, inside && w == ourWorld)            ; before any return: the hold never outlives its reasons
    endif
    if !inside
        return
    endif
    if ArrivalDefers()                                        ; fix1: nothing is moved in while the new game's ride lands
        return
    endif
    if settledWorld == w && Probe(player)
        Reload(player, w)                                     ; all in place: the first quest may reload the world
        return
    endif
    settledWorld = None
    int padAt = LandingAt()
    if padAt >= 0 && !refused[padAt]
        refused[padAt] = True                                 ; fix1: "cannot be moved" every session (Papyrus log, 13 Dec)
        Trace("landing pad " + padAt + ": left in its own world (the game refuses to move it); not tried this session")
    endif
    int moved = 0
    int i = 0
    while i < Markers.Length && moves < MaxMoves              ; the budget holds per move, not per batch
        ObjectReference m = Markers[i]
        if m != None && !refused[i]
            float x = LocalX[i] + MergeOffsetX
            float y = LocalY[i] + MergeOffsetY
            float z = LocalZ[i]
            float before = player.GetDistance(m)                ; float max: another world
            ; in another world it moves wherever it stands there, so its position is not read: each read is a call the
            ; game answers about once a frame (a 100-marker quest placed a marker every 0.45 s, fo4sf_map.0.log 31 Oct)
            bool off = before > SameWorld
            float ex = 0.0
            float ey = 0.0
            float ez = 0.0
            if !off
                ex = m.GetPositionX() - x
                ey = m.GetPositionY() - y
                ez = m.GetPositionZ() - z
                off = ex * ex + ey * ey > Tolerance * Tolerance || ez * ez > ZTolerance * ZTolerance
            endif
            if off
                ; the player as they are now, just before the move: a load door can take them away while a pass runs,
                ; and a pass that read them once put about 300 markers into Vault 95 at the target plus the trip and
                ; spent every budget (PC, 2026-10-24 10:24, fo4sf_map.0.log)
                if player.IsInInterior() || player.GetWorldSpace() != w
                    Trace("pass stopped at " + i + ": the player went indoors or to another world")
                    return
                endif
                if holding
                    HoldCheck(player, w == ourWorld)                  ; a pass can run for seconds: checked between moves too
                endif
                px = player.GetPositionX()
                py = player.GetPositionY()
                float pz = player.GetPositionZ()
                if px < MinX || px > MaxX || py < MinY || py > MaxY
                    return
                endif
                m.Enable(False)
                m.MoveTo(player, x - px, y - py, z - pz, False, False)   ; no match-rotation: keep the record's
                moves += 1
                moved += 1
                float d = player.GetDistance(m)
                if d > SameWorld
                    ; still in its own world after a move to the player: the game refused it ("cannot be moved", the
                    ; landing pad, 2026-10-24), unless the player left. Not tried again this session (it spent its
                    ; quest's whole budget). A move that works lands in the player's world at once (d 0.8 to 2.9 km on
                    ; the PC, 2026-10-28); asking for an unchanged position too never held for the pad there (18 and 27
                    ; "cannot be moved" in two runs, no refused line), so the line says where it stands after the move
                    if player.IsInInterior() || player.GetWorldSpace() != w
                        Trace("pass stopped after moving " + i + ": the player went indoors or to another world")
                        return
                    endif
                    refused[i] = True
                    Trace("refused " + i + ": still in its own world after the move, at " + m.GetPositionX() + " " + m.GetPositionY() + "; not moved again this session")
                else
                    ; a move onto a walking player lands off by their steps in between (z 0.4 off, then moved again:
                    ; 475 moves for 313 markers, fo4sf_map.0.log 31 Oct): set the spot itself, now in the player's world
                    m.SetPosition(x, y, z)
                    if before > SameWorld
                        late = True                             ; it came into the world after the player did
                        if !heldEntry && HoldDark && BorderSignal && HopMarker != None && hops < HopLimit && w == ourWorld && Utility.GetCurrentRealTime() - enteredAt < HoldWindow
                            Hold()
                        endif
                    endif
                    Trace("moved " + i + " to " + m.GetPositionX() + " " + m.GetPositionY() + " " + m.GetPositionZ() + " target " + x + " " + y + " " + z + " before=" + before + " off=" + ex + " " + ey + " " + ez + " d=" + d + " moves=" + moves)
                endif
            endif
        endif
        i += 1
    endwhile
    if i >= Markers.Length && moved == 0
        settledWorld = w                                      ; every marker in place: from now on one a pass is read
        Reload(player, w)
    elseif moves >= MaxMoves
        Reload(player, w)                                     ; out of moves: nothing more moves this session (Ready)
    endif
EndFunction

; Only the first quest (0x800) writes the signal: every quest of the plugin runs this script, and only the first one's
; Markers[0] is a core marker (dotnet/MapMarkers lists the core's markers first; the extra and landing records that fill
; the later quests are this plugin's own), so a later quest would read the plugin's index as the core's and write
; border=on (PC, 2026-10-24: on/on/off/on within 0.8 s on the first load at Red Rocket). Low 12 bits, so a light
; plugin's FE-prefixed (negative) id gives the same answer.
bool Function SignalQuest()
    int low = QuestLow()
    return low == 2048
EndFunction

; The quest's FormID, low 12 bits (2048 for 0x800, 2049 for 0x801, ...), on every log line so the quests can be told apart.
int Function QuestLow()
    if lowId < 0                                           ; once: every line asks, and each GetFormID is a call
        int low = GetFormID() % 4096
        if low < 0
            low += 4096
        endif
        lowId = low
    endif
    return lowId
EndFunction

; In our world: the player's cell is one of the core's own cells (the runtime instance keeps the core's cell ids:
; docs/terrain/door-rounds.md), or the player is outdoors in the same world as when they last were (the generated
; land past our cells). Indoors keeps the last state, so a door out lands with the border already off.
Function Border(Actor player)
    if !BorderSignal || !SignalQuest() || Markers.Length == 0 || Markers[0] == None
        return
    endif
    float rt = Utility.GetCurrentRealTime()
    if rt < lastRealTime                                      ; a new game session: the plugin skips old lines
        Debug.OpenUserLog(LogName)
        border = -1
        ourWorld = None
    endif
    lastRealTime = rt
    if player.IsInInterior()
        return
    endif
    ; fix1: during a load door's two-step move the player's cell is gone for a moment and its id cannot be read
    ; (GetFormID on a dead cell, Papyrus log 13 Dec 18:13:22). The last state is kept; the next pass reads it.
    bool has3d = player.Is3DLoaded()
    bool doorBusy = LoadDoorBusy()
    if !has3d || doorBusy
        if !borderSkipLogged
            borderSkipLogged = True
            Trace("border check skipped: the player is mid-move (3d=" + has3d + " door_busy=" + doorBusy + "); state kept, logged once a session")
        endif
        return
    endif
    int core = Markers[0].GetFormID() / 16777216
    Cell c = player.GetParentCell()
    WorldSpace w = player.GetWorldSpace()
    int want = 1
    if c != None && c.GetFormID() / 16777216 == core
        ourWorld = w
        want = 0
    elseif ourWorld != None && w == ourWorld
        want = 0
    endif
    if want != border
        border = want
        if want == 0
            Trace("border=off cell=" + c + " world=" + w)
        else
            Trace("border=on cell=" + c + " world=" + w)
        endif
    endif
EndFunction

Function Trace(string msg)
    Debug.TraceUser(LogName, "FO4SF_MAP rt=" + Utility.GetCurrentRealTime() + " q=" + QuestLow() + " " + msg)
EndFunction

; Once every marker of this quest stood in the player's world at a full pass, a pass reads one of them, in turn, instead of
; all four reads a marker: they leave it when a save loads (a new session starts a full pass anyway) or a world is made
; again, and one found off starts a full pass. A marker refused this session counts as in place.
bool Function Probe(Actor player)
    int n = Markers.Length
    int tries = 0
    while tries < n
        int i = probeAt % n                                    ; a new build can list fewer markers
        probeAt = (i + 1) % n
        tries += 1
        ObjectReference m = Markers[i]
        if m != None && !refused[i]
            if player.GetDistance(m) > SameWorld
                return False
            endif
            float ex = m.GetPositionX() - (LocalX[i] + MergeOffsetX)
            float ey = m.GetPositionY() - (LocalY[i] + MergeOffsetY)
            float ez = m.GetPositionZ() - LocalZ[i]
            return !(ex * ex + ey * ey > Tolerance * Tolerance || ez * ez > ZTolerance * ZTolerance)
        endif
    endwhile
    return True
EndFunction

; What the first quest asks of every quest before a reload: done in this world (every marker in place at the last full
; pass, or the session's moves spent: nothing more moves then), and whether any went in after the player entered it.
bool Function Ready(WorldSpace w)
    return settledWorld == w || moves >= MaxMoves
EndFunction

bool Function IsLate()
    return late
EndFunction

; After a reload: the player entered the world again, with every marker already in it.
Function Reentered(WorldSpace w)
    seenWorld = w
    late = False
EndFunction

; The first quest only (HopMarker): once every quest is Ready in the player's world, which is ours (Border's), and some
; marker went in after the player entered it, HopDelay seconds after they did, out of combat and scenes and with the
; movement controls on, the player goes to the stop and comes back to the same spot behind a black screen, so the world
; loads again with the markers in it (the owner's trip to Cydonia and back did the same, 2026-10-31). The quests are this
; one and the ones after it (dotnet/MapMarkers numbers them from 0x800 up, with nothing else between).
Function Reload(Actor player, WorldSpace w)
    if HopMarker == None || hops >= HopLimit || w != ourWorld
        return
    endif
    bool anyLate = False
    int id = GetFormID()
    int k = 0
    FO4SF_MapMarkers q = self
    while q != None
        if !q.Ready(w)
            return
        endif
        if q.IsLate()
            anyLate = True
        endif
        k += 1
        q = Game.GetForm(id + k) as FO4SF_MapMarkers
    endwhile
    if !travelLogged
        travelLogged = True
        FastTravelLine("all " + k + " quests' markers in place or out of moves, some after the player came: " + anyLate)
    endif
    if !anyLate || Utility.GetCurrentRealTime() - enteredAt < HopDelay
        return
    endif
    if player.IsInCombat() || player.IsInScene() || !Game.IsMovementControlsEnabled() || player.IsDead() || player.GetSitState() != 0
        Release("the reload waits")
        if !waitLogged
            waitLogged = True
            Trace("reload waits: combat=" + player.IsInCombat() + " scene=" + player.IsInScene() + " movement=" + Game.IsMovementControlsEnabled() + " dead=" + player.IsDead() + " sit=" + player.GetSitState())
        endif
        return
    endif
    ObjectReference anchor = ResolveReturnAnchor()
    hops += 1
    if anchor == None || player.GetDistance(anchor) > SameWorld
        Trace("reload " + hops + " skipped: no non-marker return anchor in the player's world to come back by")
        Release("the reload was skipped")
        return
    endif
    Game.FadeOutGame(True, True, 0.0, 0.5, True)
    Utility.Wait(0.5)
    ; the player as they are now, with the screen black and just before the move: w was read when this pass began, and a
    ; load door or a fast travel can take them away while a pass runs (review of #624); the way back is read here, so it
    ; is a spot in w. A reload called off is not tried again: going indoors and out loads the world again anyway
    hopX = player.GetPositionX()
    hopY = player.GetPositionY()
    hopZ = player.GetPositionZ()
    hopA = player.GetAngleZ()
    if player.IsInInterior() || player.GetWorldSpace() != w || hopX < MinX || hopX > MaxX || hopY < MinY || hopY > MaxY
        holding = False
        Game.FadeOutGame(False, True, 0.0, 0.5, False)
        Trace("reload " + hops + " called off: the player went indoors, to another world or off the map")
        return
    endif
    hopWorld = w
    Trace("player_move by=mapmarkers_reload kind=MoveTo to=" + HopMarker + " from=" + hopX + " " + hopY + " " + hopZ)
    player.MoveTo(HopMarker)
    Trace("reload " + hops + ": out to " + HopMarker + " and back to " + hopX + " " + hopY + " " + hopZ + " in " + w)
    float waited = 0.0
    while !player.IsInInterior() && waited < HopWait
        Utility.Wait(0.25)
        waited += 0.25
    endwhile
    Trace("reload " + hops + ": at the stop=" + player.IsInInterior() + " cell=" + player.GetParentCell() + " after " + waited + " s")
    ComeBack(player)
    k = 0
    q = self
    while q != None                                           ; every quest: the player entered again
        q.Reentered(w)
        k += 1
        q = Game.GetForm(id + k) as FO4SF_MapMarkers
    endwhile
    enteredAt = Utility.GetCurrentRealTime()
    FastTravelLine("after reload " + hops)
EndFunction

ObjectReference Function ResolveReturnAnchor()
    if ReturnAnchor != None
        return ReturnAnchor
    endif
    return Game.GetFormFromFile(ReturnAnchorId, CorePlugin) as ObjectReference
EndFunction

; Back from the stop to where the reload began: MoveTo the non-marker return anchor (FO4Core_CommonwealthAnchor, never
; Markers[0] / Red Rocket) with the difference as the offset, twice at most; once outside with the 3D in, SetPosition
; there if the move landed more than 2 m off (a SetPosition in the MoveTo's own tick is ignored: FO4SF_NewGameQuest.psc
; FinishSurface), the facing back, and the screen in. Also from the first quest's next pass for a player still at the stop.
Function ComeBack(Actor player)
    if holding
        Trace("dark hold ends with the reload after " + (Utility.GetCurrentRealTime() - holdAt) + " s")
        holding = False                                       ; every way out of here fades in
    endif
    ObjectReference anchor = ResolveReturnAnchor()
    if anchor == None
        Trace("reload: no non-marker return anchor to come back by")
        Game.FadeOutGame(False, True, 0.0, 0.5, False)
        return
    endif
    float ax = anchor.GetPositionX()
    float ay = anchor.GetPositionY()
    float az = anchor.GetPositionZ()
    int tries = 0
    while player.IsInInterior() && tries < 2
        Trace("player_move by=mapmarkers_comeback kind=MoveTo to=" + anchor + " offset_to=" + hopX + " " + hopY + " " + hopZ + " try=" + tries)
        player.MoveTo(anchor, hopX - ax, hopY - ay, hopZ - az, False, False)
        tries += 1
        float gone = 0.0
        while player.IsInInterior() && gone < HopWait
            Utility.Wait(0.25)
            gone += 0.25
        endwhile
    endwhile
    if player.IsInInterior()
        Game.FadeOutGame(False, True, 0.0, 0.5, False)
        Trace("reload " + hops + ": still at the stop after " + tries + " moves back; the next pass tries again")
        return
    endif
    float loaded = 0.0
    while !player.Is3DLoaded() && loaded < HopWait
        Utility.Wait(0.25)
        loaded += 0.25
    endwhile
    Utility.Wait(0.5)
    ; the spot is one in hopWorld: if the trip made the world again (or a save made at the stop loads in a new launch,
    ; whose world is another instance), the anchor went back to its own world and the move lands by it there, which
    ; the spot would only send off by the merge offset, so only the same world is set
    WorldSpace back = player.GetWorldSpace()
    float dx = player.GetPositionX() - hopX
    float dy = player.GetPositionY() - hopY
    bool snapped = back == hopWorld && dx * dx + dy * dy > 4.0
    if snapped
        Trace("player_move by=mapmarkers_comeback kind=SetPosition to=" + hopX + " " + hopY + " " + hopZ)
        player.SetPosition(hopX, hopY, hopZ)
    endif
    player.SetAngle(0.0, 0.0, hopA)
    Game.FadeOutGame(False, True, 0.0, 0.5, False)
    Trace("reload " + hops + " back: moves=" + tries + " set=" + snapped + " pos=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ() + " world=" + back + " same=" + (back == hopWorld))
EndFunction

; The dark hold (HoldDark): the screen black from an arrival until the reload is back, so the map is never opened before.
Function SuppressArrivalDarkHold()
    suppressNextDarkHold = True
    if holding
        Release("story arrival suppressed dark hold")
    endif
    ArmArrivalSet()                                        ; the ride is about to move the player to the surface
EndFunction

; ---- the arrival set (trace-world lane, 13 Dec 2026) ----
; The new game's ride calls SuppressArrivalDarkHold on every quest just before it moves the player to the surface, and
; again before the way back from its hidden trip to the start room. That call is the signal: the first quest then
; watches, every ArrivalWatchInterval seconds, for the player to stand outdoors, and puts the two places the opening
; walks into (Sanctuary Hills, Red Rocket) at their spots in that world at once, before the ride's hidden trip lists the
; world's markers. Nothing is marked: they keep the "shown, not discovered" state the ride's map setup gave them, and
; the game discovers each by its own radius when the player walks up, with its own banner. Vault 111's marker is the
; new game's own business (its arrival hop places it); every other marker stays with Place.

Function ArmArrivalSet()
    if !SignalQuest() || (ArrivalSetIdA == 0 && ArrivalSetIdB == 0)
        return
    endif
    arrivalWatch = True
    arrivalWatchAt = Utility.GetCurrentRealTime()
    StartTimer(ArrivalWatchInterval, 2)
EndFunction

Function ArrivalWatchTick()
    if !arrivalWatch
        return
    endif
    float waited = Utility.GetCurrentRealTime() - arrivalWatchAt
    if waited < 0.0 || waited > ArrivalWatchSeconds
        arrivalWatch = False
        Trace("arrival set: watch ended, the player did not come outdoors in " + ArrivalWatchSeconds + " s")
        return
    endif
    ResolveArrivalSet()                                    ; while the ride still loads: the lookups are done by then
    Actor player = Game.GetPlayer()
    if player.IsInInterior() || player.GetWorldSpace() == None
        StartTimer(ArrivalWatchInterval, 2)
        return
    endif
    PlaceArrivalSet(player, waited)
    if arrivalRefused
        StartTimer(ArrivalWatchInterval, 2)                 ; the world was not ready to take one: tried again until the watch ends
        return
    endif
    arrivalWatch = False
EndFunction

Function ResolveArrivalSet()
{Where the two markers stand in Markers, looked up once per build (the core's markers come first, so this ends early).}
    if arrivalResolved
        return
    endif
    arrivalResolved = True
    arrivalIdxA = -1
    arrivalIdxB = -1
    int i = 0
    while i < Markers.Length && ((ArrivalSetIdA != 0 && arrivalIdxA < 0) || (ArrivalSetIdB != 0 && arrivalIdxB < 0))
        ObjectReference m = Markers[i]
        if m != None
            int low = m.GetFormID() % 16777216
            if low < 0
                low += 16777216
            endif
            if ArrivalSetIdA != 0 && low == ArrivalSetIdA
                arrivalIdxA = i
            elseif ArrivalSetIdB != 0 && low == ArrivalSetIdB
                arrivalIdxB = i
            endif
        endif
        i += 1
    endwhile
    Trace("arrival set: resolved a=" + arrivalIdxA + " b=" + arrivalIdxB + " of " + Markers.Length)
EndFunction

int Function PlaceArrivalSet(Actor player, float waited = -1.0)
{Puts the arrival set at its spots in the player's world now. Also for a caller that wants it done before its own next
 step (the new game's arrival hop may call it just before it leaves for the start room). Returns how many were moved.}
    if player == None || player.IsInInterior()
        return 0
    endif
    ResolveArrivalSet()
    arrivalRefused = False
    int moved = PlaceArrivalOne(player, arrivalIdxA) + PlaceArrivalOne(player, arrivalIdxB)
    int near = 0
    if !arrivalRefused && ArrivalNearRadius > 0.0 && SignalQuest()
        near = PlaceArrivalNearAll(player)
    endif
    Trace("arrival set: moved=" + moved + " refused=" + arrivalRefused + " waited=" + waited + " world=" + player.GetWorldSpace() + " player=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ() + " loaded=" + player.Is3DLoaded() + " near=" + near)
    return moved + near
EndFunction

int Function PlaceArrivalNearAll(Actor player)
{fix1, the first quest: after its two named markers, every quest of the plugin (this one and the ones after it) puts its
 markers near the opening walk into the player's world, so Concord and the Museum of Freedom are in it too when the
 ride's hidden trip lists the world's markers. Stops at once when the player has left (the trip began). Returns how many
 were moved; one summary line.}
    WorldSpace w = player.GetWorldSpace()
    float t0 = Utility.GetCurrentRealTime()
    int total = 0
    int id = GetFormID()
    int k = 0
    bool stopped = False
    FO4SF_MapMarkers q = Self
    while q != None && k < 64 && !stopped
        int got = q.PlaceArrivalNear(player, w, ArrivalNearX, ArrivalNearY, ArrivalNearRadius, ArrivalLeaveId)
        if got < 0
            stopped = True
        else
            total += got
        endif
        k += 1
        q = Game.GetForm(id + k) as FO4SF_MapMarkers
    endwhile
    Trace("arrival near: moved=" + total + " quests=" + k + " stopped=" + stopped + " radius=" + ArrivalNearRadius + " centre=" + ArrivalNearX + " " + ArrivalNearY + " took_s=" + (Utility.GetCurrentRealTime() - t0))
    return total
EndFunction

int Function PlaceArrivalNear(Actor player, WorldSpace w, float cx, float cy, float radius, int leaveId)
{One quest's share. Only a map marker (never the landing spot's pad, trigger or heading), never leaveId, and only one that
 is not in the player's world yet: a marker already in it is Place's business. The player is read again before every
 move; -1 when they went indoors or to another world (the caller stops), else how many were moved.}
    int moved = 0
    int i = 0
    while i < Markers.Length
        float x = LocalX[i] + MergeOffsetX
        float y = LocalY[i] + MergeOffsetY
        float dx = x - cx
        float dy = y - cy
        ObjectReference m = Markers[i]
        if m != None && dx * dx + dy * dy <= radius * radius && !IsRefused(i) && IsMapMarkerEntry(i)
            if player.IsInInterior() || player.GetWorldSpace() != w
                Trace("arrival near: stopped at " + i + " after " + moved + " moves: the player went indoors or to another world")
                return -1
            endif
            if player.GetDistance(m) > SameWorld              ; float max: not in this world yet
                int low = m.GetFormID() % 16777216
                if low < 0
                    low += 16777216
                endif
                if leaveId == 0 || low != leaveId
                    float z = LocalZ[i]
                    m.Enable(False)
                    m.MoveTo(player, x - player.GetPositionX(), y - player.GetPositionY(), z - player.GetPositionZ(), False, False)
                    if player.GetDistance(m) > SameWorld
                        Trace("arrival near: " + i + " refused, still in its own world after the move")
                    else
                        m.SetPosition(x, y, z)
                        moved += 1
                        Trace("arrival near: moved " + i + " to " + x + " " + y + " " + z)
                    endif
                endif
            endif
        endif
        i += 1
    endwhile
    return moved
EndFunction

bool Function IsRefused(int i)
    return refused != None && i < refused.Length && refused[i]
EndFunction

int Function LandingAt()
{Where the landing spot's pad stands in Markers (it is fourth from the end of the one quest that lists the landing spot:
 pad, trigger, marker, heading), -1 when this quest lists none. Looked up once a session.}
    if !landingLooked
        landingLooked = True
        landingAt = -1
        int i = Markers.Length - 4
        if i >= 0
            ObjectReference pad = Markers[i]
            if pad != None && pad.GetBaseObject() == Game.GetForm(LandingPadID)
                landingAt = i
            endif
        endif
    endif
    return landingAt
EndFunction

bool Function IsMapMarkerEntry(int i)
{False for the landing spot's pad, trigger and heading: they are in the list to be moved with it, and are not map markers.}
    int at = LandingAt()
    return at < 0 || i < at || i == at + 2
EndFunction

bool Function LoadDoorBusy()
{True while a load door of ours is moving the player (FO4SF_LoadDoorQuest.IsBusy, by name: no compile-time tie).}
    if !loadDoorLooked
        loadDoorLooked = True
        loadDoorCtl = None
        if Game.IsPluginInstalled(LoadDoorPlugin)
            Form f = Game.GetFormFromFile(LoadDoorQuestId, LoadDoorPlugin)
            if f != None
                loadDoorCtl = f.CastAs("FO4SF_LoadDoorQuest")
            endif
        endif
    endif
    if loadDoorCtl == None
        return False
    endif
    return loadDoorCtl.CallFunction("IsBusy", new Var[0]) as bool
EndFunction

bool Function ArrivalDefers()
{fix1: True while the new game's ride is between the lift's start and its confirmed landing (its quest stage, which it
 already sets: ArrivalStageFrom up to ArrivalStageDone), so Place's general pass moves nothing in then. A hold with its own
 safety timer: ArrivalDeferMax seconds after the first deferred pass Place goes on whatever the stage says. One line
 when it starts and one when it ends, with the reason.}
    if deferDone || ArrivalDeferMax <= 0.0
        return False
    endif
    if !newGameLooked
        newGameLooked = True
        newGameQuest = None
        if Game.IsPluginInstalled(NewGamePlugin)
            newGameQuest = Game.GetFormFromFile(NewGameQuestId, NewGamePlugin) as Quest
        endif
    endif
    if newGameQuest == None
        deferDone = True
        return False
    endif
    int st = newGameQuest.GetStage()
    float now = Utility.GetCurrentRealTime()
    if st >= ArrivalStageFrom && st < ArrivalStageDone
        if !deferring || now < deferAt                         ; first deferred pass, or a new launch's clock
            if !deferring
                Trace("place deferred: new game arrival stage=" + st + ", until stage " + ArrivalStageDone + " or " + ArrivalDeferMax + " s")
            endif
            deferring = True
            deferAt = now
        endif
        if now - deferAt <= ArrivalDeferMax
            return True
        endif
        deferring = False
        deferDone = True
        Trace("place resumes: why=safety_timer after_s=" + (now - deferAt) + " new game stage=" + st)
        return False
    endif
    if deferring
        deferring = False
        Trace("place resumes: why=stage after_s=" + (now - deferAt) + " new game stage=" + st)
    endif
    if st >= ArrivalStageDone
        deferDone = True
    endif
    return False
EndFunction

int Function PlaceArrivalOne(Actor player, int i)
{One marker of the arrival set, by Place's own rule (enabled, MoveTo onto the player with the difference as the offset,
 then the spot itself), outside the move budget and without the "came in late" note: it is in before the world's
 markers are listed. A marker already at its spot in this world is left alone.}
    if i < 0 || i >= Markers.Length
        return 0
    endif
    ObjectReference m = Markers[i]
    if m == None
        return 0
    endif
    float x = LocalX[i] + MergeOffsetX
    float y = LocalY[i] + MergeOffsetY
    float z = LocalZ[i]
    float before = player.GetDistance(m)                    ; float max: another world
    if before <= SameWorld
        float ex = m.GetPositionX() - x
        float ey = m.GetPositionY() - y
        float ez = m.GetPositionZ() - z
        if !(ex * ex + ey * ey > Tolerance * Tolerance || ez * ez > ZTolerance * ZTolerance)
            Trace("arrival set: " + i + " already at its spot d=" + before)
            return 0
        endif
    endif
    float px = player.GetPositionX()
    float py = player.GetPositionY()
    float pz = player.GetPositionZ()
    m.Enable(False)
    m.MoveTo(player, x - px, y - py, z - pz, False, False)
    float d = player.GetDistance(m)
    if d > SameWorld
        arrivalRefused = True
        Trace("arrival set: " + i + " refused, still in its own world after the move")
        return 0
    endif
    m.SetPosition(x, y, z)
    Trace("arrival set: moved " + i + " to " + x + " " + y + " " + z + " before=" + before + " d=" + d + " visible=" + m.IsMapMarkerVisible())
    return 1
EndFunction

Function Hold()
    heldEntry = True
    holding = True
    holdAt = Utility.GetCurrentRealTime()
    Game.FadeOutGame(True, True, 0.0, 0.5, True)
    Trace("dark hold: markers coming in " + (holdAt - enteredAt) + " s after the player entered the world")
EndFunction

; A hold ends with the reload (ComeBack), or here: past HoldMax seconds, off the map or out of our world (no reload
; comes there), and whenever the reload would wait: in a fight, dead, seated, in a scene or without movement controls.
Function HoldCheck(Actor player, bool ours)
    float held = Utility.GetCurrentRealTime() - holdAt
    if held > HoldMax
        Release("no reload after " + held + " s")
    elseif !ours
        Release("the player left the map or our world")
    elseif player.IsInCombat() || player.IsDead() || player.IsInScene() || player.GetSitState() != 0 || !Game.IsMovementControlsEnabled()
        Release("combat=" + player.IsInCombat() + " dead=" + player.IsDead() + " scene=" + player.IsInScene() + " sit=" + player.GetSitState() + " movement=" + Game.IsMovementControlsEnabled())
    endif
EndFunction

Function Release(string why)
    if holding
        holding = False
        Game.FadeOutGame(False, True, 0.0, 0.5, False)
        Trace("dark hold released: " + why)
    endif
EndFunction

; What the map and fast travel go by (owner, 2026-10-31: nothing on the map, no fast travel to it): the game's two
; switches, and the quest's first marker's own state.
Function FastTravelLine(string when)
    ObjectReference m = None
    if Markers.Length > 0
        m = Markers[0]
    endif
    if m == None
        return
    endif
    Trace("fast travel, " + when + ": enabled=" + Game.IsFastTravelEnabled() + " controls=" + Game.IsFastTravelControlsEnabled() + " marker 0 visible=" + m.IsMapMarkerVisible() + " can=" + m.CanFastTravelToMarker())
EndFunction

int Function PrepareKnownUndiscoveredSingle()
    int count = 0
    int skipped = 0
    int i = 0
    while i < Markers.Length
        ObjectReference m = Markers[i]
        if m != None
            if IsMapMarkerEntry(i)
                if m.IsDisabled()
                    m.Enable(False)
                endif
                count += 1                                    ; fix3b: enabled only, never added to the map here
            else
                skipped += 1                                  ; fix1: the landing spot's pad, trigger, heading
            endif
        endif
        i += 1
    endwhile
    if skipped > 0
        Trace("prepare: skipped " + skipped + " landing references that are not map markers (pad at " + LandingAt() + ")")
    endif
    return count
EndFunction

int Function PrepareKnownUndiscoveredAll()
    float t0 = Utility.GetCurrentRealTime()
    int total = 0
    int id = GetFormID()
    FO4SF_MapMarkers q = Self
    int k = 0
    while q != None && k < 64
        total += q.PrepareKnownUndiscoveredSingle()
        k += 1
        q = Game.GetForm(id + k) as FO4SF_MapMarkers
    endwhile
    float elapsed = Utility.GetCurrentRealTime() - t0
    Debug.OpenUserLog(LogName)
    Trace("prepare_all done count=" + total + " elapsed=" + elapsed)
    return total
EndFunction

bool Function DiscoverSingleMarker(ObjectReference target)
    if target == None
        return false
    endif
    target.Enable(False)
    target.SetMarkerDiscovered()
    return true
EndFunction

bool Function DiscoverSingleMarkerSilent(ObjectReference target, string method = "add_to_map")
    {Discover target silently: "add_to_map" uses AddToMap(True) so no discovery banner pops; "during_fade" uses SetMarkerDiscovered() under screen fade.}
    if target == None
        return false
    endif
    target.Enable(False)
    if method == "add_to_map"
        target.AddToMap(True)
    else
        target.SetMarkerDiscovered()
    endif
    return true
EndFunction

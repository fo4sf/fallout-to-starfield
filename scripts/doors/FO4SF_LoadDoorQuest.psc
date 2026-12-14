Scriptname FO4SF_LoadDoorQuest extends Quest
{StartGameEnabled load-door controller quest for FO4SF_ConfirmedLoadDoor (P1 v2 cold-reload fix).

Why a Quest owns the active MoveTo + StartTimer loop:
  When saving inside an interior cell, quitting, relaunching, and activating an exterior-bound
  ("out") load door, an ObjectReference script on the interior door can lose timer state or keep
  stale busy flags while the interior cell unloads. Hosting the transition loop on a persistent
  StartGameEnabled Quest keeps timers alive across interior unload, hooks Actor.OnPlayerLoadGame to
  cancel stale timers and reset busy/inFlight on reload, and prioritizes persistent surface anchor
  ExitAnchorPlugin:ExitAnchorId with an immediate 1.5 s retry anchor if still inside.}

string Property ExitAnchorPlugin = "" Auto
{Primary persistent exterior anchor plugin for "out" transitions (populated by builder from load_doors.json).}

int Property ExitAnchorId = 0 Auto
{Primary persistent exterior surface anchor FormID (populated by builder from load_doors.json).}

string Property SecondaryExitAnchorPlugin = "" Auto
{Secondary persistent exterior anchor plugin used on 1.5 s retry when needed (populated by builder from load_doors.json).}

int Property SecondaryExitAnchorId = 0 Auto
{Secondary persistent exterior surface anchor FormID (populated by builder from load_doors.json).}

float Property OutRetryAfterSeconds = 1.5 Auto
{For "out" transitions still inside the interior after MoveTo, immediately try retry anchor after this delay.}

bool Property EnableLog = true Auto
string Property LogName = "fo4sf_loaddoor" Auto

; DON'T REPEAT (fix1, after the owner's run of 13 Dec 2026, 18:03). Every exit showed three loading-menu cycles: the move
; to the anchor, the SetPosition to the door's spot, and a third one second later, most likely the SetAngle that followed
; (a SetPosition plus SetAngle on the player for a 45 cm step made a loading screen at Codsworth too). The anchor's own
; rotation is what the first move gives the player, so the turn is skipped when the player already faces the wanted way.
; And: the player was once moved into the museum with no door line at all, so every move, every loading menu and every
; location change of the player now gets one line here, with the step it belongs to.
float Property HeadingTolerance = 2.0 Auto
{Degrees: the player is turned after the move only when their heading is farther than this from the door's.}
float Property DoorExplainsSeconds = 10.0 Auto
{A loading menu or location change this soon after a transition ended still counts as the door's (by_door=true).}
float Property BusyMaxSeconds = 20.0 Auto
{Safety: IsBusy answers false once a transition is older than this, whatever its flags say.}

int TIMER_ARRIVAL = 1
bool initialized = false
bool busy = false
bool inFlight = false
bool settlePending = false
bool activeIsOut = false
bool activeUseDestPos = false
bool activeRequireCoreCell = true
int activeAttempt = 0
int activeMaxTries = 3
int activeWaitStep = 0
int activeMaxWaitSteps = 40
float activeTx = 0.0
float activeTy = 0.0
float activeTz = 0.0
float activeHeading = 0.0
float activePosTolSq = 25.0
float activeFallDrop = 6.0
float activeWaitStepSec = 0.25
float activeSettleSec = 0.35
float attemptStartedAt = 0.0
ObjectReference activeDoor = None
ObjectReference activeAnchor = None
Cell activeBeforeCell = None
Cell activeAnchorCell = None
string activeTargetPlugin = ""
int activeTargetFormId = 0
string activeFallbackPlugin = ""
int activeFallbackFormId = 0
string activeDirection = "in"
string activeDoorTag = "museum_door"
string lastReason = ""
Actor registeredPlayer = None
; fix1: "" / 0 are the safe states (a save from before these brings them in unset)
string activeStep = ""
float lastDoorEndAt = 0.0
string lastDoorTag = ""
bool stepOneLogged = false

Event OnInit()
    EnsureInitialized()
EndEvent

Event OnQuestInit()
    EnsureInitialized()
EndEvent

Event OnQuestStarted()
    EnsureInitialized()
EndEvent

Function EnsureInitialized()
    if !IsRunning()
        StartNoWait()
    endif
    RegisterLoadGameEvent()
    if !initialized
        initialized = true
        Actor player = Game.GetPlayer()
        Cell curCell = None
        if player != None
            curCell = player.GetParentCell()
        endif
        Log("FO4SF_LOADDOOR quest_init cell=" + curCell + " exit_plugin=" + ExitAnchorPlugin + " exit_anchor=" + ExitAnchorId + " secondary_plugin=" + SecondaryExitAnchorPlugin + " secondary_anchor=" + SecondaryExitAnchorId)
    endif
EndFunction

Function RegisterLoadGameEvent()
    Actor player = Game.GetPlayer()
    if player == None
        return
    endif
    if registeredPlayer != player
        registeredPlayer = player
        RegisterForRemoteEvent(player, "OnPlayerLoadGame")
        RegisterForRemoteEvent(player, "OnLocationChange")
        RegisterForMenuOpenCloseEvent("LoadingMenu")
    endif
EndFunction

Event Actor.OnLocationChange(Actor akSender, Location akOldLoc, Location akNewLoc)
    LogPlayerState("player_location_change old=" + akOldLoc + " new=" + akNewLoc)
EndEvent

Event OnMenuOpenCloseEvent(string asMenuName, bool abOpening)
    if asMenuName == "LoadingMenu"
        if abOpening
            LogPlayerState("loading_menu opened")
        else
            LogPlayerState("loading_menu closed")
        endif
    endif
EndEvent

; fix1: one line per loading menu and per location change of the player, with the door step it falls in. by_door=false
; names a move no door of ours made (13 Dec 18:13:53: into the museum, one loading screen, no door line).
Function LogPlayerState(string head)
    float now = Utility.GetCurrentRealTime()
    string step = activeStep
    bool wasBusy = busy
    float since = -1.0
    if lastDoorEndAt > 0.0 && now >= lastDoorEndAt
        since = now - lastDoorEndAt
    endif
    bool byDoor = wasBusy || (since >= 0.0 && since < DoorExplainsSeconds)
    Actor player = Game.GetPlayer()
    string where = "player=None"
    if player != None
        where = "interior=" + player.IsInInterior() + " cell=" + player.GetParentCell() + " pos=" + FormatPos(player) + " in_scene=" + player.IsInScene()
    endif
    Log("FO4SF_LOADDOOR " + head + " rt=" + now + " by_door=" + byDoor + " busy=" + wasBusy + " tag=" + activeDoorTag + " step=" + step + " since_door_s=" + since + " last_tag=" + lastDoorTag + " " + where)
EndFunction

; For other scripts (FO4SF_MapMarkers.Border): a door is moving the player now. Never true past BusyMaxSeconds.
bool Function IsBusy()
    if !busy
        return false
    endif
    float now = Utility.GetCurrentRealTime()
    if attemptStartedAt > 0.0 && now >= attemptStartedAt && (now - attemptStartedAt) >= BusyMaxSeconds
        return false
    endif
    return true
EndFunction

; The smaller angle between two headings, 0 to 180 degrees (for any two headings the game reads: each within one turn).
; No loop, no comment block in braces: the older tests' own small translators read every function of this script.
float Function HeadingOff(float have, float want)
    float d = have - want
    if d < 0.0
        d = -d
    endif
    if d >= 360.0
        d -= 360.0
    endif
    if d > 180.0
        d = 360.0 - d
    endif
    return d
EndFunction

; fix1: the second step of a door with its own arrival spot. SetPosition there; the turn (SetAngle) only when the player
; does not already face the door's heading within HeadingTolerance: the first move matched the anchor's rotation, and each
; of these calls on the player is a loading-menu cycle. One line before each move and one after with what each took.
Function ShiftToDestination(Actor player)
    float t0 = Utility.GetCurrentRealTime()
    if activeIsOut
        FO4SF_Placement.HoldPlainBlackFrame()
    endif
    activeStep = "set_position"
    Log("FO4SF_LOADDOOR player_move by=loaddoor kind=SetPosition tag=" + activeDoorTag + " dir=" + activeDirection + " step=set_position from=" + FormatPos(player) + " to=" + activeTx + " " + activeTy + " " + activeTz + " rt=" + t0)
    player.SetPosition(activeTx, activeTy, activeTz)
    float t1 = Utility.GetCurrentRealTime()
    float have = player.GetAngleZ()
    float off = HeadingOff(have, activeHeading)
    bool turn = off > HeadingTolerance
    if turn
        activeStep = "set_angle"
        Log("FO4SF_LOADDOOR player_move by=loaddoor kind=SetAngle tag=" + activeDoorTag + " dir=" + activeDirection + " step=set_angle have=" + have + " want=" + activeHeading + " rt=" + t1)
        player.SetAngle(0.0, 0.0, activeHeading)
    endif
    float t2 = Utility.GetCurrentRealTime()
    if activeIsOut
        Log("place move=loaddoor_" + activeDoorTag + " target=" + activeTx + " " + activeTy + " " + activeTz + " frame=merged inside_footprint=" + FO4SF_Placement.IsInsideMergedFootprint(activeTx, activeTy) + " cell=" + player.GetParentCell())
    endif
    Log("FO4SF_LOADDOOR shift tag=" + activeDoorTag + " dir=" + activeDirection + " set_position_s=" + (t1 - t0) + " set_angle=" + turn + " heading_was=" + have + " heading_want=" + activeHeading + " off_deg=" + off + " set_angle_s=" + (t2 - t1))
    activeStep = "settle"
EndFunction

Event Actor.OnPlayerLoadGame(Actor akSender)
    ResetAfterReload(akSender)
EndEvent

Function ResetAfterReload(Actor player)
    CancelTimer(TIMER_ARRIVAL)
    if activeDoor != None
        FO4SF_ConfirmedLoadDoor prevDoor = activeDoor as FO4SF_ConfirmedLoadDoor
        if prevDoor != None
            prevDoor.ResetOnReload()
        endif
    endif
    busy = false
    inFlight = false
    settlePending = false
    activeDoor = None
    activeAnchor = None
    activeBeforeCell = None
    activeAnchorCell = None
    activeAttempt = 0
    activeWaitStep = 0
    attemptStartedAt = 0.0
    lastReason = ""
    registeredPlayer = None
    RegisterLoadGameEvent()

    Actor curPlayer = player
    if curPlayer == None
        curPlayer = Game.GetPlayer()
    endif
    Cell curCell = None
    bool isInt = false
    if curPlayer != None
        curCell = curPlayer.GetParentCell()
        isInt = curPlayer.IsInInterior()
    endif
    Log("FO4SF_LOADDOOR reload_ready cell=" + curCell + " interior=" + isInt)
EndFunction

bool Function BeginDoorTransition(ObjectReference doorRef, Actor player, ObjectReference explicitAnchor, string tgtPlugin, int tgtFormId, string fbPlugin, int fbFormId, string dirStr, string doorTag, bool useDestPos, float tx, float ty, float tz, float headingDeg, bool reqCoreCell, float posTolSq, float fallDrop, int maxRetries, float waitStepSec, int maxWaitSteps, float settleSec)
    EnsureInitialized()
    if player == None
        return false
    endif
    if busy
        float nowCheck = Utility.GetCurrentRealTime()
        if attemptStartedAt > 0.0 && (nowCheck - attemptStartedAt) >= 15.0
            Log("FO4SF_LOADDOOR controller_watchdog_reset tag=" + activeDoorTag + " new_tag=" + doorTag)
            ClearState(false, "controller_watchdog_reset")
        else
            Log("FO4SF_LOADDOOR ignored tag=" + doorTag + " dir=" + dirStr + " reason=controller_busy active_tag=" + activeDoorTag)
            return false
        endif
    endif

    bool isOut = (dirStr == "out" || dirStr == "OUT" || dirStr == "Out")
    activeDoor = doorRef
    activeTargetPlugin = tgtPlugin
    activeTargetFormId = tgtFormId
    activeFallbackPlugin = fbPlugin
    activeFallbackFormId = fbFormId
    activeDirection = dirStr
    activeDoorTag = doorTag
    activeIsOut = isOut
    activeUseDestPos = useDestPos
    activeTx = tx
    activeTy = ty
    activeTz = tz
    activeHeading = headingDeg
    activeRequireCoreCell = reqCoreCell
    activePosTolSq = posTolSq
    activeFallDrop = fallDrop
    activeMaxTries = maxRetries
    if activeMaxTries < 1
        activeMaxTries = 1
    endif
    activeWaitStepSec = waitStepSec
    if activeWaitStepSec <= 0.05
        activeWaitStepSec = 0.25
    endif
    activeMaxWaitSteps = maxWaitSteps
    if activeMaxWaitSteps < 1
        activeMaxWaitSteps = 1
    endif
    activeSettleSec = settleSec
    if activeSettleSec <= 0.0
        activeSettleSec = 0.1
    endif

    ObjectReference anchor = ResolvePrimaryAnchor(explicitAnchor, isOut, tgtPlugin, tgtFormId, fbPlugin, fbFormId)
    if anchor == None
        Log("FO4SF_LOADDOOR failed tag=" + doorTag + " dir=" + dirStr + " attempts=0 reason=anchor_missing plugin=" + tgtPlugin + " formid=" + tgtFormId)
        ClearState(false, "anchor_missing")
        return false
    endif

    busy = true
    inFlight = true
    settlePending = false
    activeBeforeCell = player.GetParentCell()
    activeAnchor = anchor
    activeAnchorCell = anchor.GetParentCell()
    activeAttempt = 1
    activeWaitStep = 0
    attemptStartedAt = Utility.GetCurrentRealTime()
    lastReason = ""
    activeStep = "moveto_anchor"
    stepOneLogged = false
    Log("FO4SF_LOADDOOR player_move by=loaddoor kind=MoveTo tag=" + activeDoorTag + " dir=" + activeDirection + " step=moveto_anchor anchor=" + activeAnchor + " anchor_heading=" + activeAnchor.GetAngleZ() + " want_heading=" + activeHeading + " use_dest_pos=" + activeUseDestPos + " rt=" + attemptStartedAt)

    if isOut
        bool moveOk = FO4SF_Placement.MovePlayerToExteriorAnchor(player, activeAnchor, "loaddoor_" + activeDoorTag, LogName, true)
        if !moveOk
            FinishFailed(player, "anchor_inside_footprint")
            return false
        endif
    else
        player.MoveTo(activeAnchor, 0.0, 0.0, 0.0, True, False)
    endif
    StartTimer(activeWaitStepSec, TIMER_ARRIVAL)
    return true
EndFunction

Event OnTimer(int aiTimerID)
    if aiTimerID != TIMER_ARRIVAL || !inFlight
        return
    endif

    Actor player = Game.GetPlayer()
    if player == None || activeAnchor == None
        FinishFailed(player, "player_or_anchor_lost")
        return
    endif

    float nowRt = Utility.GetCurrentRealTime()
    if attemptStartedAt <= 0.0 || nowRt < attemptStartedAt
        attemptStartedAt = nowRt
    endif
    float elapsed = nowRt - attemptStartedAt

    if !settlePending
        bool ready = IsTransitionReady(player, activeBeforeCell, activeAnchorCell, activeIsOut)
        if !ready
            if activeIsOut && player.IsInInterior() && elapsed >= OutRetryAfterSeconds && activeAttempt < activeMaxTries
                lastReason = "still_interior_1p5s"
                Log("FO4SF_LOADDOOR retry tag=" + activeDoorTag + " dir=" + activeDirection + " attempt=" + activeAttempt + "/" + activeMaxTries + " reason=still_interior_fast elapsed=" + elapsed + " cell=" + player.GetParentCell() + " pos=" + FormatPos(player))
                AdvanceAttemptAndRetryMove(player)
                return
            endif
            activeWaitStep += 1
            if activeWaitStep < activeMaxWaitSteps
                StartTimer(activeWaitStepSec, TIMER_ARRIVAL)
                return
            endif
        else
            if !stepOneLogged
                stepOneLogged = true
                Log("FO4SF_LOADDOOR step1_arrived tag=" + activeDoorTag + " dir=" + activeDirection + " waited_s=" + elapsed + " cell=" + player.GetParentCell() + " pos=" + FormatPos(player) + " heading=" + player.GetAngleZ())
            endif
            if activeUseDestPos
                ShiftToDestination(player)
                settlePending = true
                StartTimer(activeSettleSec, TIMER_ARRIVAL)
                return
            endif
        endif
    endif
    activeStep = "confirm"

    bool confirmed = ConfirmLanding(player, activeAnchor, activeAnchorCell, activeIsOut, activeTx, activeTy, activeTz)
    if confirmed
        bool coreCell = IsCoreCellMatch(player.GetParentCell(), activeAnchor)
        if activeIsOut
            FO4SF_Placement.EndHeldTransferFade(0.35)
        endif
        Log("FO4SF_LOADDOOR confirmed tag=" + activeDoorTag + " dir=" + activeDirection + " attempts=" + activeAttempt + " core_cell=" + coreCell + " cell=" + player.GetParentCell() + " world=" + player.GetWorldSpace() + " pos=" + FormatPos(player) + " heading=" + activeHeading)
        ClearState(true, "")
        return
    endif

    Log("FO4SF_LOADDOOR retry tag=" + activeDoorTag + " dir=" + activeDirection + " attempt=" + activeAttempt + "/" + activeMaxTries + " reason=" + lastReason + " cell=" + player.GetParentCell() + " pos=" + FormatPos(player))
    if activeAttempt >= activeMaxTries
        FinishFailed(player, lastReason)
        return
    endif

    AdvanceAttemptAndRetryMove(player)
EndEvent

Function AdvanceAttemptAndRetryMove(Actor player)
    activeAttempt += 1
    activeWaitStep = 0
    settlePending = false
    attemptStartedAt = Utility.GetCurrentRealTime()
    if NeedsMoveTo(player, activeAnchorCell, activeIsOut)
        ObjectReference retryAnchor = ResolveRetryAnchor(activeAnchor, activeIsOut, activeTargetPlugin, activeTargetFormId, activeFallbackPlugin, activeFallbackFormId)
        if retryAnchor != None
            activeAnchor = retryAnchor
            activeAnchorCell = retryAnchor.GetParentCell()
        endif
        activeStep = "retry_moveto_anchor"
        stepOneLogged = false
        Log("FO4SF_LOADDOOR player_move by=loaddoor kind=MoveTo tag=" + activeDoorTag + " dir=" + activeDirection + " step=retry_moveto_anchor anchor=" + activeAnchor + " attempt=" + activeAttempt + " rt=" + attemptStartedAt)
        if activeIsOut
            bool retryMoveOk = FO4SF_Placement.MovePlayerToExteriorAnchor(player, activeAnchor, "loaddoor_" + activeDoorTag, LogName, true)
            if !retryMoveOk
                FinishFailed(player, "anchor_inside_footprint")
                return
            endif
        else
            player.MoveTo(activeAnchor, 0.0, 0.0, 0.0, True, False)
        endif
    endif
    StartTimer(activeWaitStepSec, TIMER_ARRIVAL)
EndFunction

Function FinishFailed(Actor player, string reason)
    if player != None
        Log("FO4SF_LOADDOOR failed tag=" + activeDoorTag + " dir=" + activeDirection + " attempts=" + activeAttempt + " reason=" + reason + " cell=" + player.GetParentCell() + " world=" + player.GetWorldSpace() + " pos=" + FormatPos(player))
    else
        Log("FO4SF_LOADDOOR failed tag=" + activeDoorTag + " dir=" + activeDirection + " attempts=" + activeAttempt + " reason=" + reason)
    endif
    ClearState(false, reason)
EndFunction

Function ClearState(bool ok, string reason)
    CancelTimer(TIMER_ARRIVAL)
    ObjectReference doorRef = activeDoor
    if busy
        lastDoorEndAt = Utility.GetCurrentRealTime()
        lastDoorTag = activeDoorTag
    endif
    activeStep = ""
    busy = false
    inFlight = false
    settlePending = false
    activeDoor = None
    activeAnchor = None
    activeBeforeCell = None
    activeAnchorCell = None
    attemptStartedAt = 0.0
    if doorRef != None
        FO4SF_ConfirmedLoadDoor loadDoor = doorRef as FO4SF_ConfirmedLoadDoor
        if loadDoor != None
            loadDoor.NotifyControllerComplete(ok, reason)
        endif
    endif
EndFunction

ObjectReference Function ResolvePrimaryAnchor(ObjectReference explicitAnchor, bool isOut, string tgtPlugin, int tgtFormId, string fbPlugin, int fbFormId)
    if isOut
        ; Cold-reload fix: prioritize persistent ExitAnchorId first for exterior transitions.
        if ExitAnchorPlugin != "" && ExitAnchorId > 0
            ObjectReference exitRef = Game.GetFormFromFile(ExitAnchorId, ExitAnchorPlugin) as ObjectReference
            if exitRef != None
                return exitRef
            endif
        endif
    endif
    if explicitAnchor != None
        return explicitAnchor
    endif
    if tgtPlugin != "" && tgtFormId > 0
        ObjectReference primary = Game.GetFormFromFile(tgtFormId, tgtPlugin) as ObjectReference
        if primary != None
            return primary
        endif
    endif
    if fbPlugin != "" && fbFormId > 0
        ObjectReference fb = Game.GetFormFromFile(fbFormId, fbPlugin) as ObjectReference
        if fb != None
            return fb
        endif
    endif
    return None
EndFunction

ObjectReference Function ResolveRetryAnchor(ObjectReference currentAnchor, bool isOut, string tgtPlugin, int tgtFormId, string fbPlugin, int fbFormId)
    if isOut
        if SecondaryExitAnchorPlugin != "" && SecondaryExitAnchorId > 0
            ObjectReference sec = Game.GetFormFromFile(SecondaryExitAnchorId, SecondaryExitAnchorPlugin) as ObjectReference
            if sec != None && sec != currentAnchor
                return sec
            endif
        endif
        if fbPlugin != "" && fbFormId > 0
            ObjectReference fb = Game.GetFormFromFile(fbFormId, fbPlugin) as ObjectReference
            if fb != None && fb != currentAnchor
                return fb
            endif
        endif
        if tgtPlugin != "" && tgtFormId > 0
            ObjectReference tgt = Game.GetFormFromFile(tgtFormId, tgtPlugin) as ObjectReference
            if tgt != None && tgt != currentAnchor
                return tgt
            endif
        endif
        if ExitAnchorPlugin != "" && ExitAnchorId > 0
            ObjectReference ex = Game.GetFormFromFile(ExitAnchorId, ExitAnchorPlugin) as ObjectReference
            if ex != None
                return ex
            endif
        endif
    endif
    if fbPlugin != "" && fbFormId > 0
        ObjectReference fbIn = Game.GetFormFromFile(fbFormId, fbPlugin) as ObjectReference
        if fbIn != None
            return fbIn
        endif
    endif
    if tgtPlugin != "" && tgtFormId > 0
        ObjectReference priIn = Game.GetFormFromFile(tgtFormId, tgtPlugin) as ObjectReference
        if priIn != None
            return priIn
        endif
    endif
    return currentAnchor
EndFunction

bool Function IsTransitionReady(Actor player, Cell beforeCell, Cell anchorCell, bool isOut)
    bool stateOk = false
    if isOut
        stateOk = !player.IsInInterior()
    else
        stateOk = player.IsInInterior()
    endif
    if !stateOk || !player.Is3DLoaded()
        return false
    endif
    if isOut
        return true
    endif
    Cell curCell = player.GetParentCell()
    return (anchorCell != None && curCell == anchorCell) || (anchorCell == None && curCell != beforeCell)
EndFunction

bool Function NeedsMoveTo(Actor player, Cell anchorCell, bool isOut)
    if isOut
        return player.IsInInterior()
    endif
    if !player.IsInInterior()
        return true
    endif
    if anchorCell != None && player.GetParentCell() != anchorCell
        return true
    endif
    return false
EndFunction

bool Function ConfirmLanding(Actor player, ObjectReference anchor, Cell anchorCell, bool isOut, float tx, float ty, float tz)
    if isOut
        if player.IsInInterior()
            lastReason = "still_interior"
            return false
        endif
    else
        if !player.IsInInterior()
            lastReason = "still_exterior"
            return false
        endif
    endif

    if !player.Is3DLoaded()
        lastReason = "not_3d_loaded"
        return false
    endif

    Cell afterCell = player.GetParentCell()
    if afterCell == None
        lastReason = "cell_unavailable"
        return false
    endif

    if isOut
        WorldSpace afterWorld = player.GetWorldSpace()
        if afterWorld == None
            lastReason = "world_unavailable"
            return false
        endif
        if activeRequireCoreCell && !IsCoreCellMatch(afterCell, anchor)
            lastReason = "surface_cell_not_core"
            return false
        endif
    else
        if anchorCell != None && afterCell != anchorCell
            lastReason = "interior_cell_mismatch"
            return false
        endif
    endif

    if activeUseDestPos
        float dx = player.GetPositionX() - tx
        float dy = player.GetPositionY() - ty
        float dz = player.GetPositionZ() - tz
        bool posOk = (dx * dx + dy * dy <= activePosTolSq) && (dz > -activeFallDrop) && (dz < 3.0)
        if !posOk
            lastReason = "position_not_confirmed"
            return false
        endif
    endif

    return true
EndFunction

bool Function IsCoreCellMatch(Cell afterCell, ObjectReference anchor)
    return FO4SF_Placement.IsCoreCellMatch(afterCell, anchor)
EndFunction

string Function FormatPos(Actor player)
    return player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ()
EndFunction

Function Log(string msg)
    if !EnableLog
        return
    endif
    Debug.OpenUserLog(LogName)
    Debug.TraceUser(LogName, msg)
EndFunction

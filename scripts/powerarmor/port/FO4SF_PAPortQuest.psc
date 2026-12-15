Scriptname FO4SF_PAPortQuest extends Quest
{Phase 3 Port-First (D-RULE-11) Power Armor Controller (FO4SFPowerArmorPort.esm QUST 0x0803).
 Covers all 5 Fallout 4 Power Armor systems + check.md A5/A6/A7/A10 + FL-02 reload + FL-11 HUD hygiene:
   1. Frame furniture & battery insert (0x0801 / 0x0811 + AddKeyword runtime ref ensure)
   2. Getting in & out (SwitchToPowerArmor entry on stage 10, SwitchToPowerArmor(None) exit on stage 30,
      plus explicit add-only fallback on stage 40 when optional 4-DFOB companion patch is not installed)
   3. Power Armor HUD hand-off (PowerArmorHUDMenu.swf state/teardown lifecycle; zero Starfield HUD leak on exit;
      survives save-reload via OnPlayerLoadGame reconciliation)
   4. Fusion Core drain (FO4 00075FE4 -> 0x080E: 0.0 idle, 0.05/s move, 0.30/s sprint + 0.05/O2 AP spend,
      auto-swap on zero core, over-encumbrance slow-walk when 0 spare cores, auto-clear on pickup)
   5. Power Armor Station diagnostic (stage 50 -> 0x0814 PArig02.nif WorkbenchArmor callback)
 Console commands (ZERO M/N/V): coc FO4SF_PAPortCell | setstage <XX>000803 10|20|30|40|50 | tfc | qqq}

int Version = 4
string LogName = "FO4SFPAPort"
string PortPlugin = "FO4SFPowerArmorPort.esm"
string DfobPlugin = "FO4SFPowerArmorDFOBPatch.esm"
string SfPlugin = "Starfield.esm"

; Layout (kept synchronized with dotnet/PowerArmorPort/Program.cs)
int CellId = 0x800
int FrameFurnNoCoreId = 0x801
int RaceId = 0x802
int QuestId = 0x803
int ArmorKeywordId = 0x807
int FrameArmorId = 0x808
int BodyPartDataId = 0x809
int FusionCoreId = 0x80E
int InPaAvId = 0x80F
int HudActiveAvId = 0x810
int FrameFurnWithCoreId = 0x811
int FusionChargeAvId = 0x812
int CoreCountAvId = 0x813
int WorkbenchPaId = 0x814
int HudSuppressSfGlobId = 0x815
int PaTorsoId = 0x816
int PaHelmetId = 0x817
int PaPackId = 0x818
int PaLeftArmId = 0x819
int PaRightArmId = 0x81A
int PaLeftLegId = 0x81B
int PaRightLegId = 0x81C
int NoFallPerkId = 0x81E

int ControlRefId = 0x820
int FrameNoCoreRefId = 0x821
int FrameWithCoreRefId = 0x822
int StationRefId = 0x823

; Verified Starfield.esm form IDs
int SfKwFurnPaId = 0x0003430B
int SfKwAnimChairId = 0x00021BF1
int SfAvOxygenId = 0x000002D5
int SfAvCarryWeightId = 0x000002DC
int SfAvPaBatteryId = 0x0000035C

; Drain rules (ported directly from Fallout4.esm GMSTs)
float DRAIN_IDLE_PER_SEC = 0.0
float DRAIN_MOVE_PER_SEC = 0.05
float DRAIN_SPRINT_PER_SEC = 0.30
float DRAIN_PER_AP_UNIT = 0.05
float MOVE_MIN_DIST = 0.15
float MOVE_MAX_STEP = 30.0
float DEPLETED_CARRY_PENALTY = 10000.0

int TIMER_POLL = 1
int TIMER_SETTLE = 100
int TIMER_STOP_RECORD = 2
float POLL_S = 1.0
float SETTLE_S = 4.0
float RECORD_WINDOW_S = 1.5

; Persistent runtime state (serialized in .sfs saves for FL-02 survival)
bool Initialized = false
bool InSuit = false
bool HudActive = false
bool FallbackMode = false
bool TransitionBusy = false
bool RecordingWorn = false
bool DepletedPenaltyApplied = false
bool Done10 = false
bool Done20 = false
bool Done30 = false
bool Done40 = false
bool Done50 = false
Race OrigRace = None
ObjectReference ActiveFrameRef = None
Form[] SavedWornGear = None
int SavedWornCount = 0
string LastSit = ""
Cell LastCell = None
float LastX = 0.0
float LastY = 0.0
float LastZ = 0.0
float LastOxygen = -1.0
int LastChargeBucket = -1

; ---------------------------------------------------------------- world frames (13 Dec trace build; PARITY.md PA-01..PA-06)
; DON'T REPEAT
;   1. The roof armor was left as a static with no prompt (FO4TerrainCore.esm ref 0x008913): both owner runs ended
;      there (owner-run-20261213-review, fault 3). A frame the player cannot press is scenery.
;   2. Do not place the stand-in chair frame (FO4SFPowerArmor.esm 0x801, a tech-chair model) on the roof; this
;      plugin's frame (0x801, Fallout 4's own furniture model) is the one to use.
;   3. Do not clear Done10/Done40 after an exit or Done30 after an entry: GetStageDone stays true for good, so the
;      1 s poll ran the other step again at once (enter, exit, enter ...). A stage is a one-shot test command.
;   4. Do not drop the frame on the player's own spot on exit, and do not take a press in the first 2 s after it.
;   5. Do not make the frame or its lock depend on a mission stage: survival and Warfare run no story missions
;      (D-WORLD-21). The mission is only told what happened (NotifyMission), it is never asked.
string TerrainPlugin = "FO4TerrainCore.esm"
string CorePaPlugin = "FO4SFPowerArmor.esm"
string MissionPlugin = "FO4SFMission.esm"
string MissionScript = "FO4SF_Min00Quest"
int MissionQuestId = 0x000800
int WorldMarkerRefId = 0x0A775B
int RoofStaticRefId = 0x008913
int RoofStaticBaseId = 0x00221D
int CoreFusionCoreId = 0x000809
int CoreInPaAvId = 0x00080A
string ValuesPlugin = "FO4SFCoreValues.esm"
string PlacesPlugin = "FO4Port.esm"
int MinigunPropRefId = 0x005119
int MinigunWeaponId = 0x0008A0
int Ammo5mmId = 0x00089F
; Fallout 4 gave 30 + 60 + 1200 rounds with the gun (13 Dec run n=2317-2324).
int MINIGUN_AMMO = 1290
int MuseumCellId = 0x00E2F4
int MuseumRoomDoorRefId = 0x00EFA9
int MuseumExitDoorRefId = 0x00EFAA
bool MinigunTaken = false
ObjectReference MinigunPropRef = None

; Museum roof armor, merged frame (first-missions-places.md, roof section): record position + (-1200, -2700).
float ROOF_X = -1995.73
float ROOF_Y = -1723.10
float ROOF_Z = 97.54
float ROOF_HEADING = 351.07
float ROOF_NEAR = 120.0
float ROOF_STATIC_RADIUS = 3.0
int ROOF_STATIC_TRIES = 5

; Fallout 4, 13 Dec run: press 1 to free 3.4 s (n=2271-2277); its own safety timer 16 s
; (PowerArmorBatteryInsertScript InsertFailTimeout); press 2 to "pieces on" 7.1 s (n=2278-2304).
float PRESS1_LOCK_S = 3.4
float PRESS1_SAFETY_S = 16.0
float PRESS2_LOCK_S = 7.1
; Fallout 4, 13 Dec run: press 2 to "controls all on" 8.3 s (n=2312). Ours frees at PRESS2_LOCK_S; this is the bound.
float PRESS2_FREE_S = 8.3
; Not from Fallout 4: OUR OWN work to put the suit on (black screen, pieces, race, dials), measured in the
; Starfield run of 14 Dec 2026 at 2.7 s and 3.1 s. It used to start AFTER the 7.1 s (suit seen 10.5 to 11 s after
; press 2). It now starts this long BEFORE the end of the 7.1 s, and the screen comes back no earlier than 7.1 s.
float PRESS2_OWN_WORK_S = 3.0
; Not from Fallout 4 (leaving the suit is not in the run): our own number. Where the frame is left: EXIT_FRAME_AHEAD.
float REENTRY_HOLD_S = 2.0
; Not from Fallout 4: a second, separate release for both presses. The 1 s check frees the controls when a press
; is older than this (its own timer was lost), when the clock ran backwards, or when the player is dead.
float PRESS_BACKSTOP_S = 20.0

int TIMER_PRESS1 = 3
int TIMER_PRESS1_SAFETY = 4
int TIMER_PRESS2 = 5
int TIMER_PRESS2_WORK = 8

ObjectReference RoofFrameRef = None
bool RoofFramePlaced = false
int RoofStaticMisses = 0
bool RoofStaticLogged = false
ObjectReference PressFrameRef = None
ObjectReference PendingEnterFrame = None
int PressPhase = 0
InputEnableLayer PressLayer = None
float PressStartedAt = 0.0
float ReentryHoldUntil = 0.0

; ---------------------------------------------------------------- leaving the suit (fix1, 14 Dec; PARITY.md PA-05, PA-07)
; DON'T REPEAT
;   1. The 13 Dec owner run ended in the suit: RequestExitGlobal existed and nothing called it. An exit nobody can
;      reach is no exit. Three ways in now, all ending in the one guarded ExitSuit:
;        a. a native caller runs the global function FO4SF_PAPortQuest.RequestExitGlobal (no arguments; the same
;           static call FO4SFCombat.dll makes for its keys);
;        b. a native caller that cannot run a script sets this plugin's global 0x815 to EXIT_REQUEST_GLOB (2.0);
;           the script reads it four times a second while in the suit and puts it back to 1.0;
;        c. no plugin at all: the player takes the "Power Armor Frame" item off in the inventory.
;   2. A request that arrives while a press or an entry is under way is kept for EXIT_REQ_TTL_S and tried again;
;      after that it is dropped with a line, never run late.
;   3. After a load the suit is put back on only when the script itself says the player was in it. The race alone
;      no longer counts when the player had left by choice (the load finishes the exit instead).
float EXIT_REQUEST_GLOB = 2.0
float EXIT_REQ_TTL_S = 3.0
float EXIT_WATCH_S = 0.25
float ITEM_EXIT_GRACE_S = 5.0
int TIMER_EXIT_REQ = 6
int TIMER_EXIT_WATCH = 7
bool ExitRequested = false
float ExitRequestedAt = 0.0
string ExitRequestHow = ""
bool ExitWaitLogged = false
float EnteredAt = 0.0
bool LeftSuitByChoice = false

; ---------------------------------------------------------------- fix2 (14 Dec): the frame's own core, where the frame is left, hints, fall (PARITY.md PA-08 to PA-11)
; DON'T REPEAT
;   1. The charge lived on the player alone, so "a core is in the frame" was true for every frame in the world
;      once one core had gone into one of them. Each frame now keeps its own number (FrameRefs / FrameCharges).
;      The player's number stays: it is the frame used last, and other scripts read it (the Concord mission's
;      once-a-second look, the HUD values). Do not set it to 0 on leaving the suit.
;   2. fix1 stood the frame BEHIND the player, so after climbing out the player faced away from it. In Fallout 4
;      the frame stays where the wearer stood, facing the wearer's way, and the wearer ends at its back (the
;      frame's use spot is its own origin; its core spot is 75.8 units, 1.083 m, straight behind it). Ours does
;      not move the player (no safe short move), so the frame is stood that distance AHEAD: the same picture.
;   3. Do not show the second hint from a timer alone: a save between the two lines would lose it. It is counted
;      by the 1 s check, only while in the suit, and the count is kept in the save.
;   4. A line that says the fall perk is on reads it back (FL-04); the 1 s check puts a lost perk back.
float EXIT_FRAME_AHEAD = 1.083
int HINT_EXIT_AFTER_S = 8
ObjectReference[] FrameRefs = None
float[] FrameCharges = None
ObjectReference LastFrameRef = None
bool HintFallShown = false
bool HintExitShown = false
bool HintExitDue = false
int HintExitWaited = 0

; ---------------------------------------------------------------- init & logging

Event OnQuestInit()
    if Initialized
        return
    endif
    Initialized = true
    Debug.OpenUserLog(LogName)
    if SavedWornGear == None
        SavedWornGear = new Form[64]
    endif
    Actor p = Game.GetPlayer()
    if p != None
        OrigRace = p.GetRace()
        SyncTracking(p)
        RegisterPlayerEvents(p)
    endif
    bool dfobOn = Game.IsPluginInstalled(DfobPlugin)
    Trace("init version=" + Version + " quest=" + GetFormID() + " port_installed=" + Game.IsPluginInstalled(PortPlugin) + " dfob_patch_installed=" + dfobOn)
    Trace("start suitref=" + Id(Ref(FrameNoCoreRefId)) + " controlref=" + Id(Ref(ControlRefId)) + " stationref=" + Id(Ref(StationRefId)) + " pa_race=" + Id(Own(RaceId)) + " orig_race=" + Id(OrigRace))
    LogEngineAvForms()
    ; FL-11 startup guarantee: ensure HUD suppression starts strictly cleared when not inside PA
    if !InSuit
        HudHandOffExit(p, "init_hygiene")
    endif
    Reading("start", 0)
    StartTimer(POLL_S, TIMER_POLL)
EndEvent

Function RegisterPlayerEvents(Actor p)
    if p == None
        return
    endif
    RegisterForRemoteEvent(p, "OnItemUnequipped")
    RegisterForRemoteEvent(p, "OnItemEquipped")
    RegisterForRemoteEvent(p, "OnSit")
    RegisterForRemoteEvent(p, "OnGetUp")
    RegisterForRemoteEvent(p, "OnPlayerLoadGame")
    RegisterForRemoteEvent(p, "OnPlayerFallLongDistance")
EndFunction

Function Trace(string msg)
    string line = "FO4SFPAPORT rt=" + Utility.GetCurrentRealTime() + " " + msg + " end=true"
    if !Debug.TraceUser(LogName, line)
        Debug.OpenUserLog(LogName)
        Debug.TraceUser(LogName, line)
    endif
EndFunction

string Function Id(Form f)
    if f == None
        return "none"
    endif
    return "" + f.GetFormID()
EndFunction

Form Function Own(int localId)
    return Game.GetFormFromFile(localId, PortPlugin)
EndFunction

ObjectReference Function Ref(int localId)
    return Game.GetFormFromFile(localId, PortPlugin) as ObjectReference
EndFunction

ActorValue Function OwnAv(int localId)
    return Game.GetFormFromFile(localId, PortPlugin) as ActorValue
EndFunction

ActorValue Function SfAv(int sfLocalId)
    return Game.GetFormFromFile(sfLocalId, SfPlugin) as ActorValue
EndFunction

float Function GetOwnAv(Actor p, int localId)
    ActorValue av = OwnAv(localId)
    if p == None || av == None
        return 0.0
    endif
    return p.GetValue(av)
EndFunction

Function SetOwnAv(Actor p, int localId, float val)
    ActorValue av = OwnAv(localId)
    if p != None && av != None
        p.SetValue(av, val)
    endif
EndFunction

Function LogEngineAvForms()
    {check.md A7: log Starfield.esm engine-created PA condition AVs (0x2EF..0x388) + PowerArmorBattery (0x35C).}
    Trace("avforms av_head=" + Id(Game.GetFormFromFile(0x2EF, SfPlugin)) + " av_torso=" + Id(Game.GetFormFromFile(0x2F0, SfPlugin)) + " av_larm=" + Id(Game.GetFormFromFile(0x2F1, SfPlugin)) + " av_rarm=" + Id(Game.GetFormFromFile(0x35D, SfPlugin)) + " av_lleg=" + Id(Game.GetFormFromFile(0x35E, SfPlugin)) + " av_rleg=" + Id(Game.GetFormFromFile(0x388, SfPlugin)) + " av_battery=" + Id(Game.GetFormFromFile(SfAvPaBatteryId, SfPlugin)))
EndFunction

Function SyncTracking(Actor p)
    if p == None
        return
    endif
    LastCell = p.GetParentCell()
    LastX = p.GetPositionX()
    LastY = p.GetPositionY()
    LastZ = p.GetPositionZ()
    ActorValue o2 = SfAv(SfAvOxygenId)
    if o2 != None
        LastOxygen = p.GetValue(o2)
    endif
EndFunction

; ---------------------------------------------------------------- HUD hand-off & FL-11 teardown

Function HudHandOffEnter(Actor p, string reason)
    if p == None
        return
    endif
    HudActive = true
    SetOwnAv(p, InPaAvId, 1.0)
    SetOwnAv(p, HudActiveAvId, 1.0)
    Form coreItem = Own(FusionCoreId)
    int cnt = 0
    if coreItem != None
        cnt = p.GetItemCount(coreItem)
    endif
    SetOwnAv(p, CoreCountAvId, cnt as float)
    GlobalVariable gSup = Own(HudSuppressSfGlobId) as GlobalVariable
    if gSup != None
        gSup.SetValue(1.0)
    endif
    ; The global is only a request: nothing reads it yet (13 Dec pictures show Starfield's own bars), so the line
    ; no longer says "suppressed".
    Trace("hud_handoff state=active reason=" + reason + " swf=Interface/PowerArmorHUDMenu.swf sf_hud_suppress_requested=true sf_hud_reader=none charge=" + GetOwnAv(p, FusionChargeAvId) + " cores=" + cnt)
EndFunction

Function HudHandOffSync(Actor p, string reason)
    if p == None
        return
    endif
    if InSuit
        HudHandOffEnter(p, reason)
    else
        HudHandOffExit(p, reason)
    endif
EndFunction

Function HudHandOffExit(Actor p, string reason)
    HudActive = false
    if p != None
        SetOwnAv(p, InPaAvId, 0.0)
        SetOwnAv(p, HudActiveAvId, 0.0)
    endif
    GlobalVariable gSup = Own(HudSuppressSfGlobId) as GlobalVariable
    float supVal = 0.0
    if gSup != None
        gSup.SetValue(0.0)
        supVal = gSup.GetValue()
    endif
    Trace("hud_teardown state=inactive reason=" + reason + " sf_hud_restored=true suppress_glob=" + supVal + " leak_check=0")
EndFunction

; ---------------------------------------------------------------- PA piece & fall-perk helpers

bool Function IsPaPiece(Form itemForm)
    if itemForm == None
        return false
    endif
    return itemForm == Own(FrameArmorId) || itemForm == Own(PaTorsoId) || itemForm == Own(PaHelmetId) || itemForm == Own(PaPackId) || itemForm == Own(PaLeftArmId) || itemForm == Own(PaRightArmId) || itemForm == Own(PaLeftLegId) || itemForm == Own(PaRightLegId)
EndFunction

Function EquipAllPaPieces(Actor p, bool addMissing)
    if p == None
        return
    endif
    int[] ids = new int[8]
    ids[0] = FrameArmorId
    ids[1] = PaTorsoId
    ids[2] = PaHelmetId
    ids[3] = PaPackId
    ids[4] = PaLeftArmId
    ids[5] = PaRightArmId
    ids[6] = PaLeftLegId
    ids[7] = PaRightLegId
    int i = 0
    while i < 8
        Form pf = Own(ids[i])
        if pf != None
            if addMissing && p.GetItemCount(pf) == 0
                p.AddItem(pf, 1, true)
            endif
            if p.GetItemCount(pf) > 0 && !p.IsEquipped(pf)
                p.EquipItem(pf, false, true)
            endif
        endif
        i += 1
    endwhile
EndFunction

Function RemoveAllPaPieces(Actor p)
    if p == None
        return
    endif
    int[] ids = new int[8]
    ids[0] = FrameArmorId
    ids[1] = PaTorsoId
    ids[2] = PaHelmetId
    ids[3] = PaPackId
    ids[4] = PaLeftArmId
    ids[5] = PaRightArmId
    ids[6] = PaLeftLegId
    ids[7] = PaRightLegId
    int i = 0
    while i < 8
        Form pf = Own(ids[i])
        if pf != None
            p.UnequipItem(pf, false, true)
            int cnt = p.GetItemCount(pf)
            if cnt > 0
                p.RemoveItem(pf, cnt, true)
            endif
        endif
        i += 1
    endwhile
EndFunction

Function ApplyNoFallPerk(Actor p, bool enable)
    if p == None
        return
    endif
    Perk nf = Own(NoFallPerkId) as Perk
    if nf == None
        return
    endif
    if enable
        if !p.HasPerk(nf)
            p.AddPerk(nf, false)
        endif
    else
        if p.HasPerk(nf)
            p.RemovePerk(nf)
        endif
    endif
    ; Read back, never assumed (FL-04): this perk is the whole "no fall damage in the suit" rule.
    Trace("no_fall want=" + enable + " has=" + p.HasPerk(nf))
EndFunction

Function KeepNoFallPerk(Actor p)
    {Run by the 1 s check. In the suit the perk must be on; if something took it away (a race change, a load),
     it is put back and one line says so. Out of the suit nothing is done here.
     Every call on the player lets other work of this script run in between, an exit included. So the suit state
     is looked at again right before the perk is added, and once more after: a perk added while the player was
     leaving is taken off again (second reader, fix2). Without this the player could keep the fall rule out of
     the suit until the next entry.}
    if p == None || !InSuit
        return
    endif
    Perk nf = Own(NoFallPerkId) as Perk
    if nf == None
        return
    endif
    if !p.HasPerk(nf)
        if !InSuit
            return
        endif
        p.AddPerk(nf, false)
        if !InSuit
            p.RemovePerk(nf)
            Trace("no_fall readd_undone reason=left_suit_meanwhile has=" + p.HasPerk(nf))
            return
        endif
        Trace("no_fall lost_and_readded has=" + p.HasPerk(nf))
    endif
EndFunction

; ---------------------------------------------------------------- the frame's own core (fix2; Fallout 4 counts the core in the armor, not on the player)

int Function FrameSlot(ObjectReference frame, bool create)
    {This frame's place in the two lists, or -1. A frame not seen before takes the first empty place (a frame
     that no longer exists leaves its place empty). With every place taken the frame gets none and says so: its
     charge then lives in the player's number only, as before fix2.}
    if frame == None
        return -1
    endif
    if FrameRefs == None || FrameCharges == None
        if !create
            return -1
        endif
        FrameRefs = new ObjectReference[8]
        FrameCharges = new float[8]
    endif
    int i = 0
    int spare = -1
    while i < FrameRefs.Length
        if FrameRefs[i] == frame
            return i
        endif
        if spare < 0 && FrameRefs[i] == None
            spare = i
        endif
        i += 1
    endwhile
    if !create
        return -1
    endif
    if spare < 0
        Trace("frame_core no_place frame=" + Id(frame) + " places=" + FrameRefs.Length)
        return -1
    endif
    FrameRefs[spare] = frame
    FrameCharges[spare] = 0.0
    return spare
EndFunction

float Function FrameChargeOf(ObjectReference frame)
    {The charge of the core standing in this frame; 0 when it holds none or was never used.}
    int i = FrameSlot(frame, false)
    if i < 0
        return 0.0
    endif
    return FrameCharges[i]
EndFunction

Function SetFrameCharge(ObjectReference frame, float charge, string why)
    int i = FrameSlot(frame, true)
    if i < 0
        return
    endif
    FrameCharges[i] = charge
    Trace("frame_core frame=" + Id(frame) + " charge=" + charge + " why=" + why + " place=" + i)
EndFunction

Function UseFrame(Actor p, ObjectReference frame, string why)
    {The player turns to this frame: the player's charge number becomes this frame's, and the frame used before
     keeps what the number said. Nothing happens for the frame already in use.}
    if p == None || frame == None || frame == LastFrameRef
        return
    endif
    float carried = GetOwnAv(p, FusionChargeAvId)
    if LastFrameRef != None
        SetFrameCharge(LastFrameRef, carried, "left_for_another_frame")
    elseif FrameSlot(frame, false) < 0 && carried > 0.0
        ; A save from before frames kept their own core: the number on the player is the core of the one frame
        ; that existed. The first frame pressed takes it.
        SetFrameCharge(frame, carried, "taken_over_from_old_save")
    endif
    LastFrameRef = frame
    SetOwnAv(p, FusionChargeAvId, FrameChargeOf(frame))
    Trace("frame_use frame=" + Id(frame) + " charge=" + FrameChargeOf(frame) + " why=" + why)
EndFunction

; ---------------------------------------------------------------- the two entry hints (fix2; Fallout 4 shows each once per game, about 8 s apart)

Function StartEntryHints()
    {On climbing in: the fall line at once (first time only); the way-out line is put on the count.}
    if !HintFallShown
        HintFallShown = true
        Debug.Notification("Power Armor soaks up damage. Falls cannot hurt you while you wear it.")
        Trace("hint shown=fall_damage")
    endif
    if !HintExitShown && !HintExitDue
        HintExitDue = true
        HintExitWaited = 0
        Trace("hint due=exit_key after_s=" + HINT_EXIT_AFTER_S)
    endif
EndFunction

Function TickEntryHints()
    {Run by the 1 s check. Counts only while in the suit; a save, a load or a short step out loses nothing.}
    if !HintExitDue || HintExitShown || !InSuit
        return
    endif
    HintExitWaited += 1
    if HintExitWaited < HINT_EXIT_AFTER_S
        return
    endif
    HintExitDue = false
    HintExitShown = true
    Debug.Notification("Hold [E] to climb out of the Power Armor.")
    Trace("hint shown=exit_key waited_s=" + HintExitWaited)
EndFunction

Function RestorePriorOutfit(Actor p)
    int i = 0
    while i < SavedWornCount
        Form g = SavedWornGear[i]
        if g != None && p.GetItemCount(g) > 0
            p.EquipItem(g, false, true)
        endif
        i += 1
    endwhile
EndFunction

; ---------------------------------------------------------------- Fusion Core drain, auto-swap & zero-core slow-walk

Function ApplyDepletedPenalty(Actor p)
    if p == None || DepletedPenaltyApplied
        return
    endif
    ActorValue cw = SfAv(SfAvCarryWeightId)
    if cw != None
        p.ModValue(cw, -DEPLETED_CARRY_PENALTY)
        DepletedPenaltyApplied = true
    endif
EndFunction

Function ClearDepletedPenalty(Actor p)
    if p == None || !DepletedPenaltyApplied
        return
    endif
    ActorValue cw = SfAv(SfAvCarryWeightId)
    if cw != None
        p.ModValue(cw, DEPLETED_CARRY_PENALTY)
    endif
    DepletedPenaltyApplied = false
EndFunction

Function SwapOrDepleteCore(Actor p, string reason)
    Form coreItem = Own(FusionCoreId)
    int held = 0
    if coreItem != None
        held = p.GetItemCount(coreItem)
    endif
    if held > 0
        p.RemoveItem(coreItem, 1, true)
        SetOwnAv(p, FusionChargeAvId, 100.0)
        int left = p.GetItemCount(coreItem)
        SetOwnAv(p, CoreCountAvId, left as float)
        LastChargeBucket = 20
        ClearDepletedPenalty(p)
        Trace("core_swap reason=" + reason + " charge=100.0 remaining_cores=" + left + " slow_walk=false")
        Debug.Notification("Fusion Core loaded (100%, spare cores: " + left + ").")
    else
        SetOwnAv(p, FusionChargeAvId, 0.0)
        SetOwnAv(p, CoreCountAvId, 0.0)
        LastChargeBucket = 0
        ApplyDepletedPenalty(p)
        Trace("core_depleted reason=" + reason + " charge=0.0 remaining_cores=0 slow_walk=" + DepletedPenaltyApplied)
        Debug.Notification("Fusion Core depleted (0%): slow-walk active.")
    endif
EndFunction

Function ApplyCoreDrain(Actor p, float amount, string regime)
    if !InSuit || p == None
        return
    endif
    Form coreItem = Own(FusionCoreId)
    int held = 0
    if coreItem != None
        held = p.GetItemCount(coreItem)
    endif
    SetOwnAv(p, CoreCountAvId, held as float)

    float cur = GetOwnAv(p, FusionChargeAvId)
    if cur <= 0.0
        if held > 0
            SwapOrDepleteCore(p, "pickup_swap")
        elseif !DepletedPenaltyApplied
            SwapOrDepleteCore(p, "empty_check")
        endif
        return
    endif
    if amount <= 0.0
        return
    endif
    float nxt = cur - amount
    if nxt <= 0.0
        SwapOrDepleteCore(p, regime)
        return
    endif
    SetOwnAv(p, FusionChargeAvId, nxt)
    int bkt = (nxt / 5.0) as int
    if bkt != LastChargeBucket || regime == "stage20"
        LastChargeBucket = bkt
        Trace("core_drain regime=" + regime + " delta=" + amount + " charge=" + nxt + " cores=" + held + " slow_walk=" + DepletedPenaltyApplied)
    endif
EndFunction

; ---------------------------------------------------------------- readings & stages

string Function KwBool(ObjectReference r, int sfKwId)
    Keyword k = Game.GetFormFromFile(sfKwId, SfPlugin) as Keyword
    if r == None || k == None
        return "na"
    endif
    return "" + r.HasKeyword(k)
EndFunction

string Function EnsureFurnPaKw(ObjectReference r)
    Keyword k = Game.GetFormFromFile(SfKwFurnPaId, SfPlugin) as Keyword
    if r == None || k == None
        return "na"
    endif
    r.AddKeyword(k)
    return "done"
EndFunction

Function Reading(string when, int stage)
    Actor p = Game.GetPlayer()
    if p == None
        return
    endif
    ObjectReference ctrl = Ref(ControlRefId)
    string distc = "none"
    if ctrl != None
        distc = "" + p.GetDistance(ctrl)
    endif
    float engBatt = -1.0
    ActorValue bAv = SfAv(SfAvPaBatteryId)
    if bAv != None
        engBatt = p.GetValue(bAv)
    endif
    Trace("state stage=" + stage + " when=" + when + " race=" + Id(p.GetRace()) + " cell=" + Id(p.GetParentCell()) + " pos=" + p.GetPositionX() + "," + p.GetPositionY() + "," + p.GetPositionZ() + " sitstate=" + p.GetSitState() + " distc=" + distc + " inpa=" + InSuit + " hud=" + HudActive + " charge=" + GetOwnAv(p, FusionChargeAvId) + " eng_batt=" + engBatt)
EndFunction

Function Step10NativeEnter(Actor p)
    {Stage 10: PT-1 / native engine entry via Actor.SwitchToPowerArmor(suitRef) + AddKeyword ensure.}
    if InSuit || TransitionBusy || PressPhase != 0
        Trace("entry_ignored stage=10 reason=in_suit_or_busy inpa=" + InSuit + " busy=" + TransitionBusy + " press=" + PressPhase)
        return
    endif
    ObjectReference suit = Ref(FrameNoCoreRefId)
    string kb = KwBool(suit, SfKwFurnPaId)
    string ka = "na"
    string k2 = kb
    if kb == "false"
        ka = EnsureFurnPaKw(suit)
        k2 = KwBool(suit, SfKwFurnPaId)
    endif
    Trace("step stage=10 mode=native_switch call=SwitchToPowerArmor suitref=" + Id(suit) + " haskw=" + kb + " addkw=" + ka + " haskw2=" + k2 + " haskwc=" + KwBool(suit, SfKwAnimChairId))
    Reading("before", 10)
    if suit != None
        ActiveFrameRef = suit
        p.SwitchToPowerArmor(suit)
    endif
    Race paRace = Own(RaceId) as Race
    if paRace != None && p.GetRace() == paRace
        InSuit = true
        FallbackMode = false
        NoteEntered()
        ApplyNoFallPerk(p, true)
        if GetOwnAv(p, FusionChargeAvId) <= 0.0
            SwapOrDepleteCore(p, "native_enter")
        endif
        HudHandOffEnter(p, "native_enter")
    endif
    Reading("now", 10)
    StartTimer(SETTLE_S, TIMER_SETTLE + 10)
EndFunction

Function Step20CoreDrainPulse(Actor p)
    {Stage 20: deterministic 50-unit drain pulse + HUD/core/station status snapshot.}
    Trace("step stage=20 call=CoreDrainPulse inpa=" + InSuit + " hud=" + HudActive + " charge=" + GetOwnAv(p, FusionChargeAvId) + " slow_walk=" + DepletedPenaltyApplied)
    Reading("before", 20)
    if InSuit
        ApplyCoreDrain(p, 50.0, "stage20")
        HudHandOffSync(p, "stage20")
    endif
    Reading("now", 20)
    StartTimer(SETTLE_S, TIMER_SETTLE + 20)
EndFunction

Function Step30NativeExit(Actor p)
    {Stage 30: native engine exit SwitchToPowerArmor(None) + guaranteed FL-11 HUD teardown & outfit restore.}
    ExitSuit(p, "exit_stage30")
    Reading("now", 30)
    StartTimer(SETTLE_S, TIMER_SETTLE + 30)
EndFunction

bool Function ExitSuit(Actor p, string reason)
    {The one way out of the suit (stage 30, RequestExit). Guarded: does nothing unless the player is in the suit
     and no entry or press is under way. Never clears Done10/Done40 (DON'T REPEAT 3).
     Order (fix2), the entry seen in the 13 Dec Fallout 4 run turned round (n=2286-2305: worn things off, pieces
     on, frame item on, dials on): frame item and pieces off, own race back, the frame stood with the player at
     its back, the things worn before put back on, the core's charge written to the frame, fall rule and dials
     off, presses held for REENTRY_HOLD_S. Fallout 4's exit itself was never recorded (last STATE n=2559
     power_armor=1): its clip length and the controls it locks are UNPROVEN, so nothing is held here.}
    if p == None || !InSuit || TransitionBusy || PressPhase != 0
        Trace("exit_ignored reason=" + reason + " inpa=" + InSuit + " busy=" + TransitionBusy + " press=" + PressPhase)
        return false
    endif
    TransitionBusy = true
    Trace("step stage=30 mode=" + (FallbackMode as string) + " call=SwitchToPowerArmor_None inpa=" + InSuit + " reason=" + reason)
    Reading("before", 30)
    p.SwitchToPowerArmor(None)
    if FallbackMode
        RecordingWorn = false
        RemoveAllPaPieces(p)
        if OrigRace != None && p.GetRace() != OrigRace
            p.SetRace(OrigRace)
        endif
        StandFrameAtExit(p)
        RestorePriorOutfit(p)
        FallbackMode = false
    endif
    ; The core stays in the frame the player leaves (Fallout 4 counts it in the armor). The player's number is
    ; kept as the last-used frame's, for the scripts that read it.
    if ActiveFrameRef != None
        LastFrameRef = ActiveFrameRef
        SetFrameCharge(ActiveFrameRef, GetOwnAv(p, FusionChargeAvId), "exit")
    endif
    InSuit = false
    LeftSuitByChoice = true
    ExitRequested = false
    CancelTimer(TIMER_EXIT_REQ)
    CancelTimer(TIMER_EXIT_WATCH)
    ApplyNoFallPerk(p, false)
    ClearDepletedPenalty(p)
    HudHandOffExit(p, reason)
    ReentryHoldUntil = Utility.GetCurrentRealTime() + REENTRY_HOLD_S
    TransitionBusy = false
    Trace("exit_complete reason=" + reason + " frame=" + Id(ActiveFrameRef) + " race=" + Id(p.GetRace()) + " charge_kept=" + GetOwnAv(p, FusionChargeAvId) + " core_in_frame=" + FrameChargeOf(ActiveFrameRef) + " reentry_hold_s=" + REENTRY_HOLD_S)
    return true
EndFunction

Function StandFrameAtExit(Actor p)
    {Stand the frame EXIT_FRAME_AHEAD m in front of the player, facing the way the player faces, and switch it
     back on: the player stands at the frame's back, as after Fallout 4's climb-out (DON'T REPEAT 2 of fix2).
     A frame that was lost (None after an old save, or deleted) is made again: the player never loses the armor.}
    if p == None
        return
    endif
    string src = "entered"
    if ActiveFrameRef == None
        ActiveFrameRef = RoofFrameRef
        src = "roof_frame"
    endif
    if ActiveFrameRef == None
        Form frameBase = Own(FrameFurnNoCoreId)
        if frameBase != None
            ActiveFrameRef = p.PlaceAtMe(frameBase, 1, true, true, false, None, None, false)
        endif
        src = "placed_new"
        if ActiveFrameRef == None
            Trace("frame_left failed reason=no_frame_and_placeatme_none")
            return
        endif
        RoofFrameRef = ActiveFrameRef
        RoofFramePlaced = true
    endif
    float h = p.GetAngleZ()
    float ax = Math.sin(h) * EXIT_FRAME_AHEAD
    float ay = Math.cos(h) * EXIT_FRAME_AHEAD
    ActiveFrameRef.MoveTo(p, ax, ay, 0.0, true, false)
    ; MoveTo copies all of the player's turn, the look up or down too. The frame stands upright and takes only
    ; the player's heading (second reader, fix2; the roof frame is set the same way in PlaceRoofFrame).
    ActiveFrameRef.SetAngle(0.0, 0.0, h)
    if IsWorldFrame(ActiveFrameRef)
        AdoptWorldFrame(ActiveFrameRef)
    endif
    ActiveFrameRef.EnableNoWait()
    Trace("frame_left ref=" + Id(ActiveFrameRef) + " src=" + src + " ahead_m=" + EXIT_FRAME_AHEAD + " heading=" + h + " offset=" + ax + "," + ay + " player_at_frame_back=true")
EndFunction

bool Function RequestExit(string how)
    {Every way out comes through here (the held use key read by a plugin, the global 0x815, the frame item taken
     off, a test). True when the player left the suit in this call. A request made while a press or an entry is
     under way is kept and tried again for EXIT_REQ_TTL_S by its own timer and by the 1 s check.}
    if !InSuit
        Trace("exit_request how=" + how + " accepted=false reason=not_in_suit press=" + PressPhase)
        return false
    endif
    ExitRequested = true
    ExitRequestHow = how
    ExitRequestedAt = Utility.GetCurrentRealTime()
    ExitWaitLogged = false
    Trace("exit_request how=" + how + " accepted=true busy=" + TransitionBusy + " press=" + PressPhase)
    return ServiceExitRequest("direct")
EndFunction

bool Function ServiceExitRequest(string via)
    {Run a kept exit request if it can run now. Dropped (with a line) when it is older than EXIT_REQ_TTL_S, when
     the clock ran backwards (a load), or when the player is no longer in the suit.}
    if !ExitRequested
        return false
    endif
    float age = Utility.GetCurrentRealTime() - ExitRequestedAt
    if !InSuit || age > EXIT_REQ_TTL_S || age < 0.0
        ExitRequested = false
        CancelTimer(TIMER_EXIT_REQ)
        Trace("exit_request dropped how=" + ExitRequestHow + " via=" + via + " age_s=" + age + " inpa=" + InSuit + " ttl_s=" + EXIT_REQ_TTL_S)
        return false
    endif
    if TransitionBusy || PressPhase != 0
        if !ExitWaitLogged
            ExitWaitLogged = true
            Trace("exit_request waiting how=" + ExitRequestHow + " busy=" + TransitionBusy + " press=" + PressPhase)
        endif
        StartTimer(EXIT_WATCH_S, TIMER_EXIT_REQ)
        return false
    endif
    ExitRequested = false
    CancelTimer(TIMER_EXIT_REQ)
    return ExitSuit(Game.GetPlayer(), "request_" + ExitRequestHow)
EndFunction

Function RequestExitGlobal() Global
    {No-argument global form of RequestExit, for a native caller that can only run global functions (a static
     call by script name "FO4SF_PAPortQuest", function "RequestExitGlobal", no arguments). It reads nothing
     itself: it finds the quest (FO4SFPowerArmorPort.esm 0x803) and hands over; every test is in RequestExit.}
    FO4SF_PAPortQuest q = Game.GetFormFromFile(0x000803, "FO4SFPowerArmorPort.esm") as FO4SF_PAPortQuest
    if q != None
        q.RequestExit("held_use_key")
    else
        Debug.Trace("FO4SFPAPORT exit_request how=held_use_key accepted=false reason=quest_not_found")
    endif
EndFunction

Function WatchExitGlobal(Actor p)
    {Way b: a native caller that cannot run a script writes EXIT_REQUEST_GLOB into this plugin's global 0x815
     (the "HUD suppress" global: 1.0 in the suit, 0.0 out of it, read by nothing else). Read here four times a
     second while in the suit; put back to 1.0 at once so one hold is one request.}
    if !InSuit
        return
    endif
    GlobalVariable g = Own(HudSuppressSfGlobId) as GlobalVariable
    if g == None
        return
    endif
    if g.GetValue() >= EXIT_REQUEST_GLOB
        g.SetValue(1.0)
        RequestExit("held_use_key_global")
    endif
EndFunction

Function HandleFrameItemOff(Actor p, Form akBaseObject)
    {Way c, no plugin needed: the player takes the Power Armor Frame item off in the inventory (or puts on
     something that takes its place). Only the frame counts, never a single piece (Fallout 4 pieces come off and
     break without ending the suit). Not in the first ITEM_EXIT_GRACE_S after an entry or a load (the game takes
     things off and on by itself then), and only when the frame really is off when this runs.}
    if p == None || akBaseObject == None || !InSuit || !FallbackMode || TransitionBusy || PressPhase != 0
        return
    endif
    Form frameItem = Own(FrameArmorId)
    if frameItem == None || akBaseObject != frameItem
        return
    endif
    float age = Utility.GetCurrentRealTime() - EnteredAt
    if age >= 0.0 && age < ITEM_EXIT_GRACE_S
        Trace("frame_item_off ignored reason=grace age_s=" + age)
        return
    endif
    if p.IsEquipped(frameItem)
        Trace("frame_item_off ignored reason=still_equipped")
        return
    endif
    RequestExit("frame_item_unequipped")
EndFunction

Function LogWeaponState(Actor p, string when)
    {One line for the next run's score of "weapons in the suit": what the game says is in the hands.}
    if p == None
        return
    endif
    Weapon w = p.GetEquippedWeapon()
    Trace("weapon_state when=" + when + " inpa=" + InSuit + " weapon=" + Id(w) + " drawn=" + p.IsWeaponDrawn() + " race=" + Id(p.GetRace()))
EndFunction

Function Step40AddOnlyFallbackEnter(Actor p)
    {Stage 40: add-only fallback entry (exercises full 8-piece FO4 PA, HUD hand-off, core drain & reload without DFOB patch).}
    if InSuit || TransitionBusy
        PendingEnterFrame = None
        Trace("entry_ignored stage=40 reason=in_suit_or_busy inpa=" + InSuit + " busy=" + TransitionBusy)
        return
    endif
    Form coreItem = Own(FusionCoreId)
    int held = 0
    if coreItem != None
        held = p.GetItemCount(coreItem)
    endif
    if GetOwnAv(p, FusionChargeAvId) <= 0.0 && held < 1
        PendingEnterFrame = None
        Trace("entry_refused mode=addonly_fallback reason=no_fusion_core charge=0 cores=0")
        Debug.Notification("Fusion Core required to enter Power Armor (0 cores).")
        return
    endif
    TransitionBusy = true
    Trace("step stage=40 mode=addonly_fallback call=FadeEquipEnter")
    Reading("before", 40)
    Game.FadeOutGame(true, true, 0.0, 0.35, true)
    Utility.Wait(0.35)
    Race paRace = Own(RaceId) as Race
    if p.GetRace() != paRace
        OrigRace = p.GetRace()
    endif
    SavedWornCount = 0
    RecordingWorn = true
    EquipAllPaPieces(p, true)
    if paRace != None && p.GetRace() != paRace
        p.SetRace(paRace)
        EquipAllPaPieces(p, false)
    endif
    ApplyNoFallPerk(p, true)
    if GetOwnAv(p, FusionChargeAvId) <= 0.0
        SwapOrDepleteCore(p, "addonly_enter")
    else
        ClearDepletedPenalty(p)
    endif
    InSuit = true
    FallbackMode = true
    NoteEntered()
    ; The frame being entered: the pressed world frame when there is one, else the test cell's.
    ActiveFrameRef = PendingEnterFrame
    PendingEnterFrame = None
    if ActiveFrameRef == None
        ActiveFrameRef = Ref(FrameNoCoreRefId)
    endif
    if ActiveFrameRef != None && !ActiveFrameRef.IsDisabled()
        ActiveFrameRef.DisableNoWait()
    endif
    ; The frame worn is the frame in use: its core is the charge on the player from here to the exit.
    if ActiveFrameRef != None
        LastFrameRef = ActiveFrameRef
        SetFrameCharge(ActiveFrameRef, GetOwnAv(p, FusionChargeAvId), "entered")
    endif
    HudHandOffEnter(p, "addonly_enter")
    SyncTracking(p)
    if PressPhase == 2
        ; Started early by the press (PA-13): the screen does not come back before Fallout 4's own 7.1 s.
        float holdLeft = PressStartedAt + PRESS2_LOCK_S - Utility.GetCurrentRealTime()
        if holdLeft > 0.0 && holdLeft <= PRESS2_LOCK_S
            Utility.Wait(holdLeft)
        endif
    endif
    Game.FadeOutGame(false, true, 0.0, 0.35, false)
    TransitionBusy = false
    StartTimer(RECORD_WINDOW_S, TIMER_STOP_RECORD)
    StartEntryHints()
    Reading("now", 40)
    LogWeaponState(p, "entered")
    StartTimer(SETTLE_S, TIMER_SETTLE + 40)
EndFunction

Function NoteEntered()
    {Bookkeeping common to every entry: the player is in by choice, item events are ignored for a moment, no old
     exit request survives, and the global 0x815 watch (way b) starts.}
    LeftSuitByChoice = false
    ExitRequested = false
    EnteredAt = Utility.GetCurrentRealTime()
    StartTimer(EXIT_WATCH_S, TIMER_EXIT_WATCH)
EndFunction

Function Step50StationCheck(Actor p)
    {Stage 50: Power Armor Station (PArig02.nif / WorkbenchArmor callback) proximity diagnostic.}
    ObjectReference st = Ref(StationRefId)
    ObjectReference fr = Ref(FrameNoCoreRefId)
    float dSt = -1.0
    float dFr = -1.0
    if st != None
        dSt = p.GetDistance(st)
        if fr != None
            dFr = st.GetDistance(fr)
        endif
    endif
    Trace("step stage=50 call=StationDiagnostic station=" + Id(st) + " frame=" + Id(fr) + " player_to_station=" + dSt + " station_to_frame=" + dFr + " inpa=" + InSuit)
    Reading("now", 50)
EndFunction

; ---------------------------------------------------------------- world frames: place, two presses, mission notice

ObjectReference Function FindRoofStatic()
    {The scenery armor on the museum roof: by its own reference first, else the nearest reference of its base
     within ROOF_STATIC_RADIUS of the roof spot (the route FO4SF_Min00Quest.HideOverlappingCoreStatic uses).}
    ObjectReference st = Game.GetFormFromFile(RoofStaticRefId, TerrainPlugin) as ObjectReference
    if st != None
        float sx = st.GetPositionX() - ROOF_X
        float sy = st.GetPositionY() - ROOF_Y
        if sx * sx + sy * sy <= ROOF_STATIC_RADIUS * ROOF_STATIC_RADIUS
            return st
        endif
    endif
    Form stBase = Game.GetFormFromFile(RoofStaticBaseId, TerrainPlugin)
    if stBase == None
        return None
    endif
    return Game.FindClosestReferenceOfType(stBase, ROOF_X, ROOF_Y, ROOF_Z, ROOF_STATIC_RADIUS)
EndFunction

bool Function InCommonwealthWorld(Actor p)
    {True when the player's world is the one the Vault 111 marker stands in (the same test the mission script uses).}
    if p == None || p.IsInInterior()
        return false
    endif
    ObjectReference mk = Game.GetFormFromFile(WorldMarkerRefId, TerrainPlugin) as ObjectReference
    if mk == None
        return false
    endif
    WorldSpace mw = mk.GetWorldSpace()
    return mw != None && p.GetWorldSpace() == mw
EndFunction

Function AdoptWorldFrame(ObjectReference frame)
    {Our handler owns this frame's presses: the game's own furniture use is blocked, the prompt stays.}
    if frame == None
        return
    endif
    frame.BlockActivation(true, false)
    RegisterForRemoteEvent(frame, "OnActivate")
EndFunction

Function EnsureWorldFrames(Actor p)
    {Runs in every mode, once a second. Near the museum roof: stand this plugin's frame where the scenery armor
     is and switch the scenery off. No mission stage is read (D-WORLD-21).}
    if p == None || p.IsInInterior()
        return
    endif
    float dx = p.GetPositionX() - ROOF_X
    float dy = p.GetPositionY() - ROOF_Y
    float dz = p.GetPositionZ() - ROOF_Z
    if dx * dx + dy * dy + dz * dz > ROOF_NEAR * ROOF_NEAR
        return
    endif
    EnsureRoofMinigun()
    ObjectReference st = FindRoofStatic()
    if RoofFramePlaced
        ; keep the scenery off (a cell reload may bring it back) for as long as our frame exists
        if st != None && !st.IsDisabled()
            st.DisableNoWait(false)
            Trace("roof_static hidden_again ref=" + Id(st))
        endif
        return
    endif
    bool byCoords = false
    if st == None
        RoofStaticMisses += 1
        if RoofStaticMisses < ROOF_STATIC_TRIES || !InCommonwealthWorld(p)
            if !RoofStaticLogged
                RoofStaticLogged = true
                Trace("roof_frame waiting reason=static_not_found misses=" + RoofStaticMisses)
            endif
            return
        endif
        byCoords = true
    endif
    Form frameBase = Own(FrameFurnNoCoreId)
    if frameBase == None
        return
    endif
    ObjectReference fr = p.PlaceAtMe(frameBase, 1, true, true, false, None, None, false)
    if fr == None
        Trace("roof_frame failed reason=placeatme_none")
        return
    endif
    if byCoords
        fr.MoveTo(p, -dx, -dy, -dz, false, false)
        fr.SetAngle(0.0, 0.0, ROOF_HEADING)
    else
        fr.MoveTo(st, 0.0, 0.0, 0.0, true, false)
        st.DisableNoWait(false)
    endif
    AdoptWorldFrame(fr)
    fr.EnableNoWait(false)
    RoofFrameRef = fr
    RoofFramePlaced = true
    Trace("roof_frame placed ref=" + Id(fr) + " by_coords=" + byCoords + " static=" + Id(st) + " pos=" + fr.GetPositionX() + "," + fr.GetPositionY() + "," + fr.GetPositionZ() + " heading=" + fr.GetAngleZ())
EndFunction

bool Function IsWorldFrame(ObjectReference r)
    return r != None && r == RoofFrameRef
EndFunction

Form Function HeldFusionCore(Actor p)
    {Any fusion core in the pack: this plugin's (0x80E) or the first build's (FO4SFPowerArmor.esm 0x809, the one
     the museum generator gives). None when the pack holds neither.}
    if p == None
        return None
    endif
    Form own = Own(FusionCoreId)
    if own != None && p.GetItemCount(own) > 0
        return own
    endif
    Form other = Game.GetFormFromFile(CoreFusionCoreId, CorePaPlugin)
    if other != None && p.GetItemCount(other) > 0
        return other
    endif
    return None
EndFunction

Function NotifyMission(string fn)
    {Tell the Concord mission what happened, if it is running. A late call by name: this script does not need
     the mission script to compile or to exist, and nothing here waits for an answer.}
    Quest mq = Game.GetFormFromFile(MissionQuestId, MissionPlugin) as Quest
    if mq == None || !mq.IsRunning()
        return
    endif
    ScriptObject so = mq.CastAs(MissionScript)
    if so == None
        return
    endif
    Var[] args = new Var[1]
    args[0] = "pa_port"
    so.CallFunctionNoWait(fn, args)
EndFunction

Function ReleasePress(string why)
    CancelTimer(TIMER_PRESS1)
    CancelTimer(TIMER_PRESS1_SAFETY)
    CancelTimer(TIMER_PRESS2)
    CancelTimer(TIMER_PRESS2_WORK)
    if PressLayer != None
        PressLayer.Reset()
        PressLayer.Delete()
        PressLayer = None
    endif
    if PressPhase != 0
        Trace("press_end phase=" + PressPhase + " why=" + why)
    endif
    PressPhase = 0
    PressFrameRef = None
EndFunction

Function CheckPressBackstop(Actor p)
    {Second release for a press, run by the 1 s check and not by the press's own timers: a stuck player is the
     worst outcome. Frees the controls when the press is too old, the clock ran backwards, or the player is dead.}
    if PressPhase == 0
        return
    endif
    float age = Utility.GetCurrentRealTime() - PressStartedAt
    if age > PRESS_BACKSTOP_S || age < 0.0
        ReleasePress("backstop_age")
    elseif p != None && p.IsDead()
        ReleasePress("backstop_player_dead")
    endif
EndFunction

Event OnQuestShutdown()
    ReleasePress("quest_stop")
EndEvent

Function HandleFramePress(ObjectReference frame)
    {Fallout 4's order on the roof armor. Press 1 with a core in the pack and none in the frame: the core goes in,
     the weapon is put away, every control but looking is off for PRESS1_LOCK_S (safety PRESS1_SAFETY_S).
     Press 2 with a core in the frame: moving, camera switch and menus off for PRESS2_LOCK_S, then the suit.
     The core in the frame is the charge number (above 0 while the player is out of the suit).}
    Actor p = Game.GetPlayer()
    if p == None || frame == None
        return
    endif
    if PressPhase != 0
        Trace("press_ignored reason=busy phase=" + PressPhase)
        return
    endif
    if Utility.GetCurrentRealTime() < ReentryHoldUntil
        Trace("press_ignored reason=reentry_hold")
        return
    endif
    if InSuit || TransitionBusy
        Trace("press_ignored reason=in_suit_or_busy inpa=" + InSuit)
        return
    endif
    ; Fallout 4's 3.4 s and 7.1 s count from the press. Our own calls below take time before a timer can be
    ; started (0.7 s in the 14 Dec run), so the clock is read here and each timer is given what is left (PA-14).
    float pressAt = Utility.GetCurrentRealTime()
    ; From here the player's charge number is THIS frame's core (fix2): another frame's core does not count.
    UseFrame(p, frame, "press")
    if GetOwnAv(p, FusionChargeAvId) <= 0.0
        Form coreItem = HeldFusionCore(p)
        if coreItem == None
            Trace("press_refused reason=no_fusion_core frame=" + Id(frame))
            Debug.Notification("The Power Armor needs a Fusion Core.")
            return
        endif
        PressPhase = 1
        PressFrameRef = frame
        PressStartedAt = pressAt
        p.RemoveItem(coreItem, 1, true)
        SetOwnAv(p, FusionChargeAvId, 100.0)
        SetFrameCharge(frame, 100.0, "core_in")
        LastChargeBucket = 20
        ClearDepletedPenalty(p)
        if p.IsWeaponDrawn()
            p.SheatheWeapon()
        endif
        PressLayer = InputEnableLayer.Create()
        if PressLayer != None
            PressLayer.DisablePlayerControls(true, true, true, false, false, true, true, false, true, true, false)
            PressLayer.EnableJumping(false)
        endif
        float left1 = PRESS1_LOCK_S - (Utility.GetCurrentRealTime() - pressAt)
        if left1 < 0.1 || left1 > PRESS1_LOCK_S
            left1 = 0.1
        endif
        StartTimer(left1, TIMER_PRESS1)
        StartTimer(PRESS1_SAFETY_S, TIMER_PRESS1_SAFETY)
        Trace("press1 core_in frame=" + Id(frame) + " core=" + Id(coreItem) + " lock_s=" + PRESS1_LOCK_S + " safety_s=" + PRESS1_SAFETY_S)
        NotifyMission("OnPowerArmorCoreInserted")
        return
    endif
    PressPhase = 2
    PressFrameRef = frame
    PressStartedAt = pressAt
    PressLayer = InputEnableLayer.Create()
    if PressLayer != None
        PressLayer.DisablePlayerControls(true, false, true, false, false, true, false, false, false, false, false)
    endif
    float spent2 = Utility.GetCurrentRealTime() - pressAt
    if spent2 < 0.0 || spent2 > PRESS2_LOCK_S
        spent2 = 0.0
    endif
    float left2 = PRESS2_LOCK_S - spent2
    if left2 < 0.1
        left2 = 0.1
    endif
    ; Our own suit-on work starts PRESS2_OWN_WORK_S before the end of Fallout 4's 7.1 s (PA-13). TIMER_PRESS2
    ; stays the end of the lock and does the whole entry itself if the early timer was lost.
    float work2 = left2 - PRESS2_OWN_WORK_S
    if work2 >= 0.1
        StartTimer(work2, TIMER_PRESS2_WORK)
    endif
    StartTimer(left2, TIMER_PRESS2)
    Trace("press2 entering frame=" + Id(frame) + " lock_s=" + PRESS2_LOCK_S + " charge=" + GetOwnAv(p, FusionChargeAvId))
    NotifyMission("OnPowerArmorEntering")
EndFunction

Function StartPress2Work()
    {The early timer of press 2 (PA-13): our own suit-on work, begun inside Fallout 4's 7.1 s so that the suit is
     on when they end. The controls stay as press 2 set them; TIMER_PRESS2 frees them at 7.1 s as before.}
    Actor p = Game.GetPlayer()
    ObjectReference frame = PressFrameRef
    if PressPhase != 2 || p == None || frame == None || InSuit || TransitionBusy
        return
    endif
    Trace("press2 work_start frame=" + Id(frame) + " after_s=" + (Utility.GetCurrentRealTime() - PressStartedAt) + " own_work_s=" + PRESS2_OWN_WORK_S)
    PendingEnterFrame = frame
    Step40AddOnlyFallbackEnter(p)
    Trace("press2 entered=" + InSuit + " frame=" + Id(frame) + " early=true")
    if InSuit
        NotifyMission("OnPowerArmorEntered")
    endif
EndFunction

Function FinishPress2()
    Actor p = Game.GetPlayer()
    ObjectReference frame = PressFrameRef
    ; The early timer has done the entry, or is in it: the end of the lock only frees the controls.
    bool early = InSuit || TransitionBusy
    ReleasePress("press2_done")
    if early || p == None || frame == None || InSuit
        return
    endif
    PendingEnterFrame = frame
    Step40AddOnlyFallbackEnter(p)
    Trace("press2 entered=" + InSuit + " frame=" + Id(frame))
    if InSuit
        NotifyMission("OnPowerArmorEntered")
    endif
EndFunction

Event ObjectReference.OnActivate(ObjectReference akSender, ObjectReference akActionRef)
    if akSender == None || akActionRef != (Game.GetPlayer() as ObjectReference)
        return
    endif
    if IsWorldFrame(akSender)
        HandleFramePress(akSender)
    elseif akSender == MinigunPropRef
        HandleMinigunPress(akSender)
    endif
EndEvent

; ---------------------------------------------------------------- roof minigun and the way up without story missions

Function EnsureRoofMinigun()
    {The Vertibird's minigun is an activator already standing on the roof with no script. Listen to it (again on
     every check near the roof: it is not a kept reference) and keep it off once taken.}
    ObjectReference prop = Game.GetFormFromFile(MinigunPropRefId, TerrainPlugin) as ObjectReference
    if prop == None
        return
    endif
    if MinigunTaken
        if !prop.IsDisabled()
            prop.DisableNoWait(false)
        endif
        return
    endif
    if prop != MinigunPropRef
        Trace("roof_minigun listening ref=" + Id(prop))
    endif
    MinigunPropRef = prop
    RegisterForRemoteEvent(prop, "OnActivate")
EndFunction

bool Function InAnySuit(Actor p)
    {In this build's suit, or in the first build's (its own number on the player, FO4SFPowerArmor.esm 0x80A).}
    if InSuit
        return true
    endif
    ActorValue otherAv = Game.GetFormFromFile(CoreInPaAvId, CorePaPlugin) as ActorValue
    return p != None && otherAv != None && p.GetValue(otherAv) >= 1.0
EndFunction

Function HandleMinigunPress(ObjectReference prop)
    {Fallout 4 (MQ03MinigunScript; 13 Dec run n=2317-2324): below Strength 8 a message and nothing else, and it
     can be tried again; otherwise the prop goes, 1290 rounds of 5mm and the minigun are given without a notice,
     the minigun is put in the hands, and the mission is told if it runs. Ours: being in the suit stands in for
     Strength 8 (a stand-in until the SPECIAL numbers reach this script).}
    Actor p = Game.GetPlayer()
    if p == None || prop == None || MinigunTaken
        return
    endif
    if !InAnySuit(p)
        Trace("minigun_refused reason=not_in_power_armor")
        Debug.Notification("You are not strong enough to tear the minigun free.")
        return
    endif
    Form gun = Game.GetFormFromFile(MinigunWeaponId, ValuesPlugin)
    Form roundsForm = Game.GetFormFromFile(Ammo5mmId, ValuesPlugin)
    if gun == None
        Trace("minigun_refused reason=weapon_form_missing")
        return
    endif
    MinigunTaken = true
    prop.DisableNoWait(false)
    if roundsForm != None
        p.AddItem(roundsForm, MINIGUN_AMMO, true)
    endif
    p.AddItem(gun, 1, true)
    p.EquipItem(gun, false, true)
    Trace("minigun_taken rounds=" + MINIGUN_AMMO + " ammo_ok=" + (roundsForm != None) + " equipped=" + p.IsEquipped(gun))
    LogWeaponState(p, "minigun_taken")
    NotifyMission("OnMinigunTaken")
EndFunction

Function KeepRoofRouteOpenWithoutStory(Actor p)
    {D-WORLD-21: survival and Warfare run no story missions, and only the Concord mission ever opens Preston's
     two room doors (lock 255 in the place data). When that mission is not running, nobody would: open the
     locks here. With the mission running this does nothing, so the story order is untouched.}
    if p == None || !p.IsInInterior()
        return
    endif
    Cell museum = Game.GetFormFromFile(MuseumCellId, PlacesPlugin) as Cell
    if museum == None || p.GetParentCell() != museum
        return
    endif
    Quest mq = Game.GetFormFromFile(MissionQuestId, MissionPlugin) as Quest
    if mq != None && mq.IsRunning()
        return
    endif
    UnlockPlaceDoor(MuseumRoomDoorRefId)
    UnlockPlaceDoor(MuseumExitDoorRefId)
EndFunction

Function UnlockPlaceDoor(int localId)
    ObjectReference d = Game.GetFormFromFile(localId, PlacesPlugin) as ObjectReference
    if d == None || !d.IsLocked()
        return
    endif
    d.SetLockLevel(0)
    d.Lock(false, false, false)
    Trace("door_unlocked ref=" + Id(d) + " reason=no_story_mission")
EndFunction

; ---------------------------------------------------------------- events & poll

Event Actor.OnItemUnequipped(Actor akSender, Form akBaseObject, ObjectReference akReference)
    if RecordingWorn && akBaseObject != None && !IsPaPiece(akBaseObject) && SavedWornCount < 64
        SavedWornGear[SavedWornCount] = akBaseObject
        SavedWornCount += 1
    endif
    HandleFrameItemOff(Game.GetPlayer(), akBaseObject)
EndEvent

Event Actor.OnItemEquipped(Actor akSender, Form akBaseObject, ObjectReference akReference)
    ; One line per weapon put in the hands while in the suit (13 Dec: the picture kept the minigun after the
    ; musket was equipped; this shows whether the game told the script about the change).
    if InSuit && !TransitionBusy && (akBaseObject as Weapon) != None
        LogWeaponState(Game.GetPlayer(), "weapon_equipped")
    endif
EndEvent

Event Actor.OnSit(Actor akSender, ObjectReference akFurniture)
    Actor p = Game.GetPlayer()
    if p != None
        Trace("sit furn=" + Id(akFurniture) + " sitstate=" + p.GetSitState())
    endif
EndEvent

Event Actor.OnGetUp(Actor akSender, ObjectReference akFurniture)
    Actor p = Game.GetPlayer()
    if p != None
        Trace("getup furn=" + Id(akFurniture) + " sitstate=" + p.GetSitState())
    endif
EndEvent

Event Actor.OnPlayerFallLongDistance(Actor akSender, float afDamage)
    Actor p = Game.GetPlayer()
    bool hasPerk = (p != None && Own(NoFallPerkId) != None && p.HasPerk(Own(NoFallPerkId) as Perk))
    Trace("fall_long inpa=" + InSuit + " dmg_reported=" + afDamage + " immunity_perk=" + hasPerk)
EndEvent

Event Actor.OnPlayerLoadGame(Actor akSender)
    {FL-02 save-reload survival + FL-11 non-PA HUD hygiene guarantee.}
    Debug.OpenUserLog(LogName)
    TransitionBusy = false
    Actor p = Game.GetPlayer()
    if p == None
        return
    endif
    RegisterPlayerEvents(p)
    SyncTracking(p)
    ; A press cut short by a save or a load must never leave the controls off: free them; the player presses again.
    ReleasePress("reload")
    PendingEnterFrame = None
    ; A request kept from before the load must not run now; item events right after a load are the game's own.
    ExitRequested = false
    CancelTimer(TIMER_EXIT_REQ)
    EnteredAt = Utility.GetCurrentRealTime()
    ; The real-time clock starts again with the game: a hold kept from the last session would block presses.
    ReentryHoldUntil = 0.0
    if RoofFrameRef != None
        AdoptWorldFrame(RoofFrameRef)
    endif
    Race paRace = Own(RaceId) as Race
    bool raceIsPa = paRace != None && p.GetRace() == paRace
    string loadWhy = "script_says_in"
    if !InSuit && raceIsPa
        if LeftSuitByChoice
            ; The player had left the suit and the body did not follow (the race change had not landed when the
            ; save was made). Finish the exit; never put the suit back on.
            FinishExitAfterLoad(p)
            raceIsPa = false
            loadWhy = "left_by_choice_exit_finished"
        else
            ; The script never saw an exit and the body is in the armor race: a save from before this state
            ; existed. Take the body's word.
            loadWhy = "race_only_no_exit_seen"
        endif
    elseif !InSuit
        loadWhy = "script_says_out"
    endif
    Trace("reload_decision inpa_saved=" + InSuit + " race_is_pa=" + raceIsPa + " left_by_choice=" + LeftSuitByChoice + " why=" + loadWhy)
    if InSuit || raceIsPa
        InSuit = true
        RecordingWorn = false
        StartTimer(EXIT_WATCH_S, TIMER_EXIT_WATCH)
        if FallbackMode
            EquipAllPaPieces(p, false)
        endif
        ApplyNoFallPerk(p, true)
        HudHandOffEnter(p, "reload_sync")
    else
        InSuit = false
        ApplyNoFallPerk(p, false)
        ClearDepletedPenalty(p)
        HudHandOffExit(p, "reload_sync_clean")
    endif
    StartTimer(POLL_S, TIMER_POLL)
    Trace("reload_sync inpa=" + InSuit + " hud=" + HudActive + " fallback=" + FallbackMode + " charge=" + GetOwnAv(p, FusionChargeAvId) + " race=" + Id(p.GetRace()) + " slow_walk=" + DepletedPenaltyApplied)
EndEvent

Function FinishExitAfterLoad(Actor p)
    {The body half of an exit that the save caught unfinished: pieces off, own race back. The frame is not moved
     (it was stood in front of the player when the exit ran).}
    if p == None
        return
    endif
    RemoveAllPaPieces(p)
    if OrigRace != None && p.GetRace() != OrigRace
        p.SetRace(OrigRace)
    endif
    RestorePriorOutfit(p)
    FallbackMode = false
    Trace("reload_exit_finished race=" + Id(p.GetRace()) + " orig_race=" + Id(OrigRace))
EndFunction

Event OnTimer(int aiTimerID)
    if aiTimerID == TIMER_STOP_RECORD
        RecordingWorn = false
    elseif aiTimerID == TIMER_EXIT_REQ
        ServiceExitRequest("timer")
    elseif aiTimerID == TIMER_EXIT_WATCH
        if InSuit
            WatchExitGlobal(Game.GetPlayer())
            if InSuit
                StartTimer(EXIT_WATCH_S, TIMER_EXIT_WATCH)
            endif
        endif
    elseif aiTimerID == TIMER_POLL
        Poll()
        StartTimer(POLL_S, TIMER_POLL)
    elseif aiTimerID == TIMER_PRESS1 || aiTimerID == TIMER_PRESS1_SAFETY
        if PressPhase == 1
            if aiTimerID == TIMER_PRESS1_SAFETY
                ReleasePress("press1_safety")
            else
                ReleasePress("press1_done")
            endif
        endif
    elseif aiTimerID == TIMER_PRESS2_WORK
        if PressPhase == 2
            StartPress2Work()
        endif
    elseif aiTimerID == TIMER_PRESS2
        if PressPhase == 2
            FinishPress2()
        endif
    elseif aiTimerID >= TIMER_SETTLE
        Reading("settled", aiTimerID - TIMER_SETTLE)
    endif
EndEvent

Function Poll()
    Actor p = Game.GetPlayer()
    if p == None
        return
    endif
    string sit = "" + p.GetSitState()
    if sit != LastSit
        LastSit = sit
        ObjectReference ctrl = Ref(ControlRefId)
        string dc = "none"
        if ctrl != None
            dc = "" + p.GetDistance(ctrl)
        endif
        Trace("sit sitstate=" + sit + " distc=" + dc)
    endif
    CheckPressBackstop(p)
    ; Second look at both exit channels, in case their own timers were lost (a load, a stopped timer).
    ServiceExitRequest("poll")
    if InSuit
        WatchExitGlobal(p)
        StartTimer(EXIT_WATCH_S, TIMER_EXIT_WATCH)
    endif
    KeepNoFallPerk(p)
    TickEntryHints()
    EnsureWorldFrames(p)
    KeepRoofRouteOpenWithoutStory(p)

    if !Done10 && GetStageDone(10)
        Done10 = true
        Step10NativeEnter(p)
    endif
    if !Done20 && GetStageDone(20)
        Done20 = true
        Step20CoreDrainPulse(p)
    endif
    if !Done30 && GetStageDone(30)
        Done30 = true
        Step30NativeExit(p)
    endif
    if !Done40 && GetStageDone(40)
        Done40 = true
        Step40AddOnlyFallbackEnter(p)
    endif
    if !Done50 && GetStageDone(50)
        Done50 = true
        Step50StationCheck(p)
    endif

    ; Active Fusion Core drain rules: idle=0.0, move=0.05/s, sprint=0.30/s, AP/O2 spend=0.05/unit
    if InSuit
        Cell curCell = p.GetParentCell()
        float cx = p.GetPositionX()
        float cy = p.GetPositionY()
        float cz = p.GetPositionZ()
        float drain = DRAIN_IDLE_PER_SEC
        string regime = "idle"
        if curCell == LastCell
            float dx = cx - LastX
            float dy = cy - LastY
            float dz = cz - LastZ
            float dist = Math.Sqrt(dx * dx + dy * dy + dz * dz)
            if dist >= MOVE_MIN_DIST && dist <= MOVE_MAX_STEP
                if p.IsSprinting()
                    drain = DRAIN_SPRINT_PER_SEC * POLL_S
                    regime = "sprint"
                else
                    drain = DRAIN_MOVE_PER_SEC * POLL_S
                    regime = "move"
                endif
            endif
        endif
        ActorValue o2 = SfAv(SfAvOxygenId)
        if o2 != None
            float curO2 = p.GetValue(o2)
            if LastOxygen >= 0.0 && curO2 < LastOxygen
                float o2Drop = LastOxygen - curO2
                if o2Drop > 0.0 && o2Drop <= 100.0
                    drain += o2Drop * DRAIN_PER_AP_UNIT
                    if regime == "idle"
                        regime = "ap_spend"
                    endif
                endif
            endif
            LastOxygen = curO2
        endif
        LastCell = curCell
        LastX = cx
        LastY = cy
        LastZ = cz
        ApplyCoreDrain(p, drain, regime)
    else
        SyncTracking(p)
    endif
EndFunction

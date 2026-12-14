Scriptname FO4SF_VaultGateQuest extends Quest
{The yellow gate at the foot of the Vault 111 walkway gives way when walked into (D-V111-06, D-V111-07; the owner's note
 of 13 Dec 2026, "this is the gate i meant"; scripts/newgame/PARITY-vault-gate.md).

 DON'T REPEAT. (1) The first conversion kept Fallout 4's own collision layer on the frozen leaves: Starfield's player
 walks straight through that layer (owner, 17 Oct: "gates that are supposed to have walking physics don't have it").
 (2) The repair wrote the frozen leaves as plain static bodies: a solid rail across the walkway that has to be climbed
 (owner, 13 Dec: "the gate to the ramp still is solid and makes me climb it"). Fallout 4's gate is neither: it is two
 leaves on hinges that the player pushes open. Neither attempt moved anything.

 This quest moves them. FO4SFVaultGate.esm (scripts/newgame/make_vault_gate.py) places the two leaves as two objects of
 their own, each with its own collision and its origin on its hinge, and switches the one-piece gate off. While the
 player is in the gate's cell the quest looks every NearInterval seconds: inside OpenRadius of the gate's line both
 leaves turn OpenAngle about their hinges, away from the side the player stands on, in SwingSteps steps; once the
 player is past CloseRadius for CloseDelay seconds they turn back. A leaf is turned as a whole object, so its collision
 turns with it (D-V111-07). No mission stage is read: the gate works in every mode (D-WORLD-21).

 Not Fallout 4's own mechanism (a physics hinge pushed by the body): stand-in S-49, and the gap in the parity file.
 Every swing writes one line to the user log "fo4sf_gate".}

ObjectReference Property LeafA Auto Const Mandatory
{The leaf whose hinge is hinge A (FO4SFVaultGate.esm 0x802).}

ObjectReference Property LeafB Auto Const Mandatory
{The other leaf (0x803). Closed, the two leaves meet between the hinges.}

int Property OldGateId = 0x001317 Auto Const
{The one-piece converted gate in OldGatePlugin: the plugin starts it disabled and this quest keeps it so.}
string Property OldGatePlugin = "FO4Port.esm" Auto Const

float Property OpenRadius = 2.2 Auto Const
{Metres from the gate's line at which it opens. A look is the interval plus about five frames of reads (the two cell
 reads and the player's position): near 0.2 s at 60 frames a second, about 1 m of a run. UNPROVEN in game.}
float Property CloseRadius = 3.5 Auto Const
float Property SideReach = 1.0 Auto Const
{How far past either hinge, along the gate's line, still counts as walking at the gate.}
float Property HeightBand = 2.5 Auto Const
float Property OpenAngle = 85.0 Auto Const
int Property SwingSteps = 4 Auto Const
float Property SwingStepSeconds = 0.04 Auto Const
float Property CloseDelay = 2.0 Auto Const
float Property NearInterval = 0.1 Auto Const
float Property FarInterval = 2.0 Auto Const
bool Property ClockwiseAngles = True Auto Const
{A positive Z angle turns an object clockwise seen from above (the engine's heading rule). If a game row shows the
 leaves swinging TOWARDS the player, this is the one value to flip.}

string LogName = "fo4sf_gate"
bool captured = False
float closedA = 0.0
float closedB = 0.0
float hingeAX = 0.0
float hingeAY = 0.0
float hingeAZ = 0.0
float hingeBX = 0.0
float hingeBY = 0.0
bool open = False
int openSide = 0
float leftAt = -1.0
bool busy = False
bool oldGateOff = False
int swings = 0

Event OnQuestInit()
    Debug.OpenUserLog(LogName)
    Trace("init leafA=" + LeafA + " leafB=" + LeafB)
    StartTimer(FarInterval, 1)
EndEvent

Event OnTimer(int aiTimerID)
    if aiTimerID != 1
        return
    endif
    float next = FarInterval
    if !busy
        busy = True
        next = Look(Game.GetPlayer())
        busy = False
    endif
    StartTimer(next, 1)
EndEvent

float Function Look(Actor player)
{One look. Returns the seconds until the next one.}
    if player == None || LeafA == None || LeafB == None
        return FarInterval
    endif
    Cell gateCell = LeafA.GetParentCell()
    if gateCell == None || player.GetParentCell() != gateCell
        if open
            Swing(False, 0, player)                           ; nobody is there to see it: shut for the next visit
        endif
        oldGateOff = False                                    ; looked at again on the next visit
        return FarInterval
    endif
    KeepOldGateOff()
    if !captured
        captured = True
        closedA = LeafA.GetAngleZ()
        closedB = LeafB.GetAngleZ()
        hingeAX = LeafA.GetPositionX()
        hingeAY = LeafA.GetPositionY()
        hingeAZ = LeafA.GetPositionZ()
        hingeBX = LeafB.GetPositionX()
        hingeBY = LeafB.GetPositionY()
        Trace("closed angles a=" + closedA + " b=" + closedB + " hinge_a=" + hingeAX + " " + hingeAY + " " + hingeAZ + " hinge_b=" + hingeBX + " " + hingeBY)
    endif
    ; the hinges never move (a leaf turns about its own origin): read once, with the closed angles. Each read of a
    ; reference is answered about once a frame (FO4SF_MapMarkers, 31 Oct), so a look that read both leaves every time
    ; took ten frames and a running player covered well over a metre between looks (second reader, 13 Dec)
    float ax = hingeAX
    float ay = hingeAY
    float bx = hingeBX
    float by = hingeBY
    float px = player.GetPositionX()
    float py = player.GetPositionY()
    float across = GateAcross(ax, ay, bx, by, px, py)
    float along = GateAlong(ax, ay, bx, by, px, py)
    float half = GateHalfWidth(ax, ay, bx, by)
    float dz = player.GetPositionZ() - hingeAZ
    float reach = across
    if reach < 0.0
        reach = -reach
    endif
    if along < 0.0
        along = -along
    endif
    bool level = dz > -HeightBand && dz < HeightBand
    bool inLane = along <= half + SideReach
    if !open
        if level && inLane && reach <= OpenRadius
            int side = 1
            if across < 0.0
                side = -1
            endif
            Swing(True, side, player)
        endif
    elseif !level || !inLane || reach > CloseRadius
        float now = Utility.GetCurrentRealTime()
        if leftAt < 0.0 || now < leftAt
            leftAt = now
        elseif now - leftAt >= CloseDelay
            Swing(False, 0, player)
        endif
    else
        leftAt = -1.0
    endif
    return NearInterval
EndFunction

float Function GateHalfWidth(float ax, float ay, float bx, float by)
    float dx = bx - ax
    float dy = by - ay
    return Math.Sqrt(dx * dx + dy * dy) * 0.5
EndFunction

float Function GateAlong(float ax, float ay, float bx, float by, float px, float py)
{The player's distance from the gate's middle, measured along the line from hinge A to hinge B (signed).}
    float dx = bx - ax
    float dy = by - ay
    float len = Math.Sqrt(dx * dx + dy * dy)
    if len <= 0.0001
        return 0.0
    endif
    return ((px - (ax + bx) * 0.5) * dx + (py - (ay + by) * 0.5) * dy) / len
EndFunction

float Function GateAcross(float ax, float ay, float bx, float by, float px, float py)
{The player's distance from the gate's line (signed): positive on the side the normal (-uy, ux) points to, where u is
 the direction from hinge A to hinge B.}
    float dx = bx - ax
    float dy = by - ay
    float len = Math.Sqrt(dx * dx + dy * dy)
    if len <= 0.0001
        return 0.0
    endif
    return ((px - (ax + bx) * 0.5) * (-dy) + (py - (ay + by) * 0.5) * dx) / len
EndFunction

float Function LeafTurn(bool leafIsA, int side)
{The signed angle, in degrees, that takes a leaf's free end AWAY from the side the player stands on. With a clockwise
 positive angle a turn of +t moves leaf A's free end (which points from A to B) towards -normal, and leaf B's (which
 points from B to A) towards +normal; so leaf A turns by +side * OpenAngle and leaf B by -side * OpenAngle. The other
 angle rule flips both.}
    float t = OpenAngle * side
    if !leafIsA
        t = -t
    endif
    if !ClockwiseAngles
        t = -t
    endif
    return t
EndFunction

Function Swing(bool toOpen, int side, Actor player)
    int useSide = side
    if !toOpen
        useSide = openSide
    endif
    float turnA = LeafTurn(True, useSide)
    float turnB = LeafTurn(False, useSide)
    int steps = SwingSteps
    if steps < 1
        steps = 1
    endif
    int k = 1
    while k <= steps
        float part = (k as float) / (steps as float)
        if !toOpen
            part = 1.0 - part
        endif
        LeafA.SetAngle(0.0, 0.0, closedA + turnA * part)
        LeafB.SetAngle(0.0, 0.0, closedB + turnB * part)
        if k < steps && SwingStepSeconds > 0.0
            Utility.Wait(SwingStepSeconds)
        endif
        k += 1
    endwhile
    open = toOpen
    leftAt = -1.0
    swings += 1
    if toOpen
        openSide = side
        Trace("open side=" + side + " turn_a=" + turnA + " turn_b=" + turnB + " player=" + player.GetPositionX() + " " + player.GetPositionY() + " " + player.GetPositionZ() + " swings=" + swings)
    else
        openSide = 0
        Trace("closed a=" + LeafA.GetAngleZ() + " b=" + LeafB.GetAngleZ() + " swings=" + swings)
    endif
EndFunction

Function KeepOldGateOff()
    if oldGateOff || OldGateId == 0
        return
    endif
    oldGateOff = True
    ObjectReference old = Game.GetFormFromFile(OldGateId, OldGatePlugin) as ObjectReference
    if old != None && !old.IsDisabled()
        old.DisableNoWait(False)
        Trace("one-piece gate " + old + " switched off")
    endif
    if LeafA.IsDisabled()
        LeafA.EnableNoWait(False)
    endif
    if LeafB.IsDisabled()
        LeafB.EnableNoWait(False)
    endif
EndFunction

Function Trace(string msg)
    Debug.TraceUser(LogName, "FO4SF_GATE rt=" + Utility.GetCurrentRealTime() + " " + msg)
EndFunction

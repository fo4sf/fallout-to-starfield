Scriptname FO4SF_PlacementLive Hidden
{fix2 (14 Dec 2026, loads lane). The second half of the shared placement helper (owner rule 6): the moves that save a
loading menu. FO4SF_Placement.psc stays byte-frozen (register S-36, tests/test_v111_exit_phase2.py), so nothing of it
is changed and its raw-frame footprint guard is repeated here, not loosened.

DON'T REPEAT (owner run 13 Dec 2026):
  1. Every SetPosition and every SetAngle on the player was followed by its own loading menu (lift exit: six opens in
     about 15 s; every exterior door: three). A turn is made only when the player does not already face the wanted way.
  2. Candidate 2h-4: a MoveTo onto a marker AUTHORED at merged coordinates hung the game for good (planet manager lock).
     Nothing here moves the player onto such a marker: the anchor must read outside the footprint (raw frame), as in
     FO4SF_Placement, and the one-move function is called only where a script property switches it on.
  3. A log line that says "moved" is not a landing: every caller reads the player's position back and falls back to the
     two-step way (MoveTo, then SetPosition) when the one move did not land on the spot.}

float Function HeadingOff(float have, float want) Global
{The smaller angle between two headings, 0 to 180 degrees (each heading within one turn of the other).}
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

Function LogLive(string logName, string msg) Global
    if logName == ""
        return
    endif
    Debug.OpenUserLog(logName)
    Debug.TraceUser(logName, msg)
EndFunction

bool Function IsAtSpot(Actor player, float x, float y, float z, float tolSq, float fallDrop) Global
{True when the player stands within sqrt(tolSq) metres of (x, y) and between fallDrop below and 3 m above z.}
    if player == None
        return false
    endif
    float dx = player.GetPositionX() - x
    float dy = player.GetPositionY() - y
    float dz = player.GetPositionZ() - z
    return (dx * dx + dy * dy <= tolSq) && (dz > -fallDrop) && (dz < 3.0)
EndFunction

bool Function TurnIfNeeded(Actor player, float headingDeg, float tolDeg, string what, string logName = "fo4sf_newgame") Global
{SetAngle on the player only when their heading is farther than tolDeg from headingDeg. True when the turn was made.
 One log line either way: a SetAngle on the player is a loading-menu cycle.}
    if player == None
        return false
    endif
    float have = player.GetAngleZ()
    float off = HeadingOff(have, headingDeg)
    bool turn = off > tolDeg
    if turn
        player.SetAngle(0.0, 0.0, headingDeg)
    endif
    LogLive(logName, "place turn=" + what + " set_angle=" + turn + " heading_was=" + have + " heading_want=" + headingDeg + " off_deg=" + off + " tol_deg=" + tolDeg)
    return turn
EndFunction

bool Function SetPlayerMergedPositionKeepHeading(Actor player, float rawX, float rawY, float z, float headingDeg, float mergeOffX, float mergeOffY, float tolDeg, string what, string logName = "fo4sf_newgame") Global
{FO4SF_Placement.SetPlayerMergedPosition with the turn made only when needed (TurnIfNeeded). Same first log line.
 The position is always set; the answer is whether the TURN was made (true = a second call on the player).}
    if player == None
        return false
    endif
    float mx = FO4SF_Placement.ToMergedX(rawX, mergeOffX)
    float my = FO4SF_Placement.ToMergedY(rawY, mergeOffY)
    player.SetPosition(mx, my, z)
    LogLive(logName, "place move=" + what + " target=" + mx + " " + my + " " + z + " frame=merged inside_footprint=" + FO4SF_Placement.IsInsideMergedFootprint(mx, my) + " cell=" + player.GetParentCell())
    return TurnIfNeeded(player, headingDeg, tolDeg, what, logName)
EndFunction

bool Function MovePlayerToExteriorAnchorKeepHeading(Actor player, ObjectReference anchor, string what, string logName = "fo4sf_newgame", bool holdFade = true) Global
{FO4SF_Placement.MovePlayerToExteriorAnchor with the player's own heading kept (the anchor's rotation is not matched).
 Same guard and same first log line.}
    if player == None || anchor == None
        return false
    endif
    float ax = anchor.GetPositionX()
    float ay = anchor.GetPositionY()
    float az = anchor.GetPositionZ()
    bool inside = FO4SF_Placement.IsInsideMergedFootprint(ax, ay)
    Cell anchorCell = anchor.GetParentCell()
    LogLive(logName, "place move=" + what + " target=" + ax + " " + ay + " " + az + " frame=raw inside_footprint=" + inside + " cell=" + anchorCell + " match_rotation=false")
    if inside
        LogLive(logName, "place refused reason=inside_merged_footprint move=" + what + " target=" + ax + " " + ay + " " + az + " cell=" + anchorCell)
        return false
    endif
    if holdFade
        FO4SF_Placement.BeginHeldTransferFade()
    endif
    anchor.Enable(False)
    player.MoveTo(anchor, 0.0, 0.0, 0.0, False, False)
    return true
EndFunction

bool Function MovePlayerToMergedSpot(Actor player, ObjectReference anchor, float mx, float my, float mz, string what, string logName = "fo4sf_newgame", bool holdFade = true, bool matchRotation = true, float mergeOffX = -1200.0, float mergeOffY = -2700.0) Global
{ONE move of the player to a spot inside the merged footprint: MoveTo the anchor with the offset from the anchor's own
 spot to (mx, my, mz). The anchor is a core reference that reads raw-frame numbers and stands, once it is in the
 player's world, at those numbers plus the merge offset (13 Dec: the Vault 111 marker read -1275.31 1305.28 and stood
 14.4 m from the pad at -2467.78 -1406.92). UNPROVEN in the game until a probe row: whether a MoveTo with an offset
 lands there in one loading menu. Refused, with one log line, when the anchor reads inside the footprint (the guard of
 FO4SF_Placement) or the spot is not inside it. The caller reads the landing back and falls back to SetPosition.}
    if player == None || anchor == None
        return false
    endif
    float ax = anchor.GetPositionX()
    float ay = anchor.GetPositionY()
    float az = anchor.GetPositionZ()
    bool anchorInside = FO4SF_Placement.IsInsideMergedFootprint(ax, ay)
    bool spotInside = FO4SF_Placement.IsInsideMergedFootprint(mx, my)
    float offX = mx - FO4SF_Placement.ToMergedX(ax, mergeOffX)
    float offY = my - FO4SF_Placement.ToMergedY(ay, mergeOffY)
    float offZ = mz - az
    Cell anchorCell = anchor.GetParentCell()
    LogLive(logName, "place one_move=" + what + " anchor=" + ax + " " + ay + " " + az + " frame=raw anchor_inside_footprint=" + anchorInside + " spot=" + mx + " " + my + " " + mz + " spot_inside_footprint=" + spotInside + " offset=" + offX + " " + offY + " " + offZ + " match_rotation=" + matchRotation + " anchor_world=" + anchor.GetWorldSpace() + " cell=" + anchorCell)
    if anchorInside
        LogLive(logName, "place refused reason=inside_merged_footprint move=" + what + " target=" + ax + " " + ay + " " + az + " cell=" + anchorCell)
        return false
    endif
    if !spotInside
        LogLive(logName, "place refused reason=spot_outside_merged_footprint move=" + what + " spot=" + mx + " " + my + " " + mz)
        return false
    endif
    if holdFade
        FO4SF_Placement.BeginHeldTransferFade()
    endif
    anchor.Enable(False)
    player.MoveTo(anchor, offX, offY, offZ, matchRotation, False)
    return true
EndFunction

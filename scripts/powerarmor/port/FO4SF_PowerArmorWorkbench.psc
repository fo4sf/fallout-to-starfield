Scriptname FO4SF_PowerArmorWorkbench extends ObjectReference
{Port-first (D-RULE-11) adaptation of Fallout 4 PowerArmorWorkbench.psc (00157FEB / PArig02.nif)
 for Starfield's WorkbenchArmor (002B6A62, WBDT 7) callback.
 Preserves FO4's Inactive / Entering / InUse state machine, 60.0-unit OnLoad snap, 500.0-unit
 OnActivate snap, AddDependentAnimatedObjectReference, SetLinkedRef, 8.0 s EnterFailsafeTimer (13),
 3.0 s ExitingPowerArmorTimer (14) with activatingActor.SwitchToPowerArmor(None), and UndoWorkbenchStuff.
 Replaces FO4-only TutorialScript cast with clean WorkbenchArmor WBDT 7 activation callback.}

Keyword Property powerArmorFurnitureKW Auto
Keyword Property workbenchAnimKeyword Auto
Keyword Property workbenchKeyword Auto
Keyword Property ignoreWorkbenchDataKeyword Auto
Keyword Property powerArmorKW Auto
Keyword Property LinkedWorkbenchContainerKeyword Auto
Keyword Property AnimFurnWorkbenchPowerArmor Auto

ObjectReference powerArmorWorkingOn
Actor activatingActor

int ActivateLock = 0
int EnterFailsafeTimer = 13
float EnterFailsafeTimeout = 8.0

bool ExitingPowerArmor = false
int ExitingPowerArmorTimer = 14 Const
float ExitingPowerArmorTime = 3.0 Const

string LogName = "FO4SFPAPort"

Function TraceWb(string msg)
    string line = "FO4SFPAPORT rt=" + Utility.GetCurrentRealTime() + " station " + msg + " end=true"
    if !Debug.TraceUser(LogName, line)
        Debug.OpenUserLog(LogName)
        Debug.TraceUser(LogName, line)
    endif
EndFunction

Event OnInit()
    BlockActivation(true, false)
EndEvent

Event OnLoad()
    ObjectReference[] nearbyPowerArmors = FindAllReferencesWithKeyword(powerArmorFurnitureKW, 60.0)
    if nearbyPowerArmors != None && nearbyPowerArmors.Length > 0
        ObjectReference nearestPowerArmor = None
        float fnearestDistance = 9999.0
        int i = 0
        while i < nearbyPowerArmors.Length
            float fcurrentDistance = GetDistance(nearbyPowerArmors[i])
            if fcurrentDistance < fnearestDistance
                nearestPowerArmor = nearbyPowerArmors[i]
                fnearestDistance = fcurrentDistance
            endif
            i += 1
        endwhile
        if nearestPowerArmor != None
            nearestPowerArmor.MoveTo(Self)
            if AnimFurnWorkbenchPowerArmor != None
                Self.AddKeyword(AnimFurnWorkbenchPowerArmor)
            endif
            TraceWb("onload_snap frame=" + nearestPowerArmor.GetFormID() + " dist=" + fnearestDistance)
        endif
    else
        if AnimFurnWorkbenchPowerArmor != None
            Self.RemoveKeyword(AnimFurnWorkbenchPowerArmor)
        endif
    endif
EndEvent

auto STATE Inactive
    Event OnActivate(ObjectReference akActionRef)
        Actor p = Game.GetPlayer()
        if ActivateLock == 0 && p != None && akActionRef == (p as ObjectReference)
            ActivateLock = 1
            activatingActor = p
            if !ExitingPowerArmor
                bool wearingPa = (powerArmorKW != None && activatingActor.WornHasKeyword(powerArmorKW))
                if !wearingPa
                    ObjectReference[] nearbyPowerArmors = FindAllReferencesWithKeyword(powerArmorFurnitureKW, 500.0)
                    ObjectReference nearestPowerArmor = None
                    if nearbyPowerArmors != None && nearbyPowerArmors.Length > 0
                        float fnearestDistance = 999999999.0
                        int i = 0
                        while i < nearbyPowerArmors.Length
                            float fcurrentDistance = GetDistance(nearbyPowerArmors[i])
                            if fcurrentDistance < fnearestDistance && nearbyPowerArmors[i].IsEnabled()
                                nearestPowerArmor = nearbyPowerArmors[i]
                                fnearestDistance = fcurrentDistance
                            endif
                            i += 1
                        endwhile
                    endif

                    if nearestPowerArmor != None
                        nearestPowerArmor.MoveTo(Self)
                        if workbenchAnimKeyword != None
                            nearestPowerArmor.AddKeyword(workbenchAnimKeyword)
                        endif
                        if workbenchKeyword != None
                            nearestPowerArmor.AddKeyword(workbenchKeyword)
                        endif
                        if powerArmorFurnitureKW != None
                            nearestPowerArmor.RemoveKeyword(powerArmorFurnitureKW)
                        endif
                        if ignoreWorkbenchDataKeyword != None
                            nearestPowerArmor.RemoveKeyword(ignoreWorkbenchDataKeyword)
                        endif
                        activatingActor.AddDependentAnimatedObjectReference(Self)
                        if LinkedWorkbenchContainerKeyword != None
                            nearestPowerArmor.SetLinkedRef(Self, LinkedWorkbenchContainerKeyword)
                        endif
                        powerArmorWorkingOn = nearestPowerArmor
                        TraceWb("workbench_callback mode=WorkbenchArmor_WBDT7 frame=" + nearestPowerArmor.GetFormID())
                        ; Starfield WorkbenchArmor WBDT 7 callback: briefly release BlockActivation and activate Self
                        ; so Starfield's native armor workbench UI opens cleanly while frame is docked.
                        Self.BlockActivation(false)
                        Self.Activate(akActionRef, true)
                        Self.BlockActivation(true, false)
                        RegisterForRemoteEvent(activatingActor, "OnSit")
                        StartTimer(EnterFailsafeTimeout, EnterFailsafeTimer)
                        gotoState("Entering")
                    else
                        Debug.Notification("You must have Power Armor nearby to use the Power Armor Station.")
                        TraceWb("no_nearby_frame radius=500")
                    endif
                else
                    Debug.Notification("You must exit your Power Armor before using the Power Armor Station.")
                    TraceWb("force_exit_call=SwitchToPowerArmor_None")
                    ExitingPowerArmor = true
                    StartTimer(ExitingPowerArmorTime, ExitingPowerArmorTimer)
                    activatingActor.SwitchToPowerArmor(None)
                endif
            endif
            ActivateLock = 0
        endif
    EndEvent

    Event OnTimer(int aiTimerID)
        if aiTimerID == ExitingPowerArmorTimer
            ExitingPowerArmor = false
        endif
    EndEvent
EndState

STATE Entering
    Event OnTimer(int aiTimerID)
        if aiTimerID == EnterFailsafeTimer
            gotoState("Inactive")
            if activatingActor != None
                UnregisterForRemoteEvent(activatingActor, "OnSit")
            endif
            UndoWorkbenchStuff()
            TraceWb("enter_timeout_reset")
        endif
    EndEvent

    Event Actor.OnSit(Actor akSender, ObjectReference akActionRef)
        if akSender == activatingActor
            gotoState("InUse")
            CancelTimer(EnterFailsafeTimer)
            UnregisterForRemoteEvent(activatingActor, "OnSit")
            RegisterForRemoteEvent(activatingActor, "OnGetUp")
            TraceWb("entered_bench")
        endif
    EndEvent

    Event OnActivate(ObjectReference akActionRef)
        ; Ignore re-entrant activate while entering
    EndEvent
EndState

STATE InUse
    Event OnActivate(ObjectReference akActionRef)
        ; Ignore activate while bench is in use
    EndEvent
EndState

Event Actor.OnSit(Actor akSender, ObjectReference akActionRef)
EndEvent

Event Actor.OnGetUp(Actor akSender, ObjectReference akActionRef)
    if akSender == activatingActor
        gotoState("Inactive")
        UnregisterForRemoteEvent(activatingActor, "OnGetUp")
        UndoWorkbenchStuff()
        TraceWb("exited_bench")
    endif
EndEvent

Function UndoWorkbenchStuff()
    if powerArmorWorkingOn != None
        if workbenchAnimKeyword != None
            powerArmorWorkingOn.RemoveKeyword(workbenchAnimKeyword)
        endif
        if workbenchKeyword != None
            powerArmorWorkingOn.RemoveKeyword(workbenchKeyword)
        endif
        if powerArmorFurnitureKW != None
            powerArmorWorkingOn.AddKeyword(powerArmorFurnitureKW)
        endif
        if ignoreWorkbenchDataKeyword != None
            powerArmorWorkingOn.AddKeyword(ignoreWorkbenchDataKeyword)
        endif
        if activatingActor != None
            activatingActor.RemoveDependentAnimatedObjectReference(powerArmorWorkingOn)
        endif
        if LinkedWorkbenchContainerKeyword != None
            powerArmorWorkingOn.SetLinkedRef(None, LinkedWorkbenchContainerKeyword)
        endif
        powerArmorWorkingOn = None
        activatingActor = None
    endif
EndFunction

Scriptname FO4SF_PABatteryInsertScript extends ObjectReference
{Port-first (D-RULE-11) adaptation of Fallout 4 PowerArmorBatteryInsertScript.psc for Starfield.
 Preserves FO4's exact waitingForBattery -> playingBatteryAnim -> FinishCoreInsertion state machine,
 16.0 s failsafe timer (ID 12), inventory filter on isPowerArmorBattery (0005BDAA), InputEnableLayer,
 keyword swap, and OnGetUp completion, plus Starfield runtime ref AddKeyword(FurnitureTypePowerArmor)
 ensure callback and optional StartsWithCore seeding for FO4 00034309 parity.}

Keyword Property batteryItemKW Auto
Keyword Property batteryInsertAnimKW Auto
Keyword Property firstPersonKW Auto
Keyword Property PlayerPathToFurniture Auto
Keyword Property powerArmorFurnitureKW Auto
MiscObject Property FusionCoreItem Auto
Bool Property StartsWithCore = False Auto

Int Property numBatteryAdds = 0 Auto

Float InsertFailTimeout = 16.0
Int InsertFailTimer = 12
Bool CoreSeeded = False

InputEnableLayer insertingDisableLayer

Function EnsureFurnitureKeywordOnRef()
    ; Starfield's HasKeyword ignores base-list keywords on some FURN references until added on the ref.
    if powerArmorFurnitureKW != None && !Self.HasKeyword(powerArmorFurnitureKW)
        Self.AddKeyword(powerArmorFurnitureKW)
    endif
EndFunction

Function FinishCoreInsertion()
    CancelTimer(InsertFailTimer)
    Actor p = Game.GetPlayer()
    if p != None
        if batteryInsertAnimKW != None
            p.RemoveKeyword(batteryInsertAnimKW)
        endif
        p.SetAnimationVariableBool("bRenderFirstPersonInWorld", false)
        UnregisterForRemoteEvent(p, "OnGetUp")
    endif
    if batteryInsertAnimKW != None
        RemoveKeyword(batteryInsertAnimKW)
    endif
    if firstPersonKW != None
        RemoveKeyword(firstPersonKW)
    endif
    if PlayerPathToFurniture != None
        RemoveKeyword(PlayerPathToFurniture)
    endif
    if powerArmorFurnitureKW != None
        AddKeyword(powerArmorFurnitureKW)
    endif
    Self.BlockActivation(false)
    if insertingDisableLayer != None
        insertingDisableLayer.Reset()
        insertingDisableLayer.Delete()
        insertingDisableLayer = None
    endif
    gotoState("waitingForBattery")
    numBatteryAdds = 0
EndFunction

Event OnLoad()
    EnsureFurnitureKeywordOnRef()
    if StartsWithCore && !CoreSeeded && FusionCoreItem != None
        CoreSeeded = True
        if Self.GetItemCount(FusionCoreItem) == 0
            Self.AddItem(FusionCoreItem, 1, true)
        endif
    endif
    if Is3DLoaded() && batteryItemKW != None
        AddInventoryEventFilter(batteryItemKW)
    endif
EndEvent

Event OnUnload()
    RemoveAllInventoryEventFilters()
EndEvent

auto STATE waitingForBattery
    Event OnItemAdded(Form akBaseItem, int aiItemCount, ObjectReference akItemReference, ObjectReference akSourceContainer, int aiTransferReason)
        Actor p = Game.GetPlayer()
        if akBaseItem == None || p == None
            return
        endif
        if Is3DLoaded() && batteryItemKW != None && akBaseItem.HasKeyword(batteryItemKW) && akSourceContainer == (p as ObjectReference) && numBatteryAdds < 1
            numBatteryAdds = numBatteryAdds + 1
            gotoState("playingBatteryAnim")
            insertingDisableLayer = InputEnableLayer.Create()
            if insertingDisableLayer != None
                insertingDisableLayer.DisablePlayerControls()
            endif
            if batteryInsertAnimKW != None
                p.AddKeyword(batteryInsertAnimKW)
                Self.AddKeyword(batteryInsertAnimKW)
            endif
            if firstPersonKW != None
                Self.AddKeyword(firstPersonKW)
            endif
            if PlayerPathToFurniture != None
                Self.AddKeyword(PlayerPathToFurniture)
            endif
            if powerArmorFurnitureKW != None
                Self.RemoveKeyword(powerArmorFurnitureKW)
            endif
            p.SetAnimationVariableBool("bRenderFirstPersonInWorld", true)
            Self.Activate(p)
            RegisterForRemoteEvent(p, "OnGetUp")
            StartTimer(InsertFailTimeout, InsertFailTimer)
        endif
    EndEvent
EndState

STATE playingBatteryAnim
    Event OnTimer(int aiTimerID)
        if aiTimerID == InsertFailTimer
            FinishCoreInsertion()
        endif
    EndEvent
EndState

Event Actor.OnGetUp(Actor akSender, ObjectReference akFurniture)
    if akFurniture == Self
        FinishCoreInsertion()
    endif
EndEvent

Scriptname FO4SF_CombatInput Hidden
{Global zero-argument entry points dispatched by FO4SFCombat.dll (IVirtualMachine::DispatchStaticCall slot 0x2F)
 when the player presses VatsKey ('V') or AmmoKey ('N') during active gameplay.
 fix1 (14 Dec 2026): the DLL was installed without this script and without FO4SFCombat.esm (13 Dec owner run:
 "Cannot open store for class FO4SF_CombatInput" on every V press). With the script present and the plugin
 absent, each press now writes one plain line and does nothing else: no lookup in a plugin that is not there.}

FO4SF_CombatQuest Function FindQuest(string which) global
    if !Game.IsPluginInstalled("FO4SFCombat.esm")
        Debug.Trace("FO4SF_COMBATINPUT key=" + which + " done=false reason=combat_plugin_not_installed")
        return None
    endif
    FO4SF_CombatQuest q = Game.GetFormFromFile(0x000800, "FO4SFCombat.esm") as FO4SF_CombatQuest
    if q == None
        Debug.Trace("FO4SF_COMBATINPUT key=" + which + " done=false reason=combat_quest_not_found")
    endif
    return q
EndFunction

Function OnVatsKey() global
    FO4SF_CombatQuest q = FindQuest("vats")
    if q != None
        q.ToggleVats()
    endif
EndFunction

Function OnAmmoKey() global
    FO4SF_CombatQuest q = FindQuest("ammo")
    if q != None
        q.CycleAmmoSubtype()
    endif
EndFunction

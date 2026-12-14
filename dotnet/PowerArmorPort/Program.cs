// PowerArmorPort: Phase 3 port-first (D-RULE-11) Power Armor candidate builder, checker & self-test.
//
// Produces TWO cleanly separated ESMs to satisfy D-RULE-12 change 3 (check.md A1):
//   1. FO4SFPowerArmorPort.esm      (master: Starfield.esm ONLY; ADD-ONLY: ZERO overrides of any Starfield record!)
//      Covers all 5 ported FO4 Power Armor systems:
//        (1) Frame furniture & battery insert (FO4 0002079E / 00034309 + FO4SF_PABatteryInsertScript)
//        (2) Getting in & out (PowerArmorRace + FO4SF_PABodyPartData with raw Starfield.esm 0x2EF..0x388 incl. feet,
//            dual-race skin & frame/T-45 armors, SwitchToPowerArmor / SwitchToPowerArmor(None) quest)
//        (3) Power Armor HUD hand-off telemetry AVIFs/globals (paired with staged PowerArmorHUDMenu.swf)
//        (4) Fusion Core (FO4 00075FE4 -> FO4SF_FusionCore + isPowerArmorBattery + drain/swap rules)
//        (5) Power Armor Station (FO4 00157FEB PArig02.nif cloned from WorkbenchArmor WBDT 7 + FO4SF_PowerArmorWorkbench)
//   2. FO4SFPowerArmorDFOBPatch.esm (masters: Starfield.esm, FO4SFPowerArmorPort.esm; BLOCKED ON OWNER YES)
//      Overrides EXACTLY the 4 Power Armor DFOB records (0005C254, 0022BC97, 00140C44, 0015503E) and ZERO other records.
//
// Two build switches (fix2, 14 Dec 2026):
//   --race-subgraphs own       the armor race keeps its own copy of HumanRace's sub-graph blocks (as built so far).
//                              The weapon animation table "fo4sf_parace.txt" must then be in the main archive.
//   --race-subgraphs template  the armor race names HumanRace as its sub-graph template race and holds no sub-graph
//                              block of its own, the shape of Starfield's own ChildRace and HumanCrowdRace. No table.
//   --first-person-arms spacesuit|none   first-person arms for the frame armor (stand-in: Starfield's Mark 1 sleeves
//                              and base gloves; Fallout 4's own first-person frame mesh is not converted yet).
//
// Usage:
//   PowerArmorPort build <Starfield.esm> <out dir> [--control <FURN edid>] [--race-subgraphs own|template]
//                        [--first-person-arms spacesuit|none]
//   PowerArmorPort check <port.esm> <dfob_patch.esm> <Starfield.esm> [--control <FURN edid>]
//   PowerArmorPort fixture <out dir>
//   PowerArmorPort selftest <scratch dir>

using System.Globalization;
using Mutagen.Bethesda.Plugins;
using Mutagen.Bethesda.Plugins.Aspects;
using Mutagen.Bethesda.Plugins.Assets;
using Mutagen.Bethesda.Plugins.Binary.Parameters;
using Mutagen.Bethesda.Plugins.Cache;
using Mutagen.Bethesda.Plugins.Records;
using Mutagen.Bethesda.Starfield;
using Mutagen.Bethesda.Starfield.Assets;
using Noggog;

try
{
    var rest = new List<string>(args);
    string control = PowerArmorPort.DefaultControlEdid;
    string? Take(string flag)
    {
        int i = rest.IndexOf(flag);
        if (i < 0) return null;
        if (i + 1 >= rest.Count) throw new PowerArmorPort.Refusal(flag + " requires a value");
        var v = rest[i + 1];
        rest.RemoveRange(i, 2);
        return v;
    }
    control = Take("--control") ?? control;
    string raceSubgraphs = Take("--race-subgraphs") ?? PowerArmorPort.RaceSubgraphsOwn;
    string firstPersonArms = Take("--first-person-arms") ?? PowerArmorPort.FirstPersonArmsSpacesuit;
    if (raceSubgraphs != PowerArmorPort.RaceSubgraphsOwn && raceSubgraphs != PowerArmorPort.RaceSubgraphsTemplate)
        throw new PowerArmorPort.Refusal("--race-subgraphs must be own or template");
    if (firstPersonArms != PowerArmorPort.FirstPersonArmsSpacesuit && firstPersonArms != PowerArmorPort.FirstPersonArmsNone)
        throw new PowerArmorPort.Refusal("--first-person-arms must be spacesuit or none");

    if (rest.Count == 3 && rest[0] == "build")
        return PowerArmorPort.Build(rest[1], rest[2], control, raceSubgraphs, firstPersonArms);
    if (rest.Count == 4 && rest[0] == "check")
        return PowerArmorPort.Check(rest[1], rest[2], rest[3], control);
    if (rest.Count == 2 && rest[0] == "fixture")
        return PowerArmorPort.Fixture(rest[1]);
    if (rest.Count == 2 && rest[0] == "selftest")
        return PowerArmorPort.SelfTest(rest[1]);
}
catch (PowerArmorPort.Refusal r)
{
    Console.Error.WriteLine("refused: " + r.Message);
    return 1;
}

Console.Error.WriteLine(
    "usage: PowerArmorPort build <Starfield.esm> <out dir> [--control <edid>] [--race-subgraphs own|template] " +
    "[--first-person-arms spacesuit|none] | " +
    "check <port.esm> <dfob_patch.esm> <Starfield.esm> [--control <edid>] | " +
    "fixture <out dir> | selftest <scratch dir>");
return 2;

static class PowerArmorPort
{
    public class Refusal(string message) : Exception(message);

    const StarfieldRelease Release = StarfieldRelease.Starfield;
    static readonly ModKey SfEsm = ModKey.FromFileName("Starfield.esm");
    public static readonly ModKey PortPlugin = ModKey.FromFileName("FO4SFPowerArmorPort.esm");
    public static readonly ModKey DfobPlugin = ModKey.FromFileName("FO4SFPowerArmorDFOBPatch.esm");

    public const string DefaultControlEdid = "NPCChairTech03_Free_270";
    public const string RaceSubgraphsOwn = "own", RaceSubgraphsTemplate = "template";
    public const string FirstPersonArmsSpacesuit = "spacesuit", FirstPersonArmsNone = "none";

    // Local FormID layout of FO4SFPowerArmorPort.esm (kept synchronized with Papyrus & Python verifier)
    const uint CellId = 0x800;
    const uint FrameFurnNoCoreId = 0x801;
    const uint RaceId = 0x802;
    const uint QuestId = 0x803;
    const uint SkinId = 0x804;
    const uint ArmorKeywordId = 0x807;
    const uint FrameArmorId = 0x808;
    const uint BodyPartDataId = 0x809;
    const uint AnimBatteryInsertKwId = 0x80A;
    const uint WorkbenchKwId = 0x80B;
    const uint AnimWorkbenchPaKwId = 0x80C;
    const uint FrameFurnOwnKwId = 0x80D;
    const uint FusionCoreId = 0x80E;
    const uint InPaAvId = 0x80F;
    const uint HudActiveAvId = 0x810;
    const uint FrameFurnWithCoreId = 0x811;
    const uint FusionChargeAvId = 0x812;
    const uint CoreCountAvId = 0x813;
    const uint WorkbenchPaId = 0x814;
    const uint HudSuppressSfGlobId = 0x815;
    const uint PaTorsoId = 0x816;
    const uint PaHelmetId = 0x817;
    const uint PaPackId = 0x818;
    const uint PaLeftArmId = 0x819;
    const uint PaRightArmId = 0x81A;
    const uint PaLeftLegId = 0x81B;
    const uint PaRightLegId = 0x81C;
    const uint NoFallPerkId = 0x81E;

    // Cell references inside FO4SF_PAPortCell
    const uint ControlRefId = 0x820;
    const uint FrameNoCoreRefId = 0x821;
    const uint FrameWithCoreRefId = 0x822;
    const uint StationRefId = 0x823;
    const uint CocRefId = 0x824;
    const uint CoreRef1Id = 0x825;
    const uint CoreRef2Id = 0x826;
    const uint CoreRef3Id = 0x827;
    const uint ArrivalRefId = 0x828;

    // FO4 converted PA ARMAs (dual-race HumanRace + FO4SF_PARace)
    const uint PaFrameArmaId = 0x830;
    const uint PaTorsoArmaId = 0x831;
    const uint PaHelmetArmaId = 0x832;
    const uint PaPackArmaId = 0x833;
    const uint PaLeftArmArmaId = 0x834;
    const uint PaRightArmArmaId = 0x835;
    const uint PaLeftLegArmaId = 0x836;
    const uint PaRightLegArmaId = 0x837;
    const uint PaFrameGlovesArmaId = 0x838;   // first-person hands of the frame (stand-in, fix2)
    const uint FirstSkinCloneArmaId = 0x840;
    const uint FirstTileId = 0x860;

    // EditorIDs
    const string CellEdid = "FO4SF_PAPortCell",
        FrameFurnNoCoreEdid = "FO4SF_PAFrameFurnitureNoCore",
        FrameFurnWithCoreEdid = "FO4SF_PAFrameFurnitureWithCore",
        RaceEdid = "FO4SF_PARace",
        BodyPartDataEdid = "FO4SF_PABodyPartData",
        SkinEdid = "FO4SF_PASkin",
        QuestEdid = "FO4SF_PAPortQuest",
        QuestScript = "FO4SF_PAPortQuest",
        BatteryScript = "FO4SF_PABatteryInsertScript",
        WorkbenchScript = "FO4SF_PowerArmorWorkbench",
        ArmorKeywordEdid = "FO4SF_PAArmorKeyword",
        AnimBatteryInsertKwEdid = "FO4SF_AnimFurnBatteryInsert",
        WorkbenchKwEdid = "FO4SF_PAWorkbenchKeyword",
        AnimWorkbenchPaKwEdid = "FO4SF_AnimFurnWorkbenchPA",
        FrameFurnOwnKwEdid = "FO4SF_Kw_PAFrameFurn",
        FusionCoreEdid = "FO4SF_FusionCore",
        InPaAvEdid = "FO4SF_PAInPowerArmor",
        HudActiveAvEdid = "FO4SF_PAHudActive",
        FusionChargeAvEdid = "FO4SF_PAFusionCharge",
        CoreCountAvEdid = "FO4SF_PACoreCount",
        HudSuppressSfGlobEdid = "FO4SF_PAPortHudSuppressSF",
        WorkbenchPaEdid = "FO4SF_WorkbenchPowerArmor",
        FrameArmorEdid = "FO4SF_PAFrameArmor",
        PaTorsoEdid = "FO4SF_PAT45Torso",
        PaHelmetEdid = "FO4SF_PAT45Helmet",
        PaPackEdid = "FO4SF_PAPack",
        PaLeftArmEdid = "FO4SF_PAT45LeftArm",
        PaRightArmEdid = "FO4SF_PAT45RightArm",
        PaLeftLegEdid = "FO4SF_PAT45LeftLeg",
        PaRightLegEdid = "FO4SF_PAT45RightLeg",
        NoFallPerkEdid = "FO4SF_PANoFallDamagePerk";

    // Converted FO4 asset paths (inside FO4SFPowerArmorPort - Main.ba2)
    const string FrameFurnModelRel = @"fo4sf\powerarmor\powerarmorfurniture.nif",
        StationModelRel = @"fo4sf\powerarmor\parig02.nif",
        FusionCoreModelRel = @"fo4sf\powerarmor\fusioncore.nif",
        PaFrameNifRel = @"fo4sf\powerarmor\frame.nif",
        PaTorsoNifRel = @"fo4sf\powerarmor\t45_body.nif",
        PaHelmetNifRel = @"fo4sf\powerarmor\t45_helmet.nif",
        PaPackNifRel = @"fo4sf\powerarmor\frame_exo.nif",
        PaLeftArmNifRel = @"fo4sf\powerarmor\t45_larm.nif",
        PaRightArmNifRel = @"fo4sf\powerarmor\t45_rarm.nif",
        PaLeftLegNifRel = @"fo4sf\powerarmor\t45_lleg.nif",
        PaRightLegNifRel = @"fo4sf\powerarmor\t45_rleg.nif";

    // Starfield vanilla donors
    const string HumanRaceEdid = "HumanRace",
        HumanBptdEdid = "HumanBodyPartData",
        SkinNakedEdid = "Skin_Naked",
        NakedBodyArmaEdid = "AA_Naked_Body",
        FrameClothesEdid = "Clothes_Crowd_Akila_Fatigues_01_NOTPLAYABLE",
        Mark1BodyEdid = "Spacesuit_Mark1_Body",
        Mark1HelmetEdid = "Spacesuit_Mark1_Helmet",
        Mark1PackEdid = "Spacesuit_Mark1_Backpack",
        BatteryMiscEdid = "Mfg_Tier02_PositronBattery",
        WorkbenchArmorEdid = "WorkbenchArmor",
        MetalActorLargeMatEdid = "MaterialActorMetalLarge",
        StarbornNoFallPerkEdid = "NPC_Starborn_Perk",
        // First-person arms stand-in (fix2): Starfield's own shape is one addon per part, each with its own
        // first-person model (Spacesuit_Mark1_Body: body, gloves, sleeves).
        Mark1BodyArmaEdid = "AA_Spacesuit_Mark1_Body_01",
        SpacesuitGlovesArmaEdid = "AA_SpaceSuit_Gloves_01",
        PaFrameGlovesArmaEdid = "FO4SF_AA_PAFrameGloves1st";

    // Starfield AS-IS Fallout 4 Power Armor keywords (verified same FormID in Fallout4.esm & Starfield.esm)
    const string KwFurnPaEdid = "FurnitureTypePowerArmor",
        KwFrameEdid = "isPowerArmorFrame",
        KwBatteryEdid = "isPowerArmorBattery",
        KwCantWaitEdid = "FurnitureCantWait",
        KwIgnoreWbEdid = "IgnoreWorkbenchData",
        KwScaleOneEdid = "FurnitureScaleActorToOne",
        KwForce1stEdid = "FurnitureForce1stPerson",
        KwForce3rdEdid = "FurnitureForce3rdPerson",
        KwPathToFurnEdid = "PlayerPathToFurniture",
        KwLinkedWbContEdid = "LinkedWorkbenchContainerKeyword",
        KwWbGeneralEdid = "WorkbenchGeneralKeyword";

    // Raw Starfield.esm IDs for engine-created PA limb condition actor values (check.md A9; NEVER Own(id)!)
    static readonly (uint Av, string Name, BodyPart.PartType[] Parts)[] PaConditions =
    {
        (0x2EF, "PowerArmorHeadCondition", new[] { BodyPart.PartType.Head1 }),
        (0x2F0, "PowerArmorTorsoCondition", new[] { BodyPart.PartType.Torso }),
        (0x2F1, "PowerArmorLeftArmCondition", new[] { BodyPart.PartType.LeftArm1 }),
        (0x35D, "PowerArmorRightArmCondition", new[] { BodyPart.PartType.RightArm1 }),
        (0x35E, "PowerArmorLeftLegCondition", new[] { BodyPart.PartType.LeftLeg1, BodyPart.PartType.LeftFoot }),
        (0x388, "PowerArmorRightLegCondition", new[] { BodyPart.PartType.RightLeg1, BodyPart.PartType.RightFoot }),
    };

    // Exact 4 DFOB overrides isolated in FO4SFPowerArmorDFOBPatch.esm (check.md A1, D-RULE-12 change 3)
    static readonly (uint SfId, string Edid, uint PortTargetId)[] CompanionDfobTargets =
    {
        (0x05C254, "PowerArmorRace_DO", RaceId),
        (0x22BC97, "PowerArmorDefaultFrameFurniture_DO", FrameFurnNoCoreId),
        (0x140C44, "PowerArmorArmorKeyword_DO", ArmorKeywordId),
        (0x15503E, "PowerArmorDefaultFrameArmor_DO", FrameArmorId),
    };

    // Starfield interior cell geometry donors
    const uint FloorStat = 0x050776, OmniLight = 0x03D38C, CocMarker = 0x000032, XMarker = 0x00003B,
        LightingTemplate = 0x006658, ImageSpace = 0x122393, MetalActorLargeMatId = 0x09150B;
    const float TileStep = 8f, LightZ = 4.2f;

    static readonly P3Float CocPos = new(-5.5f, 0f, 0.1f),
        ControlPos = new(0f, 3.0f, 0f),
        FrameNoCorePos = new(1.5f, -1.5f, 0f),
        FrameWithCorePos = new(1.5f, -4.0f, 0f),
        StationPos = new(4.5f, 0.5f, 0f);
    static readonly ushort[] QuestStages = { 10, 20, 30, 40, 50 };

    static FormKey Own(uint id) => new(PortPlugin, id);
    static FormKey Sf(uint id) => new(SfEsm, id);
    static string Hex(FormKey? k) => k is { } f && !f.IsNull ? $"{f.ID:X6}:{f.ModKey.FileName}" : "none";

    static FormKey? PaAvFor(BodyPart.PartType t)
    {
        foreach (var (av, _, parts) in PaConditions)
            if (parts.Contains(t)) return Sf(av);
        return null;
    }

    static IStarfieldModDisposableGetter OpenMod(string path, params ModKey[] masters)
    {
        var styles = new Cache<IModMasterStyledGetter, ModKey>(x => x.ModKey);
        foreach (var m in masters)
            styles.Set(new KeyedMasterStyle(m, MasterStyle.Full));
        return StarfieldMod.CreateFromBinaryOverlay(path, Release, new BinaryReadParameters { MasterFlagsLookup = styles });
    }

    static T One<T>(IEnumerable<T> items, string edid, string what) where T : IMajorRecordGetter
    {
        var hits = items.Where(x => string.Equals(x.EditorID, edid, StringComparison.OrdinalIgnoreCase)).ToList();
        if (hits.Count != 1)
            throw new Refusal($"{hits.Count} {what} named {edid} in Starfield.esm (expected 1)");
        return hits[0];
    }

    static ScriptObjectProperty ObjProp(string name, FormKey target) => new()
    {
        Name = name,
        Flags = ScriptProperty.Flag.Edited,
        Object = new FormLink<IStarfieldMajorRecordGetter>(target),
    };

    static void SyncKeywordsAndAdd(
        ref ExtendedList<IFormLinkGetter<IKeywordGetter>>? list,
        ExtendedList<AComponent> components,
        params FormKey[] add)
    {
        var kwList = list ?? new ExtendedList<IFormLinkGetter<IKeywordGetter>>();
        foreach (var k in add)
            if (!kwList.Any(x => x.FormKey == k))
                kwList.Add(new FormLink<IKeywordGetter>(k));
        list = kwList;
        var comp = components.OfType<KeywordFormComponent>().FirstOrDefault();
        if (comp == null)
        {
            comp = new KeywordFormComponent();
            components.Add(comp);
        }
        var held = (comp.Keywords ?? new ExtendedList<IFormLinkGetter<IKeywordGetter>>()).Select(k => k.FormKey).ToList();
        var merged = kwList.Select(k => k.FormKey).Concat(held.Where(h => !kwList.Any(k => k.FormKey == h))).ToList();
        comp.Keywords = new ExtendedList<IFormLinkGetter<IKeywordGetter>>(
            merged.Select(k => (IFormLinkGetter<IKeywordGetter>)new FormLink<IKeywordGetter>(k)));
    }

    static Armor DuplicateArmorClean(IArmorGetter tmpl, uint id, string edid, string? plainName)
    {
        var a = (Armor)tmpl.Duplicate(Own(id), new Armor.TranslationMask(defaultOn: true) { Name = false, Description = false });
        a.EditorID = edid;
        a.Name = plainName;
        a.Description = null;
        a.VirtualMachineAdapter = null;
        a.InstanceNaming.Clear();
        a.ObjectTemplates = null;
        a.WorldModel = null;
        return a;
    }

    static void BoostArmorDefense(Armor a, ushort armorRating, uint primaryRes)
    {
        a.ArmorRating = armorRating;
        if (a.Resistances != null && a.Resistances.Count > 0)
            a.Resistances[0].Value = primaryRes;
    }

    static void CloneArmaturesForPaRace(
        StarfieldMod mod,
        Dictionary<FormKey, IArmorAddonGetter> sfArmas,
        Armor armor,
        FormKey humanRaceKey,
        FormKey paRaceKey,
        Dictionary<FormKey, FormKey> armaMap,
        ref uint nextArmaId)
    {
        if (armor.Armatures == null) return;
        foreach (var entry in armor.Armatures)
        {
            var srcKey = entry.ArmorAddon.FormKeyNullable;
            if (srcKey is not { } sk || sk.IsNull) continue;
            if (!armaMap.TryGetValue(sk, out var clonedKey))
            {
                if (!sfArmas.TryGetValue(sk, out var srcArma))
                    throw new Refusal($"ARMA {sk} referenced by {armor.EditorID} missing in Starfield.esm");
                var copy = (ArmorAddon)srcArma.Duplicate(Own(nextArmaId++));
                copy.EditorID = $"FO4SF_PAPort_AA_{srcArma.EditorID ?? sk.ID.ToString("X6")}";
                if (copy.Race.FormKey != humanRaceKey && copy.Race.FormKey != paRaceKey &&
                    !copy.AdditionalRaces.Any(r => r.FormKey == humanRaceKey))
                    copy.AdditionalRaces.Add(new FormLink<IRaceGetter>(humanRaceKey));
                if (copy.Race.FormKey != paRaceKey && !copy.AdditionalRaces.Any(r => r.FormKey == paRaceKey))
                    copy.AdditionalRaces.Add(new FormLink<IRaceGetter>(paRaceKey));
                mod.ArmorAddons.Add(copy);
                clonedKey = copy.FormKey;
                armaMap[sk] = clonedKey;
            }
            entry.ArmorAddon.SetTo(clonedKey);
        }
    }

    static ArmorAddon BuildFo4PaArma(
        StarfieldMod mod,
        IArmorAddonGetter templateArma,
        uint ownId,
        string edid,
        FirstPersonFlag slotFlags,
        FormKey humanRaceKey,
        FormKey paRaceKey,
        string nifRel,
        IArmorAddonGetter? firstPersonDonor = null)
    {
        var aa = (ArmorAddon)templateArma.Duplicate(Own(ownId));
        aa.EditorID = edid;
        aa.FirstPersonFlags = slotFlags;
        aa.MajorRecordFlagsRaw = 0;
        aa.Race.SetTo(humanRaceKey);
        aa.AdditionalRaces.Clear();
        aa.AdditionalRaces.Add(new FormLink<IRaceGetter>(paRaceKey));
        // Fallout 4: only the frame's addon names a first-person model (its own first-person frame mesh); the
        // piece addons name none (its archive also holds a first-person mesh per arm that no record names in
        // plain text; how the game picks those is not read). The frame mesh is not converted, so the frame may
        // borrow a Starfield sleeve (firstPersonDonor); every other piece has none, as in Fallout 4's records.
        aa.FirstPersonModel = null;
        if (firstPersonDonor?.FirstPersonModel is { } fp)
            aa.FirstPersonModel = new GenderedItem<Model?>(
                fp.Male?.File is { } fm ? new Model { File = new AssetLink<StarfieldModelAssetType>(fm.GivenPath) } : null,
                fp.Female?.File is { } ff ? new Model { File = new AssetLink<StarfieldModelAssetType>(ff.GivenPath) } : null);
        aa.Morphs = new GenderedItem<ArmorAddonMorph?>(null, null);
        aa.BoneDataModifiers = new GenderedItem<ExtendedList<IFormLinkGetter<IBoneModifierGetter>>>(new(), new());
        aa.WorldModel = new GenderedItem<Model?>(
            new Model { File = new AssetLink<StarfieldModelAssetType>(nifRel) },
            new Model { File = new AssetLink<StarfieldModelAssetType>(nifRel) });
        mod.ArmorAddons.Add(aa);
        return aa;
    }

    static void AssignSingleArma(Armor a, FormKey armaKey)
    {
        a.Armatures.Clear();
        a.Armatures.Add(new ArmorAddonModel
        {
            AddonIndex = 0,
            ArmorAddon = new FormLinkNullable<IArmorAddonGetter>(armaKey),
        });
    }

    static void WritePlugin(StarfieldMod mod, string outDir, params ModKey[] masters)
    {
        Directory.CreateDirectory(outDir);
        var path = Path.Combine(outDir, mod.ModKey.FileName);
        var tmpDir = Path.Combine(outDir, ".tmp-" + Guid.NewGuid().ToString("N"));
        try
        {
            Directory.CreateDirectory(tmpDir);
            var tmp = Path.Combine(tmpDir, mod.ModKey.FileName);
            mod.BeginWrite.ToPath(tmp)
                .WithLoadOrder(masters)
                .WithKnownMasters(masters.Select(m => new KeyedMasterStyle(m, MasterStyle.Full)).ToArray())
                .Write();
            File.Move(tmp, path, overwrite: true);
        }
        finally
        {
            if (Directory.Exists(tmpDir)) Directory.Delete(tmpDir, true);
        }
    }

    // ---------------------------------------------------------------- build

    public static int Build(string templatePath, string outDir, string controlEdid,
        string raceSubgraphs = RaceSubgraphsOwn, string firstPersonArms = FirstPersonArmsSpacesuit)
    {
        using var sf = OpenMod(templatePath, SfEsm);

        var humanRace = One(sf.Races, HumanRaceEdid, "RACE");
        var humanBptd = One(sf.BodyParts, HumanBptdEdid, "BPTD");
        if (humanRace.BodyPartData.FormKey != humanBptd.FormKey)
            throw new Refusal($"{HumanRaceEdid} uses {humanRace.BodyPartData.FormKey}, not {HumanBptdEdid} {humanBptd.FormKey}");

        var skinNaked = One(sf.Armors, SkinNakedEdid, "ARMO");
        var aaNakedBody = One(sf.ArmorAddons, NakedBodyArmaEdid, "ARMA");
        var frameTmpl = One(sf.Armors, FrameClothesEdid, "ARMO");
        var bodyTmpl = One(sf.Armors, Mark1BodyEdid, "ARMO");
        var helmTmpl = One(sf.Armors, Mark1HelmetEdid, "ARMO");
        var packTmpl = One(sf.Armors, Mark1PackEdid, "ARMO");
        var controlFurn = One(sf.Furniture, controlEdid, "FURN");
        var workbenchArmor = One(sf.Furniture, WorkbenchArmorEdid, "FURN");
        var batteryTmpl = One(sf.MiscItems, BatteryMiscEdid, "MISC");
        var metalLargeMat = One(sf.MaterialTypes, MetalActorLargeMatEdid, "MATT");
        var starbornPerk = One(sf.Perks, StarbornNoFallPerkEdid, "PERK");
        bool arms = firstPersonArms == FirstPersonArmsSpacesuit;
        var mark1BodyArma = arms ? One(sf.ArmorAddons, Mark1BodyArmaEdid, "ARMA") : null;
        var glovesArma = arms ? One(sf.ArmorAddons, SpacesuitGlovesArmaEdid, "ARMA") : null;
        if (arms && mark1BodyArma!.FirstPersonModel?.Male?.File == null)
            throw new Refusal($"{Mark1BodyArmaEdid} has no first-person model to borrow");
        if (arms && glovesArma!.FirstPersonModel?.Male?.File == null)
            throw new Refusal($"{SpacesuitGlovesArmaEdid} has no first-person model to borrow");

        // Verified AS-IS keywords in Starfield.esm
        var kwFurnPa = One(sf.Keywords, KwFurnPaEdid, "KYWD");
        var kwFrame = One(sf.Keywords, KwFrameEdid, "KYWD");
        var kwBattery = One(sf.Keywords, KwBatteryEdid, "KYWD");
        var kwCantWait = One(sf.Keywords, KwCantWaitEdid, "KYWD");
        var kwIgnoreWb = One(sf.Keywords, KwIgnoreWbEdid, "KYWD");
        var kwScaleOne = One(sf.Keywords, KwScaleOneEdid, "KYWD");
        var kwForce1st = One(sf.Keywords, KwForce1stEdid, "KYWD");
        var kwForce3rd = One(sf.Keywords, KwForce3rdEdid, "KYWD");
        var kwPathToFurn = One(sf.Keywords, KwPathToFurnEdid, "KYWD");
        var kwLinkedWbCont = One(sf.Keywords, KwLinkedWbContEdid, "KYWD");
        var kwWbGeneral = One(sf.Keywords, KwWbGeneralEdid, "KYWD");

        var sfArmas = sf.ArmorAddons.ToDictionary(a => a.FormKey);
        var armaMap = new Dictionary<FormKey, FormKey>();
        uint nextSkinArmaId = FirstSkinCloneArmaId;

        // ==================== 1. ADD-ONLY MAIN PLUGIN: FO4SFPowerArmorPort.esm ====================
        var mod = new StarfieldMod(PortPlugin, Release);
        mod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;
        mod.ModHeader.Author = "fo4-to-starfield";

        // 1a. Ported FO4 keywords absent from Starfield.esm
        mod.Keywords.Add(new Keyword(Own(ArmorKeywordId), Release) { EditorID = ArmorKeywordEdid });
        mod.Keywords.Add(new Keyword(Own(AnimBatteryInsertKwId), Release) { EditorID = AnimBatteryInsertKwEdid });
        mod.Keywords.Add(new Keyword(Own(WorkbenchKwId), Release) { EditorID = WorkbenchKwEdid });
        mod.Keywords.Add(new Keyword(Own(AnimWorkbenchPaKwId), Release) { EditorID = AnimWorkbenchPaKwEdid });
        mod.Keywords.Add(new Keyword(Own(FrameFurnOwnKwId), Release) { EditorID = FrameFurnOwnKwEdid });

        // 1b. Telemetry AVIFs & HUD suppression handshake global (zero "FO4SF " FULL prefix)
        mod.ActorValueInformation.Add(new ActorValueInformation(Own(InPaAvId), Release)
        {
            EditorID = InPaAvEdid,
            Name = "In Power Armor",
            Type = ActorValueInformation.Types.Variable,
            Flags = ActorValueInformation.Flag.DefaultToZero,
            DefaultValue = 0f,
            Min = 0f,
            Max = 1f,
        });
        mod.ActorValueInformation.Add(new ActorValueInformation(Own(HudActiveAvId), Release)
        {
            EditorID = HudActiveAvEdid,
            Name = "Power Armor HUD Active",
            Type = ActorValueInformation.Types.Variable,
            Flags = ActorValueInformation.Flag.DefaultToZero,
            DefaultValue = 0f,
            Min = 0f,
            Max = 1f,
        });
        mod.ActorValueInformation.Add(new ActorValueInformation(Own(FusionChargeAvId), Release)
        {
            EditorID = FusionChargeAvEdid,
            Name = "Fusion Core Charge",
            Type = ActorValueInformation.Types.Variable,
            Flags = ActorValueInformation.Flag.DefaultToZero,
            DefaultValue = 0f,
            Min = 0f,
            Max = 100f,
        });
        mod.ActorValueInformation.Add(new ActorValueInformation(Own(CoreCountAvId), Release)
        {
            EditorID = CoreCountAvEdid,
            Name = "Fusion Cores",
            Type = ActorValueInformation.Types.Variable,
            Flags = ActorValueInformation.Flag.DefaultToZero,
            DefaultValue = 0f,
            Min = 0f,
            Max = 999f,
        });
        mod.Globals.Add(new Global(Own(HudSuppressSfGlobId), Release)
        {
            EditorID = HudSuppressSfGlobEdid,
            Data = 0f,
        });

        // 2. BPTD FO4SF_PABodyPartData with RAW Starfield.esm engine AV IDs 0x2EF..0x388 incl. feet (check.md A9!)
        var bptd = (BodyPartData)humanBptd.Duplicate(Own(BodyPartDataId));
        bptd.EditorID = BodyPartDataEdid;
        foreach (var (av, name, types) in PaConditions)
        {
            var hits = bptd.Parts.Where(p => types.Contains(p.Type)).ToList();
            if (hits.Count == 0)
                throw new Refusal($"{HumanBptdEdid} has no part of type {string.Join("/", types)} for {name} 0x{av:X3}");
            foreach (var part in hits)
            {
                part.Name = null;
                part.ActorValue.SetTo(Sf(av)); // RAW Starfield.esm engine form key (NEVER Own(id))
            }
        }
        foreach (var part in bptd.Parts)
            part.Name = null;
        mod.BodyParts.Add(bptd);

        // 3. Dual-race FO4SF_PASkin + FO4SF_PARace (port of FO4 0001D31E PowerArmorRace)
        var paSkin = (Armor)skinNaked.Duplicate(Own(SkinId));
        paSkin.EditorID = SkinEdid;
        paSkin.Name = null;
        paSkin.Description = null;
        paSkin.VirtualMachineAdapter = null;
        paSkin.Race.SetTo(humanRace.FormKey);
        CloneArmaturesForPaRace(mod, sfArmas, paSkin, humanRace.FormKey, Own(RaceId), armaMap, ref nextSkinArmaId);
        mod.Armors.Add(paSkin);

        var paRace = (Race)humanRace.Duplicate(Own(RaceId));
        paRace.EditorID = RaceEdid;
        paRace.Name = "Power Armor";
        paRace.Description = string.Empty;
        paRace.BodyPartData.SetTo(Own(BodyPartDataId));
        paRace.Skin.SetTo(Own(SkinId));
        paRace.ArmorRace.SetTo(humanRace.FormKey);
        paRace.ImpactMaterialType.SetTo(metalLargeMat.FormKey);
        if (raceSubgraphs == RaceSubgraphsTemplate)
        {
            // Variant B: Starfield's own ChildRace and HumanCrowdRace carry "sub-graph template race = HumanRace"
            // and not one sub-graph block of their own; no animation table exists under their names.
            paRace.SubgraphTemplateRace.SetTo(humanRace.FormKey);
            paRace.Subgraphs.Clear();
        }
        mod.Races.Add(paRace);

        // 4. Fusion Core MISC (port of FO4 00075FE4 AmmoFusionCore: value 200, weight 4.0, isPowerArmorBattery)
        var fusionCore = (MiscItem)batteryTmpl.Duplicate(Own(FusionCoreId));
        fusionCore.EditorID = FusionCoreEdid;
        fusionCore.Name = "Fusion Core";
        fusionCore.VirtualMachineAdapter = null;
        fusionCore.Model = new Model { File = new AssetLink<StarfieldModelAssetType>(FusionCoreModelRel) };
        fusionCore.Value = 200;
        fusionCore.Weight = 4.0f;
        var coreKws = fusionCore.Keywords;
        SyncKeywordsAndAdd(ref coreKws, fusionCore.Components, kwBattery.FormKey);
        fusionCore.Keywords = coreKws;
        mod.MiscItems.Add(fusionCore);

        // 5. Frame Furnitures (FO4 0002079E NoCore + 00034309 WithCore) + FO4SF_PABatteryInsertScript VMAD
        Furniture MakeFrameFurn(uint id, string edid, bool startsWithCore)
        {
            var f = (Furniture)controlFurn.Duplicate(Own(id));
            f.EditorID = edid;
            f.Name = "Power Armor";
            f.Model = new Model { File = new AssetLink<StarfieldModelAssetType>(FrameFurnModelRel) };
            var fKws = f.Keywords;
            SyncKeywordsAndAdd(
                ref fKws, f.Components,
                kwFurnPa.FormKey, kwFrame.FormKey, kwCantWait.FormKey, kwIgnoreWb.FormKey, kwScaleOne.FormKey,
                Own(FrameFurnOwnKwId));
            f.Keywords = fKws;

            var bEntry = new ScriptEntry { Name = BatteryScript, Flags = ScriptEntry.Flag.Local };
            bEntry.Properties.Add(ObjProp("batteryItemKW", kwBattery.FormKey));
            bEntry.Properties.Add(ObjProp("batteryInsertAnimKW", Own(AnimBatteryInsertKwId)));
            bEntry.Properties.Add(ObjProp("firstPersonKW", kwForce1st.FormKey));
            bEntry.Properties.Add(ObjProp("PlayerPathToFurniture", kwPathToFurn.FormKey));
            bEntry.Properties.Add(ObjProp("powerArmorFurnitureKW", kwFurnPa.FormKey));
            bEntry.Properties.Add(ObjProp("FusionCoreItem", Own(FusionCoreId)));
            bEntry.Properties.Add(new ScriptBoolProperty
            {
                Name = "StartsWithCore",
                Flags = ScriptProperty.Flag.Edited,
                Data = startsWithCore,
            });
            f.VirtualMachineAdapter = new VirtualMachineAdapter { Version = 6, ObjectFormat = 2 };
            f.VirtualMachineAdapter.Scripts.Add(bEntry);
            return f;
        }
        mod.Furniture.Add(MakeFrameFurn(FrameFurnNoCoreId, FrameFurnNoCoreEdid, startsWithCore: false));
        mod.Furniture.Add(MakeFrameFurn(FrameFurnWithCoreId, FrameFurnWithCoreEdid, startsWithCore: true));

        // 6. Power Armor Station (port of FO4 00157FEB WorkbenchPowerArmor on Starfield WorkbenchArmor WBDT 7 callback!)
        var station = (Furniture)workbenchArmor.Duplicate(Own(WorkbenchPaId));
        station.EditorID = WorkbenchPaEdid;
        station.Name = "Power Armor Station";
        station.Model = new Model { File = new AssetLink<StarfieldModelAssetType>(StationModelRel) };
        var stKws = station.Keywords;
        SyncKeywordsAndAdd(ref stKws, station.Components, kwForce3rd.FormKey, kwWbGeneral.FormKey, Own(WorkbenchKwId));
        station.Keywords = stKws;
        var wbEntry = new ScriptEntry { Name = WorkbenchScript, Flags = ScriptEntry.Flag.Local };
        wbEntry.Properties.Add(ObjProp("powerArmorFurnitureKW", kwFurnPa.FormKey));
        wbEntry.Properties.Add(ObjProp("workbenchAnimKeyword", Own(AnimWorkbenchPaKwId)));
        wbEntry.Properties.Add(ObjProp("workbenchKeyword", Own(WorkbenchKwId)));
        wbEntry.Properties.Add(ObjProp("ignoreWorkbenchDataKeyword", kwIgnoreWb.FormKey));
        wbEntry.Properties.Add(ObjProp("powerArmorKW", Own(ArmorKeywordId)));
        wbEntry.Properties.Add(ObjProp("LinkedWorkbenchContainerKeyword", kwLinkedWbCont.FormKey));
        wbEntry.Properties.Add(ObjProp("AnimFurnWorkbenchPowerArmor", Own(AnimWorkbenchPaKwId)));
        station.VirtualMachineAdapter = new VirtualMachineAdapter { Version = 6, ObjectFormat = 2 };
        station.VirtualMachineAdapter.Scripts.Add(wbEntry);
        mod.Furniture.Add(station);

        // 7. Frame Armor (FO4 001909D6) + 7 modular T-45 pieces (disjoint slots, clean stripped ARMOs, dual-race FO4 ARMAs)
        var paFrameArma = BuildFo4PaArma(mod, aaNakedBody, PaFrameArmaId, "FO4SF_AA_PAFrame", (FirstPersonFlag)0x68, humanRace.FormKey, Own(RaceId), PaFrameNifRel, mark1BodyArma);
        ArmorAddon? paFrameGlovesArma = null;
        if (arms)
        {
            // The frame covers the hand slot, so the skin's hands are hidden; the hands come back as a second
            // addon of the frame armor, the way Starfield's spacesuit carries its gloves.
            paFrameGlovesArma = (ArmorAddon)glovesArma!.Duplicate(Own(PaFrameGlovesArmaId));
            paFrameGlovesArma.EditorID = PaFrameGlovesArmaEdid;
            paFrameGlovesArma.MajorRecordFlagsRaw = 0;
            paFrameGlovesArma.Race.SetTo(humanRace.FormKey);
            paFrameGlovesArma.AdditionalRaces.Clear();
            paFrameGlovesArma.AdditionalRaces.Add(new FormLink<IRaceGetter>(Own(RaceId)));
            mod.ArmorAddons.Add(paFrameGlovesArma);
        }
        var paTorsoArma = BuildFo4PaArma(mod, aaNakedBody, PaTorsoArmaId, "FO4SF_AA_PAT45Torso", (FirstPersonFlag)(1UL << 35), humanRace.FormKey, Own(RaceId), PaTorsoNifRel);
        var paHelmetArma = BuildFo4PaArma(mod, aaNakedBody, PaHelmetArmaId, "FO4SF_AA_PAT45Helmet", (FirstPersonFlag)(1UL << 36), humanRace.FormKey, Own(RaceId), PaHelmetNifRel);
        var paPackArma = BuildFo4PaArma(mod, aaNakedBody, PaPackArmaId, "FO4SF_AA_PAExoskeletonPack", (FirstPersonFlag)(1UL << 37), humanRace.FormKey, Own(RaceId), PaPackNifRel);
        var paLeftArmArma = BuildFo4PaArma(mod, aaNakedBody, PaLeftArmArmaId, "FO4SF_AA_PAT45LeftArm", (FirstPersonFlag)(1UL << 42), humanRace.FormKey, Own(RaceId), PaLeftArmNifRel);
        var paRightArmArma = BuildFo4PaArma(mod, aaNakedBody, PaRightArmArmaId, "FO4SF_AA_PAT45RightArm", (FirstPersonFlag)(1UL << 43), humanRace.FormKey, Own(RaceId), PaRightArmNifRel);
        var paLeftLegArma = BuildFo4PaArma(mod, aaNakedBody, PaLeftLegArmaId, "FO4SF_AA_PAT45LeftLeg", (FirstPersonFlag)(1UL << 39), humanRace.FormKey, Own(RaceId), PaLeftLegNifRel);
        var paRightLegArma = BuildFo4PaArma(mod, aaNakedBody, PaRightLegArmaId, "FO4SF_AA_PAT45RightLeg", (FirstPersonFlag)(1UL << 45), humanRace.FormKey, Own(RaceId), PaRightLegNifRel);

        var paFrameArmor = DuplicateArmorClean(frameTmpl, FrameArmorId, FrameArmorEdid, "Power Armor Frame");
        paFrameArmor.MajorRecordFlagsRaw |= 0x4; // Non-playable chassis (FO4 001909D6 flag 0x4)
        paFrameArmor.Race.SetTo(humanRace.FormKey);
        paFrameArmor.FirstPersonFlags = (FirstPersonFlag)0x68;
        paFrameArmor.Value = 0;
        paFrameArmor.Weight = 0f;
        paFrameArmor.Health = 100;
        var faKws = paFrameArmor.Keywords;
        SyncKeywordsAndAdd(ref faKws, paFrameArmor.Components, kwFrame.FormKey, Own(ArmorKeywordId));
        paFrameArmor.Keywords = faKws;
        AssignSingleArma(paFrameArmor, paFrameArma.FormKey);
        if (paFrameGlovesArma != null)
            paFrameArmor.Armatures.Add(new ArmorAddonModel
            {
                AddonIndex = 0,
                ArmorAddon = new FormLinkNullable<IArmorAddonGetter>(paFrameGlovesArma.FormKey),
            });
        mod.Armors.Add(paFrameArmor);

        void AddPaPiece(IArmorGetter tmpl, uint id, string edid, string plainName, FirstPersonFlag slotMask, FormKey armaKey,
            ushort rating, uint res, int val, float wt, uint hp)
        {
            var piece = DuplicateArmorClean(tmpl, id, edid, plainName);
            piece.Race.SetTo(humanRace.FormKey);
            piece.FirstPersonFlags = slotMask;
            piece.Value = val;
            piece.Weight = wt;
            piece.Health = hp;
            BoostArmorDefense(piece, rating, res);
            var kws = piece.Keywords;
            SyncKeywordsAndAdd(ref kws, piece.Components, Own(ArmorKeywordId));
            piece.Keywords = kws;
            AssignSingleArma(piece, armaKey);
            mod.Armors.Add(piece);
        }

        AddPaPiece(bodyTmpl, PaTorsoId, PaTorsoEdid, "T-45 Chest Piece", (FirstPersonFlag)(1UL << 35), paTorsoArma.FormKey, 200, 100, 140, 20f, 200);
        AddPaPiece(helmTmpl, PaHelmetId, PaHelmetEdid, "T-45 Helm", (FirstPersonFlag)(1UL << 36), paHelmetArma.FormKey, 100, 50, 60, 12f, 50);
        AddPaPiece(packTmpl, PaPackId, PaPackEdid, "T-45 Power Harness", (FirstPersonFlag)(1UL << 37), paPackArma.FormKey, 50, 25, 100, 10f, 100);
        AddPaPiece(bodyTmpl, PaLeftArmId, PaLeftArmEdid, "T-45 Left Arm", (FirstPersonFlag)(1UL << 42), paLeftArmArma.FormKey, 50, 25, 100, 15f, 50);
        AddPaPiece(bodyTmpl, PaRightArmId, PaRightArmEdid, "T-45 Right Arm", (FirstPersonFlag)(1UL << 43), paRightArmArma.FormKey, 50, 25, 100, 15f, 50);
        AddPaPiece(bodyTmpl, PaLeftLegId, PaLeftLegEdid, "T-45 Left Leg", (FirstPersonFlag)(1UL << 39), paLeftLegArma.FormKey, 50, 25, 100, 15f, 50);
        AddPaPiece(bodyTmpl, PaRightLegId, PaRightLegEdid, "T-45 Right Leg", (FirstPersonFlag)(1UL << 45), paRightLegArma.FormKey, 50, 25, 100, 15f, 50);

        // 8. Zero fall damage perk (ModFallingDamage = Set 0)
        var noFallPerk = (Perk)starbornPerk.Duplicate(Own(NoFallPerkId));
        noFallPerk.EditorID = NoFallPerkEdid;
        noFallPerk.Name = "Power Armor Impact Dampening";
        noFallPerk.Description = string.Empty;
        noFallPerk.VirtualMachineAdapter = null;
        noFallPerk.MajorRecordFlagsRaw |= 0x4;
        noFallPerk.Ranks.Clear();
        var nfRank = new PerkRank();
        nfRank.Effects.Add(new PerkEntryPointModifyValue
        {
            EntryPoint = APerkEntryPointEffect.EntryType.ModFallingDamage,
            Modification = PerkEntryPointModifyValue.ModificationType.Set,
            Value = 0f,
            Priority = 10,
            Rank = 0,
            PerkConditionTabCount = 1,
            // Every entry-point entry in Starfield.esm carries its entry id field; ours was written without one.
            PerkEntryID = 0,
        });
        noFallPerk.Ranks.Add(nfRank);
        mod.Perks.Add(noFallPerk);

        // 9. Self-contained interior test cell FO4SF_PAPortCell (0 M/N/V in coc command!)
        var cell = new Cell(Own(CellId), Release)
        {
            EditorID = CellEdid,
            Name = "Power Armor Port Test Cell",
            Flags = Cell.Flag.IsInteriorCell,
        };
        cell.LightingTemplate.SetTo(Sf(LightingTemplate));
        cell.ImageSpace.SetTo(Sf(ImageSpace));
        cell.EnvironmentMap = "Data\\Textures\\Cubemaps\\Cell_HiTechHallCube.dds";

        var zero = new P3Float(0, 0, 0);
        PlacedObject MakeRef(uint id, FormKey b, P3Float pos, P3Float rot, string? edid = null, bool persistent = false)
        {
            var r = new PlacedObject(Own(id), Release)
            {
                EditorID = edid,
                Base = new FormLinkNullable<IPlaceableObjectGetter>(b),
                Position = pos,
                Rotation = rot,
            };
            if (persistent) r.MajorRecordFlagsRaw |= 0x400;
            return r;
        }

        cell.Persistent.Add(MakeRef(ArrivalRefId, Sf(XMarker), CocPos, new P3Float(0, 0, (float)(Math.PI / 2)), "FO4SF_PAPortArrival", persistent: true));
        cell.Temporary.Add(MakeRef(CocRefId, Sf(CocMarker), CocPos, new P3Float(0, 0, (float)(Math.PI / 2))));
        cell.Temporary.Add(MakeRef(ControlRefId, controlFurn.FormKey, ControlPos, zero, "FO4SF_PAPortControlRef"));
        cell.Temporary.Add(MakeRef(FrameNoCoreRefId, Own(FrameFurnNoCoreId), FrameNoCorePos, zero, "FO4SF_PAPortFrameNoCoreRef"));
        cell.Temporary.Add(MakeRef(FrameWithCoreRefId, Own(FrameFurnWithCoreId), FrameWithCorePos, zero, "FO4SF_PAPortFrameWithCoreRef"));
        cell.Temporary.Add(MakeRef(StationRefId, Own(WorkbenchPaId), StationPos, new P3Float(0, 0, (float)Math.PI), "FO4SF_PAPortStationRef"));
        cell.Temporary.Add(MakeRef(CoreRef1Id, Own(FusionCoreId), new P3Float(-1.5f, -2.0f, 0.15f), zero, "FO4SF_PAPortCoreRef01"));
        cell.Temporary.Add(MakeRef(CoreRef2Id, Own(FusionCoreId), new P3Float(-1.0f, -2.0f, 0.15f), zero, "FO4SF_PAPortCoreRef02"));
        cell.Temporary.Add(MakeRef(CoreRef3Id, Own(FusionCoreId), new P3Float(-0.5f, -2.0f, 0.15f), zero, "FO4SF_PAPortCoreRef03"));

        uint nextTile = FirstTileId;
        for (float x = -TileStep; x <= TileStep; x += TileStep)
            for (float y = -TileStep; y <= TileStep; y += TileStep)
                cell.Temporary.Add(MakeRef(nextTile++, Sf(FloorStat), new P3Float(x, y, 0f), zero));
        for (float x = -4f; x <= 4f; x += 8f)
            for (float y = -4f; y <= 4f; y += 8f)
                cell.Temporary.Add(MakeRef(nextTile++, Sf(OmniLight), new P3Float(x, y, LightZ), zero));

        var cid = cell.FormKey.ID;
        var block = new CellBlock { BlockNumber = (int)(cid % 10), GroupType = GroupTypeEnum.InteriorCellBlock };
        var sub = new CellSubBlock { BlockNumber = (int)((cid / 10) % 10), GroupType = GroupTypeEnum.InteriorCellSubBlock };
        sub.Cells.Add(cell);
        block.SubBlocks.Add(sub);
        mod.Cells.Records.Add(block);

        // 10. Controller Quest FO4SF_PAPortQuest (StartGameEnabled, stages 10/20/30/40/50, 0 properties)
        var quest = new Quest(Own(QuestId), Release)
        {
            EditorID = QuestEdid,
            Name = "Power Armor Port",
            FormVersion = 581,
            Version2 = 12,
            Data = new QuestData { Flags = Quest.Flag.StartGameEnabled, Priority = 30 },
        };
        foreach (var s in QuestStages) quest.Stages.Add(new QuestStage { Index = s });
        quest.VirtualMachineAdapter = new QuestAdapter
        {
            Version = 6,
            ObjectFormat = 2,
            ExtraBindDataVersion = 3,
            Script = new ScriptEntry { Name = "", Flags = ScriptEntry.Flag.Local },
        };
        quest.VirtualMachineAdapter.Scripts.Add(new ScriptEntry { Name = QuestScript, Flags = ScriptEntry.Flag.Local });
        mod.Quests.Add(quest);

        mod.ModHeader.Stats.NextFormID = Math.Max(nextTile, nextSkinArmaId);
        WritePlugin(mod, outDir, SfEsm);

        // ==================== 2. COMPANION DFOB PATCH: FO4SFPowerArmorDFOBPatch.esm ====================
        // Strictly separated so main plugin is 100% add-only (D-RULE-12 change 3 / check.md A1).
        var dfobMod = new StarfieldMod(DfobPlugin, Release);
        dfobMod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;
        dfobMod.ModHeader.Author = "fo4-to-starfield";
        dfobMod.ModHeader.Description = "BLOCKED ON OWNER YES (D-RULE-12 change 3): 4 Power Armor DFOB overrides only.";
        foreach (var (sfId, edid, portTargetId) in CompanionDfobTargets)
        {
            var srcDfob = One(sf.DefaultObjects, edid, "DFOB");
            if (srcDfob.FormKey.ID != sfId)
                throw new Refusal($"DFOB {edid} has FormID 0x{srcDfob.FormKey.ID:X6}, expected 0x{sfId:X6}");
            var ov = srcDfob.DeepCopy();
            ov.Object.SetTo(Own(portTargetId));
            dfobMod.DefaultObjects.Add(ov);
        }
        dfobMod.ModHeader.Stats.NextFormID = 0x800;
        WritePlugin(dfobMod, outDir, SfEsm, PortPlugin);

        var portPath = Path.Combine(outDir, PortPlugin.FileName);
        var dfobPath = Path.Combine(outDir, DfobPlugin.FileName);
        Console.WriteLine(
            $"wrote {portPath} ({new FileInfo(portPath).Length:N0} bytes, ADD-ONLY 0 overrides) and " +
            $"{dfobPath} ({new FileInfo(dfobPath).Length:N0} bytes, EXACT 4 DFOB overrides: " +
            $"{string.Join(", ", CompanionDfobTargets.Select(d => $"{d.Edid}=0x{d.SfId:X6}"))})");
        return 0;
    }

    // ---------------------------------------------------------------- check

    public static int Check(string portPath, string dfobPath, string templatePath, string controlEdid)
    {
        using var sf = OpenMod(templatePath, SfEsm);
        var humanRace = One(sf.Races, HumanRaceEdid, "RACE");
        var humanBptd = One(sf.BodyParts, HumanBptdEdid, "BPTD");
        var controlFurn = One(sf.Furniture, controlEdid, "FURN");
        var workbenchArmor = One(sf.Furniture, WorkbenchArmorEdid, "FURN");
        var kwFurnPa = One(sf.Keywords, KwFurnPaEdid, "KYWD");
        var kwFrame = One(sf.Keywords, KwFrameEdid, "KYWD");
        var kwBattery = One(sf.Keywords, KwBatteryEdid, "KYWD");

        using var port = OpenMod(portPath, SfEsm);
        using var dfob = OpenMod(dfobPath, SfEsm, PortPlugin);

        var problems = new List<string>();
        void Need(bool ok, string msg) { if (!ok) problems.Add(msg); }
        string raceShape = "none", armsShape = FirstPersonArmsNone;

        // --- A. Main Add-Only Plugin checks (D-RULE-12 change 3 / check.md A1) ---
        var portMasters = port.ModHeader.MasterReferences.Select(m => m.Master).ToList();
        Need(port.ModKey == PortPlugin, $"main plugin key is {port.ModKey}, expected {PortPlugin}");
        Need(port.ModHeader.Flags.HasFlag(StarfieldModHeader.HeaderFlag.Master), "main plugin lacks Master flag (0x1)");
        Need(portMasters.SequenceEqual(new[] { SfEsm }), $"main plugin masters [{string.Join(", ", portMasters)}] != [Starfield.esm]");

        var portOverrides = port.EnumerateMajorRecords().Where(r => r.FormKey.ModKey != PortPlugin).Select(r => $"{r.FormKey}").ToList();
        Need(portOverrides.Count == 0, $"main plugin is NOT add-only: {portOverrides.Count} override(s): {string.Join(", ", portOverrides)}");
        Need(!port.DefaultObjects.Any(), $"main plugin contains {port.DefaultObjects.Count} DFOB record(s) (must be 0)");
        Need(!port.Worldspaces.Any(), $"main plugin contains {port.Worldspaces.Count} WRLD record(s) (must be 0)");

        // No "FO4SF " display prefix
        var badFull = port.EnumerateMajorRecords()
            .Select(r => (r.EditorID, Full: r switch
            {
                ITranslatedNamedGetter tn => tn.Name?.String,
                INamedGetter nn => nn.Name,
                _ => null,
            }))
            .Where(x => !string.IsNullOrEmpty(x.Full) && x.Full.StartsWith("FO4SF ", StringComparison.OrdinalIgnoreCase))
            .Select(x => $"{x.EditorID}:'{x.Full}'")
            .ToList();
        Need(badFull.Count == 0, $"forbidden 'FO4SF ' prefix in FULL: {string.Join(", ", badFull)}");

        // --- System 1: Frame Furnitures + Battery Insert Script ---
        var furnNoCore = port.Furniture.FirstOrDefault(f => f.FormKey == Own(FrameFurnNoCoreId));
        var furnWithCore = port.Furniture.FirstOrDefault(f => f.FormKey == Own(FrameFurnWithCoreId));
        Need(furnNoCore?.EditorID == FrameFurnNoCoreEdid, $"missing FURN {FrameFurnNoCoreEdid}");
        Need(furnWithCore?.EditorID == FrameFurnWithCoreEdid, $"missing FURN {FrameFurnWithCoreEdid}");
        foreach (var f in new[] { furnNoCore, furnWithCore }.Where(x => x != null))
        {
            Need(string.Equals(f!.Model?.File?.GivenPath, FrameFurnModelRel, StringComparison.OrdinalIgnoreCase),
                $"{f.EditorID}.Model != {FrameFurnModelRel}");
            var fkw = f.Keywords?.Select(k => k.FormKey).ToList() ?? new();
            var fck = f.Components.OfType<IKeywordFormComponentGetter>()
                .SelectMany(c => c.Keywords ?? Enumerable.Empty<IFormLinkGetter<IKeywordGetter>>())
                .Select(k => k.FormKey).ToList();
            Need(fkw.Contains(kwFurnPa.FormKey) && fck.Contains(kwFurnPa.FormKey), $"{f.EditorID} lacks FurnitureTypePowerArmor in KWDA+component");
            Need(fkw.Contains(kwFrame.FormKey) && fck.Contains(kwFrame.FormKey), $"{f.EditorID} lacks isPowerArmorFrame in KWDA+component");
            var scripts = f.VirtualMachineAdapter?.Scripts.ToList() ?? new();
            Need(scripts.Count == 1 && scripts[0].Name == BatteryScript && scripts[0].Properties.Count >= 6,
                $"{f.EditorID} VMAD must attach {BatteryScript} with all FO4 keyword properties");
        }

        // --- System 2: Race + BPTD raw 0x2EF..0x388 incl. feet + Skin + Frame & T-45 ARMOs ---
        var bptd = port.BodyParts.SingleOrDefault();
        Need(bptd?.FormKey == Own(BodyPartDataId) && bptd.EditorID == BodyPartDataEdid, $"missing BPTD {BodyPartDataEdid}");
        if (bptd != null)
        {
            var allowed = PaConditions.Select(c => Sf(c.Av)).ToHashSet();
            var vparts = humanBptd.Parts.ToList();
            var parts = bptd.Parts.ToList();
            Need(parts.Count == vparts.Count, $"BPTD part count {parts.Count} != {vparts.Count}");
            var seen = new HashSet<FormKey>();
            for (int i = 0; i < Math.Min(parts.Count, vparts.Count); i++)
            {
                var got = parts[i].ActorValue.FormKeyNullable;
                var want = PaAvFor(parts[i].Type) ?? vparts[i].ActorValue.FormKeyNullable;
                Need(parts[i].Type == vparts[i].Type && parts[i].PartNode == vparts[i].PartNode,
                    $"BPTD part {i} node/type mismatch");
                Need(got == want, $"BPTD part {i} {parts[i].PartNode} ({parts[i].Type}) AV {Hex(got)} != {Hex(want)}");
                if (got is { } g && allowed.Contains(g)) seen.Add(g);
            }
            Need(seen.Count == 6, $"BPTD covers {seen.Count}/6 raw Starfield.esm PA condition AVs");
            // Explicitly verify feet carry leg condition values (check.md A9 / FO4 0001D322 parity)
            var lf = parts.FirstOrDefault(p => p.Type == BodyPart.PartType.LeftFoot);
            var rf = parts.FirstOrDefault(p => p.Type == BodyPart.PartType.RightFoot);
            Need(lf?.ActorValue.FormKeyNullable == Sf(0x35E), $"LeftFoot AV {Hex(lf?.ActorValue.FormKeyNullable)} != 00035E:Starfield.esm");
            Need(rf?.ActorValue.FormKeyNullable == Sf(0x388), $"RightFoot AV {Hex(rf?.ActorValue.FormKeyNullable)} != 000388:Starfield.esm");
        }

        var race = port.Races.SingleOrDefault();
        Need(race?.FormKey == Own(RaceId) && race.EditorID == RaceEdid, $"missing RACE {RaceEdid}");
        if (race != null)
        {
            Need(race.BodyPartData.FormKey == Own(BodyPartDataId), "RACE.BodyPartData != FO4SF_PABodyPartData");
            Need(race.Skin.FormKey == Own(SkinId), "RACE.Skin != FO4SF_PASkin");
            Need(race.ArmorRace.FormKey == humanRace.FormKey, "RACE.ArmorRace != HumanRace");
            Need(race.ImpactMaterialType.FormKey == Sf(MetalActorLargeMatId), "RACE.ImpactMaterialType != MaterialActorMetalLarge");
            // Sub-graphs: one of two whole shapes, never a mix (fix2). "own": the copy of HumanRace's blocks, no
            // template race. "template": HumanRace named as template and not one block of its own.
            var tmplRace = race.SubgraphTemplateRace.FormKeyNullable;
            bool hasTemplate = tmplRace is { } tk && !tk.IsNull;
            int ownBlocks = race.Subgraphs.Count;
            int humanBlocks = humanRace.Subgraphs.Count;
            if (hasTemplate)
            {
                raceShape = RaceSubgraphsTemplate;
                Need(tmplRace == humanRace.FormKey, $"RACE sub-graph template race is {Hex(tmplRace)}, not HumanRace");
                Need(ownBlocks == 0, $"RACE names a template race and still holds {ownBlocks} sub-graph block(s) of its own");
            }
            else
            {
                raceShape = RaceSubgraphsOwn;
                Need(ownBlocks == humanBlocks, $"RACE holds {ownBlocks} sub-graph block(s), HumanRace {humanBlocks}, and names no template race");
            }
        }

        var ownArmas = port.ArmorAddons.ToDictionary(a => a.FormKey);
        bool ArmaturesSupportBoth(IArmorGetter? a)
        {
            if (a?.Armatures == null || a.Armatures.Count == 0) return false;
            foreach (var entry in a.Armatures)
            {
                var k = entry.ArmorAddon.FormKeyNullable;
                if (k is not { } fk || !ownArmas.TryGetValue(fk, out var aa)) return false;
                bool hasHuman = aa.Race.FormKey == humanRace.FormKey || aa.AdditionalRaces.Any(r => r.FormKey == humanRace.FormKey);
                bool hasPa = aa.Race.FormKey == Own(RaceId) || aa.AdditionalRaces.Any(r => r.FormKey == Own(RaceId));
                if (!hasHuman || !hasPa) return false;
            }
            return true;
        }
        Need(ArmaturesSupportBoth(port.Armors.FirstOrDefault(a => a.FormKey == Own(SkinId))), "FO4SF_PASkin armatures lack dual-race support");

        var expectedPieces = new (uint Id, uint ArmaId, string NifRel, bool IsFrame)[]
        {
            (FrameArmorId, PaFrameArmaId, PaFrameNifRel, true),
            (PaTorsoId, PaTorsoArmaId, PaTorsoNifRel, false),
            (PaHelmetId, PaHelmetArmaId, PaHelmetNifRel, false),
            (PaPackId, PaPackArmaId, PaPackNifRel, false),
            (PaLeftArmId, PaLeftArmArmaId, PaLeftArmNifRel, false),
            (PaRightArmId, PaRightArmArmaId, PaRightArmNifRel, false),
            (PaLeftLegId, PaLeftLegArmaId, PaLeftLegNifRel, false),
            (PaRightLegId, PaRightLegArmaId, PaRightLegNifRel, false),
        };
        ulong combinedSlots = 0;
        foreach (var (id, armaId, nifRel, isFrame) in expectedPieces)
        {
            var p = port.Armors.FirstOrDefault(a => a.FormKey == Own(id));
            Need(p != null, $"missing ARMO 0x{id:X4}");
            if (p == null) continue;
            if (isFrame)
                Need((p.MajorRecordFlagsRaw & 0x4) != 0, $"{p.EditorID} lacks non-playable flag 0x4");
            Need(p.InstanceNaming.IsNull, $"{p.EditorID} retains template InstanceNaming");
            Need((p.ObjectTemplates?.Count ?? 0) == 0, $"{p.EditorID} retains ObjectTemplates");
            Need(p.WorldModel?.Male?.File?.GivenPath == null && p.WorldModel?.Female?.File?.GivenPath == null,
                $"{p.EditorID} retains WorldModel");
            Need(ArmaturesSupportBoth(p), $"{p.EditorID} armatures do not support both HumanRace and FO4SF_PARace");
            ulong bits = (ulong)(p.FirstPersonFlags ?? 0);
            Need(bits != 0 && (combinedSlots & bits) == 0, $"{p.EditorID} slot mask overlaps");
            combinedSlots |= bits;
            // The frame may carry a second addon, its first-person hands (fix2); every other piece has one addon.
            bool frameGloves = isFrame && p.Armatures?.Count == 2 && p.Armatures[1].ArmorAddon.FormKey == Own(PaFrameGlovesArmaId);
            Need((p.Armatures?.Count == 1 || frameGloves) && p.Armatures![0].ArmorAddon.FormKey == Own(armaId), $"{p.EditorID} wrong ARMA binding");
            if (ownArmas.TryGetValue(Own(armaId), out var aa))
            {
                Need(string.Equals(aa.WorldModel?.Male?.File?.GivenPath, nifRel, StringComparison.OrdinalIgnoreCase),
                    $"{aa.EditorID} WorldModel != {nifRel}");
                bool hasFirst = aa.FirstPersonModel?.Male?.File?.GivenPath is { Length: > 0 };
                if (!isFrame)
                    Need(!hasFirst, $"{aa.EditorID} has a first-person model (only the frame has one, as in Fallout 4)");
                else if (hasFirst || frameGloves)
                {
                    // Arms are whole or absent: a sleeve without hands (or hands without a sleeve) is a fault.
                    armsShape = FirstPersonArmsSpacesuit;
                    Need(hasFirst, "frame addon has no first-person model but the frame carries first-person hands");
                    Need(frameGloves, "frame addon has a first-person model but the frame carries no first-person hands addon");
                    Need(aa.FirstPersonModel?.Female?.File?.GivenPath is { Length: > 0 }, "frame addon lacks the female first-person model");
                    if (frameGloves && ownArmas.TryGetValue(Own(PaFrameGlovesArmaId), out var ga))
                    {
                        Need(ga.FirstPersonModel?.Male?.File?.GivenPath is { Length: > 0 } && ga.FirstPersonModel?.Female?.File?.GivenPath is { Length: > 0 },
                            $"{ga.EditorID} lacks a first-person model");
                        Need(ga.Race.FormKey == humanRace.FormKey && ga.AdditionalRaces.Any(r => r.FormKey == Own(RaceId)),
                            $"{ga.EditorID} does not serve both HumanRace and FO4SF_PARace");
                    }
                    else if (frameGloves)
                        Need(false, "frame names a first-person hands addon that is not in the plugin");
                }
            }
        }

        // --- Fall damage perk: one entry, falling damage set to 0, shaped like Starfield's own entries (fix2) ---
        var nfPerk = port.Perks.FirstOrDefault(pk => pk.FormKey == Own(NoFallPerkId));
        Need(nfPerk?.EditorID == NoFallPerkEdid, $"missing PERK {NoFallPerkEdid}");
        if (nfPerk != null)
        {
            var fx = nfPerk.Ranks.SelectMany(r => r.Effects).OfType<IPerkEntryPointModifyValueGetter>().ToList();
            Need(fx.Count == 1 && fx[0].EntryPoint == APerkEntryPointEffect.EntryType.ModFallingDamage &&
                 fx[0].Modification == PerkEntryPointModifyValue.ModificationType.Set && fx[0].Value == 0f,
                "fall perk is not exactly one 'falling damage = 0' entry");
            Need(fx.Count == 1 && fx[0].PerkEntryID != null, "fall perk entry has no entry id field (every Starfield entry has one)");
        }

        // --- System 3: HUD Hand-Off AVIFs + Global ---
        Need(port.ActorValueInformation.Any(a => a.FormKey == Own(InPaAvId) && a.EditorID == InPaAvEdid), "missing AVIF FO4SF_PAInPowerArmor");
        Need(port.ActorValueInformation.Any(a => a.FormKey == Own(HudActiveAvId) && a.EditorID == HudActiveAvEdid), "missing AVIF FO4SF_PAHudActive");
        Need(port.Globals.Any(g => g.FormKey == Own(HudSuppressSfGlobId) && g.EditorID == HudSuppressSfGlobEdid), "missing GLOB FO4SF_PAPortHudSuppressSF");

        // --- System 4: Fusion Core MISC + Charge/Count AVIFs ---
        var core = port.MiscItems.FirstOrDefault(m => m.FormKey == Own(FusionCoreId));
        Need(core?.EditorID == FusionCoreEdid, $"missing MISC {FusionCoreEdid}");
        if (core != null)
        {
            Need(string.Equals(core.Model?.File?.GivenPath, FusionCoreModelRel, StringComparison.OrdinalIgnoreCase),
                $"FusionCore.Model != {FusionCoreModelRel}");
            Need(core.Keywords?.Any(k => k.FormKey == kwBattery.FormKey) == true, "FusionCore lacks isPowerArmorBattery");
            Need(core.Value == 200 && Math.Abs(core.Weight - 4.0f) < 1e-4f, "FusionCore value/weight != 200/4.0 (FO4 00075FE4)");
        }
        Need(port.ActorValueInformation.Any(a => a.FormKey == Own(FusionChargeAvId)), "missing AVIF FO4SF_PAFusionCharge");
        Need(port.ActorValueInformation.Any(a => a.FormKey == Own(CoreCountAvId)), "missing AVIF FO4SF_PACoreCount");

        // --- System 5: Power Armor Station FURN (PArig02.nif + WorkbenchArmor WBDT 7 + FO4SF_PowerArmorWorkbench) ---
        var station = port.Furniture.FirstOrDefault(f => f.FormKey == Own(WorkbenchPaId));
        Need(station?.EditorID == WorkbenchPaEdid, $"missing FURN {WorkbenchPaEdid}");
        if (station != null)
        {
            Need(string.Equals(station.Model?.File?.GivenPath, StationModelRel, StringComparison.OrdinalIgnoreCase),
                $"PA station Model != {StationModelRel}");
            Need(station.BenchType == workbenchArmor.BenchType, "PA station BenchType (WBDT) differs from WorkbenchArmor callback");
            var wbScripts = station.VirtualMachineAdapter?.Scripts.ToList() ?? new();
            Need(wbScripts.Count == 1 && wbScripts[0].Name == WorkbenchScript && wbScripts[0].Properties.Count >= 7,
                $"PA station VMAD must attach {WorkbenchScript} with FO4 properties");
        }

        // --- Cell & Quest checks ---
        var cell = port.Cells.Records.SelectMany(b => b.SubBlocks).SelectMany(s => s.Cells).SingleOrDefault();
        Need(cell?.FormKey == Own(CellId) && cell.EditorID == CellEdid, $"missing CELL {CellEdid}");
        if (cell != null)
        {
            Need(cell.Flags is { } cfl && (cfl & Cell.Flag.IsInteriorCell) != 0, "CELL is not interior");
            var temp = cell.Temporary.OfType<IPlacedObjectGetter>().ToDictionary(r => r.FormKey);
            Need(temp.TryGetValue(Own(ControlRefId), out var cRef) && cRef.Base.FormKey == controlFurn.FormKey, "missing control chair ref");
            Need(temp.TryGetValue(Own(FrameNoCoreRefId), out var fnRef) && fnRef.Base.FormKey == Own(FrameFurnNoCoreId), "missing NoCore frame ref");
            Need(temp.TryGetValue(Own(FrameWithCoreRefId), out var fwRef) && fwRef.Base.FormKey == Own(FrameFurnWithCoreId), "missing WithCore frame ref");
            Need(temp.TryGetValue(Own(StationRefId), out var stRef) && stRef.Base.FormKey == Own(WorkbenchPaId), "missing PA station ref");
        }

        var quest = port.Quests.SingleOrDefault();
        Need(quest?.FormKey == Own(QuestId) && quest.EditorID == QuestEdid, $"missing QUST {QuestEdid}");
        if (quest != null)
        {
            Need(quest.Data?.Flags.HasFlag(Quest.Flag.StartGameEnabled) == true, "QUST is not StartGameEnabled");
            Need(quest.Stages.Select(s => s.Index).SequenceEqual(QuestStages), "QUST stages != 10,20,30,40,50");
            var qs = quest.VirtualMachineAdapter?.Scripts.ToList() ?? new();
            Need(qs.Count == 1 && qs[0].Name == QuestScript && qs[0].Properties.Count == 0, "QUST script mismatch");
        }

        // --- B. Companion DFOB Patch checks (check.md A1: EXACTLY 4 DFOB overrides, ZERO other records) ---
        var dfobMasters = dfob.ModHeader.MasterReferences.Select(m => m.Master).ToList();
        Need(dfob.ModKey == DfobPlugin, $"companion key is {dfob.ModKey}, expected {DfobPlugin}");
        Need(dfob.ModHeader.Flags.HasFlag(StarfieldModHeader.HeaderFlag.Master), "companion lacks Master flag (0x1)");
        Need(dfobMasters.SequenceEqual(new[] { SfEsm, PortPlugin }),
            $"companion masters [{string.Join(", ", dfobMasters)}] != [Starfield.esm, {PortPlugin}]");

        var allDfobRecs = dfob.EnumerateMajorRecords().ToList();
        Need(allDfobRecs.Count == 4, $"companion has {allDfobRecs.Count} records (expected EXACTLY 4 DFOB overrides)");
        var nonDfob = allDfobRecs.Where(r => r is not IDefaultObjectGetter).ToList();
        Need(nonDfob.Count == 0, $"companion contains {nonDfob.Count} non-DFOB record(s)");
        foreach (var (sfId, edid, portTargetId) in CompanionDfobTargets)
        {
            var got = dfob.DefaultObjects.FirstOrDefault(d => d.FormKey == Sf(sfId));
            Need(got != null && got.EditorID == edid && got.Object.FormKeyNullable == Own(portTargetId),
                $"companion DFOB {edid} (0x{sfId:X6}) -> {Hex(got?.Object.FormKeyNullable)}, expected {Hex(Own(portTargetId))}");
        }

        Console.WriteLine($"checked {Path.GetFileName(portPath)} (0 overrides, {port.EnumerateMajorRecords().Count()} NEW records) + " +
                          $"{Path.GetFileName(dfobPath)} ({allDfobRecs.Count} DFOB overrides)");
        Console.WriteLine($"shape race_subgraphs={raceShape} first_person_arms={armsShape}");
        foreach (var p in problems) Console.WriteLine("FAIL  " + p);
        Console.WriteLine(problems.Count == 0 ? "all checks pass" : $"{problems.Count} problem(s)");
        return problems.Count == 0 ? 0 : 1;
    }

    // ---------------------------------------------------------------- fixture & selftest

    public static int Fixture(string outDir)
    {
        var mod = new StarfieldMod(SfEsm, Release);
        mod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;

        void Kw(uint id, string edid) => mod.Keywords.Add(new Keyword(Sf(id), Release) { EditorID = edid });
        Kw(0x03430B, KwFurnPaEdid);
        Kw(0x15503F, KwFrameEdid);
        Kw(0x05BDAA, KwBatteryEdid);
        Kw(0x0BA2F6, KwCantWaitEdid);
        Kw(0x16FF02, KwIgnoreWbEdid);
        Kw(0x12F848, KwScaleOneEdid);
        Kw(0x0A56D7, KwForce1stEdid);
        Kw(0x0A56D8, KwForce3rdEdid);
        Kw(0x06D5BB, KwPathToFurnEdid);
        Kw(0x1D1BEF, KwLinkedWbContEdid);
        Kw(0x091FD4, KwWbGeneralEdid);
        var otherKw = new Keyword(Sf(0x000900), Release) { EditorID = "SynthFurnKw" };
        mod.Keywords.Add(otherKw);

        // 13-part HumanBodyPartData matching Starfield.esm 0x003481
        var hbptd = new BodyPartData(Sf(0x003481), Release) { EditorID = HumanBptdEdid };
        foreach (var (node, type, av) in new (string, int, uint)[]
        {
            ("COM", 19, 0), ("C_BackPack", 20, 0x373), ("R_Thigh", 13, 0x38E), ("L_Thigh", 10, 0x38D),
            ("L_Biceps", 6, 0x38B), ("R_Biceps", 8, 0x38C), ("C_Neck", 3, 0), ("R_Foot", 24, 0x38E),
            ("L_Foot", 23, 0x38D), ("Camera", 21, 0), ("C_Spine", 0, 0x38F), ("C_Head", 1, 0x38A), ("Root", 18, 0),
        })
        {
            var part = new BodyPart { PartNode = node, Type = (BodyPart.PartType)type, HealthPercent = new Percent(1.0) };
            if (av != 0) part.ActorValue.SetTo(Sf(av));
            hbptd.Parts.Add(part);
        }
        mod.BodyParts.Add(hbptd);

        var hrace = new Race(Sf(0x00347D), Release) { EditorID = HumanRaceEdid };
        hrace.BodyPartData.SetTo(hbptd.FormKey);
        // Two synthetic sub-graph blocks, so the "own" and "template" race shapes differ in the fixture too.
        for (int i = 0; i < 2; i++)
        {
            var sg = new Subgraph { BehaviorGraph = $"Synthetic\\Graph{i}.agx" };
            sg.AnimationPaths.Add($"Synthetic\\Animations\\Set{i}");
            hrace.Subgraphs.Add(sg);
        }
        mod.Races.Add(hrace);

        var aaNaked = new ArmorAddon(Sf(0x000D65), Release) { EditorID = NakedBodyArmaEdid };
        aaNaked.Race.SetTo(hrace.FormKey);
        mod.ArmorAddons.Add(aaNaked);
        var aaBody = new ArmorAddon(Sf(0x0030A5), Release) { EditorID = "AA_Mark1_Body" };
        aaBody.Race.SetTo(hrace.FormKey);
        mod.ArmorAddons.Add(aaBody);
        GenderedItem<Model?> Models(string stem) => new(
            new Model { File = new AssetLink<StarfieldModelAssetType>($"Synthetic\\{stem}_M.nif") },
            new Model { File = new AssetLink<StarfieldModelAssetType>($"Synthetic\\{stem}_F.nif") });
        var aaSleeves = new ArmorAddon(Sf(0x0030B1), Release)
        {
            EditorID = Mark1BodyArmaEdid,
            WorldModel = Models("Body"),
            FirstPersonModel = Models("Body_1st"),
        };
        aaSleeves.Race.SetTo(hrace.FormKey);
        mod.ArmorAddons.Add(aaSleeves);
        var aaGloves = new ArmorAddon(Sf(0x0030B2), Release)
        {
            EditorID = SpacesuitGlovesArmaEdid,
            WorldModel = Models("Gloves_Low"),
            FirstPersonModel = Models("Gloves"),
        };
        aaGloves.Race.SetTo(hrace.FormKey);
        mod.ArmorAddons.Add(aaGloves);

        ExtendedList<ArmorAddonModel> OneAddon(FormKey k) => new() { new ArmorAddonModel { ArmorAddon = new FormLinkNullable<IArmorAddonGetter>(k) } };
        mod.Armors.Add(new Armor(Sf(0x000D64), Release) { EditorID = SkinNakedEdid, Race = new FormLinkNullable<IRaceGetter>(hrace.FormKey), Armatures = OneAddon(aaNaked.FormKey) });
        mod.Armors.Add(new Armor(Sf(0x0A0001), Release) { EditorID = FrameClothesEdid, Race = new FormLinkNullable<IRaceGetter>(hrace.FormKey), FirstPersonFlags = FirstPersonFlag.BODY, Armatures = OneAddon(aaNaked.FormKey) });
        mod.Armors.Add(new Armor(Sf(0x0030A4), Release)
        {
            EditorID = Mark1BodyEdid,
            Race = new FormLinkNullable<IRaceGetter>(hrace.FormKey),
            FirstPersonFlags = (FirstPersonFlag)(1UL << 35),
            Resistances = new ExtendedList<DamageTypeValue> { new DamageTypeValue { Value = 100 } },
            Armatures = OneAddon(aaBody.FormKey),
            InstanceNaming = new FormLinkNullable<IInstanceNamingRulesGetter>(Sf(0x184BC1)),
            WorldModel = new GenderedItem<Model?>(new Model { File = new AssetLink<StarfieldModelAssetType>(@"SetDressing\SpaceSuitContainer01.nif") }, null),
        });
        mod.Armors.Add(new Armor(Sf(0x0030A6), Release) { EditorID = Mark1HelmetEdid, Race = new FormLinkNullable<IRaceGetter>(hrace.FormKey), FirstPersonFlags = (FirstPersonFlag)(1UL << 36), Resistances = new ExtendedList<DamageTypeValue> { new DamageTypeValue { Value = 50 } }, Armatures = OneAddon(aaBody.FormKey) });
        mod.Armors.Add(new Armor(Sf(0x0030A8), Release) { EditorID = Mark1PackEdid, Race = new FormLinkNullable<IRaceGetter>(hrace.FormKey), FirstPersonFlags = (FirstPersonFlag)(1UL << 37), Resistances = new ExtendedList<DamageTypeValue> { new DamageTypeValue { Value = 40 } }, Armatures = OneAddon(aaBody.FormKey) });

        mod.Furniture.Add(new Furniture(Sf(0x0027D5), Release)
        {
            EditorID = DefaultControlEdid,
            Keywords = new ExtendedList<IFormLinkGetter<IKeywordGetter>> { new FormLink<IKeywordGetter>(otherKw.FormKey) },
            Components = new ExtendedList<AComponent> { new KeywordFormComponent { Keywords = new ExtendedList<IFormLinkGetter<IKeywordGetter>> { new FormLink<IKeywordGetter>(otherKw.FormKey) } } },
        });
        mod.Furniture.Add(new Furniture(Sf(0x2B6A62), Release)
        {
            EditorID = WorkbenchArmorEdid,
            BenchType = (Furniture.BenchTypes)7,
            Keywords = new ExtendedList<IFormLinkGetter<IKeywordGetter>> { new FormLink<IKeywordGetter>(otherKw.FormKey) },
        });
        mod.MiscItems.Add(new MiscItem(Sf(0x246B71), Release) { EditorID = BatteryMiscEdid, Value = 50, Weight = 1.0f });
        mod.MaterialTypes.Add(new MaterialType(Sf(MetalActorLargeMatId), Release) { EditorID = MetalActorLargeMatEdid });

        var sbPerk = new Perk(Sf(0x12A089), Release) { EditorID = StarbornNoFallPerkEdid, MajorRecordFlagsRaw = 0x4 };
        sbPerk.Ranks.Add(new PerkRank());
        mod.Perks.Add(sbPerk);

        foreach (var (sfId, edid, _) in CompanionDfobTargets)
            mod.DefaultObjects.Add(new DefaultObject(Sf(sfId), Release) { EditorID = edid });

        Directory.CreateDirectory(outDir);
        mod.BeginWrite.ToPath(Path.Combine(outDir, "Starfield.esm")).WithNoLoadOrder().Write();
        Console.WriteLine($"wrote synthetic fixture {Path.Combine(outDir, "Starfield.esm")}");
        return 0;
    }

    public static int SelfTest(string scratchDir)
    {
        var fixDir = Path.Combine(scratchDir, "fixture");
        var outDir = Path.Combine(scratchDir, "out");
        Fixture(fixDir);
        var sfPath = Path.Combine(fixDir, "Starfield.esm");
        if (Build(sfPath, outDir, DefaultControlEdid) != 0)
            throw new Refusal("selftest build failed");
        var portPath = Path.Combine(outDir, PortPlugin.FileName);
        var dfobPath = Path.Combine(outDir, DfobPlugin.FileName);
        if (Check(portPath, dfobPath, sfPath, DefaultControlEdid) != 0)
            throw new Refusal("selftest clean check failed");

        var styles = new Cache<IModMasterStyledGetter, ModKey>(x => x.ModKey);
        styles.Set(new KeyedMasterStyle(SfEsm, MasterStyle.Full));
        styles.Set(new KeyedMasterStyle(PortPlugin, MasterStyle.Full));

        // Broken-copy 1: leak a DFOB override into the main add-only plugin -> MUST FAIL
        var bad1 = Path.Combine(scratchDir, "bad-main-override");
        {
            var mut = StarfieldMod.CreateFromBinary(portPath, Release, new BinaryReadParameters { MasterFlagsLookup = styles });
            mut.DefaultObjects.Add(new DefaultObject(Sf(0x05C254), Release) { EditorID = "PowerArmorRace_DO" });
            WritePlugin(mut, bad1, SfEsm);
            if (Check(Path.Combine(bad1, PortPlugin.FileName), dfobPath, sfPath, DefaultControlEdid) == 0)
                throw new Refusal("selftest failed: DFOB override leaked into add-only main plugin was not rejected");
        }

        // Broken-copy 2: corrupt LeftFoot BPTD AV from raw Starfield.esm 0x35E to Own(0x812) -> MUST FAIL
        var bad2 = Path.Combine(scratchDir, "bad-bptd-foot");
        {
            var mut = StarfieldMod.CreateFromBinary(portPath, Release, new BinaryReadParameters { MasterFlagsLookup = styles });
            mut.BodyParts.First().Parts.First(p => p.Type == BodyPart.PartType.LeftFoot).ActorValue.SetTo(Own(FusionChargeAvId));
            WritePlugin(mut, bad2, SfEsm);
            if (Check(Path.Combine(bad2, PortPlugin.FileName), dfobPath, sfPath, DefaultControlEdid) == 0)
                throw new Refusal("selftest failed: non-raw LeftFoot BPTD AV was not rejected");
        }

        // Broken-copy 3: drop one DFOB from companion patch (3 instead of 4) -> MUST FAIL
        var bad3 = Path.Combine(scratchDir, "bad-dfob-count");
        {
            var mut = StarfieldMod.CreateFromBinary(dfobPath, Release, new BinaryReadParameters { MasterFlagsLookup = styles });
            mut.DefaultObjects.Remove(Sf(0x15503E));
            WritePlugin(mut, bad3, SfEsm, PortPlugin);
            if (Check(portPath, Path.Combine(bad3, DfobPlugin.FileName), sfPath, DefaultControlEdid) == 0)
                throw new Refusal("selftest failed: companion patch with 3/4 DFOBs was not rejected");
        }

        // fix2: the "template" race shape builds and checks clean too.
        var outB = Path.Combine(scratchDir, "out-template");
        if (Build(sfPath, outB, DefaultControlEdid, RaceSubgraphsTemplate, FirstPersonArmsSpacesuit) != 0)
            throw new Refusal("selftest template-race build failed");
        var portB = Path.Combine(outB, PortPlugin.FileName);
        if (Check(portB, Path.Combine(outB, DfobPlugin.FileName), sfPath, DefaultControlEdid) != 0)
            throw new Refusal("selftest template-race check failed");

        // Broken-copy 4: template race named AND own sub-graph blocks kept (a mix of the two shapes) -> MUST FAIL
        var bad4 = Path.Combine(scratchDir, "bad-race-mix");
        {
            var mut = StarfieldMod.CreateFromBinary(portPath, Release, new BinaryReadParameters { MasterFlagsLookup = styles });
            mut.Races.First().SubgraphTemplateRace.SetTo(Sf(0x00347D));
            WritePlugin(mut, bad4, SfEsm);
            if (Check(Path.Combine(bad4, PortPlugin.FileName), dfobPath, sfPath, DefaultControlEdid) == 0)
                throw new Refusal("selftest failed: a race with a template race and its own sub-graph blocks was not rejected");
        }

        // Broken-copy 5: own shape with the sub-graph blocks dropped and no template race -> MUST FAIL
        var bad5 = Path.Combine(scratchDir, "bad-race-empty");
        {
            var mut = StarfieldMod.CreateFromBinary(portPath, Release, new BinaryReadParameters { MasterFlagsLookup = styles });
            mut.Races.First().Subgraphs.Clear();
            WritePlugin(mut, bad5, SfEsm);
            if (Check(Path.Combine(bad5, PortPlugin.FileName), dfobPath, sfPath, DefaultControlEdid) == 0)
                throw new Refusal("selftest failed: a race with no sub-graph block and no template race was not rejected");
        }

        // Broken-copy 6: the frame's first-person sleeve without its hands addon -> MUST FAIL
        var bad6 = Path.Combine(scratchDir, "bad-arms-half");
        {
            var mut = StarfieldMod.CreateFromBinary(portPath, Release, new BinaryReadParameters { MasterFlagsLookup = styles });
            var frame = mut.Armors.First(a => a.FormKey == Own(FrameArmorId));
            frame.Armatures.RemoveAt(1);
            WritePlugin(mut, bad6, SfEsm);
            if (Check(Path.Combine(bad6, PortPlugin.FileName), dfobPath, sfPath, DefaultControlEdid) == 0)
                throw new Refusal("selftest failed: a first-person sleeve without hands was not rejected");
        }

        Console.WriteLine("selftest pass: add-only main ESM, exact 4-DFOB companion ESM, raw BPTD 0x2EF..0x388 incl. feet, both race sub-graph shapes, first-person arms, and 6 broken-copy rejections verified");
        return 0;
    }
}

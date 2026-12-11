// PowerArmorProbe: does Starfield still run Fallout 4's power armor path? (docs/research/power-armor-probe.md)
//
// FO4SFPowerArmorProbe.esm (master Starfield.esm only; adds records, overrides none):
//   CELL  FO4SF_PAProbeCell      an interior cell of its own (`coc FO4SF_PAProbeCell`): vanilla platform floor and lights
//                                (the constants dotnet/TestCell proved), a COC marker, the two furniture references below
//   FURN  FO4SF_PAProbeSuit      a copy of the control furniture (every field of it; the one named on the command line,
//                                NPCChairTech03_Free_270 by default) with one more keyword, FurnitureTypePowerArmor
//   REFR  suit                   FO4SF_PAProbeSuit, 2.5 m to the right of the arrival (temporary)
//   REFR  control                the vanilla control furniture itself, 2.5 m to the left (temporary): the player must
//                                be able to sit on it, or the session proves nothing
//   RACE  FO4SF_PARace           a copy of HumanRace (name replaced by a plain string)
//   QUST  FO4SF_PAHandQuest      the by-hand mode (FAL-273): start game enabled, NO properties, script FO4SF_PAHandQuest: moves the player
//                                into the cell, says on screen what stands where and what the engine answered to SwitchToPowerArmor
//   QUST  FO4SF_PAEntryQuest     the power armor ENTRY by script (FAL-361, piece B of FAL-359): start game enabled, NO properties.
//                                On sitting on FURN FO4SF_PAEntryFurn (a copy of the control, no keyword) it does NOT swap the race (PC run: the copy has
//                                no skin); it adds and equips ARMO FO4SF_PAFrame, FO4SF_PAPieceHelm, FO4SF_PAPieceTorso and sets AVIF
//                                FO4SF_PAInPowerArmor to 1; sitting on the control chair undoes all of it. The by-hand quest above is
//                                start game enabled only with --with-hand (the two would both move the player and both talk).
//   QUST  FO4SF_PAProbeQuest     start game enabled, stages 10 / 20 / 30, script FO4SF_PAProbeQuest with NO properties
//                                (the script finds every form with Game.GetFormFromFile; a property would make the
//                                temporary references persistent)
// The vanilla records are found by EditorID in Starfield.esm (no FormID of Starfield.esm is assumed here except the
// TestCell ones: floor 050776, omni light 03D38C, COC marker 000032, lighting template 006658, image space 122393).
// The local ids are the script's (scripts/planet/FO4SF_PAProbeQuest.psc; tests/test_power_armor_probe.py compares).
//
// usage: PowerArmorProbe build <Starfield.esm> <out dir> [--control <furniture editor id>] [--with-hand] [--frame-art <ARMO editor id>] [--piece-art <ARMO editor id>]
//        PowerArmorProbe check <plugin> <Starfield.esm> [same options]     exit 1 on a mismatch
//        --frame-art / --piece-art: copy that vanilla ARMO (every field: its armatures, which are what make it wearable, and its own slot)
//        into the frame / both pieces. Defaults Spacesuit_Mark1_Body / _Helmet / _Backpack (--pack-art: the second piece; the PC run of #733: an ARMO with NO armature
//        is refused by the equip, with any race), so a stage always carries art; `none` is the offline test's opt-out, never the game's.
// Variants (--variant race,furniture,keyword; none by default: the kit of the first PC run, 11 Nov, where stage 10 did
// nothing). The owner PC found Starfield.esm keeps Fallout 4's power armor default objects (DFOB) under the same form
// ids with an empty DATA: PowerArmorRace_DO, PowerArmorDefaultFrameFurniture_DO, PowerArmorArmorKeyword_DO. A variant
// overrides those in this plugin (a record override, no native code), each on its own so the log names which one
// SwitchToPowerArmor needs:
//   race       PowerArmorRace_DO -> FO4SF_PARace
//   furniture  PowerArmorDefaultFrameFurniture_DO -> FO4SF_PAProbeSuit, and the suit also gets isPowerArmorFrame
//   keyword    PowerArmorArmorKeyword_DO -> KYWD FO4SF_PAArmorKeyword (ours, 000807)
//   armor      PowerArmorDefaultFrameArmor_DO -> ARMO FO4SF_PAFrameArmor (ours, 000808): a copy of a plain vanilla armor
//              (--armor <editor id>, required with this variant: the tool lists candidates when it is missing) plus
//              isPowerArmorFrame, in its KWDA list and its keyword form component. The PC crash of 11 Nov (a null frame
//              armor inside the native) is why: the native takes the frame armor from this default object.
// usage: PowerArmorProbe build <Starfield.esm> <out dir> [--control <furniture editor id>] [--variant <list>] [--armor <armor editor id>] [--kw-first]
//        PowerArmorProbe check <plugin> <Starfield.esm> [--control <furniture editor id>] [--variant <list>] [--armor <armor editor id>]     exit 1 on a mismatch
//        PowerArmorProbe fixture <out dir>             a synthetic Starfield.esm holding the three records looked up
using System.Globalization;
using Mutagen.Bethesda.Plugins;
using Mutagen.Bethesda.Plugins.Binary.Parameters;
using Mutagen.Bethesda.Plugins.Records;
using Mutagen.Bethesda.Starfield;
using Noggog;

try
{
    var rest = args.ToList();
    var control = "NPCChairTech03_Free_270";
    string? Take(string flag)
    {
        int j = rest.IndexOf(flag);
        if (j < 0) return null;
        if (j + 1 >= rest.Count) throw new PowerArmorProbe.Refusal(flag + " needs an editor ID");
        var v = rest[j + 1];
        rest.RemoveRange(j, 2);
        return v;
    }
    control = Take("--control") ?? control;
    string? fa = Take("--frame-art"), pa = Take("--piece-art");
    if (fa != null) PowerArmorProbe.FrameArt = fa == "none" ? null : fa;
    if (pa != null) PowerArmorProbe.PieceArt = pa == "none" ? null : pa;
    string? ka = Take("--pack-art");
    if (ka != null) PowerArmorProbe.PackArt = ka == "none" ? null : ka;
    string armorEdid = Take("--armor") ?? "";
    PowerArmorProbe.KwFirst = rest.Remove("--kw-first");
    var variants = PowerArmorProbe.ParseVariants(Take("--variant") ?? "");
    int w = rest.IndexOf("--with-hand");
    if (w >= 0) { PowerArmorProbe.WithHand = true; rest.RemoveAt(w); }
    if (rest.Count == 3 && rest[0] == "build") return PowerArmorProbe.Build(rest[1], rest[2], control, variants, armorEdid);
    if (rest.Count == 3 && rest[0] == "check") return PowerArmorProbe.Check(rest[1], rest[2], control, variants, armorEdid);
    if (rest.Count == 2 && rest[0] == "fixture") return PowerArmorProbe.Fixture(rest[1]);
}
catch (PowerArmorProbe.Refusal r)
{
    Console.Error.WriteLine("refused: " + r.Message);
    return 1;
}
Console.Error.WriteLine("usage: PowerArmorProbe build <Starfield.esm> <out dir> [--control <edid>] [--with-hand] [--frame-art <edid>] [--piece-art <edid>] [--pack-art <edid>] [--variant race,furniture,keyword,armor,pabptd] [--armor <edid>] [--kw-first] | " +
                        "check <plugin> <Starfield.esm> [same options] | fixture <out dir>");
return 2;

static class PowerArmorProbe
{
    public class Refusal(string m) : Exception(m);

    // options (set by the command line; check must be given the same ones as build)
    public static string? FrameArt = "Spacesuit_Mark1_Body", PieceArt = "Spacesuit_Mark1_Helmet", PackArt = "Spacesuit_Mark1_Backpack";   // PC run of #733 at 8fe7c27e: two pieces in ONE slot push each other off
    public static bool WithHand;

    const StarfieldRelease Release = StarfieldRelease.Starfield;
    static readonly ModKey SfEsm = ModKey.FromFileName("Starfield.esm");
    public static readonly ModKey Plugin = ModKey.FromFileName("FO4SFPowerArmorProbe.esm");

    // the layout (scripts/planet/FO4SF_PAProbeQuest.psc carries the same ids)
    const uint CellId = 0x800, SuitId = 0x801, RaceId = 0x802, QuestId = 0x803, SuitRefId = 0x804, ControlRefId = 0x805,
        CocRefId = 0x806, HandQuestId = 0x809, ArrivalRefId = 0x80A,
        EntryQuestId = 0x80B, EntryFurnId = 0x80C, EntryRefId = 0x80D, InPaId = 0x80E, FrameId = 0x80F, PieceHelmId = 0x810, PieceTorsoId = 0x811, FirstTileId = 0x820;
    const string CellEdid = "FO4SF_PAProbeCell", SuitEdid = "FO4SF_PAProbeSuit", RaceEdid = "FO4SF_PARace",
        QuestEdid = "FO4SF_PAProbeQuest", Script = "FO4SF_PAProbeQuest", HandQuestEdid = "FO4SF_PAHandQuest", HandScript = "FO4SF_PAHandQuest",
        EntryQuestEdid = "FO4SF_PAEntryQuest", EntryScript = "FO4SF_PAEntryQuest", EntryFurnEdid = "FO4SF_PAEntryFurn", InPaEdid = "FO4SF_PAInPowerArmor",
        FrameEdid = "FO4SF_PAFrame", PieceHelmEdid = "FO4SF_PAPieceHelm", PieceTorsoEdid = "FO4SF_PAPieceTorso";
    const string KeywordEdid = "FurnitureTypePowerArmor", HumanRaceEdid = "HumanRace", FrameKeywordEdid = "isPowerArmorFrame";
    const uint ArmorKeywordId = 0x807;
    const string ArmorKeywordEdid = "FO4SF_PAArmorKeyword";
    // --kw-first: FurnitureTypePowerArmor goes first in the suit's keyword list (PC check of 11 Nov: the copied chair's own six
    // keywords read true on the suit reference and the appended seventh, ours, read false; first is the cheap try, untested)
    public static bool KwFirst;
    const uint FrameArmorId = 0x808;
    const string FrameArmorEdid = "FO4SF_PAFrameArmor";
    // variant -> the vanilla default object it overrides
    static readonly Dictionary<string, string> Dobj = new()
    {
        ["race"] = "PowerArmorRace_DO", ["furniture"] = "PowerArmorDefaultFrameFurniture_DO", ["keyword"] = "PowerArmorArmorKeyword_DO",
        ["armor"] = "PowerArmorDefaultFrameArmor_DO",
    };
    const string BptdVariant = "pabptd";
    const uint BodyPartDataId = 0x812;
    const string BodyPartDataEdid = "FO4SF_PABodyPartData", HumanBptdEdid = "HumanBodyPartData";
    static readonly (uint Av, string Name, BodyPart.PartType[] Parts)[] PaConditions =
    {
        (0x2EF, "PowerArmorHeadCondition", new[] { BodyPart.PartType.Head1 }),
        (0x2F0, "PowerArmorTorsoCondition", new[] { BodyPart.PartType.Torso }),
        (0x2F1, "PowerArmorLeftArmCondition", new[] { BodyPart.PartType.LeftArm1 }),
        (0x35D, "PowerArmorRightArmCondition", new[] { BodyPart.PartType.RightArm1 }),
        (0x35E, "PowerArmorLeftLegCondition", new[] { BodyPart.PartType.LeftLeg1, BodyPart.PartType.LeftFoot }),
        (0x388, "PowerArmorRightLegCondition", new[] { BodyPart.PartType.RightLeg1, BodyPart.PartType.RightFoot }),
    };
    static FormKey? PaAvFor(BodyPart.PartType t)
    {
        foreach (var (av, _, parts) in PaConditions) if (parts.Contains(t)) return Sf(av);
        return null;
    }
    static string Hex(FormKey? k) => k is { } f && !f.IsNull ? $"{f.ID:X6}:{f.ModKey.FileName}" : "none";
    public static List<string> ParseVariants(string list)
    {
        var v = list.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries).Distinct().ToList();
        var bad = v.Where(x => !Dobj.ContainsKey(x) && x != BptdVariant).ToList();
        if (bad.Count > 0) throw new Refusal($"unknown variant {string.Join(", ", bad)} (race, furniture, keyword, armor, pabptd)");
        return v;
    }
    static List<string> DobjVariants(List<string> variants) => variants.Where(Dobj.ContainsKey).ToList();
    static FormKey Target(string variant) => variant switch
    {
        "race" => Own(RaceId), "furniture" => Own(SuitId), "armor" => Own(FrameArmorId), _ => Own(ArmorKeywordId),
    };
    // dotnet/TestCell's vanilla forms
    const uint Floor = 0x050776, Omni = 0x03D38C, CocMarker = 0x000032, XMarker = 0x00003B, LightingTemplate = 0x006658, ImageSpace = 0x122393;
    const float Tile = 8f, LightZ = 4f;
    static readonly P3Float SuitPos = new(0, -2.5f, 0), ControlPos = new(0, 2.5f, 0), CocPos = new(-5, 0, 0.1f), EntryPos = new(3, 0, 0);
    static readonly ushort[] Stages = { 10, 20, 30 };
    const string RaceName = "FO4SF PA race";

    static FormKey Own(uint id) => new(Plugin, id);
    static FormKey Sf(uint id) => new(SfEsm, id);
    static string F(float v) => v.ToString("0.##", CultureInfo.InvariantCulture);

    static IStarfieldModDisposableGetter OpenTemplate(string path)
    {
        var styles = new Cache<IModMasterStyledGetter, ModKey>(x => x.ModKey);
        styles.Set(new KeyedMasterStyle(SfEsm, MasterStyle.Full));
        return StarfieldMod.CreateFromBinaryOverlay(path, Release, new BinaryReadParameters { MasterFlagsLookup = styles });
    }

    static T One<T>(IEnumerable<T> items, string edid, string what) where T : IMajorRecordGetter
    {
        var hits = items.Where(x => string.Equals(x.EditorID, edid, StringComparison.OrdinalIgnoreCase)).ToList();
        if (hits.Count != 1) throw new Refusal($"{hits.Count} {what} named {edid} in Starfield.esm (one needed)");
        return hits[0];
    }

    // ---------------------------------------------------------------- build

    // the vanilla armor a frame armor copies: named with --armor; without it the tool lists what Starfield.esm has
    static IArmorGetter FrameArmorTemplate(IStarfieldModDisposableGetter sf, string armorEdid)
    {
        if (armorEdid != "") return One(sf.Armors, armorEdid, "ARMO");
        var some = sf.Armors.Where(a => a.EditorID != null).Select(a => a.EditorID!).OrderBy(x => x, StringComparer.OrdinalIgnoreCase).Take(12);
        throw new Refusal($"the armor variant copies a plain vanilla armor: name it with --armor <editor id> ({sf.Armors.Count} ARMO in Starfield.esm, " +
                          $"the first by editor ID: {string.Join(", ", some)})");
    }

    // a keyword of ours on a copied record in its KWDA list and in its keyword form component (the same two places the suit uses)
    static void AddKeywordBoth(IList<IFormLinkGetter<IKeywordGetter>> list, IList<IFormLinkGetter<IKeywordGetter>> comp, FormKey k)
    {
        if (!list.Any(x => x.FormKey == k)) list.Add(new FormLink<IKeywordGetter>(k));
        if (!comp.Any(x => x.FormKey == k)) comp.Add(new FormLink<IKeywordGetter>(k));
    }

    public static int Build(string templatePath, string outDir, string controlEdid, List<string> variants, string armorEdid = "")
    {
        using var sf = OpenTemplate(templatePath);
        var kw = One(sf.Keywords, KeywordEdid, "KYWD");
        var humanRace = One(sf.Races, HumanRaceEdid, "RACE");
        var control = One(sf.Furniture, controlEdid, "FURN");
        if (control.Keywords?.Any(k => k.FormKey == kw.FormKey) == true)
            throw new Refusal($"{controlEdid} already carries {KeywordEdid}: it is no control");

        var mod = new StarfieldMod(Plugin, Release);
        mod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;               // as every plugin of ours that loads
        mod.ModHeader.Author = "fo4-to-starfield";

        // the suit furniture: the control's fields, plus the power armor keyword (nothing else differs)
        var suit = (Furniture)control.Duplicate(Own(SuitId), new Furniture.TranslationMask(defaultOn: true) { Name = false });
        suit.EditorID = SuitEdid;
        suit.Name = null;
        suit.Keywords ??= new ExtendedList<IFormLinkGetter<IKeywordGetter>>();
        if (KwFirst) suit.Keywords.Insert(0, new FormLink<IKeywordGetter>(kw.FormKey));
        else suit.Keywords.Add(new FormLink<IKeywordGetter>(kw.FormKey));
        if (variants.Contains("furniture"))
            suit.Keywords.Add(new FormLink<IKeywordGetter>(One(sf.Keywords, FrameKeywordEdid, "KYWD").FormKey));
        // PC run of 11 Nov: `haskeyword 0003430B` on the suit reference printed 0 although the base FURN lists the keyword in
        // its KWDA, so the game does not read that list for this record. Starfield also keeps a record's keywords in a
        // keyword form component (Components): the same keywords are written there too (supported hypothesis, untested:
        // the PC compares a vanilla keyworded FURN; the script logs HasKeyword on the reference before the call)
        var comp = suit.Components.OfType<KeywordFormComponent>().FirstOrDefault();
        if (comp == null) { comp = new KeywordFormComponent(); suit.Components.Add(comp); }
        // the component is rebuilt in the list's order (FAL-342: a copy keeps the control's own component, and appending to it left
        // the power armor keyword last there under --kw-first); keywords it already held that the list lacks follow
        var held = (comp.Keywords ?? new ExtendedList<IFormLinkGetter<IKeywordGetter>>()).Select(k => k.FormKey).ToList();
        comp.Keywords = new ExtendedList<IFormLinkGetter<IKeywordGetter>>(
            suit.Keywords.Select(k => k.FormKey).Concat(held.Where(h => !suit.Keywords.Any(k => k.FormKey == h))).Select(k => (IFormLinkGetter<IKeywordGetter>)new FormLink<IKeywordGetter>(k)));
        mod.Furniture.Add(suit);

        var race = (Race)humanRace.Duplicate(Own(RaceId), new Race.TranslationMask(defaultOn: true) { Name = false });
        race.EditorID = RaceEdid;
        race.Name = RaceName;
        mod.Races.Add(race);

        string bptdNote = "";
        if (variants.Contains(BptdVariant))
        {
            var humanBptd = One(sf.BodyParts, HumanBptdEdid, "BPTD");
            if (humanRace.BodyPartData.FormKey != humanBptd.FormKey)
                throw new Refusal($"{HumanRaceEdid} uses body part data {humanRace.BodyPartData.FormKey}, not {HumanBptdEdid} {humanBptd.FormKey}: the copy would not be the race's own");
            var bptd = (BodyPartData)humanBptd.Duplicate(Own(BodyPartDataId));
            bptd.EditorID = BodyPartDataEdid;
            var set = new List<string>();
            foreach (var (av, name, types) in PaConditions)
            {
                var hits = bptd.Parts.Where(p => types.Contains(p.Type)).ToList();
                if (hits.Count == 0)
                    throw new Refusal($"{HumanBptdEdid} has no part of type {string.Join("/", types)} for {name} {av:X3}");
                foreach (var part in hits)
                {
                    set.Add($"{part.PartNode} ({part.Type}) {part.ActorValue.FormKeyNullable?.ToString() ?? "none"} -> {Sf(av)}");
                    part.ActorValue.SetTo(Sf(av));
                }
            }
            mod.BodyParts.Add(bptd);
            race.BodyPartData.SetTo(bptd.FormKey);
            bptdNote = $"; BPTD {BodyPartDataEdid} {bptd.FormKey} = copy of {humanBptd.EditorID} {humanBptd.FormKey} ({bptd.Parts.Count} parts), " +
                       $"set: {string.Join("; ", set)}; RACE {RaceEdid} body part data -> {bptd.FormKey}";
        }

        // the entry kit (FAL-361): a furniture of ours that is the control's fields and no keyword, the value, the frame and the pieces
        var entry = (Furniture)control.Duplicate(Own(EntryFurnId), new Furniture.TranslationMask(defaultOn: true) { Name = false });
        entry.EditorID = EntryFurnEdid;
        entry.Name = null;
        mod.Furniture.Add(entry);
        mod.ActorValueInformation.Add(new ActorValueInformation(Own(InPaId), Release)
        {
            EditorID = InPaEdid, Name = "FO4SF in power armor", Type = ActorValueInformation.Types.Variable,
            Flags = ActorValueInformation.Flag.DefaultToZero, DefaultValue = 0f, Min = 0f, Max = 1f,
        });
        IArmorGetter? frameArt = FrameArt == null ? null : One(sf.Armors, FrameArt, "ARMO");
        IArmorGetter? pieceArt = PieceArt == null ? null : One(sf.Armors, PieceArt, "ARMO");
        IArmorGetter? packArt = PackArt == null ? null : One(sf.Armors, PackArt, "ARMO");
        foreach (var (id, edid, name, slot, art) in Armors(frameArt, pieceArt, packArt))
        {
            var armor = art == null ? new Armor(Own(id), Release) : (Armor)art.Duplicate(Own(id));
            armor.EditorID = edid;
            armor.Name = name;
            armor.VirtualMachineAdapter = null;
            if (art == null) armor.FirstPersonFlags = slot;          // copied art keeps its own slot: a helmet copy forced into Hat was not drawn (PC run)
            // a copy keeps the source's keywords, value, weight and health: the game goes by the keywords for a spacesuit part (PC run of
            // #733 at 59a76008: a copy without KSIZ/KWDA and with a zero DATA was worn but not drawn, the vanilla set drew)
            if (art == null) { armor.Keywords = null; armor.Value = 0; armor.Weight = 0; }
            if (art == null) armor.Race.SetTo(humanRace.FormKey);   // no race swap (PC run of #733: the copied race has no skin): the player stays HumanRace
            mod.Armors.Add(armor);
        }

        // the frame armor of the armor variant: a copy of a plain vanilla armor plus isPowerArmorFrame
        string frameNote = "";
        if (variants.Contains("armor"))
        {
            var tmpl = FrameArmorTemplate(sf, armorEdid);
            var frameKw = One(sf.Keywords, FrameKeywordEdid, "KYWD").FormKey;
            var fa = (Armor)tmpl.Duplicate(Own(FrameArmorId), new Armor.TranslationMask(defaultOn: true) { Name = false, Description = false });
            fa.EditorID = FrameArmorEdid;
            fa.Name = null;
            fa.Description = null;
            fa.Keywords ??= new ExtendedList<IFormLinkGetter<IKeywordGetter>>();
            var fcomp = fa.Components.OfType<KeywordFormComponent>().FirstOrDefault();
            if (fcomp == null) { fcomp = new KeywordFormComponent(); fa.Components.Add(fcomp); }
            fcomp.Keywords ??= new ExtendedList<IFormLinkGetter<IKeywordGetter>>();
            foreach (var k in fa.Keywords) if (!fcomp.Keywords.Any(x => x.FormKey == k.FormKey)) fcomp.Keywords.Add(new FormLink<IKeywordGetter>(k.FormKey));
            AddKeywordBoth(fa.Keywords, fcomp.Keywords, frameKw);
            mod.Armors.Add(fa);
            frameNote = $"; ARMO {FrameArmorEdid} = copy of {tmpl.EditorID} {tmpl.FormKey} + {FrameKeywordEdid} {frameKw}";
        }

        // the default objects a variant overrides: the vanilla record, only its Object pointing at ours
        if (variants.Contains("keyword"))
            mod.Keywords.Add(new Keyword(Own(ArmorKeywordId), Release) { EditorID = ArmorKeywordEdid });
        foreach (var v in DobjVariants(variants))
        {
            var d = One(sf.DefaultObjects, Dobj[v], "DFOB");
            var o = d.DeepCopy();                                        // the same FormKey: an override
            mod.DefaultObjects.Add(o);
            o.Object.SetTo(Target(v));
        }

        // the cell: platform floor, lights, COC marker, the two furniture references
        var cell = new Cell(Own(CellId), Release) { EditorID = CellEdid, Flags = Cell.Flag.IsInteriorCell };
        cell.LightingTemplate.SetTo(Sf(LightingTemplate));
        cell.ImageSpace.SetTo(Sf(ImageSpace));
        cell.EnvironmentMap = "Data\\Textures\\Cubemaps\\Cell_HiTechHallCube.dds";
        uint next = FirstTileId;
        var zero = new P3Float(0, 0, 0);
        PlacedObject Ref(uint id, FormKey b, P3Float pos, P3Float rot, string? edid = null) =>
            new(Own(id), Release) { EditorID = edid, Base = new FormLinkNullable<IPlaceableObjectGetter>(b), Position = pos, Rotation = rot };
        // the hand quest moves the player here from another cell: a temporary reference of an unloaded cell cannot be found by
        // Game.GetFormFromFile (FAL-316 finding), a persistent one can; XMarker 00003B as dotnet/CoreStorage
        var arrival = Ref(ArrivalRefId, Sf(XMarker), CocPos, new P3Float(0, 0, (float)(Math.PI / 2)), "FO4SF_PAProbeArrival");
        arrival.MajorRecordFlagsRaw |= 0x400;
        cell.Persistent.Add(arrival);
        cell.Temporary.Add(Ref(CocRefId, Sf(CocMarker), CocPos, new P3Float(0, 0, (float)(Math.PI / 2))));       // facing +X
        cell.Temporary.Add(Ref(SuitRefId, suit.FormKey, SuitPos, zero, "FO4SF_PAProbeSuitRef"));
        cell.Temporary.Add(Ref(ControlRefId, control.FormKey, ControlPos, zero, "FO4SF_PAProbeControlRef"));
        cell.Temporary.Add(Ref(EntryRefId, entry.FormKey, EntryPos, zero, "FO4SF_PAEntryFurnRef"));
        for (float x = -Tile; x <= Tile; x += Tile)
            for (float y = -Tile; y <= Tile; y += Tile) cell.Temporary.Add(Ref(next++, Sf(Floor), new P3Float(x, y, 0), zero));
        for (float x = -4; x <= 4; x += 8)
            for (float y = -4; y <= 4; y += 8) cell.Temporary.Add(Ref(next++, Sf(Omni), new P3Float(x, y, LightZ), zero));
        var cid = cell.FormKey.ID;
        var block = new CellBlock { BlockNumber = (int)(cid % 10), GroupType = GroupTypeEnum.InteriorCellBlock };
        var sub = new CellSubBlock { BlockNumber = (int)((cid / 10) % 10), GroupType = GroupTypeEnum.InteriorCellSubBlock };
        sub.Cells.Add(cell);
        block.SubBlocks.Add(sub);
        mod.Cells.Records.Add(block);

        // the quest (dotnet/PlanetProbe's proven shape), three stages, no properties
        var quest = new Quest(Own(QuestId), Release)
        {
            EditorID = QuestEdid, Name = "FO4SF power armor probe", FormVersion = 581, Version2 = 12,
            Data = new QuestData { Flags = Quest.Flag.StartGameEnabled, Priority = 30 },
        };
        foreach (var s in Stages) quest.Stages.Add(new QuestStage { Index = s });
        quest.VirtualMachineAdapter = new QuestAdapter
        {
            Version = 6, ObjectFormat = 2, ExtraBindDataVersion = 3,
            Script = new ScriptEntry { Name = "", Flags = ScriptEntry.Flag.Local },
        };
        quest.VirtualMachineAdapter.Scripts.Add(new ScriptEntry { Name = Script, Flags = ScriptEntry.Flag.Local });
        mod.Quests.Add(quest);

        // the by-hand quest: one stage, no properties (the script finds every form with Game.GetFormFromFile)
        var handQuest = new Quest(Own(HandQuestId), Release)
        {
            EditorID = HandQuestEdid, Name = "FO4SF power armor by hand", FormVersion = 581, Version2 = 12,
            Data = new QuestData { Flags = WithHand ? Quest.Flag.StartGameEnabled : default, Priority = 30 },
        };
        handQuest.Stages.Add(new QuestStage { Index = 10 });
        // the hand script is attached only with --with-hand: a quest script's OnInit runs although the quest is not start game enabled
        // (PC run of #733: it moved the player and called SwitchToPowerArmor over the entry quest)
        if (WithHand)
        {
            handQuest.VirtualMachineAdapter = new QuestAdapter
            {
                Version = 6, ObjectFormat = 2, ExtraBindDataVersion = 3,
                Script = new ScriptEntry { Name = "", Flags = ScriptEntry.Flag.Local },
            };
            handQuest.VirtualMachineAdapter.Scripts.Add(new ScriptEntry { Name = HandScript, Flags = ScriptEntry.Flag.Local });
        }
        mod.Quests.Add(handQuest);

        // the entry quest (FAL-361): one stage, no properties, start game enabled
        var entryQuest = new Quest(Own(EntryQuestId), Release)
        {
            EditorID = EntryQuestEdid, Name = "FO4SF power armor entry", FormVersion = 581, Version2 = 12,
            Data = new QuestData { Flags = Quest.Flag.StartGameEnabled, Priority = 30 },
        };
        entryQuest.Stages.Add(new QuestStage { Index = 10 });
        entryQuest.VirtualMachineAdapter = new QuestAdapter
        {
            Version = 6, ObjectFormat = 2, ExtraBindDataVersion = 3,
            Script = new ScriptEntry { Name = "", Flags = ScriptEntry.Flag.Local },
        };
        entryQuest.VirtualMachineAdapter.Scripts.Add(new ScriptEntry { Name = EntryScript, Flags = ScriptEntry.Flag.Local });
        mod.Quests.Add(entryQuest);
        mod.ModHeader.Stats.NextFormID = next;

        Write(mod, outDir, SfEsm);
        var path = Path.Combine(outDir, Plugin.FileName);
        Console.WriteLine($"wrote {path} ({new FileInfo(path).Length:N0} bytes): CELL {CellEdid} {cell.FormKey}, FURN {SuitEdid} = copy of " +
                          $"{control.EditorID} {control.FormKey} + {kw.EditorID} {kw.FormKey}, control reference of {control.EditorID}, " +
                          $"RACE {RaceEdid} = copy of {humanRace.EditorID} {humanRace.FormKey}, QUST {HandQuestEdid} (start game enabled: {WithHand}), QUST {EntryQuestEdid}, FURN {EntryFurnEdid}, AVIF {InPaEdid}, ARMO {FrameEdid} / {PieceHelmEdid} / {PieceTorsoEdid} (art: frame {FrameArt ?? "none"}, pieces {PieceArt ?? "none"}), QUST {QuestEdid} stages [{string.Join(",", Stages)}]" +
                          frameNote + bptdNote + (variants.Count == 0 ? "" : "; variant " + string.Join(",", variants) + ": " +
                          string.Join(", ", DobjVariants(variants).Select(v => $"{Dobj[v]} -> {Target(v)}"))));
        return 0;
    }

    static (uint Id, string Edid, string Name, FirstPersonFlag Slot, IArmorGetter? Art)[] Armors(IArmorGetter? frameArt, IArmorGetter? pieceArt, IArmorGetter? packArt) => new[]
    {
        (FrameId, FrameEdid, "FO4SF power armor frame", FirstPersonFlag.BODY, frameArt),
        (PieceHelmId, PieceHelmEdid, "FO4SF power armor helmet", FirstPersonFlag.Hat, pieceArt),
        (PieceTorsoId, PieceTorsoEdid, "FO4SF power armor torso plate", FirstPersonFlag.UpperBody1VisOnly, packArt),
    };

    static void Write(StarfieldMod mod, string outDir, params ModKey[] masters)
    {
        Directory.CreateDirectory(outDir);
        var path = Path.Combine(outDir, mod.ModKey.FileName);
        // an existing plugin stays until the write succeeds; Mutagen needs the plugin's own file name, so write in a temp folder
        var tmpDir = Path.Combine(outDir, ".tmp-" + Guid.NewGuid().ToString("N"));
        try
        {
            Directory.CreateDirectory(tmpDir);
            var tmp = Path.Combine(tmpDir, mod.ModKey.FileName);
            mod.BeginWrite.ToPath(tmp).WithLoadOrder(masters)
                .WithKnownMasters(masters.Select(m => new KeyedMasterStyle(m, MasterStyle.Full)).ToArray()).Write();
            File.Move(tmp, path, overwrite: true);
        }
        finally
        {
            if (Directory.Exists(tmpDir)) Directory.Delete(tmpDir, true);
        }
    }

    // ---------------------------------------------------------------- check (Mutagen read-back)

    public static int Check(string pluginPath, string templatePath, string controlEdid, List<string> variants, string armorEdid = "")
    {
        using var sf = OpenTemplate(templatePath);
        var kw = One(sf.Keywords, KeywordEdid, "KYWD");
        var humanRace = One(sf.Races, HumanRaceEdid, "RACE");
        var control = One(sf.Furniture, controlEdid, "FURN");
        var styles = new Cache<IModMasterStyledGetter, ModKey>(x => x.ModKey);
        styles.Set(new KeyedMasterStyle(SfEsm, MasterStyle.Full));
        using var mod = StarfieldMod.CreateFromBinaryOverlay(pluginPath, Release, new BinaryReadParameters { MasterFlagsLookup = styles });
        var problems = new List<string>();
        void Need(bool ok, string what) { if (!ok) problems.Add(what); }

        var masters = mod.ModHeader.MasterReferences.Select(m => m.Master).ToList();
        Console.WriteLine($"{Path.GetFileName(pluginPath)}: header {mod.ModHeader.Flags}, masters [{string.Join(", ", masters)}], next 0x{mod.ModHeader.Stats.NextFormID:X}");
        Need(mod.ModKey == Plugin, $"the file is {mod.ModKey}, not {Plugin}");
        Need(mod.ModHeader.Flags.HasFlag(StarfieldModHeader.HeaderFlag.Master), "not flagged as a master");
        Need(masters.SequenceEqual(new[] { SfEsm }), "masters are not exactly [Starfield.esm]");

        // adds, never overrides, except the default objects of the variant: every other record carries our own FormKey
        var foreign = mod.EnumerateMajorRecords().Where(r => r.FormKey.ModKey != Plugin && r is not IDefaultObjectGetter)
            .Select(r => r.FormKey.ToString()).ToList();
        Need(foreign.Count == 0, $"records of another plugin (overrides): {string.Join(", ", foreign)}");
        var armors = mod.Armors.ToList();
        int wantArmors = 3 + (variants.Contains("armor") ? 1 : 0);          // the entry kit's three, plus the armor variant's frame armor
        Need(armors.Count == wantArmors, $"{armors.Count} armor(s) of ours, {wantArmors} expected");
        if (variants.Contains("armor") && armors.Any(x => x.FormKey == Own(FrameArmorId)))
        {
            var tmpl = FrameArmorTemplate(sf, armorEdid);
            var frameKw = One(sf.Keywords, FrameKeywordEdid, "KYWD").FormKey;
            var fa = armors.First(x => x.FormKey == Own(FrameArmorId));
            var akw = fa.Keywords?.Select(k => k.FormKey).ToList() ?? new();
            var ack = fa.Components.OfType<IKeywordFormComponentGetter>().SelectMany(c => c.Keywords ?? Enumerable.Empty<IFormLinkGetter<IKeywordGetter>>()).Select(k => k.FormKey).ToList();
            Console.WriteLine($"  ARMO {fa.EditorID} {fa.FormKey} (copy of {tmpl.EditorID} {tmpl.FormKey}) keywords [{string.Join(", ", akw)}] component [{string.Join(", ", ack)}] armor rating {fa.ArmorRating}");
            Need(fa.FormKey == Own(FrameArmorId) && fa.EditorID == FrameArmorEdid, "not exactly our frame armor");
            Need(akw.Contains(frameKw) && ack.Contains(frameKw), $"the frame armor does not carry {FrameKeywordEdid} in its KWDA list and its keyword form component");
            Need((tmpl.Keywords ?? Enumerable.Empty<IFormLinkGetter<IKeywordGetter>>()).Select(k => k.FormKey).All(akw.Contains), "the frame armor lost a keyword of the armor it copies");
            Need(fa.ArmorRating == tmpl.ArmorRating && fa.Value == tmpl.Value, "the frame armor's rating or value differs from the armor it copies");
        }
        var dobjs = mod.DefaultObjects.ToList();
        var dv = DobjVariants(variants);
        Need(dobjs.Count == dv.Count, $"{dobjs.Count} default object override(s), {dv.Count} default object variant(s) ({string.Join(",", dv)})");
        foreach (var v in dv)
        {
            var vanilla = One(sf.DefaultObjects, Dobj[v], "DFOB");
            var got = dobjs.FirstOrDefault(d => d.FormKey == vanilla.FormKey);
            Console.WriteLine($"  DFOB {Dobj[v]} {vanilla.FormKey} Object {got?.Object.FormKeyNullable} (vanilla: {vanilla.Object.FormKeyNullable})");
            Need(got != null && got.Object.FormKeyNullable == Target(v), $"{Dobj[v]} does not point at {Target(v)}");
        }
        Need(mod.Keywords.Select(k => k.FormKey).SequenceEqual(variants.Contains("keyword") ? new[] { Own(ArmorKeywordId) } : Array.Empty<FormKey>()),
             "keywords of ours are not exactly the armor keyword of the keyword variant");

        Need(mod.Furniture.Count() == 2, "not exactly two FURN (the suit and the entry furniture)");
        var suit = mod.Furniture.FirstOrDefault(f => f.FormKey == Own(SuitId));
        Need(suit?.EditorID == SuitEdid, "no FURN FO4SF_PAProbeSuit");
        if (suit != null)
        {
            var keys = suit.Keywords?.Select(k => k.FormKey).ToList() ?? new();
            var want = (control.Keywords?.Select(k => k.FormKey) ?? Enumerable.Empty<FormKey>()).ToList();
            if (KwFirst) want.Insert(0, kw.FormKey); else want.Add(kw.FormKey);
            if (variants.Contains("furniture")) want.Add(One(sf.Keywords, FrameKeywordEdid, "KYWD").FormKey);
            Console.WriteLine($"  FURN {suit.EditorID} keywords [{string.Join(", ", keys)}] (control {control.EditorID} {control.FormKey}: {control.Keywords?.Count ?? 0} keywords) marker model {suit.MarkerModel}");
            Need(keys.SequenceEqual(want), $"FURN keywords are not the control's plus {kw.EditorID} {kw.FormKey}" + (variants.Contains("furniture") ? $" plus {FrameKeywordEdid}" : ""));
            var ck = suit.Components.OfType<IKeywordFormComponentGetter>().SelectMany(c => c.Keywords ?? Enumerable.Empty<IFormLinkGetter<IKeywordGetter>>()).Select(k => k.FormKey).ToList();
            Console.WriteLine($"  FURN keyword form component [{string.Join(", ", ck)}]");
            Need(ck.Take(want.Count).SequenceEqual(want), "the FURN's keyword form component does not start with its KWDA list, in the same order");
            Need(suit.MarkerModel == control.MarkerModel, "FURN marker model differs from the control's");
            Need((suit.MarkerParameters?.Count ?? 0) == (control.MarkerParameters?.Count ?? 0), "FURN marker parameters differ from the control's");
            Need((suit.MarkerEntryPoints?.Count ?? 0) == (control.MarkerEntryPoints?.Count ?? 0), "FURN entry points differ from the control's");
        }

        var race = mod.Races.SingleOrDefault();
        Need(race?.FormKey == Own(RaceId) && race.EditorID == RaceEdid, "not exactly our RACE");
        if (race != null) Console.WriteLine($"  RACE {race.EditorID} {race.FormKey} (copy of {humanRace.EditorID} {humanRace.FormKey}) name {race.Name?.String} body part data {race.BodyPartData.FormKeyNullable?.ToString() ?? "none"}");

        var bptds = mod.BodyParts.ToList();
        bool wantBptd = variants.Contains(BptdVariant);
        Need(bptds.Count == (wantBptd ? 1 : 0), $"{bptds.Count} body part data record(s) of ours, {(wantBptd ? 1 : 0)} expected");
        if (!wantBptd && race != null)
            Need(race.BodyPartData.FormKeyNullable == humanRace.BodyPartData.FormKeyNullable, $"{RaceEdid}'s body part data is not {HumanRaceEdid}'s own");
        if (wantBptd && bptds.Count == 1)
        {
            var humanBptd = One(sf.BodyParts, HumanBptdEdid, "BPTD");
            var b = bptds[0];
            var allowed = PaConditions.Select(c => Sf(c.Av)).ToHashSet();
            var vparts = humanBptd.Parts.ToList();
            var parts = b.Parts.ToList();
            Console.WriteLine($"  BPTD {b.EditorID} {b.FormKey} (copy of {humanBptd.EditorID} {humanBptd.FormKey}) {parts.Count} parts (vanilla {vparts.Count})");
            Need(b.FormKey == Own(BodyPartDataId) && b.EditorID == BodyPartDataEdid, "not exactly our BPTD");
            Need(race?.BodyPartData.FormKeyNullable == Own(BodyPartDataId), $"{RaceEdid} does not point at {BodyPartDataEdid} {Own(BodyPartDataId)}");
            Need(humanRace.BodyPartData.FormKeyNullable == humanBptd.FormKey, $"{HumanRaceEdid} does not use {HumanBptdEdid}: the copy is not the race's own");
            Need(parts.Count == vparts.Count, "the BPTD's part count differs from the vanilla one");
            var seen = new HashSet<FormKey>();
            for (int i = 0; i < Math.Min(parts.Count, vparts.Count); i++)
            {
                var (p, v) = (parts[i], vparts[i]);
                var got = p.ActorValue.FormKeyNullable;
                var want = PaAvFor(p.Type) ?? v.ActorValue.FormKeyNullable;
                Console.WriteLine($"    part {i} {p.PartNode} type {p.Type} ({(int)p.Type}) actor value {Hex(got)} (vanilla {Hex(v.ActorValue.FormKeyNullable)})");
                Need(p.Type == v.Type && p.PartNode == v.PartNode, $"part {i} is not the vanilla part {v.PartNode} ({v.Type})");
                Need(got == want, $"part {i} {p.PartNode} ({p.Type}) actor value {Hex(got)}, {Hex(want)} expected");
                if (got is { } g && g != v.ActorValue.FormKeyNullable)
                    Need(allowed.Contains(g), $"part {i} {p.PartNode} carries {Hex(g)}: only the six raw Starfield.esm ids 2EF 2F0 2F1 35D 35E 388 are allowed");
                if (got is { } h && allowed.Contains(h)) seen.Add(h);
            }
            var missing = allowed.Where(a => !seen.Contains(a)).ToList();
            Need(missing.Count == 0, $"the BPTD lacks {string.Join(", ", missing.Select(m => Hex(m)))} (all six power armor values are needed)");
            Console.WriteLine($"  BPTD power armor values: {string.Join(", ", PaConditions.Select(c => $"{c.Name} {Hex(Sf(c.Av))} on [{string.Join(", ", parts.Where(p => p.ActorValue.FormKeyNullable == Sf(c.Av)).Select(p => p.PartNode))}]"))}");
        }

        // the entry kit (FAL-361): the furniture is the control's fields and NO keyword, the value, the frame and the pieces
        var entry = mod.Furniture.FirstOrDefault(f => f.FormKey == Own(EntryFurnId));
        Need(entry?.EditorID == EntryFurnEdid, "no FURN FO4SF_PAEntryFurn");
        if (entry != null)
        {
            var ek = entry.Keywords?.Select(k => k.FormKey).ToList() ?? new();
            var ck = control.Keywords?.Select(k => k.FormKey).ToList() ?? new();
            Console.WriteLine($"  FURN {entry.EditorID} keywords [{string.Join(", ", ek)}] (the control's, no {kw.EditorID})");
            Need(ek.SequenceEqual(ck) && !ek.Contains(kw.FormKey), "the entry FURN's keywords are not exactly the control's");
            Need(entry.MarkerModel == control.MarkerModel, "the entry FURN's marker model differs from the control's");
        }
        var av = mod.ActorValueInformation.SingleOrDefault();
        Need(av?.FormKey == Own(InPaId) && av.EditorID == InPaEdid, "not exactly our AVIF");
        if (av != null) Console.WriteLine($"  AVIF {av.EditorID} {av.FormKey} type {av.Type} default {av.DefaultValue} min {av.Min} max {av.Max}");
        var wantArt = new Dictionary<uint, string?> { [FrameId] = FrameArt, [PieceHelmId] = PieceArt, [PieceTorsoId] = PackArt };
        foreach (var (id, edid, _, slot, _) in Armors(null, null, null))
        {
            var ar = armors.FirstOrDefault(x => x.FormKey == Own(id));
            Need(ar?.EditorID == edid, $"no ARMO {edid}");
            if (ar == null) continue;
            var artEdid = wantArt[id];
            var art = artEdid == null ? null : One(sf.Armors, artEdid, "ARMO");
            Console.WriteLine($"  ARMO {ar.EditorID} {ar.FormKey} slot {ar.FirstPersonFlags} armatures {ar.Armatures?.Count ?? 0} (art: {artEdid ?? "none"})");
            Need(art == null ? ar.FirstPersonFlags == slot : ar.FirstPersonFlags == art.FirstPersonFlags, $"ARMO {edid} is not in slot {(art == null ? slot : art.FirstPersonFlags)}");
            Need((ar.Armatures?.Count ?? 0) == (art?.Armatures?.Count ?? 0), $"ARMO {edid} armatures differ from {artEdid ?? "none"}");
            Need(ar.VirtualMachineAdapter == null, $"ARMO {edid} carries a script");
            if (art != null)
            {
                var wantKw = art.Keywords?.Select(k => k.FormKey).ToList() ?? new();
                var gotKw = ar.Keywords?.Select(k => k.FormKey).ToList() ?? new();
                Console.WriteLine($"    keywords {gotKw.Count} (source {wantKw.Count}), value {ar.Value} weight {ar.Weight} health {ar.Health} (source {art.Value} / {art.Weight} / {art.Health})");
                Need(gotKw.SequenceEqual(wantKw), $"ARMO {edid} keywords differ from {artEdid} (the game goes by them for a spacesuit part)");
                Need(ar.Value == art.Value && ar.Weight == art.Weight && ar.Health == art.Health, $"ARMO {edid} value, weight or health differ from {artEdid}");
            }
            Need(ar.Race.FormKey != Own(RaceId), $"ARMO {edid} names the copied race (no race swap: it has no skin)");
            if (art == null) Need(ar.Race.FormKey == humanRace.FormKey, $"ARMO {edid} does not name HumanRace");
        }

        var cell = mod.Cells.Records.SelectMany(b => b.SubBlocks).SelectMany(s => s.Cells).SingleOrDefault();
        Need(cell?.FormKey == Own(CellId) && cell.EditorID == CellEdid, "not exactly our CELL");
        if (cell != null)
        {
            Need(cell.Flags is { } fl && (fl & Cell.Flag.IsInteriorCell) != 0, "CELL is not an interior");
            var persist = cell.Persistent.OfType<IPlacedObjectGetter>().ToList();
            Need(cell.Persistent.Count == 1 && persist.Count == 1 && persist[0].FormKey == Own(ArrivalRefId) && (persist[0].MajorRecordFlagsRaw & 0x400) != 0
                 && persist[0].Base.FormKey == Sf(XMarker) && persist[0].Position == CocPos,
                 "the CELL's persistent group is not exactly the arrival XMarker (the probe's other references are temporary)");
            if (persist.Count == 1) Console.WriteLine($"  REFR {persist[0].FormKey} {persist[0].EditorID} persistent, base {persist[0].Base.FormKey} at ({F(persist[0].Position.X)}, {F(persist[0].Position.Y)}, {F(persist[0].Position.Z)})");
            var objs = cell.Temporary.OfType<IPlacedObjectGetter>().ToDictionary(o => o.FormKey);
            void Ref(uint id, FormKey b, P3Float pos, string what)
            {
                var ok = objs.TryGetValue(Own(id), out var o);
                Need(ok && o!.Base.FormKey == b && o.Position == pos && (o.MajorRecordFlagsRaw & 0x400) == 0, what);
                if (ok) Console.WriteLine($"  REFR {o!.FormKey} {o.EditorID} base {o.Base.FormKey} at ({F(o.Position.X)}, {F(o.Position.Y)}, {F(o.Position.Z)})");
            }
            Ref(SuitRefId, Own(SuitId), SuitPos, "the suit reference (base, position, temporary)");
            Ref(ControlRefId, control.FormKey, ControlPos, "the control reference (base, position, temporary)");
            Ref(CocRefId, Sf(CocMarker), CocPos, "the COC marker");
            Ref(EntryRefId, Own(EntryFurnId), EntryPos, "the entry furniture reference (base, position, temporary)");
            Console.WriteLine($"  CELL {cell.EditorID} {cell.FormKey}: {objs.Count} temporary references");
        }

        Need(mod.Quests.Count() == 3, "not exactly three QUST (the probe's, the by-hand one and the entry one)");
        var entryQ = mod.Quests.FirstOrDefault(q => q.FormKey == Own(EntryQuestId));
        Need(entryQ?.EditorID == EntryQuestEdid, "no QUST FO4SF_PAEntryQuest");
        if (entryQ != null)
        {
            var es = entryQ.VirtualMachineAdapter?.Scripts.ToList() ?? new();
            Console.WriteLine($"  QUST {entryQ.EditorID} flags {entryQ.Data?.Flags} scripts [{string.Join(", ", es.Select(s => $"{s.Name} ({s.Properties.Count} properties)"))}]");
            Need(entryQ.Data?.Flags.HasFlag(Quest.Flag.StartGameEnabled) == true, "the entry QUST is not start game enabled");
            Need(es.Count == 1 && es[0].Name == EntryScript && es[0].Properties.Count == 0, $"the entry QUST script is not {EntryScript} without properties");
        }
        var hand = mod.Quests.FirstOrDefault(q => q.FormKey == Own(HandQuestId));
        Need(hand?.EditorID == HandQuestEdid, "no QUST FO4SF_PAHandQuest");
        if (hand != null)
        {
            var hs = hand.VirtualMachineAdapter?.Scripts.ToList() ?? new();
            Console.WriteLine($"  QUST {hand.EditorID} flags {hand.Data?.Flags} scripts [{string.Join(", ", hs.Select(s => $"{s.Name} ({s.Properties.Count} properties)"))}]");
            Need(hand.Data?.Flags.HasFlag(Quest.Flag.StartGameEnabled) == WithHand, WithHand ? "the by-hand QUST is not start game enabled (--with-hand)" : "the by-hand QUST is start game enabled (only --with-hand does that)");
            Need(WithHand ? hs.Count == 1 && hs[0].Name == HandScript && hs[0].Properties.Count == 0 : hs.Count == 0,
                 WithHand ? $"the by-hand QUST script is not {HandScript} without properties" : "the by-hand QUST carries a script (only --with-hand attaches it)");
        }
        var quest = mod.Quests.FirstOrDefault(q => q.FormKey == Own(QuestId));
        Need(quest?.FormKey == Own(QuestId) && quest.EditorID == QuestEdid, "not exactly our QUST");
        if (quest != null)
        {
            var scripts = quest.VirtualMachineAdapter?.Scripts.ToList() ?? new();
            Console.WriteLine($"  QUST {quest.EditorID} flags {quest.Data?.Flags} stages [{string.Join(",", quest.Stages.Select(s => s.Index))}] scripts [{string.Join(", ", scripts.Select(s => $"{s.Name} ({s.Properties.Count} properties)"))}]");
            Need(quest.Data?.Flags.HasFlag(Quest.Flag.StartGameEnabled) == true, "QUST is not start game enabled");
            Need(quest.Stages.Select(s => s.Index).SequenceEqual(Stages), "QUST stages are not 10, 20, 30");
            Need(scripts.Count == 1 && scripts[0].Name == Script && scripts[0].Properties.Count == 0, $"QUST script is not {Script} without properties");
        }
        var kinds = mod.EnumerateMajorRecords().GroupBy(r => r.GetType().Name.Replace("BinaryOverlay", "")).Select(g => $"{g.Key} {g.Count()}");
        Console.WriteLine($"  records: {string.Join(", ", kinds)}");
        foreach (var x in problems) Console.WriteLine("FAIL  " + x);
        Console.WriteLine(problems.Count == 0 ? "all checks pass" : $"{problems.Count} problem(s)");
        return problems.Count == 0 ? 0 : 1;
    }

    // ---------------------------------------------------------------- fixture

    public static int Fixture(string outDir)
    {
        var mod = new StarfieldMod(SfEsm, Release);
        mod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;
        var kw = new Keyword(Sf(0x0F4A21), Release) { EditorID = KeywordEdid };
        var other = new Keyword(Sf(0x000900), Release) { EditorID = "SynthFurnitureKeyword" };
        mod.Keywords.Add(kw);
        mod.Keywords.Add(other);
        mod.Keywords.Add(new Keyword(Sf(0x15503F), Release) { EditorID = FrameKeywordEdid });
        // the three empty default objects (Starfield.esm: DATA none), under Fallout 4's form ids
        mod.DefaultObjects.Add(new DefaultObject(Sf(0x05C254), Release) { EditorID = "PowerArmorRace_DO" });
        mod.DefaultObjects.Add(new DefaultObject(Sf(0x22BC97), Release) { EditorID = "PowerArmorDefaultFrameFurniture_DO" });
        mod.DefaultObjects.Add(new DefaultObject(Sf(0x140C44), Release) { EditorID = "PowerArmorArmorKeyword_DO" });
        var hbptd = new BodyPartData(Sf(0x003481), Release) { EditorID = HumanBptdEdid };
        foreach (var (node, type, av) in new (string, int, uint)[]
        {
            ("COM", 19, 0), ("C_BackPack", 20, 0x373), ("R_Thigh", 13, 0x38E), ("L_Thigh", 10, 0x38D), ("L_Biceps", 6, 0x38B),
            ("R_Biceps", 8, 0x38C), ("C_Neck", 3, 0), ("R_Foot", 24, 0x38E), ("L_Foot", 23, 0x38D), ("Camera", 21, 0),
            ("C_Spine", 0, 0x38F), ("C_Head", 1, 0x38A), ("Root", 18, 0),
        })
        {
            var part = new BodyPart { PartNode = node, Type = (BodyPart.PartType)type, HealthPercent = new Percent(1.0) };
            if (av != 0) part.ActorValue.SetTo(Sf(av));
            hbptd.Parts.Add(part);
        }
        mod.BodyParts.Add(hbptd);
        var hrace = new Race(Sf(0x013746), Release) { EditorID = HumanRaceEdid };
        hrace.BodyPartData.SetTo(hbptd.FormKey);
        mod.Races.Add(hrace);
        mod.Armors.Add(new Armor(Sf(0x0A0001), Release) { EditorID = "SynthPlainArmor", ArmorRating = 7, Value = 33,
            Keywords = new ExtendedList<IFormLinkGetter<IKeywordGetter>> { new FormLink<IKeywordGetter>(other.FormKey) } });
        mod.DefaultObjects.Add(new DefaultObject(Sf(0x15503E), Release) { EditorID = "PowerArmorDefaultFrameArmor_DO" });
        mod.Furniture.Add(new Furniture(Sf(0x0027D5), Release)
        {
            EditorID = "NPCChairTech03_Free_270", MarkerModel = "Markers\\FurnitureMarkers\\ChairNeutral_Free_Marker.nif",
            Keywords = new ExtendedList<IFormLinkGetter<IKeywordGetter>> { new FormLink<IKeywordGetter>(other.FormKey) },
            // the real chair has a keyword form component of its own; a copy keeps it (FAL-342)
            Components = new ExtendedList<AComponent> { new KeywordFormComponent { Keywords = new ExtendedList<IFormLinkGetter<IKeywordGetter>> { new FormLink<IKeywordGetter>(other.FormKey) } } },
            MarkerParameters = new ExtendedList<FurnitureMarkerParameters> { new FurnitureMarkerParameters { Offset = new P3Float(0, 0.12f, 0) } },
            MarkerEntryPoints = new ExtendedList<FurnitureMarkerEntryPoints> { new FurnitureMarkerEntryPoints() },
        });
        mod.Furniture.Add(new Furniture(Sf(0x0027D6), Release) { EditorID = "SynthAlreadyPowerArmor",
            Keywords = new ExtendedList<IFormLinkGetter<IKeywordGetter>> { new FormLink<IKeywordGetter>(kw.FormKey) } });
        ExtendedList<IFormLinkGetter<IKeywordGetter>> Kws() => new() { new FormLink<IKeywordGetter>(other.FormKey), new FormLink<IKeywordGetter>(kw.FormKey) };
        ExtendedList<ArmorAddonModel> Addons(params uint[] ids) => new(ids.Select(i => new ArmorAddonModel { ArmorAddon = new FormLinkNullable<IArmorAddonGetter>(Sf(i)) }));
        mod.Armors.Add(new Armor(Sf(0x0030A1), Release) { EditorID = "SynthArmorArt", Name = "Synthetic art armor", Keywords = Kws(), Value = 7, Weight = 7.5f, Health = 100, FirstPersonFlags = FirstPersonFlag.BODY, Armatures = Addons(0x0030A2, 0x0030A3) });
        mod.Armors.Add(new Armor(Sf(0x0030A4), Release) { EditorID = "Spacesuit_Mark1_Body", Name = "Synthetic suit body", Keywords = Kws(), Value = 7, Weight = 7.5f, Health = 100, FirstPersonFlags = FirstPersonFlag.BODY, Armatures = Addons(0x0030A5) });
        mod.Armors.Add(new Armor(Sf(0x0030A8), Release) { EditorID = "Spacesuit_Mark1_Backpack", Name = "Synthetic suit pack", Keywords = Kws(), Value = 7, Weight = 7.5f, Health = 100, FirstPersonFlags = FirstPersonFlag.Backpack, Armatures = Addons(0x0030A9) });
        mod.Armors.Add(new Armor(Sf(0x0030A6), Release) { EditorID = "Spacesuit_Mark1_Helmet", Name = "Synthetic suit helmet", Keywords = Kws(), Value = 7, Weight = 7.5f, Health = 100, FirstPersonFlags = FirstPersonFlag.Hat, Armatures = Addons(0x0030A7) });
        Directory.CreateDirectory(outDir);
        mod.BeginWrite.ToPath(Path.Combine(outDir, "Starfield.esm")).WithNoLoadOrder().Write();
        Console.WriteLine($"wrote {Path.Combine(outDir, "Starfield.esm")}");
        return 0;
    }
}

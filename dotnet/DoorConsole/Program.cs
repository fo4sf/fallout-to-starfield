// DoorConsole: clean one-record override plugin builder, checker, fixture generator and self-test
// for attaching a converted animated model and genericstategraph01 AnimationGraphComponent to a single
// ACTI record from FO4Port.esm.
//
// Produces FO4SFDoorConsole.esm (masters: Starfield.esm, FO4Port.esm; Master header flag set):
//   - Exactly ONE major record: an override of the named FO4Port.esm ACTI with updated Model.File and
//     one AnimationGraphComponent (ANAM, BNAM, CNAM).
//   - ZERO added records (no quests, no cells, no scripts, no spawned references).
//
// Usage:
//   DoorConsole info     <FO4Port.esm> <Starfield.esm> --edid <EditorID>
//   DoorConsole build    <FO4Port.esm> <Starfield.esm> <out dir> --edid <EditorID> --model <M> --rig <R> --anims <A> --graph <G>
//   DoorConsole check    <plugin.esm> <FO4Port.esm> <Starfield.esm> --edid <EditorID> --model <M> --rig <R> --anims <A> --graph <G>
//   DoorConsole fixture  <out dir>
//   DoorConsole selftest <scratch dir>

using Mutagen.Bethesda.Plugins;
using Mutagen.Bethesda.Plugins.Binary.Parameters;
using Mutagen.Bethesda.Plugins.Records;
using Mutagen.Bethesda.Starfield;
using Noggog;

try
{
    var rest = args.ToList();
    string? Opt(string name)
    {
        int i = rest.IndexOf(name);
        if (i < 0) return null;
        if (i + 1 >= rest.Count) throw new DoorConsoleBuilder.Refusal(name + " requires a value");
        var v = rest[i + 1];
        rest.RemoveRange(i, 2);
        return v;
    }

    var edid = Opt("--edid");
    var model = Opt("--model");
    var rig = Opt("--rig");
    var anims = Opt("--anims");
    var graph = Opt("--graph");

    if (rest.Count == 3 && rest[0] == "info" && !string.IsNullOrWhiteSpace(edid))
        return DoorConsoleBuilder.Info(rest[1], rest[2], edid);
    if (rest.Count == 4 && rest[0] == "build" && !string.IsNullOrWhiteSpace(edid) &&
        !string.IsNullOrWhiteSpace(model) && !string.IsNullOrWhiteSpace(rig) &&
        !string.IsNullOrWhiteSpace(anims) && !string.IsNullOrWhiteSpace(graph))
        return DoorConsoleBuilder.Build(rest[1], rest[2], rest[3], edid, model, rig, anims, graph);
    if (rest.Count == 4 && rest[0] == "check" && !string.IsNullOrWhiteSpace(edid) &&
        !string.IsNullOrWhiteSpace(model) && !string.IsNullOrWhiteSpace(rig) &&
        !string.IsNullOrWhiteSpace(anims) && !string.IsNullOrWhiteSpace(graph))
        return DoorConsoleBuilder.Check(rest[1], rest[2], rest[3], edid, model, rig, anims, graph);
    if (rest.Count == 2 && rest[0] == "fixture")
        return DoorConsoleBuilder.Fixture(rest[1]);
    if (rest.Count == 2 && rest[0] == "selftest")
        return DoorConsoleBuilder.SelfTest(rest[1]);
}
catch (DoorConsoleBuilder.Refusal r)
{
    Console.Error.WriteLine("refused: " + r.Message);
    return 1;
}

Console.Error.WriteLine(
    "usage: DoorConsole info <FO4Port.esm> <Starfield.esm> --edid <E> | " +
    "build <FO4Port.esm> <Starfield.esm> <out dir> --edid <E> --model <M> --rig <R> --anims <A> --graph <G> | " +
    "check <plugin> <FO4Port.esm> <Starfield.esm> --edid <E> --model <M> --rig <R> --anims <A> --graph <G> | " +
    "fixture <out dir> | selftest <scratch dir>");
return 2;

static class DoorConsoleBuilder
{
    public class Refusal(string m) : Exception(m);

    const StarfieldRelease Release = StarfieldRelease.Starfield;
    public const string GraphWord = "genericstategraph01";
    public const string SyntheticEdid = "SyntheticDoorConsole";
    static readonly ModKey SfEsm = ModKey.FromFileName("Starfield.esm");
    static readonly ModKey PortEsm = ModKey.FromFileName("FO4Port.esm");
    public static readonly ModKey Plugin = ModKey.FromFileName("FO4SFDoorConsole.esm");

    static void NeedGraph(string anam)
    {
        if (!anam.Contains(GraphWord, StringComparison.OrdinalIgnoreCase))
            throw new Refusal($"graph {anam} does not reference {GraphWord}");
    }

    static Cache<IModMasterStyledGetter, ModKey> Styles()
    {
        var styles = new Cache<IModMasterStyledGetter, ModKey>(x => x.ModKey);
        styles.Set(new KeyedMasterStyle(SfEsm, MasterStyle.Full));
        styles.Set(new KeyedMasterStyle(PortEsm, MasterStyle.Full));
        return styles;
    }

    static IStarfieldModDisposableGetter Open(string path) =>
        StarfieldMod.CreateFromBinaryOverlay(path, Release, new BinaryReadParameters { MasterFlagsLookup = Styles() });

    static IActivatorGetter FindBase(IStarfieldModGetter port, string edid)
    {
        var hits = port.Activators
            .Where(a => string.Equals(a.EditorID, edid, StringComparison.OrdinalIgnoreCase))
            .ToList();
        if (hits.Count != 1)
            throw new Refusal($"{hits.Count} ACTI named {edid} in {port.ModKey} (expected 1)");
        return hits[0];
    }

    static string Show(IActivatorGetter a)
    {
        var g = a.Components.OfType<IAnimationGraphComponentGetter>().FirstOrDefault();
        return $"ACTI {a.FormKey} {a.EditorID} name '{a.Name?.String}' model {a.Model?.File} graph " +
               (g == null ? "none" : $"ANAM {g.ANAM} BNAM {g.BNAM} CNAM {g.CNAM}");
    }

    static void Write(StarfieldMod mod, string outDir, params ModKey[] masters)
    {
        Directory.CreateDirectory(outDir);
        var path = Path.Combine(outDir, mod.ModKey.FileName);
        var tmpDir = Path.Combine(outDir, ".tmp-" + Guid.NewGuid().ToString("N"));
        try
        {
            Directory.CreateDirectory(tmpDir);
            var tmp = Path.Combine(tmpDir, mod.ModKey.FileName);
            foreach (var m in masters)
            {
                if (!mod.ModHeader.MasterReferences.Any(r => r.Master == m))
                    mod.ModHeader.MasterReferences.Add(new MasterReference { Master = m });
            }
            mod.BeginWrite.ToPath(tmp)
                .WithLoadOrder(masters)
                .WithKnownMasters(masters.Select(m => new KeyedMasterStyle(m, MasterStyle.Full)).ToArray())
                .WithMastersListContent(MastersListContentOption.NoCheck)
                .Write();
            File.Move(tmp, path, overwrite: true);
        }
        finally
        {
            if (Directory.Exists(tmpDir)) Directory.Delete(tmpDir, true);
        }
    }

    public static int Info(string portPath, string sfPath, string edid)
    {
        _ = sfPath;
        using var port = Open(portPath);
        var a = FindBase(port, edid);
        Console.WriteLine(Show(a));
        Console.WriteLine($"BASE_ID 0x{a.FormKey.ID:X6}");
        Console.WriteLine($"MODEL {a.Model?.File}");
        return 0;
    }

    public static int Build(string portPath, string sfPath, string outDir, string edid,
                            string model, string rig, string anims, string graph)
    {
        _ = sfPath;
        NeedGraph(graph);
        using var port = Open(portPath);
        var baseRec = FindBase(port, edid);

        var mod = new StarfieldMod(Plugin, Release);
        mod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;
        mod.ModHeader.Author = "fo4-to-starfield";

        var ov = baseRec.DeepCopy();
        ov.Model ??= new Model();
        ov.Model.File = model;
        foreach (var old in ov.Components.OfType<AnimationGraphComponent>().ToList())
            ov.Components.Remove(old);
        ov.Components.Add(new AnimationGraphComponent { ANAM = graph, BNAM = rig, CNAM = anims });
        mod.Activators.Add(ov);
        mod.ModHeader.Stats.NextFormID = 0x800;

        Write(mod, outDir, SfEsm, PortEsm);
        var path = Path.Combine(outDir, Plugin.FileName);
        Console.WriteLine($"wrote {path} ({new FileInfo(path).Length:N0} bytes): 1-record override of {Show(baseRec)}");
        Console.WriteLine($"now model {model}, graph ANAM {graph} BNAM {rig} CNAM {anims}");
        Console.WriteLine($"BASE_ID 0x{baseRec.FormKey.ID:X6}");
        return 0;
    }

    public static int Check(string pluginPath, string portPath, string sfPath, string edid,
                            string model, string rig, string anims, string graph)
    {
        _ = sfPath;
        NeedGraph(graph);
        using var port = Open(portPath);
        var baseRec = FindBase(port, edid);
        using var mod = Open(pluginPath);

        var problems = new List<string>();
        void Need(bool ok, string what) { if (!ok) problems.Add(what); }

        var masters = mod.ModHeader.MasterReferences.Select(m => m.Master).ToList();
        Console.WriteLine($"{Path.GetFileName(pluginPath)}: header {mod.ModHeader.Flags}, masters [{string.Join(", ", masters)}], next 0x{mod.ModHeader.Stats.NextFormID:X}");
        Need(mod.ModKey == Plugin, $"file ModKey is {mod.ModKey}, expected {Plugin}");
        Need(mod.ModHeader.Flags.HasFlag(StarfieldModHeader.HeaderFlag.Master), "missing Master header flag");
        Need(masters.SequenceEqual(new[] { SfEsm, PortEsm }), "masters are not exactly [Starfield.esm, FO4Port.esm]");

        var all = mod.EnumerateMajorRecords().ToList();
        Need(all.Count == 1, $"expected exactly 1 major record (override only), found {all.Count}");

        var own = all.Where(r => r.FormKey.ModKey == Plugin).ToList();
        Need(own.Count == 0, $"expected 0 added records, found {own.Count}");
        Need(!mod.Quests.Any(), "override plugin must not contain any QUST records");
        Need(!mod.Cells.Any(), "override plugin must not contain any CELL records");

        var ovr = mod.Activators.FirstOrDefault();
        Need(mod.Activators.Count() == 1 && ovr != null && ovr.FormKey == baseRec.FormKey,
             $"ACTI is not a single override of {baseRec.FormKey}");

        if (ovr != null)
        {
            Console.WriteLine("  override: " + Show(ovr));
            Need(ovr.EditorID == baseRec.EditorID, "override EditorID changed");
            Need(ovr.Name?.String == baseRec.Name?.String, "override Name changed");
            var wantModel = new Model { File = model }.File.ToString();
            Need(ovr.Model?.File?.ToString() == wantModel, $"model is {ovr.Model?.File}, expected {wantModel}");
            var g = ovr.Components.OfType<IAnimationGraphComponentGetter>().ToList();
            Need(g.Count == 1 && g[0].ANAM == graph && g[0].BNAM == rig && g[0].CNAM == anims,
                 "AnimationGraphComponent does not match (ANAM, BNAM, CNAM) exactly once");
            int wantComps = baseRec.Components.Count
                          - baseRec.Components.OfType<IAnimationGraphComponentGetter>().Count()
                          + 1;
            Need(ovr.Components.Count == wantComps,
                 $"component count {ovr.Components.Count} != expected {wantComps}");
        }

        foreach (var x in problems) Console.WriteLine("FAIL  " + x);
        Console.WriteLine(problems.Count == 0 ? "all checks pass" : $"{problems.Count} problem(s)");
        return problems.Count == 0 ? 0 : 1;
    }

    public static int Fixture(string outDir)
    {
        Directory.CreateDirectory(outDir);
        var sf = new StarfieldMod(SfEsm, Release);
        sf.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;
        sf.BeginWrite.ToPath(Path.Combine(outDir, "Starfield.esm")).WithNoLoadOrder().Write();

        var port = new StarfieldMod(PortEsm, Release);
        port.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;
        var acti = new Mutagen.Bethesda.Starfield.Activator(new FormKey(PortEsm, 0x001234), Release)
        {
            EditorID = SyntheticEdid,
            Name = "Synthetic Door Controls",
            Model = new Model { File = @"synthetic\props\console01.nif" },
        };
        port.Activators.Add(acti);
        port.ModHeader.MasterReferences.Add(new MasterReference { Master = SfEsm });
        port.BeginWrite.ToPath(Path.Combine(outDir, "FO4Port.esm"))
            .WithLoadOrder(SfEsm)
            .WithKnownMasters(new KeyedMasterStyle(SfEsm, MasterStyle.Full))
            .WithMastersListContent(MastersListContentOption.NoCheck)
            .Write();
        Console.WriteLine($"wrote {Path.Combine(outDir, "Starfield.esm")} and {Path.Combine(outDir, "FO4Port.esm")}");
        return 0;
    }

    public static int SelfTest(string scratchDir)
    {
        var fixDir = Path.Combine(scratchDir, "fixture");
        var outDir = Path.Combine(scratchDir, "out");
        if (Fixture(fixDir) != 0) throw new Refusal("selftest fixture failed");

        var sfPath = Path.Combine(fixDir, "Starfield.esm");
        var portPath = Path.Combine(fixDir, "FO4Port.esm");
        const string model = @"synthetic\props\console01_anim.nif";
        const string rig = @"synthetic\props\console01_anim\characterassets\skeleton.rig";
        const string anims = @"synthetic\props\console01_anim\animations";
        const string graph = @"animtextdata\tables\graphs\genericstategraph01.agx";

        if (Info(portPath, sfPath, SyntheticEdid) != 0) throw new Refusal("selftest info failed");
        if (Build(portPath, sfPath, outDir, SyntheticEdid, model, rig, anims, graph) != 0)
            throw new Refusal("selftest build failed");
        var pluginPath = Path.Combine(outDir, Plugin.FileName);
        if (Check(pluginPath, portPath, sfPath, SyntheticEdid, model, rig, anims, graph) != 0)
            throw new Refusal("selftest check failed");

        // Negative control 1: non-genericstategraph01 graph refused by Build
        bool refusedBadGraph = false;
        try { Build(portPath, sfPath, Path.Combine(scratchDir, "bad-graph"), SyntheticEdid, model, rig, anims, @"animtextdata\tables\graphs\othergraph.agx"); }
        catch (Refusal) { refusedBadGraph = true; }
        if (!refusedBadGraph) throw new Refusal("selftest failed: bad graph was not refused");

        // Negative control 2: extra added record MUST FAIL check
        var badExtra = Path.Combine(scratchDir, "bad-extra");
        {
            var mut = StarfieldMod.CreateFromBinary(pluginPath, Release, new BinaryReadParameters { MasterFlagsLookup = Styles() });
            mut.Activators.Add(new Mutagen.Bethesda.Starfield.Activator(new FormKey(Plugin, 0x800), Release) { EditorID = "UnexpectedAddedActi" });
            Write(mut, badExtra, SfEsm, PortEsm);
            if (Check(Path.Combine(badExtra, Plugin.FileName), portPath, sfPath, SyntheticEdid, model, rig, anims, graph) == 0)
                throw new Refusal("selftest failed: plugin with extra added record was not rejected");
        }

        // Negative control 3: dropped AnimationGraphComponent MUST FAIL check
        var badNoGraph = Path.Combine(scratchDir, "bad-nograph");
        {
            var mut = StarfieldMod.CreateFromBinary(pluginPath, Release, new BinaryReadParameters { MasterFlagsLookup = Styles() });
            var ov = mut.Activators.First();
            foreach (var g in ov.Components.OfType<AnimationGraphComponent>().ToList())
                ov.Components.Remove(g);
            Write(mut, badNoGraph, SfEsm, PortEsm);
            if (Check(Path.Combine(badNoGraph, Plugin.FileName), portPath, sfPath, SyntheticEdid, model, rig, anims, graph) == 0)
                throw new Refusal("selftest failed: plugin without AnimationGraphComponent was not rejected");
        }

        Console.WriteLine("selftest pass: 1-record override built/checked and 3 negative controls rejected");
        return 0;
    }
}

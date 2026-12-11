// ExitFloorBuilder: builds and checks FO4SFExitFloor.esm, an add-only plugin mastered solely on Starfield.esm
// carrying the persistent hilltop invisible collision box (STAT 0x000021 CollisionMarker with Fallout 4's Vault 111
// elevator collision platform extents converted / 70) inside an owned interior holding cell, plus the constant global
// FO4SF_ExitFix1OnlyMode (0 = full Fixes 1-5 bundle, 1 = Fix-1-only single-system port test, D-RULE-04 / D-RULE-12).
// Carries ZERO WRLD records and ZERO exterior CELL overrides (prevents T1 startup/arrival crash).
using System.Globalization;
using Mutagen.Bethesda;
using Mutagen.Bethesda.Plugins;
using Mutagen.Bethesda.Plugins.Binary.Parameters;
using Mutagen.Bethesda.Plugins.Cache;
using Mutagen.Bethesda.Plugins.Records;
using Noggog;
using SF = Mutagen.Bethesda.Starfield;

static class ExitFloorBuilder
{
    public const string DefaultPlugin = "FO4SFExitFloor.esm";
    public const string HoldingCellEdid = "FO4SF_ExitFloorHoldingCell";
    public const string BoxRefEdid = "FO4SF_ExitFloorBoxRef";
    public const string Fix1OnlyGlobEdid = "FO4SF_ExitFix1OnlyMode";

    public const uint HoldingCellId = 0x000800;
    public const uint BoxRefId = 0x000801;
    public const uint Fix1OnlyGlobId = 0x000802;
    public const uint SfCollisionMarkerStaticId = 0x000021;
    public const string SfCollisionMarkerEdid = "CollisionMarker";

    // Fallout4.esm REFR 0x0004BAEE (V111ElevatorCollisionPlatform) XPRM half-extents / 70:
    //   317.3125 / 70 = 4.5330358 m, 346.6328125 / 70 = 4.9518971 m, 13.209 / 70 = 0.1887000 m.
    // Starfield reads the stored XPRM floats as HALF extents (probe-floor3), whereas Mutagen 0.55.0-alpha.67
    // treats PlacedPrimitive.Bounds as FULL extents (2 * XPRM) and divides Bounds by 2 on write.
    public const float BoxHalfExtentX = 4.5330358f;
    public const float BoxHalfExtentY = 4.9518971f;
    public const float BoxHalfExtentZ = 0.1887000f;
    public const float BoxMutagenBoundsX = BoxHalfExtentX * 2f;
    public const float BoxMutagenBoundsY = BoxHalfExtentY * 2f;
    public const float BoxMutagenBoundsZ = BoxHalfExtentZ * 2f;
    public const float BoxRotZRad = 0.5454028f; // 31.249283 deg (Fallout4.esm 0x0004BAEE DATA rot Z)

    static readonly ModKey SfEsm = ModKey.FromFileName("Starfield.esm");

    public static bool ParseFix1Only(string[] args)
    {
        var raw = NewGame.ArgOrNull(args, "--fix1-only");
        if (raw is null) return false;
        if (raw == "0" || raw.Equals("false", StringComparison.OrdinalIgnoreCase)) return false;
        if (raw == "1" || raw.Equals("true", StringComparison.OrdinalIgnoreCase)) return true;
        throw new NewGame.Refusal($"--fix1-only expects 0 or 1 (got '{raw}')");
    }

    public static bool? ParseOptionalFix1Only(string[] args) =>
        args.Contains("--fix1-only") ? ParseFix1Only(args) : null;

    public static SF.PlacedObject CreateFloorBoxRef(ModKey modKey, uint formId, string edid, ModKey sfKey)
    {
        var box = new SF.PlacedObject(new FormKey(modKey, formId), SF.StarfieldRelease.Starfield)
        {
            EditorID = edid,
            Base = new FormLinkNullable<SF.IPlaceableObjectGetter>(new FormKey(sfKey, SfCollisionMarkerStaticId)),
            Position = new P3Float(0f, 0f, -20f),
            Rotation = new P3Float(0f, 0f, BoxRotZRad),
            Primitive = new SF.PlacedPrimitive
            {
                Bounds = new P3Float(BoxMutagenBoundsX, BoxMutagenBoundsY, BoxMutagenBoundsZ),
                Color = System.Drawing.Color.FromArgb(255, 255, 255, 0),
                Unknown = 0.3f,
                Type = SF.PlacedPrimitive.TypeEnum.Box,
            },
        };
        box.MajorRecordFlagsRaw |= 0x400 | 0x800; // Persistent | InitiallyDisabled
        return box;
    }

    static void RefuseForbiddenOutDir(string outDir)
    {
        var full = Path.GetFullPath(outDir);
        for (var cur = new DirectoryInfo(full); cur != null; cur = cur.Parent)
        {
            if (Directory.Exists(Path.Combine(cur.FullName, ".git")) || File.Exists(Path.Combine(cur.FullName, ".git")))
                throw new NewGame.Refusal($"output folder inside Git worktree is forbidden: {full}");
            if (File.Exists(Path.Combine(cur.FullName, "Starfield.exe")))
                throw new NewGame.Refusal($"output folder inside game install is forbidden: {full}");
        }
    }

    static void WriteSingleMasterPlugin(SF.StarfieldMod mod, string path)
    {
        var masters = new Cache<IModMasterStyledGetter, ModKey>(x => x.ModKey);
        masters.Set(new KeyedMasterStyle(SfEsm, MasterStyle.Full));
        ((IModGetter)mod).WriteToBinary(path, new BinaryWriteParameters
        {
            ModKey = ModKeyOption.NoCheck,
            MastersListOrdering = new MastersListOrderingByLoadOrder(new[] { SfEsm }),
            MasterFlagsLookup = masters,
        });
    }

    public static int Write(string sfPath, string outDir, string pluginName = DefaultPlugin, bool fix1Only = false)
    {
        RefuseForbiddenOutDir(outDir);
        using var sf = SF.StarfieldMod.CreateFromBinaryOverlay(sfPath, SF.StarfieldRelease.Starfield);
        var colMarker = sf.Statics.FirstOrDefault(s => s.FormKey == new FormKey(SfEsm, SfCollisionMarkerStaticId));
        if (colMarker is not null && !string.Equals(colMarker.EditorID, SfCollisionMarkerEdid, StringComparison.Ordinal))
            throw new NewGame.Refusal($"Starfield.esm 0x{SfCollisionMarkerStaticId:X6} is '{colMarker.EditorID}', not {SfCollisionMarkerEdid}");

        var modKey = ModKey.FromFileName(pluginName);
        var mod = new SF.StarfieldMod(modKey, SF.StarfieldRelease.Starfield);
        mod.ModHeader.Flags |= SF.StarfieldModHeader.HeaderFlag.Master;
        mod.ModHeader.Author = "fo4-to-starfield ExitFloor";

        var holdingCell = new SF.Cell(new FormKey(modKey, HoldingCellId), SF.StarfieldRelease.Starfield)
        {
            EditorID = HoldingCellEdid,
            Name = "Exit Floor Holding",
            Flags = SF.Cell.Flag.IsInteriorCell,
            Lighting = new SF.CellLighting
            {
                AmbientColor = System.Drawing.Color.FromArgb(255, 16, 16, 16),
                DirectionalColor = System.Drawing.Color.FromArgb(255, 16, 16, 16),
                FogNearColor = System.Drawing.Color.FromArgb(255, 12, 12, 12),
                DirectionalFade = 1f,
                FogClipDistance = 200f,
                FogPower = 1f,
            },
        };
        var boxRef = CreateFloorBoxRef(modKey, BoxRefId, BoxRefEdid, SfEsm);
        holdingCell.Persistent.Add(boxRef);

        var cBlock = new SF.CellBlock { BlockNumber = 0, GroupType = SF.GroupTypeEnum.InteriorCellBlock };
        var cSub = new SF.CellSubBlock { BlockNumber = 0, GroupType = SF.GroupTypeEnum.InteriorCellSubBlock };
        cSub.Cells.Add(holdingCell);
        cBlock.SubBlocks.Add(cSub);
        mod.Cells.Records.Add(cBlock);

        var modeGlob = new SF.Global(new FormKey(modKey, Fix1OnlyGlobId), SF.StarfieldRelease.Starfield)
        {
            EditorID = Fix1OnlyGlobEdid,
            Data = fix1Only ? 1f : 0f,
            MajorFlags = SF.Global.MajorFlag.Constant,
        };
        mod.Globals.Add(modeGlob);
        mod.ModHeader.Stats.NextFormID = Fix1OnlyGlobId + 1;

        Directory.CreateDirectory(outDir);
        var outPath = Path.Combine(outDir, pluginName);
        WriteSingleMasterPlugin(mod, outPath);
        Console.WriteLine($"wrote {outPath} ({new FileInfo(outPath).Length:N0} bytes): CELL {HoldingCellEdid} (0x{HoldingCellId:X}), " +
                          $"REFR {BoxRefEdid} (0x{BoxRefId:X}, half-extents {BoxHalfExtentX:F4}x{BoxHalfExtentY:F4}x{BoxHalfExtentZ:F4} m), " +
                          $"GLOB {Fix1OnlyGlobEdid} (0x{Fix1OnlyGlobId:X}) = {(fix1Only ? 1 : 0)}, WRLD=0");
        return 0;
    }

    public static bool TryReadRawXprm(byte[] esmBytes, uint expectedFormId, out (float Hx, float Hy, float Hz, int PrimType) xprm, out bool hasWrldGroup)
    {
        (float Hx, float Hy, float Hz, int PrimType) foundXprm = default;
        bool seenWrldGroup = false;
        bool found = false;

        void Walk(int start, int end)
        {
            int pos = start;
            while (pos + 24 <= end)
            {
                string sig = System.Text.Encoding.ASCII.GetString(esmBytes, pos, 4);
                uint size = BitConverter.ToUInt32(esmBytes, pos + 4);
                if (sig == "GRUP")
                {
                    if (size < 24 || pos + (int)size > end) return;
                    string labelSig = System.Text.Encoding.ASCII.GetString(esmBytes, pos + 8, 4);
                    int gtype = BitConverter.ToInt32(esmBytes, pos + 12);
                    if (gtype == 0 && labelSig == "WRLD")
                        seenWrldGroup = true;
                    Walk(pos + 24, pos + (int)size);
                    pos += (int)size;
                    continue;
                }
                if (pos + 24 + (int)size > end) return;
                uint flags = BitConverter.ToUInt32(esmBytes, pos + 8);
                uint fid = BitConverter.ToUInt32(esmBytes, pos + 12);
                if (sig == "REFR" && (fid & 0x00FFFFFFu) == (expectedFormId & 0x00FFFFFFu) && (flags & 0x00040000u) == 0)
                {
                    int sp = pos + 24;
                    int send = pos + 24 + (int)size;
                    uint xxxxLen = 0;
                    while (sp + 6 <= send)
                    {
                        string ssig = System.Text.Encoding.ASCII.GetString(esmBytes, sp, 4);
                        uint slen = BitConverter.ToUInt16(esmBytes, sp + 4);
                        sp += 6;
                        if (ssig == "XXXX" && slen == 4 && sp + 4 <= send)
                        {
                            xxxxLen = BitConverter.ToUInt32(esmBytes, sp);
                            sp += 4;
                            continue;
                        }
                        if (xxxxLen > 0) { slen = xxxxLen; xxxxLen = 0; }
                        if (sp + (int)slen > send) break;
                        if (ssig == "XPRM" && slen == 32)
                        {
                            float hx = BitConverter.ToSingle(esmBytes, sp);
                            float hy = BitConverter.ToSingle(esmBytes, sp + 4);
                            float hz = BitConverter.ToSingle(esmBytes, sp + 8);
                            int ptype = BitConverter.ToInt32(esmBytes, sp + 28);
                            foundXprm = (hx, hy, hz, ptype);
                            found = true;
                        }
                        sp += (int)slen;
                    }
                }
                pos += 24 + (int)size;
            }
        }

        Walk(0, esmBytes.Length);
        xprm = foundXprm;
        hasWrldGroup = seenWrldGroup;
        return found;
    }

    public static int Check(string pluginPath, string sfPath, string? expectedPluginName = null, bool? expectedFix1Only = null)
    {
        var problems = new List<string>();
        void Need(bool ok, string what) { if (!ok) problems.Add(what); }

        using var sf = SF.StarfieldMod.CreateFromBinaryOverlay(sfPath, SF.StarfieldRelease.Starfield);
        var colMarker = sf.Statics.FirstOrDefault(s => s.FormKey == new FormKey(SfEsm, SfCollisionMarkerStaticId));
        if (colMarker is not null)
            Need(colMarker.EditorID == SfCollisionMarkerEdid, $"Starfield.esm 0x{SfCollisionMarkerStaticId:X6} is not {SfCollisionMarkerEdid}");

        using var plug = SF.StarfieldMod.CreateFromBinaryOverlay(pluginPath, SF.StarfieldRelease.Starfield, NewGame.Full(SfEsm));
        var key = plug.ModKey;
        if (expectedPluginName is not null)
            Need(string.Equals(key.FileName.String, expectedPluginName, StringComparison.OrdinalIgnoreCase), $"plugin ModKey {key.FileName} != {expectedPluginName}");

        var masters = plug.ModHeader.MasterReferences.Select(m => m.Master.FileName.String).ToList();
        Need(plug.ModHeader.Flags.HasFlag(SF.StarfieldModHeader.HeaderFlag.Master), "not flagged as a master");
        Need(masters.SequenceEqual(new[] { "Starfield.esm" }), $"masters [{string.Join(", ", masters)}] are not [Starfield.esm]");
        Need(plug.Worldspaces.Count == 0, $"plug.Worldspaces.Count={plug.Worldspaces.Count}, expected 0 (T1 exterior WRLD/CELL crash guard)");

        var allMajor = plug.EnumerateMajorRecords().ToList();
        var overrides = allMajor.Where(r => r.FormKey.ModKey != key).ToList();
        Need(overrides.Count == 0, $"plugin carries {overrides.Count} override record(s), expected 0 add-only records");
        Need(allMajor.Count == 3, $"plugin carries {allMajor.Count} major record(s), expected 3 (1 interior CELL, 1 persistent REFR, 1 constant GLOB)");

        var allCells = plug.Cells.Records.SelectMany(b => b.SubBlocks).SelectMany(sb => sb.Cells).ToList();
        var cell = allCells.FirstOrDefault(c => c.FormKey == new FormKey(key, HoldingCellId));
        Need(allCells.Count == 1 && cell is { EditorID: HoldingCellEdid } &&
             (cell.Flags & SF.Cell.Flag.IsInteriorCell) != 0 &&
             cell.Temporary.Count == 0 && cell.Persistent.Count == 1,
             $"CELL 0x{HoldingCellId:X} is not sole interior cell {HoldingCellEdid} with 1 persistent ref and 0 temporary refs");

        var box = cell?.Persistent.OfType<SF.IPlacedObjectGetter>().FirstOrDefault(r => r.FormKey == new FormKey(key, BoxRefId));
        Need(box is { EditorID: BoxRefEdid } &&
             (box.MajorRecordFlagsRaw & 0x400) != 0 &&
             (box.MajorRecordFlagsRaw & 0x800) != 0 &&
             box.Base.FormKey == new FormKey(SfEsm, SfCollisionMarkerStaticId) &&
             MathF.Abs(box.Rotation.Z - BoxRotZRad) <= 1e-4f &&
             box.EnableParent is null && box.Layer.IsNull,
             $"REFR 0x{BoxRefId:X} is not persistent initially-disabled {BoxRefEdid} -> Starfield.esm:0x{SfCollisionMarkerStaticId:X6}");

        var prim = box?.Primitive;
        Need(prim is not null &&
             prim.Type == SF.PlacedPrimitive.TypeEnum.Box &&
             MathF.Abs(prim.Bounds.X - BoxMutagenBoundsX) <= 2e-3f &&
             MathF.Abs(prim.Bounds.Y - BoxMutagenBoundsY) <= 2e-3f &&
             MathF.Abs(prim.Bounds.Z - BoxMutagenBoundsZ) <= 2e-3f,
             $"REFR 0x{BoxRefId:X} PlacedPrimitive bounds are not ({BoxMutagenBoundsX:F4}, {BoxMutagenBoundsY:F4}, {BoxMutagenBoundsZ:F4}) Box");

        var rawBytes = File.ReadAllBytes(pluginPath);
        bool hasRawXprm = TryReadRawXprm(rawBytes, BoxRefId, out var rawXprm, out bool hasWrldGroup);
        Need(!hasWrldGroup, "raw ESM binary contains a WRLD top group (T1 crash guard)");
        Need(hasRawXprm &&
             rawXprm.PrimType == 1 &&
             MathF.Abs(rawXprm.Hx - BoxHalfExtentX) <= 1e-3f &&
             MathF.Abs(rawXprm.Hy - BoxHalfExtentY) <= 1e-3f &&
             MathF.Abs(rawXprm.Hz - BoxHalfExtentZ) <= 1e-3f,
             $"raw XPRM half-extents are ({rawXprm.Hx:F4}, {rawXprm.Hy:F4}, {rawXprm.Hz:F4}) type={rawXprm.PrimType}, expected ({BoxHalfExtentX:F4}, {BoxHalfExtentY:F4}, {BoxHalfExtentZ:F4}) type=1");

        var glob = plug.Globals.FirstOrDefault(g => g.FormKey == new FormKey(key, Fix1OnlyGlobId));
        Need(plug.Globals.Count == 1 && glob is { EditorID: Fix1OnlyGlobEdid } &&
             glob.MajorFlags.HasFlag(SF.Global.MajorFlag.Constant) &&
             (glob.Data == 0f || glob.Data == 1f),
             $"GLOB 0x{Fix1OnlyGlobId:X} is not constant {Fix1OnlyGlobEdid} in {{0, 1}}");
        if (expectedFix1Only is { } wantFix1 && glob?.Data is { } gotVal)
        {
            float wantVal = wantFix1 ? 1f : 0f;
            Need(MathF.Abs(gotVal - wantVal) <= 1e-5f, $"GLOB {Fix1OnlyGlobEdid} = {gotVal.ToString(CultureInfo.InvariantCulture)}, expected {wantVal.ToString(CultureInfo.InvariantCulture)}");
        }

        foreach (var p in problems) Console.WriteLine("FAIL  " + p);
        Console.WriteLine(problems.Count == 0
            ? $"exit-floor check pass: {key.FileName} (XPRM half-extents {rawXprm.Hx:F4}x{rawXprm.Hy:F4}x{rawXprm.Hz:F4} m, {Fix1OnlyGlobEdid}={glob?.Data:0}, WRLD=0, overrides=0)"
            : $"{problems.Count} problem(s)");
        return problems.Count == 0 ? 0 : 1;
    }

    public static int SelfTest(string dir)
    {
        Directory.CreateDirectory(dir);
        var rel = SF.StarfieldRelease.Starfield;
        var sf = new SF.StarfieldMod(SfEsm, rel);
        sf.ModHeader.Flags |= SF.StarfieldModHeader.HeaderFlag.Master;
        sf.Statics.Add(new SF.Static(new FormKey(SfEsm, SfCollisionMarkerStaticId), rel) { EditorID = SfCollisionMarkerEdid });
        var sfPath = Path.Combine(dir, "Starfield.esm");
        sf.BeginWrite.ToPath(sfPath).WithNoLoadOrder().NoCheckIfLowerRangeDisallowed().Write();

        var fullDir = Path.Combine(dir, "full");
        var fix1Dir = Path.Combine(dir, "fix1_only");
        if (Write(sfPath, fullDir, DefaultPlugin, fix1Only: false) != 0) return 1;
        if (Check(Path.Combine(fullDir, DefaultPlugin), sfPath, DefaultPlugin, expectedFix1Only: false) != 0) return 1;
        if (Write(sfPath, fix1Dir, DefaultPlugin, fix1Only: true) != 0) return 1;
        if (Check(Path.Combine(fix1Dir, DefaultPlugin), sfPath, DefaultPlugin, expectedFix1Only: true) != 0) return 1;

        // Cross-mode check must fail
        if (Check(Path.Combine(fullDir, DefaultPlugin), sfPath, DefaultPlugin, expectedFix1Only: true) == 0)
        {
            Console.WriteLine("FAIL  exit-floor check accepted full plugin as fix1-only");
            return 1;
        }
        if (Check(Path.Combine(fix1Dir, DefaultPlugin), sfPath, DefaultPlugin, expectedFix1Only: false) == 0)
        {
            Console.WriteLine("FAIL  exit-floor check accepted fix1-only plugin as full");
            return 1;
        }

        var goodPath = Path.Combine(fullDir, DefaultPlugin);
        var mutations = new (string Name, Action<SF.StarfieldMod> Edit)[]
        {
            ("exterior WRLD added", m => m.Worldspaces.Add(new SF.Worldspace(new FormKey(m.ModKey, 0x810), rel) { EditorID = "FO4Core_Commonwealth" })),
            ("Starfield override added", m => m.Statics.Add(new SF.Static(new FormKey(SfEsm, SfCollisionMarkerStaticId), rel) { EditorID = SfCollisionMarkerEdid })),
            ("holding cell marked exterior", m => m.Cells.Records[0].SubBlocks[0].Cells[0].Flags &= ~SF.Cell.Flag.IsInteriorCell),
            ("box made non-persistent", m => ((SF.PlacedObject)m.Cells.Records[0].SubBlocks[0].Cells[0].Persistent[0]).MajorRecordFlagsRaw &= ~0x400),
            ("box missing InitiallyDisabled", m => ((SF.PlacedObject)m.Cells.Records[0].SubBlocks[0].Cells[0].Persistent[0]).MajorRecordFlagsRaw &= ~0x800),
            ("box base changed off 0x000021", m => ((SF.PlacedObject)m.Cells.Records[0].SubBlocks[0].Cells[0].Persistent[0]).Base.SetTo(new FormKey(SfEsm, 0x000032))),
            ("box XPRM bounds halved by mistake", m => ((SF.PlacedObject)m.Cells.Records[0].SubBlocks[0].Cells[0].Persistent[0]).Primitive!.Bounds = new P3Float(BoxHalfExtentX, BoxHalfExtentY, BoxHalfExtentZ)),
            ("box primitive removed", m => ((SF.PlacedObject)m.Cells.Records[0].SubBlocks[0].Cells[0].Persistent[0]).Primitive = null),
            ("fix1-only GLOB not constant", m => m.Globals.First().MajorFlags = 0),
            ("fix1-only GLOB invalid value 2", m => m.Globals.First().Data = 2f),
        };
        foreach (var (name, edit) in mutations)
        {
            var mod = SF.StarfieldMod.CreateFromBinary(goodPath, rel, NewGame.Full(SfEsm));
            edit(mod);
            var mutDir = Path.Combine(dir, "mutated");
            Directory.CreateDirectory(mutDir);
            var mutPath = Path.Combine(mutDir, DefaultPlugin);
            WriteSingleMasterPlugin(mod, mutPath);
            if (Check(mutPath, sfPath, DefaultPlugin, expectedFix1Only: false) == 0)
            {
                Console.WriteLine($"FAIL  exit-floor check passed mutation: {name}");
                return 1;
            }
            Console.WriteLine($"exit-floor mutation rejected: {name}");
        }

        Console.WriteLine("exit-floor selftest pass");
        return 0;
    }
}

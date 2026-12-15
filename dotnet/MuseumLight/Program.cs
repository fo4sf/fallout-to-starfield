// Interior cell lighting override builder (Mutagen.Bethesda.Starfield).
// Reads a JSON spec file (--spec) containing mapped LightingTemplate, ImageSpace REFL patches,
// Light base definitions, CellLighting override fields, and placed light REFR entries, then writes
// a master-flagged Starfield plugin overriding only the requested interior CELL.
//
// Usage:
//   MuseumLight build --starfield <Starfield.esm> --port <PortMaster.esm> --spec <spec.json> --out <out.esm> [--formids <map.json>] [--use-donor-imgs | --preserve-fo4-imgs] [--lumen-scale <float>]
//   MuseumLight scale-installed --in <base.esm> --out <out.esm> --lumen-scale <float> [--only-ligh-ids <hex_csv>]
//   MuseumLight --selftest [--work-dir <dir>]
using System.Drawing;
using System.Globalization;
using System.Text;
using System.Text.Json;
using Mutagen.Bethesda.Plugins;
using Mutagen.Bethesda.Plugins.Binary.Parameters;
using Mutagen.Bethesda.Plugins.Records;
using Mutagen.Bethesda.Starfield;
using Noggog;

return MuseumLightCli.Run(args);

public sealed class RefusalException : Exception
{
    public RefusalException(string message) : base(message) { }
}

public static class BethReflPatcher
{
    private const uint PrimBool = 0xFFFFFF10u;
    private const uint PrimFloat = 0xFFFFFF11u;
    private const uint PrimUint32 = 0xFFFFFF0Du;
    private const uint PrimInt32 = 0xFFFFFF0Eu;
    private const uint PrimUint16 = 0xFFFFFF0Bu;
    private const uint PrimUint8 = 0xFFFFFF09u;
    private const uint PrimInt8 = 0xFFFFFF08u;
    private const uint PrimString = 0xFFFFFF02u;
    private const uint PrimList = 0xFFFFFF03u;
    private const uint PrimFormPtr = 0xFFFFFF05u;

    private sealed record ClassDef(string Name, ushort Flags, List<(string Name, int TypeRef)> Fields);

    public static Dictionary<string, int> IndexFloatFieldOffsets(byte[] refl)
    {
        if (refl.Length < 16 || refl[0] != (byte)'B' || refl[1] != (byte)'E' || refl[2] != (byte)'T' || refl[3] != (byte)'H')
            throw new RefusalException("REFL payload does not begin with BETH header");

        int p = 16;
        byte[]? strt = null;
        int objtAbsOff = -1;
        int objtLen = -1;
        var clasChunks = new List<(int AbsOff, int Len)>();

        while (p + 8 <= refl.Length)
        {
            var tag = Encoding.ASCII.GetString(refl, p, 4);
            int clen = checked((int)BitConverter.ToUInt32(refl, p + 4));
            int dataOff = p + 8;
            if (clen < 0 || dataOff + clen > refl.Length)
                throw new RefusalException($"REFL chunk {tag} at {p} exceeds buffer length");

            if (tag == "STRT") strt = refl.AsSpan(dataOff, clen).ToArray();
            else if (tag == "CLAS") clasChunks.Add((dataOff, clen));
            else if (tag == "OBJT") { objtAbsOff = dataOff; objtLen = clen; }

            p = dataOff + clen;
        }

        if (strt == null || objtAbsOff < 0 || objtLen < 4)
            throw new RefusalException("REFL stream missing STRT or OBJT chunk");

        string ReadStr(int offset)
        {
            if (offset < 0 || offset >= strt.Length)
                throw new RefusalException($"STRT offset {offset} out of range");
            int end = offset;
            while (end < strt.Length && strt[end] != 0) end++;
            return Encoding.Latin1.GetString(strt, offset, end - offset);
        }

        var classes = new Dictionary<int, ClassDef>();
        foreach (var (absOff, clen) in clasChunks)
        {
            if (clen < 12) throw new RefusalException("Truncated CLAS chunk");
            int cnameOff = checked((int)BitConverter.ToUInt32(refl, absOff));
            ushort cflags = BitConverter.ToUInt16(refl, absOff + 8);
            ushort nfields = BitConverter.ToUInt16(refl, absOff + 10);
            var fields = new List<(string, int)>(nfields);
            int fp = 12;
            for (int i = 0; i < nfields; i++)
            {
                if (fp + 12 > clen) throw new RefusalException("Truncated CLAS field entry");
                int fnameOff = checked((int)BitConverter.ToUInt32(refl, absOff + fp));
                int ftype = BitConverter.ToInt32(refl, absOff + fp + 4);
                fields.Add((ReadStr(fnameOff), ftype));
                fp += 12;
            }
            classes[cnameOff] = new ClassDef(ReadStr(cnameOff), cflags, fields);
        }

        var objt = refl.AsSpan(objtAbsOff, objtLen).ToArray();
        int rootClassOff = checked((int)BitConverter.ToUInt32(objt, 0));
        if (!classes.TryGetValue(rootClassOff, out var rootCls))
            throw new RefusalException($"OBJT root class offset {rootClassOff} not found in CLAS chunks");

        int pos = 4;
        var floatOffsets = new Dictionary<string, int>(StringComparer.Ordinal);

        void Walk(int typeRef, string prefix)
        {
            if (typeRef >= 0 && classes.TryGetValue(typeRef, out var cls))
            {
                if ((cls.Flags & 0x4) != 0) return; // User-serialized class lives in USER chunk
                foreach (var (fname, subType) in cls.Fields)
                    Walk(subType, $"{prefix}.{fname}");
                return;
            }

            uint prim = unchecked((uint)typeRef);
            switch (prim)
            {
                case PrimBool:
                case PrimUint8:
                case PrimInt8:
                    if (pos + 1 > objt.Length) throw new RefusalException($"OBJT truncated at {prefix}");
                    pos += 1;
                    break;
                case PrimUint16:
                    if (pos + 2 > objt.Length) throw new RefusalException($"OBJT truncated at {prefix}");
                    pos += 2;
                    break;
                case PrimFloat:
                    if (pos + 4 > objt.Length) throw new RefusalException($"OBJT truncated at {prefix}");
                    floatOffsets[prefix] = objtAbsOff + pos;
                    pos += 4;
                    break;
                case PrimUint32:
                case PrimInt32:
                    if (pos + 4 > objt.Length) throw new RefusalException($"OBJT truncated at {prefix}");
                    pos += 4;
                    break;
                case PrimString:
                    if (pos + 2 > objt.Length) throw new RefusalException($"OBJT string length truncated at {prefix}");
                    int slen = BitConverter.ToUInt16(objt, pos);
                    if (pos + 2 + slen > objt.Length) throw new RefusalException($"OBJT string truncated at {prefix}");
                    pos += 2 + slen;
                    break;
                case PrimFormPtr:
                    if (pos + 8 > objt.Length) throw new RefusalException($"OBJT form ptr truncated at {prefix}");
                    pos += 8;
                    break;
                case PrimList:
                    break; // List payload lives in LIST chunk
                default:
                    throw new RefusalException($"Unsupported BETH primitive 0x{prim:X8} at {prefix}");
            }
        }

        Walk(rootClassOff, rootCls.Name);
        if (pos != objt.Length)
            throw new RefusalException($"OBJT walk consumed {pos} of {objt.Length} bytes");

        return floatOffsets;
    }

    public static (byte[] Patched, List<string> Applied, List<string> PreservedFromDonor) PatchFloatsAllowlisted(
        ReadOnlySpan<byte> originalRefl,
        IReadOnlyDictionary<string, float> patches,
        IReadOnlySet<string>? allowedPaths)
    {
        var copy = originalRefl.ToArray();
        var applied = new List<string>();
        var preserved = new List<string>();
        if (patches.Count == 0) return (copy, applied, preserved);

        var offsets = IndexFloatFieldOffsets(copy);
        foreach (var (fieldPath, val) in patches)
        {
            if (!float.IsFinite(val))
                throw new RefusalException($"Non-finite float patch value for {fieldPath}");
            if (!offsets.TryGetValue(fieldPath, out int absOff))
                throw new RefusalException($"REFL float field not found: {fieldPath}");
            if (allowedPaths != null && !allowedPaths.Contains(fieldPath))
            {
                preserved.Add(fieldPath);
                continue;
            }
            BitConverter.TryWriteBytes(copy.AsSpan(absOff, 4), val);
            applied.Add(fieldPath);
        }
        return (copy, applied, preserved);
    }
}

public static class MuseumLightBuilder
{
    private const uint AllowedRefCarriedFlags = 0x100u | 0x10000u | 0x20000u;

    // Only safe photographic/cinematic and bloom-scale fields may be modified in a cloned IMGS REFL.
    // All other REFL bytes (including SunAndSky and Cinematic.TintColorValue) remain byte-identical to the donor.
    public static readonly IReadOnlySet<string> AllowedImgsReflPatchPaths = new HashSet<string>(StringComparer.Ordinal)
    {
        "TESImageSpace.Settings.Cinematic.Saturation.Value",
        "TESImageSpace.Settings.Cinematic.Brightness.Value",
        "TESImageSpace.Settings.Cinematic.Contrast.Value",
        "TESImageSpace.Settings.Bloom.BloomScale.Value",
    };

    public sealed record BuildResult(
        string OutputPath,
        long SizeBytes,
        FormKey LgtmFormKey,
        FormKey ImgsFormKey,
        bool UsedDonorImgs,
        bool PreservedFo4Imgs,
        float LumenScale,
        int PreservedReflPatchCount,
        FormKey TargetCellFormKey,
        int LightBaseCount,
        int LightRefCount,
        int PersistentRefCount,
        int TemporaryRefCount,
        int DisabledRefCount,
        int XespWiredCount);

    public static uint ScaleLumens(uint baseLumens, float lumenScale)
    {
        if (!float.IsFinite(lumenScale) || lumenScale <= 0f)
            throw new RefusalException($"Invalid --lumen-scale '{lumenScale}': must be a finite positive float");
        if (baseLumens == 0u || lumenScale == 1.0f)
            return baseLumens;
        double scaled = baseLumens * (double)lumenScale;
        if (!double.IsFinite(scaled) || scaled > uint.MaxValue)
            throw new RefusalException($"Scaled lumens overflow for base={baseLumens}, scale={lumenScale}");
        double rounded = Math.Round(scaled, MidpointRounding.AwayFromZero);
        if (rounded < 1.0)
            return 1u;
        if (rounded > uint.MaxValue)
            throw new RefusalException($"Scaled lumens overflow for base={baseLumens}, scale={lumenScale}");
        return (uint)rounded;
    }

    public static uint ParseHexU32(string s)
    {
        var t = s.Trim();
        if (t.StartsWith("0x", StringComparison.OrdinalIgnoreCase)) t = t[2..];
        if (!uint.TryParse(t, NumberStyles.HexNumber, CultureInfo.InvariantCulture, out uint v))
            throw new RefusalException($"Invalid hex uint32: '{s}'");
        return v;
    }

    private static Color ReadRgba(JsonElement el, bool forceZeroAlpha = true)
    {
        var arr = el.EnumerateArray().Select(x => x.GetInt32()).ToArray();
        if (arr.Length < 3 || arr.Any(c => c < 0 || c > 255))
            throw new RefusalException("Invalid RGBA color array");
        int a = forceZeroAlpha ? 0 : (arr.Length >= 4 ? arr[3] : 0);
        return Color.FromArgb(a, arr[0], arr[1], arr[2]);
    }

    private static void WriteRgba(Span<byte> dst, JsonElement el)
    {
        var c = ReadRgba(el, forceZeroAlpha: true);
        dst[0] = c.R;
        dst[1] = c.G;
        dst[2] = c.B;
        dst[3] = 0;
    }

    private static float ReadFinite(JsonElement parent, string name)
    {
        float v = parent.GetProperty(name).GetSingle();
        if (!float.IsFinite(v)) throw new RefusalException($"Non-finite float '{name}'");
        return v;
    }

    private static Cell CellHeaderOnly(ICellGetter src)
    {
        var copy = CellMixIn.DeepCopy(src, new Cell.TranslationMask(defaultOn: true)
        {
            Persistent = false,
            Temporary = false,
            NavigationMeshes = new NavigationMesh.TranslationMask(defaultOn: false, onOverall: false),
        });
        copy.Persistent.Clear();
        copy.Temporary.Clear();
        copy.NavigationMeshes.Clear();
        return copy;
    }

    public static Cache<IModMasterStyledGetter, ModKey> MasterStyles(params ModKey[] fullMasters)
    {
        var c = new Cache<IModMasterStyledGetter, ModKey>(x => x.ModKey);
        foreach (var m in fullMasters)
            c.Set(new KeyedMasterStyle(m, MasterStyle.Full));
        return c;
    }

    public static BuildResult Build(
        string sfPath,
        string portPath,
        string specPath,
        string outPath,
        string? formIdsOutPath = null,
        bool useDonorImgs = false,
        float lumenScale = 1.0f,
        bool preserveFo4Imgs = false)
    {
        if (useDonorImgs && preserveFo4Imgs)
            throw new RefusalException("Cannot combine --use-donor-imgs and --preserve-fo4-imgs");
        if (!File.Exists(sfPath)) throw new RefusalException($"Starfield master not found: {sfPath}");
        if (!File.Exists(portPath)) throw new RefusalException($"Port master not found: {portPath}");
        if (!File.Exists(specPath)) throw new RefusalException($"Spec file not found: {specPath}");
        if (!float.IsFinite(lumenScale) || lumenScale <= 0f)
            throw new RefusalException($"Invalid --lumen-scale '{lumenScale}': must be a finite positive float");

        using var specDoc = JsonDocument.Parse(File.ReadAllText(specPath));
        var root = specDoc.RootElement;

        string pluginName = Path.GetFileName(outPath);
        if (!pluginName.EndsWith(".esm", StringComparison.OrdinalIgnoreCase))
            throw new RefusalException($"Output plugin must end with .esm: {pluginName}");

        var release = StarfieldRelease.Starfield;
        var sfModKey = ModKey.FromNameAndExtension(Path.GetFileName(sfPath));
        var portModKey = ModKey.FromNameAndExtension(Path.GetFileName(portPath));
        var outModKey = ModKey.FromNameAndExtension(pluginName);

        using var sf = StarfieldMod.CreateFromBinaryOverlay(sfPath, release);
        using var port = StarfieldMod.CreateFromBinaryOverlay(
            portPath,
            release,
            new BinaryReadParameters { MasterFlagsLookup = MasterStyles(sfModKey) });

        var mod = new StarfieldMod(outModKey, release);
        mod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;
        mod.ModHeader.Author = "FO4SF MuseumLight";

        uint nextId = 0x800;
        FormKey Alloc() => new(outModKey, nextId++);

        // 1. LightingTemplate (LGTM)
        var ltSpec = root.GetProperty("lighting_template");
        uint ltDonorId = ParseHexU32(ltSpec.GetProperty("donor_formid").GetString()!);
        var ltDonor = sf.LightingTemplates.FirstOrDefault(x => x.FormKey.ID == ltDonorId)
            ?? throw new RefusalException($"Donor LGTM 0x{ltDonorId:X6} not found in {sfModKey}");

        var lgtm = (LightingTemplate)ltDonor.Duplicate(Alloc());
        lgtm.EditorID = ltSpec.GetProperty("edid").GetString()
            ?? throw new RefusalException("lighting_template.edid missing");
        lgtm.AmbientColor = ReadRgba(ltSpec.GetProperty("ambient"));
        lgtm.DirectionalColor = ReadRgba(ltSpec.GetProperty("directional"));
        lgtm.FogNearColor = ReadRgba(ltSpec.GetProperty("fog_near_color"));
        lgtm.FogNear = ReadFinite(ltSpec, "fog_near");
        lgtm.FogFar = ReadFinite(ltSpec, "fog_far");
        lgtm.DirectionalRotationXY = ltSpec.GetProperty("dir_rot_xy").GetInt32();
        lgtm.DirectionalRotationZ = ltSpec.GetProperty("dir_rot_z").GetInt32();
        lgtm.DirectionalFade = ReadFinite(ltSpec, "dir_fade");
        lgtm.FogClipDistance = ReadFinite(ltSpec, "fog_clip");
        lgtm.FogPower = ReadFinite(ltSpec, "fog_power");

        // Mutagen.Bethesda.Starfield 0.55.0-alpha.67 maps true Starfield LGTM DATA offsets +40..+71
        // into LightingTemplate.Unused (32 bytes), and shifts +72..+107 onto FogFarColor..FogColorHighFar.
        // Patch the 32-byte Unused slice at exact Starfield offsets so the written 108-byte DATA subrecord
        // matches Starfield's 108-byte INTERIOR_DATA layout byte-for-byte.
        var unusedBytes = new byte[32];
        if (lgtm.Unused.Length == 32)
            lgtm.Unused.Span.CopyTo(unusedBytes);
        WriteRgba(unusedBytes.AsSpan(0, 4), ltSpec.GetProperty("fog_far_color"));                       // true DATA+40: FogFarColor
        BitConverter.TryWriteBytes(unusedBytes.AsSpan(4, 4), ReadFinite(ltSpec, "fog_max"));            // true DATA+44: FogMax
        BitConverter.TryWriteBytes(unusedBytes.AsSpan(8, 4), ReadFinite(ltSpec, "light_fade_begin"));   // true DATA+48: LightFadeBegin
        BitConverter.TryWriteBytes(unusedBytes.AsSpan(12, 4), ReadFinite(ltSpec, "light_fade_end"));    // true DATA+52: LightFadeEnd
        BitConverter.TryWriteBytes(unusedBytes.AsSpan(16, 4), ltSpec.GetProperty("flags").GetUInt32()); // true DATA+56: Flags
        BitConverter.TryWriteBytes(unusedBytes.AsSpan(20, 4), ReadFinite(ltSpec, "near_height_mid"));   // true DATA+60: NearHeightMid
        BitConverter.TryWriteBytes(unusedBytes.AsSpan(24, 4), ReadFinite(ltSpec, "near_height_range")); // true DATA+64: NearHeightRange
        WriteRgba(unusedBytes.AsSpan(28, 4), ltSpec.GetProperty("fog_color_high_near"));                // true DATA+68: FogColorHighNear
        lgtm.Unused = new MemorySlice<byte>(unusedBytes);

        // True DATA+72..+95 via Mutagen's shifted properties; true DATA+96..+107 kept from donor.
        lgtm.FogFarColor = ReadRgba(ltSpec.GetProperty("fog_color_high_far"));                          // true DATA+72: FogColorHighFar
        lgtm.FogMax = ReadFinite(ltSpec, "high_density_scale");                                         // true DATA+76: HighDensityScale
        lgtm.LightFadeStartDistance = ReadFinite(ltSpec, "fog_near_scale");                             // true DATA+80: FogNearScale
        lgtm.LightFadeEndDistance = ReadFinite(ltSpec, "fog_far_scale");                                // true DATA+84: FogFarScale
        lgtm.Unknown = BitConverter.SingleToInt32Bits(ReadFinite(ltSpec, "fog_high_near_scale"));       // true DATA+88: FogHighNearScale
        lgtm.NearHeightMid = ReadFinite(ltSpec, "fog_high_far_scale");                                  // true DATA+92: FogHighFarScale

        var dalcSpec = ltSpec.GetProperty("dalc");
        lgtm.DirectionalAmbientColors = new AmbientColors
        {
            DirectionalXPlus = ReadRgba(dalcSpec.GetProperty("x_plus")),
            DirectionalXMinus = ReadRgba(dalcSpec.GetProperty("x_minus")),
            DirectionalYPlus = ReadRgba(dalcSpec.GetProperty("y_plus")),
            DirectionalYMinus = ReadRgba(dalcSpec.GetProperty("y_minus")),
            DirectionalZPlus = ReadRgba(dalcSpec.GetProperty("z_plus")),
            DirectionalZMinus = ReadRgba(dalcSpec.GetProperty("z_minus")),
        };
        mod.LightingTemplates.Add(lgtm);

        // 2. ImageSpace (IMGS)
        // Always reserve the 0x801 FormID slot so LIGH and REFR FormIDs stay invariant across A/B variants.
        var isSpec = root.GetProperty("image_space");
        uint isDonorId = ParseHexU32(isSpec.GetProperty("donor_formid").GetString()!);
        var isDonor = sf.ImageSpaces.FirstOrDefault(x => x.FormKey.ID == isDonorId)
            ?? throw new RefusalException($"Donor IMGS 0x{isDonorId:X6} not found in {sfModKey}");

        var imgsSlotKey = Alloc();
        FormKey targetImgsKey;
        int preservedReflCount = 0;
        if (useDonorImgs)
        {
            targetImgsKey = isDonor.FormKey;
        }
        else
        {
            var imgs = (ImageSpace)isDonor.Duplicate(imgsSlotKey);
            imgs.EditorID = isSpec.GetProperty("edid").GetString()
                ?? throw new RefusalException("image_space.edid missing");
            if (isSpec.TryGetProperty("refl_float_patches", out var patchesEl) && patchesEl.ValueKind == JsonValueKind.Object)
            {
                var patchDict = new Dictionary<string, float>(StringComparer.Ordinal);
                foreach (var prop in patchesEl.EnumerateObject())
                    patchDict[prop.Name] = prop.Value.GetSingle();
                if (patchDict.Count > 0)
                {
                    if (imgs.Reflection is not { } reflSlice)
                        throw new RefusalException($"Donor IMGS 0x{isDonorId:X6} has no REFL subrecord");
                    var (patched, _, preserved) = BethReflPatcher.PatchFloatsAllowlisted(
                        reflSlice.Span, patchDict, preserveFo4Imgs ? null : AllowedImgsReflPatchPaths);
                    imgs.Reflection = new MemorySlice<byte>(patched);
                    preservedReflCount = preserved.Count;
                }
            }
            mod.ImageSpaces.Add(imgs);
            targetImgsKey = imgs.FormKey;
        }

        // 3. Light bases (LIGH)
        var sfLightsById = sf.Lights.ToDictionary(l => l.FormKey.ID);
        var lightByEdid = new Dictionary<string, Light>(StringComparer.OrdinalIgnoreCase);
        var baseFormIdMap = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        foreach (var b in root.GetProperty("light_bases").EnumerateArray())
        {
            string sfEdid = b.GetProperty("sf_edid").GetString()
                ?? throw new RefusalException("light_bases entry missing sf_edid");
            if (lightByEdid.ContainsKey(sfEdid))
                throw new RefusalException($"Duplicate light base sf_edid: {sfEdid}");

            uint donorId = ParseHexU32(b.GetProperty("sf_donor_formid").GetString()!);
            if (!sfLightsById.TryGetValue(donorId, out var donorLight))
                throw new RefusalException($"Donor LIGH 0x{donorId:X6} for {sfEdid} not found in {sfModKey}");

            var rec = (Light)donorLight.Duplicate(Alloc());
            rec.EditorID = sfEdid;
            var bb = b.GetProperty("bounds");
            rec.ObjectBounds = new ObjectBounds
            {
                First = new P3Float(bb[0][0].GetSingle(), bb[0][1].GetSingle(), bb[0][2].GetSingle()),
                Second = new P3Float(bb[1][0].GetSingle(), bb[1][1].GetSingle(), bb[1][2].GetSingle()),
            };
            rec.Time = b.GetProperty("time").GetInt32();
            rec.Radius = ReadFinite(b, "radius");
            rec.Color = ReadRgba(b.GetProperty("color"));
            rec.Flags = (Light.Flag)b.GetProperty("flags").GetUInt32();
            rec.Type = (Light.LightType)b.GetProperty("type").GetInt32();
            rec.FalloffExponent = ReadFinite(b, "falloff");
            rec.FOV = ReadFinite(b, "fov");
            rec.NearClip = ReadFinite(b, "near_clip");
            var fl = b.GetProperty("flicker");
            rec.FlickerPeriod = fl[0].GetSingle();
            rec.FlickerIntensityAmplitude = fl[1].GetSingle();
            rec.FlickerMovementAmplitude = fl[2].GetSingle();
            rec.FlickerEffect = (Light.FlickerEffectOption)b.GetProperty("flicker_effect").GetInt32();
            rec.PbrLuminousPowerLm = ScaleLumens(b.GetProperty("lumens").GetUInt32(), lumenScale);
            rec.MajorRecordFlagsRaw = b.GetProperty("random_anim_start").GetBoolean() ? 0x10000 : 0;
            rec.Components.RemoveAll(c => c is ObjectWindowFilterComponent);
            mod.Lights.Add(rec);
            lightByEdid[sfEdid] = rec;
            if (b.TryGetProperty("fo4_formid", out var f4b) && f4b.GetString() is string f4bStr)
                baseFormIdMap[f4bStr] = $"0x{rec.FormKey.ID:X6}";
        }

        // 4. Locate & override ONLY the target interior CELL from port master
        var cellSpec = root.GetProperty("cell_override");
        uint targetCellLocalId = ParseHexU32(cellSpec.GetProperty("target_cell_local_id").GetString()!);
        var targetCellKey = new FormKey(portModKey, targetCellLocalId);

        ICellGetter? srcCell = null;
        int blkNum = -1, subNum = -1;
        foreach (var blk in port.Cells.Records)
        {
            foreach (var sub in blk.SubBlocks)
            {
                foreach (var c in sub.Cells)
                {
                    if (c.FormKey == targetCellKey)
                    {
                        srcCell = c;
                        blkNum = blk.BlockNumber;
                        subNum = sub.BlockNumber;
                        break;
                    }
                }
                if (srcCell != null) break;
            }
            if (srcCell != null) break;
        }
        if (srcCell == null)
            throw new RefusalException($"Target interior CELL {targetCellKey} not found in {portModKey}");
        if (!(srcCell.Flags ?? 0).HasFlag(Cell.Flag.IsInteriorCell))
            throw new RefusalException($"Target CELL {targetCellKey} is not an interior cell");

        var existingPortRefIds = new HashSet<uint>();
        foreach (var r in srcCell.Persistent) existingPortRefIds.Add(r.FormKey.ID);
        foreach (var r in srcCell.Temporary) existingPortRefIds.Add(r.FormKey.ID);

        var cell = CellHeaderOnly(srcCell);
        cell.LightingTemplate.SetTo(lgtm.FormKey);
        cell.ImageSpace.SetTo(targetImgsKey);
        cell.Lighting = new CellLighting
        {
            AmbientColor = ReadRgba(cellSpec.GetProperty("ambient")),
            DirectionalColor = ReadRgba(cellSpec.GetProperty("directional")),
            FogNearColor = ReadRgba(cellSpec.GetProperty("fog_near_color")),
            FogNear = ReadFinite(cellSpec, "fog_near"),
            FogFar = ReadFinite(cellSpec, "fog_far"),
            DirectionalRotationXY = cellSpec.GetProperty("dir_rot_xy").GetInt32(),
            DirectionalRotationZ = cellSpec.GetProperty("dir_rot_z").GetInt32(),
            DirectionalFade = ReadFinite(cellSpec, "dir_fade"),
            FogClipDistance = ReadFinite(cellSpec, "fog_clip"),
            FogPower = ReadFinite(cellSpec, "fog_power"),
            FogFarColor = ReadRgba(cellSpec.GetProperty("fog_far_color")),
            FogMax = ReadFinite(cellSpec, "fog_max"),
            LightFadeBegin = ReadFinite(cellSpec, "light_fade_begin"),
            LightFadeEnd = ReadFinite(cellSpec, "light_fade_end"),
            Unknown1 = unchecked((int)cellSpec.GetProperty("inherit_flags").GetUInt32()),
            NearHeightMid = ReadFinite(cellSpec, "near_height_mid"),
            NearHeightRange = ReadFinite(cellSpec, "near_height_range"),
            ForColorHighNear = ReadRgba(cellSpec.GetProperty("fog_color_high_near")),
            ForColorHighFar = ReadRgba(cellSpec.GetProperty("fog_color_high_far")),
            HighDensityScale = ReadFinite(cellSpec, "high_density_scale"),
            FogNearScale = ReadFinite(cellSpec, "fog_near_scale"),
            FogFarScale = ReadFinite(cellSpec, "fog_far_scale"),
            FogHighNearScale = ReadFinite(cellSpec, "fog_high_near_scale"),
            FogHighFarScale = ReadFinite(cellSpec, "fog_high_far_scale"),
            FarHeightMid = ReadFinite(cellSpec, "far_height_mid"),
            FarHeightRange = ReadFinite(cellSpec, "far_height_range"),
        };
        if (cellSpec.TryGetProperty("interior_type", out var itEl) && itEl.GetInt32() != 0)
        {
            var itProp = typeof(CellLighting).GetProperty("InteriorType");
            if (itProp != null && itProp.PropertyType.IsEnum)
                itProp.SetValue(cell.Lighting, Enum.ToObject(itProp.PropertyType, itEl.GetInt32()));
        }

        // 5. Place light REFRs (pre-allocate FormKeys so self_light XESP targets resolve cleanly)
        var lightRefElements = root.GetProperty("light_refs").EnumerateArray().ToList();
        var refKeyBySrc = new Dictionary<string, FormKey>(StringComparer.OrdinalIgnoreCase);
        var allocatedRefKeys = new FormKey[lightRefElements.Count];
        for (int i = 0; i < lightRefElements.Count; i++)
        {
            string srcId = lightRefElements[i].GetProperty("fo4_formid").GetString()
                ?? throw new RefusalException($"light_refs[{i}] missing fo4_formid");
            var fk = Alloc();
            if (!refKeyBySrc.TryAdd(srcId, fk))
                throw new RefusalException($"Duplicate light ref source id: {srcId}");
            allocatedRefKeys[i] = fk;
        }

        int nPers = 0, nTemp = 0, nDisabled = 0, nXesp = 0;
        var refFormIdMap = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        for (int i = 0; i < lightRefElements.Count; i++)
        {
            var e = lightRefElements[i];
            string srcId = e.GetProperty("fo4_formid").GetString()!;
            string baseEdid = e.GetProperty("sf_base_edid").GetString()
                ?? throw new RefusalException($"light_refs[{i}] missing sf_base_edid");
            if (!lightByEdid.TryGetValue(baseEdid, out var baseRec))
                throw new RefusalException($"light_refs[{i}] references unknown base '{baseEdid}'");

            var pos = e.GetProperty("pos").EnumerateArray().Select(x => x.GetSingle()).ToArray();
            var rot = e.GetProperty("rot").EnumerateArray().Select(x => x.GetSingle()).ToArray();
            if (pos.Length != 3 || rot.Length != 3 || pos.Any(v => !float.IsFinite(v)) || rot.Any(v => !float.IsFinite(v)))
                throw new RefusalException($"light_refs[{i}] ({srcId}) has invalid pos/rot");

            uint carriedFlags = e.GetProperty("carried_flags").GetUInt32();
            if ((carriedFlags & ~AllowedRefCarriedFlags) != 0)
                throw new RefusalException($"light_refs[{i}] ({srcId}) has disallowed carried_flags 0x{carriedFlags:X}");

            bool persistent = e.GetProperty("persistent").GetBoolean();
            bool disabled = e.GetProperty("disabled").GetBoolean();

            var obj = new PlacedObject(allocatedRefKeys[i], release)
            {
                Base = new FormLinkNullable<IPlaceableObjectGetter>(baseRec.FormKey),
                Position = new P3Float(pos[0], pos[1], pos[2]),
                Rotation = new P3Float(rot[0], rot[1], rot[2]),
            };

            float scale = e.GetProperty("scale").GetSingle();
            if (!float.IsFinite(scale) || scale <= 0f)
                throw new RefusalException($"light_refs[{i}] ({srcId}) has invalid scale {scale}");
            if (Math.Abs(scale - 1f) > 1e-4f)
                obj.Scale = scale;

            int rawFlags = unchecked((int)carriedFlags);
            if (disabled) { rawFlags |= 0x800; nDisabled++; }
            if (persistent) rawFlags |= 0x400;
            obj.MajorRecordFlagsRaw = rawFlags;

            if (e.TryGetProperty("radius_delta", out var rd) && rd.ValueKind == JsonValueKind.Number)
            {
                float rdv = rd.GetSingle();
                if (!float.IsFinite(rdv)) throw new RefusalException($"light_refs[{i}] ({srcId}) non-finite radius_delta");
                obj.Radius = rdv;
            }

            if (e.TryGetProperty("lighting", out var lg) && lg.ValueKind == JsonValueKind.Object)
            {
                obj.Lighting = new PlacedObjectLighting
                {
                    Fov90PlusMinus = ReadFinite(lg, "fov"),
                    Fade1PlusMinus = ReadFinite(lg, "fade"),
                    EndDistanceCap = 0f,
                    ShadowDepthBias = 0f,
                    NearClip = ReadFinite(lg, "near_clip"),
                    VolumetricIntensity = 0f,
                    Unknown1 = 0xABABABABu,
                    Unknown2 = 0xABABAB00u,
                };
            }

            if (e.TryGetProperty("xesp", out var xespEl) && xespEl.ValueKind == JsonValueKind.Object)
            {
                string kind = xespEl.GetProperty("parent_kind").GetString() ?? "";
                uint xflags = xespEl.GetProperty("flags").GetUInt32();
                FormKey parentFk;
                if (kind == "self_light")
                {
                    string pSrc = xespEl.GetProperty("parent_fo4_formid").GetString()!;
                    if (!refKeyBySrc.TryGetValue(pSrc, out parentFk))
                        throw new RefusalException($"light_refs[{i}] ({srcId}) XESP self_light parent {pSrc} not found");
                }
                else if (kind == "fo4port_ref")
                {
                    uint pPortId = ParseHexU32(xespEl.GetProperty("parent_port_formid").GetString()!) & 0xFFFFFFu;
                    if (!existingPortRefIds.Contains(pPortId))
                        throw new RefusalException($"light_refs[{i}] ({srcId}) XESP port parent 0x{pPortId:X6} not found in target cell");
                    parentFk = new FormKey(portModKey, pPortId);
                }
                else
                {
                    throw new RefusalException($"light_refs[{i}] ({srcId}) unknown XESP parent_kind '{kind}'");
                }

                obj.EnableParent = new EnableParent
                {
                    Reference = new FormLink<IPlacedGetter>(parentFk),
                    Flags = (EnableParent.Flag)(xflags & 0x3u),
                    Unknown = new MemorySlice<byte>(new byte[3]),
                };
                nXesp++;
            }

            if (persistent) { cell.Persistent.Add(obj); nPers++; }
            else { cell.Temporary.Add(obj); nTemp++; }
            refFormIdMap[srcId] = $"0x{obj.FormKey.ID:X6}";
        }

        var cellBlock = new CellBlock { BlockNumber = blkNum, GroupType = GroupTypeEnum.InteriorCellBlock };
        var cellSub = new CellSubBlock { BlockNumber = subNum, GroupType = GroupTypeEnum.InteriorCellSubBlock };
        cellSub.Cells.Add(cell);
        cellBlock.SubBlocks.Add(cellSub);
        mod.Cells.Records.Add(cellBlock);

        mod.ModHeader.Stats.NextFormID = nextId;
        var outDir = Path.GetDirectoryName(Path.GetFullPath(outPath));
        if (!string.IsNullOrEmpty(outDir)) Directory.CreateDirectory(outDir);

        var masters = new[] { sfModKey, portModKey };
        mod.BeginWrite.ToPath(outPath)
            .WithLoadOrder(masters)
            .WithKnownMasters(masters.Select(m => new KeyedMasterStyle(m, MasterStyle.Full)).ToArray())
            .WithExtraIncludedMasters(masters)
            .Write();

        if (!string.IsNullOrEmpty(formIdsOutPath))
        {
            var mapOut = new Dictionary<string, object>
            {
                ["plugin"] = pluginName,
                ["lgtm"] = $"0x{lgtm.FormKey.ID:X6}",
                ["imgs"] = useDonorImgs ? $"0x{targetImgsKey.ID:X6}:{sfModKey.FileName}" : $"0x{targetImgsKey.ID:X6}",
                ["use_donor_imgs"] = useDonorImgs,
                ["preserve_fo4_imgs"] = preserveFo4Imgs,
                ["lumen_scale"] = lumenScale,
                ["preserved_refl_patches"] = preservedReflCount,
                ["target_cell"] = $"0x{targetCellKey.ID:X6}:{portModKey.FileName}",
                ["light_bases"] = baseFormIdMap,
                ["light_refs"] = refFormIdMap,
            };
            File.WriteAllText(formIdsOutPath, JsonSerializer.Serialize(mapOut, new JsonSerializerOptions { WriteIndented = true }) + "\n", new UTF8Encoding(false));
        }

        return new BuildResult(
            outPath,
            new FileInfo(outPath).Length,
            lgtm.FormKey,
            targetImgsKey,
            useDonorImgs,
            preserveFo4Imgs,
            lumenScale,
            preservedReflCount,
            targetCellKey,
            lightByEdid.Count,
            lightRefElements.Count,
            nPers,
            nTemp,
            nDisabled,
            nXesp);
    }
}

public static class EsmLumenScaler
{
    private const uint CompressedRecordFlag = 0x00040000u;
    private const int LighDat2LumenOffset = 52;
    private const int LighDat2MinSize = 56;

    public sealed record LighLumenSlot(uint FormId, int LumenFileOffset, uint BaseLumens, uint NewLumens, bool Targeted);

    public sealed record ScaleInstalledResult(
        string InputPath,
        string OutputPath,
        int SizeBytes,
        float LumenScale,
        int TotalLighCount,
        int ScaledLighCount,
        int ChangedByteCount,
        IReadOnlyList<LighLumenSlot> Slots);

    public static List<uint> ParseOnlyLighIdsCsv(string rawCsv)
    {
        if (string.IsNullOrWhiteSpace(rawCsv))
            throw new RefusalException("--only-ligh-ids cannot be empty");
        var seen = new HashSet<uint>();
        var list = new List<uint>();
        foreach (var part in rawCsv.Split(','))
        {
            var tok = part.Trim();
            if (tok.Length == 0)
                throw new RefusalException($"Empty entry in --only-ligh-ids '{rawCsv}'");
            uint id = MuseumLightBuilder.ParseHexU32(tok);
            if (!seen.Add(id))
                throw new RefusalException($"Duplicate FormID in --only-ligh-ids: 0x{id:X6}");
            list.Add(id);
        }
        return list;
    }

    private static bool MatchesFilterId(uint recordFormId, uint filterId)
    {
        if (filterId > 0x00FFFFFFu)
            return recordFormId == filterId;
        return (recordFormId & 0x00FFFFFFu) == filterId;
    }

    public static List<(uint FormId, int LumenFileOffset, uint BaseLumens)> MapLighLumenOffsets(ReadOnlySpan<byte> buf)
    {
        if (buf.Length < 24 || buf[0] != (byte)'T' || buf[1] != (byte)'E' || buf[2] != (byte)'S' || buf[3] != (byte)'4')
            throw new RefusalException("Input file is not a valid TES4 ESM plugin");

        uint tes4DataSize = BitConverter.ToUInt32(buf.Slice(4, 4));
        uint tes4Flags = BitConverter.ToUInt32(buf.Slice(8, 4));
        if ((tes4Flags & CompressedRecordFlag) != 0)
            throw new RefusalException("Compressed TES4 header is not supported");
        long afterTes4 = 24L + tes4DataSize;
        if (afterTes4 > buf.Length)
            throw new RefusalException("TES4 header size exceeds file length");

        var slots = new List<(uint FormId, int LumenFileOffset, uint BaseLumens)>();
        WalkRange(buf, (int)afterTes4, buf.Length, slots);
        return slots;
    }

    private static void WalkRange(
        ReadOnlySpan<byte> buf,
        int start,
        int end,
        List<(uint FormId, int LumenFileOffset, uint BaseLumens)> slots)
    {
        int off = start;
        while (off < end)
        {
            if (off + 24 > end)
                throw new RefusalException($"Truncated ESM record/group header at byte offset {off}");

            var sig = Encoding.ASCII.GetString(buf.Slice(off, 4));
            if (sig == "GRUP")
            {
                uint gsize = BitConverter.ToUInt32(buf.Slice(off + 4, 4));
                if (gsize < 24u || off + (long)gsize > end)
                    throw new RefusalException($"Invalid GRUP size {gsize} at byte offset {off}");
                WalkRange(buf, off + 24, off + (int)gsize, slots);
                off += (int)gsize;
                continue;
            }

            uint rsize = BitConverter.ToUInt32(buf.Slice(off + 4, 4));
            uint rflags = BitConverter.ToUInt32(buf.Slice(off + 8, 4));
            uint rfid = BitConverter.ToUInt32(buf.Slice(off + 12, 4));
            long recEndLong = off + 24L + rsize;
            if (recEndLong > end)
                throw new RefusalException($"Record {sig} 0x{rfid:X8} at {off} exceeds enclosing boundary");
            int recEnd = (int)recEndLong;

            if (sig == "LIGH")
            {
                if ((rflags & CompressedRecordFlag) != 0)
                    throw new RefusalException($"Compressed LIGH record 0x{rfid:X8} cannot be scaled in-place");

                int p = off + 24;
                uint? extSize = null;
                int dat2Count = 0;
                int lumenOff = -1;
                uint baseLm = 0;

                while (p < recEnd)
                {
                    if (p + 6 > recEnd)
                        throw new RefusalException($"Truncated subrecord header in LIGH 0x{rfid:X8} at {p}");
                    var subSig = Encoding.ASCII.GetString(buf.Slice(p, 4));
                    uint subLen = BitConverter.ToUInt16(buf.Slice(p + 4, 2));
                    if (subSig == "XXXX")
                    {
                        if (subLen != 4u || p + 10 > recEnd)
                            throw new RefusalException($"Malformed XXXX subrecord in LIGH 0x{rfid:X8} at {p}");
                        extSize = BitConverter.ToUInt32(buf.Slice(p + 6, 4));
                        p += 10;
                        continue;
                    }
                    if (extSize.HasValue)
                    {
                        subLen = extSize.Value;
                        extSize = null;
                    }
                    long subEndLong = p + 6L + subLen;
                    if (subEndLong > recEnd)
                        throw new RefusalException($"Subrecord {subSig} in LIGH 0x{rfid:X8} at {p} exceeds record boundary");

                    if (subSig == "DAT2")
                    {
                        if (subLen < LighDat2MinSize)
                            throw new RefusalException($"LIGH 0x{rfid:X8} DAT2 length {subLen} < {LighDat2MinSize}");
                        dat2Count++;
                        lumenOff = p + 6 + LighDat2LumenOffset;
                        baseLm = BitConverter.ToUInt32(buf.Slice(lumenOff, 4));
                    }
                    p = (int)subEndLong;
                }

                if (extSize.HasValue)
                    throw new RefusalException($"Dangling XXXX subrecord at end of LIGH 0x{rfid:X8}");
                if (dat2Count != 1)
                    throw new RefusalException($"Expected exactly 1 DAT2 subrecord in LIGH 0x{rfid:X8}, found {dat2Count}");

                slots.Add((rfid, lumenOff, baseLm));
            }

            off = recEnd;
        }
    }

    public static ScaleInstalledResult ScaleInstalled(
        string inPath,
        string outPath,
        float lumenScale,
        IReadOnlyList<uint>? onlyLighIds = null)
    {
        if (!File.Exists(inPath))
            throw new RefusalException($"Input ESM not found: {inPath}");
        if (!outPath.EndsWith(".esm", StringComparison.OrdinalIgnoreCase))
            throw new RefusalException($"Output plugin must end with .esm: {Path.GetFileName(outPath)}");
        if (string.Equals(Path.GetFullPath(inPath), Path.GetFullPath(outPath), StringComparison.OrdinalIgnoreCase))
            throw new RefusalException("scale-installed refuses to overwrite --in in place");
        if (!float.IsFinite(lumenScale) || lumenScale <= 0f)
            throw new RefusalException($"Invalid --lumen-scale '{lumenScale}': must be a finite positive float");

        byte[] inBytes = File.ReadAllBytes(inPath);
        var mapped = MapLighLumenOffsets(inBytes);
        if (mapped.Count == 0)
            throw new RefusalException($"No LIGH records found in {inPath}");

        if (onlyLighIds != null)
        {
            foreach (uint reqId in onlyLighIds)
            {
                if (!mapped.Any(m => MatchesFilterId(m.FormId, reqId)))
                    throw new RefusalException($"Requested LIGH FormID 0x{reqId:X6} not found in {Path.GetFileName(inPath)}");
            }
        }

        byte[] outBytes = (byte[])inBytes.Clone();
        var allowedByteOffsets = new HashSet<int>();
        var resultSlots = new List<LighLumenSlot>(mapped.Count);
        int scaledCount = 0;

        foreach (var (fid, lmOff, baseLm) in mapped)
        {
            bool targeted = onlyLighIds == null || onlyLighIds.Any(req => MatchesFilterId(fid, req));
            uint newLm = targeted ? MuseumLightBuilder.ScaleLumens(baseLm, lumenScale) : baseLm;
            if (targeted)
            {
                BitConverter.TryWriteBytes(outBytes.AsSpan(lmOff, 4), newLm);
                for (int b = 0; b < 4; b++)
                    allowedByteOffsets.Add(lmOff + b);
                scaledCount++;
            }
            resultSlots.Add(new LighLumenSlot(fid, lmOff, baseLm, newLm, targeted));
        }

        if (outBytes.Length != inBytes.Length)
            throw new RefusalException("Internal error: output byte length changed");

        int changedBytes = 0;
        for (int i = 0; i < inBytes.Length; i++)
        {
            if (inBytes[i] != outBytes[i])
            {
                if (!allowedByteOffsets.Contains(i))
                    throw new RefusalException($"Internal error: non-lumen byte modified at offset {i}");
                changedBytes++;
            }
        }

        var outDir = Path.GetDirectoryName(Path.GetFullPath(outPath));
        if (!string.IsNullOrEmpty(outDir))
            Directory.CreateDirectory(outDir);
        File.WriteAllBytes(outPath, outBytes);

        return new ScaleInstalledResult(
            inPath,
            outPath,
            outBytes.Length,
            lumenScale,
            mapped.Count,
            scaledCount,
            changedBytes,
            resultSlots);
    }
}

public static class MuseumLightSelfTest
{
    private static byte[] PackChunk(string tag, byte[] payload)
    {
        var buf = new byte[8 + payload.Length];
        Encoding.ASCII.GetBytes(tag, buf.AsSpan(0, 4));
        BitConverter.TryWriteBytes(buf.AsSpan(4, 4), (uint)payload.Length);
        payload.CopyTo(buf, 8);
        return buf;
    }

    private static byte[] MakeSyntheticImageSpaceRefl()
    {
        // Minimal valid BETH v8 REFL covering SunAndSky, Bloom, and Cinematic (including TintColorValue).
        var names = new[]
        {
            "TESImageSpace", "Settings", "ImageSpaceSettings",
            "SunAndSky", "SunAndSkySettings", "SkyLightingMultiplier",
            "Bloom", "BloomSettings", "BloomScale",
            "Cinematic", "CinematicSettings", "Saturation", "Brightness", "Contrast", "TintColorValue",
            "FloatValue", "ColorValue", "Vec4", "Op", "Value", "BlendAmount", "x", "y", "z", "w",
        };
        var strOff = new Dictionary<string, int>();
        var strt = new List<byte>();
        foreach (var n in names)
        {
            strOff[n] = strt.Count;
            strt.AddRange(Encoding.ASCII.GetBytes(n));
            strt.Add(0);
        }

        byte[] MakeClas(string clsName, params (string FName, int FType)[] fields)
        {
            var b = new byte[12 + fields.Length * 12];
            BitConverter.TryWriteBytes(b.AsSpan(0, 4), (uint)strOff[clsName]);
            BitConverter.TryWriteBytes(b.AsSpan(10, 2), (ushort)fields.Length);
            int p = 12;
            foreach (var (fn, ft) in fields)
            {
                BitConverter.TryWriteBytes(b.AsSpan(p, 4), (uint)strOff[fn]);
                BitConverter.TryWriteBytes(b.AsSpan(p + 4, 4), ft);
                p += 12;
            }
            return PackChunk("CLAS", b);
        }

        var cVec4 = MakeClas("Vec4",
            ("x", unchecked((int)0xFFFFFF11u)),
            ("y", unchecked((int)0xFFFFFF11u)),
            ("z", unchecked((int)0xFFFFFF11u)),
            ("w", unchecked((int)0xFFFFFF11u)));
        var cFloat = MakeClas("FloatValue",
            ("Op", unchecked((int)0xFFFFFF02u)),
            ("Value", unchecked((int)0xFFFFFF11u)),
            ("BlendAmount", unchecked((int)0xFFFFFF11u)));
        var cColor = MakeClas("ColorValue",
            ("Op", unchecked((int)0xFFFFFF02u)),
            ("Value", strOff["Vec4"]),
            ("BlendAmount", unchecked((int)0xFFFFFF11u)));
        var cSun = MakeClas("SunAndSkySettings", ("SkyLightingMultiplier", strOff["FloatValue"]));
        var cBloom = MakeClas("BloomSettings", ("BloomScale", strOff["FloatValue"]));
        var cCin = MakeClas("CinematicSettings",
            ("Saturation", strOff["FloatValue"]),
            ("Brightness", strOff["FloatValue"]),
            ("Contrast", strOff["FloatValue"]),
            ("TintColorValue", strOff["ColorValue"]));
        var cSet = MakeClas("ImageSpaceSettings",
            ("SunAndSky", strOff["SunAndSkySettings"]),
            ("Bloom", strOff["BloomSettings"]),
            ("Cinematic", strOff["CinematicSettings"]));
        var cRoot = MakeClas("TESImageSpace", ("Settings", strOff["ImageSpaceSettings"]));

        var opBytes = Encoding.ASCII.GetBytes("Replace\0");
        var objt = new List<byte>();
        void WriteFloatVal(float val, float blend)
        {
            objt.AddRange(BitConverter.GetBytes((ushort)opBytes.Length));
            objt.AddRange(opBytes);
            objt.AddRange(BitConverter.GetBytes(val));
            objt.AddRange(BitConverter.GetBytes(blend));
        }
        void WriteColorVal(float x, float y, float z, float w, float blend)
        {
            objt.AddRange(BitConverter.GetBytes((ushort)opBytes.Length));
            objt.AddRange(opBytes);
            objt.AddRange(BitConverter.GetBytes(x));
            objt.AddRange(BitConverter.GetBytes(y));
            objt.AddRange(BitConverter.GetBytes(z));
            objt.AddRange(BitConverter.GetBytes(w));
            objt.AddRange(BitConverter.GetBytes(blend));
        }

        objt.AddRange(BitConverter.GetBytes((uint)strOff["TESImageSpace"]));
        WriteFloatVal(1.0f, 0.0f);                           // SunAndSky.SkyLightingMultiplier
        WriteFloatVal(1.0f, 1.0f);                           // Bloom.BloomScale
        WriteFloatVal(1.0f, 1.0f);                           // Cinematic.Saturation
        WriteFloatVal(1.0f, 1.0f);                           // Cinematic.Brightness
        WriteFloatVal(1.0f, 1.0f);                           // Cinematic.Contrast
        WriteColorVal(0.501961f, 0.501961f, 0.501961f, 0.0f, 1.0f); // Cinematic.TintColorValue

        var chunks = new[]
        {
            PackChunk("STRT", strt.ToArray()),
            cVec4, cFloat, cColor, cSun, cBloom, cCin, cSet, cRoot,
            PackChunk("OBJT", objt.ToArray()),
        };
        var all = new List<byte>();
        all.AddRange(Encoding.ASCII.GetBytes("BETH"));
        all.AddRange(BitConverter.GetBytes(8u));
        all.AddRange(BitConverter.GetBytes(4u));
        all.AddRange(BitConverter.GetBytes((uint)chunks.Length));
        foreach (var c in chunks) all.AddRange(c);
        return all.ToArray();
    }

    public static int Run(string? workDir)
    {
        bool ownTemp = workDir == null;
        var dir = workDir ?? Path.Combine(Path.GetTempPath(), $"museum_light_selftest_{Guid.NewGuid():N}");
        Directory.CreateDirectory(dir);
        try
        {
            return RunInDir(dir);
        }
        finally
        {
            if (ownTemp && Directory.Exists(dir))
            {
                try { Directory.Delete(dir, recursive: true); } catch { }
            }
        }
    }

    private static int RunInDir(string dir)
    {
        var release = StarfieldRelease.Starfield;

        // 1. Write synthetic Starfield.esm master
        var sfKey = ModKey.FromNameAndExtension("SynthStarfield.esm");
        var sfMod = new StarfieldMod(sfKey, release);
        sfMod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;

        var donorLt = new LightingTemplate(new FormKey(sfKey, 0x810), release)
        {
            EditorID = "SynthDonorLT",
            AmbientColor = Color.FromArgb(0, 10, 10, 10),
            FogNear = 1f,
            FogFar = 50f,
            Unused = new MemorySlice<byte>(new byte[32]),
            DirectionalAmbientColors = new AmbientColors
            {
                DirectionalXPlus = Color.FromArgb(0, 255, 255, 255),
                DirectionalXMinus = Color.FromArgb(0, 255, 255, 255),
                DirectionalYPlus = Color.FromArgb(0, 255, 255, 255),
                DirectionalYMinus = Color.FromArgb(0, 255, 255, 255),
                DirectionalZPlus = Color.FromArgb(0, 255, 255, 255),
                DirectionalZMinus = Color.FromArgb(0, 255, 255, 255),
            },
        };
        sfMod.LightingTemplates.Add(donorLt);

        var donorIs = new ImageSpace(new FormKey(sfKey, 0x811), release)
        {
            EditorID = "SynthDonorIS",
            Reflection = new MemorySlice<byte>(MakeSyntheticImageSpaceRefl()),
        };
        sfMod.ImageSpaces.Add(donorIs);

        var donorOmni = new Light(new FormKey(sfKey, 0x812), release)
        {
            EditorID = "SynthDonorOmni",
            Time = -1,
            Radius = 2f,
            Color = Color.FromArgb(0, 255, 255, 255),
            Flags = (Light.Flag)1,
            Type = Light.LightType.Omnidirectional,
            PbrLuminousPowerLm = 2000,
        };
        sfMod.Lights.Add(donorOmni);

        var donorSpot = new Light(new FormKey(sfKey, 0x813), release)
        {
            EditorID = "SynthDonorSpot",
            Time = -1,
            Radius = 5f,
            Color = Color.FromArgb(0, 255, 255, 255),
            Flags = (Light.Flag)1,
            Type = Light.LightType.ShadowSpotlight,
            PbrLuminousPowerLm = 8000,
        };
        sfMod.Lights.Add(donorSpot);
        sfMod.ModHeader.Stats.NextFormID = 0x814;

        var sfPath = Path.Combine(dir, sfKey.FileName);
        sfMod.BeginWrite.ToPath(sfPath).WithNoLoadOrder().Write();

        // 2. Write synthetic Port master with one interior CELL
        var portKey = ModKey.FromNameAndExtension("SynthPort.esm");
        var portMod = new StarfieldMod(portKey, release);
        portMod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;
        var loc = new Location(new FormKey(portKey, 0x801), release) { EditorID = "SynthLoc" };
        portMod.Locations.Add(loc);
        var cell = new Cell(new FormKey(portKey, 0x802), release)
        {
            EditorID = "SynthInteriorCell",
            Flags = Cell.Flag.IsInteriorCell,
            EnvironmentMap = "Data\\Textures\\Cubemaps\\SynthCube.dds",
        };
        cell.Location.SetTo(loc.FormKey);
        cell.LightingTemplate.SetTo(donorLt.FormKey);
        cell.ImageSpace.SetTo(donorIs.FormKey);
        var blk = new CellBlock { BlockNumber = 2, GroupType = GroupTypeEnum.InteriorCellBlock };
        var sub = new CellSubBlock { BlockNumber = 0, GroupType = GroupTypeEnum.InteriorCellSubBlock };
        sub.Cells.Add(cell);
        blk.SubBlocks.Add(sub);
        portMod.Cells.Records.Add(blk);
        portMod.ModHeader.Stats.NextFormID = 0x803;

        var portPath = Path.Combine(dir, portKey.FileName);
        portMod.BeginWrite.ToPath(portPath)
            .WithLoadOrder(sfKey)
            .WithKnownMasters(new KeyedMasterStyle(sfKey, MasterStyle.Full))
            .WithExtraIncludedMasters(sfKey)
            .Write();

        // 3. Build synthetic spec
        var spec = new
        {
            lighting_template = new
            {
                edid = "Synth_Template",
                donor_formid = "0x00000810",
                ambient = new[] { 30, 40, 50, 0 },
                directional = new[] { 0, 0, 0, 0 },
                fog_near_color = new[] { 10, 20, 30, 0 },
                fog_near = 12.5f,
                fog_far = 80.0f,
                dir_rot_xy = 0,
                dir_rot_z = 90,
                dir_fade = 1.0f,
                fog_clip = 150.0f,
                fog_power = 0.85f,
                fog_far_color = new[] { 40, 50, 60, 0 },
                fog_max = 0.65f,
                light_fade_begin = 100.0f,
                light_fade_end = 120.0f,
                flags = 0x79Fu,
                near_height_mid = 0.0f,
                near_height_range = 100.0f,
                fog_color_high_near = new[] { 10, 20, 30, 0 },
                fog_color_high_far = new[] { 40, 50, 60, 0 },
                high_density_scale = 1.0f,
                fog_near_scale = 1.0f,
                fog_far_scale = 1.0f,
                fog_high_near_scale = 1.0f,
                fog_high_far_scale = 1.0f,
                dalc = new
                {
                    x_plus = new[] { 11, 12, 13, 0 },
                    x_minus = new[] { 14, 15, 16, 0 },
                    y_plus = new[] { 17, 18, 19, 0 },
                    y_minus = new[] { 20, 21, 22, 0 },
                    z_plus = new[] { 23, 24, 25, 0 },
                    z_minus = new[] { 26, 27, 28, 0 },
                },
            },
            image_space = new
            {
                edid = "Synth_ImageSpace",
                donor_formid = "0x00000811",
                refl_float_patches = new Dictionary<string, float>
                {
                    ["TESImageSpace.Settings.Cinematic.Brightness.Value"] = 1.25f,
                    ["TESImageSpace.Settings.Bloom.BloomScale.Value"] = 0.25f,
                    ["TESImageSpace.Settings.SunAndSky.SkyLightingMultiplier.Value"] = 0.0f,
                    ["TESImageSpace.Settings.Cinematic.TintColorValue.Value.x"] = 1.0f,
                },
            },
            cell_override = new
            {
                target_cell_local_id = "0x000802",
                ambient = new[] { 20, 25, 30, 0 },
                directional = new[] { 0, 0, 0, 0 },
                fog_near_color = new[] { 10, 20, 30, 0 },
                fog_near = 12.5f,
                fog_far = 80.0f,
                dir_rot_xy = 0,
                dir_rot_z = 90,
                dir_fade = 1.0f,
                fog_clip = 150.0f,
                fog_power = 0.85f,
                fog_far_color = new[] { 40, 50, 60, 0 },
                fog_max = 0.65f,
                light_fade_begin = 100.0f,
                light_fade_end = 120.0f,
                inherit_flags = 0x7FEu,
                near_height_mid = 0.0f,
                near_height_range = 100.0f,
                fog_color_high_near = new[] { 10, 20, 30, 0 },
                fog_color_high_far = new[] { 40, 50, 60, 0 },
                high_density_scale = 1.0f,
                fog_near_scale = 1.0f,
                fog_far_scale = 1.0f,
                fog_high_near_scale = 1.0f,
                fog_high_far_scale = 1.0f,
                far_height_mid = 0.0f,
                far_height_range = 100.0f,
                interior_type = 0,
            },
            light_bases = new object[]
            {
                new
                {
                    fo4_formid = "0x0000A001",
                    sf_edid = "Synth_LightOmni",
                    sf_donor_formid = "0x00000812",
                    time = -1, radius = 3.5f, color = new[] { 200, 180, 160 }, flags = 0x41u, type = 0,
                    falloff = 1.0f, fov = 90.0f, near_clip = 0.1f, flicker = new[] { 1.0f, 0.0f, 0.0f },
                    flicker_effect = 0, lumens = 4200u,
                    bounds = new[] { new[] { -0.1f, -0.1f, -0.1f }, new[] { 0.1f, 0.1f, 0.1f } },
                    random_anim_start = false,
                },
                new
                {
                    fo4_formid = "0x0000A002",
                    sf_edid = "Synth_LightSpot",
                    sf_donor_formid = "0x00000813",
                    time = -1, radius = 4.0f, color = new[] { 250, 240, 220 }, flags = 0x1u, type = 1,
                    falloff = 1.0f, fov = 60.0f, near_clip = 0.5f, flicker = new[] { 0.5f, 0.2f, 0.05f },
                    flicker_effect = 1, lumens = 9000u,
                    bounds = new[] { new[] { -0.1f, -0.1f, -0.1f }, new[] { 0.1f, 0.1f, 0.1f } },
                    random_anim_start = true,
                },
            },
            light_refs = new object[]
            {
                new
                {
                    fo4_formid = "0x0000B001", sf_base_edid = "Synth_LightOmni", persistent = true, disabled = false,
                    carried_flags = 0x100u, pos = new[] { 1.0f, 2.0f, 3.0f }, rot = new[] { 0.0f, 0.0f, 0.5f },
                    scale = 1.0f, radius_delta = -0.5f,
                    lighting = new { fov = 0.0f, fade = 0.75f, near_clip = 0.0f },
                    xesp = (object?)null,
                },
                new
                {
                    fo4_formid = "0x0000B002", sf_base_edid = "Synth_LightSpot", persistent = false, disabled = false,
                    carried_flags = 0u, pos = new[] { -2.0f, 4.0f, 3.5f }, rot = new[] { 0.2f, 0.0f, 1.0f },
                    scale = 1.0f, radius_delta = 0.25f,
                    lighting = new { fov = -15.0f, fade = 1.25f, near_clip = 0.1f },
                    xesp = new { parent_kind = "self_light", parent_fo4_formid = "0x0000B001", flags = 0u },
                },
                new
                {
                    fo4_formid = "0x0000B003", sf_base_edid = "Synth_LightOmni", persistent = false, disabled = true,
                    carried_flags = 0x10000u, pos = new[] { 0.0f, 0.0f, 2.0f }, rot = new[] { 0.0f, 0.0f, 0.0f },
                    scale = 1.0f, radius_delta = (float?)null, lighting = (object?)null, xesp = (object?)null,
                },
            },
        };

        var specPath = Path.Combine(dir, "synth_spec.json");
        File.WriteAllText(specPath, JsonSerializer.Serialize(spec, new JsonSerializerOptions { WriteIndented = true }));

        var outPath = Path.Combine(dir, "SynthLightOut.esm");
        var res = MuseumLightBuilder.Build(sfPath, portPath, specPath, outPath);

        // Read back through Mutagen and verify every section
        using var check = StarfieldMod.CreateFromBinaryOverlay(
            outPath, release, new BinaryReadParameters { MasterFlagsLookup = MuseumLightBuilder.MasterStyles(sfKey, portKey) });

        if (check.ModHeader.MasterReferences.Count != 2) throw new Exception("Expected 2 masters");
        if (check.LightingTemplates.Count != 1) throw new Exception("Expected 1 LGTM");
        if (check.ImageSpaces.Count != 1) throw new Exception("Expected 1 IMGS");
        if (check.Lights.Count != 2) throw new Exception("Expected 2 LIGH");

        var chkIs = check.ImageSpaces.First();
        var reflBytes = chkIs.Reflection!.Value.ToArray();
        var offsets = BethReflPatcher.IndexFloatFieldOffsets(reflBytes);
        float patchedBri = BitConverter.ToSingle(reflBytes.AsSpan(offsets["TESImageSpace.Settings.Cinematic.Brightness.Value"], 4));
        float patchedBloom = BitConverter.ToSingle(reflBytes.AsSpan(offsets["TESImageSpace.Settings.Bloom.BloomScale.Value"], 4));
        float preservedSky = BitConverter.ToSingle(reflBytes.AsSpan(offsets["TESImageSpace.Settings.SunAndSky.SkyLightingMultiplier.Value"], 4));
        float preservedTintX = BitConverter.ToSingle(reflBytes.AsSpan(offsets["TESImageSpace.Settings.Cinematic.TintColorValue.Value.x"], 4));
        if (Math.Abs(patchedBri - 1.25f) > 1e-5f) throw new Exception($"Brightness mismatch: {patchedBri}");
        if (Math.Abs(patchedBloom - 0.25f) > 1e-5f) throw new Exception($"BloomScale mismatch: {patchedBloom}");
        if (Math.Abs(preservedSky - 1.0f) > 1e-5f) throw new Exception($"SunAndSky not preserved: {preservedSky}");
        if (Math.Abs(preservedTintX - 0.501961f) > 1e-5f) throw new Exception($"TintColorValue.x not preserved: {preservedTintX}");

        var chkCell = check.Cells.Records.SelectMany(b => b.SubBlocks).SelectMany(s => s.Cells).Single();
        if (chkCell.FormKey != new FormKey(portKey, 0x802)) throw new Exception($"Wrong cell override key {chkCell.FormKey}");
        if (chkCell.EnvironmentMap != "Data\\Textures\\Cubemaps\\SynthCube.dds") throw new Exception("EnvironmentMap lost");
        if (chkCell.Lighting?.AmbientColor.R != 20 || chkCell.Lighting.Unknown1 != 0x7FE) throw new Exception("Cell XCLL mismatch");
        if (chkCell.Persistent.Count != 1 || chkCell.Temporary.Count != 2) throw new Exception("Placed ref bucket counts wrong");

        // Verify --use-donor-imgs variant
        var donorOutPath = Path.Combine(dir, "SynthDonorImgsOut.esm");
        var donorRes = MuseumLightBuilder.Build(sfPath, portPath, specPath, donorOutPath, useDonorImgs: true, lumenScale: 1.0f);
        using (var chkDonor = StarfieldMod.CreateFromBinaryOverlay(
            donorOutPath, release, new BinaryReadParameters { MasterFlagsLookup = MuseumLightBuilder.MasterStyles(sfKey, portKey) }))
        {
            if (chkDonor.ImageSpaces.Count != 0) throw new Exception("Expected 0 IMGS with --use-donor-imgs");
            var dc = chkDonor.Cells.Records.SelectMany(b => b.SubBlocks).SelectMany(s => s.Cells).Single();
            if (dc.ImageSpace.FormKey != donorIs.FormKey) throw new Exception($"Expected donor IMGS {donorIs.FormKey}, got {dc.ImageSpace.FormKey}");
            var donorLightIds = chkDonor.Lights.Select(l => l.FormKey.ID).OrderBy(x => x).ToArray();
            var baseLightIds = check.Lights.Select(l => l.FormKey.ID).OrderBy(x => x).ToArray();
            if (!donorLightIds.SequenceEqual(baseLightIds))
                throw new Exception("Donor-IMGS variant shifted LIGH FormIDs");
            var donorRefIds = dc.Persistent.Concat(dc.Temporary).Select(r => r.FormKey.ID).OrderBy(x => x).ToArray();
            var baseRefIds = chkCell.Persistent.Concat(chkCell.Temporary).Select(r => r.FormKey.ID).OrderBy(x => x).ToArray();
            if (!donorRefIds.SequenceEqual(baseRefIds))
                throw new Exception("Donor-IMGS variant shifted REFR FormIDs");
            if (chkDonor.Lights.First(l => l.EditorID == "Synth_LightOmni").PbrLuminousPowerLm != 4200u)
                throw new Exception("Donor-IMGS variant altered omni lumens");
        }

        // Verify --lumen-scale 0.25 variant
        var scaledOutPath = Path.Combine(dir, "SynthScaledOut.esm");
        var scaledRes = MuseumLightBuilder.Build(sfPath, portPath, specPath, scaledOutPath, useDonorImgs: false, lumenScale: 0.25f);
        using (var chkScaled = StarfieldMod.CreateFromBinaryOverlay(
            scaledOutPath, release, new BinaryReadParameters { MasterFlagsLookup = MuseumLightBuilder.MasterStyles(sfKey, portKey) }))
        {
            var omniLm = chkScaled.Lights.First(l => l.EditorID == "Synth_LightOmni").PbrLuminousPowerLm;
            var spotLm = chkScaled.Lights.First(l => l.EditorID == "Synth_LightSpot").PbrLuminousPowerLm;
            if (omniLm != 1050u || spotLm != 2250u) throw new Exception($"Scaled lumens mismatch: omni={omniLm}, spot={spotLm}");
        }

        // Verify --preserve-fo4-imgs variant (applies all spec REFL patches including SunAndSky and TintColorValue)
        var fo4ImgsPath = Path.Combine(dir, "SynthFo4ImgsOut.esm");
        var fo4ImgsRes = MuseumLightBuilder.Build(sfPath, portPath, specPath, fo4ImgsPath, useDonorImgs: false, lumenScale: 1.0f, preserveFo4Imgs: true);
        if (fo4ImgsRes.PreservedReflPatchCount != 0)
            throw new Exception($"Expected 0 preserved REFL patches with --preserve-fo4-imgs, got {fo4ImgsRes.PreservedReflPatchCount}");
        using (var chkFo4Is = StarfieldMod.CreateFromBinaryOverlay(
            fo4ImgsPath, release, new BinaryReadParameters { MasterFlagsLookup = MuseumLightBuilder.MasterStyles(sfKey, portKey) }))
        {
            var fo4Refl = chkFo4Is.ImageSpaces.First().Reflection!.Value.ToArray();
            var fo4Off = BethReflPatcher.IndexFloatFieldOffsets(fo4Refl);
            float skyVal = BitConverter.ToSingle(fo4Refl.AsSpan(fo4Off["TESImageSpace.Settings.SunAndSky.SkyLightingMultiplier.Value"], 4));
            float tintXVal = BitConverter.ToSingle(fo4Refl.AsSpan(fo4Off["TESImageSpace.Settings.Cinematic.TintColorValue.Value.x"], 4));
            if (Math.Abs(skyVal - 0.0f) > 1e-5f) throw new Exception($"Expected SkyLightingMultiplier 0.0 with --preserve-fo4-imgs, got {skyVal}");
            if (Math.Abs(tintXVal - 1.0f) > 1e-5f) throw new Exception($"Expected TintColorValue.x 1.0 with --preserve-fo4-imgs, got {tintXVal}");
        }

        // Verify scale-installed (all LIGH bases and --only-ligh-ids subset) preserves 100% of non-lumen bytes
        var scaleAllPath = Path.Combine(dir, "SynthScaleInstalledAll.esm");
        var scaleAllRes = EsmLumenScaler.ScaleInstalled(fo4ImgsPath, scaleAllPath, 0.25f);
        if (scaleAllRes.ScaledLighCount != 2)
            throw new Exception($"Expected 2 scaled LIGH in scale-installed all, got {scaleAllRes.ScaledLighCount}");
        byte[] baseBytes = File.ReadAllBytes(fo4ImgsPath);
        byte[] allScaledBytes = File.ReadAllBytes(scaleAllPath);
        if (baseBytes.Length != allScaledBytes.Length)
            throw new Exception("scale-installed altered file length");
        var allLumenBytes = new HashSet<int>(scaleAllRes.Slots.SelectMany(s => Enumerable.Range(s.LumenFileOffset, 4)));
        for (int i = 0; i < baseBytes.Length; i++)
        {
            if (baseBytes[i] != allScaledBytes[i] && !allLumenBytes.Contains(i))
                throw new Exception($"scale-installed modified non-lumen byte at {i}");
        }

        uint spotLocalId = check.Lights.First(l => l.EditorID == "Synth_LightSpot").FormKey.ID;
        var scaleOnePath = Path.Combine(dir, "SynthScaleInstalledSpotOnly.esm");
        var scaleOneRes = EsmLumenScaler.ScaleInstalled(fo4ImgsPath, scaleOnePath, 0.25f, new[] { spotLocalId });
        if (scaleOneRes.ScaledLighCount != 1)
            throw new Exception($"Expected 1 scaled LIGH in scale-installed subset, got {scaleOneRes.ScaledLighCount}");
        byte[] oneScaledBytes = File.ReadAllBytes(scaleOnePath);
        var spotSlot = scaleOneRes.Slots.Single(s => s.Targeted);
        if (spotSlot.BaseLumens != 9000u || spotSlot.NewLumens != 2250u)
            throw new Exception($"Unexpected spot lumens {spotSlot.BaseLumens} -> {spotSlot.NewLumens}");
        for (int i = 0; i < baseBytes.Length; i++)
        {
            bool inSpot = i >= spotSlot.LumenFileOffset && i < spotSlot.LumenFileOffset + 4;
            if (baseBytes[i] != oneScaledBytes[i] && !inSpot)
                throw new Exception($"scale-installed subset modified byte {i} outside targeted spot LIGH");
        }

        Console.WriteLine($"SELFTEST PASS: wrote {res.SizeBytes} B ({res.LightBaseCount} LIGH, {res.LightRefCount} REFR, XESP={res.XespWiredCount}, Brightness={patchedBri}, Bloom={patchedBloom}, SkyPreserved={preservedSky}, donorImgs={donorRes.UsedDonorImgs}, preserveFo4Imgs={fo4ImgsRes.PreservedFo4Imgs}, scaled0p25={scaledRes.LumenScale}, scaleInstalledAll={scaleAllRes.ScaledLighCount}, scaleInstalledSpot={scaleOneRes.ScaledLighCount})");
        return 0;
    }
}

public static class MuseumLightCli
{
    public static int Run(string[] args)
    {
        try
        {
            static string RequireValue(string[] a, ref int idx)
            {
                if (idx + 1 >= a.Length)
                    throw new RefusalException($"Missing value for {a[idx]}");
                return a[++idx];
            }

            if (args.Length > 0 && args[0] == "--selftest")
            {
                string? wd = null;
                for (int i = 1; i < args.Length; i++)
                {
                    if (args[i] == "--work-dir") wd = RequireValue(args, ref i);
                    else throw new RefusalException($"Unknown --selftest argument: {args[i]}");
                }
                return MuseumLightSelfTest.Run(wd);
            }

            if (args.Length > 0 && args[0] == "build")
            {
                string? sf = null, port = null, spec = null, outPath = null, formIds = null;
                bool useDonorImgs = false;
                bool preserveFo4Imgs = false;
                bool seenLumenScale = false;
                float lumenScale = 1.0f;
                for (int i = 1; i < args.Length; i++)
                {
                    if (args[i] == "--starfield") sf = RequireValue(args, ref i);
                    else if (args[i] == "--port") port = RequireValue(args, ref i);
                    else if (args[i] == "--spec") spec = RequireValue(args, ref i);
                    else if (args[i] == "--out") outPath = RequireValue(args, ref i);
                    else if (args[i] == "--formids") formIds = RequireValue(args, ref i);
                    else if (args[i] == "--use-donor-imgs") useDonorImgs = true;
                    else if (args[i] == "--preserve-fo4-imgs") preserveFo4Imgs = true;
                    else if (args[i] == "--lumen-scale")
                    {
                        if (seenLumenScale)
                            throw new RefusalException("Duplicate --lumen-scale argument");
                        string rawScale = RequireValue(args, ref i);
                        if (!float.TryParse(rawScale, NumberStyles.Float, CultureInfo.InvariantCulture, out lumenScale) || !float.IsFinite(lumenScale) || lumenScale <= 0f)
                            throw new RefusalException($"Invalid --lumen-scale '{rawScale}': must be a finite positive float");
                        seenLumenScale = true;
                    }
                    else throw new RefusalException($"Unknown argument: {args[i]}");
                }
                if (useDonorImgs && preserveFo4Imgs)
                    throw new RefusalException("Cannot combine --use-donor-imgs and --preserve-fo4-imgs");
                if (sf == null || port == null || spec == null || outPath == null)
                    throw new RefusalException("Required: build --starfield <path> --port <path> --spec <json> --out <esm>");

                var r = MuseumLightBuilder.Build(sf, port, spec, outPath, formIds, useDonorImgs, lumenScale, preserveFo4Imgs);
                Console.WriteLine($"OK wrote {r.OutputPath} ({r.SizeBytes:N0} B): LGTM={r.LgtmFormKey}, IMGS={r.ImgsFormKey} (donor={r.UsedDonorImgs}, preserveFo4Imgs={r.PreservedFo4Imgs}, preservedRefl={r.PreservedReflPatchCount}), lumenScale={r.LumenScale.ToString(CultureInfo.InvariantCulture)}, CELL={r.TargetCellFormKey}, LIGH={r.LightBaseCount}, REFR={r.LightRefCount} (pers={r.PersistentRefCount}, temp={r.TemporaryRefCount}, disabled={r.DisabledRefCount}, xesp={r.XespWiredCount})");
                return 0;
            }

            if (args.Length > 0 && args[0] == "scale-installed")
            {
                string? inPath = null, outPath = null;
                bool seenIn = false, seenOut = false, seenLumenScale = false, seenOnlyIds = false;
                float lumenScale = 1.0f;
                List<uint>? onlyLighIds = null;
                for (int i = 1; i < args.Length; i++)
                {
                    if (args[i] == "--in")
                    {
                        if (seenIn) throw new RefusalException("Duplicate --in argument");
                        inPath = RequireValue(args, ref i);
                        seenIn = true;
                    }
                    else if (args[i] == "--out")
                    {
                        if (seenOut) throw new RefusalException("Duplicate --out argument");
                        outPath = RequireValue(args, ref i);
                        seenOut = true;
                    }
                    else if (args[i] == "--lumen-scale")
                    {
                        if (seenLumenScale)
                            throw new RefusalException("Duplicate --lumen-scale argument");
                        string rawScale = RequireValue(args, ref i);
                        if (!float.TryParse(rawScale, NumberStyles.Float, CultureInfo.InvariantCulture, out lumenScale) || !float.IsFinite(lumenScale) || lumenScale <= 0f)
                            throw new RefusalException($"Invalid --lumen-scale '{rawScale}': must be a finite positive float");
                        seenLumenScale = true;
                    }
                    else if (args[i] == "--only-ligh-ids")
                    {
                        if (seenOnlyIds)
                            throw new RefusalException("Duplicate --only-ligh-ids argument");
                        onlyLighIds = EsmLumenScaler.ParseOnlyLighIdsCsv(RequireValue(args, ref i));
                        seenOnlyIds = true;
                    }
                    else throw new RefusalException($"Unknown argument: {args[i]}");
                }
                if (inPath == null || outPath == null || !seenLumenScale)
                    throw new RefusalException("Required: scale-installed --in <base.esm> --out <out.esm> --lumen-scale <float> [--only-ligh-ids <hex_csv>]");

                var sr = EsmLumenScaler.ScaleInstalled(inPath, outPath, lumenScale, onlyLighIds);
                Console.WriteLine($"OK scale-installed wrote {sr.OutputPath} ({sr.SizeBytes:N0} B): lumenScale={sr.LumenScale.ToString(CultureInfo.InvariantCulture)}, scaledLigh={sr.ScaledLighCount}/{sr.TotalLighCount}, changedBytes={sr.ChangedByteCount}, nonLumenByteDiffs=0");
                return 0;
            }

            Console.Error.WriteLine("Usage: MuseumLight build --starfield <esm> --port <esm> --spec <json> --out <esm> [--formids <json>] [--use-donor-imgs | --preserve-fo4-imgs] [--lumen-scale <float>] | MuseumLight scale-installed --in <base.esm> --out <out.esm> --lumen-scale <float> [--only-ligh-ids <hex_csv>] | MuseumLight --selftest [--work-dir <dir>]");
            return 2;
        }
        catch (RefusalException ex)
        {
            Console.Error.WriteLine($"REFUSED: {ex.Message}");
            return 1;
        }
    }
}

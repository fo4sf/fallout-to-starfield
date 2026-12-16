// Add-only interior & quest plugin builder (Mutagen.Bethesda.Starfield).
// Reads external JSON specs (--interiors-spec and optional --quest-spec) and writes a
// master-flagged Starfield plugin with Starfield.esm, the terrain core, and optional --extra-master plugins.
//
// Reuses BethReflPatcher and LGTM/IMGS/LIGH/XCLL conversion from MuseumLight (commit 9c669fac)
// and carries a byte-identical WRLD + persistent top CELL header copy from the terrain core (T1 guard).
//
// Usage:
//   ActOne build --starfield <Starfield.esm> --core <Core.esm> --b10-port <SourcePort.esm>
//                --interiors-spec <interiors.json> [--quest-spec <quest.json>]
//                [--raider-template-esm <ActorTemplate.esm>] [--extra-master <Extra.esm> ...]
//                --out <out.esm> [--formids <formids.json>]
//   ActOne --selftest [--work-dir <dir>]
using System.Drawing;
using System.Globalization;
using System.Text;
using System.Text.Json;
using Mutagen.Bethesda.Plugins;
using Mutagen.Bethesda.Plugins.Assets;
using Mutagen.Bethesda.Plugins.Binary.Parameters;
using Mutagen.Bethesda.Plugins.Records;
using Mutagen.Bethesda.Starfield;
using Mutagen.Bethesda.Starfield.Assets;
using Noggog;

return ActOneCli.Run(args);

public sealed class RefusalException : Exception
{
    public RefusalException(string message) : base(message) { }
}

// Reused from MuseumLight (commit 9c669fac): BETH v8 ImageSpace REFL float patcher.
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
                if ((cls.Flags & 0x4) != 0) return;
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
                    break;
                default:
                    throw new RefusalException($"Unsupported BETH primitive 0x{prim:X8} at {prefix}");
            }
        }

        Walk(rootClassOff, rootCls.Name);
        if (pos != objt.Length)
            throw new RefusalException($"OBJT walk consumed {pos} of {objt.Length} bytes");

        return floatOffsets;
    }

    public static byte[] PatchFloats(ReadOnlySpan<byte> originalRefl, IReadOnlyDictionary<string, float> patches)
    {
        var copy = originalRefl.ToArray();
        if (patches.Count == 0) return copy;

        var offsets = IndexFloatFieldOffsets(copy);
        foreach (var (fieldPath, val) in patches)
        {
            if (!float.IsFinite(val))
                throw new RefusalException($"Non-finite float patch value for {fieldPath}");
            if (!offsets.TryGetValue(fieldPath, out int absOff))
                throw new RefusalException($"REFL float field not found: {fieldPath}");
            BitConverter.TryWriteBytes(copy.AsSpan(absOff, 4), val);
        }
        return copy;
    }
}

public static class ActOneBuilder
{
    private const uint AllowedRefCarriedFlags = 0x100u | 0x10000u | 0x20000u;
    private const uint SfXMarkerLocalId = 0x00003Bu;
    private const uint SfHumanRaceLocalId = 0x00347Du;
    private const uint SfQuestTypeSideLocalId = 0x047600u;

    public sealed record BuildSummary(
        string OutputPath,
        long SizeBytes,
        int InteriorCellCount,
        int CopiedBaseCount,
        int CopiedRefCount,
        int LightBaseCount,
        int LightRefCount,
        int ExteriorDoorCount,
        bool HasQuest,
        int QuestStageCount,
        int QuestObjectiveCount,
        int QuestAliasCount,
        int QuestNpcCount,
        int QuestActorCount,
        int InteriorActorCount = 0,
        int QuestLogConditionCount = 0);

    public static uint ParseHexU32(string s)
    {
        var t = s.Trim();
        if (t.StartsWith("0x", StringComparison.OrdinalIgnoreCase)) t = t[2..];
        if (!uint.TryParse(t, NumberStyles.HexNumber, CultureInfo.InvariantCulture, out uint v))
            throw new RefusalException($"Invalid hex uint32: '{s}'");
        return v;
    }

    public static Guid WwiseGuidToStarfieldSoundGuid(string wwiseGuid)
    {
        Span<byte> bigEndian = stackalloc byte[16];
        if (!Guid.TryParse(wwiseGuid, out var g) || !g.TryWriteBytes(bigEndian, bigEndian: true, out _))
            throw new RefusalException($"Invalid Wwise GUID: '{wwiseGuid}'");
        bigEndian[..8].Reverse();
        bigEndian[8..16].Reverse();
        return new Guid(bigEndian);
    }

    private static uint ParseLocalId(JsonElement el, string prop)
    {
        var v = el.GetProperty(prop);
        uint raw = v.ValueKind == JsonValueKind.Number ? v.GetUInt32() : ParseHexU32(v.GetString()!);
        return raw & 0xFFFFFFu;
    }

    private static uint? TryParseLocalId(JsonElement el, string prop)
    {
        if (!el.TryGetProperty(prop, out var v) || v.ValueKind == JsonValueKind.Null) return null;
        if (v.ValueKind == JsonValueKind.String && string.IsNullOrWhiteSpace(v.GetString())) return null;
        uint raw = v.ValueKind == JsonValueKind.Number ? v.GetUInt32() : ParseHexU32(v.GetString()!);
        return raw == 0 ? null : (raw & 0xFFFFFFu);
    }

    private static Color ReadRgba(JsonElement el)
    {
        var arr = el.EnumerateArray().Select(x => x.GetInt32()).ToArray();
        if (arr.Length < 3 || arr.Any(c => c < 0 || c > 255))
            throw new RefusalException("Invalid RGBA color array");
        return Color.FromArgb(0, arr[0], arr[1], arr[2]);
    }

    private static void WriteRgba(Span<byte> dst, JsonElement el)
    {
        var c = ReadRgba(el);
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

    private static P3Float ReadVec3(JsonElement arrEl, string label)
    {
        var vals = arrEl.EnumerateArray().Select(x => x.GetSingle()).ToArray();
        if (vals.Length != 3 || vals.Any(v => !float.IsFinite(v)))
            throw new RefusalException($"Invalid vec3 for {label}");
        return new P3Float(vals[0], vals[1], vals[2]);
    }

    public static Cache<IModMasterStyledGetter, ModKey> MasterStyles(params ModKey[] fullMasters)
    {
        var c = new Cache<IModMasterStyledGetter, ModKey>(x => x.ModKey);
        foreach (var m in fullMasters)
            c.Set(new KeyedMasterStyle(m, MasterStyle.Full));
        return c;
    }

    private static void AddCellToMod(StarfieldMod mod, Cell cell)
    {
        uint localId = cell.FormKey.ID;
        int blkNum = (int)(localId % 10);
        int subNum = (int)((localId / 10) % 10);
        var blk = mod.Cells.Records.FirstOrDefault(b => b.BlockNumber == blkNum);
        if (blk == null)
        {
            blk = new CellBlock { BlockNumber = blkNum, GroupType = GroupTypeEnum.InteriorCellBlock };
            mod.Cells.Records.Add(blk);
        }
        var sub = blk.SubBlocks.FirstOrDefault(s => s.BlockNumber == subNum);
        if (sub == null)
        {
            sub = new CellSubBlock { BlockNumber = subNum, GroupType = GroupTypeEnum.InteriorCellSubBlock };
            blk.SubBlocks.Add(sub);
        }
        sub.Cells.Add(cell);
    }

    private static Dictionary<uint, ICellGetter> IndexInteriorCells(IStarfieldModGetter src)
    {
        var map = new Dictionary<uint, ICellGetter>();
        foreach (var blk in src.Cells.Records)
            foreach (var sub in blk.SubBlocks)
                foreach (var c in sub.Cells)
                    map[c.FormKey.ID] = c;
        return map;
    }

    private static LightingTemplate BuildLgtm(
        IStarfieldModGetter sf,
        ModKey outModKey,
        JsonElement ltSpec,
        HashSet<uint> usedIds,
        Dictionary<string, uint> formIds)
    {
        uint localId = ParseLocalId(ltSpec, "local_id");
        ReserveId(usedIds, localId, "LGTM");
        uint donorId = ParseLocalId(ltSpec, "donor_formid");
        var ltDonor = sf.LightingTemplates.FirstOrDefault(x => x.FormKey.ID == donorId)
            ?? throw new RefusalException($"Donor LGTM 0x{donorId:X6} not found");

        var lgtm = (LightingTemplate)ltDonor.Duplicate(new FormKey(outModKey, localId));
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

        // Mutagen 0.55.0-alpha.67 LGTM DATA offset alignment (MuseumLight commit 9c669fac).
        var unusedBytes = new byte[32];
        if (lgtm.Unused.Length == 32)
            lgtm.Unused.Span.CopyTo(unusedBytes);
        WriteRgba(unusedBytes.AsSpan(0, 4), ltSpec.GetProperty("fog_far_color"));
        BitConverter.TryWriteBytes(unusedBytes.AsSpan(4, 4), ReadFinite(ltSpec, "fog_max"));
        BitConverter.TryWriteBytes(unusedBytes.AsSpan(8, 4), ReadFinite(ltSpec, "light_fade_begin"));
        BitConverter.TryWriteBytes(unusedBytes.AsSpan(12, 4), ReadFinite(ltSpec, "light_fade_end"));
        BitConverter.TryWriteBytes(unusedBytes.AsSpan(16, 4), ltSpec.GetProperty("flags").GetUInt32());
        BitConverter.TryWriteBytes(unusedBytes.AsSpan(20, 4), ReadFinite(ltSpec, "near_height_mid"));
        BitConverter.TryWriteBytes(unusedBytes.AsSpan(24, 4), ReadFinite(ltSpec, "near_height_range"));
        WriteRgba(unusedBytes.AsSpan(28, 4), ltSpec.GetProperty("fog_color_high_near"));
        lgtm.Unused = new MemorySlice<byte>(unusedBytes);

        lgtm.FogFarColor = ReadRgba(ltSpec.GetProperty("fog_color_high_far"));
        lgtm.FogMax = ReadFinite(ltSpec, "high_density_scale");
        lgtm.LightFadeStartDistance = ReadFinite(ltSpec, "fog_near_scale");
        lgtm.LightFadeEndDistance = ReadFinite(ltSpec, "fog_far_scale");
        lgtm.Unknown = BitConverter.SingleToInt32Bits(ReadFinite(ltSpec, "fog_high_near_scale"));
        lgtm.NearHeightMid = ReadFinite(ltSpec, "fog_high_far_scale");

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
        formIds[$"LGTM:{lgtm.EditorID}"] = localId;
        return lgtm;
    }

    private static ImageSpace BuildImgs(
        IStarfieldModGetter sf,
        ModKey outModKey,
        JsonElement isSpec,
        HashSet<uint> usedIds,
        Dictionary<string, uint> formIds)
    {
        uint localId = ParseLocalId(isSpec, "local_id");
        ReserveId(usedIds, localId, "IMGS");
        uint donorId = ParseLocalId(isSpec, "donor_formid");
        var isDonor = sf.ImageSpaces.FirstOrDefault(x => x.FormKey.ID == donorId)
            ?? throw new RefusalException($"Donor IMGS 0x{donorId:X6} not found");

        var imgs = (ImageSpace)isDonor.Duplicate(new FormKey(outModKey, localId));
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
                    throw new RefusalException($"Donor IMGS 0x{donorId:X6} has no REFL subrecord");
                imgs.Reflection = new MemorySlice<byte>(BethReflPatcher.PatchFloats(reflSlice.Span, patchDict));
            }
        }
        formIds[$"IMGS:{imgs.EditorID}"] = localId;
        return imgs;
    }

    private static void ReserveId(HashSet<uint> usedIds, uint localId, string tag)
    {
        if (localId == 0)
            throw new RefusalException($"Zero local FormID disallowed for {tag}");
        if (!usedIds.Add(localId))
            throw new RefusalException($"Duplicate local FormID 0x{localId:X6} for {tag}");
    }

    private static FormKey ResolveKindAndId(
        string kind,
        uint localId,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        IReadOnlyDictionary<string, ModKey>? extraMastersByName = null,
        string? masterName = null)
    {
        return kind switch
        {
            "own" => new FormKey(outModKey, localId),
            "starfield" => new FormKey(sfModKey, localId),
            "core" => new FormKey(coreModKey, localId),
            "extra_master" => ResolveExtraMasterFormKey(localId, extraMastersByName, masterName),
            _ => throw new RefusalException($"Unknown FormKey kind '{kind}'"),
        };
    }

    private static FormKey ResolveExtraMasterFormKey(
        uint localId,
        IReadOnlyDictionary<string, ModKey>? extraMastersByName,
        string? masterName)
    {
        if (extraMastersByName == null || extraMastersByName.Count == 0)
            throw new RefusalException($"extra_master reference 0x{localId:X6} requires at least one --extra-master");
        if (!string.IsNullOrWhiteSpace(masterName))
        {
            if (extraMastersByName.TryGetValue(masterName.Trim(), out var mk))
                return new FormKey(mk, localId);
            throw new RefusalException($"Unknown extra_master '{masterName}' for 0x{localId:X6}");
        }
        if (extraMastersByName.Count == 1)
            return new FormKey(extraMastersByName.Values.First(), localId);
        throw new RefusalException($"Multiple --extra-master plugins loaded; specify 'master' for 0x{localId:X6}");
    }

    private static ulong ParseHexOrUInt64(JsonElement el, string prop, ulong defaultValue = 0ul)
    {
        if (!el.TryGetProperty(prop, out var v) || v.ValueKind == JsonValueKind.Null)
            return defaultValue;
        if (v.ValueKind == JsonValueKind.Number)
            return v.GetUInt64();
        var t = (v.GetString() ?? "").Trim();
        if (string.IsNullOrEmpty(t))
            return defaultValue;
        if (t.StartsWith("0x", StringComparison.OrdinalIgnoreCase))
            t = t[2..];
        if (!ulong.TryParse(t, NumberStyles.HexNumber, CultureInfo.InvariantCulture, out ulong parsed))
            throw new RefusalException($"Invalid hex uint64 '{v.GetString()}' for {prop}");
        return parsed;
    }

    private static void BuildClassesFromArray(
        StarfieldMod mod,
        IStarfieldModGetter sf,
        JsonElement classesEl,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        HashSet<uint> usedIds,
        HashSet<uint> ownClassIds,
        Dictionary<string, uint> formIds)
    {
        var release = StarfieldRelease.Starfield;
        var sfClassesById = sf.Classes.ToDictionary(c => c.FormKey.ID);
        foreach (var cEl in classesEl.EnumerateArray())
        {
            uint cid = ParseLocalId(cEl, "local_id");
            ReserveId(usedIds, cid, "CLAS");
            string cedid = cEl.GetProperty("edid").GetString()
                ?? throw new RefusalException("classes[].edid missing");
            uint? donorId = TryParseLocalId(cEl, "donor_formid");
            Class cls;
            if (donorId.HasValue && sfClassesById.TryGetValue(donorId.Value, out var donorCls))
                cls = (Class)donorCls.Duplicate(new FormKey(outModKey, cid));
            else
                cls = new Class(new FormKey(outModKey, cid), release);

            cls.EditorID = cedid;
            if (cEl.TryGetProperty("full_name", out var fnEl) && fnEl.ValueKind == JsonValueKind.String)
                cls.Name = fnEl.GetString();
            if (cEl.TryGetProperty("description", out var dsEl) && dsEl.ValueKind == JsonValueKind.String)
                cls.Description = dsEl.GetString() ?? "";
            if (cEl.TryGetProperty("clear_properties", out var cpEl) && cpEl.ValueKind == JsonValueKind.True)
                cls.Properties?.Clear();
            if (cEl.TryGetProperty("properties", out var propsEl) && propsEl.ValueKind == JsonValueKind.Array)
            {
                cls.Properties ??= new ExtendedList<ObjectProperty>();
                foreach (var pEl in propsEl.EnumerateArray())
                {
                    string pKind = pEl.TryGetProperty("kind", out var kEl) && kEl.ValueKind == JsonValueKind.String
                        ? kEl.GetString()!
                        : "starfield";
                    uint pLid = ParseLocalId(pEl, "local_id");
                    float pVal = ReadFinite(pEl, "value");
                    var avKey = ResolveKindAndId(pKind, pLid, sfModKey, coreModKey, outModKey);
                    var existing = cls.Properties.FirstOrDefault(p => p.ActorValue.FormKey == avKey);
                    if (existing != null)
                    {
                        existing.Value = pVal;
                    }
                    else
                    {
                        cls.Properties.Add(new ObjectProperty
                        {
                            ActorValue = new FormLink<IActorValueInformationGetter>(avKey),
                            Value = pVal,
                        });
                    }
                }
            }

            mod.Classes.Add(cls);
            ownClassIds.Add(cid);
            formIds[$"CLAS:{cedid}"] = cid;
        }
    }

    // Mutagen 0.55.0-alpha.67 maps CombatStyle IEEE-754 float fields as Percent(FloatIntegerType.UInt).
    // Encoding raw float32 bits divided by uint.MaxValue preserves exact IEEE-754 float bytes on disk.
    public static Percent FloatToCstyPercent(float value)
    {
        if (!float.IsFinite(value))
            throw new RefusalException($"Non-finite CombatStyle float value: {value}");
        uint bits = BitConverter.SingleToUInt32Bits(value);
        return new Percent((double)bits / uint.MaxValue);
    }

    public static float CstyPercentToFloat(Percent p)
    {
        uint bits = checked((uint)Math.Round(p.Value * uint.MaxValue));
        return BitConverter.UInt32BitsToSingle(bits);
    }

    private static void BuildKeywordsFromArray(
        StarfieldMod mod,
        JsonElement keywordsEl,
        ModKey outModKey,
        HashSet<uint> usedIds,
        HashSet<uint> ownKeywordIds,
        Dictionary<string, uint> formIds)
    {
        var release = StarfieldRelease.Starfield;
        foreach (var kEl in keywordsEl.EnumerateArray())
        {
            uint kid = ParseLocalId(kEl, "local_id");
            ReserveId(usedIds, kid, "KYWD");
            string kedid = kEl.GetProperty("edid").GetString()
                ?? throw new RefusalException("keywords[].edid missing");
            var kw = new Keyword(new FormKey(outModKey, kid), release)
            {
                EditorID = kedid,
                FormVersion = 581,
            };
            if (kEl.TryGetProperty("name", out var nmEl) && nmEl.ValueKind == JsonValueKind.String)
                kw.Name = nmEl.GetString();
            if (kEl.TryGetProperty("notes", out var ntEl) && ntEl.ValueKind == JsonValueKind.String)
                kw.Notes = ntEl.GetString();
            if (kEl.TryGetProperty("type", out var tpEl) && tpEl.ValueKind == JsonValueKind.Number)
                kw.Type = (Keyword.TypeEnum)tpEl.GetInt32();
            if (kEl.TryGetProperty("color", out var clEl) && clEl.ValueKind == JsonValueKind.Array)
                kw.Color = ReadRgba(clEl);
            mod.Keywords.Add(kw);
            ownKeywordIds.Add(kid);
            formIds[$"KYWD:{kedid}"] = kid;
        }
    }

    private static void BuildCombatStylesFromArray(
        StarfieldMod mod,
        IStarfieldModGetter sf,
        JsonElement cstyEl,
        ModKey outModKey,
        HashSet<uint> usedIds,
        HashSet<uint> ownCombatStyleIds,
        Dictionary<string, uint> formIds)
    {
        var release = StarfieldRelease.Starfield;
        var sfCstyById = sf.CombatStyles.ToDictionary(c => c.FormKey.ID);
        foreach (var cEl in cstyEl.EnumerateArray())
        {
            uint cid = ParseLocalId(cEl, "local_id");
            ReserveId(usedIds, cid, "CSTY");
            string cedid = cEl.GetProperty("edid").GetString()
                ?? throw new RefusalException("combat_styles[].edid missing");
            uint? donorId = TryParseLocalId(cEl, "donor_formid");
            CombatStyle cs;
            if (donorId.HasValue)
            {
                if (!sfCstyById.TryGetValue(donorId.Value, out var donorCs))
                    throw new RefusalException($"Donor CSTY 0x{donorId.Value:X6} not found");
                cs = (CombatStyle)donorCs.Duplicate(new FormKey(outModKey, cid));
            }
            else
            {
                cs = new CombatStyle(new FormKey(outModKey, cid), release) { FormVersion = 581 };
            }

            cs.EditorID = cedid;
            cs.TemplateDefaultCombatStyle.Clear();
            cs.Templates = null;

            if (cEl.TryGetProperty("flags", out var flEl) && flEl.ValueKind == JsonValueKind.Number)
                cs.Flags = (CombatStyle.Flag)flEl.GetUInt32();

            static void SetPct(JsonElement el, string key, Action<Percent> setter)
            {
                if (el.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.Number)
                    setter(FloatToCstyPercent(v.GetSingle()));
            }
            static void SetFlt(JsonElement el, string key, Action<float> setter)
            {
                if (el.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.Number)
                {
                    float f = v.GetSingle();
                    if (!float.IsFinite(f)) throw new RefusalException($"Non-finite CombatStyle field '{key}'");
                    setter(f);
                }
            }

            SetPct(cEl, "offensive_mult", v => cs.OffensiveMult = v);
            SetPct(cEl, "defensive_mult", v => cs.DefensiveMult = v);
            SetPct(cEl, "group_offensive_mult", v => cs.GroupOffensiveMult = v);
            SetFlt(cEl, "equip_score_melee", v => cs.EquipmentScoreMultMelee = v);
            SetFlt(cEl, "equip_score_magic", v => cs.EquipmentScoreMultMagic = v);
            SetFlt(cEl, "equip_score_ranged", v => cs.EquipmentScoreMultRanged = v);
            SetFlt(cEl, "equip_score_shout", v => cs.EquipmentScoreMultShout = v);
            SetFlt(cEl, "equip_score_unarmed", v => cs.EquipmentScoreMultUnarmed = v);
            SetFlt(cEl, "equip_score_staff", v => cs.EquipmentScoreMultStaff = v);
            SetPct(cEl, "avoid_threat_chance", v => cs.AvoidThreatChance = v);
            SetPct(cEl, "dodge_threat_chance", v => cs.DodgeThreadChance = v);
            SetPct(cEl, "evade_threat_chance", v => cs.EvadeThreatChance = v);

            SetFlt(cEl, "melee_attack_staggered_mult", v => cs.MeleeAttackStaggeredMult = v);
            SetFlt(cEl, "melee_power_attack_staggered_mult", v => cs.MeleePowerAttackStaggeredMult = v);
            SetFlt(cEl, "melee_power_attack_blocking_mult", v => cs.MeleePowerAttackBlockingMult = v);
            SetFlt(cEl, "melee_bash_mult", v => cs.MeleeBashMult = v);
            SetFlt(cEl, "melee_bash_recoil_mult", v => cs.MeleeBashRecoilMult = v);
            SetFlt(cEl, "melee_bash_attack_mult", v => cs.MeleeBashAttackMult = v);
            SetFlt(cEl, "melee_bash_power_attack_mult", v => cs.MeleeBashPowerAttackMult = v);
            SetFlt(cEl, "melee_special_attack_mult", v => cs.MeleeSpecialAttackMult = v);
            SetFlt(cEl, "melee_block_when_staggered_mult", v => cs.MeleeBlockWhenStaggeredMult = v);
            SetFlt(cEl, "melee_attack_when_staggered_mult", v => cs.MeleeAttackWhenStaggeredMult = v);

            SetPct(cEl, "ranged_accuracy_mult", v => cs.RangedAccuracyMult = v);

            SetPct(cEl, "close_range_dueling_circle_mult", v => cs.CloseRangeDuelingCircleMult = v);
            SetPct(cEl, "close_range_dueling_fallback_mult", v => cs.CloseRangeDuelingFallbackMult = v);
            SetPct(cEl, "close_range_flank_distance", v => cs.CloseRangeFlankDistance = v);
            SetPct(cEl, "close_range_flanking_stalk_time", v => cs.CloseRangeFlankingStalkTime = v);
            SetPct(cEl, "close_range_charge_distance", v => cs.CloseRangeChargeDistance = v);
            SetPct(cEl, "close_range_charging_throw_prob", v => cs.CloseRangeChargingThrowProbability = v);
            SetPct(cEl, "close_range_charging_sprint_prob", v => cs.CloseRangeChargingSprintFastProbability = v);
            SetPct(cEl, "close_range_charging_sideswipe_prob", v => cs.CloseRangeChargingSideswipeProbability = v);
            SetPct(cEl, "close_range_charging_disengage_prob", v => cs.CloseRangeChargingDisengageProbability = v);
            if (cEl.TryGetProperty("close_range_charging_throw_max_targets", out var mtEl) && mtEl.ValueKind == JsonValueKind.Number)
                cs.CloseRangeChargingThrowMaxTargets = mtEl.GetUInt32();
            SetPct(cEl, "close_range_flanking_variance", v => cs.CloseRangeFlankingVariance = v);

            SetPct(cEl, "long_range_strafe_mult", v => cs.LongRangeStrafeMult = v);
            SetPct(cEl, "long_range_adjust_range_mult", v => cs.LongRangeAdjustRangeMult = v);
            SetPct(cEl, "long_range_crouch_mult", v => cs.LongRangeCrouchMult = v);
            SetPct(cEl, "long_range_wait_mult", v => cs.LongRangeWaitMult = v);
            SetPct(cEl, "long_range_range_mult", v => cs.LongRangeRangeMult = v);

            SetPct(cEl, "cover_search_distance_mult", v => cs.CoverSearchDistanceMult = v);

            SetPct(cEl, "flight_hover_chance", v => cs.FlightHoverChance = v);
            SetPct(cEl, "flight_dive_bomb_chance", v => cs.FlightDiveBombChance = v);
            SetPct(cEl, "flight_ground_attack_chance", v => cs.FlightGroundAttackChance = v);
            SetPct(cEl, "flight_hover_time", v => cs.FlightHoverTime = v);
            SetPct(cEl, "flight_ground_attack_time", v => cs.FlightGroundAttackTime = v);
            SetPct(cEl, "flight_perch_attack_chance", v => cs.FlightPerchAttackChance = v);
            SetPct(cEl, "flight_perch_attack_time", v => cs.FlightPerchAttackTime = v);
            SetPct(cEl, "flight_flying_attack_chance", v => cs.FlightFlyingAttackChance = v);

            mod.CombatStyles.Add(cs);
            ownCombatStyleIds.Add(cid);
            formIds[$"CSTY:{cedid}"] = cid;
        }
    }

    private static FormKey ResolveOptionalKeyword(
        JsonElement el,
        string kindProp,
        string idProp,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        IReadOnlySet<uint> ownKeywordIds,
        string context)
    {
        string kwKind = el.TryGetProperty(kindProp, out var kkEl) && kkEl.ValueKind == JsonValueKind.String
            ? kkEl.GetString()!
            : "none";
        if (kwKind == "none" || string.IsNullOrWhiteSpace(kwKind))
            return FormKey.Null;
        uint? kwLid = TryParseLocalId(el, idProp);
        if (!kwLid.HasValue)
            return FormKey.Null;
        if (kwKind == "own" && !ownKeywordIds.Contains(kwLid.Value))
            throw new RefusalException($"{context} references unknown own KYWD 0x{kwLid.Value:X6}");
        return ResolveKindAndId(kwKind, kwLid.Value, sfModKey, coreModKey, outModKey);
    }

    private static void BuildPackagesFromArray(
        StarfieldMod mod,
        IStarfieldModGetter sf,
        JsonElement pkgsEl,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        HashSet<uint> usedIds,
        IReadOnlySet<uint> ownKeywordIds,
        IReadOnlySet<uint> ownCombatStyleIds,
        HashSet<uint> ownPackageIds,
        Dictionary<string, uint> formIds)
    {
        var sfPkgsById = sf.Packages.ToDictionary(p => p.FormKey.ID);
        foreach (var pEl in pkgsEl.EnumerateArray())
        {
            uint pid = ParseLocalId(pEl, "local_id");
            ReserveId(usedIds, pid, "PACK");
            string pedid = pEl.GetProperty("edid").GetString()
                ?? throw new RefusalException("packages[].edid missing");
            uint donorId = ParseLocalId(pEl, "donor_formid");
            if (!sfPkgsById.TryGetValue(donorId, out var donorPkg))
                throw new RefusalException($"Donor PACK 0x{donorId:X6} not found");

            var pkg = (Package)donorPkg.Duplicate(new FormKey(outModKey, pid));
            pkg.EditorID = pedid;
            pkg.FormVersion = 581;
            pkg.VirtualMachineAdapter = null;
            pkg.OwnerQuest.Clear();

            if (pEl.TryGetProperty("flags", out var flExact) && flExact.ValueKind == JsonValueKind.Number)
                pkg.Flags = (Package.Flag)flExact.GetUInt32();
            if (pEl.TryGetProperty("flags_set", out var flSet) && flSet.ValueKind == JsonValueKind.Number)
                pkg.Flags |= (Package.Flag)flSet.GetUInt32();
            if (pEl.TryGetProperty("flags_clear", out var flClr) && flClr.ValueKind == JsonValueKind.Number)
                pkg.Flags &= ~(Package.Flag)flClr.GetUInt32();

            if (pEl.TryGetProperty("combat_style", out var csEl))
            {
                if (csEl.ValueKind == JsonValueKind.Null)
                    pkg.CombatStyle.Clear();
                else if (csEl.ValueKind == JsonValueKind.Object)
                {
                    string csKind = csEl.TryGetProperty("kind", out var kEl) && kEl.ValueKind == JsonValueKind.String
                        ? kEl.GetString()!
                        : "own";
                    uint csLid = ParseLocalId(csEl, "local_id");
                    if (csKind == "own" && !ownCombatStyleIds.Contains(csLid))
                        throw new RefusalException($"PACK {pedid} references unknown own CSTY 0x{csLid:X6}");
                    pkg.CombatStyle.SetTo(ResolveKindAndId(csKind, csLid, sfModKey, coreModKey, outModKey));
                }
            }

            if (pEl.TryGetProperty("clear_conditions", out var ccEl) && ccEl.ValueKind == JsonValueKind.True)
                pkg.Conditions.Clear();

            if (pEl.TryGetProperty("has_linked_ref_conditions", out var hlrArr) && hlrArr.ValueKind == JsonValueKind.Array)
            {
                foreach (var cEl in hlrArr.EnumerateArray())
                {
                    var kwFk = ResolveOptionalKeyword(
                        cEl, "keyword_kind", "keyword_local_id",
                        sfModKey, coreModKey, outModKey, ownKeywordIds, $"PACK {pedid} HasLinkedRef");
                    string opStr = cEl.TryGetProperty("operator", out var opEl) && opEl.ValueKind == JsonValueKind.String
                        ? opEl.GetString()!
                        : "==";
                    float cmpVal = cEl.TryGetProperty("value", out var valEl) && valEl.ValueKind == JsonValueKind.Number
                        ? valEl.GetSingle()
                        : 1.0f;
                    Condition.Flag cFlags = 0;
                    if (cEl.TryGetProperty("or", out var orEl) && orEl.ValueKind == JsonValueKind.True)
                        cFlags |= Condition.Flag.OR;
                    var condData = new HasLinkedRefConditionData { RunOnType = Condition.RunOnType.Subject };
                    condData.FirstParameter.Link.SetTo(kwFk);
                    pkg.Conditions.Add(new ConditionFloat
                    {
                        CompareOperator = ParseCompareOperator(opStr),
                        Flags = cFlags,
                        ComparisonValue = cmpVal,
                        Data = condData,
                    });
                }
            }

            if (pEl.TryGetProperty("rebind_target_data", out var rtArr) && rtArr.ValueKind == JsonValueKind.Array)
            {
                foreach (var rtEl in rtArr.EnumerateArray())
                {
                    sbyte slot = checked((sbyte)rtEl.GetProperty("slot").GetInt32());
                    var kwFk = ResolveOptionalKeyword(
                        rtEl, "keyword_kind", "keyword_local_id",
                        sfModKey, coreModKey, outModKey, ownKeywordIds, $"PACK {pedid} Data[{slot}]");
                    if (!pkg.Data.TryGetValue(slot, out var rawData) || rawData is not PackageDataTarget pdt)
                        throw new RefusalException($"PACK {pedid} donor 0x{donorId:X6} has no PackageDataTarget at slot {slot}");
                    int cntOrDist = rtEl.TryGetProperty("count_or_distance", out var cdEl) && cdEl.ValueKind == JsonValueKind.Number
                        ? cdEl.GetInt32()
                        : (pdt.Target is PackageTargetLinkedReference existingLr ? existingLr.CountOrDistance : 0);
                    pdt.Target = new PackageTargetLinkedReference
                    {
                        Keyword = new FormLink<IKeywordGetter>(kwFk),
                        CountOrDistance = cntOrDist,
                    };
                }
            }

            if (pEl.TryGetProperty("rebind_location_data", out var rlArr) && rlArr.ValueKind == JsonValueKind.Array)
            {
                foreach (var rlEl in rlArr.EnumerateArray())
                {
                    sbyte slot = checked((sbyte)rlEl.GetProperty("slot").GetInt32());
                    var kwFk = ResolveOptionalKeyword(
                        rlEl, "keyword_kind", "keyword_local_id",
                        sfModKey, coreModKey, outModKey, ownKeywordIds, $"PACK {pedid} Location[{slot}]");
                    if (!pkg.Data.TryGetValue(slot, out var rawData) || rawData is not PackageDataLocation pdl)
                        throw new RefusalException($"PACK {pedid} donor 0x{donorId:X6} has no PackageDataLocation at slot {slot}");
                    pdl.Location.Target = new LocationKeyword
                    {
                        Link = new FormLink<IKeywordGetter>(kwFk),
                    };
                    if (rlEl.TryGetProperty("radius", out var radEl) && radEl.ValueKind == JsonValueKind.Number)
                    {
                        float rad = radEl.GetSingle();
                        if (!float.IsFinite(rad) || rad < 0f)
                            throw new RefusalException($"PACK {pedid} invalid location radius {rad}");
                        pdl.Location.Radius = BitConverter.SingleToUInt32Bits(rad);
                    }
                }
            }

            mod.Packages.Add(pkg);
            ownPackageIds.Add(pid);
            formIds[$"PACK:{pedid}"] = pid;
        }
    }

    private static void BuildFormListsFromArray(
        StarfieldMod mod,
        JsonElement flistsEl,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        HashSet<uint> usedIds,
        HashSet<uint> ownFormListIds,
        Dictionary<string, uint> formIds,
        IReadOnlyDictionary<string, ModKey>? extraMastersByName = null)
    {
        var release = StarfieldRelease.Starfield;
        var specs = new List<(FormList Rec, JsonElement Spec)>();
        foreach (var flEl in flistsEl.EnumerateArray())
        {
            uint fid = ParseLocalId(flEl, "local_id");
            ReserveId(usedIds, fid, "FLST");
            string fedid = flEl.GetProperty("edid").GetString()
                ?? throw new RefusalException("form_lists[].edid missing");
            var flst = new FormList(new FormKey(outModKey, fid), release)
            {
                EditorID = fedid,
                FormVersion = 581,
            };
            ownFormListIds.Add(fid);
            formIds[$"FLST:{fedid}"] = fid;
            specs.Add((flst, flEl));
        }

        foreach (var (flst, flEl) in specs)
        {
            if (flEl.TryGetProperty("items", out var itsEl) && itsEl.ValueKind == JsonValueKind.Array)
            {
                foreach (var itEl in itsEl.EnumerateArray())
                {
                    string iKind = itEl.TryGetProperty("kind", out var ikEl) && ikEl.ValueKind == JsonValueKind.String
                        ? ikEl.GetString()!
                        : "own";
                    string? iMaster = itEl.TryGetProperty("master", out var mEl) && mEl.ValueKind == JsonValueKind.String
                        ? mEl.GetString()
                        : null;
                    uint iLid = ParseLocalId(itEl, "local_id");
                    if (iKind == "own" && !usedIds.Contains(iLid))
                        throw new RefusalException($"FLST {flst.EditorID} references unknown own FormID 0x{iLid:X6}");
                    flst.Items.Add(new FormLink<IStarfieldMajorRecordGetter>(
                        ResolveKindAndId(iKind, iLid, sfModKey, coreModKey, outModKey, extraMastersByName, iMaster)));
                }
            }
            mod.FormLists.Add(flst);
        }
    }

    private static void BuildLeveledItemsFromArray(
        StarfieldMod mod,
        JsonElement lvlisEl,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        HashSet<uint> usedIds,
        IReadOnlySet<uint> ownArmoIds,
        HashSet<uint> ownLeveledItemIds,
        Dictionary<string, uint> formIds,
        IReadOnlyDictionary<string, ModKey>? extraMastersByName = null,
        IReadOnlyDictionary<ModKey, HashSet<uint>>? extraMasterItemIds = null)
    {
        var release = StarfieldRelease.Starfield;
        var built = new List<(LeveledItem Rec, JsonElement Spec)>();
        foreach (var lvEl in lvlisEl.EnumerateArray())
        {
            uint lid = ParseLocalId(lvEl, "local_id");
            ReserveId(usedIds, lid, "LVLI");
            string ledid = lvEl.GetProperty("edid").GetString()
                ?? throw new RefusalException("leveled_items[].edid missing");
            float chanceNone = lvEl.TryGetProperty("chance_none", out var cnEl) && cnEl.ValueKind == JsonValueKind.Number
                ? cnEl.GetSingle()
                : 0.0f;
            if (!float.IsFinite(chanceNone) || chanceNone < 0f || chanceNone > 100f)
                throw new RefusalException($"LVLI {ledid} invalid chance_none {chanceNone}");
            uint rawFlags = lvEl.TryGetProperty("flags", out var flEl) && flEl.ValueKind == JsonValueKind.Number
                ? flEl.GetUInt32()
                : 0u;
            var lvli = new LeveledItem(new FormKey(outModKey, lid), release)
            {
                EditorID = ledid,
                FormVersion = 581,
                ChanceNone = chanceNone,
                Flags = (LeveledItem.Flag)rawFlags,
                Entries = new ExtendedList<LeveledItemEntry>(),
            };
            ownLeveledItemIds.Add(lid);
            formIds[$"LVLI:{ledid}"] = lid;
            built.Add((lvli, lvEl));
        }

        foreach (var (lvli, lvEl) in built)
        {
            if (lvEl.TryGetProperty("entries", out var entArr) && entArr.ValueKind == JsonValueKind.Array)
            {
                foreach (var eEl in entArr.EnumerateArray())
                {
                    short level = eEl.TryGetProperty("level", out var lvlEl) && lvlEl.ValueKind == JsonValueKind.Number
                        ? checked((short)lvlEl.GetInt32())
                        : (short)1;
                    short count = eEl.TryGetProperty("count", out var cntEl) && cntEl.ValueKind == JsonValueKind.Number
                        ? checked((short)cntEl.GetInt32())
                        : (short)1;
                    double entryChance = eEl.TryGetProperty("chance_none", out var ecnEl) && ecnEl.ValueKind == JsonValueKind.Number
                        ? ecnEl.GetDouble()
                        : 0.0;
                    if (!double.IsFinite(entryChance) || entryChance < 0.0 || entryChance > 1.0)
                        throw new RefusalException($"LVLI {lvli.EditorID} entry chance_none {entryChance} must be in [0, 1]");
                    string iKind = eEl.TryGetProperty("kind", out var ikEl) && ikEl.ValueKind == JsonValueKind.String
                        ? ikEl.GetString()!
                        : "own";
                    string? iMaster = eEl.TryGetProperty("master", out var mEl) && mEl.ValueKind == JsonValueKind.String
                        ? mEl.GetString()
                        : null;
                    uint iLid = ParseLocalId(eEl, "local_id");
                    if (iKind == "own" && !ownArmoIds.Contains(iLid) && !ownLeveledItemIds.Contains(iLid))
                        throw new RefusalException($"LVLI {lvli.EditorID} references unknown own ARMO/LVLI 0x{iLid:X6}");
                    var itemFk = ResolveKindAndId(iKind, iLid, sfModKey, coreModKey, outModKey, extraMastersByName, iMaster);
                    if (iKind == "extra_master" && extraMasterItemIds != null
                        && extraMasterItemIds.TryGetValue(itemFk.ModKey, out var validIds)
                        && !validIds.Contains(iLid))
                    {
                        throw new RefusalException($"LVLI {lvli.EditorID} entry 0x{iLid:X6} not found in extra master {itemFk.ModKey}");
                    }
                    lvli.Entries!.Add(new LeveledItemEntry
                    {
                        Level = level,
                        Count = count,
                        ChanceNone = new Percent(entryChance),
                        Reference = new FormLink<IItemGetter>(itemFk),
                    });
                }
            }
            if (lvli.Entries == null || lvli.Entries.Count == 0)
                throw new RefusalException($"LVLI {lvli.EditorID} has 0 entries");
            mod.LeveledItems.Add(lvli);
        }
    }

    private static void BuildVoiceTypesFromArray(
        StarfieldMod mod,
        JsonElement voicesEl,
        ModKey outModKey,
        HashSet<uint> usedIds,
        HashSet<uint> ownVoiceIds,
        Dictionary<string, uint> formIds)
    {
        var release = StarfieldRelease.Starfield;
        foreach (var vEl in voicesEl.EnumerateArray())
        {
            uint vid = ParseLocalId(vEl, "local_id");
            ReserveId(usedIds, vid, "VTYP");
            string vedid = vEl.GetProperty("edid").GetString()
                ?? throw new RefusalException("voice_types[].edid missing");
            bool isFemale = vEl.TryGetProperty("female", out var fEl) && fEl.ValueKind == JsonValueKind.True;
            bool allowDefault = vEl.TryGetProperty("allow_default_dialogue", out var adEl) && adEl.ValueKind == JsonValueKind.True;
            VoiceType.Flag flags = 0;
            if (allowDefault) flags |= VoiceType.Flag.AllowDefaultDialog;
            if (isFemale) flags |= VoiceType.Flag.Female;

            var vtyp = new VoiceType(new FormKey(outModKey, vid), release)
            {
                EditorID = vedid,
                Flags = flags,
            };
            mod.VoiceTypes.Add(vtyp);
            ownVoiceIds.Add(vid);
            formIds[$"VTYP:{vedid}"] = vid;
        }
    }

    private static void BuildArmorAddonsFromArray(
        StarfieldMod mod,
        IStarfieldModGetter sf,
        JsonElement armasEl,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        HashSet<uint> usedIds,
        HashSet<uint> ownArmaIds,
        Dictionary<string, uint> formIds)
    {
        var release = StarfieldRelease.Starfield;
        var sfArmasById = sf.ArmorAddons.ToDictionary(a => a.FormKey.ID);
        foreach (var aEl in armasEl.EnumerateArray())
        {
            uint aid = ParseLocalId(aEl, "local_id");
            ReserveId(usedIds, aid, "ARMA");
            string aedid = aEl.GetProperty("edid").GetString()
                ?? throw new RefusalException("armor_addons[].edid missing");
            uint? donorId = TryParseLocalId(aEl, "donor_formid");
            ArmorAddon arma;
            if (donorId.HasValue && sfArmasById.TryGetValue(donorId.Value, out var donorArma))
            {
                arma = (ArmorAddon)donorArma.Duplicate(new FormKey(outModKey, aid));
                arma.FirstPersonModel = null;
            }
            else
            {
                arma = new ArmorAddon(new FormKey(outModKey, aid), release)
                {
                    FormVersion = 581,
                };
            }

            arma.EditorID = aedid;
            string rKind = aEl.TryGetProperty("race_kind", out var rkEl) && rkEl.ValueKind == JsonValueKind.String
                ? rkEl.GetString()!
                : "starfield";
            uint rLid = TryParseLocalId(aEl, "race_local_id") ?? SfHumanRaceLocalId;
            arma.Race.SetTo(ResolveKindAndId(rKind, rLid, sfModKey, coreModKey, outModKey));

            if (aEl.TryGetProperty("biped_flags", out _))
                arma.FirstPersonFlags = (FirstPersonFlag)ParseHexOrUInt64(aEl, "biped_flags");

            string? maleModel = aEl.TryGetProperty("male_model", out var mmEl) && mmEl.ValueKind == JsonValueKind.String
                ? mmEl.GetString()
                : null;
            string? femaleModel = aEl.TryGetProperty("female_model", out var fmEl) && fmEl.ValueKind == JsonValueKind.String
                ? fmEl.GetString()
                : maleModel;
            if (!string.IsNullOrWhiteSpace(maleModel) || !string.IsNullOrWhiteSpace(femaleModel))
            {
                arma.WorldModel = new GenderedItem<Model?>(
                    !string.IsNullOrWhiteSpace(maleModel)
                        ? new Model { File = new AssetLink<StarfieldModelAssetType>(maleModel) }
                        : null,
                    !string.IsNullOrWhiteSpace(femaleModel)
                        ? new Model { File = new AssetLink<StarfieldModelAssetType>(femaleModel) }
                        : null);
            }

            mod.ArmorAddons.Add(arma);
            ownArmaIds.Add(aid);
            formIds[$"ARMA:{aedid}"] = aid;
        }
    }

    private static void BuildArmorsFromArray(
        StarfieldMod mod,
        IStarfieldModGetter sf,
        JsonElement armosEl,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        HashSet<uint> usedIds,
        IReadOnlySet<uint> ownArmaIds,
        HashSet<uint> ownArmoIds,
        Dictionary<string, uint> formIds)
    {
        var release = StarfieldRelease.Starfield;
        var sfArmosById = sf.Armors.ToDictionary(a => a.FormKey.ID);
        foreach (var aEl in armosEl.EnumerateArray())
        {
            uint aid = ParseLocalId(aEl, "local_id");
            ReserveId(usedIds, aid, "ARMO");
            string aedid = aEl.GetProperty("edid").GetString()
                ?? throw new RefusalException("armors[].edid missing");
            uint? donorId = TryParseLocalId(aEl, "donor_formid");
            Armor armo;
            if (donorId.HasValue && sfArmosById.TryGetValue(donorId.Value, out var donorArmo))
            {
                armo = (Armor)donorArmo.Duplicate(new FormKey(outModKey, aid));
            }
            else
            {
                armo = new Armor(new FormKey(outModKey, aid), release)
                {
                    FormVersion = 581,
                };
            }

            armo.EditorID = aedid;
            if (aEl.TryGetProperty("full_name", out var fnEl) && fnEl.ValueKind == JsonValueKind.String)
                armo.Name = fnEl.GetString();
            string rKind = aEl.TryGetProperty("race_kind", out var rkEl) && rkEl.ValueKind == JsonValueKind.String
                ? rkEl.GetString()!
                : "starfield";
            uint rLid = TryParseLocalId(aEl, "race_local_id") ?? SfHumanRaceLocalId;
            armo.Race.SetTo(ResolveKindAndId(rKind, rLid, sfModKey, coreModKey, outModKey));

            if (aEl.TryGetProperty("biped_flags", out _))
                armo.FirstPersonFlags = (FirstPersonFlag)ParseHexOrUInt64(aEl, "biped_flags");

            if (aEl.TryGetProperty("non_playable", out var npEl) && (npEl.ValueKind == JsonValueKind.True || npEl.ValueKind == JsonValueKind.False))
            {
                if (npEl.GetBoolean()) armo.MajorFlags |= Armor.MajorFlag.NonPlayable;
                else armo.MajorFlags &= ~Armor.MajorFlag.NonPlayable;
            }

            if (aEl.TryGetProperty("strip_keyword_ids", out var skEl) && skEl.ValueKind == JsonValueKind.Array && armo.Keywords != null)
            {
                var stripSet = new HashSet<uint>();
                foreach (var kEl in skEl.EnumerateArray())
                {
                    uint kid = kEl.ValueKind == JsonValueKind.Number
                        ? (kEl.GetUInt32() & 0xFFFFFFu)
                        : (ParseHexU32(kEl.GetString()!) & 0xFFFFFFu);
                    stripSet.Add(kid);
                }
                for (int i = armo.Keywords.Count - 1; i >= 0; i--)
                {
                    if (armo.Keywords[i].FormKey.ModKey == sfModKey && stripSet.Contains(armo.Keywords[i].FormKey.ID))
                        armo.Keywords.RemoveAt(i);
                }
            }

            if (aEl.TryGetProperty("armatures", out var armsEl) && armsEl.ValueKind == JsonValueKind.Array)
            {
                armo.Armatures.Clear();
                foreach (var mEl in armsEl.EnumerateArray())
                {
                    string mKind = mEl.TryGetProperty("kind", out var mkEl) && mkEl.ValueKind == JsonValueKind.String
                        ? mkEl.GetString()!
                        : "own";
                    uint mLid = ParseLocalId(mEl, "local_id");
                    if (mKind == "own" && !ownArmaIds.Contains(mLid))
                        throw new RefusalException($"ARMO {aedid} references unknown own ARMA 0x{mLid:X6}");
                    ushort idx = mEl.TryGetProperty("addon_index", out var ixEl) && ixEl.ValueKind == JsonValueKind.Number
                        ? checked((ushort)ixEl.GetInt32())
                        : (ushort)0;
                    armo.Armatures.Add(new ArmorAddonModel
                    {
                        AddonIndex = idx,
                        ArmorAddon = new FormLinkNullable<IArmorAddonGetter>(
                            ResolveKindAndId(mKind, mLid, sfModKey, coreModKey, outModKey)),
                    });
                }
            }

            mod.Armors.Add(armo);
            ownArmoIds.Add(aid);
            formIds[$"ARMO:{aedid}"] = aid;
        }
    }

    private static void BuildOutfitsFromArray(
        StarfieldMod mod,
        JsonElement outfitsEl,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        HashSet<uint> usedIds,
        IReadOnlySet<uint> ownArmoIds,
        IReadOnlySet<uint> ownLeveledItemIds,
        HashSet<uint> ownOutfitIds,
        Dictionary<string, uint> formIds)
    {
        var release = StarfieldRelease.Starfield;
        foreach (var oEl in outfitsEl.EnumerateArray())
        {
            uint oid = ParseLocalId(oEl, "local_id");
            ReserveId(usedIds, oid, "OTFT");
            string oedid = oEl.GetProperty("edid").GetString()
                ?? throw new RefusalException("outfits[].edid missing");
            var items = new ExtendedList<IFormLinkGetter<IOutfitTargetGetter>>();
            if (oEl.TryGetProperty("items", out var itsEl) && itsEl.ValueKind == JsonValueKind.Array)
            {
                foreach (var itEl in itsEl.EnumerateArray())
                {
                    string iKind = itEl.TryGetProperty("kind", out var ikEl) && ikEl.ValueKind == JsonValueKind.String
                        ? ikEl.GetString()!
                        : "own";
                    uint iLid = ParseLocalId(itEl, "local_id");
                    if (iKind == "own" && !ownArmoIds.Contains(iLid) && !ownLeveledItemIds.Contains(iLid))
                        throw new RefusalException($"OTFT {oedid} references unknown own ARMO/LVLI 0x{iLid:X6}");
                    items.Add(new FormLink<IOutfitTargetGetter>(
                        ResolveKindAndId(iKind, iLid, sfModKey, coreModKey, outModKey)));
                }
            }
            if (items.Count == 0)
                throw new RefusalException($"OTFT {oedid} has 0 items");

            var otft = new Outfit(new FormKey(outModKey, oid), release)
            {
                EditorID = oedid,
                FormVersion = 581,
                Items = items,
            };
            mod.Outfits.Add(otft);
            ownOutfitIds.Add(oid);
            formIds[$"OTFT:{oedid}"] = oid;
        }
    }

    private static PlacedPrimitive BuildPlacedPrimitiveFromSpec(JsonElement prEl, string label)
    {
        var bounds = ReadVec3(prEl.GetProperty("bounds"), $"{label}.primitive.bounds");
        string typeRaw = prEl.TryGetProperty("type", out var tEl) && tEl.ValueKind == JsonValueKind.String
            ? tEl.GetString()!.Trim().ToLowerInvariant()
            : "box";
        var pType = typeRaw switch
        {
            "none" or "0" => PlacedPrimitive.TypeEnum.None,
            "box" or "1" => PlacedPrimitive.TypeEnum.Box,
            "sphere" or "2" => PlacedPrimitive.TypeEnum.Sphere,
            "plane" or "3" => PlacedPrimitive.TypeEnum.Plane,
            "line" or "4" => PlacedPrimitive.TypeEnum.Line,
            "ellipsoid" or "5" => PlacedPrimitive.TypeEnum.Ellipsoid,
            _ => throw new RefusalException($"Unsupported primitive type '{typeRaw}' for {label}"),
        };
        var color = prEl.TryGetProperty("color", out var cEl) && cEl.ValueKind == JsonValueKind.Array
            ? ReadRgba(cEl)
            : Color.FromArgb(0, 200, 120, 40);
        float unk = prEl.TryGetProperty("unknown", out var uEl) && uEl.ValueKind == JsonValueKind.Number
            ? uEl.GetSingle()
            : 0.35f;
        return new PlacedPrimitive
        {
            Bounds = bounds,
            Color = color,
            Unknown = unk,
            Type = pType,
        };
    }

    private static void ApplyLinkedReferences(
        string ownerLabel,
        ExtendedList<LinkedReferences> dstList,
        JsonElement linkedRefsEl,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        IReadOnlySet<uint> ownKeywordIds,
        IReadOnlyDictionary<uint, FormKey> cellPlacedById)
    {
        foreach (var lrEl in linkedRefsEl.EnumerateArray())
        {
            var kwFk = ResolveOptionalKeyword(
                lrEl, "keyword_kind", "keyword_local_id",
                sfModKey, coreModKey, outModKey, ownKeywordIds, $"{ownerLabel} XLKR");
            string tgtKind = lrEl.TryGetProperty("target_kind", out var tkEl) && tkEl.ValueKind == JsonValueKind.String
                ? tkEl.GetString()!
                : "own";
            uint tgtLid = ParseLocalId(lrEl, "target_local_id");
            FormKey tgtFk;
            if (tgtKind == "own")
            {
                if (!cellPlacedById.TryGetValue(tgtLid, out tgtFk))
                    throw new RefusalException($"{ownerLabel} XLKR references unknown or out-of-cell own placed ref 0x{tgtLid:X6}");
            }
            else
            {
                tgtFk = ResolveKindAndId(tgtKind, tgtLid, sfModKey, coreModKey, outModKey);
            }
            dstList.Add(new LinkedReferences
            {
                KeywordOrReference = new FormLink<IKeywordLinkedReferenceGetter>(kwFk),
                Reference = new FormLink<IPlacedGetter>(tgtFk),
            });
        }
    }

    private static void ApplyTeleport(PlacedObject obj, JsonElement xtelEl, ModKey outModKey)
    {
        uint tgtLocal = ParseLocalId(xtelEl, "target_local_id");
        var td = new TeleportDestination
        {
            Position = ReadVec3(xtelEl.GetProperty("pos"), "xtel.pos"),
            Rotation = ReadVec3(xtelEl.GetProperty("rot"), "xtel.rot"),
            Flags = (TeleportDestination.Flag)xtelEl.GetProperty("flags").GetUInt32(),
        };
        td.Door.SetTo(new FormKey(outModKey, tgtLocal));
        obj.TeleportDestination = td;
    }

    private static void CopyBaseRecord(
        StarfieldMod mod,
        ModKey sfModKey,
        ModKey b10ModKey,
        ModKey outModKey,
        string sig,
        uint b10LocalId,
        uint newLocalId,
        string newEdid,
        IReadOnlyDictionary<uint, uint> b10ToOwnBaseMap,
        Dictionary<uint, IStaticGetter> b10Statics,
        Dictionary<uint, IActivatorGetter> b10Activators,
        Dictionary<uint, IContainerGetter> b10Containers,
        Dictionary<uint, IDoorGetter> b10Doors,
        Dictionary<uint, IFurnitureGetter> b10Furniture,
        Dictionary<uint, IMiscItemGetter> b10Misc,
        Dictionary<uint, IMoveableStaticGetter> b10Mstt,
        Dictionary<uint, ITerminalGetter> b10Terms,
        Dictionary<uint, ITerminalMenuGetter> b10Tmlm,
        Dictionary<uint, IStaticCollectionGetter> b10Scol)
    {
        var fk = new FormKey(outModKey, newLocalId);
        switch (sig)
        {
            case "STAT":
                if (!b10Statics.TryGetValue(b10LocalId, out var stSrc))
                    throw new RefusalException($"Source STAT 0x{b10LocalId:X6} not found");
                var st = (Static)stSrc.Duplicate(fk);
                st.EditorID = newEdid;
                mod.Statics.Add(st);
                break;
            case "ACTI":
                if (!b10Activators.TryGetValue(b10LocalId, out var acSrc))
                    throw new RefusalException($"Source ACTI 0x{b10LocalId:X6} not found");
                var ac = (Mutagen.Bethesda.Starfield.Activator)acSrc.Duplicate(fk);
                ac.EditorID = newEdid;
                ac.VirtualMachineAdapter = null;
                mod.Activators.Add(ac);
                break;
            case "CONT":
                if (!b10Containers.TryGetValue(b10LocalId, out var coSrc))
                    throw new RefusalException($"Source CONT 0x{b10LocalId:X6} not found");
                var co = (Container)coSrc.Duplicate(fk);
                co.EditorID = newEdid;
                co.VirtualMachineAdapter = null;
                if (co.Items != null)
                    co.Items.RemoveAll(it => it.Item.Item.FormKey.ModKey != sfModKey);
                mod.Containers.Add(co);
                break;
            case "DOOR":
                if (!b10Doors.TryGetValue(b10LocalId, out var drSrc))
                    throw new RefusalException($"Source DOOR 0x{b10LocalId:X6} not found");
                var dr = (Door)drSrc.Duplicate(fk);
                dr.EditorID = newEdid;
                dr.VirtualMachineAdapter = null;
                mod.Doors.Add(dr);
                break;
            case "FURN":
                if (!b10Furniture.TryGetValue(b10LocalId, out var fuSrc))
                    throw new RefusalException($"Source FURN 0x{b10LocalId:X6} not found");
                var fu = (Furniture)fuSrc.Duplicate(fk);
                fu.EditorID = newEdid;
                fu.VirtualMachineAdapter = null;
                mod.Furniture.Add(fu);
                break;
            case "MISC":
                if (!b10Misc.TryGetValue(b10LocalId, out var miSrc))
                    throw new RefusalException($"Source MISC 0x{b10LocalId:X6} not found");
                var mi = (MiscItem)miSrc.Duplicate(fk);
                mi.EditorID = newEdid;
                mi.VirtualMachineAdapter = null;
                mod.MiscItems.Add(mi);
                break;
            case "MSTT":
                if (!b10Mstt.TryGetValue(b10LocalId, out var msSrc))
                    throw new RefusalException($"Source MSTT 0x{b10LocalId:X6} not found");
                var ms = (MoveableStatic)msSrc.Duplicate(fk);
                ms.EditorID = newEdid;
                mod.MoveableStatics.Add(ms);
                break;
            case "TERM":
                if (!b10Terms.TryGetValue(b10LocalId, out var teSrc))
                    throw new RefusalException($"Source TERM 0x{b10LocalId:X6} not found");
                var te = (Terminal)teSrc.Duplicate(fk);
                te.EditorID = newEdid;
                te.VirtualMachineAdapter = null;
                if (!te.Menu.IsNull && te.Menu.FormKey.ModKey == b10ModKey)
                {
                    if (b10ToOwnBaseMap.TryGetValue(te.Menu.FormKey.ID, out uint mappedTmlmId))
                        te.Menu.SetTo(new FormKey(outModKey, mappedTmlmId));
                    else
                        throw new RefusalException($"Source TERM 0x{b10LocalId:X6} references uncopied TMLM 0x{te.Menu.FormKey.ID:X6}");
                }
                mod.Terminals.Add(te);
                break;
            case "TMLM":
                if (!b10Tmlm.TryGetValue(b10LocalId, out var tmSrc))
                    throw new RefusalException($"Source TMLM 0x{b10LocalId:X6} not found");
                var tm = (TerminalMenu)tmSrc.Duplicate(fk);
                tm.EditorID = newEdid;
                tm.VirtualMachineAdapter = null;
                mod.TerminalMenus.Add(tm);
                break;
            case "SCOL":
                if (!b10Scol.TryGetValue(b10LocalId, out var scSrc))
                    throw new RefusalException($"Source SCOL 0x{b10LocalId:X6} not found");
                var sc = (StaticCollection)scSrc.Duplicate(fk);
                sc.EditorID = newEdid;
                mod.StaticCollections.Add(sc);
                break;
            default:
                throw new RefusalException($"Unsupported source base signature '{sig}' for 0x{b10LocalId:X6}");
        }
    }

    private static CombatReaction ParseCombatReaction(string raw) =>
        raw.Trim().ToLowerInvariant() switch
        {
            "neutral" or "0" => CombatReaction.Neutral,
            "enemy" or "1" => CombatReaction.Enemy,
            "ally" or "2" => CombatReaction.Ally,
            "friend" or "3" => CombatReaction.Friend,
            _ => throw new RefusalException($"Unsupported faction relation reaction '{raw}'"),
        };

    private static Npc.AggressionType ParseAggression(string raw) =>
        raw.Trim().ToLowerInvariant() switch
        {
            "unaggressive" or "0" => Npc.AggressionType.Unaggressive,
            "aggressive" or "1" => Npc.AggressionType.Aggressive,
            "very_aggressive" or "veryaggressive" or "2" => Npc.AggressionType.VeryAggressive,
            "frenzied" or "3" => Npc.AggressionType.Frenzied,
            _ => throw new RefusalException($"Unsupported NPC aggression '{raw}'"),
        };

    private static Npc.ConfidenceType ParseConfidence(string raw) =>
        raw.Trim().ToLowerInvariant() switch
        {
            "cowardly" or "0" => Npc.ConfidenceType.Cowardly,
            "cautious" or "1" => Npc.ConfidenceType.Cautious,
            "average" or "2" => Npc.ConfidenceType.Average,
            "brave" or "3" => Npc.ConfidenceType.Brave,
            "foolhardy" or "4" => Npc.ConfidenceType.Foolhardy,
            _ => throw new RefusalException($"Unsupported NPC confidence '{raw}'"),
        };

    private static Npc.AssistanceType ParseAssistance(string raw) =>
        raw.Trim().ToLowerInvariant() switch
        {
            "helps_nobody" or "helpsnobody" or "0" => Npc.AssistanceType.HelpsNobody,
            "helps_allies" or "helpsallies" or "1" => Npc.AssistanceType.HelpsAllies,
            "helps_friends_and_allies" or "helpsfriendsandallies" or "2" => Npc.AssistanceType.HelpsFriendsAndAllies,
            _ => throw new RefusalException($"Unsupported NPC assistance '{raw}'"),
        };

    private static CompareOperator ParseCompareOperator(string raw) =>
        raw.Trim() switch
        {
            "==" or "eq" or "EqualTo" => CompareOperator.EqualTo,
            "!=" or "ne" or "NotEqualTo" => CompareOperator.NotEqualTo,
            ">" or "gt" or "GreaterThan" => CompareOperator.GreaterThan,
            ">=" or "ge" or "GreaterThanOrEqualTo" => CompareOperator.GreaterThanOrEqualTo,
            "<" or "lt" or "LessThan" => CompareOperator.LessThan,
            "<=" or "le" or "LessThanOrEqualTo" => CompareOperator.LessThanOrEqualTo,
            _ => throw new RefusalException($"Unsupported CTDA compare operator '{raw}'"),
        };

    private static Condition.RunOnType ParseRunOnType(string raw) =>
        raw.Trim().ToLowerInvariant() switch
        {
            "subject" or "0" => Condition.RunOnType.Subject,
            "target" or "1" => Condition.RunOnType.Target,
            "reference" or "2" => Condition.RunOnType.Reference,
            "combattarget" or "combat_target" or "3" => Condition.RunOnType.CombatTarget,
            "linkedreference" or "linked_reference" or "4" => Condition.RunOnType.LinkedReference,
            "questalias" or "quest_alias" or "5" => Condition.RunOnType.QuestAlias,
            _ => throw new RefusalException($"Unsupported CTDA run_on '{raw}'"),
        };

    private static ConditionFloat BuildConditionFromSpec(
        JsonElement cEl,
        FormKey selfQuestKey,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        IReadOnlySet<uint> ownGlobalIds)
    {
        string fnName = cEl.GetProperty("function").GetString()
            ?? throw new RefusalException("condition.function missing");
        string opStr = cEl.TryGetProperty("operator", out var opEl) && opEl.ValueKind == JsonValueKind.String
            ? opEl.GetString()!
            : "==";
        var cmpOp = ParseCompareOperator(opStr);
        float cmpVal = ReadFinite(cEl, "value");
        Condition.Flag cFlags = 0;
        if (cEl.TryGetProperty("flags", out var flEl) && flEl.ValueKind == JsonValueKind.Number)
            cFlags = (Condition.Flag)flEl.GetByte();
        if (cEl.TryGetProperty("or", out var orEl) && orEl.ValueKind == JsonValueKind.True)
            cFlags |= Condition.Flag.OR;
        var runOn = cEl.TryGetProperty("run_on", out var roEl) && roEl.ValueKind == JsonValueKind.String
            ? ParseRunOnType(roEl.GetString()!)
            : Condition.RunOnType.Subject;

        ConditionData data;
        string fnNorm = fnName.Trim().ToLowerInvariant();
        if (fnNorm is "getstagedone" or "59")
        {
            var gsd = new GetStageDoneConditionData { RunOnType = runOn };
            FormKey qKey;
            if (cEl.TryGetProperty("quest_local_id", out var qlEl) && qlEl.ValueKind != JsonValueKind.Null
                && !(qlEl.ValueKind == JsonValueKind.String && string.IsNullOrWhiteSpace(qlEl.GetString())))
            {
                string qKind = cEl.TryGetProperty("quest_kind", out var qkEl) && qkEl.ValueKind == JsonValueKind.String
                    ? qkEl.GetString()!
                    : "own";
                uint qLid = ParseLocalId(cEl, "quest_local_id");
                if (qKind == "own" && qLid != selfQuestKey.ID)
                    throw new RefusalException($"GetStageDone references unknown own QUST 0x{qLid:X6}");
                qKey = ResolveKindAndId(qKind, qLid, sfModKey, coreModKey, outModKey);
            }
            else
            {
                qKey = selfQuestKey;
            }
            gsd.FirstParameter.Link.SetTo(qKey);
            gsd.SecondParameter = cEl.GetProperty("stage").GetInt32();
            data = gsd;
        }
        else if (fnNorm is "getglobalvalue" or "74")
        {
            var ggv = new GetGlobalValueConditionData { RunOnType = runOn };
            string gKind = cEl.TryGetProperty("global_kind", out var gkEl) && gkEl.ValueKind == JsonValueKind.String
                ? gkEl.GetString()!
                : "own";
            uint gLid = ParseLocalId(cEl, "global_local_id");
            if (gKind == "own" && !ownGlobalIds.Contains(gLid))
                throw new RefusalException($"GetGlobalValue references unknown own GLOB 0x{gLid:X6}");
            ggv.FirstParameter.Link.SetTo(ResolveKindAndId(gKind, gLid, sfModKey, coreModKey, outModKey));
            data = ggv;
        }
        else
        {
            throw new RefusalException($"Unsupported QuestLogEntry CTDA function '{fnName}'");
        }

        return new ConditionFloat
        {
            CompareOperator = cmpOp,
            Flags = cFlags,
            ComparisonValue = cmpVal,
            Data = data,
        };
    }

    private static void BuildFactionsFromArray(
        StarfieldMod mod,
        JsonElement factionsEl,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        HashSet<uint> usedIds,
        HashSet<uint> ownFactionIds,
        Dictionary<string, uint> formIds)
    {
        var release = StarfieldRelease.Starfield;
        var built = new List<(Faction Rec, JsonElement Spec)>();
        foreach (var fEl in factionsEl.EnumerateArray())
        {
            uint fid = ParseLocalId(fEl, "local_id");
            ReserveId(usedIds, fid, "FACT");
            string fedid = fEl.GetProperty("edid").GetString()
                ?? throw new RefusalException("factions[].edid missing");
            var fact = new Faction(new FormKey(outModKey, fid), release)
            {
                EditorID = fedid,
            };
            if (fEl.TryGetProperty("name", out var nmEl) && nmEl.ValueKind == JsonValueKind.String)
                fact.Name = nmEl.GetString();
            if (fEl.TryGetProperty("flags", out var flEl) && flEl.ValueKind == JsonValueKind.Number)
                fact.Flags = (Faction.FactionFlag)flEl.GetUInt32();
            ownFactionIds.Add(fid);
            formIds[$"FACT:{fedid}"] = fid;
            built.Add((fact, fEl));
        }

        foreach (var (fact, fEl) in built)
        {
            if (fEl.TryGetProperty("relations", out var relsEl) && relsEl.ValueKind == JsonValueKind.Array)
            {
                foreach (var rEl in relsEl.EnumerateArray())
                {
                    string tKind = rEl.TryGetProperty("target_kind", out var tkEl) && tkEl.ValueKind == JsonValueKind.String
                        ? tkEl.GetString()!
                        : "starfield";
                    uint tLid = ParseLocalId(rEl, "target_local_id");
                    if (tKind == "own" && !ownFactionIds.Contains(tLid))
                        throw new RefusalException($"FACT {fact.EditorID} relation references unknown own FACT 0x{tLid:X6}");
                    int modifier = rEl.TryGetProperty("modifier", out var mEl) && mEl.ValueKind == JsonValueKind.Number
                        ? mEl.GetInt32()
                        : 0;
                    string reactStr = rEl.GetProperty("reaction").GetString()
                        ?? throw new RefusalException($"FACT {fact.EditorID} relation missing reaction");
                    fact.Relations.Add(new Relation
                    {
                        Target = new FormLink<IRelatableGetter>(ResolveKindAndId(tKind, tLid, sfModKey, coreModKey, outModKey)),
                        Modifier = modifier,
                        Reaction = ParseCombatReaction(reactStr),
                    });
                }
            }
            mod.Factions.Add(fact);
        }
    }

    private static Npc BuildHumanNpcFromSpec(
        JsonElement nEl,
        IReadOnlyDictionary<uint, INpcGetter> sfNpcsById,
        IReadOnlyDictionary<uint, INpcGetter> raiderNpcsById,
        IStarfieldModGetter? raiderTemplateMod,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        HashSet<uint> usedIds,
        IReadOnlySet<uint> ownFactionIds,
        HashSet<uint> ownNpcIds,
        Dictionary<string, uint> formIds,
        IReadOnlySet<uint>? ownClassIds = null,
        IReadOnlySet<uint>? ownVoiceIds = null,
        IReadOnlySet<uint>? ownOutfitIds = null,
        IReadOnlyDictionary<string, ModKey>? extraMastersByName = null,
        IReadOnlyDictionary<ModKey, HashSet<uint>>? extraMasterItemIds = null,
        IReadOnlySet<uint>? ownCombatStyleIds = null,
        IReadOnlySet<uint>? ownPackageIds = null,
        IReadOnlySet<uint>? ownFormListIds = null,
        IReadOnlySet<uint>? ownLeveledItemIds = null,
        IReadOnlySet<uint>? ownArmoIds = null)
    {
        var humanRaceKey = new FormKey(sfModKey, SfHumanRaceLocalId);
        uint nid = ParseLocalId(nEl, "local_id");
        ReserveId(usedIds, nid, "NPC_");
        string nedid = nEl.GetProperty("edid").GetString() ?? throw new RefusalException("npc.edid missing");
        string srcKind = nEl.GetProperty("template_source").GetString() ?? "";
        uint tplId = ParseLocalId(nEl, "template_id");

        INpcGetter tpl;
        if (srcKind == "raider_esm")
        {
            if (raiderTemplateMod == null)
                throw new RefusalException($"NPC {nedid} requires --raider-template-esm");
            if (!raiderNpcsById.TryGetValue(tplId, out tpl!))
                throw new RefusalException($"Raider template NPC 0x{tplId:X6} not found in {raiderTemplateMod.ModKey}");
        }
        else if (srcKind == "starfield_human")
        {
            if (!sfNpcsById.TryGetValue(tplId, out tpl!))
                throw new RefusalException($"Starfield human template NPC 0x{tplId:X6} not found");
        }
        else
        {
            throw new RefusalException($"Unsupported NPC template_source '{srcKind}' for {nedid}");
        }

        if (tpl.Race.FormKey != humanRaceKey)
            throw new RefusalException($"Refusing non-human template race {tpl.Race.FormKey} for {nedid}");

        var npc = (Npc)tpl.Duplicate(new FormKey(outModKey, nid));
        npc.EditorID = nedid;
        if (nEl.TryGetProperty("full_name", out var nameEl) && nameEl.ValueKind == JsonValueKind.String)
        {
            npc.Name = nameEl.GetString();
            npc.ShortName = null;
            npc.LongName = null;
        }
        if (nEl.TryGetProperty("short_name", out var shEl))
            npc.ShortName = shEl.ValueKind == JsonValueKind.String ? shEl.GetString() : null;
        if (nEl.TryGetProperty("long_name", out var lnEl))
            npc.LongName = lnEl.ValueKind == JsonValueKind.String ? lnEl.GetString() : null;
        npc.Race.SetTo(humanRaceKey);
        npc.VirtualMachineAdapter = null;
        npc.DefaultTemplate.Clear();
        npc.TemplateActors = null;
        npc.UseTemplateActors = 0;
        npc.CrimeFaction.Clear();
        npc.DeathItem.Clear();

        var flags = (npc.Flags | Npc.Flag.AutoCalcStats) & ~Npc.Flag.Respawn;
        if (nEl.TryGetProperty("female", out var femEl) && femEl.ValueKind == JsonValueKind.True)
            flags |= Npc.Flag.Female;
        else if (nEl.TryGetProperty("female", out femEl) && femEl.ValueKind == JsonValueKind.False)
            flags &= ~Npc.Flag.Female;
        if (nEl.TryGetProperty("essential", out var essEl))
            flags = essEl.GetBoolean() ? (flags | Npc.Flag.Essential) : (flags & ~Npc.Flag.Essential);
        if (nEl.TryGetProperty("protected", out var protEl))
            flags = protEl.GetBoolean() ? (flags | Npc.Flag.Protected) : (flags & ~Npc.Flag.Protected);
        if (nEl.TryGetProperty("unique", out var uniqEl))
            flags = uniqEl.GetBoolean() ? (flags | Npc.Flag.Unique) : (flags & ~Npc.Flag.Unique);
        npc.Flags = flags;

        if (nEl.TryGetProperty("level", out var lvlEl) && lvlEl.ValueKind == JsonValueKind.Number)
        {
            short lv = checked((short)lvlEl.GetInt32());
            npc.Level = new NpcLevel { Level = lv };
            npc.CalcMinLevel = lv;
            npc.CalcMaxLevel = lv;
        }

        if (nEl.TryGetProperty("aggression", out var aggEl) && aggEl.ValueKind == JsonValueKind.String)
            npc.Aggression = ParseAggression(aggEl.GetString()!);
        if (nEl.TryGetProperty("confidence", out var confEl) && confEl.ValueKind == JsonValueKind.String)
            npc.Confidence = ParseConfidence(confEl.GetString()!);
        if (nEl.TryGetProperty("energy_level", out var engEl) && engEl.ValueKind == JsonValueKind.Number)
            npc.EnergyLevel = checked((byte)engEl.GetInt32());
        if (nEl.TryGetProperty("assistance", out var astEl) && astEl.ValueKind == JsonValueKind.String)
            npc.Assistance = ParseAssistance(astEl.GetString()!);

        if (nEl.TryGetProperty("voice", out var voEl) && voEl.ValueKind == JsonValueKind.Object)
        {
            string vKind = voEl.TryGetProperty("kind", out var vkEl) ? (vkEl.GetString() ?? "own") : "own";
            uint vLid = ParseLocalId(voEl, "local_id");
            if (vKind == "own" && (ownVoiceIds == null || !ownVoiceIds.Contains(vLid)))
                throw new RefusalException($"NPC {nedid} references unknown own VTYP 0x{vLid:X6}");
            npc.Voice.SetTo(ResolveKindAndId(vKind, vLid, sfModKey, coreModKey, outModKey, extraMastersByName));
        }
        else if (nEl.TryGetProperty("voice_kind", out var vkTopEl) && vkTopEl.ValueKind == JsonValueKind.String)
        {
            string vKind = vkTopEl.GetString()!;
            uint vLid = ParseLocalId(nEl, "voice_local_id");
            if (vKind == "own" && (ownVoiceIds == null || !ownVoiceIds.Contains(vLid)))
                throw new RefusalException($"NPC {nedid} references unknown own VTYP 0x{vLid:X6}");
            npc.Voice.SetTo(ResolveKindAndId(vKind, vLid, sfModKey, coreModKey, outModKey, extraMastersByName));
        }

        if (nEl.TryGetProperty("class", out var clEl) && clEl.ValueKind == JsonValueKind.Object)
        {
            string cKind = clEl.TryGetProperty("kind", out var ckEl) ? (ckEl.GetString() ?? "own") : "own";
            uint cLid = ParseLocalId(clEl, "local_id");
            if (cKind == "own" && (ownClassIds == null || !ownClassIds.Contains(cLid)))
                throw new RefusalException($"NPC {nedid} references unknown own CLAS 0x{cLid:X6}");
            npc.Class.SetTo(ResolveKindAndId(cKind, cLid, sfModKey, coreModKey, outModKey, extraMastersByName));
        }
        else if (nEl.TryGetProperty("class_kind", out var ckTopEl) && ckTopEl.ValueKind == JsonValueKind.String)
        {
            string cKind = ckTopEl.GetString()!;
            uint cLid = ParseLocalId(nEl, "class_local_id");
            if (cKind == "own" && (ownClassIds == null || !ownClassIds.Contains(cLid)))
                throw new RefusalException($"NPC {nedid} references unknown own CLAS 0x{cLid:X6}");
            npc.Class.SetTo(ResolveKindAndId(cKind, cLid, sfModKey, coreModKey, outModKey, extraMastersByName));
        }

        if (nEl.TryGetProperty("combat_style", out var csEl))
        {
            if (csEl.ValueKind == JsonValueKind.Null)
            {
                npc.CombatStyle.Clear();
            }
            else if (csEl.ValueKind == JsonValueKind.Object)
            {
                string csKind = csEl.TryGetProperty("kind", out var kEl) ? (kEl.GetString() ?? "starfield") : "starfield";
                uint csLid = ParseLocalId(csEl, "local_id");
                if (csKind == "own" && (ownCombatStyleIds == null || !ownCombatStyleIds.Contains(csLid)))
                    throw new RefusalException($"NPC {nedid} references unknown own CSTY 0x{csLid:X6}");
                npc.CombatStyle.SetTo(ResolveKindAndId(csKind, csLid, sfModKey, coreModKey, outModKey, extraMastersByName));
            }
        }

        if (nEl.TryGetProperty("default_outfit", out var doEl) && doEl.ValueKind == JsonValueKind.Object)
        {
            string doKind = doEl.TryGetProperty("kind", out var kEl) ? (kEl.GetString() ?? "starfield") : "starfield";
            uint doLid = ParseLocalId(doEl, "local_id");
            if (doKind == "own" && (ownOutfitIds == null || !ownOutfitIds.Contains(doLid)))
                throw new RefusalException($"NPC {nedid} references unknown own OTFT 0x{doLid:X6}");
            var doFk = ResolveKindAndId(doKind, doLid, sfModKey, coreModKey, outModKey, extraMastersByName);
            npc.DefaultOutfit.SetTo(doFk);
            if (!nEl.TryGetProperty("space_outfit", out _))
                npc.SpaceOutfit.SetTo(doFk);
        }
        else if (nEl.TryGetProperty("outfit_kind", out var okTopEl) && okTopEl.ValueKind == JsonValueKind.String)
        {
            string doKind = okTopEl.GetString()!;
            uint doLid = ParseLocalId(nEl, "outfit_local_id");
            if (doKind == "own" && (ownOutfitIds == null || !ownOutfitIds.Contains(doLid)))
                throw new RefusalException($"NPC {nedid} references unknown own OTFT 0x{doLid:X6}");
            var doFk = ResolveKindAndId(doKind, doLid, sfModKey, coreModKey, outModKey, extraMastersByName);
            npc.DefaultOutfit.SetTo(doFk);
            npc.SpaceOutfit.SetTo(doFk);
        }
        if (nEl.TryGetProperty("space_outfit", out var soEl))
        {
            if (soEl.ValueKind == JsonValueKind.Null)
                npc.SpaceOutfit.Clear();
            else if (soEl.ValueKind == JsonValueKind.Object)
            {
                string soKind = soEl.TryGetProperty("kind", out var kEl) ? (kEl.GetString() ?? "starfield") : "starfield";
                uint soLid = ParseLocalId(soEl, "local_id");
                if (soKind == "own" && (ownOutfitIds == null || !ownOutfitIds.Contains(soLid)))
                    throw new RefusalException($"NPC {nedid} references unknown own SpaceOutfit OTFT 0x{soLid:X6}");
                npc.SpaceOutfit.SetTo(ResolveKindAndId(soKind, soLid, sfModKey, coreModKey, outModKey, extraMastersByName));
            }
        }

        if (nEl.TryGetProperty("factions", out var facsEl) && facsEl.ValueKind == JsonValueKind.Array)
        {
            npc.Factions.Clear();
            foreach (var fEl in facsEl.EnumerateArray())
            {
                string fKind = fEl.TryGetProperty("kind", out var kEl) ? (kEl.GetString() ?? "starfield") : "starfield";
                uint fLid = ParseLocalId(fEl, "local_id");
                if (fKind == "own" && !ownFactionIds.Contains(fLid))
                    throw new RefusalException($"NPC {nedid} references unknown own FACT 0x{fLid:X6}");
                sbyte rank = fEl.TryGetProperty("rank", out var rEl) && rEl.ValueKind == JsonValueKind.Number
                    ? checked((sbyte)rEl.GetInt32())
                    : (sbyte)0;
                npc.Factions.Add(new RankPlacement
                {
                    Faction = new FormLink<IFactionGetter>(ResolveKindAndId(fKind, fLid, sfModKey, coreModKey, outModKey, extraMastersByName)),
                    Rank = rank,
                });
            }
        }
        else
        {
            npc.Factions.RemoveAll(f => f.Faction.FormKey.ModKey != sfModKey);
        }

        if (nEl.TryGetProperty("packages", out var pkgsEl) && pkgsEl.ValueKind == JsonValueKind.Array)
        {
            npc.Packages.Clear();
            foreach (var pEl in pkgsEl.EnumerateArray())
            {
                string pKind = pEl.TryGetProperty("kind", out var kEl) ? (kEl.GetString() ?? "starfield") : "starfield";
                uint pLid = ParseLocalId(pEl, "local_id");
                if (pKind == "own" && (ownPackageIds == null || !ownPackageIds.Contains(pLid)))
                    throw new RefusalException($"NPC {nedid} references unknown own PACK 0x{pLid:X6}");
                npc.Packages.Add(new FormLink<IPackageGetter>(ResolveKindAndId(pKind, pLid, sfModKey, coreModKey, outModKey, extraMastersByName)));
            }
        }
        else
        {
            npc.Packages.RemoveAll(pk => pk.FormKey.ModKey != sfModKey);
        }

        if (nEl.TryGetProperty("default_package_list", out var dplEl))
        {
            if (dplEl.ValueKind == JsonValueKind.Null)
            {
                npc.DefaultPackageList.Clear();
            }
            else if (dplEl.ValueKind == JsonValueKind.Object)
            {
                string dplKind = dplEl.TryGetProperty("kind", out var kEl) ? (kEl.GetString() ?? "own") : "own";
                uint dplLid = ParseLocalId(dplEl, "local_id");
                if (dplKind == "own" && (ownFormListIds == null || !ownFormListIds.Contains(dplLid)))
                    throw new RefusalException($"NPC {nedid} references unknown own FLST 0x{dplLid:X6}");
                npc.DefaultPackageList.SetTo(ResolveKindAndId(dplKind, dplLid, sfModKey, coreModKey, outModKey, extraMastersByName));
            }
        }

        if (nEl.TryGetProperty("items", out var itemsEl) && itemsEl.ValueKind == JsonValueKind.Array)
        {
            npc.Items ??= new ExtendedList<ContainerEntry>();
            npc.Items.Clear();
            foreach (var itEl in itemsEl.EnumerateArray())
            {
                string iKind = itEl.TryGetProperty("kind", out var kEl) ? (kEl.GetString() ?? "starfield") : "starfield";
                string? iMaster = itEl.TryGetProperty("master", out var mEl) && mEl.ValueKind == JsonValueKind.String
                    ? mEl.GetString()
                    : null;
                uint iLid = ParseLocalId(itEl, "local_id");
                if (iKind == "own"
                    && (ownLeveledItemIds == null || !ownLeveledItemIds.Contains(iLid))
                    && (ownArmoIds == null || !ownArmoIds.Contains(iLid)))
                {
                    throw new RefusalException($"NPC {nedid} references unknown own item (LVLI/ARMO) 0x{iLid:X6}");
                }
                var itemFk = ResolveKindAndId(iKind, iLid, sfModKey, coreModKey, outModKey, extraMastersByName, iMaster);
                if (iKind == "extra_master" && extraMasterItemIds != null
                    && extraMasterItemIds.TryGetValue(itemFk.ModKey, out var validIds)
                    && !validIds.Contains(iLid))
                {
                    throw new RefusalException($"NPC {nedid} item 0x{iLid:X6} not found in extra master {itemFk.ModKey}");
                }
                int cnt = itEl.TryGetProperty("count", out var cEl) && cEl.ValueKind == JsonValueKind.Number
                    ? cEl.GetInt32()
                    : 1;
                npc.Items.Add(new ContainerEntry
                {
                    Item = new ContainerItem
                    {
                        Item = new FormLink<IItemGetter>(itemFk),
                        Count = cnt,
                    },
                });
            }
        }
        else if (npc.Items != null)
        {
            npc.Items.RemoveAll(it => it.Item.Item.FormKey.ModKey != sfModKey);
        }

        if (npc.Properties != null)
            npc.Properties.RemoveAll(p => p.ActorValue.FormKey.ModKey != sfModKey && p.ActorValue.FormKey.ModKey != outModKey);
        if (nEl.TryGetProperty("properties", out var propsEl) && propsEl.ValueKind == JsonValueKind.Array)
        {
            npc.Properties ??= new ExtendedList<ObjectProperty>();
            foreach (var pEl in propsEl.EnumerateArray())
            {
                string pKind = pEl.TryGetProperty("kind", out var kEl) && kEl.ValueKind == JsonValueKind.String
                    ? kEl.GetString()!
                    : "starfield";
                uint pLid = ParseLocalId(pEl, "local_id");
                float pVal = ReadFinite(pEl, "value");
                var avKey = ResolveKindAndId(pKind, pLid, sfModKey, coreModKey, outModKey);
                var existing = npc.Properties.FirstOrDefault(p => p.ActorValue.FormKey == avKey);
                if (existing != null)
                {
                    existing.Value = pVal;
                }
                else
                {
                    npc.Properties.Add(new ObjectProperty
                    {
                        ActorValue = new FormLink<IActorValueInformationGetter>(avKey),
                        Value = pVal,
                    });
                }
            }
        }

        ownNpcIds.Add(nid);
        formIds[$"NPC_:{nedid}"] = nid;
        return npc;
    }

    private static (int stages, int objectives, int aliases, int npcs, int actors, int logConditions) BuildQuestFromSpec(
        StarfieldMod mod,
        IStarfieldModGetter sf,
        IStarfieldModGetter? raiderTemplateMod,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey,
        string questSpecPath,
        HashSet<uint> usedIds,
        HashSet<uint> ownFactionIds,
        HashSet<uint> ownNpcIds,
        Dictionary<string, uint> formIds)
    {
        var release = StarfieldRelease.Starfield;
        using var doc = JsonDocument.Parse(File.ReadAllText(questSpecPath));
        var root = doc.RootElement;
        var ownGlobalIds = new HashSet<uint>();

        // 1. Start-gate GLOB + optional extra_globals
        if (root.TryGetProperty("start_gate_glob", out var gEl) && gEl.ValueKind == JsonValueKind.Object)
        {
            uint gid = ParseLocalId(gEl, "local_id");
            ReserveId(usedIds, gid, "GLOB");
            string gedid = gEl.GetProperty("edid").GetString() ?? throw new RefusalException("start_gate_glob.edid missing");
            float gval = ReadFinite(gEl, "value");
            var glob = new Global(new FormKey(outModKey, gid), release)
            {
                EditorID = gedid,
                Data = gval,
            };
            mod.Globals.Add(glob);
            ownGlobalIds.Add(gid);
            formIds[$"GLOB:{gedid}"] = gid;
        }
        if (root.TryGetProperty("extra_globals", out var exGlobsEl) && exGlobsEl.ValueKind == JsonValueKind.Array)
        {
            foreach (var egEl in exGlobsEl.EnumerateArray())
            {
                uint gid = ParseLocalId(egEl, "local_id");
                ReserveId(usedIds, gid, "ExtraGLOB");
                string gedid = egEl.GetProperty("edid").GetString() ?? throw new RefusalException("extra_globals[].edid missing");
                float gval = ReadFinite(egEl, "value");
                var glob = new Global(new FormKey(outModKey, gid), release)
                {
                    EditorID = gedid,
                    Data = gval,
                };
                mod.Globals.Add(glob);
                ownGlobalIds.Add(gid);
                formIds[$"GLOB:{gedid}"] = gid;
            }
        }
        if (root.TryGetProperty("factions", out var qFactsEl) && qFactsEl.ValueKind == JsonValueKind.Array)
        {
            BuildFactionsFromArray(mod, qFactsEl, sfModKey, coreModKey, outModKey, usedIds, ownFactionIds, formIds);
        }

        // 2. Holding interior CELL
        Cell? holdingCell = null;
        if (root.TryGetProperty("holding_cell", out var hcEl) && hcEl.ValueKind == JsonValueKind.Object)
        {
            uint hcid = ParseLocalId(hcEl, "local_id");
            ReserveId(usedIds, hcid, "HoldingCELL");
            string hcedid = hcEl.GetProperty("edid").GetString() ?? throw new RefusalException("holding_cell.edid missing");
            holdingCell = new Cell(new FormKey(outModKey, hcid), release)
            {
                EditorID = hcedid,
                Name = hcEl.TryGetProperty("full_name", out var fnEl) ? fnEl.GetString() : hcedid,
                Flags = Cell.Flag.IsInteriorCell,
            };
            AddCellToMod(mod, holdingCell);
            formIds[$"CELL:{hcedid}"] = hcid;
        }

        // 3. NPC_ templates (strictly human / raider template, zero creatures)
        var sfNpcsById = sf.Npcs.ToDictionary(n => n.FormKey.ID);
        var raiderNpcsById = raiderTemplateMod != null
            ? raiderTemplateMod.Npcs.ToDictionary(n => n.FormKey.ID)
            : new Dictionary<uint, INpcGetter>();

        int npcCount = 0;
        if (root.TryGetProperty("npcs", out var npcsEl) && npcsEl.ValueKind == JsonValueKind.Array)
        {
            foreach (var nEl in npcsEl.EnumerateArray())
            {
                var npc = BuildHumanNpcFromSpec(
                    nEl, sfNpcsById, raiderNpcsById, raiderTemplateMod,
                    sfModKey, coreModKey, outModKey, usedIds, ownFactionIds, ownNpcIds, formIds);
                mod.Npcs.Add(npc);
                npcCount++;
            }
        }

        // 4. Persistent PlacedNpc (ACHR) inside holding cell
        int actorCount = 0;
        if (root.TryGetProperty("placed_actors", out var actorsEl) && actorsEl.ValueKind == JsonValueKind.Array)
        {
            if (holdingCell == null)
                throw new RefusalException("quest-spec has placed_actors but no holding_cell");
            foreach (var aEl in actorsEl.EnumerateArray())
            {
                uint aid = ParseLocalId(aEl, "local_id");
                ReserveId(usedIds, aid, "ACHR");
                string aedid = aEl.GetProperty("edid").GetString() ?? "";
                uint npcLocal = ParseLocalId(aEl, "npc_local_id");
                bool disabled = !aEl.TryGetProperty("initially_disabled", out var disEl) || disEl.GetBoolean();
                var rot = aEl.TryGetProperty("rot_rad", out var rotEl) && rotEl.ValueKind == JsonValueKind.Array
                    ? ReadVec3(rotEl, $"{aedid}.rot_rad")
                    : new P3Float(0f, 0f, 0f);
                var pos = new P3Float(0f, 0f, 0f);
                if (aEl.TryGetProperty("holding_pos", out var hpEl) && hpEl.ValueKind == JsonValueKind.Array)
                    pos = ReadVec3(hpEl, $"{aedid}.holding_pos");

                var achr = new PlacedNpc(new FormKey(outModKey, aid), release)
                {
                    EditorID = string.IsNullOrEmpty(aedid) ? null : aedid,
                    Base = new FormLink<INpcGetter>(new FormKey(outModKey, npcLocal)),
                    Position = pos,
                    Rotation = rot,
                };
                achr.MajorRecordFlagsRaw |= 0x400 | (disabled ? 0x800 : 0);
                holdingCell.Persistent.Add(achr);
                formIds[$"ACHR:{(string.IsNullOrEmpty(aedid) ? aid.ToString("X6") : aedid)}"] = aid;
                actorCount++;
            }
        }

        // 5. Persistent XMarker REFRs inside holding cell
        if (root.TryGetProperty("markers", out var mkEl) && mkEl.ValueKind == JsonValueKind.Array)
        {
            if (holdingCell == null)
                throw new RefusalException("quest-spec has markers but no holding_cell");
            foreach (var mEl in mkEl.EnumerateArray())
            {
                uint mid = ParseLocalId(mEl, "local_id");
                ReserveId(usedIds, mid, "MarkerREFR");
                string medid = mEl.GetProperty("edid").GetString() ?? "";
                var pos = new P3Float(0f, 0f, 0f);
                if (mEl.TryGetProperty("holding_pos", out var hpEl) && hpEl.ValueKind == JsonValueKind.Array)
                    pos = ReadVec3(hpEl, $"{medid}.holding_pos");
                var mr = new PlacedObject(new FormKey(outModKey, mid), release)
                {
                    EditorID = string.IsNullOrEmpty(medid) ? null : medid,
                    Base = new FormLinkNullable<IPlaceableObjectGetter>(new FormKey(sfModKey, SfXMarkerLocalId)),
                    Position = pos,
                    Rotation = new P3Float(0f, 0f, 0f),
                };
                mr.MajorRecordFlagsRaw |= 0x400;
                holdingCell.Persistent.Add(mr);
                formIds[$"REFR:{(string.IsNullOrEmpty(medid) ? mid.ToString("X6") : medid)}"] = mid;
            }
        }

        // 6. QUST record (non-start-game-enabled)
        var qEl = root.GetProperty("quest");
        uint qid = ParseLocalId(qEl, "local_id");
        ReserveId(usedIds, qid, "QUST");
        string qedid = qEl.GetProperty("edid").GetString() ?? throw new RefusalException("quest.edid missing");
        byte priority = qEl.TryGetProperty("priority", out var priEl) ? (byte)priEl.GetInt32() : (byte)76;

        var quest = new Quest(new FormKey(outModKey, qid), release)
        {
            EditorID = qedid,
            Name = qEl.TryGetProperty("full_name", out var qnEl) ? qnEl.GetString() : qedid,
            FormVersion = 581,
            Version2 = 12,
            Data = new QuestData
            {
                // Strictly NOT StartGameEnabled; gated by start_gate_glob.
                Flags = Quest.Flag.RunOnce | Quest.Flag.DisplaysInHud | Quest.Flag.AllowRepeatedStages,
                Priority = priority,
            },
        };
        quest.QuestType.SetTo(new FormKey(sfModKey, SfQuestTypeSideLocalId));

        // Stages + QSDT log entries (+ optional CTDA conditions)
        int stageCount = 0;
        int logCondCount = 0;
        foreach (var sEl in qEl.GetProperty("stages").EnumerateArray())
        {
            ushort stIdx = (ushort)sEl.GetProperty("index").GetInt32();
            var st = new QuestStage { Index = stIdx };
            if (sEl.TryGetProperty("stage_flags", out var sfEl) && sfEl.ValueKind == JsonValueKind.Number)
                st.Flags = (QuestStage.Flag)sfEl.GetByte();

            bool addedLog = false;
            if (sEl.TryGetProperty("log_entries", out var logsEl) && logsEl.ValueKind == JsonValueKind.Array)
            {
                foreach (var leEl in logsEl.EnumerateArray())
                {
                    var le = new QuestLogEntry();
                    if (leEl.TryGetProperty("flags", out var lfEl) && lfEl.ValueKind == JsonValueKind.Number)
                        le.Flags = (QuestLogEntry.Flag)lfEl.GetByte();
                    if (leEl.TryGetProperty("text", out var ltEl) && ltEl.ValueKind == JsonValueKind.String)
                    {
                        var txt = ltEl.GetString();
                        if (!string.IsNullOrEmpty(txt))
                            le.Entry = txt;
                    }
                    if (leEl.TryGetProperty("conditions", out var condsEl) && condsEl.ValueKind == JsonValueKind.Array)
                    {
                        foreach (var cEl in condsEl.EnumerateArray())
                        {
                            le.Conditions.Add(BuildConditionFromSpec(
                                cEl, quest.FormKey, sfModKey, coreModKey, outModKey, ownGlobalIds));
                            logCondCount++;
                        }
                    }
                    st.LogEntries.Add(le);
                    addedLog = true;
                }
            }
            if (!addedLog)
                st.LogEntries.Add(new QuestLogEntry { Flags = (QuestLogEntry.Flag)0 });
            quest.Stages.Add(st);
            stageCount++;
        }

        // Objectives + Target aliases
        int objCount = 0;
        foreach (var oEl in qEl.GetProperty("objectives").EnumerateArray())
        {
            ushort oid = (ushort)oEl.GetProperty("index").GetInt32();
            var qobj = new QuestObjective
            {
                Index = oid,
                Flags = oEl.TryGetProperty("flags", out var ofEl) && ofEl.ValueKind == JsonValueKind.Number
                    ? (QuestObjective.Flag)ofEl.GetUInt32()
                    : (QuestObjective.Flag)0,
                DisplayText = oEl.TryGetProperty("display_text", out var dtEl) ? dtEl.GetString() : "",
            };
            if (oEl.TryGetProperty("target_alias_ids", out var tgtsEl) && tgtsEl.ValueKind == JsonValueKind.Array)
            {
                foreach (var tidEl in tgtsEl.EnumerateArray())
                    qobj.Targets.Add(new QuestObjectiveTarget { AliasID = tidEl.GetInt32() });
            }
            quest.Objectives.Add(qobj);
            objCount++;
        }

        // Aliases (reference, location, collection)
        int aliasCount = 0;
        quest.Aliases = new ExtendedList<AQuestAlias>();
        foreach (var alEl in qEl.GetProperty("aliases").EnumerateArray())
        {
            uint alId = alEl.GetProperty("id").GetUInt32();
            string alName = alEl.GetProperty("name").GetString() ?? $"Alias_{alId}";
            string kind = alEl.TryGetProperty("kind", out var kEl) ? (kEl.GetString() ?? "reference") : "reference";
            uint rawFlags = alEl.TryGetProperty("flags", out var flEl) && flEl.ValueKind == JsonValueKind.Number
                ? flEl.GetUInt32()
                : 0u;
            bool isOpt = !alEl.TryGetProperty("optional", out var optEl) || optEl.GetBoolean();
            var aFlags = (AQuestAlias.Flag)rawFlags;
            if (isOpt)
                aFlags |= AQuestAlias.Flag.Optional;
            aFlags |= AQuestAlias.Flag.AllowReserved | AQuestAlias.Flag.AllowDisabled;

            uint? forcedLocal = TryParseLocalId(alEl, "forced_local_id");
            if (kind == "location")
            {
                var la = new QuestLocationAlias
                {
                    ID = alId,
                    Name = alName,
                    Flags = aFlags,
                };
                if (forcedLocal.HasValue)
                    la.SpecificLocation.SetTo(new FormKey(outModKey, forcedLocal.Value));
                quest.Aliases.Add(la);
            }
            else if (kind == "collection")
            {
                var innerRef = new QuestReferenceAlias
                {
                    ID = alId,
                    Name = alName,
                    Flags = aFlags | AQuestAlias.Flag.AllowDead,
                };
                if (forcedLocal.HasValue)
                    innerRef.ForcedReference = new FormLinkNullable<IPlacedGetter>(new FormKey(outModKey, forcedLocal.Value));
                var col = new CollectionAlias
                {
                    ID = alId,
                    MaxInitialFillCount = 0,
                    ALAM = 0,
                    ReferenceAlias = innerRef,
                };
                var qca = new QuestCollectionAlias();
                qca.Collection.Add(col);
                quest.Aliases.Add(qca);
            }
            else
            {
                var ra = new QuestReferenceAlias
                {
                    ID = alId,
                    Name = alName,
                    Flags = aFlags | AQuestAlias.Flag.AllowDead,
                };
                if (forcedLocal.HasValue)
                    ra.ForcedReference = new FormLinkNullable<IPlacedGetter>(new FormKey(outModKey, forcedLocal.Value));
                quest.Aliases.Add(ra);
            }
            aliasCount++;
        }

        // VMAD Script & Typed Properties
        string vmScriptId = qEl.GetProperty("script_name").GetString()
            ?? throw new RefusalException("quest.script_name missing");
        var scriptEntry = new ScriptEntry { Name = vmScriptId, Flags = ScriptEntry.Flag.Local };
        if (qEl.TryGetProperty("script_properties", out var propsEl) && propsEl.ValueKind == JsonValueKind.Object)
        {
            foreach (var prop in propsEl.EnumerateObject())
            {
                var sp = ConvertScriptProperty(prop.Name, prop.Value, sfModKey, coreModKey, outModKey);
                if (sp != null)
                    scriptEntry.Properties.Add(sp);
            }
        }
        var vmad = new QuestAdapter
        {
            Version = 6,
            ObjectFormat = 2,
            ExtraBindDataVersion = 3,
            Script = new ScriptEntry { Name = "", Flags = ScriptEntry.Flag.Local },
        };
        vmad.Scripts.Add(scriptEntry);
        quest.VirtualMachineAdapter = vmad;

        mod.Quests.Add(quest);
        formIds[$"QUST:{qedid}"] = qid;
        return (stageCount, objCount, aliasCount, npcCount, actorCount, logCondCount);
    }

    private static FormKey ParsePropertyFormKey(string raw, ModKey sfModKey, ModKey coreModKey, ModKey outModKey)
    {
        var t = raw.Trim();
        if (t.Contains(':'))
        {
            var parts = t.Split(':', 2);
            uint id = ParseHexU32(parts[1]) & 0xFFFFFFu;
            return ResolveKindAndId(parts[0].ToLowerInvariant(), id, sfModKey, coreModKey, outModKey);
        }
        uint full = ParseHexU32(t);
        uint hi = (full >> 24) & 0xFFu;
        uint lo = full & 0xFFFFFFu;
        if (t.StartsWith("0x", StringComparison.OrdinalIgnoreCase) && t.Length == 10)
        {
            if (hi == 0) return new FormKey(sfModKey, lo);
            if (hi == 1) return new FormKey(coreModKey, lo);
            return new FormKey(outModKey, lo);
        }
        return new FormKey(outModKey, lo);
    }

    private static ScriptProperty? ConvertScriptProperty(
        string name,
        JsonElement val,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey)
    {
        if (val.ValueKind == JsonValueKind.Null) return null;

        if (val.ValueKind == JsonValueKind.Object)
        {
            string kind = val.TryGetProperty("type", out var tEl) ? (tEl.GetString() ?? "object") : "object";
            if (kind == "object")
            {
                string src = val.TryGetProperty("kind", out var kEl) ? (kEl.GetString() ?? "own") : "own";
                uint lid = ParseLocalId(val, "local_id");
                return new ScriptObjectProperty
                {
                    Name = name,
                    Flags = ScriptProperty.Flag.Edited,
                    Object = new FormLink<IStarfieldMajorRecordGetter>(ResolveKindAndId(src, lid, sfModKey, coreModKey, outModKey)),
                    Alias = val.TryGetProperty("alias", out var alEl) ? (short)alEl.GetInt32() : (short)-1,
                    Unused = 0,
                };
            }
            if (kind == "string")
                return new ScriptStringProperty { Name = name, Flags = ScriptProperty.Flag.Edited, Data = val.GetProperty("value").GetString() ?? "" };
            if (kind == "int")
                return new ScriptIntProperty { Name = name, Flags = ScriptProperty.Flag.Edited, Data = val.GetProperty("value").GetInt32() };
            if (kind == "float")
                return new ScriptFloatProperty { Name = name, Flags = ScriptProperty.Flag.Edited, Data = val.GetProperty("value").GetSingle() };
            if (kind == "bool")
                return new ScriptBoolProperty { Name = name, Flags = ScriptProperty.Flag.Edited, Data = val.GetProperty("value").GetBoolean() };
            throw new RefusalException($"Unsupported script property object type '{kind}' for {name}");
        }

        if (val.ValueKind == JsonValueKind.String)
        {
            var s = val.GetString()!;
            if (s.StartsWith("0x", StringComparison.OrdinalIgnoreCase) || s.Contains(':'))
            {
                return new ScriptObjectProperty
                {
                    Name = name,
                    Flags = ScriptProperty.Flag.Edited,
                    Object = new FormLink<IStarfieldMajorRecordGetter>(ParsePropertyFormKey(s, sfModKey, coreModKey, outModKey)),
                    Alias = -1,
                    Unused = 0,
                };
            }
            return new ScriptStringProperty { Name = name, Flags = ScriptProperty.Flag.Edited, Data = s };
        }

        if (val.ValueKind == JsonValueKind.True || val.ValueKind == JsonValueKind.False)
            return new ScriptBoolProperty { Name = name, Flags = ScriptProperty.Flag.Edited, Data = val.GetBoolean() };

        if (val.ValueKind == JsonValueKind.Number)
        {
            if (val.TryGetInt32(out int iv) && !val.GetRawText().Contains('.') && !val.GetRawText().Contains('e') && !val.GetRawText().Contains('E'))
                return new ScriptIntProperty { Name = name, Flags = ScriptProperty.Flag.Edited, Data = iv };
            return new ScriptFloatProperty { Name = name, Flags = ScriptProperty.Flag.Edited, Data = val.GetSingle() };
        }

        if (val.ValueKind == JsonValueKind.Array)
        {
            var items = val.EnumerateArray().ToList();
            if (items.Count == 0)
                return new ScriptObjectListProperty { Name = name, Flags = ScriptProperty.Flag.Edited };

            var first = items[0];
            if (first.ValueKind == JsonValueKind.Number || first.ValueKind == JsonValueKind.Array)
            {
                var flist = new ScriptFloatListProperty { Name = name, Flags = ScriptProperty.Flag.Edited };
                foreach (var it in items)
                {
                    if (it.ValueKind == JsonValueKind.Array)
                    {
                        foreach (var sub in it.EnumerateArray())
                            flist.Data.Add(sub.GetSingle());
                    }
                    else
                    {
                        flist.Data.Add(it.GetSingle());
                    }
                }
                return flist;
            }
            if (first.ValueKind == JsonValueKind.String)
            {
                var fs = first.GetString() ?? "";
                if (fs.StartsWith("0x", StringComparison.OrdinalIgnoreCase) || fs.Contains(':'))
                {
                    var olist = new ScriptObjectListProperty { Name = name, Flags = ScriptProperty.Flag.Edited };
                    foreach (var it in items)
                    {
                        olist.Objects.Add(new ScriptObjectProperty
                        {
                            Object = new FormLink<IStarfieldMajorRecordGetter>(ParsePropertyFormKey(it.GetString()!, sfModKey, coreModKey, outModKey)),
                            Alias = -1,
                            Unused = 0,
                        });
                    }
                    return olist;
                }
                var slist = new ScriptStringListProperty { Name = name, Flags = ScriptProperty.Flag.Edited };
                foreach (var it in items) slist.Data.Add(it.GetString() ?? "");
                return slist;
            }
            if (first.ValueKind == JsonValueKind.Object)
            {
                var olist = new ScriptObjectListProperty { Name = name, Flags = ScriptProperty.Flag.Edited };
                foreach (var it in items)
                {
                    string src = it.TryGetProperty("kind", out var kEl) ? (kEl.GetString() ?? "own") : "own";
                    uint lid = ParseLocalId(it, "local_id");
                    olist.Objects.Add(new ScriptObjectProperty
                    {
                        Object = new FormLink<IStarfieldMajorRecordGetter>(ResolveKindAndId(src, lid, sfModKey, coreModKey, outModKey)),
                        Alias = -1,
                        Unused = 0,
                    });
                }
                return olist;
            }
        }

        throw new RefusalException($"Unsupported script property JSON shape for '{name}'");
    }

    private static VirtualMachineAdapter BuildPlacedObjectVmad(
        JsonElement vmadEl,
        ModKey sfModKey,
        ModKey coreModKey,
        ModKey outModKey)
    {
        string vmScriptId = vmadEl.GetProperty("script_name").GetString()
            ?? throw new RefusalException("vmad.script_name missing");
        var entry = new ScriptEntry { Name = vmScriptId, Flags = ScriptEntry.Flag.Local };
        if (vmadEl.TryGetProperty("properties", out var propsEl) && propsEl.ValueKind == JsonValueKind.Object)
        {
            foreach (var prop in propsEl.EnumerateObject())
            {
                var sp = ConvertScriptProperty(prop.Name, prop.Value, sfModKey, coreModKey, outModKey);
                if (sp != null)
                    entry.Properties.Add(sp);
            }
        }
        var vmad = new VirtualMachineAdapter
        {
            Version = 6,
            ObjectFormat = 2,
        };
        vmad.Scripts.Add(entry);
        return vmad;
    }

    public static BuildSummary Build(
        string sfPath,
        string corePath,
        string b10Path,
        string interiorsSpecPath,
        string? questSpecPath,
        string? raiderTemplatePath,
        string outPath,
        string? formIdsOutPath,
        IReadOnlyList<string>? extraMasterPaths = null)
    {
        if (!File.Exists(sfPath)) throw new RefusalException($"Starfield master not found: {sfPath}");
        if (!File.Exists(corePath)) throw new RefusalException($"Core master not found: {corePath}");
        if (!File.Exists(b10Path)) throw new RefusalException($"Source port plugin not found: {b10Path}");
        if (!File.Exists(interiorsSpecPath)) throw new RefusalException($"Interiors spec not found: {interiorsSpecPath}");
        if (!string.IsNullOrEmpty(questSpecPath) && !File.Exists(questSpecPath))
            throw new RefusalException($"Quest spec not found: {questSpecPath}");

        string pluginName = Path.GetFileName(outPath);
        if (!pluginName.EndsWith(".esm", StringComparison.OrdinalIgnoreCase))
            throw new RefusalException($"Output plugin must end with .esm: {pluginName}");

        using var specDoc = JsonDocument.Parse(File.ReadAllText(interiorsSpecPath));
        var root = specDoc.RootElement;

        var release = StarfieldRelease.Starfield;
        var sfModKey = ModKey.FromNameAndExtension(Path.GetFileName(sfPath));
        var coreModKey = ModKey.FromNameAndExtension(Path.GetFileName(corePath));
        var outModKey = ModKey.FromNameAndExtension(pluginName);

        var extraModKeys = new List<ModKey>();
        var extraMastersByName = new Dictionary<string, ModKey>(StringComparer.OrdinalIgnoreCase);
        var extraMasterMods = new List<IStarfieldModDisposableGetter>();
        var extraMasterItemIds = new Dictionary<ModKey, HashSet<uint>>();

        using var sf = StarfieldMod.CreateFromBinaryOverlay(sfPath, release);
        using var core = StarfieldMod.CreateFromBinaryOverlay(
            corePath, release, new BinaryReadParameters { MasterFlagsLookup = MasterStyles(sfModKey) });
        using var b10 = StarfieldMod.CreateFromBinaryOverlay(
            b10Path, release, new BinaryReadParameters { MasterFlagsLookup = MasterStyles(sfModKey) });
        IStarfieldModDisposableGetter? raiderMod = null;
        if (!string.IsNullOrEmpty(raiderTemplatePath))
        {
            if (!File.Exists(raiderTemplatePath))
                throw new RefusalException($"Raider template ESM not found: {raiderTemplatePath}");
            raiderMod = StarfieldMod.CreateFromBinaryOverlay(
                raiderTemplatePath, release, new BinaryReadParameters { MasterFlagsLookup = MasterStyles(sfModKey) });
        }

        try
        {
            if (extraMasterPaths != null)
            {
                var knownForRead = new List<ModKey> { sfModKey, coreModKey };
                foreach (var emp in extraMasterPaths)
                {
                    if (!File.Exists(emp))
                        throw new RefusalException($"Extra master not found: {emp}");
                    var emk = ModKey.FromNameAndExtension(Path.GetFileName(emp));
                    if (emk == sfModKey || emk == coreModKey || extraModKeys.Contains(emk))
                        throw new RefusalException($"Duplicate master in --extra-master: {emk.FileName}");
                    var em = StarfieldMod.CreateFromBinaryOverlay(
                        emp, release, new BinaryReadParameters { MasterFlagsLookup = MasterStyles(knownForRead.ToArray()) });
                    extraMasterMods.Add(em);
                    extraModKeys.Add(emk);
                    knownForRead.Add(emk);
                    extraMastersByName[emk.FileName.String] = emk;
                    var itemIds = new HashSet<uint>();
                    foreach (var x in em.Weapons) itemIds.Add(x.FormKey.ID);
                    foreach (var x in em.LeveledItems) itemIds.Add(x.FormKey.ID);
                    foreach (var x in em.Ammunitions) itemIds.Add(x.FormKey.ID);
                    foreach (var x in em.Armors) itemIds.Add(x.FormKey.ID);
                    foreach (var x in em.MiscItems) itemIds.Add(x.FormKey.ID);
                    foreach (var x in em.Ingestibles) itemIds.Add(x.FormKey.ID);
                    extraMasterItemIds[emk] = itemIds;
                }
            }

            var mod = new StarfieldMod(outModKey, release);
            mod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;
            mod.ModHeader.Author = "FO4SF ActOne";

            var usedIds = new HashSet<uint>();
            var formIds = new Dictionary<string, uint>(StringComparer.Ordinal);

            // 1. T1 Guard: Copy target WRLD & persistent TopCell headers verbatim from core (zero SubCells, zero core REFR overrides).
            uint coreWorldId = ParseLocalId(root, "core_worldspace_local_id");
            uint coreTopCellId = ParseLocalId(root, "core_persistent_cell_local_id");
            var srcWorld = core.Worldspaces.FirstOrDefault(w => w.FormKey.ID == coreWorldId)
                ?? throw new RefusalException($"Core WRLD 0x{coreWorldId:X6} not found in {coreModKey}");
            if (srcWorld.TopCell == null || srcWorld.TopCell.FormKey.ID != coreTopCellId)
                throw new RefusalException($"Core WRLD 0x{coreWorldId:X6} TopCell mismatch (expected 0x{coreTopCellId:X6})");

            var worldCopy = srcWorld.DeepCopy(new Worldspace.TranslationMask(defaultOn: true)
            {
                TopCell = new Cell.TranslationMask(defaultOn: false, onOverall: false),
                SubCells = new WorldspaceBlock.TranslationMask(defaultOn: false, onOverall: false),
            });
            worldCopy.SubCells.Clear();
            var topCellCopy = srcWorld.TopCell.DeepCopy(new Cell.TranslationMask(defaultOn: true)
            {
                Persistent = false,
                Temporary = false,
                NavigationMeshes = new NavigationMesh.TranslationMask(defaultOn: false, onOverall: false),
            });
            topCellCopy.Persistent.Clear();
            topCellCopy.Temporary.Clear();
            topCellCopy.NavigationMeshes.Clear();
            worldCopy.TopCell = topCellCopy;
            mod.Worldspaces.Add(worldCopy);

            // Index source port collections once
            var sfLightsById = sf.Lights.ToDictionary(l => l.FormKey.ID);
            var sfDoorsById = sf.Doors.ToDictionary(d => d.FormKey.ID);
            var sfAcousticSpacesById = sf.AcousticSpaces.ToDictionary(a => a.FormKey.ID);
            var corePlaceableIds = new HashSet<uint>();
            foreach (var x in core.Statics) corePlaceableIds.Add(x.FormKey.ID);
            foreach (var x in core.Activators) corePlaceableIds.Add(x.FormKey.ID);
            foreach (var x in core.Containers) corePlaceableIds.Add(x.FormKey.ID);
            foreach (var x in core.Doors) corePlaceableIds.Add(x.FormKey.ID);
            foreach (var x in core.Furniture) corePlaceableIds.Add(x.FormKey.ID);
            foreach (var x in core.MiscItems) corePlaceableIds.Add(x.FormKey.ID);
            foreach (var x in core.MoveableStatics) corePlaceableIds.Add(x.FormKey.ID);
            foreach (var x in core.StaticCollections) corePlaceableIds.Add(x.FormKey.ID);
            var b10CellsById = IndexInteriorCells(b10);
            var b10Statics = b10.Statics.ToDictionary(x => x.FormKey.ID);
            var b10Activators = b10.Activators.ToDictionary(x => x.FormKey.ID);
            var b10Containers = b10.Containers.ToDictionary(x => x.FormKey.ID);
            var b10Doors = b10.Doors.ToDictionary(x => x.FormKey.ID);
            var b10Furniture = b10.Furniture.ToDictionary(x => x.FormKey.ID);
            var b10Misc = b10.MiscItems.ToDictionary(x => x.FormKey.ID);
            var b10Mstt = b10.MoveableStatics.ToDictionary(x => x.FormKey.ID);
            var b10Terms = b10.Terminals.ToDictionary(x => x.FormKey.ID);
            var b10Tmlm = b10.TerminalMenus.ToDictionary(x => x.FormKey.ID);
            var b10Scol = b10.StaticCollections.ToDictionary(x => x.FormKey.ID);

            int totalCells = 0, totalCopiedBases = 0, totalCopiedRefs = 0, totalLightBases = 0, totalLightRefs = 0, totalExtDoors = 0, totalIntActors = 0;
            var ownFactionIds = new HashSet<uint>();
            var ownClassIds = new HashSet<uint>();
            var ownVoiceIds = new HashSet<uint>();
            var ownKeywordIds = new HashSet<uint>();
            var ownCombatStyleIds = new HashSet<uint>();
            var ownPackageIds = new HashSet<uint>();
            var ownFormListIds = new HashSet<uint>();
            var ownArmaIds = new HashSet<uint>();
            var ownArmoIds = new HashSet<uint>();
            var ownLeveledItemIds = new HashSet<uint>();
            var ownOutfitIds = new HashSet<uint>();
            var ownNpcIds = new HashSet<uint>();
            var ownPlacedRefIds = new HashSet<uint>();
            var sfNpcsById = sf.Npcs.ToDictionary(n => n.FormKey.ID);
            var raiderNpcsById = raiderMod != null
                ? raiderMod.Npcs.ToDictionary(n => n.FormKey.ID)
                : new Dictionary<uint, INpcGetter>();

            // Optional custom Factions (FACT), Classes (CLAS), VoiceTypes (VTYP), Keywords (KYWD),
            // CombatStyles (CSTY), Packages (PACK), FormLists (FLST), Apparel (ARMA/ARMO),
            // LeveledItems (LVLI), Outfits (OTFT), and human actor templates (NPC_)
            if (root.TryGetProperty("factions", out var facsEl) && facsEl.ValueKind == JsonValueKind.Array)
            {
                BuildFactionsFromArray(mod, facsEl, sfModKey, coreModKey, outModKey, usedIds, ownFactionIds, formIds);
            }
            if (root.TryGetProperty("classes", out var classesEl) && classesEl.ValueKind == JsonValueKind.Array)
            {
                BuildClassesFromArray(mod, sf, classesEl, sfModKey, coreModKey, outModKey, usedIds, ownClassIds, formIds);
            }
            if (root.TryGetProperty("voice_types", out var voicesEl) && voicesEl.ValueKind == JsonValueKind.Array)
            {
                BuildVoiceTypesFromArray(mod, voicesEl, outModKey, usedIds, ownVoiceIds, formIds);
            }
            if (root.TryGetProperty("keywords", out var kwsEl) && kwsEl.ValueKind == JsonValueKind.Array)
            {
                BuildKeywordsFromArray(mod, kwsEl, outModKey, usedIds, ownKeywordIds, formIds);
            }
            if (root.TryGetProperty("combat_styles", out var cstyArrEl) && cstyArrEl.ValueKind == JsonValueKind.Array)
            {
                BuildCombatStylesFromArray(mod, sf, cstyArrEl, outModKey, usedIds, ownCombatStyleIds, formIds);
            }
            if (root.TryGetProperty("packages", out var pkgsArrEl) && pkgsArrEl.ValueKind == JsonValueKind.Array)
            {
                BuildPackagesFromArray(
                    mod, sf, pkgsArrEl, sfModKey, coreModKey, outModKey, usedIds,
                    ownKeywordIds, ownCombatStyleIds, ownPackageIds, formIds);
            }
            if (root.TryGetProperty("armor_addons", out var armasEl) && armasEl.ValueKind == JsonValueKind.Array)
            {
                BuildArmorAddonsFromArray(mod, sf, armasEl, sfModKey, coreModKey, outModKey, usedIds, ownArmaIds, formIds);
            }
            if (root.TryGetProperty("armors", out var armosEl) && armosEl.ValueKind == JsonValueKind.Array)
            {
                BuildArmorsFromArray(mod, sf, armosEl, sfModKey, coreModKey, outModKey, usedIds, ownArmaIds, ownArmoIds, formIds);
            }
            if (root.TryGetProperty("leveled_items", out var lvlisEl) && lvlisEl.ValueKind == JsonValueKind.Array)
            {
                BuildLeveledItemsFromArray(
                    mod, lvlisEl, sfModKey, coreModKey, outModKey, usedIds,
                    ownArmoIds, ownLeveledItemIds, formIds, extraMastersByName, extraMasterItemIds);
            }
            if (root.TryGetProperty("outfits", out var outfitsEl) && outfitsEl.ValueKind == JsonValueKind.Array)
            {
                BuildOutfitsFromArray(
                    mod, outfitsEl, sfModKey, coreModKey, outModKey, usedIds,
                    ownArmoIds, ownLeveledItemIds, ownOutfitIds, formIds);
            }
            if (root.TryGetProperty("form_lists", out var flistsEl) && flistsEl.ValueKind == JsonValueKind.Array)
            {
                BuildFormListsFromArray(
                    mod, flistsEl, sfModKey, coreModKey, outModKey, usedIds,
                    ownFormListIds, formIds, extraMastersByName);
            }
            if (root.TryGetProperty("actor_templates", out var actTplsEl) && actTplsEl.ValueKind == JsonValueKind.Array)
            {
                foreach (var nEl in actTplsEl.EnumerateArray())
                {
                    var npc = BuildHumanNpcFromSpec(
                        nEl, sfNpcsById, raiderNpcsById, raiderMod,
                        sfModKey, coreModKey, outModKey, usedIds, ownFactionIds, ownNpcIds, formIds,
                        ownClassIds, ownVoiceIds, ownOutfitIds, extraMastersByName, extraMasterItemIds,
                        ownCombatStyleIds, ownPackageIds, ownFormListIds, ownLeveledItemIds, ownArmoIds);
                    mod.Npcs.Add(npc);
                }
            }

            // Optional custom MusicTracks (MUST) and MusicTypes (MUSC) allocated from spec
            var ownMusicTypes = new HashSet<uint>();
            var ownMusicTracks = new HashSet<uint>();
            if (root.TryGetProperty("music_tracks", out var mTracksEl) && mTracksEl.ValueKind == JsonValueKind.Array)
            {
                foreach (var mtEl in mTracksEl.EnumerateArray())
                {
                    uint mtId = ParseLocalId(mtEl, "local_id");
                    ReserveId(usedIds, mtId, "MUST");
                    string mtEdid = mtEl.GetProperty("edid").GetString()
                        ?? throw new RefusalException("music_tracks[].edid missing");
                    string startGuidStr = mtEl.GetProperty("start_guid").GetString()
                        ?? throw new RefusalException($"MUST {mtEdid} missing start_guid");
                    string? stopGuidStr = mtEl.TryGetProperty("stop_guid", out var sgEl) && sgEl.ValueKind == JsonValueKind.String
                        ? sgEl.GetString()
                        : null;
                    var track = new MusicTrack(new FormKey(outModKey, mtId), release)
                    {
                        EditorID = mtEdid,
                        Type = MusicTrack.TypeEnum.SingleTrack,
                        MTSH = new SoundReference
                        {
                            Start = WwiseGuidToStarfieldSoundGuid(startGuidStr),
                            Stop = !string.IsNullOrWhiteSpace(stopGuidStr)
                                ? WwiseGuidToStarfieldSoundGuid(stopGuidStr)
                                : Guid.Empty,
                        },
                        MSTF = new MemorySlice<byte>(new byte[] { 0 }),
                    };
                    mod.MusicTracks.Add(track);
                    ownMusicTracks.Add(mtId);
                    formIds[$"MUST:{mtEdid}"] = mtId;
                }
            }
            if (root.TryGetProperty("music_types", out var mTypesEl) && mTypesEl.ValueKind == JsonValueKind.Array)
            {
                foreach (var mcEl in mTypesEl.EnumerateArray())
                {
                    uint mcId = ParseLocalId(mcEl, "local_id");
                    ReserveId(usedIds, mcId, "MUSC");
                    string mcEdid = mcEl.GetProperty("edid").GetString()
                        ?? throw new RefusalException("music_types[].edid missing");
                    uint rawFlags = mcEl.TryGetProperty("flags", out var flEl) && flEl.ValueKind == JsonValueKind.Number
                        ? flEl.GetUInt32()
                        : 0x04u;
                    ushort priority = mcEl.TryGetProperty("priority", out var prEl) && prEl.ValueKind == JsonValueKind.Number
                        ? checked((ushort)prEl.GetUInt32())
                        : (ushort)80;
                    float duckDb = mcEl.TryGetProperty("ducking_db", out var dkEl) && dkEl.ValueKind == JsonValueKind.Number
                        ? dkEl.GetSingle()
                        : 0.0f;
                    float fadeDur = mcEl.TryGetProperty("fade_duration", out var fdEl) && fdEl.ValueKind == JsonValueKind.Number
                        ? fdEl.GetSingle()
                        : 4.0f;
                    var mtype = new MusicType(new FormKey(outModKey, mcId), release)
                    {
                        EditorID = mcEdid,
                        Flags = (MusicType.Flag)rawFlags,
                        Data = new MusicTypeData
                        {
                            Priority = priority,
                            DuckingDecibel = duckDb,
                        },
                        FadeDuration = fadeDur,
                        VNAM = new MemorySlice<byte>(new byte[8]),
                        UNAM = new MemorySlice<byte>(new byte[8]),
                        Tracks = new ExtendedList<IFormLinkGetter<IMusicTrackGetter>>(),
                    };
                    foreach (var trkIdEl in mcEl.GetProperty("track_local_ids").EnumerateArray())
                    {
                        uint trkLid = trkIdEl.ValueKind == JsonValueKind.Number
                            ? (trkIdEl.GetUInt32() & 0xFFFFFFu)
                            : (ParseHexU32(trkIdEl.GetString()!) & 0xFFFFFFu);
                        if (!ownMusicTracks.Contains(trkLid))
                            throw new RefusalException($"MUSC {mcEdid} references unknown MUST 0x{trkLid:X6}");
                        mtype.Tracks.Add(new FormLink<IMusicTrackGetter>(new FormKey(outModKey, trkLid)));
                    }
                    if (mtype.Tracks.Count == 0)
                        throw new RefusalException($"MUSC {mcEdid} has 0 tracks");
                    mod.MusicTypes.Add(mtype);
                    ownMusicTypes.Add(mcId);
                    formIds[$"MUSC:{mcEdid}"] = mcId;
                }
            }

            foreach (var cEl in root.GetProperty("cells").EnumerateArray())
            {
                uint newCellId = ParseLocalId(cEl, "new_cell_local_id");
                ReserveId(usedIds, newCellId, "CELL");
                string newCellEdid = cEl.GetProperty("new_cell_edid").GetString()
                    ?? throw new RefusalException("cell.new_cell_edid missing");
                uint b10CellId = ParseLocalId(cEl, "b10_cell_local_id");
                if (!b10CellsById.TryGetValue(b10CellId, out var srcCell))
                    throw new RefusalException($"Source interior CELL 0x{b10CellId:X6} not found in {b10Path}");

                // Location (carries encounter-zone level band & flags in Starfield LCTN DATA)
                var locEl = cEl.GetProperty("location");
                uint locId = ParseLocalId(locEl, "local_id");
                ReserveId(usedIds, locId, "LCTN");
                string locEdid = locEl.GetProperty("edid").GetString()!;
                var loc = new Location(new FormKey(outModKey, locId), release)
                {
                    EditorID = locEdid,
                    Name = locEl.TryGetProperty("name", out var lnEl) ? lnEl.GetString() : locEdid,
                };
                if ((locEl.TryGetProperty("encounter_zone", out var ezEl) && ezEl.ValueKind == JsonValueKind.Object)
                    || (cEl.TryGetProperty("encounter_zone", out ezEl) && ezEl.ValueKind == JsonValueKind.Object))
                {
                    sbyte rank = ezEl.TryGetProperty("rank", out var rkEl) ? checked((sbyte)rkEl.GetInt32()) : (sbyte)0;
                    sbyte minLv = ezEl.TryGetProperty("min_level", out var mnEl) ? checked((sbyte)mnEl.GetInt32()) : (sbyte)0;
                    byte rawFlags = ezEl.TryGetProperty("flags", out var flEl) ? checked((byte)flEl.GetUInt32()) : (byte)0;
                    sbyte maxLv = ezEl.TryGetProperty("max_level", out var mxEl) ? checked((sbyte)mxEl.GetInt32()) : (sbyte)0;
                    loc.Owner = new LocationOwnerData
                    {
                        FactionRank = rank,
                        EncounterMinLevel = minLv,
                        EncounterFlags = (LocationOwnerData.EncounterFlag)rawFlags,
                        EncounterMaxLevel = maxLv,
                    };
                }
                mod.Locations.Add(loc);
                formIds[$"LCTN:{locEdid}"] = locId;

                // LightingTemplate & ImageSpace
                var lgtm = BuildLgtm(sf, outModKey, cEl.GetProperty("lighting_template"), usedIds, formIds);
                mod.LightingTemplates.Add(lgtm);
                var imgs = BuildImgs(sf, outModKey, cEl.GetProperty("image_space"), usedIds, formIds);
                mod.ImageSpaces.Add(imgs);

                // Light bases
                foreach (var lbEl in cEl.GetProperty("light_bases").EnumerateArray())
                {
                    uint lbid = ParseLocalId(lbEl, "local_id");
                    ReserveId(usedIds, lbid, "LIGH");
                    string sfEdid = lbEl.GetProperty("sf_edid").GetString()!;
                    uint donorId = ParseLocalId(lbEl, "sf_donor_formid");
                    if (!sfLightsById.TryGetValue(donorId, out var donorLight))
                        throw new RefusalException($"Donor LIGH 0x{donorId:X6} not found");

                    var rec = (Light)donorLight.Duplicate(new FormKey(outModKey, lbid));
                    rec.EditorID = sfEdid;
                    var bb = lbEl.GetProperty("bounds");
                    rec.ObjectBounds = new ObjectBounds
                    {
                        First = new P3Float(bb[0][0].GetSingle(), bb[0][1].GetSingle(), bb[0][2].GetSingle()),
                        Second = new P3Float(bb[1][0].GetSingle(), bb[1][1].GetSingle(), bb[1][2].GetSingle()),
                    };
                    rec.Time = lbEl.GetProperty("time").GetInt32();
                    rec.Radius = ReadFinite(lbEl, "radius");
                    rec.Color = ReadRgba(lbEl.GetProperty("color"));
                    rec.Flags = (Light.Flag)lbEl.GetProperty("flags").GetUInt32();
                    rec.Type = (Light.LightType)lbEl.GetProperty("type").GetInt32();
                    rec.FalloffExponent = ReadFinite(lbEl, "falloff");
                    rec.FOV = ReadFinite(lbEl, "fov");
                    rec.NearClip = ReadFinite(lbEl, "near_clip");
                    var fl = lbEl.GetProperty("flicker");
                    rec.FlickerPeriod = fl[0].GetSingle();
                    rec.FlickerIntensityAmplitude = fl[1].GetSingle();
                    rec.FlickerMovementAmplitude = fl[2].GetSingle();
                    rec.FlickerEffect = (Light.FlickerEffectOption)lbEl.GetProperty("flicker_effect").GetInt32();
                    rec.PbrLuminousPowerLm = lbEl.GetProperty("lumens").GetUInt32();
                    rec.MajorRecordFlagsRaw = lbEl.GetProperty("random_anim_start").GetBoolean() ? 0x10000 : 0;
                    rec.Components.RemoveAll(c => c is ObjectWindowFilterComponent);
                    mod.Lights.Add(rec);
                    formIds[$"LIGH:{sfEdid}"] = lbid;
                    totalLightBases++;
                }

                // Copied source base records (pre-index b10 -> own FormID map so TERM.Menu remaps cleanly)
                var cellB10ToOwnMap = new Dictionary<uint, uint>();
                foreach (var cbEl in cEl.GetProperty("copied_bases").EnumerateArray())
                    cellB10ToOwnMap[ParseLocalId(cbEl, "b10_local_id")] = ParseLocalId(cbEl, "new_local_id");

                foreach (var cbEl in cEl.GetProperty("copied_bases").EnumerateArray())
                {
                    uint b10BaseId = ParseLocalId(cbEl, "b10_local_id");
                    uint newBaseId = ParseLocalId(cbEl, "new_local_id");
                    ReserveId(usedIds, newBaseId, "Base");
                    string sig = cbEl.GetProperty("sig").GetString()!;
                    string newEdid = cbEl.GetProperty("new_edid").GetString()!;
                    CopyBaseRecord(
                        mod, sfModKey, b10.ModKey, outModKey, sig, b10BaseId, newBaseId, newEdid,
                        cellB10ToOwnMap,
                        b10Statics, b10Activators, b10Containers, b10Doors, b10Furniture,
                        b10Misc, b10Mstt, b10Terms, b10Tmlm, b10Scol);
                    formIds[$"{sig}:{newEdid}"] = newBaseId;
                    totalCopiedBases++;
                }

                // Exterior door new bases (e.g. invisible non-z-fighting door clones) and extra door bases
                foreach (var edEl in cEl.GetProperty("exterior_doors").EnumerateArray())
                {
                    if (edEl.TryGetProperty("new_door_base", out var dbEl) && dbEl.ValueKind == JsonValueKind.Object)
                    {
                        uint dbId = ParseLocalId(dbEl, "local_id");
                        ReserveId(usedIds, dbId, "DOOR");
                        uint donorId = ParseLocalId(dbEl, "donor_formid");
                        if (!sfDoorsById.TryGetValue(donorId, out var donorDoor))
                            throw new RefusalException($"Donor DOOR 0x{donorId:X6} not found");
                        var dr = (Door)donorDoor.Duplicate(new FormKey(outModKey, dbId));
                        dr.EditorID = dbEl.GetProperty("edid").GetString()!;
                        dr.Name = dbEl.GetProperty("name").GetString()!;
                        dr.Flags = (Door.Flag)dbEl.GetProperty("flags_byte").GetByte();
                        dr.VirtualMachineAdapter = null;
                        if (dbEl.TryGetProperty("model", out var mdlEl) && mdlEl.ValueKind == JsonValueKind.String && !string.IsNullOrWhiteSpace(mdlEl.GetString()))
                        {
                            dr.Model = new Model { File = mdlEl.GetString()! };
                        }
                        if (dbEl.TryGetProperty("bounds_min", out var bMinEl) && dbEl.TryGetProperty("bounds_max", out var bMaxEl))
                        {
                            dr.ObjectBounds = new ObjectBounds
                            {
                                First = ReadVec3(bMinEl, $"DOOR {dr.EditorID} bounds_min"),
                                Second = ReadVec3(bMaxEl, $"DOOR {dr.EditorID} bounds_max"),
                            };
                        }
                        mod.Doors.Add(dr);
                        formIds[$"DOOR:{dr.EditorID}"] = dbId;
                    }
                }
                if (cEl.TryGetProperty("extra_door_bases", out var exDbArr) && exDbArr.ValueKind == JsonValueKind.Array)
                {
                    foreach (var dbEl in exDbArr.EnumerateArray())
                    {
                        uint dbId = ParseLocalId(dbEl, "local_id");
                        ReserveId(usedIds, dbId, "ExtraDOOR");
                        uint donorId = ParseLocalId(dbEl, "donor_formid");
                        if (!sfDoorsById.TryGetValue(donorId, out var donorDoor))
                            throw new RefusalException($"Donor DOOR 0x{donorId:X6} not found");
                        var dr = (Door)donorDoor.Duplicate(new FormKey(outModKey, dbId));
                        dr.EditorID = dbEl.GetProperty("edid").GetString()!;
                        dr.Name = dbEl.GetProperty("name").GetString()!;
                        dr.Flags = (Door.Flag)dbEl.GetProperty("flags_byte").GetByte();
                        dr.VirtualMachineAdapter = null;
                        if (dbEl.TryGetProperty("model", out var mdlEl) && mdlEl.ValueKind == JsonValueKind.String && !string.IsNullOrWhiteSpace(mdlEl.GetString()))
                        {
                            dr.Model = new Model { File = mdlEl.GetString()! };
                        }
                        if (dbEl.TryGetProperty("bounds_min", out var bMinEl) && dbEl.TryGetProperty("bounds_max", out var bMaxEl))
                        {
                            dr.ObjectBounds = new ObjectBounds
                            {
                                First = ReadVec3(bMinEl, $"DOOR {dr.EditorID} bounds_min"),
                                Second = ReadVec3(bMaxEl, $"DOOR {dr.EditorID} bounds_max"),
                            };
                        }
                        mod.Doors.Add(dr);
                        formIds[$"DOOR:{dr.EditorID}"] = dbId;
                    }
                }

                // Create interior CELL cloned from source header with new FormKey & mapped lighting
                var cell = (Cell)srcCell.Duplicate(new FormKey(outModKey, newCellId));
                cell.Persistent.Clear();
                cell.Temporary.Clear();
                cell.NavigationMeshes.Clear();
                cell.EditorID = newCellEdid;
                cell.Name = cEl.TryGetProperty("new_cell_name", out var cnEl) ? cnEl.GetString() : newCellEdid;
                cell.Flags = (cell.Flags ?? 0) | Cell.Flag.IsInteriorCell;
                cell.Location.SetTo(loc.FormKey);
                cell.LightingTemplate.SetTo(lgtm.FormKey);
                cell.ImageSpace.SetTo(imgs.FormKey);
                uint? aspcId = null;
                if (cEl.TryGetProperty("acoustic_space", out var asEl) && asEl.ValueKind == JsonValueKind.Object)
                    aspcId = TryParseLocalId(asEl, "local_id");
                else
                    aspcId = TryParseLocalId(cEl, "acoustic_space_local_id");
                if (aspcId.HasValue)
                {
                    if (!sfAcousticSpacesById.ContainsKey(aspcId.Value))
                        throw new RefusalException($"AcousticSpace 0x{aspcId.Value:X6} not found in {sfModKey}");
                    cell.AcousticSpace.SetTo(new FormKey(sfModKey, aspcId.Value));
                }
                else
                {
                    cell.AcousticSpace.Clear();
                }
                uint? muscLid = TryParseLocalId(cEl, "music_type_local_id");
                if (muscLid.HasValue)
                {
                    if (!ownMusicTypes.Contains(muscLid.Value))
                        throw new RefusalException($"CELL {newCellEdid} references unknown own MUSC 0x{muscLid.Value:X6}");
                    cell.Music.SetTo(new FormKey(outModKey, muscLid.Value));
                }
                else
                {
                    cell.Music.Clear();
                }
                cell.Water.Clear();

                var xl = cEl.GetProperty("cell_lighting");
                cell.Lighting = new CellLighting
                {
                    AmbientColor = ReadRgba(xl.GetProperty("ambient")),
                    DirectionalColor = ReadRgba(xl.GetProperty("directional")),
                    FogNearColor = ReadRgba(xl.GetProperty("fog_near_color")),
                    FogNear = ReadFinite(xl, "fog_near"),
                    FogFar = ReadFinite(xl, "fog_far"),
                    DirectionalRotationXY = xl.GetProperty("dir_rot_xy").GetInt32(),
                    DirectionalRotationZ = xl.GetProperty("dir_rot_z").GetInt32(),
                    DirectionalFade = ReadFinite(xl, "dir_fade"),
                    FogClipDistance = ReadFinite(xl, "fog_clip"),
                    FogPower = ReadFinite(xl, "fog_power"),
                    FogFarColor = ReadRgba(xl.GetProperty("fog_far_color")),
                    FogMax = ReadFinite(xl, "fog_max"),
                    LightFadeBegin = ReadFinite(xl, "light_fade_begin"),
                    LightFadeEnd = ReadFinite(xl, "light_fade_end"),
                    Unknown1 = unchecked((int)xl.GetProperty("inherit_flags").GetUInt32()),
                    NearHeightMid = ReadFinite(xl, "near_height_mid"),
                    NearHeightRange = ReadFinite(xl, "near_height_range"),
                    ForColorHighNear = ReadRgba(xl.GetProperty("fog_color_high_near")),
                    ForColorHighFar = ReadRgba(xl.GetProperty("fog_color_high_far")),
                    HighDensityScale = ReadFinite(xl, "high_density_scale"),
                    FogNearScale = ReadFinite(xl, "fog_near_scale"),
                    FogFarScale = ReadFinite(xl, "fog_far_scale"),
                    FogHighNearScale = ReadFinite(xl, "fog_high_near_scale"),
                    FogHighFarScale = ReadFinite(xl, "fog_high_far_scale"),
                    FarHeightMid = ReadFinite(xl, "far_height_mid"),
                    FarHeightRange = ReadFinite(xl, "far_height_range"),
                };

                var cellPlacedById = new Dictionary<uint, FormKey>();
                var pendingLinkedRefs = new List<(string Label, ExtendedList<LinkedReferences> List, JsonElement Spec)>();

                // Placed copied interior refs
                foreach (var crEl in cEl.GetProperty("copied_refs").EnumerateArray())
                {
                    uint rid = ParseLocalId(crEl, "new_local_id");
                    ReserveId(usedIds, rid, "REFR");
                    string bkind = crEl.GetProperty("base_kind").GetString()!;
                    uint blocal = ParseLocalId(crEl, "base_local_id");
                    var baseFk = ResolveKindAndId(bkind, blocal, sfModKey, coreModKey, outModKey);
                    bool persistent = crEl.GetProperty("persistent").GetBoolean();
                    bool disabled = crEl.TryGetProperty("disabled", out var disEl) && disEl.GetBoolean();
                    string edid = crEl.TryGetProperty("edid", out var eEl) ? (eEl.GetString() ?? "") : "";
                    float scale = crEl.TryGetProperty("scale", out var scEl) ? scEl.GetSingle() : 1.0f;

                    var obj = new PlacedObject(new FormKey(outModKey, rid), release)
                    {
                        EditorID = string.IsNullOrEmpty(edid) ? null : edid,
                        Base = new FormLinkNullable<IPlaceableObjectGetter>(baseFk),
                        Position = ReadVec3(crEl.GetProperty("pos"), $"ref 0x{rid:X6} pos"),
                        Rotation = ReadVec3(crEl.GetProperty("rot"), $"ref 0x{rid:X6} rot"),
                    };
                    if (Math.Abs(scale - 1.0f) > 1e-4f)
                        obj.Scale = scale;
                    if (persistent)
                        obj.MajorRecordFlagsRaw |= 0x400;
                    if (disabled)
                        obj.MajorRecordFlagsRaw |= 0x800;
                    if (crEl.TryGetProperty("xtel", out var xtEl) && xtEl.ValueKind == JsonValueKind.Object)
                        ApplyTeleport(obj, xtEl, outModKey);
                    if (crEl.TryGetProperty("vmad", out var vmEl) && vmEl.ValueKind == JsonValueKind.Object)
                        obj.VirtualMachineAdapter = BuildPlacedObjectVmad(vmEl, sfModKey, coreModKey, outModKey);
                    if (crEl.TryGetProperty("linked_refs", out var lrEl) && lrEl.ValueKind == JsonValueKind.Array)
                        pendingLinkedRefs.Add(($"REFR 0x{rid:X6}", obj.LinkedReferences, lrEl));

                    if (persistent) cell.Persistent.Add(obj);
                    else cell.Temporary.Add(obj);
                    ownPlacedRefIds.Add(rid);
                    cellPlacedById[rid] = obj.FormKey;
                    totalCopiedRefs++;
                }

                // Extra interior refs (e.g. autoload doors, primitives, patrol waypoints, terrain-core prop recoveries)
                if (cEl.TryGetProperty("extra_interior_refs", out var exEl) && exEl.ValueKind == JsonValueKind.Array)
                {
                    foreach (var xrEl in exEl.EnumerateArray())
                    {
                        uint rid = ParseLocalId(xrEl, "new_local_id");
                        ReserveId(usedIds, rid, "ExtraREFR");
                        string bkind = xrEl.GetProperty("base_kind").GetString()!;
                        uint blocal = ParseLocalId(xrEl, "base_local_id");
                        if (bkind == "core" && !corePlaceableIds.Contains(blocal))
                            throw new RefusalException($"Extra ref 0x{rid:X6} core base 0x{blocal:X6} not found in {coreModKey}");
                        var baseFk = ResolveKindAndId(bkind, blocal, sfModKey, coreModKey, outModKey);
                        bool persistent = xrEl.GetProperty("persistent").GetBoolean();
                        bool disabled = xrEl.TryGetProperty("disabled", out var disEl) && disEl.GetBoolean();
                        string edid = xrEl.TryGetProperty("edid", out var eEl) ? (eEl.GetString() ?? "") : "";
                        float scale = xrEl.TryGetProperty("scale", out var scEl) && scEl.ValueKind == JsonValueKind.Number
                            ? scEl.GetSingle()
                            : 1.0f;
                        if (!float.IsFinite(scale) || scale <= 0f)
                            throw new RefusalException($"Extra ref 0x{rid:X6} invalid scale {scale}");
                        var obj = new PlacedObject(new FormKey(outModKey, rid), release)
                        {
                            EditorID = string.IsNullOrEmpty(edid) ? null : edid,
                            Base = new FormLinkNullable<IPlaceableObjectGetter>(baseFk),
                            Position = ReadVec3(xrEl.GetProperty("pos"), $"extra ref 0x{rid:X6} pos"),
                            Rotation = ReadVec3(xrEl.GetProperty("rot"), $"extra ref 0x{rid:X6} rot"),
                        };
                        if (Math.Abs(scale - 1.0f) > 1e-4f) obj.Scale = scale;
                        if (persistent) obj.MajorRecordFlagsRaw |= 0x400;
                        if (disabled) obj.MajorRecordFlagsRaw |= 0x800;
                        if (xrEl.TryGetProperty("xtel", out var xtEl) && xtEl.ValueKind == JsonValueKind.Object)
                            ApplyTeleport(obj, xtEl, outModKey);
                        if (xrEl.TryGetProperty("vmad", out var vmEl) && vmEl.ValueKind == JsonValueKind.Object)
                            obj.VirtualMachineAdapter = BuildPlacedObjectVmad(vmEl, sfModKey, coreModKey, outModKey);
                        if (xrEl.TryGetProperty("primitive", out var prEl) && prEl.ValueKind == JsonValueKind.Object)
                            obj.Primitive = BuildPlacedPrimitiveFromSpec(prEl, $"extra ref 0x{rid:X6}");
                        if (xrEl.TryGetProperty("linked_refs", out var lrEl) && lrEl.ValueKind == JsonValueKind.Array)
                            pendingLinkedRefs.Add(($"ExtraREFR 0x{rid:X6}", obj.LinkedReferences, lrEl));
                        if (persistent) cell.Persistent.Add(obj);
                        else cell.Temporary.Add(obj);
                        ownPlacedRefIds.Add(rid);
                        cellPlacedById[rid] = obj.FormKey;
                        totalCopiedRefs++;
                    }
                }

                // Converted light refs
                foreach (var lrEl in cEl.GetProperty("light_refs").EnumerateArray())
                {
                    uint rid = ParseLocalId(lrEl, "local_id");
                    ReserveId(usedIds, rid, "LightREFR");
                    uint blocal = ParseLocalId(lrEl, "base_local_id");
                    uint carriedFlags = lrEl.GetProperty("carried_flags").GetUInt32();
                    if ((carriedFlags & ~AllowedRefCarriedFlags) != 0)
                        throw new RefusalException($"Light ref 0x{rid:X6} disallowed carried_flags 0x{carriedFlags:X}");
                    bool persistent = lrEl.GetProperty("persistent").GetBoolean();
                    bool disabled = lrEl.GetProperty("disabled").GetBoolean();

                    var obj = new PlacedObject(new FormKey(outModKey, rid), release)
                    {
                        Base = new FormLinkNullable<IPlaceableObjectGetter>(new FormKey(outModKey, blocal)),
                        Position = ReadVec3(lrEl.GetProperty("pos"), $"light 0x{rid:X6} pos"),
                        Rotation = ReadVec3(lrEl.GetProperty("rot"), $"light 0x{rid:X6} rot"),
                    };
                    float scale = lrEl.GetProperty("scale").GetSingle();
                    if (Math.Abs(scale - 1.0f) > 1e-4f) obj.Scale = scale;
                    int rawFlags = unchecked((int)carriedFlags);
                    if (disabled) rawFlags |= 0x800;
                    if (persistent) rawFlags |= 0x400;
                    obj.MajorRecordFlagsRaw = rawFlags;

                    if (lrEl.TryGetProperty("radius_delta", out var rdEl) && rdEl.ValueKind == JsonValueKind.Number)
                        obj.Radius = rdEl.GetSingle();

                    if (lrEl.TryGetProperty("lighting", out var lgEl) && lgEl.ValueKind == JsonValueKind.Object)
                    {
                        obj.Lighting = new PlacedObjectLighting
                        {
                            Fov90PlusMinus = ReadFinite(lgEl, "fov"),
                            Fade1PlusMinus = ReadFinite(lgEl, "fade"),
                            EndDistanceCap = 0f,
                            ShadowDepthBias = 0f,
                            NearClip = ReadFinite(lgEl, "near_clip"),
                            VolumetricIntensity = 0f,
                            Unknown1 = 0xABABABABu,
                            Unknown2 = 0xABABAB00u,
                        };
                    }

                    if (persistent) cell.Persistent.Add(obj);
                    else cell.Temporary.Add(obj);
                    ownPlacedRefIds.Add(rid);
                    cellPlacedById[rid] = obj.FormKey;
                    totalLightRefs++;
                }

                // Optional interior placed actors (PlacedNpc / ACHR — strictly authored HumanRace templates)
                if (cEl.TryGetProperty("interior_actors", out var iaEl) && iaEl.ValueKind == JsonValueKind.Array)
                {
                    foreach (var aEl in iaEl.EnumerateArray())
                    {
                        uint aid = ParseLocalId(aEl, "new_local_id");
                        ReserveId(usedIds, aid, "InteriorACHR");
                        uint npcLocal = ParseLocalId(aEl, "npc_local_id");
                        if (!ownNpcIds.Contains(npcLocal))
                            throw new RefusalException($"Interior ACHR 0x{aid:X6} references unknown or unauthored NPC_ 0x{npcLocal:X6}");
                        string aedid = aEl.TryGetProperty("edid", out var aeEl) ? (aeEl.GetString() ?? "") : "";
                        bool persistent = aEl.TryGetProperty("persistent", out var pEl) && pEl.GetBoolean();
                        bool disabled = aEl.TryGetProperty("disabled", out var dEl) && dEl.GetBoolean();
                        bool startsDead = aEl.TryGetProperty("starts_dead", out var sdEl) && sdEl.GetBoolean();
                        uint carriedFlags = aEl.TryGetProperty("carried_flags", out var cfEl) && cfEl.ValueKind == JsonValueKind.Number
                            ? cfEl.GetUInt32()
                            : 0u;
                        if ((carriedFlags & ~(0x200u | 0x400u | 0x800u)) != 0)
                            throw new RefusalException($"Interior ACHR 0x{aid:X6} disallowed carried_flags 0x{carriedFlags:X}");
                        float scale = aEl.TryGetProperty("scale", out var scEl) && scEl.ValueKind == JsonValueKind.Number
                            ? scEl.GetSingle()
                            : 1.0f;
                        if (!float.IsFinite(scale) || scale <= 0f)
                            throw new RefusalException($"Interior ACHR 0x{aid:X6} invalid scale {scale}");

                        var achr = new PlacedNpc(new FormKey(outModKey, aid), release)
                        {
                            EditorID = string.IsNullOrEmpty(aedid) ? null : aedid,
                            Base = new FormLink<INpcGetter>(new FormKey(outModKey, npcLocal)),
                            Position = ReadVec3(aEl.GetProperty("pos"), $"interior actor 0x{aid:X6} pos"),
                            Rotation = ReadVec3(aEl.GetProperty("rot"), $"interior actor 0x{aid:X6} rot"),
                        };
                        if (Math.Abs(scale - 1.0f) > 1e-4f)
                            achr.Scale = scale;
                        int rawFlags = unchecked((int)carriedFlags);
                        if (startsDead) rawFlags |= 0x200;
                        if (persistent) rawFlags |= 0x400;
                        if (disabled) rawFlags |= 0x800;
                        achr.MajorRecordFlagsRaw = rawFlags;

                        if (aEl.TryGetProperty("level_mod", out var lmEl) && lmEl.ValueKind == JsonValueKind.Number)
                            achr.LevelModifier = (Level)lmEl.GetInt32();

                        if (aEl.TryGetProperty("enable_parent", out var epEl) && epEl.ValueKind == JsonValueKind.Object)
                        {
                            string pKind = epEl.TryGetProperty("parent_kind", out var pkEl) && pkEl.ValueKind == JsonValueKind.String
                                ? pkEl.GetString()!
                                : "own";
                            uint pLid = ParseLocalId(epEl, "parent_local_id");
                            if (pKind == "own" && !ownPlacedRefIds.Contains(pLid))
                                throw new RefusalException($"Interior ACHR 0x{aid:X6} enable_parent references unknown own REFR 0x{pLid:X6}");
                            uint epFlags = epEl.TryGetProperty("flags", out var epfEl) && epfEl.ValueKind == JsonValueKind.Number
                                ? epfEl.GetUInt32()
                                : 0u;
                            var ep = new EnableParent
                            {
                                Flags = (EnableParent.Flag)epFlags,
                            };
                            ep.Reference.SetTo(ResolveKindAndId(pKind, pLid, sfModKey, coreModKey, outModKey));
                            achr.EnableParent = ep;
                        }

                        if (aEl.TryGetProperty("linked_refs", out var lrEl) && lrEl.ValueKind == JsonValueKind.Array)
                            pendingLinkedRefs.Add(($"InteriorACHR 0x{aid:X6}", achr.LinkedReferences, lrEl));

                        if (persistent) cell.Persistent.Add(achr);
                        else cell.Temporary.Add(achr);
                        cellPlacedById[aid] = achr.FormKey;
                        formIds[$"ACHR:{(string.IsNullOrEmpty(aedid) ? aid.ToString("X6") : aedid)}"] = aid;
                        totalIntActors++;
                    }
                }

                // Second pass: resolve all cell-internal XLKR (linked_refs) after all REFRs and ACHRs exist
                foreach (var (lbl, dstList, lrSpec) in pendingLinkedRefs)
                {
                    ApplyLinkedReferences(
                        lbl, dstList, lrSpec,
                        sfModKey, coreModKey, outModKey, ownKeywordIds, cellPlacedById);
                }

                // Exterior doors placed into core persistent TopCell
                foreach (var edEl in cEl.GetProperty("exterior_doors").EnumerateArray())
                {
                    var erEl = edEl.GetProperty("ext_ref");
                    uint rid = ParseLocalId(erEl, "local_id");
                    ReserveId(usedIds, rid, "ExtDoorREFR");
                    string bkind = erEl.GetProperty("base_kind").GetString()!;
                    uint blocal = ParseLocalId(erEl, "base_local_id");
                    string edid = erEl.GetProperty("edid").GetString()!;
                    var obj = new PlacedObject(new FormKey(outModKey, rid), release)
                    {
                        EditorID = edid,
                        Base = new FormLinkNullable<IPlaceableObjectGetter>(ResolveKindAndId(bkind, blocal, sfModKey, coreModKey, outModKey)),
                        Position = ReadVec3(erEl.GetProperty("pos"), $"ext door {edid} pos"),
                        Rotation = ReadVec3(erEl.GetProperty("rot"), $"ext door {edid} rot"),
                    };
                    obj.MajorRecordFlagsRaw |= 0x400;
                    ApplyTeleport(obj, erEl.GetProperty("xtel"), outModKey);
                    if (erEl.TryGetProperty("vmad", out var vmEl) && vmEl.ValueKind == JsonValueKind.Object)
                        obj.VirtualMachineAdapter = BuildPlacedObjectVmad(vmEl, sfModKey, coreModKey, outModKey);
                    worldCopy.TopCell.Persistent.Add(obj);
                    formIds[$"REFR:{edid}"] = rid;
                    totalExtDoors++;
                }

                // Seed deterministic NAVM FormIDs for interior_navmesh.py
                if (cEl.TryGetProperty("navm_seeds", out var nsEl) && nsEl.ValueKind == JsonValueKind.Object)
                {
                    foreach (var kv in nsEl.EnumerateObject())
                    {
                        uint nid = kv.Value.ValueKind == JsonValueKind.Number
                            ? kv.Value.GetUInt32()
                            : ParseHexU32(kv.Value.GetString()!);
                        formIds[kv.Name] = nid & 0xFFFFFFu;
                    }
                }

                AddCellToMod(mod, cell);
                formIds[$"CELL:{newCellEdid}"] = newCellId;
                totalCells++;
            }

            // 2. Optional quest spec (Pass 2)
            bool hasQuest = false;
            int qStages = 0, qObjs = 0, qAliases = 0, qNpcs = 0, qActors = 0, qLogConds = 0;
            if (!string.IsNullOrEmpty(questSpecPath))
            {
                (qStages, qObjs, qAliases, qNpcs, qActors, qLogConds) = BuildQuestFromSpec(
                    mod, sf, raiderMod, sfModKey, coreModKey, outModKey, questSpecPath, usedIds, ownFactionIds, ownNpcIds, formIds);
                hasQuest = true;
            }

            uint maxId = usedIds.Count > 0 ? usedIds.Max() : 0x800u;
            if (formIds.Count > 0)
                maxId = Math.Max(maxId, formIds.Values.Max());
            mod.ModHeader.Stats.NextFormID = maxId + 1;

            var outDir = Path.GetDirectoryName(Path.GetFullPath(outPath));
            if (!string.IsNullOrEmpty(outDir)) Directory.CreateDirectory(outDir);

            var masters = new[] { sfModKey, coreModKey }.Concat(extraModKeys).ToArray();
            mod.BeginWrite.ToPath(outPath)
                .WithLoadOrder(masters)
                .WithKnownMasters(masters.Select(m => new KeyedMasterStyle(m, MasterStyle.Full)).ToArray())
                .WithExtraIncludedMasters(masters)
                .Write();

            // Verify written masters match [Starfield, Core, ...extraMasters] in exact order.
            using var verify = StarfieldMod.CreateFromBinaryOverlay(
                outPath, release, new BinaryReadParameters { MasterFlagsLookup = MasterStyles(masters) });
            var writtenMasters = verify.ModHeader.MasterReferences.Select(m => m.Master.FileName.String).ToList();
            bool mastersMatch = writtenMasters.Count == masters.Length;
            for (int mi = 0; mastersMatch && mi < masters.Length; mi++)
                mastersMatch = writtenMasters[mi].Equals(masters[mi].FileName.String, StringComparison.OrdinalIgnoreCase);
            if (!mastersMatch)
            {
                throw new RefusalException(
                    $"Master-list violation in written plugin: [{string.Join(", ", writtenMasters)}] (expected [{string.Join(", ", masters.Select(m => m.FileName.String))}])");
            }

            if (!string.IsNullOrEmpty(formIdsOutPath))
            {
                var ordered = formIds.OrderBy(kv => kv.Value).ThenBy(kv => kv.Key, StringComparer.Ordinal)
                    .ToDictionary(kv => kv.Key, kv => kv.Value);
                File.WriteAllText(
                    formIdsOutPath,
                    JsonSerializer.Serialize(ordered, new JsonSerializerOptions { WriteIndented = true }) + "\n",
                    new UTF8Encoding(false));
            }

            return new BuildSummary(
                outPath,
                new FileInfo(outPath).Length,
                totalCells,
                totalCopiedBases,
                totalCopiedRefs,
                totalLightBases,
                totalLightRefs,
                totalExtDoors,
                hasQuest,
                qStages,
                qObjs,
                qAliases,
                qNpcs,
                qActors,
                totalIntActors,
                qLogConds);
        }
        finally
        {
            foreach (var em in extraMasterMods) em.Dispose();
            raiderMod?.Dispose();
        }
    }
}

public static class ActOneSelfTest
{
    private static byte[] PackChunk(string tag, byte[] payload)
    {
        var buf = new byte[8 + payload.Length];
        Encoding.ASCII.GetBytes(tag, buf.AsSpan(0, 4));
        BitConverter.TryWriteBytes(buf.AsSpan(4, 4), (uint)payload.Length);
        payload.CopyTo(buf, 8);
        return buf;
    }

    private static byte[] MakeSyntheticRefl()
    {
        var names = new[]
        {
            "TESImageSpace", "Settings", "ImageSpaceSettings", "Cinematic", "CinematicSettings",
            "Brightness", "FloatValue", "Op", "Value", "BlendAmount",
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

        var cFloat = MakeClas("FloatValue",
            ("Op", unchecked((int)0xFFFFFF02u)),
            ("Value", unchecked((int)0xFFFFFF11u)),
            ("BlendAmount", unchecked((int)0xFFFFFF11u)));
        var cCin = MakeClas("CinematicSettings", ("Brightness", strOff["FloatValue"]));
        var cSet = MakeClas("ImageSpaceSettings", ("Cinematic", strOff["CinematicSettings"]));
        var cRoot = MakeClas("TESImageSpace", ("Settings", strOff["ImageSpaceSettings"]));

        var opBytes = Encoding.ASCII.GetBytes("Replace\0");
        var objt = new List<byte>();
        objt.AddRange(BitConverter.GetBytes((uint)strOff["TESImageSpace"]));
        objt.AddRange(BitConverter.GetBytes((ushort)opBytes.Length));
        objt.AddRange(opBytes);
        objt.AddRange(BitConverter.GetBytes(1.0f));
        objt.AddRange(BitConverter.GetBytes(1.0f));

        var chunks = new[] { PackChunk("STRT", strt.ToArray()), cFloat, cCin, cSet, cRoot, PackChunk("OBJT", objt.ToArray()) };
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
        var dir = workDir ?? Path.Combine(Path.GetTempPath(), $"actone_selftest_{Guid.NewGuid():N}");
        Directory.CreateDirectory(dir);
        var release = StarfieldRelease.Starfield;

        // 1. Synthetic Starfield master (written inside temp workDir only)
        var sfKey = ModKey.FromNameAndExtension("SynthSF.esm");
        var sfMod = new StarfieldMod(sfKey, release);
        sfMod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;
        sfMod.Races.Add(new Race(new FormKey(sfKey, 0x00347Du), release) { EditorID = "SynthHumanRace" });
        sfMod.ActorValueInformation.Add(new ActorValueInformation(new FormKey(sfKey, 0x000810u), release) { EditorID = "SynthAvPrimary" });
        sfMod.ActorValueInformation.Add(new ActorValueInformation(new FormKey(sfKey, 0x000811u), release) { EditorID = "SynthAvFlag" });
        sfMod.Npcs.Add(new Npc(new FormKey(sfKey, 0x01169Cu), release)
        {
            EditorID = "SynthHumanNpc",
            ShortName = "SynthDonorShort",
            LongName = "SynthDonorLong",
            Race = new FormLink<IRaceGetter>(new FormKey(sfKey, 0x00347Du)),
            Properties = new ExtendedList<ObjectProperty>
            {
                new ObjectProperty
                {
                    ActorValue = new FormLink<IActorValueInformationGetter>(new FormKey(sfKey, 0x000810u)),
                    Value = 0.0f,
                },
            },
        });
        sfMod.LightingTemplates.Add(new LightingTemplate(new FormKey(sfKey, 0x06BCF8u), release)
        {
            EditorID = "SynthDonorLT",
            Unused = new MemorySlice<byte>(new byte[32]),
            DirectionalAmbientColors = new AmbientColors(),
        });
        sfMod.ImageSpaces.Add(new ImageSpace(new FormKey(sfKey, 0x122393u), release)
        {
            EditorID = "SynthDonorIS",
            Reflection = new MemorySlice<byte>(MakeSyntheticRefl()),
        });
        sfMod.Lights.Add(new Light(new FormKey(sfKey, 0x12A74Bu), release) { EditorID = "SynthOmni", Radius = 2f });
        sfMod.Doors.Add(new Door(new FormKey(sfKey, 0x044A68u), release) { EditorID = "SynthInvisDoor", Flags = Door.Flag.Hidden });
        sfMod.Doors.Add(new Door(new FormKey(sfKey, 0x01ED77u), release) { EditorID = "SynthAutoDoor", Flags = Door.Flag.Automatic });
        sfMod.AcousticSpaces.Add(new AcousticSpace(new FormKey(sfKey, 0x000950u), release) { EditorID = "SynthCaveAspc" });
        sfMod.Factions.Add(new Faction(new FormKey(sfKey, 0x01C21Cu), release) { EditorID = "SynthPlayerFaction" });
        sfMod.Activators.Add(new Mutagen.Bethesda.Starfield.Activator(new FormKey(sfKey, 0x0089B5u), release) { EditorID = "SynthSandboxPrim" });
        sfMod.IdleMarkers.Add(new IdleMarker(new FormKey(sfKey, 0x002CE2u), release) { EditorID = "SynthPatrolMarker" });
        sfMod.CombatStyles.Add(new CombatStyle(new FormKey(sfKey, 0x0545F1u), release)
        {
            EditorID = "SynthDonorCsty",
            OffensiveMult = ActOneBuilder.FloatToCstyPercent(0.5f),
            DefensiveMult = ActOneBuilder.FloatToCstyPercent(0.5f),
            RangedAccuracyMult = ActOneBuilder.FloatToCstyPercent(0.5f),
        });
        var synthPatrolDonor = new Package(new FormKey(sfKey, 0x020482u), release)
        {
            EditorID = "SynthDonorPatrolPack",
            Type = Package.Types.Package,
            Flags = Package.Flag.WeaponDrawn,
        };
        synthPatrolDonor.Data[0] = new PackageDataTarget
        {
            Type = PackageDataTarget.Types.SingleRef,
            Target = new PackageTargetLinkedReference { Keyword = new FormLink<IKeywordGetter>(FormKey.Null) },
        };
        sfMod.Packages.Add(synthPatrolDonor);
        var synthHoldDonor = new Package(new FormKey(sfKey, 0x00D8CDu), release)
        {
            EditorID = "SynthDonorHoldPack",
            Type = Package.Types.Package,
        };
        synthHoldDonor.Conditions.Add(new ConditionFloat
        {
            CompareOperator = CompareOperator.EqualTo,
            ComparisonValue = 1.0f,
            Data = new IsInInteriorConditionData { RunOnType = Condition.RunOnType.Subject },
        });
        synthHoldDonor.Data[0] = new PackageDataLocation
        {
            Location = new LocationTargetRadius
            {
                Target = new LocationTarget(),
                Radius = BitConverter.SingleToUInt32Bits(10.0f),
            },
        };
        sfMod.Packages.Add(synthHoldDonor);
        sfMod.ModHeader.Stats.NextFormID = 0x130000u;
        var sfPath = Path.Combine(dir, sfKey.FileName);
        sfMod.BeginWrite.ToPath(sfPath).WithNoLoadOrder().Write();

        // 2. Synthetic Core master with WRLD 0x000803, TopCell 0x001805, and a reusable core STAT
        var coreKey = ModKey.FromNameAndExtension("SynthCore.esm");
        var coreMod = new StarfieldMod(coreKey, release);
        coreMod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;
        coreMod.Statics.Add(new Static(new FormKey(coreKey, 0x001001u), release) { EditorID = "SynthCoreProp" });
        var wrld = new Worldspace(new FormKey(coreKey, 0x000803u), release)
        {
            EditorID = "SynthWorld",
            Flags = Worldspace.Flag.SmallWorld,
            TopCell = new Cell(new FormKey(coreKey, 0x001805u), release) { EditorID = "SynthWorldTopCell" },
        };
        coreMod.Worldspaces.Add(wrld);
        coreMod.ModHeader.Stats.NextFormID = 0x002000u;
        var corePath = Path.Combine(dir, coreKey.FileName);
        coreMod.BeginWrite.ToPath(corePath)
            .WithLoadOrder(sfKey)
            .WithKnownMasters(new KeyedMasterStyle(sfKey, MasterStyle.Full))
            .WithExtraIncludedMasters(sfKey)
            .Write();

        // 3. Synthetic source port with 1 interior cell + 1 static + 1 door
        var b10Key = ModKey.FromNameAndExtension("SynthPort.esm");
        var b10Mod = new StarfieldMod(b10Key, release);
        b10Mod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;
        var sProp = new Static(new FormKey(b10Key, 0x000900u), release) { EditorID = "SynthProp" };
        var sDoor = new Door(new FormKey(b10Key, 0x000901u), release) { EditorID = "SynthDoor" };
        b10Mod.Statics.Add(sProp);
        b10Mod.Doors.Add(sDoor);
        var sCell = new Cell(new FormKey(b10Key, 0x000910u), release)
        {
            EditorID = "SynthSrcCell",
            Flags = Cell.Flag.IsInteriorCell,
        };
        var blk = new CellBlock { BlockNumber = 0, GroupType = GroupTypeEnum.InteriorCellBlock };
        var sub = new CellSubBlock { BlockNumber = 1, GroupType = GroupTypeEnum.InteriorCellSubBlock };
        sub.Cells.Add(sCell);
        blk.SubBlocks.Add(sub);
        b10Mod.Cells.Records.Add(blk);
        b10Mod.ModHeader.Stats.NextFormID = 0x000A00u;
        var b10Path = Path.Combine(dir, b10Key.FileName);
        b10Mod.BeginWrite.ToPath(b10Path)
            .WithLoadOrder(sfKey)
            .WithKnownMasters(new KeyedMasterStyle(sfKey, MasterStyle.Full))
            .WithExtraIncludedMasters(sfKey)
            .Write();

        // 4. Synthetic interiors_spec.json + quest_spec.json
        var interiorsSpec = new
        {
            core_worldspace_local_id = "0x000803",
            core_persistent_cell_local_id = "0x001805",
            music_tracks = new[]
            {
                new
                {
                    local_id = "0x050002",
                    edid = "Synth_MusTrack01",
                    start_guid = "{11111111-2222-3333-4444-555555555555}",
                    stop_guid = "{66666666-7777-8888-9999-AAAAAAAAAAAA}",
                },
            },
            music_types = new[]
            {
                new
                {
                    local_id = "0x050001",
                    edid = "Synth_MusTypeA",
                    flags = 0x04u,
                    priority = 80u,
                    ducking_db = 0.0f,
                    fade_duration = 4.0f,
                    track_local_ids = new[] { "0x050002" },
                },
            },
            factions = new[]
            {
                new
                {
                    local_id = "0x027001",
                    edid = "SynthHostileFaction",
                    name = "Synth Hostiles",
                    relations = new[]
                    {
                        new { target_kind = "starfield", target_local_id = "0x01C21C", reaction = "enemy", modifier = 0 },
                        new { target_kind = "own", target_local_id = "0x027001", reaction = "ally", modifier = 0 },
                    },
                },
            },
            actor_templates = new[]
            {
                new
                {
                    local_id = "0x027010",
                    edid = "SynthHostileHuman",
                    full_name = "Synth Guard",
                    template_source = "starfield_human",
                    template_id = "0x01169C",
                    female = false,
                    aggression = "aggressive",
                    confidence = "brave",
                    energy_level = 50,
                    assistance = "helps_allies",
                    factions = new[] { new { kind = "own", local_id = "0x027001", rank = 0 } },
                    properties = new[]
                    {
                        new { kind = "starfield", local_id = "0x000810", value = 65.0f },
                        new { kind = "starfield", local_id = "0x000811", value = 1.0f },
                    },
                },
            },
            cells = new[]
            {
                new
                {
                    new_cell_local_id = "0x020001",
                    new_cell_edid = "Synth_IntCell",
                    new_cell_name = "Synth Interior",
                    b10_cell_local_id = "0x000910",
                    acoustic_space = new { kind = "starfield", local_id = "0x000950" },
                    music_type_local_id = "0x050001",
                    location = new
                    {
                        local_id = "0x020006",
                        edid = "SynthLoc",
                        name = "Synth Loc",
                        encounter_zone = new { rank = 0, min_level = 4, flags = 0u, max_level = 9 },
                    },
                    lighting_template = new
                    {
                        local_id = "0x020002", edid = "SynthLGTM", donor_formid = "0x06BCF8",
                        ambient = new[] { 10, 12, 14 }, directional = new[] { 0, 0, 0 }, fog_near_color = new[] { 5, 5, 5 },
                        fog_near = 1.0f, fog_far = 50.0f, dir_rot_xy = 0, dir_rot_z = 0, dir_fade = 1.0f,
                        fog_clip = 0.0f, fog_power = 1.0f, fog_far_color = new[] { 0, 0, 0 }, fog_max = 1.0f,
                        light_fade_begin = 10.0f, light_fade_end = 20.0f, flags = 0x79Fu,
                        near_height_mid = 0.0f, near_height_range = 0.0f,
                        fog_color_high_near = new[] { 0, 0, 0 }, fog_color_high_far = new[] { 0, 0, 0 },
                        high_density_scale = 1.0f, fog_near_scale = 1.0f, fog_far_scale = 1.0f,
                        fog_high_near_scale = 1.0f, fog_high_far_scale = 1.0f,
                        dalc = new
                        {
                            x_plus = new[] { 20, 20, 20 }, x_minus = new[] { 10, 10, 10 },
                            y_plus = new[] { 20, 20, 20 }, y_minus = new[] { 10, 10, 10 },
                            z_plus = new[] { 30, 30, 30 }, z_minus = new[] { 5, 5, 5 },
                        },
                    },
                    image_space = new
                    {
                        local_id = "0x020003", edid = "SynthIMGS", donor_formid = "0x122393",
                        refl_float_patches = new Dictionary<string, float>
                        {
                            ["TESImageSpace.Settings.Cinematic.Brightness.Value"] = 1.05f,
                        },
                    },
                    cell_lighting = new
                    {
                        ambient = new[] { 10, 12, 14 }, directional = new[] { 0, 0, 0 }, fog_near_color = new[] { 5, 5, 5 },
                        fog_near = 1.0f, fog_far = 50.0f, dir_rot_xy = 0, dir_rot_z = 0, dir_fade = 1.0f,
                        fog_clip = 0.0f, fog_power = 1.0f, fog_far_color = new[] { 0, 0, 0 }, fog_max = 1.0f,
                        light_fade_begin = 10.0f, light_fade_end = 20.0f, inherit_flags = 0x7FFu,
                        near_height_mid = 0.0f, near_height_range = 0.0f,
                        fog_color_high_near = new[] { 0, 0, 0 }, fog_color_high_far = new[] { 0, 0, 0 },
                        high_density_scale = 1.0f, fog_near_scale = 1.0f, fog_far_scale = 1.0f,
                        fog_high_near_scale = 1.0f, fog_high_far_scale = 1.0f,
                        far_height_mid = 0.0f, far_height_range = 0.0f,
                    },
                    light_bases = new[]
                    {
                        new
                        {
                            local_id = "0x020010", sf_edid = "SynthLigh01", sf_donor_formid = "0x12A74B",
                            time = -1, radius = 3.5f, color = new[] { 255, 220, 180 }, flags = 1u, type = 0,
                            falloff = 1.0f, fov = 90.0f, near_clip = 0.1f,
                            flicker = new[] { 0.0f, 0.0f, 0.0f }, flicker_effect = 0, lumens = 4000u,
                            bounds = new[] { new[] { -0.1f, -0.1f, -0.1f }, new[] { 0.1f, 0.1f, 0.1f } },
                            random_anim_start = false,
                        },
                    },
                    light_refs = new[]
                    {
                        new
                        {
                            local_id = "0x022000", base_local_id = "0x020010",
                            pos = new[] { 1.0f, 2.0f, 3.0f }, rot = new[] { 0.0f, 0.0f, 0.0f },
                            scale = 1.0f, persistent = false, disabled = false, carried_flags = 0u,
                        },
                    },
                    copied_bases = new[]
                    {
                        new { b10_local_id = "0x000900", new_local_id = "0x020100", sig = "STAT", new_edid = "Synth_Prop" },
                        new { b10_local_id = "0x000901", new_local_id = "0x020101", sig = "DOOR", new_edid = "Synth_Door" },
                    },
                    copied_refs = new object[]
                    {
                        new
                        {
                            new_local_id = "0x021000", base_kind = "own", base_local_id = "0x020100",
                            persistent = false, pos = new[] { 0.0f, 0.0f, 0.0f }, rot = new[] { 0.0f, 0.0f, 0.0f }, scale = 1.0f,
                        },
                        new
                        {
                            new_local_id = "0x021001", base_kind = "own", base_local_id = "0x020101",
                            persistent = true, pos = new[] { 0.0f, 1.0f, 0.0f }, rot = new[] { 0.0f, 0.0f, 0.0f }, scale = 1.0f,
                            xtel = new { target_local_id = "0x020005", pos = new[] { 10.0f, 20.0f, 1.0f }, rot = new[] { 0.0f, 0.0f, 0.0f }, flags = 0u },
                        },
                    },
                    extra_interior_refs = new object[]
                    {
                        new
                        {
                            new_local_id = "0x021002", base_kind = "core", base_local_id = "0x001001",
                            persistent = false, pos = new[] { 2.0f, 3.0f, 0.5f }, rot = new[] { 0.0f, 0.0f, 0.0f }, scale = 1.25f,
                        },
                        new
                        {
                            new_local_id = "0x027080", base_kind = "starfield", base_local_id = "0x00003B",
                            persistent = true, disabled = false, edid = "SynthEnableParent",
                            pos = new[] { 0.0f, 0.0f, 0.0f }, rot = new[] { 0.0f, 0.0f, 0.0f }, scale = 1.0f,
                        },
                    },
                    interior_actors = new object[]
                    {
                        new
                        {
                            new_local_id = "0x027100", edid = "SynthGuardRef", npc_local_id = "0x027010",
                            persistent = false, disabled = false, starts_dead = false, level_mod = 1,
                            pos = new[] { 3.0f, 4.0f, 0.0f }, rot = new[] { 0.0f, 0.0f, 1.5f },
                            enable_parent = new { parent_kind = "own", parent_local_id = "0x027080", flags = 0u },
                        },
                        new
                        {
                            new_local_id = "0x027101", edid = "SynthCorpseRef", npc_local_id = "0x027010",
                            persistent = false, disabled = false, starts_dead = true,
                            pos = new[] { -2.0f, 1.0f, 0.0f }, rot = new[] { 0.0f, 0.0f, 0.0f },
                        },
                    },
                    exterior_doors = new[]
                    {
                        new
                        {
                            new_door_base = new { local_id = "0x020004", edid = "SynthExtDoor", donor_formid = "0x044A68", name = "Synth Hatch", flags_byte = (byte)0 },
                            ext_ref = new
                            {
                                local_id = "0x020005", edid = "SynthExtDoorREF", base_kind = "own", base_local_id = "0x020004",
                                pos = new[] { 10.0f, 20.0f, 0.0f }, rot = new[] { 0.0f, 0.0f, 0.0f },
                                xtel = new { target_local_id = "0x021001", pos = new[] { 0.0f, 0.5f, 0.0f }, rot = new[] { 0.0f, 0.0f, 3.14f }, flags = 0u },
                                vmad = new
                                {
                                    script_name = "SynthDoorScript",
                                    properties = new Dictionary<string, object>
                                    {
                                        ["Direction"] = "in",
                                        ["TargetFormId"] = 0x021001,
                                    },
                                },
                            },
                        },
                    },
                    navm_seeds = new Dictionary<string, uint> { ["NAVM:Synth_IntCell:000100"] = 0x023000u },
                },
            },
        };

        var questSpec = new
        {
            start_gate_glob = new { local_id = "0x010001", edid = "SynthGate", value = 0.0f },
            extra_globals = new[]
            {
                new { local_id = "0x010090", edid = "SynthIntroFlag", value = 0.0f },
            },
            holding_cell = new { local_id = "0x010010", edid = "SynthHold", full_name = "Synth Hold" },
            npcs = new[]
            {
                new { local_id = "0x010020", edid = "SynthSettler", full_name = "Synth Settler", template_source = "starfield_human", template_id = "0x01169C", female = false, essential = false, protected_ = false, unique = true },
            },
            placed_actors = new[]
            {
                new { local_id = "0x010040", edid = "SynthSettlerREF", npc_local_id = "0x010020", rot_rad = new[] { 0.0f, 0.0f, 0.0f }, initially_disabled = true },
            },
            markers = new[]
            {
                new { local_id = "0x010080", edid = "SynthMarker" },
            },
            quest = new
            {
                local_id = "0x010002", edid = "SynthQuest", full_name = "Synth Quest", priority = 50, script_name = "SynthQuestScript",
                stages = new object[]
                {
                    new { index = 10, stage_flags = 0, log_entries = new[] { new { flags = 0, text = "Start" } } },
                    new
                    {
                        index = 100,
                        stage_flags = 0,
                        log_entries = new object[]
                        {
                            new
                            {
                                flags = 1,
                                text = "Done",
                                conditions = new object[]
                                {
                                    new { function = "GetStageDone", stage = 10, @operator = "==", value = 1.0f, or = true },
                                    new { function = "GetGlobalValue", global_kind = "own", global_local_id = "0x010090", @operator = "==", value = 0.0f, or = false },
                                },
                            },
                        },
                    },
                },
                objectives = new[]
                {
                    new { index = 10, flags = 0, display_text = "Objective One", target_alias_ids = new[] { 0 } },
                },
                aliases = new object[]
                {
                    new { id = 0, name = "Leader", kind = "reference", flags = 0u, forced_local_id = "0x010040", optional = true },
                    new { id = 1, name = "Site", kind = "location", flags = 0u, forced_local_id = "0x020006", optional = true },
                    new { id = 2, name = "Group", kind = "collection", flags = 0u, forced_local_id = "", optional = true },
                },
                script_properties = new Dictionary<string, object>
                {
                    ["StartGateGlob"] = "0x010001",
                    ["Actors"] = new[] { "0x010040" },
                    ["Coords"] = new[] { 1.0f, 2.0f, 3.0f },
                },
            },
        };

        var iSpecPath = Path.Combine(dir, "interiors.json");
        var qSpecPath = Path.Combine(dir, "quest.json");
        var outPath = Path.Combine(dir, "SynthActOne.esm");
        var fidsPath = Path.Combine(dir, "formids.json");
        File.WriteAllText(iSpecPath, JsonSerializer.Serialize(interiorsSpec));
        File.WriteAllText(qSpecPath, JsonSerializer.Serialize(questSpec));

        var res = ActOneBuilder.Build(sfPath, corePath, b10Path, iSpecPath, qSpecPath, null, outPath, fidsPath);
        if (res.InteriorCellCount != 1 || res.CopiedBaseCount != 2 || res.CopiedRefCount != 4 || res.LightRefCount != 1
            || res.ExteriorDoorCount != 1 || res.InteriorActorCount != 2 || res.QuestLogConditionCount != 2
            || !res.HasQuest || res.QuestStageCount != 2 || res.QuestObjectiveCount != 1 || res.QuestAliasCount != 3)
        {
            throw new RefusalException($"Unexpected selftest summary: {res}");
        }

        // Read back and verify T1 + XTEL + LCTN Owner + XCAS + Core prop scale + quest flags
        using var built = StarfieldMod.CreateFromBinaryOverlay(
            outPath, release, new BinaryReadParameters { MasterFlagsLookup = ActOneBuilder.MasterStyles(sfKey, coreKey) });
        var w = built.Worldspaces.Single();
        if (w.SubCells.Count != 0 || w.TopCell == null || w.TopCell.Persistent.Count != 1)
            throw new RefusalException("Selftest T1 / TopCell check failed");
        var builtLoc = built.Locations.Single();
        if (builtLoc.Owner == null || builtLoc.Owner.EncounterMinLevel != 4 || builtLoc.Owner.EncounterMaxLevel != 9)
            throw new RefusalException("Selftest LCTN encounter zone Owner data check failed");
        var builtIntCell = built.Cells.Records.SelectMany(b => b.SubBlocks).SelectMany(s => s.Cells).Single(c => c.FormKey.ID == 0x020001u);
        if (builtIntCell.AcousticSpace.FormKey != new FormKey(sfKey, 0x000950u)
            || builtIntCell.Music.FormKey != new FormKey(built.ModKey, 0x050001u))
            throw new RefusalException("Selftest CELL AcousticSpace / Music check failed");
        var builtMusc = built.MusicTypes.Single();
        var builtMust = built.MusicTracks.Single();
        if (builtMusc.Tracks == null || builtMusc.Tracks.Count != 1 || builtMusc.Tracks[0].FormKey != builtMust.FormKey
            || builtMust.MTSH == null || builtMust.MTSH.Start == Guid.Empty || builtMust.MTSH.Stop == Guid.Empty)
            throw new RefusalException("Selftest MUSC / MUST check failed");
        var builtExtDoor = w.TopCell.Persistent.OfType<IPlacedObjectGetter>().Single();
        if (builtExtDoor.VirtualMachineAdapter == null || builtExtDoor.VirtualMachineAdapter.Scripts.Count != 1)
            throw new RefusalException("Selftest exterior door VMAD check failed");
        var extraCoreRef = builtIntCell.Temporary.OfType<IPlacedObjectGetter>().Single(r => r.FormKey.ID == 0x021002u);
        if (extraCoreRef.Base.FormKey != new FormKey(coreKey, 0x001001u) || !extraCoreRef.Scale.HasValue || Math.Abs(extraCoreRef.Scale.Value - 1.25f) > 1e-4f)
            throw new RefusalException("Selftest extra core ref base/scale check failed");
        var q = built.Quests.Single();
        if (q.Data!.Flags.HasFlag(Quest.Flag.StartGameEnabled))
            throw new RefusalException("Selftest quest must not be StartGameEnabled");
        if (q.Stages.Count != 2 || q.Objectives.Count != 1 || q.Aliases!.Count != 3)
            throw new RefusalException("Selftest quest stages/objectives/aliases mismatch");
        var st100Conds = q.Stages.Single(s => s.Index == 100).LogEntries.Single().Conditions;
        if (st100Conds.Count != 2 || !st100Conds[0].Flags.HasFlag(Condition.Flag.OR) || st100Conds[1].Flags.HasFlag(Condition.Flag.OR))
            throw new RefusalException("Selftest quest log CTDA count/OR flag mismatch");
        var intActors = builtIntCell.Temporary.OfType<IPlacedNpcGetter>().ToList();
        if (intActors.Count != 2)
            throw new RefusalException($"Selftest interior ACHR count {intActors.Count} != 2");
        var guardRef = intActors.Single(a => a.FormKey.ID == 0x027100u);
        var corpseRef = intActors.Single(a => a.FormKey.ID == 0x027101u);
        if (guardRef.EnableParent == null || guardRef.EnableParent.Reference.FormKey != new FormKey(built.ModKey, 0x027080u))
            throw new RefusalException("Selftest interior actor EnableParent check failed");
        if ((corpseRef.MajorRecordFlagsRaw & 0x200) == 0)
            throw new RefusalException("Selftest interior corpse StartsDead flag check failed");
        if (built.Factions.Count != 1 || built.Factions.Single().Relations.Count != 2)
            throw new RefusalException("Selftest FACT relations check failed");
        var builtHostileNpc = built.Npcs.Single(n => n.FormKey.ID == 0x027010u);
        if (builtHostileNpc.ShortName != null || builtHostileNpc.LongName != null)
            throw new RefusalException("Selftest NPC_ stale ShortName/LongName was not cleared");
        var p0 = builtHostileNpc.Properties?.FirstOrDefault(p => p.ActorValue.FormKey == new FormKey(sfKey, 0x000810u));
        var p1 = builtHostileNpc.Properties?.FirstOrDefault(p => p.ActorValue.FormKey == new FormKey(sfKey, 0x000811u));
        if (p0 == null || Math.Abs(p0.Value - 65.0f) > 1e-4f || p1 == null || Math.Abs(p1.Value - 1.0f) > 1e-4f)
            throw new RefusalException("Selftest NPC_ PRPS properties check failed");

        // 5. Second synthetic build: 3-master mode with --extra-master, owned CLAS/VTYP/ARMA/ARMO/OTFT, extra_master CNTO, and 0 QUST
        var weapKey = ModKey.FromNameAndExtension("SynthWeapons.esm");
        var weapMod = new StarfieldMod(weapKey, release);
        weapMod.ModHeader.Flags |= StarfieldModHeader.HeaderFlag.Master;
        weapMod.Weapons.Add(new Weapon(new FormKey(weapKey, 0x000810u), release) { EditorID = "SynthPortedRifle", Name = "Synth Rifle" });
        weapMod.Ammunitions.Add(new Ammunition(new FormKey(weapKey, 0x000811u), release) { EditorID = "SynthPortedAmmo", Name = "Synth Round" });
        weapMod.LeveledItems.Add(new LeveledItem(new FormKey(weapKey, 0x000A10u), release)
        {
            EditorID = "SynthPortedWeaponList",
            Entries = new ExtendedList<LeveledItemEntry>
            {
                new LeveledItemEntry { Level = 1, Reference = new FormLink<IItemGetter>(new FormKey(weapKey, 0x000810u)), Count = 1 },
            },
        });
        weapMod.ModHeader.Stats.NextFormID = 0x000B00u;
        var weapPath = Path.Combine(dir, weapKey.FileName);
        weapMod.BeginWrite.ToPath(weapPath)
            .WithLoadOrder(sfKey)
            .WithKnownMasters(new KeyedMasterStyle(sfKey, MasterStyle.Full))
            .WithExtraIncludedMasters(sfKey)
            .Write();

        var dressSpec = new
        {
            core_worldspace_local_id = "0x000803",
            core_persistent_cell_local_id = "0x001805",
            music_tracks = interiorsSpec.music_tracks,
            music_types = interiorsSpec.music_types,
            factions = new[]
            {
                new
                {
                    local_id = "0x027001",
                    edid = "SynthOwnRaiderFaction",
                    name = "Synth Own Raiders",
                    relations = new[]
                    {
                        new { target_kind = "starfield", target_local_id = "0x01C21C", reaction = "enemy", modifier = 0 },
                        new { target_kind = "own", target_local_id = "0x027001", reaction = "ally", modifier = 0 },
                    },
                },
            },
            classes = new object[]
            {
                new
                {
                    local_id = "0x027002", edid = "SynthOwnRaiderClass", full_name = "Synth Raider", description = "",
                    properties = new[] { new { kind = "starfield", local_id = "0x000810", value = 65.0f } },
                },
                new
                {
                    local_id = "0x027003", edid = "SynthOwnCitizenClass", full_name = "Synth Citizen", description = "",
                    properties = new[] { new { kind = "starfield", local_id = "0x000810", value = 60.0f } },
                },
            },
            voice_types = new[]
            {
                new { local_id = "0x027004", edid = "SynthOwnRaiderVoice", female = false, allow_default_dialogue = false },
            },
            keywords = new[]
            {
                new { local_id = "0x027030", edid = "SynthKwPatrol" },
                new { local_id = "0x027031", edid = "SynthKwHold" },
            },
            combat_styles = new[]
            {
                new
                {
                    local_id = "0x027032",
                    edid = "SynthOwnCombatStyle",
                    donor_formid = "0x0545F1",
                    flags = 1u,
                    offensive_mult = 0.6f,
                    defensive_mult = 0.4f,
                    ranged_accuracy_mult = 0.8f,
                    melee_bash_mult = 1.5f,
                    cover_search_distance_mult = 1.0f,
                },
            },
            packages = new object[]
            {
                new
                {
                    local_id = "0x027033",
                    edid = "SynthOwnPatrolPack",
                    donor_formid = "0x020482",
                    clear_conditions = true,
                    has_linked_ref_conditions = new[]
                    {
                        new { keyword_kind = "own", keyword_local_id = "0x027030", @operator = "==", value = 1.0f },
                    },
                    rebind_target_data = new[]
                    {
                        new { slot = 0, keyword_kind = "own", keyword_local_id = "0x027030" },
                    },
                },
                new
                {
                    local_id = "0x027034",
                    edid = "SynthOwnHoldPack",
                    donor_formid = "0x00D8CD",
                    clear_conditions = true,
                    has_linked_ref_conditions = new[]
                    {
                        new { keyword_kind = "own", keyword_local_id = "0x027031", @operator = "==", value = 1.0f },
                    },
                    rebind_location_data = new[]
                    {
                        new { slot = 0, keyword_kind = "own", keyword_local_id = "0x027031", radius = 2.5f },
                    },
                },
            },
            armor_addons = new[]
            {
                new
                {
                    local_id = "0x027005",
                    edid = "SynthOwnRaiderAA",
                    race_kind = "starfield",
                    race_local_id = "0x00347D",
                    biped_flags = "0x28",
                    male_model = "synth\\armor\\raider_m.nif",
                    female_model = "synth\\armor\\raider_m.nif",
                },
            },
            armors = new[]
            {
                new
                {
                    local_id = "0x027006",
                    edid = "SynthOwnRaiderArmor",
                    full_name = "Synth Raider Armor",
                    race_kind = "starfield",
                    race_local_id = "0x00347D",
                    biped_flags = "0x28",
                    non_playable = true,
                    armatures = new[] { new { addon_index = 0, kind = "own", local_id = "0x027005" } },
                },
            },
            leveled_items = new object[]
            {
                new
                {
                    local_id = "0x027035",
                    edid = "SynthOwnAutoWeapons",
                    chance_none = 0.0f,
                    flags = 3u,
                    entries = new[]
                    {
                        new { level = 1, count = 1, chance_none = 0.0, kind = "extra_master", master = "SynthWeapons.esm", local_id = "0x000A10" },
                    },
                },
                new
                {
                    local_id = "0x027036",
                    edid = "SynthOwnBossArmorList",
                    chance_none = 0.0f,
                    flags = 2u,
                    entries = new[]
                    {
                        new { level = 1, count = 1, chance_none = 0.0, kind = "own", local_id = "0x027006" },
                    },
                },
            },
            outfits = new[]
            {
                new
                {
                    local_id = "0x027007",
                    edid = "SynthOwnRaiderOutfit",
                    items = new[] { new { kind = "own", local_id = "0x027006" } },
                },
                new
                {
                    local_id = "0x027008",
                    edid = "SynthOwnBossOutfit",
                    items = new[] { new { kind = "own", local_id = "0x027036" } },
                },
            },
            form_lists = new[]
            {
                new
                {
                    local_id = "0x027037",
                    edid = "SynthOwnDefaultPackList",
                    items = new[]
                    {
                        new { kind = "own", local_id = "0x027033" },
                        new { kind = "own", local_id = "0x027034" },
                    },
                },
            },
            actor_templates = new object[]
            {
                new
                {
                    local_id = "0x027010",
                    edid = "SynthDressedRaider",
                    full_name = "Synth Dressed Raider",
                    template_source = "starfield_human",
                    template_id = "0x01169C",
                    female = false,
                    aggression = "aggressive",
                    confidence = "brave",
                    energy_level = 50,
                    assistance = "helps_allies",
                    voice_kind = "own",
                    voice_local_id = "0x027004",
                    class_kind = "own",
                    class_local_id = "0x027002",
                    combat_style = new { kind = "own", local_id = "0x027032" },
                    packages = new[]
                    {
                        new { kind = "own", local_id = "0x027033" },
                        new { kind = "own", local_id = "0x027034" },
                    },
                    default_package_list = new { kind = "own", local_id = "0x027037" },
                    default_outfit = new { kind = "own", local_id = "0x027008" },
                    space_outfit = new { kind = "own", local_id = "0x027008" },
                    factions = new[] { new { kind = "own", local_id = "0x027001", rank = 0 } },
                    items = new object[]
                    {
                        new { kind = "own", local_id = "0x027035", count = 1 },
                        new { kind = "extra_master", master = "SynthWeapons.esm", local_id = "0x000811", count = 24 },
                    },
                    properties = new[]
                    {
                        new { kind = "starfield", local_id = "0x000810", value = 65.0f },
                        new { kind = "starfield", local_id = "0x000811", value = 1.0f },
                    },
                },
                new
                {
                    local_id = "0x027011",
                    edid = "SynthDressedCorpse",
                    full_name = "Synth Corpse",
                    template_source = "starfield_human",
                    template_id = "0x01169C",
                    female = false,
                    aggression = "unaggressive",
                    confidence = "average",
                    energy_level = 50,
                    assistance = "helps_nobody",
                    voice_kind = "own",
                    voice_local_id = "0x027004",
                    class_kind = "own",
                    class_local_id = "0x027003",
                    combat_style = (object?)null,
                    packages = Array.Empty<object>(),
                    default_package_list = (object?)null,
                    default_outfit = new { kind = "own", local_id = "0x027007" },
                    space_outfit = new { kind = "own", local_id = "0x027007" },
                    factions = Array.Empty<object>(),
                    items = new[]
                    {
                        new { kind = "extra_master", master = "SynthWeapons.esm", local_id = "0x000810", count = 1 },
                    },
                },
            },
            cells = new[]
            {
                new
                {
                    new_cell_local_id = "0x020001",
                    new_cell_edid = "Synth_IntCell",
                    new_cell_name = "Synth Interior",
                    b10_cell_local_id = "0x000910",
                    acoustic_space = new { kind = "starfield", local_id = "0x000950" },
                    music_type_local_id = "0x050001",
                    location = interiorsSpec.cells[0].location,
                    lighting_template = interiorsSpec.cells[0].lighting_template,
                    image_space = interiorsSpec.cells[0].image_space,
                    cell_lighting = interiorsSpec.cells[0].cell_lighting,
                    light_bases = interiorsSpec.cells[0].light_bases,
                    light_refs = interiorsSpec.cells[0].light_refs,
                    copied_bases = interiorsSpec.cells[0].copied_bases,
                    copied_refs = interiorsSpec.cells[0].copied_refs,
                    extra_interior_refs = new object[]
                    {
                        new
                        {
                            new_local_id = "0x021002", base_kind = "core", base_local_id = "0x001001",
                            persistent = false, pos = new[] { 2.0f, 3.0f, 0.5f }, rot = new[] { 0.0f, 0.0f, 0.0f }, scale = 1.25f,
                        },
                        new
                        {
                            new_local_id = "0x027080", base_kind = "starfield", base_local_id = "0x00003B",
                            persistent = true, disabled = true, edid = "SynthEnableParent",
                            pos = new[] { 0.0f, 0.0f, 0.0f }, rot = new[] { 0.0f, 0.0f, 0.0f }, scale = 1.0f,
                        },
                        new
                        {
                            new_local_id = "0x027090", base_kind = "starfield", base_local_id = "0x002CE2",
                            persistent = false, disabled = false, edid = "SynthPatrolWp1",
                            pos = new[] { 1.0f, 0.0f, 0.0f }, rot = new[] { 0.0f, 0.0f, 0.0f }, scale = 1.0f,
                            linked_refs = new[]
                            {
                                new { keyword_kind = "none", target_kind = "own", target_local_id = "0x027091" },
                            },
                        },
                        new
                        {
                            new_local_id = "0x027091", base_kind = "starfield", base_local_id = "0x002CE2",
                            persistent = false, disabled = false, edid = "SynthPatrolWp2",
                            pos = new[] { 4.0f, 0.0f, 0.0f }, rot = new[] { 0.0f, 0.0f, 0.0f }, scale = 1.0f,
                            linked_refs = new[]
                            {
                                new { keyword_kind = "none", target_kind = "own", target_local_id = "0x027090" },
                            },
                        },
                        new
                        {
                            new_local_id = "0x027092", base_kind = "starfield", base_local_id = "0x0089B5",
                            persistent = false, disabled = false, edid = "SynthHoldPrim",
                            pos = new[] { 3.0f, 4.0f, 0.0f }, rot = new[] { 0.0f, 0.0f, 0.0f }, scale = 1.0f,
                            primitive = new { bounds = new[] { 2.0f, 3.0f, 4.0f }, type = "box", color = new[] { 255, 128, 0 } },
                        },
                    },
                    interior_actors = new object[]
                    {
                        new
                        {
                            new_local_id = "0x027100", edid = "SynthGuardRef", npc_local_id = "0x027010",
                            persistent = false, disabled = false, starts_dead = false, level_mod = 1,
                            pos = new[] { 3.0f, 4.0f, 0.0f }, rot = new[] { 0.0f, 0.0f, 1.5f },
                            enable_parent = new { parent_kind = "own", parent_local_id = "0x027080", flags = 0u },
                            linked_refs = new object[]
                            {
                                new { keyword_kind = "own", keyword_local_id = "0x027030", target_kind = "own", target_local_id = "0x027090" },
                                new { keyword_kind = "own", keyword_local_id = "0x027031", target_kind = "own", target_local_id = "0x027092" },
                                new { keyword_kind = "own", keyword_local_id = "0x027030", target_kind = "own", target_local_id = "0x027101" },
                            },
                        },
                        new
                        {
                            new_local_id = "0x027101", edid = "SynthCorpseRef", npc_local_id = "0x027011",
                            persistent = false, disabled = false, starts_dead = true,
                            pos = new[] { -2.0f, 1.0f, 0.0f }, rot = new[] { 0.0f, 0.0f, 0.0f },
                        },
                    },
                    exterior_doors = interiorsSpec.cells[0].exterior_doors,
                    navm_seeds = interiorsSpec.cells[0].navm_seeds,
                },
            },
        };

        var dressSpecPath = Path.Combine(dir, "interiors_dress.json");
        var dressOutPath = Path.Combine(dir, "SynthActOneDress.esm");
        File.WriteAllText(dressSpecPath, JsonSerializer.Serialize(dressSpec));
        var dressRes = ActOneBuilder.Build(
            sfPath, corePath, b10Path, dressSpecPath, null, null, dressOutPath, null, new[] { weapPath });
        if (dressRes.HasQuest || dressRes.InteriorActorCount != 2)
            throw new RefusalException($"Unexpected dress selftest summary: {dressRes}");

        using var builtDress = StarfieldMod.CreateFromBinaryOverlay(
            dressOutPath, release, new BinaryReadParameters { MasterFlagsLookup = ActOneBuilder.MasterStyles(sfKey, coreKey, weapKey) });
        if (builtDress.ModHeader.MasterReferences.Count != 3 || builtDress.Quests.Count != 0)
            throw new RefusalException("Dress selftest master count / 0-quest check failed");
        var dClas = builtDress.Classes.Single(c => c.FormKey.ID == 0x027002u);
        var dCitClas = builtDress.Classes.Single(c => c.FormKey.ID == 0x027003u);
        var citHp = dCitClas.Properties?.FirstOrDefault(p => p.ActorValue.FormKey == new FormKey(sfKey, 0x000810u));
        if (citHp == null || Math.Abs(citHp.Value - 60.0f) > 1e-4f)
            throw new RefusalException("Dress selftest CLAS properties override check failed");
        var dVtyp = builtDress.VoiceTypes.Single(v => v.FormKey.ID == 0x027004u);
        if (dVtyp.Flags.HasFlag(VoiceType.Flag.AllowDefaultDialog) || dVtyp.Flags.HasFlag(VoiceType.Flag.Female))
            throw new RefusalException("Dress selftest VTYP flags check failed");
        if (builtDress.Keywords.Count != 2)
            throw new RefusalException("Dress selftest KYWD count check failed");
        var dCsty = builtDress.CombatStyles.Single(c => c.FormKey.ID == 0x027032u);
        if (Math.Abs(ActOneBuilder.CstyPercentToFloat(dCsty.OffensiveMult) - 0.6f) > 1e-4f
            || Math.Abs(ActOneBuilder.CstyPercentToFloat(dCsty.RangedAccuracyMult) - 0.8f) > 1e-4f
            || Math.Abs(dCsty.MeleeBashMult - 1.5f) > 1e-4f
            || dCsty.Flags != CombatStyle.Flag.Dueling)
        {
            throw new RefusalException("Dress selftest CSTY IEEE float round-trip check failed");
        }
        var dPatrolPack = builtDress.Packages.Single(p => p.FormKey.ID == 0x027033u);
        var dHoldPack = builtDress.Packages.Single(p => p.FormKey.ID == 0x027034u);
        if (dPatrolPack.Conditions.Count != 1
            || dPatrolPack.Data[0] is not IPackageDataTargetGetter dPdt
            || dPdt.Target is not IPackageTargetLinkedReferenceGetter dPtLr
            || dPtLr.Keyword.FormKey != new FormKey(builtDress.ModKey, 0x027030u))
        {
            throw new RefusalException("Dress selftest patrol PACK target/condition rebind check failed");
        }
        if (dHoldPack.Conditions.Count != 1
            || dHoldPack.Data[0] is not IPackageDataLocationGetter dPdl
            || dPdl.Location.Target is not ILocationKeywordGetter dLk
            || dLk.Link.FormKey != new FormKey(builtDress.ModKey, 0x027031u))
        {
            throw new RefusalException("Dress selftest hold PACK location/condition rebind check failed");
        }
        var dArma = builtDress.ArmorAddons.Single(a => a.FormKey.ID == 0x027005u);
        if (dArma.WorldModel?.Male?.File?.GivenPath != "synth\\armor\\raider_m.nif")
            throw new RefusalException("Dress selftest ARMA WorldModel check failed");
        var dArmo = builtDress.Armors.Single(a => a.FormKey.ID == 0x027006u);
        if (dArmo.Armatures.Count != 1 || dArmo.Armatures[0].ArmorAddon.FormKey != dArma.FormKey)
            throw new RefusalException("Dress selftest ARMO Armatures check failed");
        var dAutoLvli = builtDress.LeveledItems.Single(l => l.FormKey.ID == 0x027035u);
        var dBossLvli = builtDress.LeveledItems.Single(l => l.FormKey.ID == 0x027036u);
        if (dAutoLvli.Entries == null || dAutoLvli.Entries.Count != 1 || dAutoLvli.Entries[0].Reference.FormKey != new FormKey(weapKey, 0x000A10u)
            || dBossLvli.Entries == null || dBossLvli.Entries.Count != 1 || dBossLvli.Entries[0].Reference.FormKey != dArmo.FormKey)
        {
            throw new RefusalException("Dress selftest own LVLI check failed");
        }
        var dOtft = builtDress.Outfits.Single(o => o.FormKey.ID == 0x027007u);
        var dBossOtft = builtDress.Outfits.Single(o => o.FormKey.ID == 0x027008u);
        if (dOtft.Items == null || dOtft.Items.Count != 1 || dOtft.Items[0].FormKey != dArmo.FormKey
            || dBossOtft.Items == null || dBossOtft.Items.Count != 1 || dBossOtft.Items[0].FormKey != dBossLvli.FormKey)
        {
            throw new RefusalException("Dress selftest OTFT (ARMO and LVLI) check failed");
        }
        var dFlst = builtDress.FormLists.Single(f => f.FormKey.ID == 0x027037u);
        if (dFlst.Items.Count != 2 || dFlst.Items[0].FormKey != dPatrolPack.FormKey)
            throw new RefusalException("Dress selftest FLST check failed");
        var dNpc = builtDress.Npcs.Single(n => n.FormKey.ID == 0x027010u);
        if (dNpc.Voice.FormKey != dVtyp.FormKey
            || dNpc.Class.FormKey != dClas.FormKey
            || dNpc.CombatStyle.FormKey != dCsty.FormKey
            || dNpc.Packages.Count != 2
            || dNpc.Packages[0].FormKey != dPatrolPack.FormKey
            || dNpc.DefaultPackageList.FormKey != dFlst.FormKey
            || dNpc.DefaultOutfit.FormKey != dBossOtft.FormKey
            || dNpc.SpaceOutfit.FormKey != dBossOtft.FormKey
            || dNpc.Factions.Count != 1
            || dNpc.Factions[0].Faction.FormKey != new FormKey(builtDress.ModKey, 0x027001u)
            || dNpc.Items == null || dNpc.Items.Count != 2
            || dNpc.Items[0].Item.Item.FormKey != dAutoLvli.FormKey
            || dNpc.Items[1].Item.Item.FormKey.ModKey != weapKey)
        {
            throw new RefusalException("Dress selftest NPC_ owned VTYP/CLAS/CSTY/PACK/FLST/OTFT/LVLI check failed");
        }
        var dCorpse = builtDress.Npcs.Single(n => n.FormKey.ID == 0x027011u);
        if (dCorpse.Factions.Count != 0 || !dCorpse.CombatStyle.IsNull || dCorpse.Packages.Count != 0)
            throw new RefusalException("Dress selftest corpse NPC_ clean factions/CSTY/PACK check failed");
        var dCell = builtDress.Cells.Records.SelectMany(b => b.SubBlocks).SelectMany(s => s.Cells).Single(c => c.FormKey.ID == 0x020001u);
        var dEnMarker = dCell.Persistent.OfType<IPlacedObjectGetter>().Single(r => r.FormKey.ID == 0x027080u);
        if ((dEnMarker.MajorRecordFlagsRaw & 0xC00) != 0xC00)
            throw new RefusalException("Dress selftest enable marker initial disabled+persistent flags check failed");
        var dPrim = dCell.Temporary.OfType<IPlacedObjectGetter>().Single(r => r.FormKey.ID == 0x027092u);
        if (dPrim.Primitive == null || dPrim.Primitive.Type != PlacedPrimitive.TypeEnum.Box
            || Math.Abs(dPrim.Primitive.Bounds.X - 2.0f) > 1e-4f || Math.Abs(dPrim.Primitive.Bounds.Z - 4.0f) > 1e-4f)
        {
            throw new RefusalException("Dress selftest XPRM primitive check failed");
        }
        var dWp1 = dCell.Temporary.OfType<IPlacedObjectGetter>().Single(r => r.FormKey.ID == 0x027090u);
        var dWp2 = dCell.Temporary.OfType<IPlacedObjectGetter>().Single(r => r.FormKey.ID == 0x027091u);
        var dGuardAchr = dCell.Temporary.OfType<IPlacedNpcGetter>().Single(a => a.FormKey.ID == 0x027100u);
        if (dWp1.LinkedReferences.Count != 1 || dWp1.LinkedReferences[0].Reference.FormKey != dWp2.FormKey
            || dWp2.LinkedReferences.Count != 1 || dWp2.LinkedReferences[0].Reference.FormKey != dWp1.FormKey
            || dGuardAchr.LinkedReferences.Count != 3
            || dGuardAchr.LinkedReferences[0].KeywordOrReference.FormKey != new FormKey(builtDress.ModKey, 0x027030u)
            || dGuardAchr.LinkedReferences[2].Reference.FormKey != new FormKey(builtDress.ModKey, 0x027101u))
        {
            throw new RefusalException("Dress selftest XLKR two-pass REFR->REFR / ACHR->REFR / ACHR->ACHR check failed");
        }

        Console.WriteLine($"SELFTEST PASS: {outPath} ({res.SizeBytes:N0} B), cells={res.InteriorCellCount}, int_actors={res.InteriorActorCount}, log_ctdas={res.QuestLogConditionCount}, quest_aliases={res.QuestAliasCount}; dress={dressOutPath} ({dressRes.SizeBytes:N0} B, masters=3, qust=0, clas={builtDress.Classes.Count}, vtyp={builtDress.VoiceTypes.Count}, kw={builtDress.Keywords.Count}, csty={builtDress.CombatStyles.Count}, pack={builtDress.Packages.Count}, flst={builtDress.FormLists.Count}, lvli={builtDress.LeveledItems.Count}, otft={builtDress.Outfits.Count})");
        return 0;
    }
}

public static class ActOneCli
{
    public static int Run(string[] args)
    {
        try
        {
            if (args.Length == 0)
            {
                Console.Error.WriteLine("Usage: ActOne build --starfield <sf.esm> --core <core.esm> --b10-port <port.esm> --interiors-spec <spec.json> [--quest-spec <q.json>] [--raider-template-esm <raider.esm>] [--extra-master <extra.esm> ...] --out <out.esm> [--formids <fids.json>] | ActOne --selftest [--work-dir <dir>]");
                return 2;
            }
            string? GetArg(string flag)
            {
                int i = Array.IndexOf(args, flag);
                return i >= 0 && i + 1 < args.Length ? args[i + 1] : null;
            }
            List<string> GetAllArgs(string flag)
            {
                var list = new List<string>();
                for (int i = 0; i + 1 < args.Length; i++)
                {
                    if (args[i] == flag) list.Add(args[i + 1]);
                }
                return list;
            }
            if (args.Contains("--selftest"))
                return ActOneSelfTest.Run(GetArg("--work-dir"));

            if (args[0] != "build")
                throw new RefusalException($"Unknown subcommand: {args[0]}");

            var extraMasters = GetAllArgs("--extra-master");
            var res = ActOneBuilder.Build(
                GetArg("--starfield") ?? throw new RefusalException("--starfield required"),
                GetArg("--core") ?? throw new RefusalException("--core required"),
                GetArg("--b10-port") ?? throw new RefusalException("--b10-port required"),
                GetArg("--interiors-spec") ?? throw new RefusalException("--interiors-spec required"),
                GetArg("--quest-spec"),
                GetArg("--raider-template-esm"),
                GetArg("--out") ?? throw new RefusalException("--out required"),
                GetArg("--formids"),
                extraMasters.Count > 0 ? extraMasters : null);

            Console.WriteLine(JsonSerializer.Serialize(res, new JsonSerializerOptions { WriteIndented = true }));
            return 0;
        }
        catch (RefusalException ex)
        {
            Console.Error.WriteLine($"REFUSED: {ex.Message}");
            return 1;
        }
    }
}

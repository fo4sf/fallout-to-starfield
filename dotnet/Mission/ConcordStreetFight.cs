// ConcordStreetFight (fix2, 14 Dec 2026): the street fight after the Concord museum roof, in Fallout 4's own order.
//
// Fallout 4 runs this fight from its dungeon quest (form 01D806): five actors of the quest's own are switched on when
// the player walks into a small trigger box, attack when he leaves the roof box (or the front door box), and a
// Deathclaw is switched on by the first of three causes (a kill number, a ball-shaped trigger at the pit, a timer).
// Nothing of that is written here as numbers. `points` reads it from the player's own Fallout4.esm:
//   - the five actors' spots (the spawn markers the quest's "create at" aliases name),
//   - every trigger of that quest that sets stage 75 (enter), 76 (leave) or 77 (enter), with place, turn and size,
//   - the Deathclaw's own placed spot, and the quest script's two numbers (kills, seconds).
// `write` turns them into:
//   - ACHR 0xB70.. (one per actor) in the mission's holding cell, persistent and initially disabled, at the merged
//     spot, on the mission's own Concord raider base (the same base the first street raiders use),
//   - optionally ACHR 0xB75, the Deathclaw, only when a creature record is named on the command line
//     (--min00-deathclaw-npc <EditorID in Starfield.esm>); no creature id is made up here,
//   - properties of FO4SF_Min00Quest (EnableS7StreetFight, S7FightActors, S7FightSpots, S7FightBoxes,
//     S7DeathclawPit, S7DeathclawSpot, S7DeathclawKills, S7DeathclawFailsafeSeconds, S7Deathclaw).
// The trigger boxes are not placed as records: the script tests the same shapes by numbers (an authored trigger
// volume in a plugin of ours has not been proven in Starfield; a box test has nothing to prove).
// Only emitted under --r11-full-mission 1 and only when the points file carries "street_fight";
// --min00-street-fight 0 writes the actors and the data but leaves the switch off.
using System.Text.Json;
using Mutagen.Bethesda;
using Mutagen.Bethesda.Plugins;
using Mutagen.Bethesda.Plugins.Cache;
using Noggog;
using F4 = Mutagen.Bethesda.Fallout4;
using SF = Mutagen.Bethesda.Starfield;

static class ConcordStreetFight
{
    public const string PointsKey = "street_fight";
    public const uint FirstFightRefId = 0xB70, DeathclawRefId = 0xB75;
    public const int MaxFightActors = 5;
    public const string FightRefPrefix = "FO4SF_Min00_Fight_", DeathclawRefEdid = "FO4SF_Min00_DeathclawREF";
    public const float SameMarkerStepM = 1.5f;

    // Fallout4.esm, read only: the dungeon quest, its script's two numbers, the stages its triggers set.
    public const uint DungeonQuestFo4 = 0x01D806;
    public const string KillsProperty = "iWaveKillsToSpawnDeathclaw", TimerProperty = "iDeathclawFailsafeTimer";
    public const int StageOn = 75, StageAttack = 76, StageDeathclaw = 77;
    public static readonly string[] ActorAliases = { "WaveRaider01", "WaveRaider02", "WaveRaider03", "WaveRaiderRoofLookout", "RaiderBoss" };
    public const string DeathclawAlias = "Deathclaw";
    const int PrimitiveBox = 1, PrimitiveSphere = 2;

    public const string PropSwitch = "EnableS7StreetFight", PropActors = "S7FightActors", PropSpots = "S7FightSpots",
                        PropBoxes = "S7FightBoxes", PropPit = "S7DeathclawPit", PropSpot = "S7DeathclawSpot",
                        PropClaw = "S7Deathclaw", PropKills = "S7DeathclawKills", PropTimer = "S7DeathclawFailsafeSeconds";
    public const int BoxFloats = 10;

    public static bool IsFightRefId(uint id) => id >= FirstFightRefId && id <= DeathclawRefId;

    // ---------------------------------------------------------------- points (Fallout 4, read only)

    /// <summary>The fight's data from Fallout4.esm in local metres, or null when the quest is not in the file
    /// (a synthetic or cut-down master). Refuses a shape the script's box test could not follow.</summary>
    public static Dictionary<string, object?>? Export(F4.IFallout4ModGetter fo4, ILinkCache cache,
        IReadOnlyDictionary<FormKey, F4.IPlacedGetter> placed, float units)
    {
        var quest = fo4.Quests.FirstOrDefault(q => q.FormKey.ID == DungeonQuestFo4 && q.FormKey.ModKey == fo4.ModKey);
        if (quest is null) return null;
        var aliases = quest.Aliases?.OfType<F4.IQuestReferenceAliasGetter>().ToList() ?? new();
        F4.IQuestReferenceAliasGetter Alias(string name) =>
            aliases.FirstOrDefault(a => string.Equals(a.Name, name, StringComparison.OrdinalIgnoreCase))
            ?? throw new Mission.Refusal($"street fight: quest {DungeonQuestFo4:X6} has no alias {name}");

        float[] Pos(P3Float p) => new[] { p.X / units, p.Y / units, p.Z / units };

        var actors = new List<object>();
        foreach (var name in ActorAliases)
        {
            var a = Alias(name);
            var create = a.CreateReferenceToObject
                         ?? throw new Mission.Refusal($"street fight: alias {name} is not a 'create reference' alias");
            var at = aliases.FirstOrDefault(x => x.ID == (uint)create.AliasID)
                     ?? throw new Mission.Refusal($"street fight: alias {name} is created at alias {create.AliasID}, which is missing");
            var markerKey = at.ForcedReference.FormKeyNullable
                            ?? throw new Mission.Refusal($"street fight: alias {at.Name} (where {name} is made) has no forced reference");
            if (!placed.TryGetValue(markerKey, out var marker) || marker is not F4.IPlacedObjectGetter mk)
                throw new Mission.Refusal($"street fight: marker {markerKey.ID:X6} of alias {at.Name} is not a placed object of the Commonwealth");
            cache.TryResolve<F4.INpcGetter>(create.Object.FormKey, out var baseNpc);
            actors.Add(new Dictionary<string, object?>
            {
                ["alias"] = name, ["marker"] = $"{markerKey.ID:X6}", ["base"] = baseNpc?.EditorID ?? "",
                ["pos"] = Pos(mk.Position), ["rot"] = new[] { mk.Rotation.X, mk.Rotation.Y, mk.Rotation.Z },
            });
        }

        var clawAlias = Alias(DeathclawAlias);
        var clawBaseKey = clawAlias.UniqueActor.FormKeyNullable
                          ?? throw new Mission.Refusal("street fight: the Deathclaw alias names no unique actor");
        var clawRefs = placed.Values.OfType<F4.IPlacedNpcGetter>().Where(p => p.Base.FormKey == clawBaseKey).ToList();
        if (clawRefs.Count != 1)
            throw new Mission.Refusal($"street fight: {clawRefs.Count} placed actors of the Deathclaw's base {clawBaseKey.ID:X6} (want 1)");
        cache.TryResolve<F4.INpcGetter>(clawBaseKey, out var clawBase);

        int kills = 0, timer = 0;
        foreach (var s in quest.VirtualMachineAdapter?.Scripts ?? [])
            foreach (var p in s.Properties.OfType<F4.IScriptIntPropertyGetter>())
            {
                if (string.Equals(p.Name, KillsProperty, StringComparison.OrdinalIgnoreCase)) kills = p.Data;
                if (string.Equals(p.Name, TimerProperty, StringComparison.OrdinalIgnoreCase)) timer = p.Data;
            }
        if (kills <= 0 || timer <= 0)
            throw new Mission.Refusal($"street fight: quest script numbers not found ({KillsProperty}={kills}, {TimerProperty}={timer})");

        var boxes = new List<object>();
        Dictionary<string, object?>? ball = null;
        foreach (var obj in placed.Values.OfType<F4.IPlacedObjectGetter>().OrderBy(o => o.FormKey.ID))
        {
            if ((obj.MajorRecordFlagsRaw & 0x800) != 0) continue;
            foreach (var s in obj.VirtualMachineAdapter?.Scripts ?? [])
            {
                bool enter = s.Name.Contains("OnTriggerEnter", StringComparison.OrdinalIgnoreCase);
                bool leave = s.Name.Contains("OnTriggerLeave", StringComparison.OrdinalIgnoreCase);
                if (!enter && !leave) continue;
                var q = s.Properties.OfType<F4.IScriptObjectPropertyGetter>()
                    .FirstOrDefault(p => string.Equals(p.Name, "myQuest", StringComparison.OrdinalIgnoreCase));
                if (q is null || q.Object.FormKey != quest.FormKey) continue;
                int Int(string n) => s.Properties.OfType<F4.IScriptIntPropertyGetter>()
                    .FirstOrDefault(p => string.Equals(p.Name, n, StringComparison.OrdinalIgnoreCase))?.Data ?? -1;
                int sets = Int("StageToSet"), asks = Int("preReqStage");
                bool wanted = (enter && sets == StageOn) || (leave && sets == StageAttack) || (enter && sets == StageDeathclaw);
                if (!wanted) continue;
                var prim = obj.Primitive ?? throw new Mission.Refusal($"street fight: trigger {obj.FormKey.ID:X6} has no primitive shape");
                if (MathF.Abs(obj.Rotation.X) > 1e-4f || MathF.Abs(obj.Rotation.Y) > 1e-4f)
                    throw new Mission.Refusal($"street fight: trigger {obj.FormKey.ID:X6} is tilted; only a turn about the up axis is handled");
                // The library hands out a primitive's full size (a box's edge lengths, a ball's diameter); the script's
                // tests want half sizes and a radius. Checked against the file's own bytes and a played run (private notes).
                float scale = (obj.Scale ?? 1f) * 0.5f;
                int kind = (int)prim.Type;
                if (sets == StageDeathclaw)
                {
                    if (kind != PrimitiveSphere)
                        throw new Mission.Refusal($"street fight: the Deathclaw trigger {obj.FormKey.ID:X6} is shape {kind}, not a ball");
                    if (ball is not null)
                        throw new Mission.Refusal("street fight: more than one Deathclaw trigger");
                    ball = new Dictionary<string, object?>
                    {
                        ["src"] = $"{obj.FormKey.ID:X6}", ["asks"] = asks, ["pos"] = Pos(obj.Position),
                        ["radius"] = prim.Bounds.X * scale / units,
                    };
                    continue;
                }
                if (kind != PrimitiveBox)
                    throw new Mission.Refusal($"street fight: trigger {obj.FormKey.ID:X6} is shape {kind}, not a box");
                boxes.Add(new Dictionary<string, object?>
                {
                    ["src"] = $"{obj.FormKey.ID:X6}", ["event"] = enter ? "enter" : "leave", ["sets"] = sets, ["asks"] = asks,
                    ["pos"] = Pos(obj.Position), ["turn"] = obj.Rotation.Z,
                    ["half"] = new[] { prim.Bounds.X * scale / units, prim.Bounds.Y * scale / units, prim.Bounds.Z * scale / units },
                });
            }
        }
        if (!boxes.Any(b => (string)((Dictionary<string, object?>)b)["event"]! == "enter") ||
            !boxes.Any(b => (string)((Dictionary<string, object?>)b)["event"]! == "leave"))
            throw new Mission.Refusal("street fight: no enter box or no leave box found for the quest");
        if (ball is null) throw new Mission.Refusal("street fight: no Deathclaw trigger found for the quest");

        return new Dictionary<string, object?>
        {
            ["source"] = $"{DungeonQuestFo4:X6}",
            ["kills_to_spawn_deathclaw"] = kills, ["deathclaw_failsafe_s"] = timer,
            ["actors"] = actors, ["boxes"] = boxes, ["deathclaw_ball"] = ball,
            ["deathclaw"] = new Dictionary<string, object?>
            {
                ["src"] = $"{clawRefs[0].FormKey.ID:X6}", ["base"] = clawBase?.EditorID ?? "",
                ["pos"] = Pos(clawRefs[0].Position),
                ["rot"] = new[] { clawRefs[0].Rotation.X, clawRefs[0].Rotation.Y, clawRefs[0].Rotation.Z },
            },
        };
    }

    // ---------------------------------------------------------------- write

    /// <summary>What `write` made, for its summary line.</summary>
    public sealed record Result(int Actors, int Boxes, bool Deathclaw, bool SwitchOn);

    /// <summary>The fight's actors and the mission script's properties. <paramref name="floorZ"/> is the builder's
    /// own navmesh snap on local coordinates (returns the given z when no floor is found).</summary>
    public static Result? Populate(SF.StarfieldMod mod, SF.Cell cell, JsonElement pts, SF.ScriptEntry script, FormKey raiderBase,
        Func<string, float, float, float, float> floorZ, float mergeX, float mergeY, bool switchOn, FormKey? deathclawBase)
    {
        if (!pts.TryGetProperty(PointsKey, out var sfj) || sfj.ValueKind != JsonValueKind.Object) return null;
        var modKey = mod.ModKey;
        static float[] F(JsonElement e) => e.EnumerateArray().Select(x => x.GetSingle()).ToArray();

        var actorRows = sfj.GetProperty("actors").EnumerateArray().ToList();
        if (actorRows.Count == 0 || actorRows.Count > MaxFightActors)
            throw new Mission.Refusal($"street fight: {actorRows.Count} actors in the points file (want 1 to {MaxFightActors})");
        SF.PlacedNpc Ach(uint id, string edid, FormKey baseKey, float[] local, float[] rot, float stepX)
        {
            float z = floorZ(edid, local[0] + stepX, local[1], local[2]);
            var a = new SF.PlacedNpc(new FormKey(modKey, id), SF.StarfieldRelease.Starfield)
            {
                EditorID = edid, Base = new FormLink<SF.INpcGetter>(baseKey),
                Position = new P3Float(local[0] + stepX + mergeX, local[1] + mergeY, z),
                Rotation = new P3Float(rot[0], rot[1], rot[2]),
            };
            a.MajorRecordFlagsRaw |= 0x400 | 0x800;               // persistent, initially disabled
            cell.Persistent.Add(a);
            return a;
        }

        var refs = new List<SF.PlacedNpc>();
        var seenMarkers = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        uint next = FirstFightRefId;
        foreach (var row in actorRows)
        {
            string alias = row.GetProperty("alias").GetString() ?? $"Actor{refs.Count}";
            string marker = row.TryGetProperty("marker", out var mk) ? mk.GetString() ?? "" : "";
            // Fallout 4 makes two of its five at one marker; ours stand SameMarkerStepM apart so they do not start inside each other.
            int dup = seenMarkers.TryGetValue(marker, out var n) ? n : 0;
            seenMarkers[marker] = dup + 1;
            refs.Add(Ach(next++, FightRefPrefix + alias, raiderBase, F(row.GetProperty("pos")), F(row.GetProperty("rot")),
                         marker.Length == 0 ? 0f : dup * SameMarkerStepM));
        }

        var boxes = new List<float>();
        int boxCount = 0;
        foreach (var b in sfj.GetProperty("boxes").EnumerateArray())
        {
            string ev = b.GetProperty("event").GetString() ?? "";
            if (ev != "enter" && ev != "leave") throw new Mission.Refusal($"street fight: box event '{ev}'");
            var p = F(b.GetProperty("pos"));
            var h = F(b.GetProperty("half"));
            float turn = b.GetProperty("turn").GetSingle();
            if (h.Any(v => !(v > 0f))) throw new Mission.Refusal("street fight: a box with a zero or negative half size");
            boxes.AddRange(new[]
            {
                ev == "enter" ? 0f : 1f, 0f, p[0] + mergeX, p[1] + mergeY, p[2], h[0], h[1], h[2], MathF.Cos(turn), MathF.Sin(turn),
            });
            boxCount++;
        }
        var ball = sfj.GetProperty("deathclaw_ball");
        var bp = F(ball.GetProperty("pos"));
        float radius = ball.GetProperty("radius").GetSingle();
        if (!(radius > 0f)) throw new Mission.Refusal("street fight: the Deathclaw ball has no radius");
        var claw = sfj.GetProperty("deathclaw");
        var cp = F(claw.GetProperty("pos"));
        var cr = F(claw.GetProperty("rot"));
        float clawZ = floorZ(DeathclawRefEdid, cp[0], cp[1], cp[2]);

        SF.ScriptFloatListProperty Floats(string name, IEnumerable<float> v)
        {
            var p = new SF.ScriptFloatListProperty { Name = name, Flags = SF.ScriptProperty.Flag.Edited };
            foreach (var x in v) p.Data.Add(x);
            return p;
        }
        SF.ScriptObjectProperty Obj(string name, FormKey fk) => new()
        {
            Name = name, Flags = SF.ScriptProperty.Flag.Edited, Object = new FormLink<SF.IStarfieldMajorRecordGetter>(fk), Alias = -1, Unused = 0,
        };
        script.Properties.Add(new SF.ScriptBoolProperty { Name = PropSwitch, Flags = SF.ScriptProperty.Flag.Edited, Data = switchOn });
        var list = new SF.ScriptObjectListProperty { Name = PropActors, Flags = SF.ScriptProperty.Flag.Edited };
        foreach (var r in refs) list.Objects.Add(Obj("", r.FormKey));
        script.Properties.Add(list);
        script.Properties.Add(Floats(PropSpots, refs.SelectMany(r => new[] { r.Position.X, r.Position.Y, r.Position.Z })));
        script.Properties.Add(Floats(PropBoxes, boxes));
        script.Properties.Add(Floats(PropPit, new[] { bp[0] + mergeX, bp[1] + mergeY, bp[2], radius }));
        script.Properties.Add(Floats(PropSpot, new[] { cp[0] + mergeX, cp[1] + mergeY, clawZ }));
        script.Properties.Add(new SF.ScriptIntProperty
        {
            Name = PropKills, Flags = SF.ScriptProperty.Flag.Edited, Data = sfj.GetProperty("kills_to_spawn_deathclaw").GetInt32(),
        });
        script.Properties.Add(new SF.ScriptFloatProperty
        {
            Name = PropTimer, Flags = SF.ScriptProperty.Flag.Edited, Data = sfj.GetProperty("deathclaw_failsafe_s").GetSingle(),
        });
        if (deathclawBase is { } clawBase)
        {
            var a = new SF.PlacedNpc(new FormKey(modKey, DeathclawRefId), SF.StarfieldRelease.Starfield)
            {
                EditorID = DeathclawRefEdid, Base = new FormLink<SF.INpcGetter>(clawBase),
                Position = new P3Float(cp[0] + mergeX, cp[1] + mergeY, clawZ), Rotation = new P3Float(cr[0], cr[1], cr[2]),
            };
            a.MajorRecordFlagsRaw |= 0x400 | 0x800;
            cell.Persistent.Add(a);
            script.Properties.Add(Obj(PropClaw, a.FormKey));
        }
        return new Result(refs.Count, boxCount, deathclawBase is not null, switchOn);
    }

    // ---------------------------------------------------------------- check

    /// <summary>Checks the fight's records against the mission script's properties. A plugin without the fight
    /// (no switch property and no actor in the fight's id range) passes with nothing to say.</summary>
    public static void Check(SF.IStarfieldModGetter plug, SF.ICellGetter? cell, SF.IScriptEntryGetter? script, FormKey raiderBase,
        bool r11FullMission, Action<bool, string> need)
    {
        var refs = cell?.Persistent.OfType<SF.IPlacedNpcGetter>().Where(r => IsFightRefId(r.FormKey.ID)).ToList() ?? new();
        var props = script?.Properties.ToList() ?? new();
        SF.IScriptPropertyGetter? P(string n) => props.FirstOrDefault(p => p.Name == n);
        bool any = refs.Count > 0 || new[] { PropSwitch, PropActors, PropSpots, PropBoxes, PropPit, PropSpot, PropClaw, PropKills, PropTimer }.Any(n => P(n) is not null);
        if (!any) return;
        need(r11FullMission, "street fight records or properties in a build without --r11-full-mission 1");
        need(P(PropSwitch) is SF.IScriptBoolPropertyGetter, $"street fight: no bool property {PropSwitch}");
        var actors = (P(PropActors) as SF.IScriptObjectListPropertyGetter)?.Objects.Select(o => o.Object.FormKey).ToList() ?? new();
        var spots = (P(PropSpots) as SF.IScriptFloatListPropertyGetter)?.Data.ToList() ?? new();
        var boxes = (P(PropBoxes) as SF.IScriptFloatListPropertyGetter)?.Data.ToList() ?? new();
        var pit = (P(PropPit) as SF.IScriptFloatListPropertyGetter)?.Data.ToList() ?? new();
        var spot = (P(PropSpot) as SF.IScriptFloatListPropertyGetter)?.Data.ToList() ?? new();
        var clawKey = (P(PropClaw) as SF.IScriptObjectPropertyGetter)?.Object.FormKey;
        var fightRefs = refs.Where(r => r.FormKey.ID != DeathclawRefId).OrderBy(r => r.FormKey.ID).ToList();
        var clawRef = refs.FirstOrDefault(r => r.FormKey.ID == DeathclawRefId);

        need(actors.Count >= 1 && actors.Count <= MaxFightActors, $"street fight: {PropActors} names {actors.Count} actors (want 1 to {MaxFightActors})");
        need(actors.SequenceEqual(fightRefs.Select(r => r.FormKey)),
             $"street fight: {PropActors} is not exactly the ACHRs 0x{FirstFightRefId:X}.. of the holding cell, in order");
        foreach (var r in refs)
        {
            need((r.MajorRecordFlagsRaw & 0x400) != 0, $"street fight: ACHR {r.FormKey.ID:X6} is not persistent");
            need((r.MajorRecordFlagsRaw & 0x800) != 0, $"street fight: ACHR {r.FormKey.ID:X6} is not initially disabled");
            need(r.Position.X < -1500f && r.Position.Y < -1000f, $"street fight: ACHR {r.FormKey.ID:X6} is not at merged Concord coordinates");
        }
        need(fightRefs.All(r => r.Base.FormKey == raiderBase), "street fight: a fight ACHR is not on the mission's Concord raider base");
        need(fightRefs.All(r => (r.EditorID ?? "").StartsWith(FightRefPrefix, StringComparison.Ordinal)), "street fight: a fight ACHR without the fight's EditorID prefix");
        need(spots.Count == fightRefs.Count * 3, $"street fight: {PropSpots} has {spots.Count} numbers for {fightRefs.Count} actors");
        if (spots.Count == fightRefs.Count * 3)
            for (int i = 0; i < fightRefs.Count; i++)
                need(MathF.Abs(spots[i * 3] - fightRefs[i].Position.X) < 0.01f && MathF.Abs(spots[i * 3 + 1] - fightRefs[i].Position.Y) < 0.01f &&
                     MathF.Abs(spots[i * 3 + 2] - fightRefs[i].Position.Z) < 0.01f,
                     $"street fight: spot {i} is not where ACHR {fightRefs[i].FormKey.ID:X6} is placed");
        for (int i = 0; i < fightRefs.Count; i++)
            for (int j = i + 1; j < fightRefs.Count; j++)
            {
                var d = fightRefs[i].Position - fightRefs[j].Position;
                need(d.X * d.X + d.Y * d.Y + d.Z * d.Z >= 1f, $"street fight: ACHRs {fightRefs[i].FormKey.ID:X6} and {fightRefs[j].FormKey.ID:X6} stand in each other");
            }

        need(boxes.Count >= BoxFloats * 2 && boxes.Count % BoxFloats == 0, $"street fight: {PropBoxes} has {boxes.Count} numbers (want a multiple of {BoxFloats}, two boxes or more)");
        int enter = 0, leave = 0;
        for (int o = 0; o + BoxFloats <= boxes.Count; o += BoxFloats)
        {
            if (boxes[o] < 0.5f) enter++; else leave++;
            need(boxes[o] == 0f || boxes[o] == 1f, $"street fight: box {o / BoxFloats} kind {boxes[o]}");
            need(boxes[o + 5] > 0f && boxes[o + 6] > 0f && boxes[o + 7] > 0f, $"street fight: box {o / BoxFloats} has a zero half size");
            need(MathF.Abs(boxes[o + 8] * boxes[o + 8] + boxes[o + 9] * boxes[o + 9] - 1f) < 1e-3f, $"street fight: box {o / BoxFloats} turn is not a cosine and a sine");
            need(boxes[o + 2] < -1500f && boxes[o + 3] < -1000f, $"street fight: box {o / BoxFloats} is not at merged Concord coordinates");
        }
        need(enter >= 1 && leave >= 1, $"street fight: {enter} enter box(es) and {leave} leave box(es) (want one or more of each)");
        need(pit.Count == 4 && pit[3] > 0f, $"street fight: {PropPit} is not centre and radius");
        need(spot.Count == 3, $"street fight: {PropSpot} is not three numbers");
        if (pit.Count == 4 && spot.Count == 3)
        {
            float dx = spot[0] - pit[0], dy = spot[1] - pit[1], dz = spot[2] - pit[2];
            need(dx * dx + dy * dy + dz * dz <= pit[3] * pit[3], "street fight: the Deathclaw's spot is outside the ball that calls it");
        }
        need((P(PropKills) as SF.IScriptIntPropertyGetter)?.Data > 0, $"street fight: {PropKills} missing or not positive");
        need((P(PropTimer) as SF.IScriptFloatPropertyGetter)?.Data > 0f, $"street fight: {PropTimer} missing or not positive");
        need((clawKey is null) == (clawRef is null), "street fight: the Deathclaw property and the Deathclaw ACHR do not go together");
        if (clawRef is not null)
        {
            need(clawKey == clawRef.FormKey, $"street fight: {PropClaw} is not ACHR 0x{DeathclawRefId:X}");
            need(clawRef.Base.FormKey != raiderBase && !clawRef.Base.IsNull, "street fight: the Deathclaw ACHR has no creature base of its own");
            need(spot.Count == 3 && MathF.Abs(spot[0] - clawRef.Position.X) < 0.01f && MathF.Abs(spot[1] - clawRef.Position.Y) < 0.01f &&
                 MathF.Abs(spot[2] - clawRef.Position.Z) < 0.01f, "street fight: the Deathclaw ACHR is not at its spot");
        }
        Console.WriteLine($"  street fight: {fightRefs.Count} actor(s) initially disabled, {enter} enter + {leave} leave box(es), " +
                          $"Deathclaw actor {(clawRef is null ? "none (no creature record named)" : clawRef.Base.FormKey.ToString())}, " +
                          $"switch {((P(PropSwitch) as SF.IScriptBoolPropertyGetter)?.Data == true ? "on" : "off")}");
    }

    /// <summary>Self-test of <see cref="Export"/> on a made-up Fallout 4 mod held in memory: which alias is made at
    /// which marker, which trigger is which, full sizes halved, the ball's radius, the quest script's two numbers,
    /// and the refusals. Synthetic only; no game file is read.</summary>
    public static bool SelfTestExport()
    {
        const float units = 70f;
        var rel = F4.Fallout4Release.Fallout4;
        Dictionary<FormKey, F4.IPlacedGetter> placed = new();
        F4.Fallout4Mod Build(Action<F4.Fallout4Mod, F4.Quest, Dictionary<FormKey, F4.IPlacedGetter>>? edit = null, bool ballIsBox = false, bool tilt = false)
        {
            var key = ModKey.FromFileName("SyntheticFallout4.esm");
            var f = new F4.Fallout4Mod(key, rel);
            var quest = new F4.Quest(new FormKey(key, DungeonQuestFo4), rel) { EditorID = "SynDungeon" };
            quest.Aliases ??= new();
            var raider = new F4.Npc(new FormKey(key, 0x900), rel) { EditorID = "SynRaider" };
            var clawNpc = new F4.Npc(new FormKey(key, 0x901), rel) { EditorID = "SynClaw" };
            f.Npcs.Add(raider);
            f.Npcs.Add(clawNpc);
            var placedNow = new Dictionary<FormKey, F4.IPlacedGetter>();
            F4.PlacedObject Marker(uint id, float x, float y, float z)
            {
                var m = new F4.PlacedObject(new FormKey(key, id), rel) { Position = new P3Float(x, y, z), Rotation = new P3Float(0f, 0f, 1f) };
                placedNow[m.FormKey] = m;
                return m;
            }
            var m1 = Marker(0xA01, 700f, 1400f, 70f);
            var m2 = Marker(0xA02, 1400f, 2100f, 140f);
            var m3 = Marker(0xA03, 2100f, 2800f, 210f);
            uint aid = 10;
            F4.QuestReferenceAlias Spot(F4.PlacedObject m)
            {
                var a = new F4.QuestReferenceAlias { ID = aid++, Name = "Spot" + aid };
                a.ForcedReference.SetTo(m.FormKey);
                quest.Aliases.Add(a);
                return a;
            }
            var s1 = Spot(m1);
            var s2 = Spot(m2);
            var s3 = Spot(m3);
            var at = new[] { s1, s2, s3, s2, s3 };
            for (int i = 0; i < ActorAliases.Length; i++)
            {
                var a = new F4.QuestReferenceAlias { ID = aid++, Name = ActorAliases[i] };
                a.CreateReferenceToObject = new F4.CreateReferenceToObject { AliasID = (short)at[i].ID };
                a.CreateReferenceToObject.Object.SetTo(raider.FormKey);
                quest.Aliases.Add(a);
            }
            var ca = new F4.QuestReferenceAlias { ID = aid++, Name = DeathclawAlias };
            ca.UniqueActor.SetTo(clawNpc.FormKey);
            quest.Aliases.Add(ca);
            var claw = new F4.PlacedNpc(new FormKey(key, 0xA10), rel) { Position = new P3Float(-700f, 700f, 35f), Rotation = new P3Float(0f, 0f, 2f) };
            claw.Base.SetTo(clawNpc.FormKey);
            claw.MajorRecordFlagsRaw |= 0x800;
            placedNow[claw.FormKey] = claw;
            var qs = new F4.ScriptEntry { Name = "SynQuestScript" };
            qs.Properties.Add(new F4.ScriptIntProperty { Name = KillsProperty, Data = 6 });
            qs.Properties.Add(new F4.ScriptIntProperty { Name = TimerProperty, Data = 200 });
            quest.VirtualMachineAdapter = new F4.QuestAdapter();
            quest.VirtualMachineAdapter.Scripts.Add(qs);
            F4.PlacedObject Trigger(uint id, string scriptName, int sets, int asks, P3Float pos, float turn, P3Float full, bool ball, uint questId = DungeonQuestFo4)
            {
                var t = new F4.PlacedObject(new FormKey(key, id), rel)
                {
                    Position = pos, Rotation = new P3Float(tilt && id == 0xB01 ? 0.3f : 0f, 0f, turn),
                    Primitive = new F4.PlacedPrimitive { Bounds = full, Type = ball ? F4.PlacedPrimitive.TypeEnum.Sphere : F4.PlacedPrimitive.TypeEnum.Box },
                };
                var se = new F4.ScriptEntry { Name = scriptName };
                var qp = new F4.ScriptObjectProperty { Name = "myQuest" };
                qp.Object.SetTo(new FormKey(key, questId));
                se.Properties.Add(qp);
                se.Properties.Add(new F4.ScriptIntProperty { Name = "StageToSet", Data = sets });
                se.Properties.Add(new F4.ScriptIntProperty { Name = "preReqStage", Data = asks });
                t.VirtualMachineAdapter = new F4.VirtualMachineAdapter();
                t.VirtualMachineAdapter.Scripts.Add(se);
                placedNow[t.FormKey] = t;
                return t;
            }
            Trigger(0xB01, "DefaultRefOnTriggerEnter", StageOn, 60, new P3Float(140f, 280f, 420f), 0.5f, new P3Float(280f, 140f, 70f), false);
            Trigger(0xB02, "DefaultRefOnTriggerLeave", StageAttack, 60, new P3Float(0f, 0f, 700f), 1.0f, new P3Float(1400f, 2800f, 700f), false);
            Trigger(0xB03, "defaultrefontriggerenter", StageDeathclaw, 75, new P3Float(-700f, 700f, 35f), 0f, new P3Float(1680f, 1680f, 1680f), !ballIsBox);
            Trigger(0xB04, "DefaultRefOnTriggerEnter", 12, 0, new P3Float(1f, 2f, 3f), 0f, new P3Float(10f, 10f, 10f), false);                 // another stage: not ours
            Trigger(0xB05, "DefaultRefOnTriggerEnter", StageOn, 60, new P3Float(1f, 2f, 3f), 0f, new P3Float(10f, 10f, 10f), false, 0x777);    // another quest: not ours
            f.Quests.Add(quest);
            edit?.Invoke(f, quest, placedNow);
            placed = placedNow;
            return f;
        }
        Dictionary<string, object?>? Run(F4.Fallout4Mod f) => Export(f, f.ToImmutableLinkCache<F4.IFallout4Mod, F4.IFallout4ModGetter>(), placed, units);
        bool Fail(string what) { Console.WriteLine("FAIL  street fight reader: " + what); return false; }
        static bool Near(float a, float b) => MathF.Abs(a - b) < 1e-4f;

        var doc = Run(Build());
        if (doc is null) return Fail("no data for a mod that carries the quest");
        var actors = ((List<object>)doc["actors"]!).Cast<Dictionary<string, object?>>().ToList();
        var wantMarkers = new[] { "000A01", "000A02", "000A03", "000A02", "000A03" };
        if (actors.Count != 5 || !actors.Select(a => (string)a["alias"]!).SequenceEqual(ActorAliases) ||
            !actors.Select(a => (string)a["marker"]!).SequenceEqual(wantMarkers) || actors.Any(a => (string)a["base"]! != "SynRaider"))
            return Fail("the five actors are not read from the aliases they are made at");
        var p0 = (float[])actors[0]["pos"]!;
        if (!Near(p0[0], 10f) || !Near(p0[1], 20f) || !Near(p0[2], 1f)) return Fail("an actor's spot is not the marker's place in metres");
        var boxes = ((List<object>)doc["boxes"]!).Cast<Dictionary<string, object?>>().ToList();
        if (boxes.Count != 2) return Fail($"{boxes.Count} boxes (want the quest's enter and leave box only)");
        var enter = boxes.First(b => (string)b["event"]! == "enter");
        var leave = boxes.First(b => (string)b["event"]! == "leave");
        var eh = (float[])enter["half"]!;
        var lh = (float[])leave["half"]!;
        if (!Near(eh[0], 2f) || !Near(eh[1], 1f) || !Near(eh[2], 0.5f) || !Near(lh[0], 10f) || !Near(lh[1], 20f) || !Near(lh[2], 5f))
            return Fail("a box's full size is not halved into metres");
        if ((int)enter["sets"]! != StageOn || (int)leave["sets"]! != StageAttack || !Near((float)enter["turn"]!, 0.5f) || !Near((float)leave["turn"]!, 1.0f))
            return Fail("a box's stage or turn is wrong");
        var ball = (Dictionary<string, object?>)doc["deathclaw_ball"]!;
        if (!Near((float)ball["radius"]!, 12f) || (int)ball["asks"]! != 75) return Fail("the ball's radius is not half its full size in metres");
        var clawRow = (Dictionary<string, object?>)doc["deathclaw"]!;
        var cpos = (float[])clawRow["pos"]!;
        if ((string)clawRow["src"]! != "000A10" || !Near(cpos[0], -10f) || !Near(cpos[1], 10f) || !Near(cpos[2], 0.5f)) return Fail("the Deathclaw's placed spot");
        if ((int)doc["kills_to_spawn_deathclaw"]! != 6 || (int)doc["deathclaw_failsafe_s"]! != 200) return Fail("the quest script's two numbers");

        var noQuest = new F4.Fallout4Mod(ModKey.FromFileName("SyntheticFallout4.esm"), rel);
        placed = new();
        if (Export(noQuest, noQuest.ToImmutableLinkCache<F4.IFallout4Mod, F4.IFallout4ModGetter>(), placed, units) is not null)
            return Fail("data for a mod without the quest");

        var refusals = new (string Name, Func<F4.Fallout4Mod> Make)[]
        {
            ("a Deathclaw trigger that is a box", () => Build(ballIsBox: true)),
            ("a tilted trigger", () => Build(tilt: true)),
            ("no leave box", () => Build((f, q, pl) => pl.Remove(new FormKey(f.ModKey, 0xB02)))),
            ("no Deathclaw trigger", () => Build((f, q, pl) => pl.Remove(new FormKey(f.ModKey, 0xB03)))),
            ("no placed Deathclaw", () => Build((f, q, pl) => pl.Remove(new FormKey(f.ModKey, 0xA10)))),
            ("an actor alias missing", () => Build((f, q, pl) => q.Aliases!.Remove(q.Aliases!.OfType<F4.QuestReferenceAlias>().First(a => a.Name == ActorAliases[3])))),
            ("a marker that is not placed", () => Build((f, q, pl) => pl.Remove(new FormKey(f.ModKey, 0xA02)))),
            ("no kill number", () => Build((f, q, pl) => q.VirtualMachineAdapter!.Scripts[0].Properties.RemoveAt(0))),
        };
        foreach (var (name, make) in refusals)
        {
            bool refused = false;
            try { Run(make()); }
            catch (Mission.Refusal) { refused = true; }
            if (!refused) return Fail("accepted " + name);
            Console.WriteLine($"refused: street fight reader, {name}");
        }
        Console.WriteLine("verified: street fight reader (aliases to markers, enter / leave boxes halved, ball radius, quest numbers)");
        return true;
    }

    /// <summary>Synthetic points rows for the self-test: made-up shapes near the synthetic museum door.</summary>
    public const string SyntheticPointsJson = """
        "street_fight": {"source": "synthetic", "kills_to_spawn_deathclaw": 4, "deathclaw_failsafe_s": 120,
          "actors": [{"alias": "SynA", "marker": "000001", "base": "Syn", "pos": [-850.0, 1020.0, 88.0], "rot": [0, 0, 1.0]},
                     {"alias": "SynB", "marker": "000002", "base": "Syn", "pos": [-856.0, 1050.0, 91.0], "rot": [0, 0, 2.0]},
                     {"alias": "SynC", "marker": "000003", "base": "Syn", "pos": [-866.0, 1057.0, 88.0], "rot": [0, 0, 2.2]},
                     {"alias": "SynLookout", "marker": "000004", "base": "Syn", "pos": [-842.0, 1009.0, 101.0], "rot": [0, 0, 2.0]},
                     {"alias": "SynBoss", "marker": "000003", "base": "Syn", "pos": [-866.0, 1057.0, 88.0], "rot": [0, 0, 2.2]}],
          "boxes": [{"src": "000011", "event": "enter", "sets": 75, "asks": 60, "pos": [-804.0, 985.0, 101.5], "turn": 0.5, "half": [4.0, 1.5, 1.4]},
                    {"src": "000012", "event": "enter", "sets": 75, "asks": 60, "pos": [-880.5, 1050.25, 91.0], "turn": 0.0, "half": [2.0, 1.0, 1.4]},
                    {"src": "000012", "event": "leave", "sets": 76, "asks": 75, "pos": [-880.5, 1050.25, 91.0], "turn": 0.0, "half": [2.0, 1.0, 1.4]},
                    {"src": "000013", "event": "leave", "sets": 76, "asks": 60, "pos": [-797.0, 990.0, 101.0], "turn": 0.5, "half": [13.0, 18.0, 6.0]}],
          "deathclaw_ball": {"src": "000014", "asks": 75, "pos": [-868.0, 1060.0, 88.0], "radius": 15.0},
          "deathclaw": {"src": "000015", "base": "SynClaw", "pos": [-868.0, 1060.5, 88.0], "rot": [0, 0, 2.3]}}
        """;
}

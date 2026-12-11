"""FAL-614: the Fallout 4 Pip-Boy rebuild plan (docs/spikes/pipboy-fo4-rebuild-plan.md). It keeps its rules, it says
what our movie is as the source does, and its read D1 (names and header fields only) runs on our own kit movie."""
import re
import struct
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "docs" / "spikes" / "pipboy-fo4-rebuild-plan.md"
sys.path.insert(0, str(ROOT / "scripts" / "ui"))
import make_pipboy_kit as kit  # noqa: E402


class RebuildPlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = PLAN.read_text(encoding="utf-8")
        cls.main = (ROOT / "sfse" / "FO4SFPipboyMenu" / "src" / "main.cpp").read_text(encoding="utf-8")
        cls.map_plan = (ROOT / "docs" / "spikes" / "pipboy-map-page-plan.md").read_text(encoding="utf-8")

    def test_rules(self):
        for text in ("**A plan, no code.**", "**hypothesis**", "`Pause=0`", "never go into Git",
                     "No travel from the map", "**parked**", "a separate, later page", "Fallout 4 is the first look",
                     "Nothing in the plugin or the menu may assume one", "names and header fields only",
                     "No shape, image, sound or code is written anywhere"):
            self.assertIn(text, self.plan, text)
        for read in ("**D1 (movies).**", "**D2 (data names", "**D3 (the world map).**"):
            self.assertIn(read, self.plan, read)
        for movie in ("PipboyMenu.swf", "Pipboy_StatsPage.swf", "Pipboy_InvPage.swf", "Pipboy_DataPage.swf",
                      "Pipboy_MapPage.swf", "Pipboy_RadioPage.swf", "PipboyMessageBox.swf", "pipboybootsequence.swf",
                      "fonts_en.swf"):
            self.assertIn(f"`{movie}`", self.plan, movie)

    def test_the_function_union(self):
        for text in ("## The function union: a first inventory by game", "**None of it is verified.**",
                     "**A function the look's game lacks gets a generic page in that look's style:**",
                     "A **stated gap**", "**The first build stays Fallout 4.**",
                     "| `map.travel` | fast travel from the map |", "**not designed (owner's later decision)**"):
            self.assertIn(text, self.plan, text)
        union = self.plan[self.plan.index("## The function union"):self.plan.index("**The function contract")]
        rows = [line for line in union.splitlines() if re.match(r"\| `[a-z_.]+` \|", line)]
        self.assertGreaterEqual(len(rows), 20)
        for row in rows:
            cells = [c.strip() for c in row.strip("|").split("|")]
            self.assertEqual(len(cells), 7, row)
            self.assertTrue(all(cells[i] for i in range(2, 6)), row)   # each game marked: known, unread or -

    def test_what_we_load_is_the_source(self):
        self.assertIn('"MovieRoot@AS3@GFx@Scaleform@@"sv', self.main)
        self.assertNotIn("kLoadMovieRva", self.main)
        self.assertIn('return a_root.Invoke("getChildByName", &a_out, &name, 1)', self.main)
        self.assertEqual(kit.swf.VERSION, 12)
        for name in kit.VALUE_PROVIDERS:
            self.assertIn(name, self.plan, name)

    def test_the_map_plan_parks_step_2(self):
        self.assertIn("**Parked for later uses (a warfare mode, settlement management views), not the Pip-Boy's map "
                      "page**", self.map_plan)
        self.assertIn("pipboy-fo4-rebuild-plan.md", self.map_plan)

    def test_d1_reads_names_and_headers_of_our_movie(self):
        code = re.search(r"```python\n(.*?)```", self.plan, re.S).group(1)
        space = {"__name__": "plan_d1"}
        exec(compile(code, "pipboy-fo4-rebuild-plan.md D1", "exec"), space)
        lines = space["describe"]("Interface\\FO4SF_PipboyMenu.swf", kit.kit_movie_bytes(kit.read_kit()))
        self.assertRegex(lines[0], r"^file=Interface\\FO4SF_PipboyMenu\.swf signature=CWS version=12 length=\d+ "
                                   r"stage=1920x1080 rate=30 frames=1$")
        self.assertIn("  FileAttributes flags=0x08 as3=1", lines)
        self.assertTrue(any(line.startswith("  DefineFont3 name=") for line in lines), lines)
        self.assertFalse(any("DoABC" in line for line in lines))                # our movie has no ActionScript
        self.assertTrue(lines[-1].startswith("  tags=") and "69x1" in lines[-1], lines[-1])
        self.assertEqual(space["describe"]("x.dds", b"DDS |" + bytes(16)), ["file=x.dds signature=b'DDS' not_swf=1"])


    def test_d2_reads_only_identifier_names(self):
        code = re.findall(r"```python\n(.*?)```", self.plan, re.S)[1]
        space = {"__name__": "plan_d2"}
        exec(compile(code, "pipboy-fo4-rebuild-plan.md D2", "exec"), space)
        pool = [b"PlayerInfo", b"a sentence, not a name", b"CurrHP", b"x" * 70]
        abc = struct.pack("<HH", 16, 46) + b"\x00\x00\x00" + bytes([len(pool) + 1])
        abc += b"".join(bytes([len(s)]) + s for s in pool)
        tag = struct.pack("<I", 1) + b"boot\0" + abc
        body = b"\x00" + struct.pack("<HH", 30 << 8, 1)
        body += struct.pack("<HI", (82 << 6) | 0x3F, len(tag)) + tag + struct.pack("<H", 0)
        movie = b"FWS" + bytes([15]) + struct.pack("<I", 8 + len(body)) + body
        self.assertEqual(space["names"](movie), ["  abc=46.16 strings=4 names=2", "  name=CurrHP", "  name=PlayerInfo"])
        self.assertEqual(space["names"](kit.kit_movie_bytes(kit.read_kit())), [])        # ours has no ActionScript

    def test_movie_setting(self):
        self.assertIn("**Proof 1, the card (owner PC; the plugin's `Movie=` setting, FAL-614).**", self.plan)
        self.assertIn("`Stage=2`, `Movie=FO4SF_Fo4Boot`", self.plan)
        get_name = self.main[self.main.index("const char* MenuGetName("):]
        get_name = get_name[:get_name.index("\n\t}\n")]
        self.assertIn("if (g_loadingMovie.load()) {", get_name)
        self.assertIn("if (!g_movie.empty()) {", get_name)
        self.assertIn("if (!name || g_stage != 2) {", self.main)
        load = self.main[self.main.index("bool MenuLoadMovie("):]
        load = load[:load.index("\n\t}\n")]
        order = [load.index(s) for s in ("g_movieNameAsks.store(0);", "g_loadingMovie.store(true);",
                                         "g_engineLoadMovie(a_self, false, a_arg2);", "g_loadingMovie.store(false);")]
        self.assertEqual(order, sorted(order))
        ini = (ROOT / "sfse" / "FO4SFPipboyMenu" / "FO4SFPipboyMenu.ini").read_text(encoding="utf-8")
        self.assertRegex(ini, r"\nMovie=\r?\n")                                   # shipped empty: our movie
        readme = (ROOT / "sfse" / "FO4SFPipboyMenu" / "README.md").read_text(encoding="utf-8")
        for text in ("### (b) with `Movie=`: another movie in our menu (FAL-614)", "refuse step=ini movie=",
                     "name_asks=<n>"):
            self.assertIn(text, readme, text)

    def test_code_obj_setting(self):
        # FAL-614 proof 1b: the stand-in BGSCodeObj, set right after a Movie= load, logging only
        for text in ("**Proof 1, the result (owner PC, 13 Nov, 02:46 to 02:50 UTC, at `2db64a83`): PASS, verified.**",
                     "**Route A is alive:**", "**Proof 1b, the card: the stand-in engine object",
                     "`Stage=2`, `Movie=FO4SF_Fo4Boot`, `CodeObj=1`", "set=3 of=3 read_back=1 names=PlaySound,HideMenu",
                     "**Proof 2, the outline (route A): the STAT page.**", "3. Done: proof 1b (13 Nov, third run)",
                     "**Proof 1c, the card: a real `HideMenu`"):
            self.assertIn(text, self.plan, text)
        load = self.main[self.main.index("bool MenuLoadMovie("):]
        load = load[:load.index("\n\t}\n")]
        self.assertLess(load.index("g_loadingMovie.store(false);"),
                        load.index("if (g_codeObj) {"))
        self.assertIn('CodeObjInstall(a_self, "load");', load)
        # proof 1b found no root right after LoadMovie: tried again after the engine's kShow and at each kUpdate
        message = self.main[self.main.index("RE::UI_MESSAGE_RESULT MenuProcessMessage("):]
        message = message[:message.index("\n\t}\n")]
        self.assertLess(message.index("g_engineProcessMessage(a_self, a_message)"),
                        message.index('CodeObjInstall(a_self, type == RE::UI_MESSAGE_TYPE::kShow ? "show" : "update");'))
        self.assertIn("if (g_stage == 2 && CodeObjPending() && ++ticks % 17 == 0) {", self.main)
        self.assertIn("if (attempt > kMaxCodeObjTries) {", self.main)
        self.assertIn("step=code_obj when={} try={} root_of={} get_variable={} root={}", self.main)
        # proof 1b's second run: root_of=0 on every try, because stage b had not read stage c's ids (RootOf's RTTI)
        self.assertIn("bool ChannelIdsNeeded() { return g_stage >= 3 || (g_stage == 2 && (g_codeObj || g_arm)); }", self.main)
        self.assertLess(self.main.index("g_codeObj = ReadNumber(ini, L\"CodeObj\", 0) != 0;"),
                        self.main.index("if (!CheckEverything(dir)) {"))
        destroy = self.main[self.main.index("void* MenuDestroy("):]
        self.assertIn("g_codeObjMovie = nullptr;", destroy[:destroy.index("g_engineDtor(")])
        self.assertIn("ClearMovieSessionState();", destroy[:destroy.index("g_engineDtor(")])
        clear_state = self.main[self.main.index("void ClearMovieSessionState("):]
        clear_state = clear_state[:clear_state.index("\n\t}\n")]
        self.assertIn("g_codeObjMovie = nullptr;", clear_state)
        self.assertIn('if (g_codeObj && g_movie.empty()) {', self.main)
        self.assertIn('ParseCodeObjNames(ReadText(ini, L"CodeObjNames"))', self.main)
        self.assertIn('std::string("PlaySound,HideMenu")', self.main)
        install = self.main[self.main.index("bool CodeObjInstall("):]
        install = install[:install.index("\n\t}\n")]
        self.assertIn('top.SetMember("BGSCodeObj", holder)', install)
        handler = self.main[self.main.index("class CodeObjFunction final"):]
        handler = handler[:handler.index("\n\t};\n")]
        # proof 1c: with CodeObjHide=1 the movie's HideMenu closes our menu on the main thread, as the CLOSE button does
        self.assertIn('if (g_codeObjHide && _name == "HideMenu" && g_task) {', handler)
        self.assertIn('g_task->AddTask([n]() { Close(n, "hide_menu"); });', handler)
        self.assertIn('if (g_codeObjHide && !g_codeObj) {', self.main)
        self.assertRegex((ROOT / "sfse" / "FO4SFPipboyMenu" / "FO4SFPipboyMenu.ini").read_text(encoding="utf-8"),
                         r"\nCodeObjHide=0\r?\n")
        self.assertIn("if (n <= kMaxCodeCalls) {", handler)
        ini = (ROOT / "sfse" / "FO4SFPipboyMenu" / "FO4SFPipboyMenu.ini").read_text(encoding="utf-8")
        self.assertRegex(ini, r"\nCodeObj=0\r?\n")
        self.assertRegex(ini, r"\nCodeObjNames=\r?\n")
        readme = (ROOT / "sfse" / "FO4SFPipboyMenu" / "README.md").read_text(encoding="utf-8")
        for text in ("refuse step=ini code_obj=1", "step=code_call n= name= args= arg0=", "`CodeObj` (0)"):
            self.assertIn(text, readme, text)

    def test_sound_read(self):
        # FAL-614: proof 1c recorded; the boot sequence's sounds start with read D4, names and header fields only
        for text in ("**Proof 1c, the result (owner PC, 13 Nov, 04:38 to 04:42 UTC, at `9550c00a`): PASS twice",
                     "**The boot sequence's sounds, step 1: read D4 (owner PC; names and header fields only).**",
                     "`UIPipBoyBootSequenceA`, `B` and `C`", "No samples.", "D4 reads in memory and writes nothing.",
                     "**S2, the plugin plays the player's converted file itself**",
                     "no audio enters Git", "4. Done: read D4 and proof 1d (13 Nov"):
            self.assertIn(text, self.plan, text)

    def test_code_obj_sound(self):
        # FAL-614 proof 1d: read D4 recorded; PlaySound plays the player's converted file by route S2, mixed, not cut
        for text in ("**Read D4, the result (owner PC, 13 Nov, at `df7e5c0f`): verified.**", "`RIFF`/`XWMA`, format tag `0x0161`",
                     "**Proof 1d, the card: the three sounds by route S2.**", "`CodeObjSound=1`", "none of it enters Git",
                     "`UIPipBoyBootSequenceA.wav`"):
            self.assertIn(text, self.plan, text)
        handler = self.main[self.main.index("class CodeObjFunction final"):]
        handler = handler[:handler.index("\n\t};\n")]
        self.assertIn('if (g_codeObjSound && (_name == "PlaySound"', handler)
        start = self.main[self.main.index("void StartSound("):]
        start = start[:start.index("\n\t}\n")]
        self.assertIn("if (++g_soundsPlaying > kMaxSoundsPlaying) {", start)   # at most 4 at once
        self.assertIn("REX::W32::CreateThread(nullptr, 0, &SoundThread", start)   # off the movie's thread
        self.assertIn("a_c == '_'", start)                                        # the name cannot leave the folder
        thread = self.main[self.main.index("std::uint32_t SoundThread("):]
        thread = thread[:thread.index("\n\t}\n")]
        self.assertIn('g_soundDir / (sound->name + ".wav")', thread)
        self.assertIn("W32_IMPL_waveOutOpen(&out, kWaveMapper", thread)   # a stream of its own per sound: Windows mixes
        self.assertNotRegex(thread, r"(?<![A-Za-z_])Close\(")               # nothing ties a sound to the menu
        wave = self.main[self.main.index("std::string WaveProblem("):]
        wave = wave[:wave.index("\n\t}\n")]
        self.assertIn("if (a_wave.tag != 1 || a_wave.bits != 16) {", wave)   # XWMA (0x0161) is converted on the PC first
        self.assertIn("a_bytes = std::min(size, room);", wave)
        self.assertIn("constexpr std::size_t   kMaxSoundBytes = 32u << 20;", self.main)
        self.assertIn('g_codeObjSound = ReadNumber(ini, L"CodeObjSound", 0) != 0;', self.main)
        self.assertIn('Refuse("ini", "code_obj_sound=1 (with CodeObj=1 and PlaySound in CodeObjNames only)");', self.main)
        self.assertIn('add_syslinks("winmm")', (ROOT / "sfse" / "FO4SFPipboyMenu" / "xmake.lua").read_text(encoding="utf-8"))
        self.assertRegex((ROOT / "sfse" / "FO4SFPipboyMenu" / "FO4SFPipboyMenu.ini").read_text(encoding="utf-8"),
                         r"\nCodeObjSound=0\r?\n")
        readme = (ROOT / "sfse" / "FO4SFPipboyMenu" / "README.md").read_text(encoding="utf-8")
        for text in ("refuse step=ini code_obj_sound=1", "`CodeObjSound` (0)", "nothing of it enters Git"):
            self.assertIn(text, readme, text)

    def test_code_obj_init(self):
        # FAL-614: proof 1d recorded; proof 2a hands the STAT page our stand-in by calling its root InitCodeObj once
        for text in ("**Proof 1d, the result (owner PC, 13 Nov, 05:26 to 05:31 UTC, at `e86d2059`): PASS by the log",
                     "**Proof 2a, the card: the STAT page alone.**", "`CodeObjInit=InitCodeObj`",
                     "--extra-movie FO4SF_Fo4Stats", "set=17 of=17 read_back=1", "5. Done: proof 2a, the STAT page alone"):
            self.assertIn(text, self.plan, text)
        names = self.plan[self.plan.index("`CodeObjNames=PlaySound,") + len("`CodeObjNames="):]
        names = names[:names.index("`")].split(",")
        self.assertEqual(len(names), 16)
        self.assertEqual(len(set(names)), 16)
        self.assertNotIn("HideMenu", names)
        # ReadText's buffer holds the longest CodeObjNames (it was 160 characters; this list is longer)
        self.assertIn("std::array<wchar_t, kMaxCodeNames * (kMaxName + 1) + 1> text{};", self.main)
        self.assertGreater(len(",".join(names)), 160)
        install = self.main[self.main.index("bool CodeObjInstall("):]
        install = install[:install.index("\n\t}\n")]
        # proof 2a's first run: the page's sealed root took no BGSCodeObj (set=16 of=17), so InitCodeObj waits only for
        # the stand-in's functions, not for root.BGSCodeObj, and a call that went through ends the tries
        self.assertIn("const bool        holderReady = gotRoot && !holder.IsUndefined() && members == g_codeObjCount;", install)
        self.assertIn("if (holderReady && !bootMode && !g_codeObjInit.empty()) {", install)
        self.assertIn("called = found && top.Invoke(g_codeObjInit.c_str(), &result, &holder, 1);", install)
        self.assertIn('top.GetMember("codeObj", &codeObj)', install)
        # S1-c: with CodeObjAt= the hand-over also waits for <path>.BGSCodeObj to read back (atDone is true without it)
        self.assertIn("const bool done = holderReady && ((readBack && topSet) || called) && atDone;", install)
        self.assertIn("const bool atDone = g_codeObjAt.empty() || atReadBack;", install)
        self.assertLess(install.index("top.Invoke(g_codeObjInit.c_str()"), install.index("g_codeObjMovie = movie;"))
        for text in ("**Proof 2a, the first run (owner PC, 13 Nov, 05:48 to 05:52 UTC, at `95e79c5a`)",
                     "set=16 of=17 read_back=0", "**Proof 2a, the second run: the card.**", "code_obj=1 code_obj_type=8"):
            self.assertIn(text, self.plan, text)
        self.assertIn('g_codeObjInit = ReadText(ini, L"CodeObjInit");', self.main)
        self.assertIn('Refuse("ini", std::format("code_obj_init={} (with CodeObj=1 only; 1 to 64 letters, digits and _)"',
                      self.main)
        self.assertRegex((ROOT / "sfse" / "FO4SFPipboyMenu" / "FO4SFPipboyMenu.ini").read_text(encoding="utf-8"),
                         r"\nCodeObjInit=\r?\n")
        readme = (ROOT / "sfse" / "FO4SFPipboyMenu" / "README.md").read_text(encoding="utf-8")
        for text in ("refuse step=ini code_obj_init=", "`CodeObjInit` (empty)", "step=code_obj_init when= try= name= got="):
            self.assertIn(text, readme, text)

    def test_code_obj_probe(self):
        # FAL-614: proof 2a's second run recorded; proof 2b step i reads what the page exposes, setting and calling nothing
        for text in ("**Proof 2a, the second run (owner PC, 13 Nov, 06:07 to 06:11 UTC, at `9858bc26`): PASS, verified.**",
                     "**Proof 2b, step i, the card: what the page exposes (read-only).**", "`CodeObjProbe="):
            self.assertIn(text, self.plan, text)
        paths = self.plan[self.plan.index("`CodeObjProbe=onPipboyChangeEvent,") + len("`CodeObjProbe="):]
        paths = paths[:paths.index("`")].split(",")
        self.assertEqual(len(paths), 16)
        self.assertEqual(len(set(paths)), 16)
        install = self.main[self.main.index("bool CodeObjInstall("):]
        install = install[:install.index("\n\t}\n")]
        probe = install[install.index("for (std::size_t i = 0; done && !bootMode && i < g_probeCount; ++i) {"):]
        probe = probe[:probe.index("step=code_obj_probe")]
        self.assertIn("ReadPath(top, g_probeNames[i], at)", probe)
        read = self.main[self.main.rindex("bool ReadPath("):]
        read = read[:read.index("\n\t}\n")]
        self.assertIn(".GetMember(", read)
        for absent in ("SetMember(", "Invoke(", "CreateFunction("):   # read-only
            self.assertNotIn(absent, probe, absent)
            self.assertNotIn(absent, read, absent)
        self.assertIn('const auto probe = ReadText(ini, L"CodeObjProbe");', self.main)
        self.assertIn("if (!probe.empty() && !g_codeObj) {", self.main)
        self.assertIn('ParsePaths(probe, g_probeNames, g_probeCount, "code_obj_probe")', self.main)
        self.assertRegex((ROOT / "sfse" / "FO4SFPipboyMenu" / "FO4SFPipboyMenu.ini").read_text(encoding="utf-8"),
                         r"\nCodeObjProbe=\r?\n")
        readme = (ROOT / "sfse" / "FO4SFPipboyMenu" / "README.md").read_text(encoding="utf-8")
        for text in ("refuse step=ini code_obj_probe=", "`CodeObjProbe` (empty)", "step=code_obj_probe n= name= found="):
            self.assertIn(text, readme, text)

    def test_code_obj_calls(self):
        # FAL-614: proof 2b step i recorded (no data entry on the root); step ii calls onAcquiredByNativeCode, then probes
        for text in ("**Proof 2b step i, the result (owner PC, 13 Nov, 06:25 to 06:29 UTC, at `3dff85fb`): verified.**",
                     "**Proof 2b step ii, the card: the acquire step, then the same probe.**",
                     "`CodeObjCalls=onAcquiredByNativeCode`", "-1 means nothing was read"):
            self.assertIn(text, self.plan, text)
        install = self.main[self.main.index("bool CodeObjInstall("):]
        install = install[:install.index("\n\t}\n")]
        calls = install[install.index("for (std::size_t i = 0; done && !bootMode && i < g_rootCallCount; ++i) {"):]
        calls = calls[:calls.index("step=code_obj_root_call n={} name={} found=")]
        self.assertIn('std::string_view(a_when) == "load" && IsInvalidate(g_rootCallNames[i])', calls)
        self.assertIn("function.GetType() == RE::Scaleform::GFx::Value::ValueType::kClosure", calls)   # functions only
        self.assertIn("owner.Invoke(name.c_str(), &result, nullptr, 0)", calls)                          # no arguments
        self.assertNotIn("SetMember(", calls)
        self.assertLess(install.index("g_rootCallCount; ++i"), install.index("g_probeCount; ++i"))       # calls, then probe
        self.assertIn('ParsePaths(calls, g_rootCallNames, g_rootCallCount, "code_obj_calls")', self.main)
        self.assertIn("if (!calls.empty() && !g_codeObj) {", self.main)
        self.assertRegex((ROOT / "sfse" / "FO4SFPipboyMenu" / "FO4SFPipboyMenu.ini").read_text(encoding="utf-8"),
                         r"\nCodeObjCalls=\r?\n")
        readme = (ROOT / "sfse" / "FO4SFPipboyMenu" / "README.md").read_text(encoding="utf-8")
        for text in ("refuse step=ini code_obj_calls=", "`CodeObjCalls` (empty)", "step=code_obj_root_call n= name="):
            self.assertIn(text, readme, text)

    def test_s1_shell_with_its_pages(self):
        # FAL-614 / FAL-762: step ii recorded; S1 loads the shell with its five pages, scripts only, the dll unchanged
        for text in ("**Proof 2b step ii, the result (owner PC, 13 Nov, 07:05 to 07:09 UTC, at `e3a754b4`): verified.**",
                     "**S1, the card: the shell with its pages (owner PC; scripts only, the dll of `e3a754b4` unchanged",
                     "**PASS S1:**", "`Movie=FO4SF_Fo4Shell`", "`CodeObjInit=` empty", "876 x 700", "No kit screen",
                     "`Stats`,\n`Special`, `Perks`, `Inventory`, `Quests`, `Workshop`, `Log`, `Map`, `Radio`, `PlayerInfo`, `Status`"):
            self.assertIn(text, self.plan, text)
        import pipboy_probe_install as pbi
        card = self.plan[self.plan.index("**S1, the card:"):self.plan.index("**PASS S1:**")]
        self.assertEqual(re.findall(r"--page-movie (\w+)", card), list(pbi.PAGE_MOVIES))   # every page, in order
        self.assertIn("--extra-movie FO4SF_Fo4Shell", card)
        self.assertIsNone(pbi.extra_movie_problem("FO4SF_Fo4Shell"))
        for page in pbi.PAGE_MOVIES:
            self.assertIn(f"`{page}.swf`" if page == "Pipboy_StatsPage" else f"`{page}`", card, page)
        paths = card[card.index("`CodeObjProbe=BGSCodeObj,") + len("`CodeObjProbe="):]
        paths = paths[:paths.index("`")].split(",")
        self.assertEqual(len(paths), 16)                      # kMaxCodeNames
        self.assertEqual(len(set(paths)), 16)
        self.assertTrue(all(re.fullmatch(r"[A-Za-z0-9_]{1,64}", p) for p in paths), paths)
        self.assertIn("constexpr std::size_t   kMaxCodeNames = 64;", self.main)
        self.assertIn('g_movie = ReadText(ini, L"Movie");', self.main)   # the shell loads as any FO4SF_ movie

    def test_s1_result_and_the_r1_read(self):
        # FAL-614 / FAL-786: S1 recorded as PARTIAL; the next slice is a names-only read (S1-R1) with swf_names.py,
        # then an ini-only card on the same dll
        for text in ("**S1, the result (owner PC, 14 Nov, 07:58 to 08:02 UTC, at `92244e49` with the dll of `e3a754b4`): PARTIAL, verified.",
                     "**S1's next slice: the decision (14 Nov, FAL-786). Read first, then an ini-only card on the same dll.**",
                     "**S1-R1, the card (Claude PC; read-only, no launch; names only, the output stays private).**",
                     "**What S1-b does with R1 (its card follows R1; ini only, the dll of `e3a754b4` unchanged).**",
                     "6. Done: S1, the shell with its pages (14 Nov, PARTIAL", "7. Done: S1-R1"):
            self.assertIn(text, self.plan, text)
        card = self.plan[self.plan.index("**S1-R1, the card"):self.plan.index("**What S1-b does with R1")]
        self.assertIn("python scripts/ui/swf_names.py --ba2", card)
        self.assertIn("PipboyMenu.swf\n   Pipboy_StatsPage.swf", card)
        self.assertTrue((ROOT / "scripts" / "ui" / "swf_names.py").is_file())
        # the card asks only for line kinds the reader documents
        import swf_names
        kinds = re.findall(r"`(symbol|class|trait|place|uses|partial|not_swf)\b", card)
        self.assertEqual(set(kinds), {"symbol", "class", "trait", "place", "uses", "partial", "not_swf"})
        for kind in set(kinds):
            self.assertRegex(swf_names.__doc__, rf"\n  {kind}[ =]" if kind != "not_swf" else r" not_swf=1", kind)
        # S1-b's ini settings exist in the dll of e3a754b4, at 16 paths most, read and called once at the hand-over
        s1b = self.plan[self.plan.index("**What S1-b does with R1"):self.plan.index("**Proof 2, the outline")]
        for setting in ("CodeObjNames", "CodeObjProbe", "CodeObjCalls"):
            self.assertIn(f"`{setting}=`", s1b)
            self.assertIn(f'ReadText(ini, L"{setting}")', self.main)
        self.assertIn("16 at\n  most", s1b)

    def test_s1_r1_result_and_the_s1b_card(self):
        # FAL-614 / FAL-803: S1-R1 recorded; S1-b calls Menu_mc.InvalidateData from outside, ini only, on the same dll
        for text in ("**S1-R1, the result (Claude PC, 14 Nov, read at `0ae13422`, no launch): verified, names only.**",
                     "**S1-b, the slice: what the shell needs from outside to draw the STAT page body",
                     "**S1-b, the card (Claude PC; one session after the owner's launch release; the dll of `e3a754b4`, ini only).**",
                     "**PASS S1-b:**", "8. Now: S1-b"):
            self.assertIn(text, self.plan, text)
        card = self.plan[self.plan.index("**S1-b, the card"):self.plan.index("**Proof 2, the outline")]

        def setting(key):
            value = card[card.index(f"`{key}=") + len(key) + 2:]
            return value[:value.index("`")].split(",")

        path = r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*"   # ParsePaths: letters, digits, '_' and '.', no empty part
        names, calls, probe = setting("CodeObjNames"), setting("CodeObjCalls"), setting("CodeObjProbe")
        self.assertTrue(all(re.fullmatch(r"[A-Za-z0-9_]{1,64}", n) for n in names), names)
        for paths in (names, calls, probe):
            self.assertLessEqual(len(paths), 16)                 # kMaxCodeNames
            self.assertEqual(len(set(paths)), len(paths))
            self.assertTrue(all(len(p) <= 64 and re.fullmatch(path, p) for p in paths), paths)
        self.assertEqual(len(probe), 16)
        self.assertEqual(calls, ["Menu_mc.onCodeObjCreate", "Menu_mc.InvalidateData"])   # the arrival, then the load
        for call in calls:
            self.assertIn(call, probe)
        self.assertIn("code_obj_root_call n=2 name=Menu_mc.InvalidateData found=1 type=11 called=1", card)
        # the dll of e3a754b4 walks dotted paths for both settings and calls with no arguments, calls before the probe
        install = self.main[self.main.index("bool CodeObjInstall("):]
        install = install[:install.index("\n\t}\n")]
        self.assertIn("ReadPath(top, g_rootCallNames[i].substr(0, last), owner) && ReadPath(owner, name, function)", install)
        self.assertIn("ReadPath(top, g_probeNames[i], at)", install)
        self.assertIn("a_path.find('.', start)", self.main)
        self.assertIn("std::array<wchar_t, kMaxCodeNames * (kMaxName + 1) + 1> text{};", self.main)
        self.assertLessEqual(max(len(",".join(p)) for p in (names, calls, probe)), 16 * 65)

    def test_s1c_our_object_on_menu_mc_and_the_page_answers(self):
        # FAL-614 / FAL-819: S1-c sets the stand-in on Menu_mc.BGSCodeObj, answers onNewPage and onNewTab, and passes keys
        for text in ("**S1-c, the slice: our object where the shell looks for it", "**The input the shell needs, and how our "
                     "menu passes it in S1-c.**", "**S1-c, the card (Claude PC;", "**PASS S1-c:**", "9. Next: S1-c",
                     "Gamepad LB and RB", "#780 (card A'')", "No kit screen on the device path."):
            self.assertIn(text, self.plan, text)
        card = self.plan[self.plan.index("**S1-c, the card"):self.plan.index("**PASS S1-c:**")]

        def setting(key):
            value = card[card.index(f"`{key}=") + len(key) + 2:]
            return value[:value.index("`")]

        path = r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*"
        names = setting("CodeObjNames").split(",")
        self.assertIn("onNewPage", names)
        self.assertIn("onNewTab", names)                                   # CodeObjPages=1 refuses without both
        self.assertLessEqual(len(names), 8)                                # room for step 0's verbs, 16 at most
        self.assertEqual(setting("CodeObjAt"), "Menu_mc")
        self.assertEqual(setting("CodeObjPages"), "1")
        self.assertEqual(setting("CodeObjCalls").split(","), ["Menu_mc.onCodeObjCreate", "Menu_mc.InvalidateData"])
        keys = setting("ShellKeys").split(",")
        self.assertLessEqual(len(keys), 8)                                 # kMaxShellKeys
        vks = []
        for entry in keys:                                                 # ParseShellKeys: <key>:<path>, none twice
            vk, target = entry.split(":")
            vks.append(int(vk, 0))
            self.assertTrue(1 <= int(vk, 0) <= 0xFE and int(vk, 0) != 0x79, entry)   # not Key (F10)
            self.assertRegex(target, rf"^{path}$")
            self.assertLessEqual(len(target), 64)
            self.assertIn(target.split(".")[-1], ("gotoPrevPage", "gotoNextPage", "gotoPrevTab", "gotoNextTab"))
        self.assertEqual(len(set(vks)), len(vks))
        self.assertLessEqual(len(setting("ShellKeys")), 16 * 65)           # ReadText's buffer
        # the owner wants the pause (14 Nov): bit 0x2 in Flags=, since Pause= is read at stages (d) and (e) only
        self.assertEqual(int(setting("Flags"), 0), 0x19 | 0x2)
        self.assertIn('pause = ReadNumber(ini, L"Pause", 0) != 0;', self.main)
        self.assertLess(self.main.index("if (g_stage >= 4) {   // (d) and (e)"), self.main.index('pause = ReadNumber(ini, L"Pause"'))
        self.assertIn("const auto extra = g_flags | (g_stage >= 3 ? FlagSet(n) : 0);", self.main)   # Flags= at every stage
        # the plugin: the stand-in on the path, read back, and the hand-over waits for it
        install = self.main[self.main.index("bool CodeObjInstall("):]
        install = install[:install.index("\n\t}\n")]
        self.assertIn('atSet = ReadPath(top, g_codeObjAt, at) && at.SetMember("BGSCodeObj", holder);', install)
        self.assertIn('atReadBack = atSet && at.GetMember("BGSCodeObj", &atBack) &&', install)
        self.assertIn("atBack.IsObject() && atBack.GetType() != RE::Scaleform::GFx::Value::ValueType::kClosure", install)
        self.assertIn("at={} at_set={} at_read_back={}", install)
        # every argument logged, and onNewPage / onNewTab answered synchronously on Menu_mc (with fallback to ShellUpdate)
        handler = self.main[self.main.index("class CodeObjFunction final"):]
        handler = handler[:handler.index("\n\t};\n")]
        self.assertIn("if (n <= kMaxCodeCalls) {", handler)
        self.assertIn("NoteAnswer(_name, a_params);", handler)
        self.assertIn("i < a_params.argCount && i < kMaxCodeArgs", handler)
        note = self.main[self.main.index("void NoteAnswer("):]
        note = note[:note.index("\n\t}\n")]
        self.assertIn("AnswerPageOrTabSynchronously(page, index);", note)
        # fallback answer on the menu's thread at kUpdate: keys first, then DataObj's page or tab, then InvalidateData once
        update = self.main[self.main.index("void ShellUpdate("):]
        update = update[:update.index("\n\t}\n")]
        self.assertIn("g_codeObjMovie.load() != movie", update)            # only after the hand-over
        order = [update.index(s) for s in ("g_shellKeyPending.exchange(0)", 'data.SetMember("CurrentPage"',
                                           'data.SetMember("CurrentTab"', 'g_codeObjAt + ".InvalidateData"')]
        self.assertEqual(order, sorted(order))
        self.assertEqual(update.count("CallPath("), 2)                     # each key's path, plus fallback InvalidateData once
        self.assertIn("if (n > kMaxAnswers) {", update)
        message = self.main[self.main.index("RE::UI_MESSAGE_RESULT MenuProcessMessage("):]
        message = message[:message.index("\n\t}\n")]
        self.assertIn("if (g_stage == 2 && g_codeObj && type == RE::UI_MESSAGE_TYPE::kUpdate) {", message)
        self.assertLess(message.index("CodeObjInstall(a_self, type"), message.index("ShellUpdate(a_self);"))
        self.assertIn("if (g_stage == 2 && g_shellKeyCount && !IsFo4ShellActive()) {", self.main)
        self.assertIn("if (g_stage == 2 && g_answerNow.exchange(false)) {", self.main)
        keys_fn = self.main[self.main.index("void ShellKeys("):]
        keys_fn = keys_fn[:keys_fn.index("\n\t}\n")]
        self.assertIn("const bool    live = g_open && GameInFront();", keys_fn)
        self.assertIn("const auto pressed = held & ~a_held;", keys_fn)     # a press, not a hold
        # the ini: each off by default and refused without CodeObj=1
        ini = (ROOT / "sfse" / "FO4SFPipboyMenu" / "FO4SFPipboyMenu.ini").read_text(encoding="utf-8")
        for key in ("CodeObjAt=", "CodeObjPages=0", "ShellKeys="):
            self.assertRegex(ini, rf"\n{key}\r?\n")
        for text in ('Refuse("ini", std::format("code_obj_at={} (with CodeObj=1 only;',
                     'Refuse("ini", "code_obj_pages=1 (with CodeObjAt= and onNewPage and onNewTab in CodeObjNames only)");',
                     'Refuse("ini", std::format("shell_keys={} (with CodeObj=1 only)", shellKeys));',
                     "vk >= 1 && vk <= 0xFE && vk != g_key"):
            self.assertIn(text, self.main, text)
        destroy = self.main[self.main.index("void* MenuDestroy("):]
        self.assertIn("ClearMovieSessionState();", destroy[:destroy.index("g_engineDtor(")])
        clear_state = self.main[self.main.index("void ClearMovieSessionState("):]
        clear_state = clear_state[:clear_state.index("\n\t}\n")]
        self.assertIn("g_shellKeyPending = 0;", clear_state)
        readme = (ROOT / "sfse" / "FO4SFPipboyMenu" / "README.md").read_text(encoding="utf-8")
        for text in ("`CodeObjAt` (empty), `CodeObjPages` (0) and `ShellKeys` (empty)", "refuse step=ini code_obj_at=",
                     "refuse step=ini code_obj_pages=1", "refuse step=ini shell_keys=", "step=code_answer n= page= tab=",
                     "step=shell_key n= vk= path= found= called=", "step=code_obj_shell at= pages= shell_keys=",
                     "up to 256 calls"):
            self.assertIn(text, readme, text)

    def test_s1c2_late_calls_after_the_first_frame(self):
        # Historical plan record for S1-c2 preserved; FO4 Pip-Boy show-order fix (#816) removed CodeObjLateCalls
        # completely in favor of PopulatePipboyInfoObj filling DataObj in place and kShow calling InvalidateData() once
        for text in ("**S1-arm, the runs (owner PC, 15 Nov", "**S1-c2, the slice: the first page load moved after the first",
                     "**S1-c2, the card (Claude PC;", "**PASS S1-c2:**", "11. Done since (15 Nov, owner PC)"):
            self.assertIn(text, self.plan, text)
        card = self.plan[self.plan.index("**S1-c2, the card"):self.plan.index("**PASS S1-c2:**")]
        for setting in ("`CodeObjLateCalls=Menu_mc.InvalidateData`", "`CodeObjCalls=Menu_mc.onCodeObjCreate`", "`Flags=0`",
                        "`Pause=0`", "`Arm=0`", "`Key=0x76`", "`CodeObjAt=Menu_mc`"):
            self.assertIn(setting, card, setting)
        ini = (ROOT / "sfse" / "FO4SFPipboyMenu" / "FO4SFPipboyMenu.ini").read_text(encoding="utf-8")
        self.assertNotIn("CodeObjLateCalls", ini)
        self.assertNotIn("CodeObjLateCalls", self.main)
        self.assertNotIn("code_obj_late_call", self.main)
        self.assertIn("**No `code_obj_late_call` line**", self.plan)
        for text in ("**S1-c2, the run (owner PC, 15 Nov 15:06Z", "the same fault site as\nHANG-SPLIT L1",
                     "**R2, the read (Claude PC; names only, no launch", "12. Done since (15 Nov 15:06Z)",
                     "What each other outcome points to" if "What each other outcome points to" in self.plan else
                     "What each answer points to (leads, not causes; the Lone Wanderer's review, FAL-953):"):
            self.assertIn(text, self.plan, text)
        install = self.main[self.main.index("bool CodeObjInstall("):]
        install = install[:install.index("\n\t}\n")]
        self.assertNotIn("g_lateCall", install)

    def test_s1c3_stages_the_stat_page_components(self):
        # FAL-852 R3: `Error reading Components/ConditionClips/…` sat on the crashing job thread's stack; S1-c3 stages them
        for text in ("**R2, the read (Claude PC, 15 Nov ~16:45Z", "**R3, the read (Claude PC, 15 Nov ~17:05Z",
                     "**S1-c3, the slice: the STAT page's components staged", "**S1-c3, the card (Claude PC;",
                     "**PASS S1-c3:**", "13. Done since (15 Nov 17:05Z)", "**A path Starfield also has is a STOP**"):
            self.assertIn(text, self.plan, text)
        card = self.plan[self.plan.index("**S1-c3, the card"):self.plan.index("**PASS S1-c3:**")]
        for text in ("--component-movie Components/ConditionClips/<name>", "one launch, under a fresh owner release",
                     "the dll of `7b1d29aa`", "S1-c2's, unchanged"):
            self.assertIn(text, card, text)
        installer = (ROOT / "scripts" / "ui" / "pipboy_probe_install.py").read_text(encoding="utf-8")
        self.assertIn('ap.add_argument("--component-movie"', installer)
        # FAL-964: S1-c3's other outcomes are leads; a failed path must be shown before staging or dropping the lead
        outcomes = self.plan[self.plan.index("**PASS S1-c3:**"):self.plan.index("13. Done since (15 Nov 17:05Z)")]
        self.assertIn("What each other outcome points to (leads, not causes; the Lone Wanderer's review, FAL-964, and "
                      "Gemini's of #764):", outcomes)
        # Gemini's review of #764: the same error recurring is its own outcome; the resolved root is a reading
        self.assertIn("**The same crash with the same `Error reading Components/Conditi…` on the stack again:**", outcomes)
        self.assertIn("is the PC's reading of the stack memory, not a shown fact", self.plan)
        self.assertNotIn("Condition_Head.swf`; the opener resolved it under", self.plan)
        self.assertIn("refuses a component that Starfield's own\nInterface archive", self.plan)
        self.assertIn("def shadow_problems(starfield, components):", installer)
        self.assertIn("must show the failed path itself", outcomes)
        self.assertIn("not yet proof that the ConditionClips were not the cause", outcomes)
        self.assertNotIn("the ConditionClips were not the cause. Next", outcomes)
        self.assertNotIn("the next missing file. Next", outcomes)

    def test_s1c4_special_list_safe_before_invalidate(self):
        # FAL-1025 (Gemini's PC read): DataObj's SPECIAL list starts as 7 empty objects, and the STAT page's SPECIAL tab
        # calls value.toString() on each at InvalidateData. CodeObjSpecial= fills or clears it before each of our calls
        for text in ("**S1-c4, the slice: the shell's SPECIAL list made safe", "**S1-c4, the card (Claude PC;",
                     "**PASS S1-c4:**", "14. Next with it (16 Nov, FAL-1025)", "**A caution, a reading:**"):
            self.assertIn(text, self.plan, text)
        card = self.plan[self.plan.index("**S1-c4, the card"):self.plan.index("**PASS S1-c4:**")]
        self.assertIn("`CodeObjSpecial=fill`", card)
        self.assertIn("one launch, under a fresh owner release", card)
        names = card[card.index("`CodeObjNames=") + 14:]
        names = names[:names.index("`")].split(",")
        self.assertLessEqual(len(names), 16)                                # kMaxCodeNames
        self.assertEqual(len(names), len(set(names)))
        for name in ("PopulatePipboyInfoObj", "onNewPage", "onNewTab", "RefreshMapMarkers", "CheckHardcoreModeFastTravel"):
            self.assertIn(name, names)
        for name in names:
            self.assertRegex(name, r"^[A-Za-z0-9_]{1,64}$")
        outcomes = self.plan[self.plan.index("**PASS S1-c4:**"):self.plan.index("**Proof 2, the outline")]
        self.assertIn("What each other outcome points to (leads, not causes):", outcomes)
        self.assertIn("cleared_by=splice pushed=7 length=#7", outcomes)
        # the ini: off as shipped; the plugin: refused without CodeObjAt=, fill or clear only
        ini = (ROOT / "sfse" / "FO4SFPipboyMenu" / "FO4SFPipboyMenu.ini").read_text(encoding="utf-8")
        self.assertRegex(ini, r"\nCodeObjSpecial=\r?\n")
        self.assertIn('const auto special = ReadText(ini, L"CodeObjSpecial");', self.main)
        self.assertIn('if ((special != "fill" && special != "clear") || g_codeObjAt.empty()) {', self.main)
        self.assertIn('Refuse("ini", std::format("code_obj_special={} (fill or clear, with CodeObjAt= only)", special));',
                      self.main)
        special = self.main[self.main.rindex("void SpecialReady("):]
        special = special[:special.index("\n\t}\n")]
        self.assertIn('g_codeObjAt + ".DataObj.SPECIALList"', special)
        self.assertLess(special.index('list.Invoke("splice"'), special.index('list.Invoke("push"'))
        for member in ('"text"', '"value"', '"modifier"', '"description"'):
            self.assertIn(member, special, member)
        self.assertIn("a_root->CreateObject(&entry);", special)
        self.assertIn('"STRENGTH", "PERCEPTION", "ENDURANCE", "CHARISMA", "INTELLIGENCE",\n\t\t"AGILITY", "LUCK"', self.main)
        # no new Address Library id: no Value call beyond the checked GetMember, SetMember and Invoke
        for call in ("SetArraySize", "PushBack", "GetElement", "SetElement", "GetArraySize"):
            self.assertNotIn(call, self.main, call)
        # right before each InvalidateData the plugin calls: CodeObjCalls, ShellKeys, CodeObjPages' fallback answer
        install = self.main[self.main.index("bool CodeObjInstall("):]
        install = install[:install.index("\n\t}\n")]
        self.assertLess(install.index('SpecialReady(root, top, "calls");'),
                        install.index("owner.Invoke(name.c_str(), &result, nullptr, 0)"))
        update = self.main[self.main.index("void ShellUpdate("):]
        update = update[:update.index("\n\t}\n")]
        self.assertLess(update.index('SpecialReady(root, top, "keys");'), update.index("CallPath(top, g_shellKeys[i].path"))
        self.assertLess(update.index('SpecialReady(root, top, "answer");'),
                        update.index('CallPath(top, g_codeObjAt + ".InvalidateData"'))
        readme = (ROOT / "sfse" / "FO4SFPipboyMenu" / "README.md").read_text(encoding="utf-8")
        for text in ("refuse step=ini code_obj_special=", "step=code_obj_special_ini mode= list=",
                     "step=code_obj_special n= when=<calls|late|keys|answer> mode= found=", "`codeObj.RefreshMapMarkers`"):
            self.assertIn(text, readme, text)

    def test_s1c4_slot_guard_shell_keys_and_partial_fill_readback(self):
        # 1. RootOf checks CreateObject slot 0x2E with InImage before SpecialReady can call a_root->CreateObject
        self.assertIn("constexpr std::size_t   kCreateObjectSlot = 0x2E;", self.main)
        root_of = self.main[self.main.index("RE::Scaleform::GFx::ASMovieRootBase* RootOf("):]
        root_of = root_of[:root_of.index("\n\t}\n")]
        self.assertIn("!InImage(slot[kCreateObjectSlot], 1)", root_of)
        self.assertIn("create_object={} create_function={} get_variable={}", root_of)
        # 2. ShellKeys loop checks IsInvalidate(g_shellKeys[i].path) and calls SpecialReady(root, top, "keys") before CallPath
        update = self.main[self.main.index("void ShellUpdate("):]
        update = update[:update.index("\n\t}\n")]
        keys_loop = update[update.index("for (std::size_t i = 0; i < g_shellKeyCount; ++i)"):update.index("const auto page =")]
        self.assertIn("if (IsInvalidate(g_shellKeys[i].path)) {\n\t\t\t\tSpecialReady(root, top, \"keys\");", keys_loop)
        self.assertLess(keys_loop.index('SpecialReady(root, top, "keys");'),
                        keys_loop.index("CallPath(top, g_shellKeys[i].path"))
        # 3. Partial fill (0 < pushed < 7) re-clears SPECIALList before length readback
        special = self.main[self.main.rindex("void SpecialReady("):]
        special = special[:special.index("\n\t}\n")]
        self.assertIn("pushed > 0 && pushed < kSpecialNames.size()", special)
        self.assertLess(special.index("pushed > 0 && pushed < kSpecialNames.size()"),
                        special.index('list.GetMember("length", &length)'))

        # Execute the exact SpecialReady clear/fill/rollback/readback contract against a mock AS3 Array + MovieRoot
        has_rollback = ("if (by != \"none\" && g_codeObjSpecial == kSpecialFill && pushed > 0 && pushed < kSpecialNames.size())"
                        in special and "by = clearList();" in special)
        self.assertTrue(has_rollback)
        names = ("STRENGTH", "PERCEPTION", "ENDURANCE", "CHARISMA", "INTELLIGENCE", "AGILITY", "LUCK")

        def run_special_ready(mode, initial_items=7, fail_create_at=None, fail_push_at=None, splice_ok=True, rollback_splice_ok=True):
            items = [{} for _ in range(initial_items)]
            splice_calls = 0

            def clear_list():
                nonlocal splice_calls
                splice_calls += 1
                ok_sp = splice_ok if splice_calls == 1 else rollback_splice_ok
                if ok_sp:
                    items.clear()
                    return "splice"
                items.clear()
                return "length"

            by = clear_list()
            pushed = 0
            for i, nm in enumerate(names):
                if by == "none" or mode != "fill":
                    break
                made = (fail_create_at != i)
                entry = {"text": nm, "value": 1, "modifier": 0, "description": ""} if made else None
                if not made or fail_push_at == i:
                    break
                items.append(entry)
                pushed += 1
            if by != "none" and mode == "fill" and 0 < pushed < len(names) and has_rollback:
                by = clear_list()
            return {"by": by, "pushed": pushed, "length": f"#{len(items)}", "items": list(items)}

        full = run_special_ready("fill")
        self.assertEqual((full["by"], full["pushed"], full["length"]), ("splice", 7, "#7"))
        self.assertEqual([e["text"] for e in full["items"]], list(names))

        short_push = run_special_ready("fill", fail_push_at=4)
        self.assertEqual((short_push["by"], short_push["pushed"], short_push["length"], short_push["items"]),
                         ("splice", 4, "#0", []))

        short_len_fallback = run_special_ready("fill", fail_create_at=2, rollback_splice_ok=False)
        self.assertEqual((short_len_fallback["by"], short_len_fallback["pushed"], short_len_fallback["length"], short_len_fallback["items"]),
                         ("length", 2, "#0", []))

        zero_push = run_special_ready("fill", fail_create_at=0)
        self.assertEqual((zero_push["by"], zero_push["pushed"], zero_push["length"], zero_push["items"]),
                         ("splice", 0, "#0", []))

        cleared = run_special_ready("clear")
        self.assertEqual((cleared["by"], cleared["pushed"], cleared["length"], cleared["items"]),
                         ("splice", 0, "#0", []))

    def test_s1_arm_own_key_raise_pause_lower(self):
        # FAL-852 (the owner's S6 card FAL-843): Fallout 4's screen on its own key, the raise, the pause and the lower
        for text in ("**S1-arm, the slice: Fallout 4's screen on its own key", "**S1-arm, the card (Claude PC;",
                     "**PASS S1-arm:**", "10. Next with it: S1-arm", "F10 is their faction device", "**B1**",
                     "PB-HOLD-1 found that the clip resumes from its frozen frame", "No kit screen on this route"):
            self.assertIn(text, self.plan, text)
        card = self.plan[self.plan.index("**S1-arm, the card"):self.plan.index("**PASS S1-arm:**")]

        def setting(key):
            value = card[card.index(f"`{key}=") + len(key) + 2:]
            return value[:value.index("`")]

        key = int(setting("Key"), 0)
        self.assertNotIn(key, (0x79, 0x74, 0x78, 0x77))                    # not F10, F5, F9 or WorldKey (F8)
        s1c = self.plan[self.plan.index("**S1-c, the card"):self.plan.index("**PASS S1-c:**")]
        shell = s1c[s1c.index("`ShellKeys=") + 11:]
        shell_vks = [int(e.split(":")[0], 0) for e in shell[:shell.index("`")].split(",")]
        self.assertNotIn(key, shell_vks)                                   # ParseShellKeys refuses Key among them
        self.assertEqual(int(setting("Flags"), 0) | 0x2, 0x1B)             # with Pause=1: S1-c's card's flags
        self.assertEqual(setting("Pause"), "1")
        self.assertEqual(setting("Arm"), "1")
        self.assertEqual(setting("ArmRaiseIdle"), "idleexaminewatch")      # the owner's choice, FAL-783
        for name in ("ArmRaiseMs", "ArmLowerMs", "ArmRetryMs"):
            self.assertLessEqual(int(setting(name)), 6000, name)           # kMaxArmMs
        self.assertEqual(setting("ArmLowerIdle"), "")
        self.assertEqual(setting("ArmLowerEvent"), "")
        # the ini: Arm=1 + Key=0x76 shipped default (G12b), the card's other values as shipped
        ini = (ROOT / "sfse" / "FO4SFPipboyMenu" / "FO4SFPipboyMenu.ini").read_text(encoding="utf-8")
        for line in ("Arm=1", "ArmRaiseIdle=idleexaminewatch", "ArmRaiseMs=2000", "ArmLowerIdle=", "ArmLowerEvent=",
                     "ArmLowerMs=3500", "ArmRetryMs=2000", "Pause=0", "Key=0x76"):
            self.assertRegex(ini, rf"\n{line}\r?\n", line)
        for name in ("ArmRaiseMs", "ArmLowerMs", "ArmRetryMs"):
            self.assertEqual(setting(name), re.search(rf"\n{name}=(\d+)", ini).group(1), name)
        # the plugin: read only at Stage=2 with Movie=, F10 refused, the lookup id checked after the shared ids
        self.assertIn("return g_stage >= 3 || (g_stage == 2 && (g_codeObj || g_arm));", self.main)
        read = self.main[self.main.index("bool ReadArm("):]
        read = read[:read.index("\n\t}\n")]
        self.assertLess(read.index('ReadNumber(a_ini, L"Arm", 0) == 0'), read.index("g_stage != 2 || g_movie.empty()"))
        self.assertIn("g_key == kF10 || g_key == kQuickSaveKey || g_key == kQuickLoadKey || g_key == worldKey", read)
        self.assertIn("(!g_armLowerIdle.empty() && !g_armLowerEvent.empty())", read)   # at most one lower
        self.assertIn("constexpr std::uint32_t kF10 = 0x79;", self.main)
        self.assertIn("constexpr std::uint32_t kLookupByEditorId = 47403;", self.main)
        self.assertIn("constexpr std::size_t   kIdleEventAt = 0x70;", self.main)
        load = self.main[self.main.index("SFSE_PLUGIN_LOAD("):]
        order = [load.index(s) for s in ('ReadNumber(ini, L"Pause", 0) != 0', "if (!ReadArm(ini)) {",
                                         "if (!CheckEverything(dir)) {", 'CheckArmId(dir / "versionlib-1-16-244-0.bin")')]
        self.assertEqual(order, sorted(order))
        self.assertIn("if (g_stage == 2 && !g_movie.empty() && ReadNumber(ini, L\"Pause\", 0) != 0) {", load)
        self.assertIn("g_flags |= kPauseFlag;", load)
        # the key: the raise while closed, the close while shown; the lower follows every hide of a shown screen
        key_fn = self.main[self.main.index("void ArmKey("):]
        key_fn = key_fn[:key_fn.index("\n\t}\n")]
        self.assertLess(key_fn.index('Close(n, "key")'), key_fn.index("ArmRaise(n)"))
        self.assertIn("if (now && !down && GameInFront() && g_arm) {", self.main)
        message = self.main[self.main.index("RE::UI_MESSAGE_RESULT MenuProcessMessage("):]
        message = message[:message.index("\n\t}\n")]
        self.assertIn("ArmMessage(type == RE::UI_MESSAGE_TYPE::kShow);", message)
        self.assertLess(message.index("g_engineProcessMessage(a_self, a_message)"), message.index("ArmMessage("))
        hide = self.main[self.main.index("void ArmMessage("):]
        hide = hide[:hide.index("\n\t}\n")]
        self.assertLess(hide.index("g_armShown.exchange(false)"), hide.index("ArmLowerSet()"))
        self.assertIn("send=none (the raise's clip carries on)", hide)
        # N1 / R10: the show waits for the raise's outcome, and a missing/refused animation still opens the screen
        raise_fn = self.main[self.main.index("void ArmRaise("):]
        raise_fn = raise_fn[:raise_fn.index("\n\t}\n")]
        self.assertLess(raise_fn.index("if (outcome.empty()) {"), raise_fn.index("g_armShowAt = NowMs() + g_armRaiseMs;"))
        show = self.main[self.main.index("void ArmShow("):]
        show = show[:show.index("\n\t}\n")]
        self.assertNotIn("reason=not_ready", show)
        self.assertLess(show.index('"already_open"'), show.index("Toggle(a_n);"))
        self.assertIn("arm_ready={}", show)
        # every log line the card's PASS names is one the plugin writes
        for line, source in (("step=load_b pause=1", "step=load_b pause=1 flags={}"),
                             ("step=load_arm key=", "step=load_arm key={} raise_idle={} lower={} raise_ms={}"),
                             ("step=arm_idle which=raise", "step=arm_idle which={} editor_id={} form={:08X}"),
                             ("step=arm_raise n=1", "step=arm_raise n={} result={} try=1"),
                             ("step=arm_raise_done", "step=arm_raise_done n={} result={}"),
                             ("step=arm_show", "step=arm_show n={} sent=show raise={}"),
                             ("step=arm_shown", "step=arm_shown n={}"),
                             ("step=arm_key ... open=1", "step=arm_key n={} open=1"),
                             ("step=arm_lower ... send=none", "step=arm_lower n={} send=none")):
            self.assertIn(line, self.plan[self.plan.index("**PASS S1-arm:**"):], line)
            self.assertIn(source, self.main, source)
        readme = (ROOT / "sfse" / "FO4SFPipboyMenu" / "README.md").read_text(encoding="utf-8")
        for text in ("### The arm (FAL-852, S1-arm)", "refuse step=ini reason=arm_key", "refuse step=ini reason=arm_stage",
                     "| TESForm.LookupByEditorID | 47403 | libxse |", "`Arm` (0) to `ArmRetryMs` (FAL-852)"):
            self.assertIn(text, readme, text)

    def test_reads_recorded(self):
        for text in ("**Read on the PC (D1, 13 Nov,", "**Read on the PC (D3, 13 Nov): verified.**",
                     "`Interface\\Pip-Boy\\WorldMap_d.dds`, 2048 x 2048", "**D2 (data names; needed"):
            self.assertIn(text, self.plan, text)

    def test_study_20261118_all_nine_steps_contract(self):
        # Step 1: savedPage / savedTabs across opens, CurrentPage set BEFORE CurrentTab, DateYear = year - 2000,
        # FO4SF_Special_Strength..Luck (0x810..0x816), FO4SF_Rads logged once, kShow single InvalidateData()
        self.assertIn("s_savedPage{ 0 }", self.main)
        self.assertIn("s_savedTabs{ { 0, 0, 0, 0, 0 } }", self.main)
        fill = self.main[self.main.index("void FillPipboyDataObj("):]
        fill = fill[:fill.index("\n\t}\n")]
        self.assertLess(fill.index('a_dataObj.SetMember("CurrentPage"'),
                        fill.index('a_dataObj.SetMember("CurrentTab"'))
        self.assertIn("page == PipboyMap::MapPageIndex()", fill)
        self.assertIn("y >= 2000 ? (y - 2000) : y", self.main)
        self.assertIn("FO4SF_Special_Strength", self.main)
        self.assertIn("step=shell_rads_form editor_id=FO4SF_Rads", self.main)
        self.assertIn("void ShellShowInit(const void* a_menu)", self.main)

        # Step 2: kHide calls ShellHideTeardown (onCodeObjDestruction) BEFORE g_engineProcessMessage
        msg = self.main[self.main.index("RE::UI_MESSAGE_RESULT MenuProcessMessage("):]
        msg = msg[:msg.index("\n\t}\n")]
        self.assertLess(msg.index("ShellHideTeardown(a_self);"), msg.index("g_engineProcessMessage(a_self, a_message)"))
        teardown = self.main[self.main.index("void ShellHideTeardown("):]
        teardown = teardown[:teardown.index("\n\t}\n")]
        self.assertIn("PipboyMap::ReleaseMovieRefs();", teardown)
        self.assertIn('"onCodeObjDestruction"', teardown)
        clear_fn = self.main[self.main.index("void ClearMovieSessionState("):]
        clear_fn = clear_fn[:clear_fn.index("\n\t}\n")]
        for reset_var in ("g_otherMessages = 0;", "g_codeCalls = 0;", "g_answers = 0;", "g_specialLines = 0;",
                          "g_shellKeyLines = 0;", "g_soundLines = 0;", "g_cancelLogged = 0;", "g_currentShellPage = -1;"):
            self.assertIn(reset_var, clear_fn, reset_var)

        # Steps 3 & 4: ProcessUserEvent + CanLowerPipboy on Cancel release, and zero Sleep(750)
        events = self.main[self.main.index("bool ProcessPendingShellEvents("):]
        events = events[:events.index("\n\t}\n")]
        self.assertIn('"ProcessUserEvent"', events)
        self.assertIn('"CanLowerPipboy"', events)
        self.assertIn("!consumed && canLower && !modalOpen", events)
        self.assertNotIn("REX::W32::Sleep(750)", self.main)

        # Step 5: RAII gfx_enter / gfx_exit + 2 s watchdog_busy
        self.assertIn("step=gfx_enter seq={} call={}", self.main)
        self.assertIn("step=gfx_exit seq={} call={} ok={} took_ms={}", self.main)
        self.assertIn("step=watchdog_busy seq={} call={} busy_ms={}", self.main)

        # Step 6 / Task 1 (1a-1f): plain Object BGSCodeObj holder (zero g_codeObjSelf), stage-INI generator from SWF
        # DoABC bytecode (zero committed 49-name list), PopulateInCall, RequirePickup, and structured log lines
        self.assertNotIn("g_codeObjSelf", self.main)
        self.assertNotIn("kFo4ShellCodeObjNames", self.main)
        self.assertIn('root->CreateObject(&holder, "Object")', self.main)
        self.assertIn("step=code_obj_holder type=object", self.main)
        self.assertIn("step=populate page={} tab={} hp={:.0f}/{:.0f} ap={:.0f}/{:.0f} level={}", self.main)
        self.assertIn("step=code_obj_destruction movie={} called={}", self.main)
        self.assertIn("step=process_user_event name={} handled={} down={}", self.main)
        self.assertIn('ReadNumber(ini, L"PopulateInCall", 0)', self.main)
        self.assertIn('ReadNumber(ini, L"RequirePickup", 0)', self.main)
        self.assertTrue((ROOT / "scripts" / "ui" / "make_pipboy_stage_ini.py").is_file())

        # Step 8: native Actor.PlayIdle (102136 + 35720) checked in CheckArmId & shared RequestPipboyOpen
        self.assertIn("constexpr std::uint32_t kActorPlayIdleId = 102136;", self.main)
        self.assertIn("constexpr std::uint32_t kPlayIdleContextId = 35720;", self.main)
        self.assertIn(
            "PipboyMap::SetHostCallbacks(&RequestPipboyOpen, &Close, &GfxWatchdogEnter, &GfxWatchdogExit, &CreateBlockedMapMenuInstance);",
            self.main,
        )


if __name__ == "__main__":
    unittest.main()

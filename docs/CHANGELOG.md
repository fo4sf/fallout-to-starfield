# Changelog

The dated log that ran on the front page ("What is new") until 10 Dec 2026, newest first. It was moved here
unchanged except that its links now point from this folder. Dates are UTC. Every entry carries one of three labels:
**seen in game** (on the owner's test PC), **offline tests only** or **not started**.

For the current state see the [README](../README.md#where-it-stands); the dated evidence log is
[JOURNAL.md](JOURNAL.md). The full front page of 10 Dec 2026 stays in the Git history of `README.md`.

## October to December 2026

- **10 Dec 2026: rules for Warfare's lore (the owner).** Lore questions are answered by research (the games first,
  then the developers, then the community), not by the owner one at a time. The Brotherhood of Steel's chapters stay
  separate factions, and the start year the player picks decides which exist and in what form. The TV show's timeline
  is avoided. An option keeps Warfare closer to canon; anything non-canon stays where canon is silent or unclear.
  Decisions only: **not started**.
- **6 to 9 Dec 2026: the Pip-Boy's glass, and Fallout 4's screen effect.** Making the glass glow with Starfield's own
  materials failed in four builds (black, washed-out or see-through glass). Our text-to-background contrast is about 2.2
  against about 4.6 measured in Fallout 4. Our own rewrite of Fallout 4's screen effect (scanlines, glow, roll, flicker)
  runs right after Starfield draws the page, about 23 microseconds a frame, no frame-rate change, no crash (**seen in
  game, 9 Dec**); putting the page on a second glowing glass shape failed. Next: that effect on today's glass (**offline
  tests only**, 60 of 60) and a dark glass texture of our own, shared with terminals. RADIO has no stations yet.
  Local test builds, not yet in this repository.
- **5 and 6 Dec 2026: the Pip-Boy on the wrist, at Fallout 4's size.** With every Fallout 4 menu switch on, the shell,
  five pages, the boot movie, the inventory, quests and 311 map markers ran with no crash. The live menu now shows on the
  worn Pip-Boy's glass; drawing the arms with their own narrower view, as Fallout 4 does, makes them about 4.3 times
  larger while the world keeps its scale; the arm idles and Fallout 4's page-change clips play (11 of 11); third person
  and close and reopen work. **Seen in game, 5 and 6 Dec**, installed in the owner's game on 6 Dec. With the world paused
  the arm still drops. Local test build, not yet in this repository.
- **3 and 5 Dec 2026: port first, and a new order of work (the owner).** A system is now moved over from Fallout 4 as it
  is and then wired to what Starfield has, one system per test. The order: the Pip-Boy, the Vault 111 exit, power armor
  leading into the Concord mission, weapons, mission testing, then the core. A first power armor port test is built
  (**offline tests only**) and waits its turn. Gemini runs studies whose reports stay private; Grok checks code offline
  and posts on [#32](https://github.com/fo4sf/fo4-to-starfield/issues/32).
- **29 Nov to 3 Dec 2026: the Vault 111 lift lands every time.** The exit lock after a reload was traced to the marker
  the lift sends the player to; a marker that nothing else holds lands 3 of 3
  ([#875](https://github.com/fo4sf/fo4-to-starfield/pull/875), draft). A later build brings the surface cog
  back for every arrival (13 of 13), the player ends at the top (9 of 9) and the next ride down is accepted (7 of 7), also
  after death and main-menu loads, with no god mode. **Seen in game, 2 Dec.** Flaws: the cog is seen arriving for about a
  second and the arrival is off centre. Next: a floor at the top, as in Fallout 4; a moved invisible box of Starfield's
  holds the player (**seen in game, 3 Dec**). Local test build, not yet in this repository.
- **25 to 28 Nov 2026: candidate builds walk the opening again and again.** The game now starts inside the closed cryo
  pod, the door opens and the player walks out; a lit status page shows on the wrist glass; the ride down carries the
  rider; raiders fight; Codsworth's talk starts the mission (**seen in game, 25 to 27 Nov**). A hang on the ride up came
  and went (fixed 28 Nov, none in about 10 rides), but after a save load the move to the surface could miss. On 28 Nov
  builds paused for a full review; the owner ended the pause on 3 Dec. Drafts
  [#852](https://github.com/fo4sf/fo4-to-starfield/pull/852) and [#853](https://github.com/fo4sf/fo4-to-starfield/pull/853).
- **23 Nov 2026: Fallout 4 animations on robots, people and creatures.** Mr. Handy, built from Codsworth's parts on his own
  Fallout 4 skeleton, hovers and moves all three arms and eye stalks with his own clips; Codsworth on that body talks
  through Starfield's own conversation system. A Fallout 4 idle plays on a Starfield human, a radroach and a deathclaw
  move with their own look, and a gun's slide plays a clip of ours. **Seen in game, 23 Nov** (test plugins, removed
  after). Gun sounds do not play yet. Drafts [#854](https://github.com/fo4sf/fo4-to-starfield/pull/854) to
  [#856](https://github.com/fo4sf/fo4-to-starfield/pull/856). The same day the owner decided Fallout 76 will be converted.
- **22 and 23 Nov 2026: a new game runs to a completed first mission, and main is what ran.** New game, vault, lift,
  Codsworth, Concord, Preston, mission complete with its reward, the next mission starts, no crash (**seen in game,
  22 Nov**); a second build added the fight with god mode off and cold reloads. Merged as
  [#849](https://github.com/fo4sf/fo4-to-starfield/pull/849) and [#850](https://github.com/fo4sf/fo4-to-starfield/pull/850).
  The next goal is that first mission in full, as Fallout 4 plays it ([#851](https://github.com/fo4sf/fo4-to-starfield/pull/851),
  plan, draft). Character-system notes ([#843](https://github.com/fo4sf/fo4-to-starfield/pull/843),
  [#844](https://github.com/fo4sf/fo4-to-starfield/pull/844)) and launcher tools
  ([#842](https://github.com/fo4sf/fo4-to-starfield/pull/842), [#848](https://github.com/fo4sf/fo4-to-starfield/pull/848))
  merged too: **offline tests only**.
- **21 Nov 2026: the Fallout 4 start runs from a new game to the Commonwealth.** On a 13-plugin build (only what the
  Fallout 4 story path needs), a new game starts in Vault 111, the character box appears once, the Pip-Boy and the
  vault door console work, the exit lift rides up and the player lands on the hill above Sanctuary Hills with no crash,
  the mission starts, and the Pip-Boy map page opens with the Commonwealth map when the map key is pressed outdoors.
  **Seen in game, 21 Nov**, with three console shortcuts for the tester (picking up the Pip-Boy, activating the console,
  and standing on the lift platform: pressing E on them directly did not work). Not working yet: the screen does not fade
  in after the landing (lifted by console), and talking to Codsworth opens nothing, so the first mission cannot yet be
  started by play (both work since 22 Nov, see above). Main now holds the merged integration branch ([#838](https://github.com/fo4sf/fo4-to-starfield/pull/838)),
  whose code is otherwise **offline tests only**; the survival and other experimental systems are off by default.
- **18 to 20 Nov 2026: the first candidate build runs in the game.** Our plugins now share one store of values
  (`FO4SFCoreValues.esm`) and a checker that refuses a bundle whose plugins disagree about ids
  ([#831](https://github.com/fo4sf/fo4-to-starfield/pull/831), since closed; its content went on in later rounds). Four
  bundles were tried on the owner's test PC; the report below is of the third one (2c). That line reached main with the
  build of 22 Nov (see above).
  - **Pip-Boy: the crash is fixed.** Ten open and close cycles, no crash; Tab closes it; the map page shows the
    Commonwealth picture with 309 markers. **Seen in game, 19 Nov.** The boot sequence plays on the first open, but as
    flat strips over the world, and the wrist raise is accepted by the game and not visible. **Not working yet.**
  - **A new game, vault part.** The vault door console refuses until the Pip-Boy is picked up, the pickup works, the gear
    door opens from the console, the attribute box (S.P.E.C.I.A.L., seven attributes) draws, and the lift ride
    completes. A Survival start survives a save, quit and reload. **Seen in game, 19 Nov.**
  - **The start is being rebuilt (owner's direction, 19 Nov).** Nothing loads while the player chooses: a plain start
    room asks for mode, story or faction, survival and difficulty first, then the chosen start loads (a Warfare start
    lands in Sanctuary Hills, not in Vault 111). The room, the choice boxes and the Warfare landing **seen in game,
    19 Nov**; the Story path stops after its second character box and the Warfare start does not fade in. **Partly
    working.** A real set-up screen and an options list in the style of S.T.A.L.K.E.R. Anomaly and GAMMA are in study
    ([#833](https://github.com/fo4sf/fo4-to-starfield/pull/833), since closed).
  - **Two crashes found, one traced.** Arriving outdoors crashed the game every time the route-loot plugin was loaded
    (2 of 2) and never when it was held off (2 of 2). Pressing the map key outdoors crashed in Starfield's own star-map
    code when our plugin tried to block it; hiding the star map instead passes (**seen in game, 20 Nov**).
  - **Study and tools, offline tests only:** a Fallout-style gunplay and weapon-progression study with four proposals,
    nothing built ([#835](https://github.com/fo4sf/fo4-to-starfield/pull/835)); a load-door arrival check
    ([#836](https://github.com/fo4sf/fo4-to-starfield/pull/836)); a world-in-its-own-space census
    ([#832](https://github.com/fo4sf/fo4-to-starfield/pull/832)); DLC tools and an interior batch chain
    ([#834](https://github.com/fo4sf/fo4-to-starfield/pull/834)). Conversion of the other Fallout games' assets runs
    locally and is not distributed.
- **12 Nov 2026: Vault 111's exit scene, first steps: moving objects.** Fallout 4's vault exit plays on a few objects,
  among them the cog door and the control panel the player uses. We read the cog door in our converted Vault 111 and in
  Fallout 4's own files, and the control panel in our converted vault, changing nothing
  ([#742](https://github.com/fo4sf/fo4-to-starfield/pull/742) to [#745](https://github.com/fo4sf/fo4-to-starfield/pull/745)).
  Our converted cog door opens and closes, but the two signals Fallout 4's scene waits for (the klaxon stopping, the
  end of the door's sequence) exist only in the original. The animated objects of Starfield's that we read keep their
  clips as files beside a skeleton, the recipe our converter already writes for doors. Then a script of ours played
  animations on one of Starfield's own animated objects and heard the end of each clip
  ([#746](https://github.com/fo4sf/fo4-to-starfield/pull/746)). **Seen in game, 12 Nov.** A converted Fallout 4 control
  panel from the vault plays its clips in Starfield from a script of ours, and each ends at about the clip's own
  length; its lid's parts are seen moving on the first call, and its button pressing and returning. **Seen in game,
  12 Nov.** The glass itself and the motions in progress have not been seen yet, and the scene's four console stages in
  a row are not built ([#747](https://github.com/fo4sf/fo4-to-starfield/pull/747), merged 12 Nov). **Not working end to end
  yet.**
- **11 and 12 Nov: Fallout 4 pieces in Starfield's build menu.** At the Red Rocket workbench of our converted
  Commonwealth, Starfield's build menu lists 34 Fallout 4 pieces (walls, roofs, crates, barrels and more, with the models
  of our converted world) on its MISCELLANEOUS tab, each with a picture our tool draws. A wood crate and a metal barrel
  were built, each for 1 iron ([#737](https://github.com/fo4sf/fo4-to-starfield/pull/737),
  [#740](https://github.com/fo4sf/fo4-to-starfield/pull/740)). **Seen in game, 11 and 12 Nov.** The menu's tabs are
  fixed (a tab of our own does not appear), and grouping pieces as variants of one entry crashed the game at load, so
  that option stays off. Not yet tried: a wall on open ground, save and reload.
- **11 Nov: the Pip-Boy gets its pages.** Our menu has Fallout 4's five tabs (STAT, INV, DATA, MAP, RADIO). Filled so
  far: a STAT page with values read from the game and the game's clock and day, the player's inventory (names and
  counts), a world page, and a quest page that reads our mission's name, "When Freedom Calls", from the running game
  ([#736](https://github.com/fo4sf/fo4-to-starfield/pull/736), [#739](https://github.com/fo4sf/fo4-to-starfield/pull/739)).
  Keys and the mouse move between pages. Tab and Esc close it without opening the game's own menus, as do F10 and its
  CLOSE button ([#738](https://github.com/fo4sf/fo4-to-starfield/pull/738)). **Seen in game, 11 Nov.** The game does
  not pause while it is open. Not yet tried: a controller, a second quest, a stack of more than one item.
- **11 Nov: power armor, entered by a script of ours.** Starfield still has a call to enter power armor, but it refused
  our test chair ("not valid power armor furniture"), and in a second try, with more of the records it expects, the
  game crashed a second after the call ([#708](https://github.com/fo4sf/fo4-to-starfield/pull/708),
  [#720](https://github.com/fo4sf/fo4-to-starfield/pull/720)). So a script of ours does the entry: sit on a chair, and a
  stand-in suit (copies of a Starfield spacesuit, helmet and pack) goes on and is drawn, and our own "in power armor"
  value is set; the exit takes it off and puts the character's own gear back
  ([#733](https://github.com/fo4sf/fo4-to-starfield/pull/733)). **Seen in game, 11 Nov.** Not yet tried: first person,
  the inventory with the suit on, save and reload.
- **11 Nov: a settlement workbench and a C.A.M.P. beacon from a kit.** The player gets three kit items. Dropped, one
  stands a workbench that Starfield accepts as a workshop (its build menu opens and a station was built), one stands
  Starfield's outpost beacon, our stand-in for a C.A.M.P., and one gives the resources
  ([#732](https://github.com/fo4sf/fo4-to-starfield/pull/732), [#734](https://github.com/fo4sf/fo4-to-starfield/pull/734)).
  The converted Red Rocket workbench is a working workshop too. **Seen in game, 11 Nov.** Not yet tried: save and
  reload, a new game.
- **11 Nov: radiation in one test, end to end.** Our "Rads" value is raised by a spell, without the crash of 10 Nov; it
  lowers the player's current health; and RadAway lowers it again, through a script of ours when the item is used
  ([#709](https://github.com/fo4sf/fo4-to-starfield/pull/709), [#719](https://github.com/fo4sf/fo4-to-starfield/pull/719)).
  **Seen in game, 11 Nov.** RadAway's own effect still moves nothing, and lowering the maximum health, as in Fallout 4,
  is not shown yet.
- **11 Nov: our native plugins keep their files out of the game folder.** Their logs and files go to a folder of their
  own beside the saves. Without its setting file a plugin refuses to run and logs why. One table lists what each plugin
  needs, for the launcher to check ([#727](https://github.com/fo4sf/fo4-to-starfield/pull/727),
  [#728](https://github.com/fo4sf/fo4-to-starfield/pull/728), [#730](https://github.com/fo4sf/fo4-to-starfield/pull/730)).
  **Seen in game, 11 Nov** (the folder and the refusals, on a build of the same native code). In a second test that
  day, the plugin that keeps a small file beside each save heard no save and no load (two saves, four loads); the cause is being
  looked for. The launcher now keeps any valid plugin order instead of moving two of our plugins to the end
  ([#731](https://github.com/fo4sf/fo4-to-starfield/pull/731)). **Offline tests only.**
- **10 Nov 2026: the Pip-Boy (Fallout's wrist menu), first step.** A plugin of ours adds its own menu to Starfield and
  shows its own interface file (a movie file) in it. In two runs (first with no movie, then with ours), ten toggles
  each (five opens, five closes), every one matched in its log, and our test card on screen in the second run
  ([#704](https://github.com/fo4sf/fo4-to-starfield/pull/704)). **Seen in game, 10 Nov.** In that first form
  the menu neither pauses the game nor takes input.
- **10 Nov: the Pip-Boy, second step: live data in, a button click out.** Our menu shows a line of live text, the
  player's position, and it matched the game's own reading. A click on the menu's button is heard by our plugin, and
  the count goes back onto the screen ([#711](https://github.com/fo4sf/fo4-to-starfield/pull/711)).
  **Seen in game, 10 Nov** (three short sessions). With one setting the menu takes the mouse and the movement keys;
  nothing pauses the game yet. Two more parts of the same draft are **offline tests only** (71 tests pass on the test
  PC): letting a quest script ask our plugin a question, and keeping a small file beside each save.
- **10 Nov: a base for radiation.** Our own "Rads" value exists in the game, stores a number and gives it back
  (**seen in game, 10 Nov**; [#709](https://github.com/fo4sf/fo4-to-starfield/pull/709)). Raising it through a
  spell crashed the game twice. The crash record points to a likely cause: the spell's effect was written without
  naming the value it should change. This is unconfirmed until the fixed build runs. Fix in progress.
- **10 Nov: the launcher recovers an interrupted install.** It refuses Play, shows what it would restore, and puts the
  plugin list back byte for byte ([#713](https://github.com/fo4sf/fo4-to-starfield/pull/713)). **Offline tests only**
  (17 Windows tests pass on the test PC; the window itself is not yet tried with real installed files).
- **10 Nov: Preston and Codsworth stay where they belong.** Preston Garvey is put at the Museum of Freedom door and
  held there, and "When Freedom Calls" completes when the player comes within 3 m. Codsworth is put at his Sanctuary
  spot and held when the player comes near. Both are stand-ins: Starfield bodies under their Fallout 4 names
  ([#692](https://github.com/fo4sf/fo4-to-starfield/pull/692), [#697](https://github.com/fo4sf/fo4-to-starfield/pull/697)).
  **Seen in game, 10 Nov.** Not yet tested: save and reload while held, the walk back, a new game.
- **10 Nov: map marker icons by type.** Each Fallout 4 marker type now maps to a Starfield map icon through one table
  ([#703](https://github.com/fo4sf/fo4-to-starfield/pull/703)). **Offline tests only.**
- **7 Nov: the combined core in C++.** The living world's simulation now also runs in portable C++ and builds on
  Windows. After every simulation step (tick), its results match the Python version byte for byte on synthetic test
  worlds ([port plan](combined-core-cpp-port.md)). **Offline tests only.**

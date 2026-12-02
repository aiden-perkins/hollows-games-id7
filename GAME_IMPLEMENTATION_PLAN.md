# Hollows Games for iDrive 7 implementation plan

`aiden-perkins/hollows-games-id7` is a standalone MGU Store source. Players select the `main` branch and install each game individually. This plan covers the seven JavaScript games in the catalog and two proposed additions, Super Mario Bros. and Pokémon. Each aims to reproduce the rules and presentation of a specific original release for one player offline. [Store setup](README.md#add-the-games-to-the-mgu-store)

## Current catalog

All seven games have an icon, controller and touch controls, settings, pause/resume and versioned saves. They use custom dark dashboard graphics. The table describes the checked-in source. Gameplay and performance on the head unit still need verification.

| Game | Implemented in source | Next fidelity target |
| --- | --- | --- |
| [Tetris](apps/tetris/app.json) | Seven-piece bag, custom wall kicks, next/hold/ghost pieces, drops, scoring and saved lock timing. | Choose a reference release, such as NES or Game Boy Tetris. Use the corresponding emulator core to reproduce its rotation, scoring and gravity. |
| [Minesweeper](apps/minesweeper/app.json) | Three presets, safe first reveal, flood fill, reveal/flag/chord controls and an active-play timer. | Recreate the classic Windows board in JavaScript with gray beveled cells, number colors, a smiley reset and digital counters. |
| [Pong](apps/pong/app.json) | CPU opponent, swept paddle collisions, configurable sensitivity, serves and saved matches. | Match the arcade court, scoring and movement. Identify the CPU opponent as a single-player adaptation. |
| [Breakout](apps/breakout/app.json) | Six custom layouts, durable bricks, lives, bounded collision substeps and saved ball state. | Match the original arcade brick arrangement, presentation and rules. |
| [Snake](apps/snake/app.json) | Queued turns, reversal rejection, free-cell food placement, difficulty progression, wrapping or solid edges and saved randomizer state. | Choose a release, such as Nokia Snake, and match its board, graphics and movement. |
| [2048](apps/game_2048/app.json) | Merge/spawn rules, win/continue, animated moves with one queued input, undo and move-based saves. | Adapt the original rules, beige palette, typography, layout and animation. [Original MIT-licensed JavaScript](https://github.com/gabrielecirulli/2048) |
| [Pac-Man](apps/pacman/app.json) | Three custom wide mazes, four ghost targets, scatter/chase/frightened modes, tunnels, lives and saved timers. | Run the original arcade maze, sprites and timing with a compatible core and a user-supplied ROM set. |

## Working on one game

Start in `apps/<id>/`. Each game keeps its rules in `game.js`, drawing in `view.js`, input mapping in `controls.js` and save handling in `storage.js`. Its `main.js` connects those modules to the App Kit lifecycle. The Store discovers `apps/*/app.json`, and the app ID must match its directory name. The catalog declares ID7 with `idrive7-renderd` 2.1.6 and `mgu-inputgate` 1.0.0. [Store catalog](mgu-repo.json)

1. At install time, the Store stages the selected game and shared `tools/` directory from this repository. It supplies the head unit’s SDK at `bmw-extracted/oap-sdk/` and invokes `tools/store_build.py <id>` with `MGU_OUT` set to the output directory.
2. The builder downloads a pinned iDrive 7 App Kit archive, checks its SHA-256 digest and extracts the Kit tools, runtime, platform files and license into a temporary checkout. It applies the local runtime patches, including the patch that forwards captured controller input to the game, and copies the JavaScript runtime helpers. [Runtime patches](tools/runtime.json) and [helpers](tools/runtime/)
3. The builder stages the game and SDK, runs the Kit packager and writes `<id>@<version>.tgz` to `MGU_OUT`. Publish source files only. The generated package contains the head unit’s SDK. [Store builder](tools/store_build.py)

Keep game-specific modules with the game. If several games share a helper, include it in each installed package. For shared runtime code, the builder already copies `tools/runtime/*.js` into the packaged Kit.

## Implementation milestones

### 1. Match the JavaScript games to their reference releases

Start with the rules and artwork for Minesweeper, Pong, Breakout, Snake and 2048. For pixel graphics, preserve the original aspect ratio with nearest-neighbor scaling and borders as needed. Keep settings and extra touch controls outside the game image.

- Keep Play/Continue, New Game and settings accessible by controller. Retain knob, tilt, press and touch actions, including court taps in Pong and Breakout.
- Pause and save on BACK, MENU, focus loss, calls, popups and closure. Parked-only defaults to on and pauses play when the vehicle moves. Release input capture, clear held buttons and require an explicit resume.
- Advance simulation independently of drawing. Bound catch-up, discard paused time and give moving games a short ready period on resume.
- Keep versioned saves in the app’s writable data directory. Save at game checkpoints and on pause, replace the save via a temporary file and retain a recoverable backup.

### 2. Package an emulator core and verify it on iDrive 7

The App Kit’s Doom app is a reference for hosting an engine on Node 8. Its JavaScript host runs doomgeneric as WebAssembly, maps input and file access, and sends rendered frames to the display. Doom uses Freedoom game data. Each arcade or console emulator needs its own compatible core and host bindings. [Upstream Doom app at the pinned Kit revision](https://github.com/cauliflowermossgrape/idrive7-apps/tree/9b5e9cf8a49399939d51d3458fb29b6a3cec8346/apps/doom)

- Pin a Node 8-compatible core build and record its source and tool versions. The Kit copies top-level `.wasm` files, `LICENSE` and `NOTICE` from the app directory. Check that any additional core assets reach the package and extend the Store builder here if needed. Include the required source and license notices and allow disk space for game files and saves.
- Provide offline import and selection for user-supplied ROMs. Check size, format and supported cartridges or ROM sets, and explain import failures in the app. Review distribution rights for bundled assets separately from the engine license.
- On a parked head unit, load a supported ROM, run frames at the selected region’s cadence and check the original proportions using the accelerated renderer. Verify input, pause/resume and a save-state round trip. Key states by ROM hash, core version and state-format version.
- Bring up video first. All seven current games are silent. Emulator audio still needs an output path, buffering, gain control and handling for interruptions.

### 3. Integrate the arcade and console games

#### Arcade Pac-Man

Identify the exact arcade ROM set and evaluate a matching core. Verify maze layout, ghost behavior, timing and controls on the head unit before replacing the existing JavaScript game. MAME documents a Pac-Man-specific build. The separate `pacman.c` project is a recreation reference. [MAME build documentation](https://docs.mamedev.org/initialsetup/compilingmame.html) and [pacman.c](https://github.com/floooh/pacman.c)

#### Super Mario Bros. (planned NES app)

Target the original NES release with a user-supplied ROM. Evaluate FCEUmm, document supported mappers and expose reset, pause/resume, input mapping and save states. Verify that a player can hold a direction and B to run while pressing A to jump, with Start and Select also accessible. Prefer a gamepad for simultaneous input and verify multitouch separately. Label knob-only or auto-run mappings as adaptations. If WebAssembly proves unsuitable, assess the dependencies and packaging for a native x86-64 helper. [FCEUmm](https://github.com/libretro/libretro-fceumm)

#### Pokémon (planned Game Boy and Game Boy Color app)

Start with the Red/Blue/Yellow family and evaluate binjgb or Gambatte with user-supplied ROMs. Reuse ROM import, frame display, audio and state handling from the NES frontend where practical. Document the supported cartridge memory controllers and provide directions, distinct A and B actions, Start and Select. [binjgb](https://github.com/binji/binjgb) and [Gambatte](https://github.com/libretro/gambatte-libretro)

Use battery-backed cartridge RAM as the primary Pokémon save. Isolate it by ROM hash, flush changes periodically and on pause, and support import/export. Keep resume states separate so an incompatible state cannot overwrite cartridge progress. Extend to Gold/Silver/Crystal once the cartridge clock persists across restarts and handles elapsed time and wall-clock corrections. Link play, multiplayer, cheats, fast-forward and Game Boy Advance or later titles are outside the initial scope.

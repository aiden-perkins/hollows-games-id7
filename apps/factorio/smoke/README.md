# Off-car controller session

Run these commands from the games repository after building the Store package. An empty writable data directory exercises the automatic download from Wube. Using a previously verified installation exercises offline startup.

```sh
FACTORIO_DATA="$PWD/.factorio-work/app-data"
mkdir -p out/factorio-smoke/unpacked "$FACTORIO_DATA"
tar -xzf dist/factorio@0.3.0.tgz -C out/factorio-smoke/unpacked
FACTORIO_TRACE_INPUT=1 FACTORIO_PYTHON="$(command -v python3)" node apps/factorio/smoke/session.js \
    out/factorio-smoke/unpacked/package "$FACTORIO_DATA" ../idrive7-apps
```

The fixture reads the PC head-unit stub from the same App Kit git revision as the builder. A Linux development machine needs Node, git and Python 3. Set `FACTORIO_PYTHON` to an absolute path to select a particular Python interpreter or an isolated runtime wrapper. The normal launcher uses the Store's Python.

The packaged launcher, renderer client, controller mapping, display helper and Wube client run together. The stub supplies RHMI visibility, focus and vehicle speed. A local Unix socket accepts the renderer messages, acknowledges frames and injects the controller events that inputgate would forward. `snap` saves the game's RGBA image from an IMAGE and FRAME pair as a PNG. The BMW compositor, physical controller and vehicle signals require a car.

On a first run, wait for “Download verified”. During transfer, `end` cancels and `play` retries. With the demo installed, enter `play` and wait for the main menu. `snap out/factorio-smoke/menu.png` captures the current game image. On a fresh 1280 × 720 English demo, the following controller actions select **Single player → New game → Tutorial → Play**. Each `point` uses small tilt and neutral events.

```text
point 640 252
press
wait 700
point 640 333
press
wait 700
point 1040 679
press
turn left
```

Press the controller in walk mode to confirm tutorial prompts. When the objective asks for WASD, capture a baseline, hold the controller east, then capture the result.

```text
snap out/factorio-smoke/before.png
hold east 1200
wait 400
snap out/factorio-smoke/after.png
```

The trace prints the CCU 105 packet bytes and the bridge's XTEST keysym, keycode and down/up transitions. Use `tilt east` followed by `focus off` to interrupt a held direction. Allow a socket round trip with `wait 150`, then use `status` to inspect the simulated HMI stack, SHOW and GRAB state. `focus on` returns to the menu. `play` resumes explicitly, `back` suspends, `end` closes the suspended client, and `play` starts a fresh process. `speed 15` and `speed 0` exercise the pinned Kit's parked-state watcher with synthetic readings in km/h. `exit` closes the fixture and its private game session.

### Save and load using the controller

During play, long press to open Wube's game menu. Turn clockwise for the pointer, click **Save game**, then click the empty **Save as** field. Turn anticlockwise and tilt north, west, south and east once each to type `wasd`. Turn clockwise and click **Save**. This writes `game/saves/wasd.zip` in the app's data directory. Press BACK, choose **End game**, then **Play Factorio**. The fresh client offers **Continue wasd** on its main menu.

With a game frame on screen, `wire out/factorio-smoke/frame.bin` saves the actual upstream HELLO, PLACE, SHOW, IMAGE and FRAME messages for that presentation. The pinned renderer can replay this stream off-car with `mgu-renderd --replay out/factorio-smoke/frame.bin --out out/factorio-smoke/frame.pam`.

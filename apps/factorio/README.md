# Factorio for iDrive 7

This Store app runs Wube’s original Factorio 1.1.110 Linux x64 graphical demo locally. The launcher includes its own X server and software OpenGL runtime. The iDrive App Kit displays the game and forwards controller input. Game audio is disabled. On-car operation is unverified and on-car performance is unmeasured. [Compatibility](COMPATIBILITY.md) · [Development-machine validation](VALIDATION.md)

## Build the Store package

Run these commands from `hollows-games-id7` on the development machine. The SDK paths below match this workspace. A Store source install supplies the SDK automatically. The build downloads the pinned App Kit and checksum-verified Linux runtime packages.

```sh
mkdir -p bmw-extracted/oap-sdk dist
cp ../id7-hollows-apps/bmw-extracted/oap-sdk/index.js \
   ../id7-hollows-apps/bmw-extracted/oap-sdk/package.json bmw-extracted/oap-sdk/
MGU_OUT="$PWD/dist" python3 tools/store_build.py factorio
```

The output is `dist/factorio@0.1.0.tgz`. It contains a locally supplied BMW SDK. Publish the launcher source and build recipe. The existing `apps/*/app.json` Store pattern discovers Factorio and declares `idrive7-renderd` 2.1.6 and `mgu-inputgate` 1.0.0 for this catalog. The updater adds `mgu-python` 1.0.2 and `mgu-deploy` 0.3.2 or newer for the Python build and SDK. [Store catalog](../../mgu-repo.json) · [Store build](../../tools/store_build.py)

## Obtain and import the game

Download **Linux x64** under **Download Factorio (Demo)**. The archive is 1,412,525,880 bytes. These commands also verify the SHA-256 published for that exact file. [Wube’s 1.1.110 archive](https://www.factorio.com/download/archive/1.1.110) · [Wube’s release checksums](https://www.factorio.com/download/sha256sums/)

```sh
mkdir -p .factorio-work
curl --fail --location --retry 3 \
  https://www.factorio.com/get-download/1.1.110/demo/linux64 \
  -o .factorio-work/factorio_demo_x64_1.1.110.tar.xz
printf '%s  %s\n' bddb91dcba9f300c25d590f861772eaf41f0b6ce8ae6b754de00d0e5f3eb5a35 \
  .factorio-work/factorio_demo_x64_1.1.110.tar.xz | sha256sum --check -
```

Import the game on the development machine. The same helper runs in the car. It installs the demo at `.factorio-work/app-data/factorio-demo-1.1.110/` for this command.

```sh
python3 apps/factorio/import_game.py \
  .factorio-work/factorio_demo_x64_1.1.110.tar.xz .factorio-work/app-data
```

**Prepare the graphics cache for the first car trial.** Building Factorio’s sprite atlas at startup exceeded a 1,000 MiB off-car memory limit. The desktop can do this work once and save the result beside the original archive on the USB stick. The cache comes from Wube’s game and stays separate from the Store package. [Memory tests](VALIDATION.md)

```sh
mkdir -p .factorio-work/unpacked
tar -xzf dist/factorio@0.1.0.tgz -C .factorio-work/unpacked
python3 apps/factorio/prepare_cache.py \
  .factorio-work/unpacked/package .factorio-work/app-data .factorio-work
```

Copy `factorio_demo_x64_1.1.110.tar.xz` and `factorio_demo_x64_1.1.110-mgu-atlas-v1.tar` to the top level of the USB stick. **Import demo from USB** verifies Wube’s published archive hash and the cache manifest, size and individual SHA-256 digests. The measured cache adds 82,908,226 bytes. The paired import checks for at least 1,715 MiB free in app storage. The Store install requests 1,975,000,000 bytes of OAP quota. The measured tutorial, cache and saves left an estimated 4.1 MB under that allowance on a 4 KiB filesystem. Remove the stick after a successful import. [Storage and memory measurements](VALIDATION.md#store-and-memory-limits)

The official demo alone can be imported with 1,690 MiB free. A later **Import demo from USB** also accepts just the cache sidecar on the stick when the verified game is already installed. End any running game before importing the cache. A local repeat of the `import_game.py` command picks up the sidecar beside the original archive.

Factorio writes its `config.ini`, `saves/` and `factorio-current.log` under `game/` in the same app data directory. To exercise the Store package and send simulated controller press/release events on the development machine, use the packaged-launcher smoke session. [Smoke commands](smoke/README.md)

## First parked-car trial

1. In the Store, install Factorio from the games source. For an offline package install, put `factorio@0.1.0.tgz` in the stick’s `oap/` directory. Verify the renderer, input gate and Python are installed in the Store first. Loose USB app packages carry no catalog dependency resolution.
2. With the car parked, open Factorio, choose **Import demo from USB** and wait for completion. Remove the stick and choose **Play Factorio**.
3. The controller starts in pointer mode. Tilt to move the reticle and press to click. Choose **Single player → New game → Tutorial**, leave **Crash** selected, then click **Play**. Turn the knob anticlockwise for walking mode, press to confirm the tutorial’s message, tilt to walk and release to stop. Turn clockwise to regain the pointer. A long press sends Escape.
4. Press **BACK**, then verify the BMW menu and controller respond. Choose **Resume Factorio** and verify the character stays still until a fresh tilt. Repeat after a focus interruption. To save, open the game menu and use the pointer to focus **Save as**. Turn anticlockwise, then tilt to type a name using W, A, S and D. Turn clockwise and click **Save**. **End game** closes Factorio and discards unsaved progress. Choose **Play Factorio** again and load the save.

If the trial stops before the tutorial, record the launcher message and the last lines of `game/factorio-current.log` and `game/xvfb.log` in app data. `Atlases loaded from disk cache.` confirms that Wube accepted the cache. The App Kit writes launcher events to the separate `factorio.log`. The older captured firmware assigned the OAP Node group a shared 1,000 MiB memory limit. Available RAM, swap, USB permissions and the installed renderer’s response require a parked-unit measurement.

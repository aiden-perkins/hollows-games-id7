# Factorio for iDrive 7

This Store app runs Wube’s original Factorio 1.1.110 Linux x64 graphical demo locally. On its first opening while parked, the launcher downloads the 1.41 GB demo directly from Wube using the Store’s internet connection. Choose **Play Factorio** after verification. The first launch builds a graphics cache locally and may take several minutes. The installed demo, settings and saves then work offline. No USB drive, desktop preparation or Wube account is required. Game audio is disabled. [Wube’s demo](https://www.factorio.com/download/archive/1.1.110) · [Compatibility](COMPATIBILITY.md) · [Off-car validation](VALIDATION.md)

## First parked-car trial

1. With the Store online through its Wi-Fi uplink or phone hotspot, install Factorio from the games source. This download flow is in launcher **0.3.0**. Open it while parked and watch the percentage advance. A brief interruption can resume within the same transfer. **Cancel download** removes the partial install. **Retry download** or a fresh app opening starts over after a failed or cancelled transfer.
2. Once **Play Factorio** appears, select it and wait for Wube’s menu. In pointer mode, tilt to move the reticle and press to click. Choose **Single player → New game → Tutorial → Crash → Play**.
3. Turn the knob left for walking mode. Press to confirm tutorial prompts, tilt to walk and release to stop. Turn right for the pointer. A long press sends Escape. Press **BACK** to suspend, leave the app and check that the BMW controller works. Reopen and choose **Resume Factorio**. The character should stay still until the next tilt.
4. With the Store uplink disconnected, choose **End game**, then **Play Factorio**. Check that the game opens locally. The launcher writes `factorio.log`. Wube’s `config.ini`, `saves/`, `factorio-current.log` and the helper’s `xvfb.log` are under `game/` in the app’s writable data. If startup fails, record the launcher message and the last lines of both game logs.

The launcher uses a private X server and software OpenGL. The iDrive App Kit presents its frames, captures the controller and handles parked-state changes. Available memory and storage are tight on the historical firmware. **On-car operation is unverified. On-car performance is unmeasured.** [Graphics and input path](COMPATIBILITY.md) · [Storage and memory measurements](VALIDATION.md)

## Build the Store package

Run from `hollows-games-id7` on the development machine. The Store source builder supplies the SDK automatically. For this workspace, copy the two SDK files only if the games repository’s local build directory lacks them.

```sh
mkdir -p bmw-extracted/oap-sdk dist
cp -n ../id7-hollows-apps/bmw-extracted/oap-sdk/index.js \
      ../id7-hollows-apps/bmw-extracted/oap-sdk/package.json bmw-extracted/oap-sdk/
MGU_OUT="$PWD/dist" python3 tools/store_build.py factorio
```

The result is `dist/factorio@0.3.0.tgz`. The archive contains the launcher, SDK, Xvfb, XTEST and software OpenGL runtime. Wube’s files are downloaded into app data. The existing `apps/*/app.json` rule discovers the app and its catalog dependencies. `mguInternet` in the built manifest grants the app access to the Store uplink. Runtime DNS comes from the app’s `uplink.json`. [Store catalog](../../mgu-repo.json) · [Store builder](../../tools/store_build.py)

## Reproduce the game import on Linux

The car performs this part automatically. To reproduce the transfer and verified extraction on a development machine, run the two commands below. The pipe uses the same streaming importer as the launcher. It checks the archive size of 1,412,525,880 bytes and Wube’s published SHA-256 `bddb91dcba9f300c25d590f861772eaf41f0b6ce8ae6b754de00d0e5f3eb5a35` before installing it at `factorio-demo-1.1.110/`. The importer needs 1,690 MiB of free app-data storage for the installed game and its initial cache. [Wube’s archive](https://www.factorio.com/download/archive/1.1.110) · [Wube’s checksums](https://www.factorio.com/download/sha256sums/)

```sh
mkdir -p .factorio-work/app-data
curl --fail --location --range 0- --user-agent Hollows-Factorio \
  https://www.factorio.com/get-download/1.1.110/demo/linux64 \
  | python3 apps/factorio/import_game.py --stdin .factorio-work/app-data
```

An existing local copy can also be imported with `python3 apps/factorio/import_game.py /path/to/factorio_demo_x64_1.1.110.tar.xz .factorio-work/app-data`. Previously verified installations and saves are reused. The interactive fixture can start from an empty directory to test the automatic download and the complete packaged controller path. [Smoke commands](smoke/README.md)

# Hollows Games for iDrive 7

The MGU Store lists 2048, Breakout, Factorio, Minesweeper, Pac-Man, Pong, Snake, and Tetris as individually installable games. The Factorio launcher downloads Wube’s Linux demo on first opening and supports offline play after installation. [Factorio setup](apps/factorio/README.md)

## Add the games to the MGU Store

1. Publish the contents of this folder to a GitHub repository with `mgu-repo.json` at the repository root.
2. Open **Add source** in the MGU Store and enter `OWNER/hollows-games-id7`, using your GitHub username or organization for `OWNER`.
3. Select the branch containing the games, then choose a game to install.

Each game lives in `apps/<id>/`. At install time the Store supplies the head unit's SDK, and the build downloads a checksum-verified revision of the iDrive 7 App Kit. Publish the source files only. Generated packages contain the head unit's SDK.

## future
- what about apks? clash of clans, fallout shelter?

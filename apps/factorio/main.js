'use strict';

const fs = require('fs');
const path = require('path');
const { spawn } = require('child_process');
const mgu = require('./kit/mgu');
const Parked = require('./kit/parked');
const { setImage } = require('./kit/record');
const { Controls } = require('./controls');
const { Bridge, python } = require('./bridge');

const IMAGE = 1;
const INSTRUCTIONS = 'Tilt to point, press to click. Turn left to walk with tilt and confirm with press. Turn right for the pointer. Long press opens the game menu. BACK suspends.';

mgu.run({
    start(ctx) {
        const { ui, log } = ctx;
        const parked = Parked.watch(ctx, log);
        const executable = path.join(ctx.dataDir, 'factorio-demo-1.1.110', 'bin', 'x64', 'factorio');
        let game = null, importing = null, controls = null;
        let active = false, requested = false, closing = false, stopped = false;
        let notice = '', openingAt = 0, lastPull = 0, lastMenu = 0;
        let frame = false, needsMenu = false, loop;
        let revision = 0, lastPaint = 0, painted = '';
        const labels = {}, enabled = {};
        const shown = () => ui.isVisible('GAME') && ui.hasFocus('GAME');
        const drawable = () => shown() && ctx.display.active('GAME');
        const hasGame = () => {
            try { fs.accessSync(executable, fs.constants.X_OK); return true; } catch (e) { return false; }
        };
        function menu() {
            const ready = hasGame(), moving = parked.moving(), ending = game && game.stopping;
            const text = {
                BTN_PLAY: game && !ending ? 'Resume Factorio' : 'Play Factorio',
                MENU_INFO: moving ? 'Factorio is available while parked.' : notice ||
                    (ready ? INSTRUCTIONS : 'Connect a USB stick containing factorio_demo_x64_1.1.110.tar.xz and choose Import demo from USB.'),
            };
            const buttons = {
                BTN_PLAY: !!(ready && !active && !moving && !importing && !ending),
                BTN_QUIT: !!(game && !ending),
                BTN_IMPORT: !moving && !importing && !game,
            };
            Object.keys(text).forEach((k) => {
                if (labels[k] !== text[k]) { labels[k] = text[k]; ui.text(k, text[k]); }
            });
            Object.keys(buttons).forEach((k) => {
                if (enabled[k] !== buttons[k]) { enabled[k] = buttons[k]; ui.enabled(k, buttons[k]); }
            });
        }

        // Closing the GAME state returns to its HMI parent. Opening MAIN while a call or another app
        // is in front would take focus from BMW. Wait until our own GAME is visible and focused.
        function returnToMenu() {
            if (!needsMenu || closing || !shown() || stopped) return;
            closing = true;
            needsMenu = false;
            ui.close('GAME').then(() => { closing = false; });
        }
        function pause(reason) {
            requested = false;
            if (active) {
                active = false;
                controls.enable(false);
                ctx.controller.grab(false);
                game.send('reset');
                game.send('pause');
                log.info('Factorio suspended: ' + reason);
            }
            needsMenu = ui.isVisible('GAME');
            notice = reason;
            menu();
            returnToMenu();
        }
        function finish(why) {
            const sessionEnded = game && game.stopping;
            requested = active = false;
            ctx.controller.grab(false);
            if (controls) controls.enable(false);
            game = null;
            controls = null;
            frame = false;
            if (stopped) return;
            notice = why || (sessionEnded ? 'Game ended.' : 'Factorio closed.');
            if (why) log.warn(why);
            needsMenu = ui.isVisible('GAME');
            menu();
            returnToMenu();
        }
        function play() {
            if (stopped || importing || parked.moving() || (game && game.stopping) || !hasGame()) {
                menu();
                return;
            }
            requested = true;
            openingAt = Date.now();
            notice = '';
            needsMenu = false;
            if (!ui.isVisible('GAME')) ui.open('GAME').then(sync);
            sync();
        }
        function sync() {
            if (stopped) return;
            if (active) {
                if (parked.moving()) return pause('Suspended after vehicle movement. Choose Resume Factorio to continue.');
                if (!drawable()) return pause('Game suspended. Choose Resume Factorio to continue.');
                return;
            }
            if (!requested) return returnToMenu();
            if (parked.moving()) return pause('Park to play Factorio.');
            if (!drawable()) {
                if (Date.now() - openingAt > 10000) pause('Game display unavailable. Check the Store renderer and return to Play Factorio.');
                return;
            }
            try {
                if (game) game.send('resume');
                else {
                    game = new Bridge(ctx.dataDir, log, (w, h, pixels) => {
                        if (!active || !drawable()) return;
                        controls.fit(w, h);
                        setImage(IMAGE, w, h, pixels);
                        frame = true;
                        revision++;
                        loop.kick();
                    }, finish);
                    controls = new Controls((command) => {
                        if (game) game.send(command);
                    });
                }
                requested = false;
                active = true;
                lastPull = 0;
                controls.enable(true);
                ctx.controller.grab(true);
                log.info('Factorio display active, controller captured');
                menu();
            } catch (e) {
                if (game) game.stop();
                else finish(e.message);
            }
        }
        function quit() {
            if (!game || game.stopping) return;
            pause('Ending Factorio...');
            game.stop();
            menu();
        }
        function importUsb() {
            if (stopped || game || importing || parked.moving()) return;
            notice = 'Checking the USB demo and verifying its checksum...';
            const p = importing = spawn(python, [path.join(__dirname, 'import_game.py'), '--usb', ctx.dataDir], {
                cwd: ctx.dataDir, stdio: ['ignore', 'pipe', 'pipe'],
            });
            menu();
            let detail = '';
            p.stdout.setEncoding('utf8');
            p.stderr.setEncoding('utf8');
            p.stdout.on('data', (s) => { notice = s.trim().slice(-400); menu(); });
            p.stderr.on('data', (s) => { detail = (detail + s).slice(-600); });
            const done = (message) => {
                if (p !== importing) return;
                importing = null;
                notice = message;
                if (!stopped) { log.info(notice); menu(); }
            };
            p.on('error', (e) => done('Cannot start the demo importer: ' + e.message));
            p.on('close', (code) => done(code === 0 ? 'Import complete. Choose Play Factorio.' :
                detail.trim() || 'Demo import exited (' + code + ').'));
        }

        ui.onClick('BTN_PLAY', play);
        ui.onClick('BTN_BACK', () => pause('Game suspended. Choose Resume Factorio to continue.'));
        ui.onClick('BTN_QUIT', quit);
        ui.onClick('BTN_IMPORT', importUsb);
        ui.onVisible((name, on) => {
            if (name === 'GAME' && !on) {
                needsMenu = false;
                if (active || requested) pause('Game suspended. Choose Resume Factorio to continue.');
            } else sync();
            if (name === 'MAIN' && on) menu();
        });
        ui.onFocus((name, on) => {
            if (name === 'GAME' && !on && (active || requested)) pause('Game suspended. Choose Resume Factorio to continue.');
            else sync();
        });
        ctx.onLayout(() => { painted = ''; });
        ctx.controller.onInput((packet) => {
            sync();
            if (active) controls.raw(packet);
        });
        const timer = setInterval(() => {
            sync();
            const now = Date.now();
            if (active) controls.tick(now);
            if (ui.isVisible('MAIN') && now - lastMenu >= 1000) { lastMenu = now; menu(); }
        }, 50);
        loop = ctx.loop('GAME', 15, () => {
            sync();
            if (!shown()) return;
            const now = Date.now(), gpu = ctx.display.gpu;
            if (active && now - lastPull >= 1000 / 15 && !gpu.waiting && (!gpu.sock || !gpu.sock.bufferSize)) {
                lastPull = now;
                game.requestFrame();
            }
            const view = active && frame ? [revision, controls.pointer ? controls.x + ',' + controls.y : 'walk'].join('/')
                : active ? 'loading' : requested ? 'waiting' : 'paused';
            // Pull only one screenshot at a time. A delayed renderer gets the newest complete picture on its next tick.
            if (now - lastPaint < 1000 && (painted === view || (active && gpu.waiting))) return;
            painted = view;
            lastPaint = now;
            const cv = ctx.canvas(1600, 520).clear('#101010');
            const full = cv.place && cv.place.full;
            const w = full ? cv.place.w : cv.w, h = full ? cv.place.h : cv.h;
            if (full) cv.xf(1, 0, 0);
            if (active && frame) {
                const scale = Math.min(w / controls.width, h / controls.height);
                const iw = controls.width * scale, ih = controls.height * scale;
                const x = (w - iw) / 2, y = (h - ih) / 2;
                cv.image(IMAGE, x, y, iw, ih);
                if (controls.pointer) {
                    const px = x + controls.x * scale, py = y + controls.y * scale;
                    cv.strokeRoundRect(px - 8, py - 8, 16, 16, 8, 4, '#181818');
                    cv.strokeRoundRect(px - 8, py - 8, 16, 16, 8, 2, '#ffffff');
                    cv.fillRect(px - 1, py - 1, 3, 3, '#ffffff');
                }
            } else {
                const status = active ? 'Loading Factorio...' : requested ? 'Waiting for the Store renderer...' : 'Game suspended';
                cv.text(status, w / 2, h / 2, 30, '#ffffff', { align: 'center' });
                if (active) cv.text('Tilt to point and press to click. Turn left to walk.', w / 2, h / 2 + 45, 22, '#ffffff', { align: 'center' });
            }
            if (full) cv.xf();
            return ui.image('GAME_GFX', cv);
        });
        function shutdown() {
            if (stopped) return;
            stopped = true;
            active = requested = false;
            if (controls) controls.enable(false);
            ctx.controller.grab(false);
            if (game) game.stop();
            if (importing) importing.kill();
            clearInterval(timer);
            loop.stop();
        }
        ctx.app.on('shutdown', shutdown);
        process.once('exit', shutdown);
        process.once('SIGTERM', () => { shutdown(); process.exit(0); });
        process.once('SIGINT', () => { shutdown(); process.exit(0); });
        menu();
    },
});

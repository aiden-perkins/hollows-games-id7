'use strict';

const G = require('./gauges');
const { listSheet, cardSheet } = require('./sheet');

function paragraph(cv, theme, text, x, y, width) {
    let line = '';
    for (const word of text.split(/\s+/)) {
        const next = line ? line + ' ' + word : word;
        if (line && cv.textWidth(next, 26) > width) {
            cv.text(line, x, y, 26, theme.text);
            y += 36;
            line = word;
        } else line = next;
    }
    if (line) cv.text(line, x, y, 26, theme.text);
}

// Each menu is a canvas state so physical BACK and the kit's foreground
// lifecycle work on the launcher, the sheets and the game itself.
function createMenu(ctx, actions) {
    const { ui, display, spec } = ctx;
    const pages = spec.screens.filter((screen) => screen.name !== 'GAME');
    const main = pages[0], config = spec.config || {};
    const labels = {}, enabled = {}, loops = [];
    let info = '', helpPage = 0, sheet = null, sheetState = '', dirty = true;
    const redraw = () => { dirty = true; loops.forEach((loop) => loop.kick()); };
    const front = (name) => display.screen.name === name && ui.isVisible(name) && (!ui.hasFocus || ui.hasFocus(name));
    const back = (name) => ui.close(name);
    const run = (id) => {
        if (enabled[id] !== false && actions[id]) return actions[id]();
    };

    function update(status, buttonLabels, availability) {
        let changed = info !== status;
        info = status;
        for (const id of Object.keys(buttonLabels)) {
            if (labels[id] === buttonLabels[id]) continue;
            labels[id] = buttonLabels[id];
            ui.text(id, labels[id]);
            changed = true;
        }
        for (const id of Object.keys(availability)) {
            if (enabled[id] === availability[id]) continue;
            enabled[id] = availability[id];
            ui.enabled(id, enabled[id]);
            changed = true;
        }
        if (changed) redraw();
    }

    function drawMain() {
        const cv = ctx.canvas(1600, 520), theme = ctx.theme();
        cv.clear(theme.bg);
        G.frame(cv, theme, [], -1);
        G.panel(cv, theme, 40, 62, 1520, 418, cv.chrome ? '' : main.title);
        paragraph(cv, theme, info, 80, 176, 1410);
        let x = 80;
        for (const [id, caption] of main.buttons) {
            if (id === 'BTN_SETTINGS') continue; // the kit puts Settings in the header
            const width = G.button(cv, theme, x, 372, 0, 64, labels[id] || caption, () => run(id),
                { key: id, primary: id === 'BTN_PLAY', busy: enabled[id] === false });
            x += width + 24;
        }
        return ui.image(main.graphic, cv);
    }

    function helpStep(delta) {
        helpPage = Math.max(0, Math.min(config.controls.length - 1, helpPage + delta));
        redraw();
    }
    function makeSheet(screen) {
        if (screen.name === 'PREFERENCES') return listSheet(ctx.settings, screen.title, { version: spec.version });
        if (screen.name === 'NEW_GAME') return cardSheet({
            heading: screen.title, subtitle: config.newGameNotice,
            actions: screen.buttons.map(([id, label]) => ({ label, run: () => run(id) })),
        });
        const help = cardSheet({
            heading: screen.title,
            subtitle: () => (helpPage + 1) + ' / ' + config.controls.length,
            actions: () => [
                helpPage > 0 && { label: 'Previous', run: () => helpStep(-1) },
                helpPage + 1 < config.controls.length && { label: 'Next', run: () => helpStep(1) },
                { label: 'Back', run: () => back('HELP') },
            ].filter(Boolean),
        });
        const draw = help.draw;
        help.draw = function (cv, theme) {
            const targets = draw.call(this, cv, theme);
            paragraph(cv, theme, config.controls[helpPage], 84, 242, 1410);
            return targets;
        };
        return help;
    }

    function sheetFor(screen) {
        if (sheetState === screen.name && sheet) return sheet;
        sheetState = screen.name;
        helpPage = 0;
        const content = makeSheet(screen);
        // Done, Close and tilt-left pop this canvas. Losing the renderer or
        // being covered only dismisses the overlay, never another HMI state.
        function result(value) {
            if (value === 'close' && front(screen.name)) return back(screen.name);
            return value;
        }
        const handle = (value) => value && typeof value.then === 'function' ? value.then(result) : result(value);
        for (const method of ['press', 'back']) {
            const input = content[method].bind(content);
            content[method] = () => handle(input());
        }
        const draw = content.draw.bind(content);
        content.draw = (cv, theme) => draw(cv, theme).map((q) =>
            Object.assign({}, q, { act: () => handle(q.act()) }));
        sheet = content;
        return sheet;
    }

    if (config.controls) {
        const startNew = actions.BTN_NEW_CONFIRM;
        let confirming = false;
        Object.assign(actions, {
            BTN_HELP: () => ui.open('HELP'), BTN_HELP_BACK: () => back('HELP'),
            BTN_HELP_PREV: () => helpStep(-1), BTN_HELP_NEXT: () => helpStep(1),
            BTN_SETTINGS: () => ui.open('PREFERENCES'), BTN_NEW_CANCEL: () => back('NEW_GAME'),
            BTN_NEW_CONFIRM: async () => {
                if (confirming || !front('NEW_GAME')) return;
                confirming = true;
                try {
                    await back('NEW_GAME');
                    return startNew();
                } finally { confirming = false; }
            },
        });
        // The same settings sheet handles a controller through the canvas bar
        // when the renderer cannot take touch and rotary input itself.
        const prefs = pages.find((s) => s.name === 'PREFERENCES');
        const input = (method, value) => {
            const result = sheetFor(prefs)[method](value);
            redraw();
            return result;
        };
        Object.assign(actions, {
            PREF_PREV: () => input('move', -1), PREF_NEXT: () => input('move', 1),
            PREF_SELECT: () => input('press'), PREF_BACK: () => input('back'),
        });
    }

    for (const screen of pages) {
        for (const [id] of screen.buttons) {
            ctx.hideButton(id);
            ui.onClick(id, () => { if (front(screen.name)) return run(id); });
        }
        loops.push(ctx.loop(screen.name, 6, async () => {
            if (!front(screen.name)) return;
            if (screen === main) {
                if (!dirty) return;
                dirty = false;
                return drawMain();
            }
            const current = sheetFor(screen);
            if (display.sheet === current && display.canSheet()) return;
            // Present a base frame before openSheet: the kit paints a sheet
            // over the last submitted frame. The same drawing serves software.
            const cv = ctx.canvas(1600, 520);
            current.draw(cv, ctx.theme());
            await ui.image(screen.graphic, cv);
            if (front(screen.name) && !display.sheet) ctx.sheet(current);
        }));
    }
    ui.onVisible((name, shown) => {
        if (name === sheetState && !shown) { sheet = null; sheetState = ''; }
        redraw();
    });
    if (ui.onFocus) ui.onFocus(redraw);
    ctx.onLayout(redraw);
    function home() {
        const name = display.screen.name;
        if (name !== 'MAIN' && front(name)) return back(name);
    }
    async function confirmNew() {
        if (front('GAME')) await back('GAME');
        return ui.open('NEW_GAME');
    }
    return { update, home, confirmNew, stop: () => loops.forEach((loop) => loop.stop()) };
}

module.exports = { createMenu };

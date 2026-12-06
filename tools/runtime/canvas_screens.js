'use strict';

// The kit has one renderer connection per app. Follow the front canvas so BACK
// still uses the HMI stack, and a covered game cannot draw over its launcher.
function track(display, screens) {
    if (screens.length < 2) return;
    const visible = [];
    display.ui.onVisible((name, shown) => {
        const screen = screens.find((item) => item.name === name);
        if (!screen) return;
        const index = visible.indexOf(screen);
        if (index >= 0) visible.splice(index, 1);
        if (shown) visible.push(screen);
        const next = visible[visible.length - 1];
        if (!next || next === display.screen) return;

        const old = display.screen;
        display.screen = next;
        display.last = display.app = display.saved = null;
        display.closeSheet();
        display.lastWords = display.bgShown = display.tabInfo = null;
        display.tabs = []; display.pageTargets = []; display.pageSliders = [];
        display.pageScroll = false; display.reaches = false;
        display.focusKey = display.focused = display.focusTab = display.pressed = null;
        display.ccuLast = display._btns = display.hmiBarHidden = null;
        display.grabbing = false; display.barOff = 0; display.headMax = 0;
        require('./swipe').cancelSwipe(display);

        // Factorio's pixel frames use the kit's image protocol. Its launcher
        // uses the touch-capable protocol, like the other games' canvases.
        if ((old.chrome === false) !== (next.chrome === false)) {
            if (display.gpu) {
                display.gpu.show(false);
                display.gpu.close();
                display.gpu = null;
            }
            display.place = null;
            display.blocked = false;
            display._mode();
        }
        display._place();
        display._hmiBar();
        display._syncVisible();
    });
}

module.exports = { track };

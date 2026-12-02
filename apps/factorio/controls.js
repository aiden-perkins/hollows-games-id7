'use strict';

// Numeric FrontCCU deflection values forwarded by the App Kit's controller grab.
// Each direction has a short and a long state. Both describe the same held key.
const direction = { 1: 'w', 2: 'w', 4: 'd', 5: 'd', 7: 's', 8: 's', 10: 'a', 11: 'a' };
const step = { w: [0, -1], d: [1, 0], s: [0, 1], a: [-1, 0] };

class Controls {
    constructor(send) {
        this.send = send;
        this.enabled = false;
        this.pointer = true;
        this.width = 1280;
        this.height = 720;
        this.x = this.width / 2;
        this.y = this.height / 2;
        this.rawDir = null;
        this.rawButton = false;
        this.dir = null;
        this.tapKey = null;
        this.tapTimer = null;
    }

    fit(w, h) {
        if (w === this.width && h === this.height) return;
        this.x = Math.min(w - 1, Math.round(this.x * w / this.width));
        this.y = Math.min(h - 1, Math.round(this.y * h / this.height));
        this.width = w;
        this.height = h;
        if (this.enabled && this.pointer) this.movePointer(0, 0);
    }

    enable(on) {
        if (this.enabled === on) return;
        this.releaseTap();
        this.setDirection(null);
        this.enabled = on;
        this.blockDir = this.rawDir;
        this.blockButton = this.rawButton;
        this.pressed = false;
        this.longPress = false;
        this.knob = null;
        if (on && this.pointer) this.movePointer(0, 0);
    }

    releaseTap() {
        clearTimeout(this.tapTimer);
        if (this.tapKey) this.send('key ' + this.tapKey + ' 0');
        this.tapKey = null;
    }

    tap(key) {
        this.releaseTap();
        this.send('key ' + key + ' 1');
        this.tapKey = key;
        this.tapTimer = setTimeout(() => this.releaseTap(), 90);
    }

    movePointer(dx, dy) {
        this.x = Math.max(0, Math.min(this.width - 1, this.x + dx));
        this.y = Math.max(0, Math.min(this.height - 1, this.y + dy));
        this.send('pointer ' + this.x + ' ' + this.y);
    }

    setDirection(dir) {
        if (this.dir === dir) return;
        if (this.dir && !this.pointer) this.send('key ' + this.dir + ' 0');
        this.dir = dir;
        if (!dir) return;
        if (this.pointer) {
            this.movePointer(5 * step[dir][0], 5 * step[dir][1]);
            this.repeatAt = Date.now() + 230;
        } else this.send('key ' + dir + ' 1');
    }

    tick(now) {
        if (!this.enabled || !this.pointer || !this.dir || now <= this.repeatAt) return;
        const distance = Math.max(1, Math.round(Math.min(100, now - this.repeatAt) * 0.45));
        this.repeatAt = now;
        this.movePointer(distance * step[this.dir][0], distance * step[this.dir][1]);
    }

    raw(packet) {
        if (!packet) return;
        this.rawDir = direction[packet.frontRotaryEncoderDeflection] || null;
        const button = packet.frontRotaryEncoderPushButton;
        this.rawButton = button === 1 || button === 2;
        if (!this.enabled) return;

        const pos = packet.frontRotaryEncoderOperation;
        if (Number.isInteger(pos) && pos >= 0 && pos <= 65535) {
            if (this.knob !== null) {
                // The counter wraps. Ignore jumps caused by a controller re-centre.
                const turns = ((pos - this.knob + 32768) & 65535) - 32768;
                if (turns && Math.abs(turns) <= 8 && this.pointer !== (turns > 0)) {
                    this.setDirection(null);
                    this.pointer = turns > 0;
                    if (this.pointer) this.movePointer(0, 0);
                }
            }
            this.knob = pos;
        } else this.knob = null;

        if (this.rawDir !== this.blockDir) this.blockDir = null;
        this.setDirection(this.blockDir ? null : this.rawDir);
        if (this.blockButton) {
            if (!this.rawButton) this.blockButton = false;
            return;
        }
        if (this.rawButton) {
            this.pressed = true;
            if (button === 2) this.longPress = true;
        } else {
            // Invalid/ineffective button reports cancel a gesture. Only a neutral release activates it.
            if (this.pressed && button === 0) {
                if (this.longPress) this.tap('Escape');
                else if (this.pointer) this.send('click ' + this.x + ' ' + this.y);
                else this.tap('Tab');       // Factorio's "confirm message" control
            }
            this.pressed = false;
            this.longPress = false;
        }
    }
}

module.exports = { Controls };

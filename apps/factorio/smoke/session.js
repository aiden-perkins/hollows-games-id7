'use strict';

// Drive an unpacked Store package with the pinned App Kit's PC head-unit stub.
// The socket below substitutes for renderd and inputgate. IMAGE and CCU cross
// the packaged renderer client. The game, display bridge and input backend run normally.
const fs = require('fs');
const path = require('path');
const net = require('net');
const readline = require('readline');
const EventEmitter = require('events');
const { execFileSync } = require('child_process');

if (process.argv.length < 4) {
    console.error('Usage: node smoke/session.js EXTRACTED_PACKAGE APP_DATA [IDRIVE7_APPS_GIT_CHECKOUT]');
    process.exit(2);
}
const startDir = process.cwd();
const pkg = fs.realpathSync(process.argv[2]);
const data = fs.realpathSync(process.argv[3]);
const checkout = path.resolve(process.argv[4] || path.join(__dirname, '../../../../idrive7-apps'));
const kitRev = '9b5e9cf8a49399939d51d3458fb29b6a3cec8346';
const stub = execFileSync('git', ['-C', checkout, 'show', kitRev + ':kit/tools/hu-stub.js']);
const { Canvas } = require(path.join(pkg, 'javascript/kit/canvas'));
const scratch = fs.mkdtempSync(path.join(data, '.factorio-smoke-'));
fs.writeFileSync(path.join(scratch, 'hu-stub.js'), stub);
fs.symlinkSync(pkg, path.join(scratch, 'source'));
const { headUnit } = require(path.join(scratch, 'hu-stub.js'));
// A relative socket also fits sockaddr_un when the workspace has a long path.
process.chdir(scratch);
process.env.MGU_RENDERD_SOCKET = './renderd.sock';
delete process.env.MGU_RENDERD_FILE;
process.env.FACTORIO_PYTHON = process.env.FACTORIO_PYTHON || 'python3';
process.on('exit', () => {
    process.chdir(startDir);
    for (const name of ['source', 'hu-stub.js', 'renderd.sock']) {
        try { fs.unlinkSync(path.join(scratch, name)); } catch (e) { if (e.code !== 'ENOENT') throw e; }
    }
    fs.rmdirSync(scratch);
});

const delay = (ms) => new Promise((ok) => setTimeout(ok, ms));
let hu, peer, latest, presented, pointer, grabbed = false, showing = false, frames = 0;
const placement = new Map();
let presentedFrame;
const layerProtocol = { ready: 0x4d520101, grab: 0x4d520002, ccu: 0x4d520103 };
let layer = false;
let seq = 0, knob = 1000, deflection = 0, pushed = 0;
const dirs = { north: 1, east: 4, south: 7, west: 10, neutral: 0 };
const enabled = {};
function send(type, payload) {
    if (!peer || peer.destroyed) return;
    const message = Buffer.alloc(8 + payload.length);
    message.writeUInt32LE(type, 0);
    message.writeUInt32LE(payload.length, 4);
    payload.copy(message, 8);
    peer.write(message);
}
function words(...values) {
    const b = Buffer.alloc(values.length * 4);
    values.forEach((v, i) => b.writeUInt32LE(v >>> 0, i * 4));
    return b;
}
function ccu(silent) {
    if (!grabbed || !showing) throw new Error('The simulated HMI owns the controller.');
    const b = Buffer.alloc(8);
    b[0] = seq++ & 255;
    b.writeUInt16BE(knob, 1);
    b[3] = pushed;
    b[4] = deflection;
    const type = layer ? layerProtocol.ccu : 105;
    send(type, b);
    if (!silent) console.log('CCU', type, b.toString('hex'));
}
function onMessage(type, p) {
    if (type === 1 || type === 2 || type === 3) placement.set(type, p);
    if (type === 1) {
        const hello = p.toString('ascii').replace(/\0+$/, '').split('\0');
        if (hello[0] !== 'factorio' || (hello.length > 1 && hello[1] !== 'proto=mgu-render/1')) throw new Error('Unexpected Factorio HELLO');
        layer = hello.length > 1;
        if (layer) send(layerProtocol.ready, words(1, 0, 3)); // touch and controller on the launcher
        send(101, words(1, 1920, 720, layer ? 1 : 0));
    }
    if (type === 3 || type === (layer ? layerProtocol.grab : 10)) {
        const on = Boolean(p.readUInt32LE(0));
        const held = showing && grabbed;
        if (type === 3) showing = on;
        else grabbed = on;
        if (!showing) latest = presented = pointer = null;
        if (held !== (showing && grabbed)) {
            console.log('Controller owner:', showing && grabbed ? 'Factorio' : 'HMI');
            if (showing && grabbed) { pushed = deflection = 0; ccu(false); }
        }
    }
    if (type === 9 && !layer) { // IMAGE in game, touch-region claim on the launcher
        const w = p.readUInt32LE(4), h = p.readUInt32LE(8);
        if (!w || !h || p.length !== 12 + w * h * 4) throw new Error('Bad IMAGE');
        latest = { id: p.readUInt32LE(0), w, h, rgba: p.slice(12), packet: p };
    }
    if (type === 7 && showing) {
        pointer = null;
        if (latest) {
            // Find the actual IMAGE operation. The following outline, if present, is the launcher's pointer.
            for (let i = 0; i + 28 <= p.length; i += 4) {
                if (p.readUInt32LE(i) !== 18 || p.readUInt32LE(i + 4) !== latest.id) continue;
                if (!presented) console.log('Presented first upstream IMAGE', latest.w, latest.h);
                presented = latest;
                presentedFrame = p;
                if (i + 60 <= p.length && p.readUInt32LE(i + 28) === 5) {
                    const scale = p.readFloatLE(i + 20) / latest.w;
                    pointer = [12, 16].map((off) => Math.round((p.readFloatLE(i + off + 20) + 8 - p.readFloatLE(i + off)) / scale));
                }
                break;
            }
        }
        frames++;
        const connection = peer;
        setTimeout(() => { if (peer === connection) send(102, words(frames, Date.now())); }, 16);
    }
}
const server = net.createServer((socket) => {
    peer = socket;
    layer = showing = grabbed = false;
    latest = presented = presentedFrame = pointer = null;
    placement.clear();
    let header = null;
    // Switching between the launcher and game closes the previous protocol's socket.
    socket.on('error', (error) => {
        if (error.code !== 'EPIPE' && error.code !== 'ECONNRESET') throw error;
        socket.destroy();
    });
    socket.on('readable', () => {
        for (;;) {
            header = header || socket.read(8);
            if (!header) return;
            const size = header.readUInt32LE(4);
            if (size > 16 * 1024 * 1024) throw new Error('Oversize renderd message');
            const payload = size ? socket.read(size) : Buffer.alloc(0);
            if (!payload) return;
            if (peer === socket) onMessage(header.readUInt32LE(0), payload);
            header = null;
        }
    });
    socket.on('close', () => {
        if (peer !== socket) return;
        peer = null;
        showing = grabbed = false;
        latest = presented = presentedFrame = pointer = null;
    });
});

function action(name) {
    if (enabled[name] === false) throw new Error(name + ' disabled');
    hu.ui.comp(name).emit('action', {});
}
function tilt(dir, silent) {
    if (!(dir in dirs)) throw new Error('Expected north/east/south/west/neutral');
    deflection = dirs[dir];
    ccu(silent);
}
async function point(x, y) {
    if (!pointer || !presented) throw new Error('Switch to pointer mode, then wait for a FRAME.');
    if (!Number.isInteger(x) || !Number.isInteger(y) || x < 0 || y < 0 || x >= presented.w || y >= presented.h) {
        throw new Error('Point needs a pixel inside the game image');
    }
    const from = pointer.slice();
    // Each short tilt nudge is five game pixels. Deliver real tilt/neutral pairs through the socket.
    for (const [axis, target, minus, plus] of [[0, x, 'west', 'east'], [1, y, 'north', 'south']]) {
        const count = Math.round((target - from[axis]) / 5);
        for (let n = 0; n < Math.abs(count); n++) {
            tilt(count > 0 ? plus : minus, true);
            tilt('neutral', true);
            if (n % 16 === 15) await delay(12);
        }
    }
    await delay(200);
    console.log('Pointer', pointer);
}
let focus = true;
const focusListeners = [];
async function command(line) {
    const [op, ...args] = line.trim().split(/\s+/);
    switch (op) {
    case '': return;
    case 'play': return action('BTN_PLAY');
    case 'end': return action('BTN_QUIT');
    case 'back': return hu.ui.close(hu.stack[hu.stack.length - 1]);
    case 'home': return hu.ui.home();
    case 'open': return hu.ui.open('MAIN');
    case 'focus':
        focus = args[0] === 'on';
        hu.display._syncVisible();       // Display's original onFocus handler predates the stub extension.
        hu.display._lost();
        focusListeners.forEach((f) => f('GAME', focus));
        return;
    case 'speed':
        hu.feed('de.bmw.infotainment.vehicle.Vehicle2', 'statusCarSpeed2', { speedVehicleCentreOfGravity: Number(args[0]) * 64 });
        return;
    case 'ccu': [knob, pushed, deflection] = args.map(Number); return ccu(false);
    case 'turn':
        if (!['left', 'right'].includes(args[0])) throw new Error('Expected left or right');
        knob = (knob + (args[0] === 'left' ? -1 : 1)) & 65535;
        return ccu(false);
    case 'tilt': return tilt(args[0], false);
    case 'hold': tilt(args[0], false); await delay(Number(args[1])); return tilt('neutral', false);
    case 'press':
        pushed = args[0] === 'long' ? 2 : 1;
        ccu(false); await delay(90); pushed = 0; return ccu(false);
    case 'point': return point(Number(args[0]), Number(args[1]));
    case 'wait': return delay(Number(args[0]));
    case 'snap': {
        if (!presented || !showing) throw new Error('No presented game IMAGE');
        const canvas = new Canvas(presented.w, presented.h);
        canvas.d.set(presented.rgba);
        const file = path.resolve(startDir, args.join(' '));
        fs.writeFileSync(file, canvas.png());
        console.log('Saved upstream IMAGE', file);
        return;
    }
    case 'wire': {
        if (!presented || !showing || !presentedFrame) throw new Error('No presented game frame');
        const file = path.resolve(startDir, args.join(' '));
        const packets = [];
        for (const [type, payload] of [[1, placement.get(1)], [2, placement.get(2)], [3, placement.get(3)],
                                       [9, presented.packet], [7, presentedFrame]]) {
            packets.push(words(type, payload.length), payload);
        }
        fs.writeFileSync(file, Buffer.concat(packets));
        console.log('Saved upstream renderd messages', file);
        return;
    }
    case 'status':
        console.log(JSON.stringify({ stack: hu.stack, owner: showing && grabbed ? 'Factorio' : 'HMI',
            showing, grabbed, focus, frames, pointer, enabled }));
        return;
    case 'exit': return stop();
    default: throw new Error('Unknown command: ' + op);
    }
}
let input, stopped = false, queue = Promise.resolve();
function stop() {
    if (stopped) return;
    stopped = true;
    hu.ctx.app.emit('shutdown');
    if (hu.display.gpu) hu.display.gpu.close();
    server.close();
    if (input) input.close();
}
server.listen(process.env.MGU_RENDERD_SOCKET, () => {
    hu = headUnit(scratch, { live: true, dataDir: data, image: async () => {} });
    hu.ctx.app = new EventEmitter();
    hu.ui.hasFocus = (name) => name !== 'GAME' || focus;
    hu.ui.onFocus = (fn) => focusListeners.push(fn);
    hu.ui.enabled = async (name, on) => { enabled[name] = on; };
    const kitText = hu.ui.text;
    hu.ui.text = (name, value) => { console.log(name, value); return kitText(name, value); };
    hu.on('screens', (stack) => console.log('HMI:', stack.join(' > ')));
    hu.start();
    input = readline.createInterface({ input: process.stdin });
    input.on('line', (line) => { queue = queue.then(() => { if (!stopped) return command(line); })
        .catch((e) => { console.error('Command failed:', e.message); process.exitCode = 1; }); });
    input.on('close', () => { queue.then(stop); });
    console.log('Commands: play | end | back | home | open | focus on/off | speed km/h | turn left/right | tilt north/east/south/west/neutral | hold direction ms | press [long] | point x y | ccu knob push tilt | wait ms | snap FILE.png | wire FILE.bin | status | exit');
});

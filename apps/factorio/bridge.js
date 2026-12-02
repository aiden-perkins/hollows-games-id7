'use strict';

const path = require('path');
const { spawn } = require('child_process');

const python = process.env.FACTORIO_PYTHON || '/var/opt/mgu-python/current/bin/python3';

class Bridge {
    constructor(dataDir, log, onFrame, onExit) {
        this.log = log;
        this.onFrame = onFrame;
        this.header = Buffer.alloc(12);
        this.headerBytes = 0;
        this.buffers = [null, null];
        this.back = 0;
        this.pending = false;
        this.stopping = false;
        this.exited = false;
        this.error = '';
        this.lastLine = '';
        const helper = path.join(__dirname, 'native', 'bridge.py');
        const child = this.child = spawn(python, [helper, dataDir], {
            cwd: dataDir, detached: true, stdio: ['pipe', 'pipe', 'pipe'],
        });
        child.stdin.on('error', (e) => {
            // EPIPE on a normal game exit is reported by the child's exit event.
            if (e.code !== 'EPIPE') this.fail('Factorio input pipe: ' + e.message);
        });
        child.stdout.on('data', (chunk) => this.read(chunk));
        child.stderr.setEncoding('utf8');
        let partial = '';
        child.stderr.on('data', (s) => {
            const lines = (partial + s).split('\n');
            partial = lines.pop().slice(-2000);
            lines.forEach((line) => {
                if (!line.trim()) return;
                this.lastLine = line.trim().slice(-1000);
                log.info('Factorio bridge: ' + this.lastLine);
            });
        });
        const finish = (code, signal, spawnError) => {
            if (this.exited) return;
            this.exited = true;
            clearTimeout(this.killTimer);
            // A crashed bridge can leave the game/display behind. They belong to this spawn's private group.
            this.signal('SIGKILL');
            const why = this.error || spawnError || (!this.stopping && (signal || code !== 0)
                ? 'Factorio bridge exited (' + (signal || code) + '). ' + (partial || this.lastLine) : '');
            onExit(why);
        };
        child.on('error', (e) => finish(null, null, 'Cannot start ' + python + ': ' + e.message));
        child.on('exit', (code, signal) => finish(code, signal, null));
    }

    signal(sig) {
        if (!this.child.pid) return;
        try { process.kill(-this.child.pid, sig); } catch (e) {
            if (e.code !== 'ESRCH') this.log.warn('Factorio cleanup: ' + e.message);
        }
    }

    send(command) {
        if (this.exited || this.stopping || this.child.stdin.destroyed) return;
        if (!this.child.stdin.write(command + '\n')) this.fail('Factorio stopped reading controller commands.');
    }

    requestFrame() {
        if (this.pending || this.stopping || this.exited) return;
        this.pending = true;
        this.send('frame');
    }

    read(chunk) {
        if (this.stopping || this.exited) return;
        if (!this.pending) return this.fail('Unexpected Factorio frame without a request.');
        let start = 0;
        if (this.headerBytes < 12) {
            const n = Math.min(chunk.length, 12 - this.headerBytes);
            chunk.copy(this.header, this.headerBytes, 0, n);
            this.headerBytes += n;
            start = n;
            if (this.headerBytes < 12) return;
            this.width = this.header.readUInt32LE(4);
            this.height = this.header.readUInt32LE(8);
            if (this.header.toString('ascii', 0, 4) !== 'FRG1' ||
                !this.width || this.width > 1280 || !this.height || this.height > 720) {
                return this.fail('Invalid Factorio frame header.');
            }
            const bytes = this.width * this.height * 4;
            if (!this.buffers[this.back] || this.buffers[this.back].length !== bytes) {
                this.buffers[this.back] = Buffer.allocUnsafe(bytes);
            }
            this.pixelBytes = 0;
        }
        const buffer = this.buffers[this.back];
        if (chunk.length - start > buffer.length - this.pixelBytes) return this.fail('Extra bytes in Factorio frame.');
        this.pixelBytes += chunk.copy(buffer, this.pixelBytes, start);
        if (this.pixelBytes !== buffer.length) return;
        this.pending = false;
        this.headerBytes = 0;
        this.back ^= 1;
        this.onFrame(this.width, this.height, buffer);
    }

    fail(message) {
        if (this.stopping || this.exited) return;
        this.error = message;
        this.log.warn(message);
        this.stop();
        this.signal('SIGTERM');
    }

    stop() {
        if (this.stopping || this.exited) return;
        this.stopping = true;
        if (!this.child.stdin.destroyed) this.child.stdin.end('reset\nquit\n');
        // The bridge normally reaps its children on quit / EOF. Bound teardown even if a display call hangs.
        this.killTimer = setTimeout(() => {
            this.signal('SIGCONT');
            this.signal('SIGTERM');
            this.killTimer = setTimeout(() => this.signal('SIGKILL'), 1500);
        }, 4000);
    }
}

module.exports = { Bridge, python };

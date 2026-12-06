'use strict';

const { fork } = require('child_process');
const path = require('path');

function downloadDemo(dataDir, status, done) {
    // Exit the TLS/HTTP process before Play so its buffers cannot compete with Wube's sprite loader.
    const worker = fork(path.join(__dirname, 'fetch_demo.js'), [dataDir], { cwd: dataDir, execArgv: [] });
    let failure = '', cancelled = false;
    worker.on('message', (message) => {
        if (message.error) failure = message.error;
        if (!cancelled && message.status) status(message.status);
    });
    worker.on('error', (error) => { failure = 'Cannot start the Wube downloader: ' + error.message; });
    worker.once('close', (code) => {
        done(cancelled ? 'Download cancelled.' : failure || (code === 0 ? '' : 'Download interrupted.'));
    });
    return { cancel() { cancelled = true; worker.kill(); } };
}

module.exports = { downloadDemo };

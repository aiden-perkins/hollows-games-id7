'use strict';

const fs = require('fs');
const path = require('path');
const dns = require('dns');
const https = require('https');
const readline = require('readline');
const { URL } = require('url');
const { spawn } = require('child_process');
const { python } = require('./bridge');

const WUBE = 'https://www.factorio.com/get-download/1.1.110/demo/linux64';
const ROOTS = '/var/opt/mgu-python/current/ssl/cacert.pem';

function uplinkLookup(dataDir) {
    let lease;
    try {
        lease = JSON.parse(fs.readFileSync(path.join(dataDir, 'uplink.json'), 'utf8'));
    } catch (error) {
        // The PC smoke session uses the workstation resolver. The MGU supplies DNS per app.
        if (error.code === 'ENOENT' && !dataDir.startsWith('/var/opt/public/oap/') &&
            !fs.existsSync('/run/mgu-uplink')) return undefined;
        throw new Error('Connect the MGU Store to the internet and retry.');
    }
    if (!Array.isArray(lease.dns) || !lease.dns.length) throw new Error('The Store uplink has no DNS server.');
    const resolver = new dns.Resolver();
    resolver.setServers(lease.dns);
    return (host, options, callback) => resolver.resolve4(host, (err, addresses) => {
        if (err || !addresses.length) callback(err || new Error('Wube DNS lookup returned no address.'));
        else callback(null, addresses[0], 4);
    });
}

function responseFor(job, url, lookup, ca) {
    return new Promise((resolve, reject) => {
        if (url.protocol !== 'https:' || url.username || url.password) {
            reject(new Error('Wube returned an invalid HTTPS redirect.'));
            return;
        }
        const request = job.request = https.get({
            hostname: url.hostname, port: url.port || 443, path: url.pathname + url.search,
            lookup, ca, agent: false,
            headers: { Range: 'bytes=' + job.received + '-', 'Accept-Encoding': 'identity', 'User-Agent': 'Hollows-Factorio' },
        });
        const deadline = setTimeout(() => request.destroy(new Error('Connection to Wube timed out.')), 30000);
        request.setTimeout(60000, () => request.destroy(new Error('Download from Wube timed out.')));
        request.once('response', (response) => { clearTimeout(deadline); resolve(response); });
        request.once('error', (error) => { clearTimeout(deadline); reject(error); });
        request.once('close', () => { clearTimeout(deadline); reject(new Error('Connection to Wube closed.')); });
    });
}

async function openArchive(job, dataDir, ca) {
    const lookup = uplinkLookup(dataDir);
    let url = new URL(WUBE);
    for (let n = 0; n <= 8; n++) {
        if (job.closed) throw new Error('Download cancelled.');
        const response = await responseFor(job, url, lookup, ca);
        if (![301, 302, 303, 307, 308].includes(response.statusCode)) return response;
        response.destroy();
        if (!response.headers.location) throw new Error('Wube sent a redirect without a destination.');
        url = new URL(response.headers.location, url);
    }
    throw new Error('Too many redirects downloading from Wube.');
}

function copyResponse(job, response, output, size, status) {
    const offset = job.received;
    const match = /^bytes (\d+)-(\d+)\/(\d+)$/.exec(response.headers['content-range'] || '');
    const end = match ? Number(match[2]) + 1 : size;
    const valid = response.statusCode === 206 ? match && Number(match[1]) === offset &&
        Number(match[3]) === size && end > offset && end <= size : response.statusCode === 200 && offset === 0;
    const length = response.headers['content-length'], encoding = response.headers['content-encoding'];
    if (!valid || (length !== undefined && Number(length) !== end - offset) || (encoding && encoding !== 'identity')) {
        throw new Error('Unexpected response from Wube (HTTP ' + response.statusCode + ').');
    }
    return new Promise((resolve, reject) => {
        response.on('data', (chunk) => {
            job.received += chunk.length;
            if (job.received > end) {
                response.destroy(new Error('Wube sent more data than expected.'));
                return;
            }
            const percent = Math.floor(100 * job.received / size);
            if (percent !== job.percent) {
                job.percent = percent;
                status('Downloading Factorio from Wube: ' + percent + '% of 1.41 GB');
            }
        });
        response.once('end', () => job.received === end ? resolve() : reject(new Error('Incomplete Wube download.')));
        response.once('error', reject);
        response.once('aborted', () => reject(new Error('Download from Wube was interrupted.')));
        response.once('close', () => reject(new Error('Download connection closed.')));
        response.pipe(output, { end: false });
    });
}

async function transfer(job, dataDir, output, size, status) {
    const ca = fs.existsSync(ROOTS) ? fs.readFileSync(ROOTS) : undefined;
    let failures = 0;
    while (!job.closed && job.received < size) {
        let response;
        try {
            response = await openArchive(job, dataDir, ca);
            await copyResponse(job, response, output, size, status);
        } catch (error) {
            if (job.closed) return;
            if (++failures > 2 || job.received >= size) throw error;
            status('Reconnecting to Wube at ' + Math.max(0, job.percent) + '%…');
            await new Promise((resolve) => setTimeout(resolve, failures * 1000));
        } finally {
            if (response) { response.unpipe(output); response.destroy(); }
            if (job.request) { job.request.destroy(); job.request = null; }
        }
    }
    if (!job.closed) { status('Verifying the downloaded demo…'); output.end(); }
}

function downloadDemo(dataDir) {
    function status(message) {
        if (process.connected) process.send({ status: message }, () => {});
    }
    const child = spawn(python, [path.join(__dirname, 'import_game.py'), '--stdin', dataDir], {
        cwd: dataDir, stdio: ['pipe', 'pipe', 'pipe'],
    });
    const job = { request: null, received: 0, percent: -1, closed: false };
    let failure = '', detail = '';
    function stop(reason) {
        if (job.closed) return;
        job.closed = true;
        failure = reason;
        if (job.request) job.request.destroy();
        child.stdin.destroy();
        child.kill();
    }
    const lines = readline.createInterface({ input: child.stdout });
    lines.on('line', (line) => {
        const ready = /^READY (\d+)$/.exec(line);
        if (ready && !job.closed) {
            transfer(job, dataDir, child.stdin, Number(ready[1]), status).catch((e) => stop(e.message));
        }
    });
    child.stderr.setEncoding('utf8');
    child.stderr.on('data', (s) => { detail = (detail + s).slice(-500); });
    child.stdin.on('error', (e) => { if (e.code !== 'EPIPE') stop(e.message); });
    child.on('error', (e) => { failure = 'Cannot start the game installer: ' + e.message; });
    child.once('close', (code) => {
        job.closed = true;
        if (job.request) job.request.destroy();
        const error = failure || (code === 0 ? '' : detail.trim() || 'Game installation was interrupted.');
        if (error) process.exitCode = 1;
        if (process.connected) {
            process.send({ error }, () => { if (process.connected) process.disconnect(); });
        }
    });
    process.once('SIGTERM', () => stop('Download cancelled.'));
    process.once('disconnect', () => stop('Download interrupted.'));
}

downloadDemo(process.argv[2]);

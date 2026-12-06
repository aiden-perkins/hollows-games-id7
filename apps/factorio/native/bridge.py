#!/usr/bin/env python3
"""Own one private display and Wube client. stdin is the App Kit session, stdout is RGBA frames."""
import contextlib
import ctypes as C
import fcntl
import os
from pathlib import Path
import re
import resource
import select
import signal
import struct
import subprocess
import sys
import tempfile


WIDTH, HEIGHT = 1280, 720
NATIVE = Path(__file__).resolve().parent
sys.path.insert(0, str(NATIVE.parent))
from cache_seed import ready as seed_ready

GAME = 'factorio-demo-1.1.110'
KEYS = {'w', 'a', 's', 'd', 'Return', 'e', 'Escape', 'Tab', 'space'}
FRAME_HEADER = struct.pack('<4sII', b'FRG1', WIDTH, HEIGHT)


def report(message):
    print(message, file=sys.stderr, flush=True)


def bind(library, name, result, *args):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = args
    return function


class XImage(C.Structure):
    # Prefix of Xlib's XImage, through the TrueColor masks, on the target LP64 ABI.
    _fields_ = [
        ('width', C.c_int), ('height', C.c_int), ('xoffset', C.c_int), ('format', C.c_int),
        ('data', C.c_void_p), ('byte_order', C.c_int), ('bitmap_unit', C.c_int),
        ('bitmap_bit_order', C.c_int), ('bitmap_pad', C.c_int), ('depth', C.c_int),
        ('bytes_per_line', C.c_int), ('bits_per_pixel', C.c_int), ('red_mask', C.c_ulong),
        ('green_mask', C.c_ulong), ('blue_mask', C.c_ulong),
    ]


class Display:
    def __init__(self, name):
        libs = {lib: C.CDLL(str(NATIVE / 'lib' / lib))
                for lib in (NATIVE / 'x11-preload.txt').read_text().splitlines()}
        x, xt = libs['libX11.so.6'], libs['libXtst.so.6']
        ptr, integer, word, uint = C.c_void_p, C.c_int, C.c_ulong, C.c_uint
        self.get_image = bind(x, 'XGetImage', C.POINTER(XImage), ptr, word, integer, integer,
                              uint, uint, word, integer)
        self.destroy_image = bind(x, 'XDestroyImage', integer, C.POINTER(XImage))
        self.keycode = bind(x, 'XKeysymToKeycode', C.c_ubyte, ptr, word)
        self.keysym = bind(x, 'XStringToKeysym', word, C.c_char_p)
        self.send_key = bind(xt, 'XTestFakeKeyEvent', integer, ptr, uint, integer, word)
        self.send_button = bind(xt, 'XTestFakeButtonEvent', integer, ptr, uint, integer, word)
        self.send_motion = bind(xt, 'XTestFakeMotionEvent', integer, ptr, integer, integer, integer, word)
        self.sync = bind(x, 'XSync', integer, ptr, integer)
        self.query_keys = bind(x, 'XQueryKeymap', integer, ptr, C.POINTER(C.c_ubyte))
        self.close_display = bind(x, 'XCloseDisplay', integer, ptr)
        self.dpy = bind(x, 'XOpenDisplay', ptr, C.c_char_p)(name.encode('ascii'))
        if not self.dpy:
            raise RuntimeError(f'Cannot open private X display {name}')
        self.root = bind(x, 'XDefaultRootWindow', word, ptr)(self.dpy)
        query = bind(xt, 'XTestQueryExtension', integer, ptr, *[C.POINTER(integer)] * 4)
        if not query(self.dpy, *[C.byref(integer()) for _ in range(4)]):
            raise RuntimeError('Private X server lacks XTEST')
        self.held = set()
        self.pointer(WIDTH // 2, HEIGHT // 2)

    def key(self, name, down):
        if name not in KEYS or down == (name in self.held):
            return
        code = self.keycode(self.dpy, self.keysym(name.encode('ascii')))
        if not code:
            raise RuntimeError(f'XKB has no keycode for {name}')
        self.send_key(self.dpy, code, down, 0)
        self.sync(self.dpy, 0)
        if down:
            self.held.add(name)
        else:
            self.held.remove(name)
        if os.environ.get('FACTORIO_TRACE_INPUT') == '1':
            keys = (C.c_ubyte * 32)()
            self.query_keys(self.dpy, keys)
            pressed = (keys[code // 8] >> (code % 8)) & 1
            report(f'XTEST {name} keycode={code} down={int(down)} XQueryKeymap={pressed}')

    def release(self):
        for key in list(self.held):
            self.key(key, False)

    def pointer(self, x, y):
        self.send_motion(self.dpy, 0, max(0, min(WIDTH - 1, x)), max(0, min(HEIGHT - 1, y)), 0)
        self.sync(self.dpy, 0)

    def click(self):
        self.send_button(self.dpy, 1, 1, 0)
        self.send_button(self.dpy, 1, 0, 20)
        self.sync(self.dpy, 0)

    def frame(self):
        # Our Xvfb has a fixed 24-bit TrueColor root. XGetImage excludes the sprite cursor.
        image = self.get_image(self.dpy, self.root, 0, 0, WIDTH, HEIGHT, C.c_ulong(-1).value, 2)
        if not image:
            raise RuntimeError('XGetImage failed')
        try:
            i = image.contents
            if ((i.width, i.height, i.bytes_per_line, i.bits_per_pixel, i.byte_order) !=
                    (WIDTH, HEIGHT, WIDTH * 4, 32, 0) or
                    (i.red_mask, i.green_mask, i.blue_mask) != (0xff0000, 0xff00, 0xff)):
                raise RuntimeError('Unexpected Xvfb TrueColor pixel layout')
            pixels = C.string_at(i.data, HEIGHT * i.bytes_per_line)
        finally:
            self.destroy_image(image)
        rgba = bytearray(pixels)
        rgba[0::4], rgba[2::4] = pixels[2::4], pixels[0::4]
        rgba[3::4] = b'\xff' * (WIDTH * HEIGHT)
        sys.stdout.buffer.write(FRAME_HEADER)
        sys.stdout.buffer.write(rgba)
        sys.stdout.buffer.flush()

    def close(self):
        self.close_display(self.dpy)


def write_cookie(path):
    # FamilyWild and an empty display number let Xvfb choose a free display atomically.
    # The private cookie is shared only with the two clients of this X server.
    fields = (b'', b'', b'MIT-MAGIC-COOKIE-1', os.urandom(16))
    path.write_bytes(struct.pack('!H', 65535) +
                     b''.join(struct.pack('!H', len(field)) + field for field in fields))
    path.chmod(0o600)


def game_config(state, game, prepared_cache):
    path = state / 'config.ini'
    original = path.read_text(encoding='utf-8') if path.exists() else None
    content = original
    if content is None:
        content = (f'; version=10\n[path]\nread-data={game / "data"}\nwrite-data={state}\n'
                   '[general]\nlocale=en\n[graphics]\nfull-screen=false\n'
                   'max-threads=2\nmax-sprite-loading-threads=1\n'
                   'show-game-simulations-in-background=false\n')
    # Wube builds its own cache on a fresh download and reuses earlier imported caches.
    graphics = re.search(r'(?ms)^\[graphics\][ \t]*\n(.*?)(?=^\[|\Z)', content)
    options = 'cache-sprite-atlas=true\ncompress-sprite-atlas-cache=true\n'
    if not prepared_cache:
        # A low-memory atlas is about 48 MB. Keep existing user-selected settings.
        defaults = {'graphics-quality': 'normal', 'texture-streaming': 'true',
                    'video-memory-usage': 'low', 'texture-compression-level': 'low-quality',
                    'full-color-depth': 'false', 'streamed-atlas-physical-vram-size': '32',
                    'high-quality-animations': 'false', 'high-quality-shadows': 'false',
                    'high-quality-terrain': 'false', 'gpu-accelerated-compression': 'false',
                    'gpu-accelerated-mipmap-compression': 'false'}
        for key, value in defaults.items():
            if not graphics or not re.search(r'(?m)^[ \t]*' + key + r'[ \t]*=', graphics[1]):
                options += f'{key}={value}\n'
    if graphics:
        rest = re.sub(r'(?m)^[ \t]*(?:cache-sprite-atlas|compress-sprite-atlas-cache)[ \t]*=.*\n?',
                      '', graphics[1])
        content = content[:graphics.start(1)] + options + rest + content[graphics.end(1):]
    else:
        content += '\n[graphics]\n' + options
    if content != original:
        temporary = path.with_suffix('.new')
        temporary.write_text(content, encoding='utf-8')
        temporary.replace(path)
    return path


def end_process(process, timeout):
    if process.poll() is not None:
        return
    process.send_signal(signal.SIGCONT)  # It may be parked.
    process.terminate()
    try:
        process.wait(timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def dispatch(display, game, startup_log):
    incoming = bytearray()
    paused = ready = pending_frame = False
    marker = b'Factorio initialised'
    tail = b''
    while game.poll() is None:
        # Building the atlas needs the memory otherwise occupied by X readback,
        # RGBA buffers and renderer uploads. Keep handling BACK and teardown.
        if not ready:
            output = tail + startup_log.read(65536)
            ready = marker in output
            tail = output[-len(marker):]
        if ready and pending_frame and not paused:
            display.frame()
            pending_frame = False
        if not select.select([0], [], [], 0.1)[0]:
            continue
        data = os.read(0, 4096)
        if not data:  # A launcher that died also relinquishes this game and display.
            return
        incoming.extend(data)
        while b'\n' in incoming:
            line, _, remaining = incoming.partition(b'\n')
            incoming = bytearray(remaining)
            cmd = line.decode('ascii').split()
            if cmd == ['quit']:
                return
            if cmd == ['reset']:
                display.release()
            elif cmd == ['pause'] and not paused:
                display.release()
                game.send_signal(signal.SIGSTOP)
                paused = True
            elif cmd == ['resume'] and paused:
                game.send_signal(signal.SIGCONT)
                paused = False
            elif cmd == ['frame']:
                pending_frame = True
            elif not paused and ready:
                if len(cmd) == 3 and cmd[0] == 'key' and cmd[2] in ('0', '1'):
                    display.key(cmd[1], cmd[2] == '1')
                elif cmd and cmd[0] in ('click', 'pointer'):
                    if len(cmd) == 3:
                        display.pointer(int(cmd[1]), int(cmd[2]))
                    if cmd[0] == 'click':
                        display.click()
        if len(incoming) > 1024:
            raise ValueError('Unterminated input command')
    if game.returncode:
        raise RuntimeError(f'Factorio exited with status {game.returncode}. See game/factorio-current.log.')
    report('Factorio exited normally')


def protect_child(parent):
    # Linux also kills the native children if an I/O error or SIGKILL takes the bridge away.
    libc = C.CDLL(None, use_errno=True)
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent:
        os._exit(1)


def serve(data):
    game = data / GAME
    binary = game / 'bin/x64/factorio'
    if not binary.is_file():
        raise RuntimeError('Download the Factorio 1.1.110 demo from the launcher first.')
    loader = next((path for path in ('/lib/ld-linux-x86-64.so.2', '/lib64/ld-linux-x86-64.so.2')
                   if Path(path).is_file()), None)
    if not loader:
        raise RuntimeError('Cannot locate the x86-64 glibc loader.')
    state = data / 'game'
    state.mkdir(mode=0o700, exist_ok=True)
    xkb = NATIVE / 'share/X11/xkb'
    env = dict(os.environ, LD_LIBRARY_PATH=str(NATIVE / 'lib'), LIBGL_DRIVERS_PATH=str(NATIVE / 'lib/dri'),
               LIBGL_ALWAYS_SOFTWARE='1', LP_NUM_THREADS='2', GALLIUM_DRIVER='llvmpipe',
               MALLOC_ARENA_MAX='1', MALLOC_TRIM_THRESHOLD_='65536',
               SDL_VIDEODRIVER='x11', HOME=str(state), XDG_CACHE_HOME=str(state / 'cache'),
               MESA_SHADER_CACHE_DISABLE='true', MESA_GLSL_CACHE_DISABLE='true')
    env.pop('WAYLAND_DISPLAY', None)
    env.pop('DISPLAY', None)
    _, core_limit = resource.getrlimit(resource.RLIMIT_CORE)
    core_limit = 1 if core_limit == resource.RLIM_INFINITY else min(core_limit, 1)
    resource.setrlimit(resource.RLIMIT_CORE, (core_limit, core_limit))
    parent = os.getpid()
    child_opts = {'stdin': subprocess.DEVNULL, 'preexec_fn': lambda: protect_child(parent)}
    with (state / '.bridge.lock').open('a') as lock, contextlib.ExitStack() as stack:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('A Factorio session is already open.') from None
        # Older installations can reuse an already verified cache for Wube's original preset.
        prepared_cache = os.environ.get('FACTORIO_PREWARM') == '1' or seed_ready(state)
        config = game_config(state, game, prepared_cache)
        if not prepared_cache:
            env['LP_NUM_THREADS'] = '1'
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='display-', dir=state)))
        auth = tmp / 'auth'
        write_cookie(auth)
        env.update(XAUTHORITY=str(auth), XDG_RUNTIME_DIR=str(tmp))
        xvfb_log = stack.enter_context((state / 'xvfb.log').open('wb'))
        xvfb = subprocess.Popen([loader, str(NATIVE / 'bin/Xvfb'), '-displayfd', '1', '-screen', '0',
                                 f'{WIDTH}x{HEIGHT}x24', '-auth', str(auth), '-nolisten', 'tcp',
                                 '-noreset', '-xkbdir', '.', '-fp', 'built-ins'],
                                env=dict(env, FX_LD=loader, FX_KB=str(NATIVE / 'bin/xkbcomp')),
                                cwd=xkb, stdout=subprocess.PIPE, stderr=xvfb_log, **child_opts)
        stack.callback(end_process, xvfb, 1)
        if not select.select([xvfb.stdout], [], [], 60)[0]:
            raise RuntimeError('Timed out starting private Xvfb. See game/xvfb.log.')
        number = xvfb.stdout.readline(16).strip()
        xvfb.stdout.close()
        if not number.isdigit():
            raise RuntimeError('Private Xvfb did not start. See game/xvfb.log.')
        name = ':' + number.decode('ascii')
        os.environ['XAUTHORITY'] = str(auth)
        display = Display(name)
        stack.callback(display.close)
        texture_args = ['--force-graphics-preset', 'very-low'] if prepared_cache else ['--max-texture-size', '2048']
        args = [loader, str(binary), '--executable-path', str(binary), '--config', str(config),
                '--window-size', f'{WIDTH}x{HEIGHT}', *texture_args,
                '--low-vram', '--single-thread-loading', '--disable-audio', '--nogamepad']
        game_log = stack.enter_context((state / 'client-console.log').open('wb'))
        # Return unused sprite-loading allocations promptly on the shared OAP memory budget.
        client_env = dict(env, DISPLAY=name, LD_PRELOAD=str(NATIVE / 'lib/libjemalloc.so.1'),
                          MALLOC_CONF='narenas:1,lg_dirty_mult:8,tcache:false')
        client = subprocess.Popen(args, env=client_env, cwd=state,
                                  stdout=game_log, stderr=subprocess.STDOUT, **child_opts)
        stack.callback(end_process, client, 2)
        report(f'Private Xvfb {name} / GLX llvmpipe / XTEST; Factorio PID {client.pid}')
        try:
            with (state / 'client-console.log').open('rb') as startup_log:
                dispatch(display, client, startup_log)
        finally:
            display.release()


def terminate(signum, frame):
    raise SystemExit(0)


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, terminate)
    try:
        serve(Path(sys.argv[1]).resolve())
    except (OSError, ValueError, RuntimeError) as error:
        report(str(error))
        sys.exit(1)

#!/usr/bin/env python3
"""RecompLauncher's setup step ("prepare" in recomplauncher.json): builds a game from the player's ROMs without a window.

    python tools/prepare.py --rom=golgo13:<zip>      # the launcher has already copied the ROM set into roms/

It runs tools/setup.py, as the in-app build screen does, and adds what the launcher needs:
  - `progress <0-1> <text>` lines, and the reason in plain words, last, when something is missing or fails;
  - "Already built" when the program holds the game and nothing it is made from has changed (the step runs again after every release);
  - whatever a cancelled run left half made is removed first (work/prepare.json lists it);
  - golgo13-ready.txt in the launcher's data folder once the program is built.
"""
import os, sys, re, json, glob, shutil, hashlib, argparse, subprocess, tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
WIN = os.name == 'nt'
EXE = 'build/golgo13.exe' if WIN else 'build-linux/golgo13'
STATE = 'work/prepare.json'
GAMES = {   # id -> what setup.py makes from its ROMs (the ROM regions first)
    'golgo13': ('work/regions', 'generated', 'generated_h8'),
    'g13knd': ('work/g13knd', 'generated_g13knd', 'generated_h8_g13knd'),
    'g13jnr': ('work/g13jnr', 'generated_g13jnr'),
}
RECOMPILER = ('tools/recomp_mips', 'tools/recomp_h8', 'tools/jnr', 'tools/gamecfg.py')                             # a change here: generate the game code again
TEXTS = ('tools/translation',)                                                                                      # with the translation texts: build the translation again
PROGRAM = ('runtime', 'CMakeLists.txt', 'tools/build', 'tools/appimage', 'tools/setup_sdl3.py')                    # a change here: compile everything again
STEPS = {1: (0.05, 'Getting the build ready'), 2: (0.08, 'Preparing the program'), 3: (0.12, 'Turning your ROMs into game code (a few minutes)'),
         4: (0.5, 'Compiling the game (the longest step, several minutes)'),
         5: (0.75, 'Building the translation (a few minutes)')}
AGAIN = 'Then press Set Up again.'

def path(p): return os.path.join(ROOT, p)
def progress(p, text): print('progress %.2f %s' % (p, text), flush=True)
def done_file(): return os.path.join(os.environ.get('RECOMPLAUNCHER_DATA') or path('work'), 'golgo13-ready.txt')

def digest(names, extra=''):
    """One hash of the content of these files and folders."""
    h = hashlib.sha256(extra.encode('utf-8', 'surrogateescape'))
    for n in names:
        found = [path(n)] if os.path.isfile(path(n)) else sorted(f for f in glob.glob(path(n) + '/**', recursive=True) if os.path.isfile(f) and '__pycache__' not in f)
        for f in found: h.update(os.path.relpath(f, ROOT).replace(os.sep, '/').encode('utf-8', 'surrogateescape')); h.update(open(f, 'rb').read())
    return h.hexdigest()

def texts():
    return digest(TEXTS + tuple(sorted(os.path.relpath(f, ROOT) for f in glob.glob(path('translations') + '/**/*.json', recursive=True))))

def load():
    try: return json.load(open(path(STATE), encoding='utf-8'))
    except (OSError, ValueError): return {}
def save(st):
    os.makedirs(path('work'), exist_ok=True)
    with open(path(STATE) + '.new', 'w', encoding='utf-8') as f: json.dump(st, f, indent=1)
    os.replace(path(STATE) + '.new', path(STATE))
def remove(p):
    if os.path.isdir(path(p)): shutil.rmtree(path(p))
    elif os.path.exists(path(p)): os.remove(path(p))

def missing_tools():
    """What this PC lacks for the build: lines for the player, none when it's all there."""
    if os.environ.get('GOLGO13_BUNDLED'): return []                 # AppImage: everything is inside
    if WIN:
        if subprocess.run([sys.executable, 'tools/build/build.py', '--check'], cwd=ROOT, capture_output=True).returncode == 0: return []
        return ['Missing: the Visual Studio Build Tools. The game is built on your PC from your own ROMs, and the build needs their C++ compiler.',
                'Install them with "Desktop development with C++" ticked: https://visualstudio.microsoft.com/visual-cpp-build-tools/', AGAIN]
    lacks = [] if shutil.which('cmake') else ['CMake']
    if not any(shutil.which(c) for c in (os.environ.get('CC') or 'cc', 'gcc', 'clang')): lacks.append('a C compiler (gcc)')
    return ['Missing: %s. The game is built on your PC from your own ROMs, and the build needs it.' % ' and '.join(lacks), "Install it with your system's package manager.", AGAIN] if lacks else []

def check_roms(gid):
    """The program itself checks the ROM set (names, sizes, CRC32) while it writes the regions setup.py reads. Returns what's wrong, '' when it's good."""
    tmp = tempfile.mkdtemp() if gid == 'g13jnr' else ''             # game 3: only the check, its regions come from tools/jnr/prepare.py
    r = subprocess.run([path(EXE), '--headless', '--game', gid, '--dump-regions', tmp or path(GAMES[gid][0])], cwd=ROOT, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if tmp: shutil.rmtree(tmp, ignore_errors=True)
    if r.returncode == 0: return ''
    said = [l for l in r.stderr.splitlines() if l.strip()]
    return said[-1].split('failed: ')[-1] if said else 'the program stopped with code %d' % r.returncode

def setup(gids, on_step):
    """Runs tools/setup.py for these games, passing on what it prints. Returns its exit code."""
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1', PIP_NO_CACHE_DIR='1', VSCMD_SKIP_SENDTELEMETRY='1',      # nothing is written outside the game's folder
               SDL_VIDEO_DRIVER='dummy')                                                                                            # and no window
    p = subprocess.Popen([sys.executable, 'tools/setup.py', '--games', ','.join(gids)], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    step = 0
    for raw in p.stdout:
        line = raw.decode('utf-8', 'replace').rstrip()
        head = re.match(r'=== (\d)/\d ', line); ninja = re.match(r'\[(\d+)/(\d+)\] ', line); scene = re.match(r'  \[(\d+)/(\d+)\] ', line)
        if head and int(head[1]) in STEPS: step = int(head[1]); on_step(step); progress(*STEPS[step])
        elif ninja and step == 4: progress(0.5 + 0.25 * int(ninja[1]) / int(ninja[2]), STEPS[4][1])
        elif scene and step == 5: progress(0.75 + 0.23 * int(scene[1]) / int(scene[2]), STEPS[5][1])
        elif line: print(line, flush=True)
    return p.wait()

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--prepare', action='store_true', help='accepted and ignored (AppRun starts this script when it sees it)')
    ap.add_argument('--rom', action='append', default=[], metavar='ID:ZIP', help='a game to build (default: every ROM set found in roms/)'); a = ap.parse_args()
    sys.stdout.reconfigure(encoding='utf-8')
    gids = [r.split(':')[0] for r in a.rom] or [g for g in GAMES if any(os.path.exists(path('roms/' + n)) for n in (g + '.zip', g))]
    if not gids or any(g not in GAMES for g in gids): print('No ROM set to build from. Put golgo13.zip, g13knd.zip or g13jnr.zip in the roms folder.'); return 1

    st = load(); recompiler = digest(RECOMPILER); program = digest(PROGRAM, '' if WIN else ROOT)     # (a CMake build folder doesn't survive a move)
    for p in st.pop('unfinished', []): remove(p)                                                   # an earlier run was cancelled or failed
    save(st)
    generated = st.setdefault('generated', {})                                                      # id -> the recompiler that made its code
    built = st.get('built', {})
    if (os.path.exists(done_file()) and os.path.exists(path(EXE)) and built.get('program') == program and built.get('exe') == digest([EXE])
            and built.get('texts') == texts()
            and all(built['games'].get(g) == recompiler for g in gids)): progress(1, 'Already built'); return 0

    lines = missing_tools()
    if lines: print('\n'.join(lines), flush=True); return 1

    for g, dirs in GAMES.items():                                                                   # code from another release's recompiler; the other games come back with their own setup
        if generated.get(g) != recompiler:
            generated.pop(g, None)
            for d in dirs: remove(d)
    if st.get('objects') != program:
        for f in ['build/obj'] if WIN else ['build-linux/' + n for n in (os.listdir(path('build-linux')) if os.path.isdir(path('build-linux')) else []) if n != 'golgo13']: remove(f)
        st['objects'] = program
    if not os.environ.get('GOLGO13_BUNDLED') and os.path.isdir(path('.venv')):                      # its Python was updated or removed since: made again
        try: ok = subprocess.run([path('.venv/Scripts/python.exe' if WIN else '.venv/bin/python'), '-m', 'pip', '--version'], capture_output=True).returncode == 0
        except OSError: ok = False
        if not ok: remove('.venv')
    todo = [g for g in gids if g not in generated]
    st['unfinished'] = [p for p in ['.venv', EXE] + [d for g in todo for d in GAMES[g]] if not os.path.exists(path(p))]; save(st)

    for g in todo:
        if not os.path.exists(path(EXE)): break
        progress(0.02, 'Checking your ROMs')
        why = check_roms(g)
        if why: print(('%s: %s.' if why.startswith(('cannot write', 'out of memory', 'the program')) else 'wrong-input %s This ROM set does not work: %s.') % (g, why), flush=True); return 1

    reached = [0]
    def on_step(n):
        reached[0] = n
        if n == 2 and not os.path.exists(path(EXE)) or n == 4:                                      # the program is written now
            if n == 4: generated.update((g, recompiler) for g in todo)
            st['unfinished'] = [EXE] if n == 4 else st['unfinished']; st.pop('built', None); save(st)
            if os.path.exists(done_file()): os.remove(done_file())
    if setup(gids, on_step):
        if reached[0] == 4 and todo:                                                                # their new code doesn't compile: it must not stop the other games' next build
            for g in todo: generated.pop(g, None); st['unfinished'] += GAMES[g]
            save(st)
        if not reached[0]: print("Couldn't get the Python packages the build uses (Pillow and NumPy). Check the internet connection, then press Set Up again.")
        else: print('The build stopped at this step: %s.\nPress Set Up again. If it stops there again, send the full log to https://github.com/naparuba-retro/golgo13/issues' % STEPS[reached[0]][1])
        sys.stdout.flush(); return 1

    st.pop('unfinished', None); st['built'] = {'program': program, 'exe': digest([EXE]), 'texts': texts(), 'games': dict(generated)}; save(st)
    os.makedirs(os.path.dirname(done_file()), exist_ok=True)
    with open(done_file(), 'w', encoding='utf-8') as f: f.write('Built by tools/prepare.py: %s\n' % ', '.join(sorted(generated)))
    progress(1, 'Ready to play'); return 0

if __name__ == '__main__': sys.exit(main())

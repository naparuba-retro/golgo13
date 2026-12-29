#!/usr/bin/env python3
"""One-command setup: from your ROMs to a playable build.

    python tools/setup.py                 # everything for every ROM set found in roms/
    python tools/setup.py --games golgo13 # only some games (golgo13, g13knd, g13jnr)
    python tools/setup.py --no-build      # prepare everything, do not compile the final program

Steps (each one is skipped when already done, so it is safe to run again after adding a ROM):
  1. third-party files (SDL3 on Windows, minimp3) and the menu fonts;
  2. a first program build WITHOUT game code (menu only), which is also used to read your ROMs;
  3. for each ROM set found in roms/: write the ROM regions, analyse the code, generate the C (generated*/ : derived from YOUR ROMs, never published);
  4. the final build with the generated code;
  5. the translations (French): scene captures, then the translated pictures, built from your ROMs (--no-translations skips it: it is the slowest step).
"""
import os, sys, subprocess, shutil, argparse, glob, time, json, zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

def _bootstrap_venv():
    """Everything runs inside a project-local virtual environment (.venv): nothing is installed in your global Python.
    The first run creates it, installs the few Python packages the tools need, and restarts this script with it."""
    if os.environ.get('GOLGO13_BUNDLED'): return sys.executable      # AppImage: a private Python that already holds the packages (nothing global is touched)
    venv = os.path.join(ROOT, '.venv')
    py = os.path.join(venv, 'Scripts', 'python.exe') if os.name == 'nt' else os.path.join(venv, 'bin', 'python')
    if os.path.realpath(sys.prefix) == os.path.realpath(venv):         # already inside the project's venv: make sure its packages are there
        try: import PIL, numpy
        except ImportError: subprocess.run([sys.executable, '-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', 'pillow', 'numpy'], check=True)
        return sys.executable
    if not os.path.exists(py):
        print('Creating the virtual environment .venv ...', flush=True)
        subprocess.run([sys.executable, '-m', 'venv', venv], check=True)
    subprocess.run([py, '-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', 'pillow', 'numpy'], check=True)
    sys.exit(subprocess.run([py, os.path.abspath(__file__)] + sys.argv[1:]).returncode)

PY = _bootstrap_venv()                      # (returns this interpreter when already inside .venv)
WIN = os.name == 'nt'
EXE = os.path.join(ROOT, 'build', 'golgo13.exe') if WIN else os.path.join(ROOT, 'build-linux', 'golgo13')
GAMES = {   # id -> (needs H8 firmware, regions dir, generated dir)
    'golgo13': (True, 'work/regions', 'generated'),
    'g13knd': (True, 'work/g13knd', 'generated_g13knd'),
    'g13jnr': (False, 'work/g13jnr', 'generated_g13jnr'),
}

def say(msg): print('\n=== ' + msg, flush=True)
def run(cmd, env=None, cwd=ROOT):
    e = dict(os.environ); e.update(env or {})
    r = subprocess.run(cmd, cwd=cwd, env=e)
    if r.returncode: sys.exit('FAILED: ' + ' '.join(map(str, cmd)))

def rom_present(gid):
    return any(os.path.exists(os.path.join(ROOT, 'roms', n)) for n in (gid + '.zip', gid))

def build(label):
    say('Build (%s)' % label)
    if WIN: run([PY, 'tools/build/build.py'])
    else:
        run(['cmake', '-S', '.', '-B', 'build-linux', '-DCMAKE_BUILD_TYPE=Release'] + (['-DGOLGO_FETCH_SDL3=ON'] if not shutil.which('pkg-config') and not os.environ.get('GOLGO13_SDL3_PREFIX') else []) +
            (['-DCMAKE_PREFIX_PATH=' + os.environ['GOLGO13_SDL3_PREFIX'], '-G', 'Ninja'] if os.environ.get('GOLGO13_SDL3_PREFIX') else []))
        run(['cmake', '--build', 'build-linux', '--parallel', str(max(1, (os.cpu_count() or 2) // 2))])

def rom_folder(gid):
    """The ROM files of a set as a plain folder (the translation tools read files): work/roms/<id>/, extracted from roms/<id>.zip if needed."""
    src = os.path.join(ROOT, 'roms', gid)
    if os.path.isdir(src): return src
    dst = os.path.join(ROOT, 'work', 'roms', gid)
    if not os.path.isdir(dst) or not os.listdir(dst):
        os.makedirs(dst, exist_ok=True)
        with zipfile.ZipFile(os.path.join(ROOT, 'roms', gid + '.zip')) as z: z.extractall(dst)
    return dst

def tdir_of(gid): return 'translations' if gid == 'golgo13' else 'translations/' + gid

def capture_scenes(gid):
    tdir = tdir_of(gid); rom = '' if gid == 'g13jnr' else rom_folder(gid)
    scenes = json.load(open(os.path.join(ROOT, tdir, 'scenes.json'), encoding='utf-8'))
    todo = [n for n in scenes if not os.path.exists(os.path.join(ROOT, tdir, 'captures', n + '.cap'))]
    print('%s: %d scene captures to record (%d already there)' % (gid, len(todo), len(scenes) - len(todo)))
    cmds = {n: [PY, 'tools/translation/capture_scene.py', n, '--exe', EXE, '--rom', rom, '--game', gid, '--translations', tdir] for n in todo}
    with ThreadPoolExecutor(max(1, (os.cpu_count() or 2) // 2)) as pool:      # each scene replays the game from boot: run them side by side, on half of the cores
        jobs = {pool.submit(run, cmds[n]): n for n in sorted(todo, key=lambda n: -scenes[n]["frame"])}     # longest first
        for i, job in enumerate(as_completed(jobs), 1):
            job.result()
            print('  [%d/%d] %s' % (i, len(todo), jobs[job]), flush=True)

def translate(gid):
    tdir = tdir_of(gid)
    langs = [os.path.basename(os.path.dirname(f)) for f in glob.glob(os.path.join(ROOT, tdir, '*', 'strings.json'))]
    if not langs: print('no translation for', gid); return
    bank = rom = ''
    if gid == 'g13jnr':
        run([PY, 'tools/jnr/packs.py', EXE]); bank = 'work/g13jnr/bank.bin'
        for other in ('golgo13', 'g13knd'):                        # System 12 captures are reused (renamed) by the port step below
            if rom_present(other) and glob.glob(os.path.join(ROOT, GAMES[other][2], '*.c')): capture_scenes(other)     # (only a game the program holds can be recorded)
    else: rom = rom_folder(gid)
    capture_scenes(gid)
    if gid == 'g13jnr': run([PY, 'tools/translation/port_multi.py', '--to', 'translations/g13jnr', 'golgo13=translations', 'knd=translations/g13knd'])
    for lang in langs:
        run([PY, 'tools/translation/build.py', '--lang', lang, '--rom', bank or rom, '--translations', tdir], env={'PYTHONIOENCODING': 'utf-8'})

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--games', default=','.join(GAMES)); ap.add_argument('--no-build', action='store_true'); ap.add_argument('--no-translations', action='store_true'); a = ap.parse_args()
    wanted = [g for g in a.games.split(',') if g in GAMES]; t0 = time.time()
    n = 4 if a.no_translations else 5                                     # number of steps shown
    os.makedirs(os.path.join(ROOT, 'roms'), exist_ok=True)
    found = [g for g in wanted if rom_present(g)]
    if not found:
        print('No ROM found. Put your ROM sets (golgo13.zip, g13knd.zip, g13jnr.zip) in:\n  %s\nthen run this script again.' % os.path.join(ROOT, 'roms')); return 1
    print('ROM sets found:', ', '.join(found), '| missing:', ', '.join(g for g in wanted if g not in found) or 'none')

    say('1/%d Third-party files and menu fonts' % n)
    run([PY, 'tools/setup_deps.py'])
    if WIN and not os.path.isdir(os.path.join(ROOT, 'third_party', 'SDL3')): run([PY, 'tools/setup_sdl3.py'])
    if subprocess.run([PY, 'tools/ui/bake_font.py'], cwd=ROOT).returncode: print('(menu fonts could not be baked: the plain text menu will be used)')

    say('2/%d Program without game code (also reads your ROMs)' % n)
    if not os.path.exists(EXE): build('menu only')

    for gid in found:
        h8, regions, gen = GAMES[gid]; gen_h8 = gen.replace('generated', 'generated_h8', 1)
        has_mips = bool(glob.glob(os.path.join(ROOT, gen, '*.c'))); has_h8 = (not h8) or bool(glob.glob(os.path.join(ROOT, gen_h8, '*.c')))
        say('3/%d %s: ROM regions, code analysis, C generation (a few minutes)' % (n, gid))
        if has_mips and has_h8:
            print('generated code already present (%s/): skipped. Delete that folder to regenerate.' % gen); continue
        env = {'GOLGO_GAME': gid}
        if not os.path.exists(os.path.join(ROOT, regions, 'maincpu.bin')):
            if gid == 'g13jnr': run([PY, 'tools/jnr/prepare.py'], env)
            else: run([EXE, '--game', gid, '--dump-regions', regions])
        if not has_mips: run([PY, 'tools/recomp_mips/analyze.py'], env); run([PY, 'tools/recomp_mips/gen_all.py'], env)
        if not has_h8: run([PY, 'tools/recomp_h8/flow.py'], env); run([PY, 'tools/recomp_h8/gen.py'], env)

    if a.no_build: print('\nPrepared. Build with: ' + ('python tools/build/build.py' if WIN else 'cmake --build build-linux')); return 0
    say('4/%d Final build with your games' % n)
    build('with game code')
    CARD_FRAME = {'golgo13': 3000, 'g13knd': 3150, 'g13jnr': 4100}      # title screens
    for gid in found:                                                    # menu card pictures: the game's own title screen (manga cards from make_art.py take precedence)
        card = os.path.join(ROOT, 'data', 'ui', 'cards', gid + '.rgba')
        if not os.path.exists(card):
            os.makedirs(os.path.dirname(card), exist_ok=True)
            subprocess.run([EXE, '--game', gid, '--headless', '--noaudio', '--lang', 'original', '--frames', str(CARD_FRAME[gid]), '--card-art', card], cwd=ROOT)
    if not a.no_translations:
        say('5/5 Translations (recording the scenes takes a few minutes the first time)')
        for gid in [g for g in ('golgo13', 'g13knd', 'g13jnr') if g in found]:
            try: translate(gid)
            except SystemExit as e: print('%s: the translation could not be built, the game stays in Japanese (%s)' % (gid, e), flush=True)   # never costs the player the game
    print('\nDone in %.0f s. Run: %s' % (time.time() - t0, os.path.relpath(EXE, ROOT)))
    return 0

if __name__ == '__main__': sys.exit(main())

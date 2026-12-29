#!/usr/bin/env python3
"""tools/prepare.py (RecompLauncher's setup step) without ROMs or a compiler: a stand-in tools/setup.py "builds" in a temporary project
whose path contains spaces. Checks: a first build, a second game, "Already built", a new release, a cancelled run, a refused ROM set, a failed build,
a game that does not compile next to one that does.
Run:  python tests/prepare_test.py"""
import os, sys, io, json, shutil, tempfile, contextlib, importlib.util
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
spec = importlib.util.spec_from_file_location('prepare', os.path.join(REPO, 'tools', 'prepare.py')); P = importlib.util.module_from_spec(spec); spec.loader.exec_module(P)
STAND_IN = r'''
import os, sys
exe, gids = %r, sys.argv[sys.argv.index('--games') + 1].split(','); assert '--no-translations' not in sys.argv
open('ran.txt', 'a').write(','.join(gids) + '\n')
print('=== 1/4 files'); print('=== 2/4 program'); print('=== 3/4 code', flush=True)
for g in gids:
    for d in %r[g]:
        if not os.path.isdir(d): os.makedirs(d); open(d + '/new.c', 'w').write(g); print('made ' + d)
if os.environ.get('STOP') == '3': sys.exit('FAILED: analyze')
print('=== 4/4 build', flush=True)
if os.environ.get('STOP') == '4': sys.exit('FAILED: compile')
print('[1/2] Building C object'); open(exe, 'w').write('program with ' + ','.join(sorted(d for d in os.listdir('.') if d.startswith('generated'))))
''' % (P.EXE, P.GAMES)

top = tempfile.mkdtemp(); root = os.path.join(top, 'Golgo 13 (test)'); bad = 0
def write(rel, text): p = os.path.join(root, rel); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, 'w').write(text)
def has(rel): return os.path.exists(os.path.join(root, rel))
def prepare(*gids, stop='', wrong=''):
    """Runs the step; returns (exit code, what it printed, the games it built or '' when it built nothing)."""
    os.environ['STOP'] = stop; P.check_roms = lambda g: wrong
    if has('ran.txt'): os.remove(os.path.join(root, 'ran.txt'))
    sys.argv = ['prepare.py', '--prepare'] + ['--rom=%s:%s' % (g, os.path.join(root, 'roms', g + '.zip')) for g in gids]
    out = io.TextIOWrapper(io.BytesIO(), encoding='utf-8')
    with contextlib.redirect_stdout(out): code = P.main()
    out.flush(); return code, out.buffer.getvalue().decode('utf-8').replace('\r\n', '\n'), open(os.path.join(root, 'ran.txt')).read().strip() if has('ran.txt') else ''
def check(name, ok):
    global bad
    print('PASS' if ok else 'FAIL', name); bad += not ok

P.ROOT = root; P.missing_tools = lambda: []; os.environ['RECOMPLAUNCHER_DATA'] = os.path.join(root, 'recompdata'); os.environ['GOLGO13_BUNDLED'] = '1'
READY = 'recompdata/golgo13-ready.txt'
try:
    write('tools/setup.py', STAND_IN); write('tools/recomp_mips/gen_all.py', '1'); write('runtime/main.c', '1'); write(P.EXE, 'menu only')
    code, out, ran = prepare('golgo13')
    check('first build', code == 0 and ran == 'golgo13' and has(READY) and out.rstrip().endswith('progress 1.00 Ready to play'))
    check('every progress line is "progress <0-1> <text>"', all(0 <= float(l.split(' ', 2)[1]) <= 1 and l.split(' ', 2)[2] for l in out.splitlines() if l.startswith('progress')) and 'progress 0.62' in out)
    code, out, ran = prepare('golgo13'); check('already built', (code, out, ran) == (0, 'progress 1.00 Already built\n', ''))
    code, out, ran = prepare('g13knd'); check('second game: only that one is built', code == 0 and ran == 'g13knd' and has('generated') and has('generated_g13knd'))
    code, out, ran = prepare('golgo13'); check('the first game is still ready', code == 0 and not ran)
    write(P.EXE, 'menu only, from the new release'); code, out, ran = prepare('golgo13'); check('new release brought its own program: built again', code == 0 and ran == 'golgo13' and 'made' not in out)
    code, out, ran = prepare('g13knd'); check('... with the second game still in it', code == 0 and not ran)
    write('tools/recomp_mips/gen_all.py', '2'); code, out, ran = prepare('golgo13')
    check('new recompiler: code made again, the other game waits for its own setup', code == 0 and 'made generated\n' in out and not has('generated_g13knd'))
    code, out, ran = prepare('g13knd'); check('... which builds it', code == 0 and ran == 'g13knd')
    write('runtime/main.c', '2'); code, out, ran = prepare('golgo13'); check('new runtime: compiled again from the same code', code == 0 and ran == 'golgo13' and 'made' not in out)
    code, out, ran = prepare('g13jnr', stop='3'); check('stopped while making the code: the reason comes last', code == 1 and 'full log' in out.splitlines()[-1] and has('work/g13jnr') and has(READY))
    code, out, ran = prepare('g13jnr'); check('... half made code is not reused', code == 0 and 'made generated_g13jnr' in out)
    write('runtime/main.c', '3'); code, out, ran = prepare('golgo13', stop='4'); check('stopped while compiling: not finished', code == 1 and not has(READY))
    code, out, ran = prepare('golgo13'); check('... and the next run finishes', code == 0 and has(READY) and 'made' not in out)
    write('tools/recomp_mips/gen_all.py', '3'); prepare('golgo13'); code, out, ran = prepare('g13jnr', stop='4'); check('a game that does not compile', code == 1 and has('generated_g13jnr') and not has(READY))
    code, out, ran = prepare('golgo13'); check('... does not stop the others: built again without it', code == 0 and has(READY) and 'made' not in out and not has('generated_g13jnr') and 'g13jnr' not in open(os.path.join(root, P.EXE)).read())
    shutil.rmtree(os.path.join(root, 'generated')); s = json.load(open(os.path.join(root, P.STATE))); s['generated'].pop('golgo13'); s['built']['games'].pop('golgo13'); json.dump(s, open(os.path.join(root, P.STATE), 'w'))
    code, out, ran = prepare('golgo13', wrong='missing ROM file in zip: glg1vera.2l'); check('refused ROM set', code == 1 and not ran and 'wrong-input golgo13 This ROM set does not work: missing ROM file in zip: glg1vera.2l.' in out)
    check('unknown game', prepare('other')[0] == 1)
finally: shutil.rmtree(top)
print('%d failed' % bad if bad else 'ALL PASSED'); sys.exit(bad != 0)

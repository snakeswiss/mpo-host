# SPDX-License-Identifier: GPL-2.0-or-later
"""One headless game instance (mpo-test = PPSSPPHeadless + recompiled game + WebSocket debugger):
its folders, environment and command line, and the process launch.

Per instance (the project's notes): own MPO_INSTANCE (UDP port offset N-1, PPSSPP_ID / MAC), own mpo_net.ini (MPO_NET_INI), own memory stick and user folder, own debugger
port. The instance starts stopped at the entry point (--debugger): its doll runtime paces it.
"""
import ctypes
import os
import shutil
import signal
import subprocess
from dataclasses import dataclass, field

DEFAULT_BINARY = '/opt/mpohost/dev/testbuild/mpo-linux-x86_64-20261211-603e386f-test/mpo-test'
PORT_BASE = 47100  # debugger port = PORT_BASE + MPO_INSTANCE

# Appended to the instance's config (--appendconfig): same network settings as the PC program's
# headless tests (no infra-dns.json download, DNS lookups fail at once; the net ini's
# SkipInfraDns resolves the overridden names with the OS resolver).
HEADLESS_INI = """; written by the MPO Host harness
[Network]
InfrastructureAutoDNS = False
DontDownloadInfraJson = True
PrimaryDNSServer = offline
"""

_PR_SET_PDEATHSIG = 1


@dataclass
class InstanceSpec:
    name: str
    number: int                      # MPO_INSTANCE 1..32 (MAC / ad hoc address); UDP port 5730 + number - 1
    boot: str                        # disc image (games/<ID>.iso) or the stand-in game's ELF
    run_root: str = '/opt/mpohost/dev/harness/run'
    binary: str = DEFAULT_BINARY
    net_ini: str = ''                # mpo_net.ini for MPO_NET_INI ('' = none: offline)
    port: int = 0                    # debugger port (0 = PORT_BASE + number)
    cpu: str = 'recomp'              # recomp for the discs; jit / ir / interpreter for the stand-in
    graphics: str = 'null'           # null draws nothing (doll); software for pictures
    nice: int = 15          # MATCH_SLOTS.md rule 2: every instance at nice 15
    cpus: list = field(default_factory=list)   # CPU affinity ([] = any)
    fixture: str = ''                # folder copied into the memory stick at the first start (a save)
    maps: str = ''                   # a set of custom maps (host/mpohostlib/stages.py): its savempo/ is linked onto the stick
    env: dict = field(default_factory=dict)
    extra_args: list = field(default_factory=list)

    @property
    def run_dir(self):
        return os.path.join(self.run_root, self.name)

    @property
    def debugger_port(self):
        return self.port or (PORT_BASE + self.number)

    def prepare(self):
        """Folders and files of the instance; the memory stick is seeded once from the fixture."""
        for sub in ('memstick', 'user', 'logs'):
            os.makedirs(os.path.join(self.run_dir, sub), exist_ok=True)
        with open(os.path.join(self.run_dir, 'headless.ini'), 'w') as f:
            f.write(HEADLESS_INI)
        if self.net_ini:
            # Own copy with an explicit UDP port offset N-1: MPO_INSTANCE only offsets for N = 2..32
            # (the project's notes), and two instances on one port share its datagrams (SO_REUSEPORT):
            # measured here, a second instance on 5730 hung at "Checking UDP port...".
            import re
            text = open(self.net_ini).read()
            line = 'UdpPortOffset = %d' % (self.number - 1)
            if re.search(r'(?m)^UdpPortOffset\s*=.*$', text):
                text = re.sub(r'(?m)^UdpPortOffset\s*=.*$', line, text)
            else:
                text += '\n[Client]\n%s\n' % line
            with open(os.path.join(self.run_dir, 'mpo_net.ini'), 'w') as f:
                f.write(text)
        seeded = os.path.join(self.run_dir, 'memstick', '.seeded')
        if self.fixture and not os.path.exists(seeded):
            # that test switch alters a stage file on the memory stick: it needs copies of its own
            alters = 'MPO_SAVEMPO_TEST_MISMATCH' in os.environ or 'MPO_SAVEMPO_TEST_MISMATCH' in self.env
            shutil.copytree(self.fixture, os.path.join(self.run_dir, 'memstick'), dirs_exist_ok=True,
                            copy_function=shutil.copy2 if alters else seed_file)
            open(seeded, 'w').close()
        laid = os.path.join(self.run_dir, 'memstick', '.maps')
        if self.maps and not os.path.exists(laid):
            os.makedirs(os.path.join(self.run_dir, 'memstick'), exist_ok=True)
            shutil.copytree(os.path.join(self.maps, 'savempo'), os.path.join(self.run_dir, 'memstick', 'savempo'), dirs_exist_ok=True,
                            copy_function=seed_file)
            with open(laid, 'w') as f:
                f.write(os.path.basename(os.path.normpath(self.maps)) + '\n')

    def argv(self):
        return [self.binary, self.boot, '--cpu=' + self.cpu, '--graphics=' + self.graphics,
                '--debugger=%d' % self.debugger_port,
                '--memstick=' + os.path.join(self.run_dir, 'memstick'),
                '--appendconfig=' + os.path.join(self.run_dir, 'headless.ini')] + list(self.extra_args)

    def environ(self):
        env = dict(os.environ)
        lib = os.path.join(os.path.dirname(os.path.abspath(self.binary)), 'lib')
        env['LD_LIBRARY_PATH'] = lib + (':' + env['LD_LIBRARY_PATH'] if env.get('LD_LIBRARY_PATH') else '')
        env['MPO_INSTANCE'] = str(self.number)
        env['MPO_USER_DIR'] = os.path.join(self.run_dir, 'user')
        env['TZ'] = 'UTC'
        if self.net_ini:
            env['MPO_NET_INI'] = os.path.join(self.run_dir, 'mpo_net.ini')
        else:
            env.pop('MPO_NET_INI', None)
        for k, v in self.env.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = str(v)
        return env


def _child_setup(nice, cpus):
    def fn():
        # Die with the doll runtime: an instance left stopped at a breakpoint would hold its seat forever.
        try:
            ctypes.CDLL('libc.so.6', use_errno=True).prctl(_PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)
        except OSError:
            pass
        os.setsid()
        # neither may keep the game from starting: an exception here is one of Popen (HOSTOPS priv1b, 22/12: a normal user may
        # not go below the niceness he has, EACCES, and the first start of the host had no game at all)
        try:
            os.setpriority(os.PRIO_PROCESS, 0, int(nice))   # absolute, not added to the runtime's
        except OSError:
            pass
        if cpus:
            try:
                os.sched_setaffinity(0, set(cpus))
            except OSError:                  # none of these processors here
                pass
    return fn


def seed_file(src, dst):
    """A fixture's file into a new memory stick: a copy, but a hard link for the served custom stages (savempo/files/stage,
    45 MB a member): the game opens them read only (it refuses every write to them)."""
    if '/savempo/files/stage/' in src and not os.path.islink(src):
        try:
            os.link(src, dst)
            return dst
        except OSError:                      # another disk, or a file system without hard links
            pass
    return shutil.copy2(src, dst)


def launch(spec, stdout_path):
    """Start the instance; stdout+stderr to stdout_path (appended). Returns the Popen."""
    spec.prepare()
    try:
        out = open(stdout_path, 'ab', buffering=0)
    except OSError:                          # a full disk must not keep the game from starting
        out = open(os.devnull, 'wb', buffering=0)
    try:
        return subprocess.Popen(spec.argv(), env=spec.environ(), cwd=spec.run_dir, stdin=subprocess.DEVNULL,
                                stdout=out, stderr=subprocess.STDOUT,
                                preexec_fn=_child_setup(spec.nice, spec.cpus))
    finally:
        out.close()


def stop(proc, grace=5.0):
    """SIGTERM, then SIGKILL after `grace` seconds. Returns the exit code."""
    if proc.poll() is not None:
        return proc.returncode
    try:
        proc.terminate()
        return proc.wait(grace)
    except subprocess.TimeoutExpired:
        proc.kill()
        return proc.wait(5)

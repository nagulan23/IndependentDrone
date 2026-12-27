"""Shared by the self-checks: runs the gateway on a spare port and talks to its API."""
from contextlib import contextmanager
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import httpx

PORT = os.environ.get('CHECK_PORT') or '4100'
BASE = f'http://127.0.0.1:{PORT}'
LOG = '/tmp/backend.log'
GATEWAY = Path(sys.executable).with_name('gateway')

# The rule-based parser gives the same actions every run and spares the Mac's memory; for checks
# that do not test the language model itself.
NO_MODEL = {'OLLAMA_HOST': 'http://127.0.0.1:1'}

http = httpx.Client(base_url=BASE, timeout=None, trust_env=False)


def need(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def api(method, path, body=None):
    res = http.request(method, path, json=body)
    data = res.json()
    need(res.is_success, f"{method} {path} -> {res.status_code} {data.get('error')}")
    return data


def wait_for(label, reached, timeout):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = api('GET', '/api/drone/telemetry')
        if reached(last):
            return last
        time.sleep(0.5)
    raise RuntimeError(f'{label} not reached in {timeout} s; last telemetry {last}')


def on_vm(command):
    """Run a script of simulation/ on drone-vm; gives what it prints."""
    return subprocess.run(
        ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', 'drone-vm',
         f'cd ~/IndependentDrone/simulation && timeout 20 {command}'],
        timeout=30, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def numbers_on_vm(command):
    return [float(n) for n in on_vm(command).split()]


@contextmanager
def gateway(env):
    with open(LOG, 'w') as log:
        process = subprocess.Popen([GATEWAY], env={**os.environ, **env, 'PORT': PORT}, stdout=log, stderr=log)
    try:
        for _ in range(40):
            need(process.poll() is None, 'the gateway stopped')
            try:
                api('GET', '/api/health')
                break
            except httpx.TransportError:
                time.sleep(0.25)
        else:
            raise RuntimeError('the gateway did not start')
        yield
    finally:
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()


def run_check(check, timeout, env={}, flies=True):
    """Start the gateway, connect to PX4, run the check, then exit 0 (PASS) or 1 (FAIL)."""
    sys.stdout.reconfigure(line_buffering=True)

    def give_up(*_):
        raise RuntimeError('overall timeout')
    signal.signal(signal.SIGALRM, give_up)
    signal.alarm(timeout)
    try:
        with gateway(env):
            if flies:
                link = api('POST', '/api/drone/connect', {'timeoutMs': 15000})
                need(link['success'], f"no PX4 heartbeat: {link['message']}")
            check()
            signal.alarm(0)
    except Exception as error:
        print(f'FAIL: {error} (backend log: {LOG})')
        sys.exit(1)
    print('PASS')

"""Start and supervise a single cross-source comparison outside the calling session."""

import argparse
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4

from src.extraction import cross_source_discovery, rerun_discovery
from src.extraction.codex_cli_diagnostic import _private_create
from src.extraction.codex_cli_metric import _save_progress

_ROOT = Path(__file__).resolve().parents[2]
_JOBS = _ROOT / 'artifacts/extraction/calibration/audit-local/codex-rerun/background-jobs'
_BASELINE_FILES = ('intake.json', 'result.json', 'assessment.json')
_ACTIVE = {'QUEUED', 'RUNNING', 'WAITING_FOR_REBOOT'}
_TERMINAL = {'COMPLETE', 'INCOMPLETE'}
_JOB_ID = re.compile(r'bg-[0-9a-f]{16}')
_RETRYABLE = {'CLI_TIMEOUT', 'CLI_ERROR_EVENT'}
_REBOOT_REQUEST = 'reboot.request'


def _read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def _record(job, state):
    state['updated_at'] = datetime.now(timezone.utc).isoformat()
    _save_progress(job, state)


def _launchd(job, command):
    if sys.platform != 'darwin':
        raise ValueError('Controller restart requires macOS launchd')
    label = 'local.research-auto.rerun.' + sha256(os.fsencode(job)).hexdigest()[:24]
    domain = f'gui/{os.getuid()}'
    plist = job / 'launchd.plist'
    with plist.open('xb') as stream:
        plistlib.dump({
            'Label': label,
            'ProgramArguments': command,
            'WorkingDirectory': str(_ROOT),
            'RunAtLoad': True,
            'KeepAlive': {'SuccessfulExit': False},
            'ThrottleInterval': 1,
            'StandardOutPath': str(job / 'execution.log'),
            'StandardErrorPath': str(job / 'execution.log'),
        }, stream)
    completed = subprocess.run(['/bin/launchctl', 'bootstrap', domain, str(plist)],
                               capture_output=True, text=True, check=False)
    if completed.returncode:
        raise ValueError(f'launchd bootstrap failed: {completed.stderr.strip()}')
    return {'service': f'{domain}/{label}'}


def _prepare_job(packet, previous, job, settings):
    baseline = job / 'baseline'
    baseline.mkdir(mode=0o700)
    shutil.copyfile(packet, job / 'packet.json')
    for name in _BASELINE_FILES:
        shutil.copyfile(previous / name, baseline / name)
    cross_source_discovery.prepare(_read(job / 'packet.json'))
    rerun_discovery._load_run(baseline)
    if 'input_hashes' in settings and _input_hashes(job / 'packet.json', baseline) != settings['input_hashes']:
        raise ValueError('Source input or baseline changed during registration')
    _private_create(job / 'job.json', settings)
    _record(job, {'status': 'QUEUED', 'attempts': []})


def _supervisor_command(job):
    return [sys.executable, '-B', '-m', __spec__.name, '_supervise', '--job-dir', str(job)]


def _launch(packet, previous, job, time_limit, max_restarts, restart_controller=False):
    cross_source_discovery.prepare(_read(packet))
    rerun_discovery._load_run(previous)
    job.mkdir(mode=0o700, parents=True, exist_ok=False)
    try:
        _prepare_job(packet, previous, job, {'time_limit': time_limit, 'max_restarts': max_restarts})
        command = _supervisor_command(job)
        if restart_controller:
            runtime = _launchd(job, [*command, '--managed'])
        else:
            with (job / 'execution.log').open('x', encoding='utf-8') as log:
                process = subprocess.Popen(command, cwd=_ROOT, stdin=subprocess.DEVNULL,
                                           stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            runtime = {'supervisor_pid': process.pid}
    except (OSError, ValueError, KeyError, TypeError) as error:
        _record(job, {'status': 'INCOMPLETE', 'attempts': [], 'reason': str(error)})
        raise
    return {'status': 'QUEUED', 'job_dir': str(job), **runtime}


def _input_hashes(packet, previous, snapshot=None):
    def digest(source, saved):
        try:
            data = source.read_bytes()
        except FileNotFoundError:
            if snapshot is None:
                raise
            data = (snapshot / saved).read_bytes()
        return sha256(data).hexdigest()

    return {'packet': digest(packet, 'packet.json'), 'baseline': {
        name: digest(previous / name, f'baseline/{name}') for name in _BASELINE_FILES
    }}


def _registered_jobs(jobs):
    entries = []
    for job in jobs.glob('bg-*'):
        if _JOB_ID.fullmatch(job.name) and (job / 'job.json').is_file():
            settings = _read(job / 'job.json')
            if 'input_hashes' in settings:
                entries.append((job, settings))
    return sorted(entries, key=lambda entry: (entry[1]['created_at'], entry[0].name), reverse=True)


def _job_receipt(job, settings, state):
    return {**state, 'job_id': job.name, 'job_dir': str(job), 'input': settings['input'],
            'previous_run': settings['previous_run'], 'created_at': settings['created_at']}


def _listed_jobs(jobs):
    receipts = [_job_receipt(job, settings, _read(job / 'progress.json'))
                for job, settings in _registered_jobs(jobs)]
    if jobs == _JOBS:
        for config in jobs.parent.glob('background.*/job/job.json'):
            job = config.parent
            state = job / 'progress.json'
            if state.is_file():
                receipts.append({**_read(state), 'job_id': None, 'job_dir': str(job),
                                 'input': str(job / 'packet.json'), 'previous_run': str(job / 'baseline'),
                                 'created_at': datetime.fromtimestamp(config.stat().st_mtime, timezone.utc).isoformat()})
    return sorted(receipts, key=lambda receipt: (receipt['created_at'], receipt['job_dir']), reverse=True)


def _start_registered(job):
    with (job / 'supervisor.lock').open('a+b') as lease:
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        state = _read(job / 'progress.json')
        if state['status'] not in {'QUEUED', 'RUNNING'}:
            return
        # Keep the same lock held across the handoff from the submitting process.
        fd = lease.fileno()
        try:
            with (job / 'execution.log').open('a', encoding='utf-8') as log:
                subprocess.Popen([*_supervisor_command(job), '--supervisor-fd', str(fd)], cwd=_ROOT,
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                 start_new_session=True, pass_fds=(fd,))
        except OSError as error:
            state.update(status='INCOMPLETE', reason=str(error))
            _record(job, state)
            raise


def _register_job(packet, previous, jobs, comparison, request):
    job = jobs / f'bg-{uuid4().hex[:16]}'
    settings = {**comparison, 'input': str(packet.resolve()), 'previous_run': str(previous.resolve()),
                'created_at': datetime.now(timezone.utc).isoformat()}
    with tempfile.TemporaryDirectory(prefix='.submitting-', dir=jobs) as directory:
        staging = Path(directory) / 'job'
        staging.mkdir(mode=0o700)
        _prepare_job(packet, previous, staging, settings)
        (staging / 'requests').mkdir(mode=0o700)
        if request:
            (staging / 'requests' / request).touch(mode=0o600, exist_ok=False)
        staging.rename(job)
    return job, settings


def _submit(packet, previous, jobs, time_limit, max_restarts, request_id=None):
    if request_id is not None and (not request_id.strip() or len(request_id) > 128):
        raise ValueError('Request ID must contain 1 to 128 characters')
    request = sha256(request_id.encode()).hexdigest() if request_id is not None else None
    hashes = None if jobs.is_dir() else _input_hashes(packet, previous)
    jobs.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (jobs / 'submit.lock').open('a+b') as lease:
        fcntl.flock(lease, fcntl.LOCK_EX)
        registered = _registered_jobs(jobs)
        bound = next((entry for entry in registered if request and (entry[0] / 'requests' / request).is_file()), None)
        snapshot = None
        if bound:
            job, settings = bound
            if str(packet.resolve()) == settings['input'] and str(previous.resolve()) == settings['previous_run']:
                snapshot = job
        comparison = {'input_hashes': hashes or _input_hashes(packet, previous, snapshot),
                      'time_limit': time_limit, 'max_restarts': max_restarts}

        if bound:
            if any(settings[key] != value for key, value in comparison.items()):
                raise ValueError('Request ID is already bound to a different comparison')
        else:
            active = next(((path, config) for path, config in registered
                           if all(config[key] == value for key, value in comparison.items())
                           and _read(path / 'progress.json')['status'] in _ACTIVE), None)
            if active:
                job, settings = active
                if request:
                    (job / 'requests' / request).touch(mode=0o600, exist_ok=False)
            else:
                job, settings = _register_job(packet, previous, jobs, comparison, request)
        _start_registered(job)
        return _job_receipt(job, settings, _read(job / 'progress.json'))


def _registered_status(jobs, job_id):
    if job_id is None:
        recent = _listed_jobs(jobs)
        if not recent:
            raise ValueError('No registered background comparisons')
        return recent[0]
    if not _JOB_ID.fullmatch(job_id):
        raise ValueError('Invalid background comparison job ID')
    job = jobs / job_id
    settings = _read(job / 'job.json')
    if 'input_hashes' not in settings:
        raise ValueError('Job was not registered with this ID; use --job-dir')
    return _job_receipt(job, settings, _read(job / 'progress.json'))


def _recovery(output, exit_code):
    checkpoint = output / 'v2'
    final = checkpoint / 'result.json'
    try:
        outcome = _read(output / 'result.json')
    except FileNotFoundError:
        outcome = {}
    except json.JSONDecodeError:
        if exit_code is not None and exit_code >= 0:
            raise
        outcome = {}
    try:
        result = _read(final)
    except FileNotFoundError:
        result = {}
    except json.JSONDecodeError:
        if exit_code is not None and exit_code >= 0:
            raise
        result = {}
    reason = outcome.get('reason') or result.get('reason')
    if exit_code is not None and exit_code >= 0 and reason not in _RETRYABLE:
        return None
    if result.get('status') == 'REPLAY_COMPLETE':
        return ['--v2-result', str(final)]
    if reason in _RETRYABLE or (checkpoint / 'progress.json').is_file():
        return ['--resume-from', str(checkpoint)]
    # A signal before the first checkpoint leaves no completed request to reuse.
    return [] if exit_code is None or exit_code < 0 else None


def _checkpoint_size(checkpoint):
    try:
        return len(_read(checkpoint / 'progress.json')['completed_requests'])
    except FileNotFoundError:
        return 0


def _recover_attempt(attempt):
    output = Path(attempt['output'])
    recovery = _recovery(output, attempt.get('exit_code'))
    if recovery is None or recovery[:1] == ['--v2-result']:
        return recovery
    if 'v2_result' in attempt:
        return ['--v2-result', attempt['v2_result']]
    if 'resume_from' in attempt:
        previous = Path(attempt['resume_from'])
        # A resumed attempt republishes earlier receipts one at a time.
        if _checkpoint_size(previous) > _checkpoint_size(output / 'v2'):
            return ['--resume-from', str(previous)]
    return recovery


def _kill_group(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _stop_with_parent():
    os.read(0, 1)
    os.killpg(os.getpgrp(), signal.SIGKILL)


def _worker(job, arguments):
    if os.getpgrp() != os.getpid():
        raise ValueError('Worker requires a dedicated process group')
    with (job / 'worker.lock').open('a+b') as lease:
        fcntl.flock(lease, fcntl.LOCK_EX)
        if select.select([0], [], [], 0)[0]:
            return 1
        threading.Thread(target=_stop_with_parent, daemon=True).start()
        return rerun_discovery.main(arguments)


def _boot_id():
    if sys.platform != 'darwin':
        raise ValueError('Reboot pause requires macOS')
    result = subprocess.run(['/usr/sbin/sysctl', '-n', 'kern.bootsessionuuid'],
                            capture_output=True, check=False)
    identifier = result.stdout.strip()
    if result.returncode or not identifier:
        raise ValueError('Cannot read the macOS boot session ID')
    return sha256(identifier).hexdigest()


def _save_reboot_pause(job, state):
    boot = _boot_id()
    now = time.time()
    remaining = state['deadline_at'] - now
    if remaining <= 0:
        raise ValueError('The original job time limit has already elapsed')
    state.pop('worker_pid', None)
    state.pop('reboot_launch_agent', None)
    state.update(status='WAITING_FOR_REBOOT',
                 reboot_pause={'boot_before': boot, 'paused_at': now, 'remaining_seconds': remaining})
    _record(job, state)
    return state


def _pause_for_reboot(job):
    with (job / 'supervisor.lock').open('a+b') as supervisor, (job / 'worker.lock').open('a+b') as worker:
        try:
            for lease in (supervisor, worker):
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError('Stop the supervisor and worker before pausing for a reboot') from error
        state = _read(job / 'progress.json')
        if state['status'] != 'RUNNING' or not state['attempts']:
            raise ValueError('Reboot pause requires a stopped job with an interrupted attempt')
        return _save_reboot_pause(job, state)


def _login_agent(job):
    label = 'local.research-auto.reboot.' + sha256(os.fsencode(job)).hexdigest()[:24]
    return Path.home() / 'Library/LaunchAgents' / f'{label}.plist'


def _login_agent_config(job):
    path = _login_agent(job)
    log = str(job / 'reboot-login.log')
    return {'Label': path.stem,
            'ProgramArguments': [sys.executable, '-B', '-m', __spec__.name,
                                 '_resume_at_login', '--job-dir', str(job)],
            'WorkingDirectory': str(_ROOT), 'RunAtLoad': True, 'LimitLoadToSessionType': 'Aqua',
            'StandardOutPath': log, 'StandardErrorPath': log}


def _install_login_agent(job):
    path = _login_agent(job)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    config = _login_agent_config(job)
    with tempfile.TemporaryDirectory(prefix='.research-auto-', dir=path.parent) as directory:
        staging = Path(directory) / path.name
        with staging.open('xb') as stream:
            plistlib.dump(config, stream)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(staging, path)
        except FileExistsError:
            if plistlib.loads(path.read_bytes()) != config:
                raise ValueError(f'Login agent path already has a different configuration: {path}')
    return path


def _schedule_reboot(job):
    boot = _boot_id()
    with (job / 'reboot.lock').open('a+b') as lease:
        fcntl.flock(lease, fcntl.LOCK_EX)
        marker = job / _REBOOT_REQUEST
        state = _read(job / 'progress.json')
        if state['status'] in {'QUEUED', 'RUNNING'}:
            marker.touch(mode=0o600)
            _start_registered(job)
            stop = time.monotonic() + 10
            while state['status'] in {'QUEUED', 'RUNNING'} and time.monotonic() < stop:
                time.sleep(0.05)
                state = _read(job / 'progress.json')
        if state['status'] in _TERMINAL:
            marker.unlink(missing_ok=True)
            return state
        if state['status'] != 'WAITING_FOR_REBOOT':
            raise ValueError('The supervisor has not acknowledged the reboot pause')
        with (job / 'supervisor.lock').open('a+b') as supervisor:
            fcntl.flock(supervisor, fcntl.LOCK_EX)
            state = _read(job / 'progress.json')
            if state['status'] != 'WAITING_FOR_REBOOT' or state['reboot_pause']['boot_before'] != boot:
                raise ValueError('The job is no longer paused in this boot')
            try:
                path = _install_login_agent(job)
            except (OSError, ValueError) as error:
                state.pop('reboot_launch_agent', None)
                state['reboot_registration_error'] = str(error)
                _record(job, state)
                raise
            if state.get('reboot_launch_agent') != str(path) or 'reboot_registration_error' in state:
                state['reboot_launch_agent'] = str(path)
                state.pop('reboot_registration_error', None)
                _record(job, state)
            return state


def _remove_login_agent(job):
    path = _login_agent(job)
    try:
        config = plistlib.loads(path.read_bytes())
    except FileNotFoundError:
        return
    if config != _login_agent_config(job):
        raise ValueError(f'Login agent path has a different configuration: {path}')
    path.unlink()
    print(json.dumps({'event': 'registration_removed', 'job_id': job.name}), flush=True)


def _resume_at_login(job):
    with (job / 'supervisor.lock').open('a+b') as lease:
        fcntl.flock(lease, fcntl.LOCK_EX)
        state = _read(job / 'progress.json')
        pause = state.get('reboot_pause')
        if not pause:
            return 0
        if state['status'] not in _TERMINAL:
            boot = _boot_id()
            if boot == pause['boot_before']:
                return 0
            print(json.dumps({'event': 'login_started', 'job_id': job.name, 'pid': os.getpid(),
                              'boot_after': boot}), flush=True)
            _supervise_locked(job)
        if _read(job / 'progress.json')['status'] in _TERMINAL:
            _remove_login_agent(job)
        return 0


def _wait_for_worker(job, worker, deadline, registered):
    if not registered:
        return worker.wait(timeout=max(0.01, deadline - time.time()))
    while True:
        if (job / _REBOOT_REQUEST).is_file():
            return worker.poll()
        remaining = deadline - time.time()
        try:
            return worker.wait(timeout=max(0.01, min(remaining, 0.25)))
        except subprocess.TimeoutExpired:
            if time.time() >= deadline:
                raise


def _wait_for_previous_worker(job, deadline):
    with (job / 'worker.lock').open('a+b') as lease:
        while time.time() < deadline:
            try:
                fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                time.sleep(0.05)
            else:
                return
    raise ValueError('Previous worker did not exit before the job deadline')


def _complete(job, state, output):
    try:
        outcome = _read(output / 'result.json')
        _read(output / 'comparison.json')
        _read(output / 'assessment.json')
    except (FileNotFoundError, json.JSONDecodeError):
        return False
    if outcome['status'] != 'REVIEW_COMPLETE' or not (output / 'comparison.md').is_file():
        return False
    state.update(status='COMPLETE', comparison=str(output / 'comparison.md'),
                 assessment=str(output / 'assessment.json'))
    _record(job, state)
    return True


def _supervise(job, supervisor_fd=None):
    path = job / 'supervisor.lock'
    lease = path.open('a+b') if supervisor_fd is None else os.fdopen(supervisor_fd, 'a+b')
    with lease:
        if supervisor_fd is not None and not os.path.samestat(os.fstat(lease.fileno()), path.stat()):
            raise ValueError('Invalid supervisor lease')
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return _supervise_locked(job)


def _supervise_locked(job):
    settings = _read(job / 'job.json')
    progress = job / 'progress.json'
    state = _read(progress) if progress.is_file() else {'status': 'QUEUED', 'attempts': []}
    if state['status'] in _TERMINAL:
        return int(state['status'] == 'INCOMPLETE')
    if state['status'] == 'WAITING_FOR_REBOOT':
        pause = state['reboot_pause']
        boot = _boot_id()
        if boot == pause['boot_before']:
            return 0
        now = time.time()
        state['deadline_at'] = now + pause['remaining_seconds']
        pause.update(resumed_at=now, boot_after=boot)
        (job / _REBOOT_REQUEST).unlink(missing_ok=True)
    state.pop('worker_pid', None)
    deadline = state.setdefault('deadline_at', time.time() + settings['time_limit'])
    state.update(status='RUNNING', supervisor_pid=os.getpid())
    state.setdefault('supervisor_pids', []).append(os.getpid())
    _record(job, state)
    command = [sys.executable, '-B', '-m', __spec__.name, '_worker', '--job-dir', str(job), '--',
               '--input', str(job / 'packet.json'), '--previous', str(job / 'baseline')]
    recovery = []
    reason = 'restart_limit'
    try:
        if state['attempts']:
            previous = state['attempts'][-1]
            if 'exit_code' not in previous:
                if time.time() >= deadline:
                    state.update(status='INCOMPLETE', reason='time_limit')
                    _record(job, state)
                    return 1
                _wait_for_previous_worker(job, deadline)
                previous.setdefault('interrupted', 'supervisor_exit')
                _record(job, state)
            output = Path(previous['output'])
            if _complete(job, state, output):
                return 0
            recovery = _recover_attempt(previous)
        planned_stops = sum(attempt.get('interrupted') == 'planned_reboot' for attempt in state['attempts'])
        for index in range(len(state['attempts']) + 1, settings['max_restarts'] + planned_stops + 2):
            if recovery is None:
                reason = 'worker_failed'
                break
            if deadline <= time.time():
                reason = 'time_limit'
                break
            if (job / _REBOOT_REQUEST).is_file():
                _save_reboot_pause(job, state)
                return 0
            output = job / f'attempt-{index:02}'
            attempt = {'output': str(output)}
            if recovery:
                attempt[recovery[0][2:].replace('-', '_')] = recovery[1]
            state['attempts'].append(attempt)
            _record(job, state)
            worker = subprocess.Popen([*command, '--out-dir', str(output), *recovery], cwd=_ROOT,
                                      stdin=subprocess.PIPE, start_new_session=True)
            attempt['worker_pid'] = worker.pid
            state['worker_pid'] = worker.pid
            try:
                _record(job, state)
                code = _wait_for_worker(job, worker, deadline, 'input_hashes' in settings)
                if code is None:
                    _kill_group(worker)
                    attempt.update(exit_code=worker.wait(), interrupted='planned_reboot')
                    _save_reboot_pause(job, state)
                    return 0
            except subprocess.TimeoutExpired:
                _kill_group(worker)
                attempt['exit_code'] = worker.wait()
                reason = 'time_limit'
                break
            finally:
                if worker.poll() is None:
                    _kill_group(worker)
                    worker.wait()
                worker.stdin.close()
                state.pop('worker_pid', None)
            attempt['exit_code'] = code
            if code < 0:
                _kill_group(worker)
            _record(job, state)
            if code == 0:
                if not _complete(job, state, output):
                    raise ValueError('Completed worker did not produce the comparison reports')
                return 0
            recovery = _recover_attempt(attempt)
            if recovery is None:
                reason = 'worker_failed'
                break
    except (OSError, ValueError, KeyError, TypeError) as error:
        reason = str(error)
    state.update(status='INCOMPLETE', reason=reason)
    _record(job, state)
    return 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    start = commands.add_parser('start', help='Start one detached job')
    submit = commands.add_parser('submit', help='Register or reuse a background comparison')
    for launch in (start, submit):
        launch.add_argument('--input', type=Path, required=True)
        launch.add_argument('--previous', type=Path, required=True)
        launch.add_argument('--time-limit', type=int, default=300, help='Worker deadline across attempts in seconds')
        launch.add_argument('--max-restarts', type=int, default=1)
    start.add_argument('--job-dir', type=Path, required=True, help='New directory for job inputs and outputs')
    start.add_argument('--restart-controller', action='store_true', help='Use macOS launchd to restart the controller')
    submit.add_argument('--request-id', help='Reuse this request ID when resubmitting the same request')
    schedule = commands.add_parser('schedule-reboot', help='Pause a registered comparison until the next Mac login')
    schedule.add_argument('--job-id', required=True)
    jobs = commands.add_parser('jobs', help='List registered background comparisons')
    status = commands.add_parser('status', help='Read a comparison status without starting work')
    target = status.add_mutually_exclusive_group(required=True)
    target.add_argument('--job-dir', type=Path)
    target.add_argument('--job-id')
    target.add_argument('--latest', action='store_true')
    for registered in (submit, jobs, status, schedule):
        registered.add_argument('--jobs-dir', type=Path, default=_JOBS)
    for name in ('pause-for-reboot', '_supervise', '_worker', '_resume_at_login'):
        commands.add_parser(name).add_argument('--job-dir', type=Path, required=True)
    commands.choices['_supervise'].add_argument('--managed', action='store_true')
    commands.choices['_supervise'].add_argument('--supervisor-fd', type=int)
    commands.choices['_worker'].add_argument('arguments', nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    job_dir = getattr(args, 'job_dir', None)
    job = job_dir.resolve() if job_dir is not None else None
    try:
        if args.command == '_supervise':
            status = _supervise(job) if args.supervisor_fd is None else _supervise(job, args.supervisor_fd)
            return 0 if args.managed else status
        if args.command == '_resume_at_login':
            return _resume_at_login(job)
        if args.command == '_worker':
            arguments = args.arguments
            return _worker(job, arguments[1:] if arguments[:1] == ['--'] else arguments)
        if args.command in {'start', 'submit'}:
            if args.time_limit <= 0 or args.max_restarts < 0:
                parser.error('Time limit must be positive and restart limit must be nonnegative')
        if args.command == 'start':
            status = _launch(args.input, args.previous, job, args.time_limit, args.max_restarts, args.restart_controller)
        elif args.command == 'submit':
            status = _submit(args.input, args.previous, args.jobs_dir.resolve(),
                             args.time_limit, args.max_restarts, args.request_id)
        elif args.command == 'jobs':
            status = {'jobs': _listed_jobs(args.jobs_dir.resolve())}
        elif args.command == 'schedule-reboot':
            receipt = _registered_status(args.jobs_dir.resolve(), args.job_id)
            job = Path(receipt['job_dir'])
            status = _job_receipt(job, _read(job / 'job.json'), _schedule_reboot(job))
        elif args.command == 'pause-for-reboot':
            status = _pause_for_reboot(job)
        elif job is not None:
            status = _read(job / 'progress.json')
        else:
            status = _registered_status(args.jobs_dir.resolve(), args.job_id)
    except (OSError, ValueError, KeyError, TypeError) as error:
        if args.command == '_supervise' and args.managed:
            print(f'Controller stopped: {error}', file=sys.stderr)
            return 0
        parser.error(str(error))
    print(json.dumps(status, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

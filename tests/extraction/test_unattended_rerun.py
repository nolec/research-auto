import fcntl
import json
from hashlib import sha256
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import threading
import time

import pytest


def test_supervisor_automatically_resumes_a_killed_worker(tmp_path, monkeypatch):
    from src.extraction import unattended_rerun as runner

    (tmp_path / 'job.json').write_text(json.dumps({'time_limit': 10, 'max_restarts': 1}))
    worker = """
import json, os, signal, sys
from pathlib import Path
argv = sys.argv[1:]
def arg(name):
    return Path(argv[argv.index(name) + 1])
out = arg('--out-dir')
(out / 'v2').mkdir(parents=True)
if '--resume-from' not in argv:
    (out / 'v2' / 'progress.json').write_text('{"completed_requests":["tasks-01"]}')
    os.kill(os.getpid(), signal.SIGKILL)
assert arg('--resume-from') == out.parent / 'attempt-01' / 'v2'
(out / 'result.json').write_text('{"status":"REVIEW_COMPLETE"}')
(out / 'comparison.md').write_text('Comparison finished')
(out / 'comparison.json').write_text('{}')
(out / 'assessment.json').write_text('{}')
"""
    spawn = subprocess.Popen

    def stub(command, **options):
        assert options['start_new_session']
        assert command[3:5] == ['src.extraction.unattended_rerun', '_worker']
        return spawn([sys.executable, '-B', '-c', worker, *command[command.index('--out-dir'):]], **options)

    monkeypatch.setattr(subprocess, 'Popen', stub)
    assert runner._supervise(tmp_path) == 0

    state = json.loads((tmp_path / 'progress.json').read_text())
    assert state['status'] == 'COMPLETE'
    assert [row['exit_code'] for row in state['attempts']] == [-9, 0]
    assert state['attempts'][1]['resume_from'] == str(tmp_path / 'attempt-01' / 'v2')
    assert state['attempts'][0]['worker_pid'] != state['attempts'][1]['worker_pid']
    assert state['comparison'] == str(tmp_path / 'attempt-02' / 'comparison.md')


def test_recovery_uses_a_finished_v2_when_the_worker_dies_before_reporting(tmp_path):
    from src.extraction import unattended_rerun as runner

    (tmp_path / 'v2').mkdir()
    result = tmp_path / 'v2' / 'result.json'
    result.write_text('{"status":"REPLAY_COMPLETE"}')

    assert runner._recovery(tmp_path, -9) == ['--v2-result', str(result)]
    assert runner._recovery(tmp_path, 2) is None


def test_relaunched_supervisor_keeps_deadline_and_resumes_from_persisted_attempt(tmp_path, monkeypatch):
    import time

    from src.extraction import unattended_rerun as runner

    first = tmp_path / 'attempt-01'
    (first / 'v2').mkdir(parents=True)
    (first / 'v2' / 'progress.json').write_text('{"completed_requests":["tasks-01"]}')
    deadline = time.time() + 10
    (tmp_path / 'job.json').write_text(json.dumps({'time_limit': 300, 'max_restarts': 1}))
    (tmp_path / 'progress.json').write_text(json.dumps({
        'status': 'RUNNING', 'supervisor_pid': 99, 'supervisor_pids': [99],
        'deadline_at': deadline, 'attempts': [{'output': str(first), 'worker_pid': 100}],
    }))
    worker = """
import json,sys
from pathlib import Path
argv=sys.argv[1:]
def arg(name):
    return Path(argv[argv.index(name)+1])
out=arg('--out-dir')
assert out.name=='attempt-02'
assert arg('--resume-from')==out.parent/'attempt-01'/'v2'
out.mkdir()
for name in ('comparison.json','assessment.json'):
    (out / name).write_text('{}')
(out / 'result.json').write_text('{"status":"REVIEW_COMPLETE"}')
(out / 'comparison.md').write_text('Comparison complete')
"""
    spawn = subprocess.Popen

    def substitute(command, **options):
        return spawn([sys.executable, '-B', '-c', worker, *command[command.index('--out-dir'):]], **options)

    monkeypatch.setattr(subprocess, 'Popen', substitute)
    assert runner._supervise(tmp_path) == 0
    state = json.loads((tmp_path / 'progress.json').read_text())
    assert state['deadline_at'] == deadline
    assert len(state['attempts']) == 2
    assert state['attempts'][0]['interrupted'] == 'supervisor_exit'
    assert state['attempts'][1]['exit_code'] == 0
    assert state['supervisor_pids'][0] == 99
    assert state['status'] == 'COMPLETE'


def test_launchd_service_restarts_unexpected_exit_but_can_stop_cleanly(tmp_path, monkeypatch):
    import os
    import plistlib

    from src.extraction import unattended_rerun as runner

    def bootstrap(command, **options):
        assert command[:3] == ['/bin/launchctl', 'bootstrap', f'gui/{os.getuid()}']
        return subprocess.CompletedProcess(command, 0, '', '')

    monkeypatch.setattr(sys, 'platform', 'darwin')
    monkeypatch.setattr(subprocess, 'run', bootstrap)
    command = [sys.executable, '-B', '-m', 'src.extraction.unattended_rerun', '_supervise',
               '--job-dir', str(tmp_path), '--managed']
    service = runner._launchd(tmp_path, command)
    with (tmp_path / 'launchd.plist').open('rb') as stream:
        config = plistlib.load(stream)
    assert service['service'] == f'gui/{os.getuid()}/' + config['Label']
    assert config['KeepAlive'] == {'SuccessfulExit': False}
    assert config['RunAtLoad'] is True
    assert config['ProgramArguments'] == command

    monkeypatch.setattr(runner, '_supervise', lambda job: 1)
    assert runner.main(['_supervise', '--job-dir', str(tmp_path), '--managed']) == 0


def test_reboot_pause_preserves_only_remaining_budget_until_a_new_boot(tmp_path, monkeypatch):
    from src.extraction import unattended_rerun as runner

    first = tmp_path / 'attempt-01'
    (first / 'v2').mkdir(parents=True)
    (first / 'v2' / 'progress.json').write_text('{"completed_requests":["tasks-01"]}')
    (tmp_path / 'job.json').write_text(json.dumps({'time_limit': 300, 'max_restarts': 1}))
    progress = tmp_path / 'progress.json'
    progress.write_text(json.dumps({
        'status': 'RUNNING', 'supervisor_pid': 99, 'supervisor_pids': [99],
        'deadline_at': 1300, 'attempts': [{'output': str(first), 'worker_pid': 100}],
    }))
    now, boot = [1050], ['boot-before']
    monkeypatch.setattr(runner.time, 'time', lambda: now[0])
    monkeypatch.setattr(runner, '_boot_id', lambda: boot[0], raising=False)

    assert runner.main(['pause-for-reboot', '--job-dir', str(tmp_path)]) == 0
    paused = json.loads(progress.read_text())
    assert paused['status'] == 'WAITING_FOR_REBOOT'
    assert paused['reboot_pause']['remaining_seconds'] == 250

    worker = """
import sys
from pathlib import Path
argv=sys.argv[1:]
out=Path(argv[argv.index('--out-dir')+1])
assert out.name=='attempt-02'
assert Path(argv[argv.index('--resume-from')+1]) == out.parent/'attempt-01'/'v2'
out.mkdir()
for name in ('assessment.json','comparison.json'):
    (out / name).write_text('{}')
(out / 'result.json').write_text('{"status":"REVIEW_COMPLETE"}')
(out / 'comparison.md').write_text('Comparison complete')
"""
    spawn = subprocess.Popen

    def substitute(command, **options):
        assert boot[0] == 'boot-after', 'same boot should never launch the worker'
        return spawn([sys.executable, '-B', '-c', worker, *command[command.index('--out-dir'):]], **options)

    monkeypatch.setattr(subprocess, 'Popen', substitute)
    now[0] = 7000
    assert runner._supervise(tmp_path) == 0
    assert json.loads(progress.read_text()) == paused

    boot[0] = 'boot-after'
    assert runner._supervise(tmp_path) == 0
    result = json.loads(progress.read_text())
    assert result['status'] == 'COMPLETE'
    assert result['deadline_at'] == 7250
    assert result['reboot_pause']['resumed_at'] == 7000
    assert len(result['attempts']) == 2


def _comparison_inputs(directory, name):
    baseline = directory / f'baseline-{name}'
    baseline.mkdir()
    packet = directory / f'packet-{name}.json'
    records = [{'id': name, 'url': f'https://www.freelancer.com/projects/data-entry/{name}',
                'role': 'buyer', 'summary': 'Merge spreadsheet data', 'published_date': '2026-12-04'}]
    packet.write_text(json.dumps({'as_of': '2026-12-04', 'records': records}))
    intake = json.dumps({'records': records}).encode()
    (baseline / 'intake.json').write_bytes(intake)
    (baseline / 'result.json').write_text(json.dumps({
        'status': 'REVIEW_COMPLETE', 'decision_counts': {}, 'documents': 1,
    }))
    (baseline / 'assessment.json').write_text(json.dumps({
        'status': 'REVIEW_QUEUE', 'decision_counts': {}, 'documents': 1, 'candidates': [],
        'input_sha256': {'intake': sha256(intake).hexdigest()},
    }))
    return packet, baseline


@pytest.mark.parametrize('tokens', [('request-a', 'request-a'), ('request-a', 'request-b')])
def test_concurrent_submissions_share_one_supervisor_and_keep_both_receipts(tmp_path, tokens):
    packet, baseline = _comparison_inputs(tmp_path, 'a')
    jobs = tmp_path / 'jobs'
    started = tmp_path / 'supervisors'
    release = tmp_path / 'release'
    supervisor = """
from pathlib import Path
import sys, time
from src.extraction import unattended_rerun as runner
started, release = map(Path, sys.argv[1:3])
def finish(job):
    with started.open('a') as stream:
        stream.write(job.name + '\\n')
    deadline = time.monotonic() + 8
    while not release.exists() and time.monotonic() < deadline:
        time.sleep(.02)
    runner._record(job, {'status': 'COMPLETE', 'attempts': []})
    return 0
runner._supervise_locked = finish
raise SystemExit(runner.main(sys.argv[3:]))
"""
    submit = """
import subprocess, sys
from src.extraction import unattended_rerun as runner
script, started, release = sys.argv[1:4]
spawn = subprocess.Popen
def launch(command, **options):
    return spawn([sys.executable, '-B', '-c', script, started, release, *command[4:]], **options)
runner.subprocess.Popen = launch
raise SystemExit(runner.main(sys.argv[4:]))
"""
    command = [sys.executable, '-B', '-c', submit, supervisor, str(started), str(release),
               'submit', '--jobs-dir', str(jobs), '--input', str(packet), '--previous', str(baseline)]
    callers = [subprocess.Popen([*command, '--request-id', token], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True) for token in tokens]
    try:
        receipts = []
        for caller in callers:
            stdout, stderr = caller.communicate(timeout=10)
            assert caller.returncode == 0, stderr
            receipts.append(json.loads(stdout))
        job_id = receipts[0]['job_id']
        assert receipts[1]['job_id'] == job_id
        assert list(jobs.glob('bg-*')) == [jobs / job_id]
        release.touch()
        for _ in range(200):
            state = json.loads((jobs / job_id / 'progress.json').read_text())
            if state['status'] == 'COMPLETE':
                break
            time.sleep(.02)
        assert state['status'] == 'COMPLETE'
        assert started.read_text().splitlines() == [job_id]
        for token in set(tokens):
            completed = subprocess.run([*command, '--request-id', token], capture_output=True, text=True,
                                       check=True, timeout=10)
            assert json.loads(completed.stdout)['job_id'] == job_id
        assert started.read_text().splitlines() == [job_id]
    finally:
        release.touch()
        for caller in callers:
            if caller.poll() is None:
                caller.kill()
                caller.communicate()


def test_submit_recovers_unstarted_registration_and_rejects_request_conflicts(tmp_path, monkeypatch):
    from src.extraction import unattended_rerun as runner

    packet, baseline = _comparison_inputs(tmp_path, 'a')
    other_packet, _ = _comparison_inputs(tmp_path, 'b')
    jobs = tmp_path / 'jobs'
    launches = []

    class Interrupted(BaseException):
        pass

    def interrupt(*args, **kwargs):
        raise Interrupted

    monkeypatch.setattr(runner.subprocess, 'Popen', interrupt)
    with pytest.raises(Interrupted):
        runner._submit(packet, baseline, jobs, 300, 1, 'request-a')
    registered, = jobs.glob('bg-*')
    assert json.loads((registered / 'progress.json').read_text())['status'] == 'QUEUED'

    def launch(command, **options):
        launches.append(command)
        runner._record(registered, {'status': 'COMPLETE', 'attempts': []})

    monkeypatch.setattr(runner.subprocess, 'Popen', launch)
    receipt = runner._submit(packet, baseline, jobs, 300, 1, 'request-a')
    assert receipt['job_id'] == registered.name
    assert len(launches) == 1
    with pytest.raises(ValueError, match='different comparison'):
        runner._submit(other_packet, baseline, jobs, 300, 1, 'request-a')
    assert len(launches) == 1


def test_submit_recovers_lost_reply_while_supervisor_owns_the_lease(tmp_path, monkeypatch):
    from src.extraction import unattended_rerun as runner

    packet, baseline = _comparison_inputs(tmp_path, 'a')
    jobs = tmp_path / 'jobs'
    supervisor = []

    class LostReply(BaseException):
        pass

    def hand_off(command, **options):
        supervisor.append(os.dup(options['pass_fds'][0]))
        raise LostReply

    monkeypatch.setattr(runner.subprocess, 'Popen', hand_off)
    try:
        with pytest.raises(LostReply):
            runner._submit(packet, baseline, jobs, 300, 1, 'request-a')
        recovered = runner._submit(packet, baseline, jobs, 300, 1, 'request-a')
        assert recovered['status'] == 'QUEUED'
        assert len(supervisor) == 1
        assert list(jobs.glob('bg-*')) == [Path(recovered['job_dir'])]
    finally:
        for fd in supervisor:
            os.close(fd)


def test_status_targets_the_explicit_job_and_leaves_selection_to_the_caller(tmp_path, monkeypatch, capsys):
    from src.extraction import unattended_rerun as runner

    first_packet, first_baseline = _comparison_inputs(tmp_path, 'a')
    second_packet, second_baseline = _comparison_inputs(tmp_path, 'b')
    jobs = tmp_path / 'jobs'

    def finish(command, **options):
        job = Path(command[command.index('--job-dir') + 1])
        report = job / 'comparison.md'
        report.write_text(job.name)
        runner._record(job, {'status': 'COMPLETE', 'attempts': [], 'comparison': str(report)})

    monkeypatch.setattr(runner.subprocess, 'Popen', finish)
    first = runner._submit(first_packet, first_baseline, jobs, 300, 1, 'request-a')
    second = runner._submit(second_packet, second_baseline, jobs, 300, 1, 'request-b')
    assert first['job_id'] != second['job_id']

    def unexpected_launch(*args, **options):
        pytest.fail('Status lookup must not launch a process')

    monkeypatch.setattr(runner.subprocess, 'Popen', unexpected_launch)
    assert runner.main(['jobs', '--jobs-dir', str(jobs)]) == 0
    assert [job['job_id'] for job in json.loads(capsys.readouterr().out)['jobs']] == [
        second['job_id'], first['job_id'],
    ]
    assert runner.main(['status', '--job-id', first['job_id'], '--jobs-dir', str(jobs)]) == 0
    status = json.loads(capsys.readouterr().out)
    assert Path(status['comparison']).read_text() == first['job_id']
    assert status['input'] == str(first_packet)
    assert runner.main(['status', '--latest', '--jobs-dir', str(jobs)]) == 0
    assert json.loads(capsys.readouterr().out)['job_id'] == second['job_id']
    assert runner.main(['status', '--job-dir', first['job_dir']]) == 0
    assert json.loads(capsys.readouterr().out)['comparison'] == status['comparison']

    monkeypatch.setattr(runner.subprocess, 'Popen', finish)
    fresh = runner._submit(first_packet, first_baseline, jobs, 300, 1, 'request-c')
    assert fresh['job_id'] != first['job_id']
    assert runner._submit(first_packet, first_baseline, jobs, 300, 1, 'request-a')['job_id'] == first['job_id']


def test_exact_request_reuses_the_receipt_after_the_original_files_move(tmp_path, monkeypatch):
    from src.extraction import unattended_rerun as runner

    packet, baseline = _comparison_inputs(tmp_path, 'a')
    jobs = tmp_path / 'jobs'

    def finish(command, **options):
        job = Path(command[command.index('--job-dir') + 1])
        runner._record(job, {'status': 'COMPLETE', 'attempts': []})

    monkeypatch.setattr(runner.subprocess, 'Popen', finish)
    original = runner._submit(packet, baseline, jobs, 300, 1, 'request-a')
    packet_bytes = packet.read_bytes()
    packet.unlink()
    baseline.rename(baseline.with_name('moved'))
    assert runner._submit(packet, baseline, jobs, 300, 1, 'request-a') == original
    packet.write_bytes(packet_bytes + b' ')
    with pytest.raises(ValueError, match='different comparison'):
        runner._submit(packet, baseline, jobs, 300, 1, 'request-a')


def test_listing_keeps_old_skill_runs_and_ignores_unregistered_id_like_paths(tmp_path, monkeypatch, capsys):
    from src.extraction import unattended_rerun as runner

    jobs = tmp_path / 'background-jobs'
    monkeypatch.setattr(runner, '_JOBS', jobs)
    original = tmp_path / 'background.Earlier1' / 'job'
    lookalike = jobs / 'bg-0123456789abcdef'
    for job in (original, lookalike):
        job.mkdir(parents=True)
        (job / 'job.json').write_text('{"time_limit":300,"max_restarts":1}')
        runner._record(job, {'status': 'COMPLETE', 'attempts': []})

    assert runner.main(['jobs']) == 0
    entry, = json.loads(capsys.readouterr().out)['jobs']
    assert entry['job_id'] is None and entry['job_dir'] == str(original)
    assert runner.main(['status', '--latest']) == 0
    assert json.loads(capsys.readouterr().out)['job_dir'] == str(original)
    assert runner.main(['status', '--job-dir', str(lookalike)]) == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'COMPLETE'
    with pytest.raises(SystemExit) as failure:
        runner.main(['status', '--job-id', lookalike.name])
    assert failure.value.code == 2
    assert 'use --job-dir' in capsys.readouterr().err


def test_registered_job_pauses_and_runs_once_at_next_login(tmp_path, monkeypatch):
    from src.extraction import unattended_rerun as runner

    packet, baseline = _comparison_inputs(tmp_path, 'a')
    job = tmp_path / 'bg-0123456789abcdef'
    job.mkdir()
    runner._prepare_job(packet, baseline, job, {
        'time_limit': 30, 'max_restarts': 0, 'input_hashes': runner._input_hashes(packet, baseline),
    })
    boot = ['boot-before']
    monkeypatch.setattr(runner, '_boot_id', lambda: boot[0])
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path / 'home'))
    release = tmp_path / 'release'
    resume_started = tmp_path / 'resume-started'
    checkpoint = job / 'attempt-01' / 'v2'
    script = """
from pathlib import Path
import sys, time
release, resume_started = map(Path, sys.argv[1:3])
args = sys.argv[3:]
out = Path(args[args.index('--out-dir') + 1])
if '--resume-from' not in args:
    (out / 'v2').mkdir(parents=True)
    (out / 'v2' / 'progress.json').write_text('{"completed_requests":["tasks-01"]}')
    time.sleep(15)
    raise SystemExit(3)
assert Path(args[args.index('--resume-from') + 1]) == out.parent / 'attempt-01' / 'v2'
with resume_started.open('a') as stream:
    stream.write('resumed\\n')
deadline = time.monotonic() + 8
while not release.exists() and time.monotonic() < deadline:
    time.sleep(.02)
out.mkdir()
for name in ('comparison.json', 'assessment.json'):
    (out / name).write_text('{}')
(out / 'result.json').write_text('{"status":"REVIEW_COMPLETE"}')
(out / 'comparison.md').write_text('Comparison complete')
"""
    spawn = subprocess.Popen

    def worker(command, **options):
        assert command[4] == '_worker'
        return spawn([sys.executable, '-B', '-c', script, str(release), str(resume_started),
                      *command[command.index('--out-dir'):]], **options)

    def wait_for(path):
        stop = time.monotonic() + 5
        while not path.is_file() and time.monotonic() < stop:
            time.sleep(.02)
        assert path.is_file(), path

    monkeypatch.setattr(runner.subprocess, 'Popen', worker)
    initial = threading.Thread(target=runner._supervise, args=(job,), daemon=True)
    resumed = threading.Thread(target=lambda: runner._resume_at_login(job), daemon=True)
    duplicate = threading.Thread(target=lambda: runner._resume_at_login(job), daemon=True)
    initial.start()
    try:
        wait_for(checkpoint / 'progress.json')
        armed = runner._schedule_reboot(job)
        initial.join(timeout=5)
        assert not initial.is_alive()
        assert armed['status'] == 'WAITING_FOR_REBOOT'
        remaining = armed['reboot_pause']['remaining_seconds']
        assert 0 < remaining < 30
        plist = Path(armed['reboot_launch_agent'])
        config = plistlib.loads(plist.read_bytes())
        assert config['RunAtLoad'] and config['LimitLoadToSessionType'] == 'Aqua'
        assert config['ProgramArguments'][-3:] == ['_resume_at_login', '--job-dir', str(job)]
        assert runner._schedule_reboot(job) == armed
        assert runner._resume_at_login(job) == 0
        assert not resume_started.exists() and plist.exists()

        real_time = time.time
        monkeypatch.setattr(runner.time, 'time', lambda: real_time() + 3600)
        boot[0] = 'boot-after'
        resumed.start()
        wait_for(resume_started)
        duplicate.start()
        release.touch()
        resumed.join(timeout=5)
        duplicate.join(timeout=5)
        assert not resumed.is_alive()
        assert not duplicate.is_alive()
        result = runner._read(job / 'progress.json')
        assert result['status'] == 'COMPLETE'
        assert result['attempts'][0]['interrupted'] == 'planned_reboot'
        assert result['deadline_at'] - result['reboot_pause']['resumed_at'] == pytest.approx(remaining)
        assert resume_started.read_text().splitlines() == ['resumed']
        assert not plist.exists()
        assert runner._resume_at_login(job) == 0
        assert resume_started.read_text().splitlines() == ['resumed']
    finally:
        release.touch()
        initial.join(timeout=18)
        if resumed.ident is not None:
            resumed.join(timeout=10)
        if duplicate.ident is not None:
            duplicate.join(timeout=10)


def test_login_registration_can_be_retried_without_resetting_the_pause(tmp_path, monkeypatch):
    from src.extraction import unattended_rerun as runner

    job = tmp_path / 'bg-0123456789abcdef'
    job.mkdir()
    runner._record(job, {'status': 'WAITING_FOR_REBOOT', 'attempts': [],
                         'reboot_pause': {'boot_before': 'before', 'remaining_seconds': 29, 'paused_at': 100}})
    monkeypatch.setattr(runner, '_boot_id', lambda: 'before')
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    library = tmp_path / 'Library'
    library.touch()
    with pytest.raises(OSError):
        runner._schedule_reboot(job)
    after_error = runner._read(job / 'progress.json')
    assert after_error['reboot_pause']['remaining_seconds'] == 29
    assert after_error['reboot_registration_error']
    assert 'reboot_launch_agent' not in after_error

    library.unlink()
    armed = runner._schedule_reboot(job)
    assert armed['reboot_pause'] == after_error['reboot_pause']
    assert 'reboot_registration_error' not in armed
    assert Path(armed['reboot_launch_agent']).is_file()


def test_login_trigger_survives_transient_submitter_lock(tmp_path, monkeypatch):
    from src.extraction import unattended_rerun as runner

    job = tmp_path / 'job'
    job.mkdir()
    runner._record(job, {'status': 'WAITING_FOR_REBOOT', 'attempts': [],
                         'reboot_pause': {'boot_before': 'before', 'remaining_seconds': 29, 'paused_at': 100}})
    monkeypatch.setattr(runner, '_boot_id', lambda: 'after')
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    called = threading.Event()

    def complete(path):
        called.set()
        runner._record(path, {'status': 'COMPLETE', 'attempts': []})

    monkeypatch.setattr(runner, '_supervise_locked', complete)
    login = threading.Thread(target=lambda: runner._resume_at_login(job), daemon=True)
    with (job / 'supervisor.lock').open('a+b') as transient:
        fcntl.flock(transient, fcntl.LOCK_EX)
        login.start()
        login.join(timeout=.2)
    login.join(timeout=3)
    assert not login.is_alive() and called.is_set()


def test_interrupted_attempt_recovers_the_most_complete_prior_checkpoint(tmp_path):
    from src.extraction import unattended_rerun as runner

    earlier = tmp_path / 'earlier-v2'
    current = tmp_path / 'attempt-02' / 'v2'
    earlier.mkdir()
    current.mkdir(parents=True)
    (earlier / 'progress.json').write_text('{"completed_requests":["tasks-01"]}')
    (current / 'progress.json').write_text('{"completed_requests":[]}')
    (current / 'result.json').write_text('{"status":')
    attempt = {'output': str(current.parent), 'exit_code': -9, 'resume_from': str(earlier)}
    assert runner._recover_attempt(attempt) == ['--resume-from', str(earlier)]
    (current / 'progress.json').write_text('{"completed_requests":["tasks-01","grouping-scope-01"]}')
    assert runner._recover_attempt(attempt) == ['--resume-from', str(current)]


def test_cleanup_preserves_a_replaced_login_agent(tmp_path, monkeypatch):
    from src.extraction import unattended_rerun as runner

    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    job = tmp_path / 'job'
    job.mkdir()
    path = runner._login_agent(job)
    path.parent.mkdir(parents=True)
    config = {'Label': path.stem, 'ProgramArguments': ['/usr/bin/true', '_resume_at_login', '--job-dir', str(job)]}
    path.write_bytes(plistlib.dumps(config))
    with pytest.raises(ValueError, match='different configuration'):
        runner._remove_login_agent(job)
    assert plistlib.loads(path.read_bytes()) == config

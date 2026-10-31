"""Read-only, bounded public projection of one owner's actual development workspace.

This is a CLI-style viewer, not a PTY or a server shell. Reasoning parts and runtime
configuration are deliberately not projected. Candidate text is untrusted data.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path


def public_text(value, root=None, limit=12000):
    text = str(value or '')
    if root:
        for path in (str(root), Path(root).as_posix()):
            text = text.replace(path, '[workspace]')
    text = re.sub(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|$))', '', text)
    text = re.sub(r'[\x00-\x08\x0b-\x1f\x7f]', '', text)
    text = re.sub(r'CAPABILITY_READY:[a-zA-Z0-9_-]+', 'CAPABILITY_READY:[session-bound]', text)
    text = re.sub(r'''(?i)(?:Bearer\s+\S+|(?:api[_-]?key|token|secret|password|CODEARTS_CLI_(?:AK|SK))["']?\s*[=:]\s*["']?[^\s,;"']+)''', '[credential redacted]', text)
    text = re.sub(r'https?://[^\s<>"\']+', '[external address]', text)
    text = re.sub(r'(?:[A-Za-z]:[\\/]|/(?:home|root|opt|tmp|Users|var)/)[^\s"\'<>]+', '[private path]', text)
    text = re.sub(r'(?<![\w])[A-Za-z0-9_+/-]{32,}={0,2}', '[opaque value]', text)
    return text[:limit] + ('\n[显示已截断]' if len(text) > limit else '')


def _read(path, limit):
    if path.is_symlink() or not path.is_file():
        return b''
    with path.open('rb') as stream:
        return stream.read(limit)


def snapshot(root, job):
    directory = root / '.local/virtual-development' / job['id']
    # Shared .local may be a deployment symlink; job-controlled subpaths may not.
    source_dir = directory / 'source'
    if directory.is_symlink() or source_dir.is_symlink():
        return {'job_id': job['id'], 'status': 'UNKNOWN', 'records': [], 'files': [],
                'verification': None, 'truncated': False, 'detail': '工作区路径无法核验。'}
    clean = lambda value, limit=12000: public_text(value, root, limit)
    filename = 'policy.py' if job.get('capability') == 'energy_scheduler' else 'capability.py'
    records = []
    for index, event in enumerate(job.get('events', [])):
        records.append({'id': 'host-' + str(index), 'kind': 'host', 'label': '宿主监督器',
                        'text': clean(event.get('summary') or event.get('detail') or event.get('text') or event.get('message') or ''),
                        'time': event.get('at', job.get('created_at')), 'status': event.get('stage', '')})
    prompt = _read(directory / 'request.txt', 32000).decode('utf-8', 'replace')
    if prompt or job.get('instruction'):
        records.append({'id': 'prompt', 'kind': 'user', 'label': '输入给码道的完整任务',
                        'text': clean(prompt or job['instruction'], 32000), 'status': 'submitted'})
    raw = _read(directory / 'events.jsonl', 8 * 1024 * 1024)
    truncated = len(raw) >= 8 * 1024 * 1024
    for index, line in enumerate(raw.splitlines()):
        try:
            event = json.loads(line)
        except (ValueError, UnicodeError):
            continue  # An in-progress JSONL tail is not a completed event.
        if not isinstance(event, dict):
            continue
        part = event.get('part', {})
        if not isinstance(part, dict):
            continue
        record = {'id': 'cli-' + str(index), 'time': event.get('timestamp'), 'status': ''}
        if event.get('type') == 'text':
            record.update(kind='assistant', label='码道', text=clean(part.get('text')))
        elif part.get('tool'):
            state = part.get('state') or {}
            if not isinstance(state, dict):
                continue
            supplied = state.get('input') or {}
            if not isinstance(supplied, dict):
                continue
            # Never forward arbitrary command arguments or absolute paths verbatim.
            tool = part['tool']
            target = supplied.get('filePath') or supplied.get('path') or ''
            target = str(target).replace('\\', '/').split('/')[-1]
            target = target if target in ('policy.py', 'capability.py') else '[候选工作区]'
            command = '$ ls' if tool == 'bash' and supplied.get('command') == 'ls' else tool + ' ' + target
            record.update(kind='tool', label=clean(command, 160), status=clean(state.get('status'), 40),
                          text=clean(state.get('output') or state.get('error') or '', 5000))
        elif event.get('type') == 'step_finish':
            record.update(kind='step', label='码道轮次状态', text=clean(part.get('reason'), 80))
        else:
            continue  # Includes reasoning: never expose or manufacture private thought.
        records.append(record)
    if len(records) > 200:
        records = [r for r in records if r['id'] == 'prompt'] + records[-199:]
        truncated = True
    files = []
    for label, path, limit in [('request.txt', directory / 'request.txt', 32000),
                               ('source/' + filename, source_dir / filename, 16000),
                               ('verification.json', directory / 'verification.json', 100000)]:
        data = _read(path, limit + 1)
        if not data:
            continue
        too_big = len(data) > limit
        files.append({'path': label, 'bytes': path.stat().st_size, 'sha256': None if too_big else hashlib.sha256(data).hexdigest(),
                      'content': clean(data[:limit].decode('utf-8', 'replace'), limit), 'truncated': too_big,
                      'candidate': label.startswith('source/'), 'accepted': label.startswith('source/') and not too_big
                      and hashlib.sha256(data).hexdigest() == job.get('source_sha256')})
    verification = None
    data = _read(directory / 'verification.json', 100001)
    if data and len(data) <= 100000:
        try:
            value = json.loads(data)
            candidate = next((f for f in files if f['candidate']), None)
            # Only this schema is projected; arbitrary filesystem JSON is not public data.
            if value.get('schema') == 'development-verification-v1':
                verification = {'source_sha256': value.get('source_sha256'),
                                'current_bytes_match': bool(candidate and candidate['sha256'] == value.get('source_sha256')),
                                'passed': value.get('passed') is True,
                                'steps': [{'name': clean(s.get('name'), 100), 'passed': s.get('passed') is True,
                                           'detail': clean(s.get('detail'), 4000)} for s in value.get('steps', [])[:8]],
                                'cases': [{'name': clean(c.get('name'), 100), 'passed': c.get('passed') is True,
                                           'input': clean(json.dumps(c.get('input'), ensure_ascii=False), 2500),
                                           'output': clean(json.dumps(c.get('output'), ensure_ascii=False), 2500),
                                           'detail': clean(c.get('detail'), 500)} for c in value.get('cases', [])[:64]]}
        except (ValueError, TypeError, AttributeError):
            pass
    process = job.get('process') or {}
    return {'job_id': job['id'], 'source': job.get('source', 'UNKNOWN'), 'status': job['status'], 'detail': clean(job.get('detail')),
            'session_id': job.get('session_id'), 'records': records, 'files': files, 'truncated': truncated,
            'verification': verification, 'legacy_acceptance': job.get('tests') if not verification else None,
            'process': {k: process.get(k) for k in ('phase', 'cli_exit_code', 'verification_exit_code')},
            'command': '启动参数摘要：codearts run --sandbox --pure --model ' + clean(job.get('model', 'huaweicloud-maas/GLM-5.2')) + ' --format json --title [session-bound] [request.txt 中的完整任务]',
            'verification_command': 'python -B -m tools.personalization.development_verify --source [workspace]/source/' + filename
                                    + ' --capability ' + job.get('capability', 'brightness') + ' --report [workspace]/verification.json',
            'boundary': '按任务隔离目录与事后范围核验；非远程桌面或任意服务器终端，不宣称操作系统级强隔离。'}

"""Collect diverse, explicitly fictional dialogue trajectories using the real app."""
import argparse
import hashlib
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

from tools.personalization.app import PersonalizationApp
from tools.personalization.graph import memory_graph
from tools.personalization.planner import LocalPlanner
from tools.personalization.store import MemoryStore
from tools.personalization.virtual_home import VirtualHome


def collect(output):
    root = Path(__file__).resolve().parents[1]
    output = Path(output).resolve()
    if not output.is_relative_to(root / '.local') or output.exists():
        raise ValueError('Use a fresh directory inside ignored .local; never overwrite a resident database.')
    output.mkdir(parents=True)
    store = MemoryStore(output / 'examples.sqlite')
    home = VirtualHome(store)
    app = PersonalizationApp(store, LocalPlanner(), home)
    user = {'id': 'simulation-example', 'label': '示例住户（虚构）', 'device_ids': ['virtual-study-light', 'virtual-living-light', 'virtual-bedroom-light', 'virtual-kitchen-light']}
    scenes = [('阅读', '开灯', 'virtual-study-light'), ('专注', '开灯', 'virtual-study-light'),
              ('观影', '关灯', 'virtual-living-light'), ('睡前', '关灯', 'virtual-bedroom-light'),
              ('起床', '开灯', 'virtual-bedroom-light'), ('休息', '关灯', 'virtual-living-light')]
    run = 'diverse-examples-20261027'
    count = 0
    transcript = []

    def submit(text, device, day, hour):
        nonlocal count
        count += 1
        simulated = int(datetime(2026, 10, day, hour, count % 60, tzinfo=timezone(timedelta(hours=8))).timestamp())
        task = app.submit(user, {'request_id': f'example-{count}', 'session_id': f'example-session-{count}', 'device_id': device, 'text': text},
                          _simulation={'run_id': run, 'simulated_at': simulated})
        if task['status'] not in ('PENDING_CONFIRMATION', 'PENDING_AUTHORIZATION'):
            raise RuntimeError(f"Example {count} not actionable: {task['status']} / {task['detail']}")
        done = app.authorize(user, {'request_id': task['request_id'], 'approved': True})
        if done['status'] != 'SUCCESS':
            raise RuntimeError(f"Example {count} readback failed: {done['outcome']}")
        transcript.append({'source': 'SIMULATED', 'text': text, 'task': done})

    for name, target, device in scenes:
        submit(f'记住，{name}时保持{target}，结束后恢复自动。', device, 1, 7)
    for day in (2, 3, 4):
        for index, (name, target, device) in enumerate(scenes):
            for wording in (f'进入{name}状态。', f'我要{name}，帮我准备一下。', f'今天{name}先{target}，别改我的习惯。'):
                submit(wording, device, day, 8 + index * 2)
    learning = store.learning(user['id'], limit=1000)
    graph = memory_graph(store.list(user['id']), learning)
    graph['dataset'] = {'source': 'SIMULATED', 'label': '多场景模拟示例 · 虚构住户', 'run_id': run}
    (output / 'graph.json').write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding='utf-8')
    (output / 'dialogues.json').write_text(json.dumps(transcript, ensure_ascii=False, indent=2), encoding='utf-8')
    source_files = ['demo/simulate_memory_examples.py'] + ['tools/personalization/' + p + '.py' for p in ('app', 'planner', 'learning', 'graph', 'provenance', 'store', 'virtual_home')]
    report = {'source': 'SIMULATED', 'run_id': run, 'scene_count': len(scenes), 'episodes': learning['episode_count'],
              'tasks': count, 'model_calls': 0, 'all_readbacks_verified': True,
              'calendar': 'Fictional 2026-10-01 to 2026-10-04; captured_at remains actual collection time.',
              'source_sha256': {p: hashlib.sha256((root / p).read_bytes()).hexdigest() for p in source_files},
              'graph_sha256': hashlib.sha256((output / 'graph.json').read_bytes()).hexdigest()}
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    print(json.dumps(collect(parser.parse_args().output), ensure_ascii=False))

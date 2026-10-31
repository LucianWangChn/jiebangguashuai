"""Read-only projection of an operator-generated, isolated simulation artifact."""
import json

from .domain import AppError


def load_examples(path):
    if not path.is_file():
        return None
    if path.stat().st_size > 2_000_000:
        raise AppError('模拟示例文件超出范围。')
    graph = json.loads(path.read_text(encoding='utf-8'))
    if (graph.get('dataset', {}).get('source') != 'SIMULATED'
            or graph.get('semantics') != 'CONFIRMED_MEMORY_RELATIONS_NOT_NEURAL_WEIGHTS'
            or not 1 <= len(graph.get('nodes', [])) <= 1200):
        raise AppError('模拟示例来源无效。')
    episodes = [n for n in graph['nodes'] if n['type'] == 'episode']
    if not episodes or any(n.get('provenance', {}).get('kind') != 'SIMULATED_DIALOGUE' for n in episodes):
        raise AppError('示例经历必须标明模拟对话来源。')
    return graph

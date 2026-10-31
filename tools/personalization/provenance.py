"""Source labels reflect captured inputs, never reconstructed historical quotations."""
from .domain import AppError, identifier, now


def capture(text, *, derived=None, simulation=None):
    result = {'kind': 'DERIVED_REQUEST' if derived else 'USER_MESSAGE', 'captured_at': now(), 'text': text}
    if derived:
        result['origin_task_id'] = identifier(derived)
    if simulation is not None:
        if (not isinstance(simulation, dict) or set(simulation) != {'run_id', 'simulated_at'}
                or type(simulation['simulated_at']) is not int or simulation['simulated_at'] <= 0):
            raise AppError('模拟来源元数据无效。')
        result.update(kind='SIMULATED_DIALOGUE', simulation_run_id=identifier(simulation['run_id']), simulated_at=simulation['simulated_at'])
    return result

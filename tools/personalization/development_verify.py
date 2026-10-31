"""Host-owned compilation and independent behavioral verification worker.

Compiled candidates are never imported/executed. Behavior uses the bounded AST
interpreter. Emits a durable per-stage/per-case record, including failures.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import py_compile
from pathlib import Path

from .development import accept_candidate, apply_source
from .domain import AppError
from .energy import PureProgram, accept_energy, cases, verify_schedule


def verify(source_path, capability, report_path):
    raw = source_path.read_bytes()
    report = {'schema': 'development-verification-v1', 'source_sha256': hashlib.sha256(raw).hexdigest(),
              'passed': False, 'steps': [], 'cases': []}
    def stage(name, passed, detail):
        report['steps'].append({'name': name, 'passed': passed, 'detail': detail})
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    try:
        source = raw.decode('utf-8')
        py_compile.compile(str(source_path), cfile=str(report_path.with_suffix('.pyc')), dfile=source_path.name, doraise=True)
        stage('Python 语法编译', True, 'py_compile 退出成功；生成字节码但不执行候选。')
        if capability == 'energy_scheduler':
            program = PureProgram(source)
            stage('受限契约检查', True, '通过纯数据 AST 白名单；禁止候选导入、网络、进程和文件 IO。')
            for name, value, assertion in cases():
                row = {'name': name, 'passed': False, 'input': value, 'output': None}
                report['cases'].append(row)
                try:
                    result = program.run(copy.deepcopy(value))
                    row['output'] = result
                    verify_schedule(value, result)
                    if not assertion(result) or program.run(copy.deepcopy(value)) != result:
                        raise AppError('独立断言或确定性检查未通过。')
                    row['passed'] = True
                except Exception as exc:
                    row['detail'] = str(exc) if isinstance(exc, AppError) else type(exc).__name__
                    raise AppError('独立验收未通过：' + name + '；' + row['detail']) from None
        else:
            for power in ('ON', 'OFF'):
                for mode in ('AUTO', 'REMOTE'):
                    for value in (0, 50, 100):
                        state = {'power': power, 'control_mode': mode, 'brightness': 37}
                        report['cases'].append({'name': power + '/' + mode + '/' + str(value), 'passed': True,
                                                'input': {'state': state, 'value': value}, 'output': apply_source(source, state, value)})
        # Separate human-readable multi-appliance example: actual candidate output.
        if capability == 'energy_scheduler':
            household = {'capacity': 2600, 'base_load': [300]*6, 'prices': [8, 6, 2, 2, 5, 8], 'quiet_slots': [0, 1],
                         'devices': [{'id': name, 'watts': watts, 'duration': duration, 'earliest': 0, 'deadline': 6,
                                      'priority': priority, 'noisy': noisy} for name, watts, duration, priority, noisy in
                                     [('washer', 1000, 2, 8, True), ('dishwasher', 1500, 2, 6, True), ('water_heater', 1800, 1, 9, False)]]}
            output = verify_schedule(household, program.run(household))
            report['cases'].append({'name': '家庭联演：洗衣机/洗碗机/热水器', 'passed': True, 'input': household, 'output': output,
                                    'detail': '额外展示案例，非冻结验收计数；时段是模拟索引，不控制真实设备。'})
        accepted = accept_energy(source) if capability == 'energy_scheduler' else accept_candidate(source)
        stage('受限契约与独立验收', True, str(accepted['test_count']) + ' 项通过；没有导入或执行生成的 Python。')
        report.update(passed=True, acceptance=accepted)
    except Exception as exc:
        stage('停止验证', False, str(exc) if isinstance(exc, (AppError, py_compile.PyCompileError, UnicodeError)) else type(exc).__name__)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--capability', choices=('brightness', 'energy_scheduler'), required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    result = verify(args.source, args.capability, args.report)
    print(json.dumps({'passed': result['passed'], 'source_sha256': result['source_sha256'], 'steps': result['steps']}, ensure_ascii=False))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())

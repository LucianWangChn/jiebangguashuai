"""Render the fixed, side-effect-free CodeArts planning prompt for the demo."""

from __future__ import annotations

import argparse

from demo.semantic_bridge import BridgeKind, submit_natural_language

DEFAULT_FINALS_REQUEST = "\u6211\u60f3\u589e\u52a0\u4e00\u4e2a\u7a7a\u6c14\u8d28\u91cf\u4f20\u611f\u5668"


def render_plan_only_prompt(user_text: str) -> str:
    """Create a constrained prompt only for a previously classified plan request."""
    result = submit_natural_language(user_text)
    if result.kind is not BridgeKind.CODEARTS_PLAN:
        raise ValueError("PLAN_ONLY prompt requires a CODEARTS_PLAN semantic result")
    return f"""# OPC 现场 CodeArts PLAN_ONLY 演示

用户的原始需求：{result.original_text}

这是一次只读规划演示，不是实现或部署任务。请先阅读仓库的 AGENTS.md、README.md、book/ 当前状态、工程规则、相关 Registry 与参考资料；不能把示例、历史日志、模拟数据或猜测当作设备事实。

## 严格禁止

- 不编辑、创建、删除或格式化仓库文件；
- 不调用云端写接口、不注册设备、不修改 IoTDA；
- 不连接串口、不烧录、不复位、不控制实体设备；
- 不读取、显示、复制或请求任何凭据、Token、Cookie 或本机绝对路径；
- 不把未确认的设备、硬件、接口、拓扑或云映射写入工程资产。

## 只需输出

1. 需求分类：CREATE_DEVICE、EVOLVE_DEVICE，或因信息不足保持 UNKNOWN；
2. 当前证据与缺口：每一项标明已验证、未知或待用户确认；
3. 跨层影响：设备契约、Registry、固件、Gateway、Product Agent、Harmony、测试与验收；
4. 分阶段实施计划：R1/R2 软件工作、R3 云端变更前置条件、R4 实体操作前置条件；
5. 验收矩阵：每项明确软件、云端、烧录、启动、实体行为或 E2E 的证据等级，未执行保持 NOT_RUN；
6. 需要用户补充的最小信息与授权清单。

不要输出代码，不要声称任务已经实现，也不要把规划结论当作 AuthorizationGrant。
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="render a no-side-effect CodeArts PLAN_ONLY prompt")
    parser.add_argument("text", nargs="?", default=DEFAULT_FINALS_REQUEST)
    print(render_plan_only_prompt(parser.parse_args().text))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

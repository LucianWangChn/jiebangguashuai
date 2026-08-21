// translator.js —— 南向⇄北向双向映射（Device Contract 与传输层之间）
//
// 本阶段：
//   - 模拟源已经输出/接收 Device Contract JSON，translator 保持透明（identity）；
//   - 但统一入口在此，真实 IoTDA 源接入时只需替换映射实现，上层 HTTP/决策不变。
//
// 预留的 IoTDA 物模型映射（hardware/ws63/NOTES.md §契约适配边界，尚未实测）：
//   - power: ON  → brightness: 255；power: OFF → brightness: 0（物模型校正前的兼容映射，UNVERIFIED）
//   - 南向 brightness>0 → power: ON；否则 OFF。
// 因未实板验证，本文件不实现该映射的默认启用（保持透明），仅在注释记录。

'use strict'

/** 北向 Command → 南向载荷。当前（模拟源）透明返回。 */
function northToSouth(command) {
  // TODO(iotda): 当 source=iotda 时执行 power⇄brightness 映射
  return command
}

/** 南向消息 → 北向契约模型。当前（模拟源）透明返回。 */
function southToNorth(message) {
  // TODO(iotda): 当 source=iotda 时把 properties/report 等映射为 DeviceState
  return message
}

module.exports = { northToSouth, southToNorth }

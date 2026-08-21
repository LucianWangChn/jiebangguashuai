// event_memory.cj —— MemoryPipeline：只保存有来源、时间和作用域的语义事件（agent.memory 包）
//
// 对应 ARCHITECTURE.md「Memory Pipeline」：
//   - 只保存有来源、时间和作用域的语义事件，不保存凭据；
//   - 证据等级 E0-E5 见 book/ROADMAP.md：
//       E0 只有描述或代码；E1 软件测试/静态检查/构建通过；
//       E2 指定板卡烧录+启动标志；E3 真实链路成立；E4 真实输入与实体执行确认；
//       E5 端云 + 实体 + 回读 + 展示完整闭环。
//   - 本包不依赖 agent.contract / agent.adapter：Mock 环境下可得的最高证据是 E1
//     （软件层），不得把 E1 冒充 E4/E5（契约第 22 节物理验证边界）。

package agent.memory

import std.collection.*
import std.sync.*

/// 证据等级：E0（描述/代码）~ E5（完整闭环）。
public enum EvidenceLevel <: ToString {
    | E0
    | E1
    | E2
    | E3
    | E4
    | E5

    public func toString(): String {
        match (this) {
            case EvidenceLevel.E0 => "E0"
            case EvidenceLevel.E1 => "E1"
            case EvidenceLevel.E2 => "E2"
            case EvidenceLevel.E3 => "E3"
            case EvidenceLevel.E4 => "E4"
            case EvidenceLevel.E5 => "E5"
        }
    }

    public static func fromString(s: String): Option<EvidenceLevel> {
        match (s) {
            case "E0" => Some(EvidenceLevel.E0)
            case "E1" => Some(EvidenceLevel.E1)
            case "E2" => Some(EvidenceLevel.E2)
            case "E3" => Some(EvidenceLevel.E3)
            case "E4" => Some(EvidenceLevel.E4)
            case "E5" => Some(EvidenceLevel.E5)
            case _ => None
        }
    }

    public operator func ==(right: EvidenceLevel): Bool {
        return this.toString() == right.toString()
    }
}

/// 语义事件：时间（进程内单调毫秒）、来源、作用域、证据等级、描述。
/// 约定：time_ms 由记录方提供（进程内单调时钟，保证排序稳定）；
///       scope 形如 "device:room_node_01" / "run:<request_id>"；
///       source 形如 "user" / "tool:get_state" / "task:set_light" / "device:motion_changed"。
public struct SemanticEvent {
    public let time_ms: Int64
    public let source: String
    public let scope: String
    public let evidence: EvidenceLevel
    public let detail: String

    public init(time_ms: Int64, source: String, scope: String, evidence: EvidenceLevel, detail: String) {
        this.time_ms = time_ms
        this.source = source
        this.scope = scope
        this.evidence = evidence
        this.detail = detail
    }

    public func describe(): String {
        return "[${evidence.toString()}] ${time_ms}ms scope=${scope} source=${source}: ${detail}"
    }
}

/// MemoryPipeline：线程安全追加 + 查询。不保存凭据、原始日志或本机路径。
public class MemoryPipeline {
    private let mutex: Mutex = Mutex()
    private var events: ArrayList<SemanticEvent> = ArrayList<SemanticEvent>()

    public init() {}

    public func record(ev: SemanticEvent): Unit {
        mutex.lock()
        try {
            events.add(ev)
        } finally {
            mutex.unlock()
        }
    }

    public func count(): Int64 {
        mutex.lock()
        try {
            return events.size
        } finally {
            mutex.unlock()
        }
    }

    public func all(): ArrayList<SemanticEvent> {
        mutex.lock()
        try {
            let out = ArrayList<SemanticEvent>()
            for (e in events) {
                out.add(e)
            }
            return out
        } finally {
            mutex.unlock()
        }
    }

    public func byScope(scope: String): ArrayList<SemanticEvent> {
        mutex.lock()
        try {
            let out = ArrayList<SemanticEvent>()
            for (e in events) {
                if (e.scope == scope) {
                    out.add(e)
                }
            }
            return out
        } finally {
            mutex.unlock()
        }
    }

    public func bySource(source: String): ArrayList<SemanticEvent> {
        mutex.lock()
        try {
            let out = ArrayList<SemanticEvent>()
            for (e in events) {
                if (e.source == source) {
                    out.add(e)
                }
            }
            return out
        } finally {
            mutex.unlock()
        }
    }

    public func latest(): Option<SemanticEvent> {
        mutex.lock()
        try {
            if (events.size == 0) {
                return None
            }
            return Some(events[events.size - 1])
        } finally {
            mutex.unlock()
        }
    }
}

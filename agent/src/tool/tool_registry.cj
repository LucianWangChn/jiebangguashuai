// tool_registry.cj —— ToolRegistry（agent.tool 包）
//
// 工具声明：名称、输入、输出、风险等级、验证方法（契约第 15 节）。
// 注册：get_state / set_light / set_control_mode。
// 风险语义（ARCHITECTURE.md「HIGH_RISK_ACTIONS_REQUIRE_CONFIRMATION」）：
//   get_state        ReadOnly —— 只读快照，无副作用；
//   set_light        Medium   —— 改变执行器输出，需模式前置条件（REMOTE）+ 回读验证；
//   set_control_mode Medium   —— 改变自治边界（AUTO/REMOTE），需回读验证。
// 验证方法均为「get_state 回读」；软件层回读只到 E1，实体证据需独立验证链（契约第 22 节）。

package agent.tool

import agent.internal.*
import std.collection.*

/// 风险等级。
public enum RiskLevel <: ToString {
    | ReadOnly
    | Low
    | Medium
    | High

    public func toString(): String {
        match (this) {
            case RiskLevel.ReadOnly => "ReadOnly"
            case RiskLevel.Low => "Low"
            case RiskLevel.Medium => "Medium"
            case RiskLevel.High => "High"
        }
    }

    public operator func ==(right: RiskLevel): Bool {
        return this.toString() == right.toString()
    }
}

/// 工具声明：输入输出、风险、验证方法。
public struct ToolDescriptor {
    public let name: String
    public let inputs: String
    public let output: String
    public let risk: RiskLevel
    public let verification: String

    public init(name: String, inputs: String, output: String, risk: RiskLevel, verification: String) {
        this.name = name
        this.inputs = inputs
        this.output = output
        this.risk = risk
        this.verification = verification
    }

    public func describe(): String {
        return "${name}(inputs: ${inputs}) -> ${output} | risk=${risk.toString()} | verify: ${verification}"
    }
}

/// AgentTool 接口：所有工具都要声明名字与描述。
public interface AgentTool {
    func name(): String
    func descriptor(): ToolDescriptor
}

/// 工具注册表：登记声明 + 提供类型化访问。
public class ToolRegistry {
    private var tools: ArrayList<AgentTool> = ArrayList<AgentTool>()
    private var getState: Option<GetStateTool> = None
    private var getProfileState: Option<GetProfileStateTool> = None
    private var getEnvState: Option<GetEnvStateTool> = None
    private var setLight: Option<SetLightTool> = None
    private var setControlMode: Option<SetControlModeTool> = None

    public init() {}

    public func register(t: AgentTool): Unit {
        if (has(t.name())) {
            return
        }
        tools.add(t)
        match (t) {
            case g: GetStateTool => getState = Some(g)
            case g: GetProfileStateTool => getProfileState = Some(g)
            case g: GetEnvStateTool => getEnvState = Some(g)
            case s: SetLightTool => setLight = Some(s)
            case s: SetControlModeTool => setControlMode = Some(s)
            case _ => ()
        }
    }

    public func has(name: String): Bool {
        for (t in tools) {
            if (t.name() == name) {
                return true
            }
        }
        return false
    }

    public func count(): Int64 {
        return tools.size
    }

    public func list(): ArrayList<ToolDescriptor> {
        let out = ArrayList<ToolDescriptor>()
        for (t in tools) {
            out.add(t.descriptor())
        }
        return out
    }

    public func findBy(name: String): Option<AgentTool> {
        for (t in tools) {
            if (t.name() == name) {
                return Some(t)
            }
        }
        return None
    }

    public func getStateTool(): GetStateTool {
        match (getState) {
            case Some(g) => return g
            case None => throw ContractError("ToolRegistry: get_state tool is not registered")
        }
    }

    public func getProfileStateTool(): GetProfileStateTool {
        match (getProfileState) {
            case Some(g) => return g
            case None => throw ContractError("ToolRegistry: get_profile_state tool is not registered")
        }
    }

    public func getEnvStateTool(): GetEnvStateTool {
        match (getEnvState) {
            case Some(g) => return g
            case None => throw ContractError("ToolRegistry: get_env_state tool is not registered")
        }
    }

    public func setLightTool(): SetLightTool {
        match (setLight) {
            case Some(s) => return s
            case None => throw ContractError("ToolRegistry: set_light tool is not registered")
        }
    }

    public func setControlModeTool(): SetControlModeTool {
        match (setControlMode) {
            case Some(s) => return s
            case None => throw ContractError("ToolRegistry: set_control_mode tool is not registered")
        }
    }
}

# 持久服务与跨端确认契约

版本 `0.1-draft1`。这是 Product Agent 的增量接口；原 requests、authorizations、tasks、snapshot 四接口保持兼容。仓颉负责状态、授权与调用，Gateway SQLite 只提供原子记录，不规划、不执行动作。

## 部署和身份

`JBG_AGENT_CLIENTS_JSON` 为运行时 JSON 数组，每项只有 `token`、`principal`、`client_id`。Token 至少24字符，必须不同于旧 Agent 和 Gateway Token。两个客户端可绑定同一主体；请求中的 principal 必须等于 Token 绑定值。空数组关闭新接口的客户端访问。配置只在环境或 Git 忽略的本机文件中，不能写进客户端源码。

新增接口不接受 legacy Token。`principal`、`service_id`、`step_id`、`action_id`、`client_id` 为字母数字开头、随后字母数字下划线或连字符。服务及步骤 ID 最长40，action_id最长64，principal最长128。

## 用户接口

* `POST /api/v1/services`：`service_id, principal, steps` 必填。steps为1至8项 `{step_id, device_id, text}`；每项必须是当前已注册的精确灯光动作，步骤 ID 不重复。汽车命令未注册，不伪装为灯控。
* 可选 `confirmation_ttl_seconds` 默认300，范围1至86400；`execute_after` 默认当前 Unix 秒，`execute_before` 默认当前加3600秒。执行窗口必须非空且未来截止不超过30天。
* `GET /api/v1/services?service_id=...&principal=...` 查询同一服务，进程重启后仍从SQLite读取。
* `POST /api/v1/service-actions`：`service_id, principal, action_id, plan_revision, nonce, action` 全部必填。`action` 为 `APPROVE | DENY | EXECUTE`。

创建响应201，查询、确认响应200，错误沿用 `{ok:false, code, message}`。返回服务身份、存储version、plan_revision、status、nonce、confirmation_expires_at、执行窗口、步骤状态/result、last_action_id；确认后另返回服务端绑定的last_client_id和last_action_at。history及创建指纹不暴露。

plan_revision本版固定1，不提供修改计划接口。version是持久存储CAS版本，不是授权版本；不能用最新version替换原plan_revision。旧四接口的TaskStore仍是进程内；本契约下的服务和确认才是新持久范围。

## 状态与执行

创建为PENDING_CONFIRMATION。APPROVE/DENY校验票据有效期、nonce、主体和计划版本。DENY成为DENIED；APPROVE在窗口未到时成为CONFIRMED，在窗口内时成为RUNNING并执行。已CONFIRMED仅在窗口内接受显式EXECUTE，票据此时过期不撤销已保存的计划授权。本版没有后台到点自动执行。

RUNNING必须先和动作收据一起落库，才能调用原Product Agent的提交、授权、Planner、Tool和回读链。步骤request_id采用服务ID长度前缀编码，避免不同服务和步骤拼接碰撞。全部成功为SUCCESS；部分成功后确定失败为PARTIAL；不确定结果为UNKNOWN；完全确定失败为FAILED；执行前过窗为EXPIRED。首次票据过期或错过窗口返回409，不补执行。

同action_id、同语义内容重放先返回已有服务状态，即使票据后来过期也不再次执行；不同内容409。接受的动作记录由Token映射得到的client_id及服务端Unix秒，客户端不能指定来源字段。

数据库提交和设备副作用不是分布式事务。新进程读取遗留RUNNING时标记UNKNOWN，保留已记录步骤，停止后续动作；不自动重放或重发。人工查询新鲜设备状态后再安排新操作。本版限定一个Agent执行实例；多实例协调和后台调度另行开发。

## Gateway内部存储

`GET /v1/service-records?service_id=...&principal=...`；`POST /v1/service-records` 的正文为 `{service_id,principal,expected_version,snapshot,events,actions}`。expected_version=0创建；提交成功version加1，版本冲突或重复事件/动作ID为409。snapshot为仓颉拥有的opaque对象，event_id/action_id按服务唯一。快照、事件和动作收据在一个SQLite事务内提交。

此接口只允许带Gateway Token的loopback内部调用，移动端不可直接使用。持久目录默认 `.local/gateway/service-tasks.sqlite3`。网络或非法持久响应返回503，不以400归咎用户。身份与版本必须和Agent期待值一致。

## 验证边界

CLI平板/手机通道是独立进程软件客户端，用于验证跨端协议、真实仓颉进程与SQLite恢复。它不等于OpenHarmony HAP、Android Wear Engine、真手表或实车验证。新服务接口不改变CodeArts PLAN_ONLY、工程审批、设备能力或烧录权限。

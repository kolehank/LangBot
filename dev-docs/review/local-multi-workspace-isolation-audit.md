# 本地多 Workspace 隔离审计（P3）

> 日期：2026-12-18｜模式：只读审计 + 本机双空间实测｜代码：`rebrand` 工作区（基线 merge `0e269395d`，本地多空间改动未提交）
>
> 实测实例：默认空间 `15bbcacd…`、新空间 `1896d500…`；使用同一账号 + `X-Workspace-Id` 调用 API。

> 修复状态：G1/G2/G4/G5/G7 与基础生命周期已修复，详见 `dev-docs/review/local-multi-workspace-fixes-report.md`；本报告保留原始缺口基线。

## 1. 结论

**隔离基线是成立的**：账号必须属于目标空间，服务端按 `X-Workspace-Id` 解析 `RequestContext`；业务资源按 `workspace_uuid` 查询；API Key 绑定空间；WebSocket 在首帧携带 token + workspace_uuid 并做 membership 校验。实测跨空间读取默认空间的 bot/pipeline/provider 均返回 404。

**但离“可生产的多租户”还有明确缺口**：主要集中在旧版平台适配器缺少 Workspace 上下文、PostgreSQL/RLS 未验证、少数公开资源路由缺少成员校验、插件公开资源在本地多空间下直接 404、后台任务/无 workspace 调用、工作空间生命周期缺失。当前应先修 High/Medium 项，且默认只对可信内部用户开放。

## 2. 已确认的隔离（实测 + 代码）

| 项 | 证据 | 结果 |
|---|---|---|
| 跨空间 bot/pipeline/provider 读取 | 实测：默认空间资源带目标空间 header → 404；反向亦 404 | ✅ |
| 账号→空间解析 | `api/http/controller/group.py:_resolve_account_context` 读 `X-Workspace-Id` → `collaboration.resolve_account_workspace` 校验 active membership | ✅ |
| WebSocket | `pipelines/websocket_chat.py:84-138` 首帧 `workspace_uuid + token` 做 membership 校验；前端 `infra/websocket/WebSocketClient.ts:158-171` 传入当前空间 | ✅ |
| 插件按空间 | 实测两空间 `/api/v1/plugins` 各自返回本空间安装项；`_synchronize_workspace` 按 execution context 加载设置 | ✅ |
| 向量集合命名 | `vector/mgr.py:177-203` collection 名包含 instance + workspace + KB | ✅（新数据） |
| 存储对象 key | `storage/mgr.py:296-366` 校验 instance/workspace/generation/owner/opaque key | ✅（已归属对象） |
| 调度/告警遍历空间 | `schedule/engine.py:279-311` 按 entry.workspace；`alerts/service.py:186-220` 遍历 `list_active_execution_bindings` | ✅ |
| 插件 Runtime reconcile | 启动实测 `reconcile_projected_workspaces … workspaces=2 desired_installations=6` | ✅ |

## 3. 缺口清单

严重度：**H** = 阻断生产/可能越权或功能不可用；**M** = 功能/隔离不完整需修；**L** = 体验/工程债。

| ID | 级别 | 类别 | 证据（file:line） | 影响 | 建议修复 | 验证 |
|---|---|---|---|---|---|---|
| G1 | **H** | 功能隔离 | `build_app.py:297-300`：multi 模式下 `resolve_singleton_execution_context()` 直接抛 `WorkspaceRequiredError`；旧版来源适配器 `query_pool.add_query` 不传 execution_context：`platform/sources/telegram.py:496`、`discord.py:1621`、`lark.py:1240/3218`、`qqofficial.py:1203`、`wecombot.py:1174`、`dingtalk.py:1238/1363`；同类 `pipeline/aggregator.py:393` | 老平台（仅存在于 frozen `sources/` 的渠道：个人微信、KOOK、Matrix、Satori 等，以及部分旧路径）在任一多空间实例中消息处理会失败；不是数据泄漏而是 fail-closed 不可用 | BotManager 为每个 bot 注入 Workspace `ExecutionContext` 并传入 add_query；或明确把 legacy sources 标为多空间不支持并隐藏；`aggregator` 加 workspace scope | 在非默认空间创建微信/Telegram legacy bot，发消息，检查日志无 `WorkspaceRequiredError` 且回复正确 |
| G2 | **H** | 兼容/数据 | `vector/mgr.py:259-270`：legacy vector collection marker 仅在**单空间**策略下复用；`is_single_workspace` 在本地多空间为 false | 默认空间里已有的老知识库（带 legacy collection 标记）在开启多空间后可能读不到旧向量集合，检索为空/需重索引 | 允许“默认/本地空间”的 legacy marker（例如 workspace_uuid == canonical default 或所有 local Workspace 首次迁移时）后回退新命名；加迁移/回退说明 | 开启开关前后对同一旧 KB 做检索对比；检查 collection 名与命中数 |
| G3 | **H** | 数据库隔离 | `persistence/mgr.py:349-355`：本地多空间会**跳过** OSS PostgreSQL 单空间默认 tenant GUC；`POSTGRES OSS` 的 RLS 需要显式 `tenant_uow`；本次只在 SQLite 验证 | PostgreSQL 上可能大量普通查询失败（RLS 无 scope）或漏掉显式 scope；无法宣称 PG 可用 | 新增 PG 专用多空间集成测试；逐个检查 `execute_async`/`session_factory` 调用是否在 `tenant_uow`/discovery UoW 内；必要时为 `oss_compat` 多空间安装“显式 scope required”事件 | PG 上创建两空间、跑 bot/pipeline/KB/plugin/文件读写矩阵；确认无 RLS 报错/无跨空间行 |
| G4 | **H/M** | 后台任务 | `core/app.py:439`（session summaries 已遍历）；`alert_service`/`scheduler` 已按空间；仍需审计：`pipeline/aggregator.py:393`、GC/storage/execution-lease/survey/telemetry（telemetry 已关闭）、旧平台适配器内的定时任务；`build_app.py:297` 的无 scope 调用 fail-closed | 部分实例级/旧后台循环在 multi 下不工作（而非越权） | 给每个后台任务定义“按空间遍历”或“默认空间”语义，并在启动时记录收敛结果；对无 scope 调用加显式 workspace 或移除 | 启动日志 + 双空间跑 24h/定向：告警、定时、session summary、storage GC、plugin reconcile 均无漏/无错误 |
| G5 | **M** | 公开资源/成员校验 | `groups/files.py:44-75`：`/files/image/<key>` 只要当前空间有 `RESOURCE_VIEW` 即可；`storage/mgr.py:259-294` 只校验 key 的 workspace/generation，**不校验请求者是否属于该 workspace** | 已登录的其他空间用户/API Key 只要拿到某空间的 image URL（URL 可被转发、日志/引用泄漏）即可读取该空间的公开对象。不是枚举型越权，但不符合租户隔离预期 | 在该 route 上校验 `key` 解析出的 workspace 与 `request_context.workspace_uuid` 一致，或改为短时签名 URL（绑定 workspace + 用户/角色）；`/media` 也明确“公开”语义与保留期 | 用 B 空间 API key/账号请求 A 空间 image key；期望 403/404 |
| G6 | **L** | 公开缓存 | `groups/files.py:78-95` `/files/media/<filename>` 认证 NONE；`storage/media.py:142` 全局内容寻址 cache | 文件名可猜/被转发即可读取；内容哈希本身难枚举，但属于“公开对象”语义 | 明确这是公开媒体；加短 TTL/签名 token 或移除跨空间可复用的缓存路径 | 未签名文件名 + 其他空间上下文访问，确认行为符合文档 |
| G7 | **M** | 插件公开资源 | `groups/plugins.py:133-145` 在 multi 下 fail-closed；实测 `GET /api/v1/plugins/langbot-team/LocalAgent/icon` 返回 404（带 token 也 404） | 多空间下插件图标/静态资源/页面资源不可用，UI 体验破损 | 为公开插件资源设计“空间签名的 asset token”，或把官方插件图标前端内置；不要用“猜 Workspace” | 两空间插件列表图标、页面资源 via browser/Network |
| G8 | **M** | 安全/平台 | `plugin/connector.py:373-379` 本地多空间使用 `runtime_profile='shared'`；`sdk/.../worker_launcher.py:270-279` 在 macOS/Windows 降级为 per-plugin worker（无 nsjail/cgroup）；Linux 无 nsjail/cgroup 直接 RuntimeError | 本机可用，但隔离强度弱于 Linux shared；Linux 自托管若没 nsjail/cgroup 则启动失败 | 明确支持矩阵；生产 Linux 要求 nsjail+cgroup；桌面端标注“开发用途，工作区隔离依赖进程级授权”；或提供显式安全开关 | Linux 无 nsjail/有 nsjail 两环境启动；macOS 检查 warning 与插件隔离行为 |
| G9 | **M** | 设计/凭据 | `workspace/local_multi.py:359-430` 新空间复制 model provider 及 `api_keys`（非账户级共享）；跳过 `space-chat-completions` provider | 与“模型配置是账户级”的预期不一致；凭据副本多、轮换/撤销复杂；若源空间只有 Space Provider，新空间无模型，向导仍失败 | 决策：改为实例级共享 provider（按 Workspace 引用/委托授权），或保留副本并在 UI 明示；至少对“无自有 provider”给明确引导 | 创建新空间后 models/provider API key 可见性与轮换测试 |
| G10 | **M** | 功能完整性 | `local_multi.py:283-325` 创建空间只播种 `langbot-team/LocalAgent`；市场已关闭 | 新空间无法安装其他官方插件（知识库连接器、Runner、MCP 等），功能上限低；用户需本地上传/自建分发 | 提供本地上传/内网插件仓或“从已有空间复制指定插件”的显式选项；向导/插件页提示 | 新空间安装官方插件→知识库/Agent 全链路 |
| G11 | **M** | 生命周期 | `groups/workspaces.py:289` 仅创建入口且 multi 下拒绝；无 DELETE/PATCH/leave/transfer/最后 owner 保护 | 误建空间无法清理；owner 离职/转让无流程；成员退出缺失 | P2 实现 rename/delete/leave/transfer + 软删除清理与 last-owner guard | 创建→删除→数据级联；owner 转让；最后 owner 尝试删除被拒 |
| G12 | **M** | 配额 | `system.limitation`/并发是实例级；仅 `workspace_message_usage_daily` 有空间级 message quota；无 storage/extension 空间配额 | 一个空间可占满实例资源；无公平性 | 定义空间级资源/存储/插件配额并落到 `workspace_*`；否则文档明确“实例级共享” | 限制配额下的双空间压力测试 |
| G13 | **L** | API/MCP 功能 | `apikey.py:150-180` 全局 key 在本地多空间必须带 `X-Workspace-Id`；`api/mcp/mount.py:85-94` 调用 `authenticate_api_key(api_key)` 不传 header | 全局 API key 不能用于 MCP；文档/行为不一致 | MCP 读取 `X-Workspace-Id` 传入，或明确全局 key 不支持 MCP | 全局 key + MCP 带/不带 header |
| G14 | **L** | 遗留外部账户 | 前端已隐藏 Space 绑定/登录入口；但后端 Space OAuth 路由、`space_login_enabled` 仍按 DB space accounts 计算；账号页/部分死代码文案仍存在 | 若导入含 space 账户的旧库，登录页可能仍显示外部登录（但 URL 已空） | 在 `space.oauth_authorize_url`/`space.url` 为空时强制 `space_login_enabled=False`；逐步废弃死组件/文案 | 含 space 账户的库启动后登录页无 Space 入口 |
| G15 | **L** | Agent 运行铺底 | `persistence/tenant_uow.py:48-...` 的 tenant 表映射不含 `agent_run/agent_run_event/transcript/event_log`（它们用 `workspace_id`）；`transcript_store.py:127-195` 接受可选 workspace filter；`run_ledger_store.py:867-883 get_run` workspace 可选 | 不是 RLS 覆盖表；依赖调用方传 workspace。已发现 plugin pull 路径通过 `_run_scope_filters` 传；但 `get_run` 等可选，需确认外部入口没有暴露 | 把这几张表纳入 Workspace 作用域/RLS 或强制 workspace_id filters；补跨空间 run/transcript 读取测试 | 用 B 空间 token 读 A 的 run/transcript/conversation；期望 404 |
| G16 | **L** | 工程/发布 | `alembic/versions/0080_local_multi_workspace.py` 无自动化 upgrade/downgrade 测试；无多空间 E2E/隔离 CI；上游 seam 修改多 | 回归/升级风险；上游同步易冲突 | 加迁移测试（含 >1 空间 downgrade 拒绝）、隔离矩阵进 CI、seam 注释与回归 grep | CI |
| G17 | **M** | Box 多空间 | 本次仅验证目标空间 `/box/runtime-status` 200、sessions 空；Box 进程级实例锁/namespace/sandbox 与多空间 session 生命周期未做双空间实测；`box/config.py:45` 本地多空间不按 cloud_managed 处理 | 双空间同时使用 Box 时可能锁冲突/串会话/配额错 | 两空间并发 Box exec/session/checkpoint 测试；明确 global sandbox 归属与锁；必要时 cloud 化 local box 管理 | 双空间并发 sandbox/文件/超时恢复 |

## 4. 建议修复顺序（P3 子阶段）

1. **P3.1（安全/越权）**：G5 public image membership 校验；G7 插件公开资源策略；G15 agent run/transcript 强制 workspace；MCP 全局 key（G13，若保留）。
2. **P3.2（功能可用）**：G1 legacy sources execution context；G2 legacy vector；G4 后台任务审计/收敛；G17 Box 双空间。
3. **P3.3（平台兼容）**：G3 PostgreSQL RLS/UoW 全套；G8 支持矩阵与安全开关。
4. **P3.4（产品/工程）**：G9/G10/G11/G12 设计决策与实现；G16 测试/CI。
5. P2 改名/删除/退出/转让等生命周期在 P3.1-P3.3 稳定后一起上线。

## 5. 验收门槛（建议）

- 双空间跨租户矩阵：HTTP API（bots/pipelines/KB/models/plugins/monitoring/files/artifacts）、MCP、WebSocket、scheduler、plugin invocation、Box、Agent run/transcript；全部 fail-closed 或正确 scope。
- PostgreSQL 上重复上述矩阵；至少一次 fresh schema + upgrade from existing single-workspace DB。
- 默认空间旧数据（KB legacy vector、legacy storage）在开启多空间后可用；新空间不需要历史迁移。
- 关闭开关（只剩一个空间时）能回到单空间行为；多空间存在时 fail-closed 启动信息可操作。
- 前端 E2E：创建→切换→成员邀请→各自资源隔离→刷新/重登保持空间选择。

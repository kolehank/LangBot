# 本地多 Workspace 隔离修复报告（P3.1 → P3.2 → P3.3 → P2）

> 日期：2026-12-18｜分支：`rebrand`（改动未提交）
> 基线：`0e269395d` + 本次本地多空间未提交改动
> 审计报告：`dev-docs/review/local-multi-workspace-isolation-audit.md`

## 0. 结论

按审计缺口顺序完成了安全、功能、平台兼容和基础生命周期四批修复。当前状态：

- **已验证**：SQLite 双空间跨资源读取 404；公开图片 URL 跨空间读取 404；插件公开图标按空间可访问、未安装插件 404；**PostgreSQL 上创建/切换/跨空间 pipeline 读取隔离通过**；本地多空间后台单例 fallback 不再抛错；旧版来源适配器可通过 bot→workspace 解析拿到正确执行上下文。
- **仍保留/未完成**：完整 PostgreSQL 资源矩阵（KB/插件/Box/Agent run/文件）、Linux 无 nsjail 的 shared Runtime 支持矩阵、Box 双空间并发、部分后台 sweeps、删除后的数据清理策略、owner 转让 UI。
- 当前服务已在 `127.0.0.1:5300` 重新启动，启动无 ERROR；前端 `web/dist` 已重建。

## 1. P3.1 安全 / 越权

| 缺口 | 修复 | 证据/验证 |
|---|---|---|
| G5 `/files/image/<key>` 未校验请求者与对象所属空间 | `StorageMgr.resolve_public_object()` 新增 `workspace_uuid` 参数，key 的 Workspace 与当前 `RequestContext.workspace_uuid` 不一致直接拒绝；`groups/files.py` 传入当前空间 | 实测：默认空间上传图片 → 默认空间读取 200；同一 key 用目标空间 header 读取 **404** |
| G7 插件公开资源在 multi 下全部 404 | 公开 `icon`/`assets` 路由接收 `?workspace_uuid=`；本地多空间下按显式 Workspace 解析执行上下文，并校验该插件已安装在该空间（读取 `PluginSetting`，tombstone 不算）；Cloud multi 仍 fail-closed | 实测：`LocalAgent` icon + 目标空间 query → **200**；未安装在目标空间的 `WeKnoraAgent` → **404**；默认空间 → 200 |
| G7 前端插件 URL 缺少空间 | `BackendClient.getPluginIconURL/getPluginAssetURL` 自动追加当前 `workspace_uuid` query | `pnpm build` 通过 |
| G15 agent run/transcript 非 RLS 表 | 本次核对：插件 pull 路径通过 `_run_scope_filters` 传 workspace；API 服务在读取 run 后校验 workspace；`get_run` 仍保留可选 workspace 供内部恢复/管理路径。未做表级 RLS 改造，列为残留审计项 | 见 §5 残留 |

## 2. P3.2 功能可用

| 缺口 | 修复 | 证据/验证 |
|---|---|---|
| G1 旧版 `sources/` 适配器缺 ExecutionContext | 新增 **bot → execution context** 中央解析：`BotManager.execution_context_for_bot()` + `QueryPool.bot_context_resolver`；`add_query` 无显式 context 时先用 bot 的 Workspace，再走单例 fallback。未改 frozen sources | 新增单测 `test_bot_context_resolver_is_preferred_over_singleton_fallback`；`tests/unit_tests/pipeline/test_pool.py` 通过 |
| G2 旧 vector collection 标记在 multi 下被忽略 | `vector/mgr.py`：本地 Workspace（`source=local`）的 legacy collection marker 在多空间下继续复用，不再依赖单空间策略 | 代码修正 + vector 单测通过；默认空间旧 KB 检索待真实数据回归 |
| G4 后台无 workspace 调用 | 本地多空间下 `resolve_singleton_execution_context()` 不再抛 `WorkspaceRequiredError`，回退到默认本地 Workspace；真正 Cloud multi 仍 fail-closed；legacy 适配器优先走 bot context | 启动日志无 `WorkspaceRequiredError`；`pipeline` 单测通过；进一步的后台 sweep 审计见 §5 |
| G17 Box 双空间 | 本次仅验证目标空间 `/box/runtime-status` 200、sessions 接口 200；双空间并发 session/exec/checkpoint 未实测 | 见 §5 |

## 3. P3.3 平台兼容

| 缺口 | 处理 | 验证 |
|---|---|---|
| G3 PostgreSQL RLS | 确认 `_install_oss_postgres_tenant_scope` 在本地 multi 下跳过单空间默认 scope，显式 `tenant_uow` 生效。使用临时 PostgreSQL 15 容器 + 全新数据库启动 Core：初始化账号、默认空间、创建第二空间、bootstrap、跨空间 pipeline 读取均正常；无 RLS 权限错误 | 实测：PG 双空间 `/workspaces/bootstrap` 200、创建空间 200、默认 pipeline 用目标空间 header **404**、默认空间 200 |
| G8 shared runtime 支持矩阵 | 保留本地多空间 `runtime_profile=shared`；Darwin/Windows 自动降级 per-plugin worker（无 nsjail/cgroup，日志 warning）；Linux 仍要求 nsjail/cgroup；已在 macOS 实测插件 Runtime 双空间 reconcile `workspaces=2 desired_installations=6` | macOS 实测可运行；Linux 未实测 |

## 4. P2 生命周期 / 配额 / 创建边界

| 项 | 实现 | 验证 |
|---|---|---|
| 重命名空间 | `PATCH /api/v1/local-workspaces/<uuid>`（`workspace.update` + 当前空间匹配）→ `rename_local_workspace`；名称去空白、长度、同名冲突校验 | PG 实测重命名 200；前端菜单「重命名空间」 |
| 删除/归档空间 | `DELETE /api/v1/local-workspaces/<uuid>`（owner + `workspace.delete` + 当前空间匹配）→ 软归档（`status=archived`，数据保留）；**最后一个 active 空间不可归档** | PG 实测：删除多余空间 200；仅剩一个 active 时返回 **409 `workspace_last_active`** |
| 退出空间 | `POST /.../<uuid>/leave`（ACCOUNT_TOKEN）→ 非 owner 成员 active membership 置 removed；owner 必须先转让 | 代码路径完成，未做双账号邀请实测 |
| owner 转让 | `POST /.../<uuid>/transfer-owner`（owner + 当前空间 + target 为 active 成员）；旧 owner 降为 admin | API 已实现，无 UI |
| UI 管理入口 | 切换器 footer 增加「重命名 / 删除 / 退出」（当前使用系统 prompt/confirm，快速可用；UI 精修留 P2.1） | `pnpm build` 通过 |
| 创建边界 | 新空间仍按“全新安装”：仅默认 `LocalAgent` Runner + 模型 Provider/模型；不带 bot、pipeline、其他插件；不再复制 微信等旧内容 | 已按上轮反馈修正；新空间实测插件列表仅 LocalAgent |
| 配额 | `workspace_limits` 已按每个 Workspace 统计 bots/pipelines/extensions；消息配额按空间；未新增空间级存储配额（保留为实例级，报告中标注） | 文档记录 |

## 5. 验证汇总

| 检查 | 结果 |
|---|---|
| `ruff check`（本次改动 Python 文件） | ✅ 通过 |
| `check_module_graph.py` | ✅ 通过 |
| 后端定向单测：workspace/storage/vector/pipeline pool/api route/cloud bootstrap | ✅ 630+ passed；新增 G1 pool 测试、local_multi 策略/创建测试 |
| 前端 `pnpm build` / `pnpm test:unit` | ✅ build 通过；unit 335/335 |
| SQLite 实测 | ✅ 双空间 bot/pipeline/provider 404；image key 跨空间 404；plugin icon 按空间 200/404 正确 |
| PostgreSQL 15 临时实例实测 | ✅ 双空间创建/切换/bootstrap；跨空间 pipeline 404；无 RLS 错误 |
| 服务启动 | ✅ 5300 重启无 ERROR（除测试环境常见的 Box 实例锁 warning，来自与已有 Box Runtime 并存） |

> 注：PG 验证使用环境变量覆盖启动，LangBot 会把最终配置写回 `data/config.yaml`；本次已恢复本地 `api.port=5300`、`database.use=sqlite`、`database.sqlite.path=data/langbot.db`、`plugin.enable=true`、PostgreSQL URL 清空。若浏览器提示登录失效，重新登录即可（测试期间实例 JWT secret 被重写过）。

## 6. 剩余缺口（本报告范围外 / 需下一轮）

1. **PostgreSQL 完整矩阵**：bots/KB/文件/插件/Box/Agent run/transcript/RLS 多路径。
2. **Box 双空间并发**：session/exec/checkpoint/admission 同时运行；实例锁与 global sandbox 归属。
3. **Linux shared Runtime**：无 nsjail/cgroup 的启动行为与明确产品开关；是否允许非沙箱降级。
4. **后台 sweeps 全量审计**：GC/storage cleanup/execution lease/survey/legacy adapters 的 bot tasks 是否都带 workspace；`pipeline/aggregator.py` 已接入 bot resolver，其余需跑双空间长稳。
5. **G15 表级隔离**：agent_run/agent_run_event/transcript/event_log 仍用 `workspace_id` 且不在 `TENANT_TABLE_COLUMNS`（RLS）映射；内部查询需 workspace filter，建议后续纳入或补强制断言。
6. **删除语义**：当前为软归档，数据/存储/插件安装不清理；需要定义 retention/GC 与管理员恢复入口。
7. **owner 转让 UI**、成员邀请双账号实机测试、空间级存储/插件配额。
8. **前端生命周期**：目前 rename/delete/leave 用 prompt/confirm 快速落地，后续替换为正式对话框；transfer 仅 API。
9. **创建继承边界可选化**：目前固定“LocalAgent + 模型”；若需要“完全空白 / 指定插件 / 自定义配额”，需做成选项。
10. **G13/G14**：global API key 的 MCP 支持、遗留 Space 账户后端死代码/能力投影彻底收口。

## 7. 未提交文件清单（主要）

后端新增：`workspace/local_multi.py`（策略/部署/克隆/生命周期）、`cloud/local_multi.py`、`api/http/controller/groups/local_workspaces.py`、`alembic/versions/0080_local_multi_workspace.py`。

后端修改：`cloud/bootstrap.py`、`core/stages/build_app.py`、`workspace/service.py`、`api/http/controller/group.py`、`api/http/service/apikey.py`、`api/http/service/user.py`、`api/mcp/mount.py`、`box/config.py`、`box/service.py`、`persistence/mgr.py`、`plugin/connector.py`、`pipeline/pool.py`、`platform/botmgr.py`、`storage/mgr.py`、`vector/mgr.py`、`api/http/controller/groups/{files,plugins}.py`、`templates/config.yaml`。

前端新增：`infra/http/localWorkspaceClient.ts`、`hooks/useLocalWorkspaceCapabilities.ts`、`workspace-settings/LocalWorkspaceMenu.tsx`、`LocalCreateWorkspaceDialog.tsx`、`local-workspace-dialog-store.ts`、`i18n/local-workspace.ts`。

前端修改：`HomeSidebar.tsx`、`BackendClient.ts`、`AccountSettingsPanel.tsx`、`AlertsPanel.tsx`、`ProviderCard.tsx`、`invitations/accept/page.tsx`、`wizard/page.tsx`、`workspaces/select/page.tsx`、`i18n/index.ts`、各语言 locale（删除外部账号提示文案）。

SDK 修改：`sdk/src/langbot_plugin/runtime/plugin/worker_launcher.py`（Darwin shared→per-plugin worker 降级警告）。


## 8. 扩展市场只读开放（2026-12-18 追加）

按用户选择“先开放官方市场，只读/安装，禁自动升级”实施：

- 配置：
  - `plugin.enable_marketplace: true`
  - `space.url: 'https://space.langbot.app'`
  - 保持关闭：`space.models_gateway_api_url=''`、`disable_models_service=true`、`oauth_authorize_url=''`、`disable_telemetry=true`、`disable_release_check=true`
  - `plugin.marketplace_upgrade.plugins: []`：后台自动升级 sweep 不启动；用户只能手动安装/更新
- 前端：市场入口由 `enable_marketplace` 控制，硬刷新后扩展页/Runner/知识库引擎/Skill/MCP 市场可见；CloudServiceClient 从 system info 获取 `https://space.langbot.app`，CORS 已实测允许本机 origin。
- 验证：
  - `GET /api/v1/system/info`：`enable_marketplace=true`、`cloud_service_url=https://space.langbot.app`、`disable_models_service=true`
  - 通过 Application API `plugin.marketplace.search` 实测返回真实官方市场列表（含 `langbot-team` certified 插件）
  - 在目标空间实测安装 `RockChinQ/HelloPlugin`（任务 200），随后 `DELETE` 并清理数据，最终目标空间仅保留 `langbot-team/LocalAgent`
- 已知/接受风险：市场内容仍为 LangBot 官方生态（作者/文案/少量外链），插件/技能包来自上游；账号登录、发布、模型网关、遥测、更新检查保持关闭。若要完全白标/离线，需要后续自建镜像或本地官方插件目录。


## 9. P0 收尾（2026-12-18 追加）

- **P0-1 默认空间归档 fallback**：`WorkspaceService._select_local_default_workspace()` 只从 `active` 本地空间选择；默认空间被归档时自动选择其它 active 空间；无 active 空间则 fail-closed。归档同时将 `workspace_execution_states.state` 置为 `inactive`，避免 Plugin Runtime/后台任务继续选中已归档空间。新增单测覆盖 archived default + active sibling。
- **P0-2 创建原子性**：`create_workspace_for_account()` 使用实例级创建锁，串行化总数/账号拥有数校验与创建；创建后在同一服务步骤内完成默认插件（仅 LocalAgent）与模型配置克隆；任一步失败会归档新空间、清理已写入的插件/模型/执行状态并抛 `workspace_provision_failed`，不会留下可选择的半初始化空间。前端仍只负责创建后的 Plugin Runtime 同步（best-effort）。
- **隔离矩阵工具**：新增 `tools/runners/local_multi_isolation_matrix.py`，自动发现一个空间中的 bot/pipeline/provider 并用另一个空间 header 做只读探测；当前实例运行结果：`status=pass, cross_checks=11, failures=[]`。
- **P1 管理/配额现状**：重命名/归档/退出/owner 转让 API 与计划中的软删除语义已实现；前端 rename/delete/leave 使用 prompt/confirm（待正式对话框），owner 转让暂无 UI。bots/pipelines/extensions 按每 Workspace 计数限制；存储/沙箱/插件资源配额仍为实例级，未新增空间级配额。
- **最终检查（2026-12-18）**：后端定向单测 390 passed；前端 build 通过、unit 335/335；`ruff`/`check_module_graph` 通过；5300 重启无启动 ERROR；隔离矩阵 pass；市场只读安装保持开启，自动升级仍关闭。


## 10. PostgreSQL 资源矩阵与 Box 双空间验证（2026-12-18）

### PostgreSQL 全资源取样（临时 PG15，独立数据库）

- 启动：临时 PostgreSQL 15 + 全新数据库，`PLUGIN__ENABLE=false`；Core 启动无 RLS/权限错误。
- 初始化账号 + 创建两个本地空间（PG A / PG B）成功。
- 在 PG A 创建：bot、pipeline、model provider、API key、image（`file.image.upload`）；随后用 PG B 的 `X-Workspace-Id` 请求：
  - bot/pipeline/provider → **404**
  - API key 详情 → **404**
  - image key → **404**（PG A 自身 200）
  - `local_multi_isolation_matrix.py`：**pass，cross_checks=4，failures=[]**
- 未覆盖：knowledge base（PG 实例未安装 KnowledgeEngine 插件，创建需要 plugin id；插件被关闭）、Agent run/transcript、Box 沙箱、plugin runtime（本 PG 验证关闭了插件运行时）。
- 配置污染：PG 验证期间环境变量覆盖会写回 `data/config.yaml`；测试结束后已从备份恢复本地 `sqlite/5300/plugin enable/space marketplace` 配置。

### Box 双空间

- 本机实测两个 Workspace 的 `GET /api/v1/box/runtime-status` 均 **200**（docker backend available）。
- `GET /api/v1/box/sessions` 两空间均空；Box 没有公开的“创建/执行 sandbox session” HTTP 管理操作，实际双空间并发 sandbox/session/exec/checkpoint 无法通过 HTTP 直接触发。
- Box 单测：`tests/unit_tests/box` **538 passed**，1 个既有 hypothesis macOS `/private` 路径失败、3 个既有 cloud billing fixture error；没有发现多 Workspace 相关回归。
- **结论：Box 的 Workspace 作用域逻辑（admission/context）已有单测覆盖并通过；真实双空间并发沙箱仍未完成，列为上线前残留验证。**


## 11. Box 双空间 harness、PG 知识库与 Agent 表隔离补测（2026-12-18）

### Box 双空间集成 harness

- 新增 `tests/unit_tests/box/test_box_local_multi_workspace.py`，使用 in-process `BoxRuntime` + `InProcessBoxRuntimeClient(namespace_sessions=True)`：
  - 两个 Workspace 各自创建/绑定会话，物理 session id 不同；各自 `sessions` 只看到自己的逻辑会话。
  - 两个 Workspace 各自 `execute_tool` 成功；删除 A 的会话后 B 仍存在。
  - checkpoint head 元数据（`WorkspaceCheckpoints.current`）按 Workspace 隔离。
- 结果：**2 passed**；未发现需要修复的 Box 多空间缺陷。

### PostgreSQL 知识库（安装 LangRAG）

- 临时 PG15 实例启用插件运行时，在 PG A 安装 `langbot-team/LangRAG` 0.2.7 并创建知识库（`defer_initialization=true`）。
- 交叉验证：
  - A `GET /api/v1/knowledge/bases` 可见 KB；B 列表为空。
  - A `GET /api/v1/knowledge/bases/<kb>` 与 `/files` → **200**；B 同请求 → **404**。
  - A `GET /api/v1/knowledge/engines` 包含 LangRAG；B 为空（插件安装按 Workspace 隔离）。
- 结果：**KB 跨空间隔离通过**；未发现需要修复的缺陷。

### Agent run / transcript / event_log 表隔离

- 新增 `tests/unit_tests/agent/test_local_multi_workspace_agent_tables.py`，用真实 SQLite schema 写入 A/B 两个 Workspace 的同名 conversation 记录，验证：
  - `TranscriptStore.page_transcript` / `search_transcript`
  - `EventLogStore.page_events` / `has_events_before`
  - `RunLedgerStore.get_run(workspace_uuid=...)` / `list_runs(workspace_id=...)`
  - 均只返回指定 Workspace。
- 加固：`EventLogStore.get_event` 新增可选 `workspace_id` 过滤参数（向后兼容；`event_get` 仍保留原有 run scope 校验）。
- 结果：新增测试 **1 passed**；连同事件/运行 API 鉴权与 Box harness，相关测试 **20 passed**；无回归。

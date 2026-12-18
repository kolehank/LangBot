# 自托管（OSS）本地多 Workspace 方案

状态：提案（未实施）｜参考项目：WeKnora（Tenant=空间）

目标：在保持上游 LangBot 单 Workspace 为默认行为的前提下，为自托管实例提供类似 WeKnora 的**多空间创建、切换、成员/角色与邀请**能力；**把改动集中在新增文件里，上游文件只做极小的 seam 改动**，降低后续 `merge origin/master` 的冲突成本。

## 1. 一句话结论

LangBot 已经有完整的 Workspace 隔离内核（资源 `workspace_uuid`、membership/角色/邀请、`X-Workspace-Id`、`/workspaces/bootstrap`、前端切换器与选择页、RLS/UoW）。真正要改的是**策略层、少量把“多空间”等同于“Cloud 控制面”的判断、以及前端创建入口**。后端逻辑几乎都能放在新增模块里，上游预计只需碰 ~12 个文件、每个几行。

## 2. 现状（代码事实）

| 能力 | 已有实现 |
| --- | --- |
| Workspace 实体与状态/来源/类型 | `pkg/entity/persistence/workspace.py`（`LOCAL` / `CLOUD_PROJECTION`，`personal`/`team`，`active/suspended/archived/deleted`） |
| 策略 | `pkg/workspace/policy.py`：`SingleWorkspacePolicy(limit=1, multi_workspace_enabled=False)`；`CloudWorkspacePolicy(multi=True, 创建固定拒绝)` |
| 部署 | `pkg/cloud/bootstrap.py`：`OpenSourceDeployment`（返回 Single policy）、`VerifiedCloudDeployment`（Cloud policy） |
| 创建原语 | `workspace/service.py:create_local_workspace()`（已实现建空间+建 execution state+建 owner membership，仅被 policy 限流） |
| 列表/选择/切换 | `/api/v1/workspaces/bootstrap`（返回 account 的所有 membership）；`RequestContext` 从 `X-Workspace-Id` 解析并校验 active membership（`controller/group.py:_resolve_account_context` → `collaboration.resolve_account_workspace`）；前端 `bootstrapWorkspaceSession`/`selectWorkspace`/`switchWorkspaceAndReload`/`WorkspaceSwitcher`/`workspaces/select` 均已存在 |
| 成员/角色/邀请 | 5 个固定角色（owner/admin/developer/operator/viewer），按 workspace 的邀请/成员/改角色/移除接口已存在（`groups/workspaces.py`） |
| 启动注入 | `build_app.py`：单空间模式启动时 `ensure_singleton_workspace()` 并自动注入唯一空间；多空间模式走 Cloud 初始化（manifest/entitlement/directory projection/cloud catalog） |
| API Key | 已按 workspace 绑定并有 capabilities；`api.global_api_key` 在 multi 模式下被拒绝（`apikey.py:163`） |

**当前挡住自托管多空间的 3 个点**：

1. `SingleWorkspacePolicy` 的 `workspace_limit=1` 且 `multi_workspace_enabled=False`；`build_app` 里 `multi_workspace_enabled` 与 `VerifiedCloudDeployment` 绑死。
2. “多空间”标志在若干地方被当作“Cloud 控制面”的同义词使用（见 §4 雷区清单），直接打开会误触发 Cloud-only 行为或反向限制本地能力。
3. 前端 `showWorkspaceSwitcher` 只在 `workspaces.length > 1 || cloud_projection` 时显示，且没有“创建新空间”入口。

## 3. Policy 设计（重点）

### 3.1 新策略：`LocalMultiWorkspacePolicy`

放在新文件 `src/langbot/pkg/workspace/local_multi.py`（不修改 `policy.py` 行为；仅由新模块导出）：

```python
@dataclass(frozen=True, slots=True)
class LocalMultiWorkspacePolicy:
    workspace_limit: int = 20          # 总空间数上限，0 = 不限制（可配置）
    max_owned_per_account: int = 5     # 每账号可拥有的空间数上限
    self_service_creation: bool = True # 是否允许已登录账号自助创建空间
    members_enabled: bool = True
    invitations_enabled: bool = True
    fixed_rbac_enabled: bool = True
    multi_workspace_enabled: bool = True  # 走既有通用多空间路径
    local_directory: bool = True          # 本地账号目录（非 Cloud 控制面）

    def require_workspace_creation_allowed(self, current_workspace_count: int) -> None:
        if self.workspace_limit and current_workspace_count >= self.workspace_limit:
            raise WorkspaceLimitExceededError(...)
```

与 `CloudWorkspacePolicy` 的区别：`local_directory=True`，允许本地创建/删除/邀请；不要求 Cloud directory projection / entitlement / manifest。

### 3.2 新部署对象：`LocalMultiWorkspaceDeployment`

同文件定义，字段兼容 `OpenSourceDeployment`：

- `mode = 'oss'`（**保持 oss**：UI edition、前端 `edition === 'cloud'` 分支、Space/Cloud 专属功能、我们已关闭的云服务全部继续保持关闭）
- `persistence_mode = 'oss_compat'`（SQLite / PostgreSQL 单实例模式）
- `multi_workspace_enabled = True`、`workspace_policy = LocalMultiWorkspacePolicy(...)`
- `entitlement_provider = OpenSourceEntitlementProvider()`，`directory_provider/manifest_provider/model_catalog_provider/sandbox_config_provider/usage_reporter = None`
- `local_multi_workspace = True`（新增标记，用于让上游文件区分“本地多空间”和“Cloud 多空间”；Cloud/单空间部署默认 `False`）
- `validate_instance_config` 校验开关与 limit 类型，不触碰上游字段。

### 3.3 策略（部署）选择：唯一 seam

`pkg/cloud/bootstrap.py:resolve_deployment()` 的 `if not candidates:` 分支（未安装闭源 Cloud bootstrap 时），改为：

```python
if not candidates:
    deployment = resolve_local_deployment(instance_config)  # 新模块：读 system.multi_workspace.*
    deployment.validate_instance_config(instance_config)
    return deployment
```

- 配置写在 `templates/config.yaml` 的 `system` 下，新增约 8 行：
  ```yaml
  system:
    multi_workspace:
      enabled: true         # 本 fork 默认开启（D1 已定）；可改 false 回退单空间
      workspace_limit: 20
      max_owned_per_account: 5
      self_service_creation: true
  ```
  环境变量覆盖沿用现有 config 映射：`SYSTEM__MULTI_WORKSPACE__ENABLED` 等。
- 闭源 Cloud bootstrap 存在时逻辑完全不变（fail-closed 验证仍走原路径）。
- 关闭开关时逐字节保持现有单空间行为；若历史上已创建多个本地空间再关闭开关，启动时**fail-closed 报错**（`Multiple local workspaces exist while multi-workspace is disabled`），避免单空间自动注入选错空间。

### 3.4 通用“多空间行为” vs “Cloud-only 行为”的分流

新模块提供判定函数（不新增全局状态）：

```python
def is_local_multi(ap) -> bool: ...          # deployment.local_multi_workspace
def is_cloud_deployment(ap) -> bool: ...     # isinstance(deployment, VerifiedCloudDeployment) / mode == 'cloud'
```

上游里把 `multi_workspace_enabled` 当 Cloud 用的位置，改成 cloud 判断（每处 1–3 行），保留真正通用的多空间逻辑。

## 4. 雷区清单（必须在实施时逐项处理）

以下位置当前用 `multi_workspace_enabled` 作为“Cloud 控制面”代理；打开本地多空间时会产生错误行为，需要改为 `is_cloud_deployment` 或增加本地分支：

| 文件 | 现状 | 本地多空间需要 |
| --- | --- | --- |
| `core/stages/build_app.py:97,106,207` | multi 时创建 manifest refresh / entitlement resolver / directory projection / cloud model catalog；`:239` 还要求 `VerifiedCloudDeployment` | 这些 Cloud-only 块仅在 cloud 时启用；本地多空间只执行 `prime_startup_execution_bindings()` + 默认空间初始化 |
| `cloud/bootstrap.py:resolve_deployment` | 无 bootstrap 只返回 `OpenSourceDeployment` | 新增 §3.3 seam |
| `api/http/controller/group.py:711 _resolve_entitlement_revision` | multi 时强制要求 `entitlement_resolver` | local multi 返回 0（或提供 OSS entitlement resolver） |
| `workspace/service.py:637 _require_directory_projection` | multi 时要求 `directory_projection_service` 就绪 | 仅 cloud 要求；local multi 直接通过 |
| `api/http/service/user.py:226/255/342/1058` | `_uses_control_plane_directory` / Cloud 注册与 legacy token 判断使用了 multi 标志 | local multi 仍应走本地账号目录、本地注册/邀请、legacy token 兼容 |
| `api/http/controller/groups/plugins.py:144` | multi 时拒绝 legacy 无 Workspace 上下文的本地插件解析 | local multi 应要求/使用显式 `RequestContext.workspace_uuid`（不能回退单空间猜测） |
| `api/http/service/apikey.py:163` | multi 时全局 API Key 直接失效 | 决策：本地多空间下 `api.global_api_key` 是绑定默认空间，还是要求 `X-Workspace-Id` 指定空间（见决策点 D3） |
| `box/config.py:45`、`box/service.py:116` | `_cloud_managed = multi_workspace_enabled` | 仅 cloud 才标记 cloud-managed；本地多空间 Box 走本地 admission 策略 |
| `persistence/mgr.py:1649`、`skill/migration.py:124`、`vector/mgr.py:263`、`storage/migration.py:239`、`cloud/launch.py:185`、`mcp/mount.py:116` | 用 multi 标志区分 Cloud 行为/迁移/启动 | 逐个判定：Cloud-only 的改 cloud 判断；通用多空间保留并补本地多空间测试 |
| `workspace/collaboration.py:164/178` | multi 时无 `X-Workspace-Id` 必须报错 | **保留**（这正是本地多空间需要的 fail-closed 行为） |

> 实施前先写一个针对上述每个位置的单测（`is_cloud` vs `is_local_multi` 行为），避免只靠联调发现。

## 5. 后端产品接口（全部放新文件，不改 `workspaces.py`）

新建 `src/langbot/pkg/api/http/controller/groups/local_workspaces.py`。`groups/` 下的模块由 `importutil.import_modules_in_pkg(groups)` 自动加载，`@group.group_class('local_workspaces', '/api/v1/local-workspaces')` 自动注册，无需改上游注册代码。

| 路由 | 认证/权限 | 行为 |
| --- | --- | --- |
| `GET /capabilities` | 公开或 `ACCOUNT_TOKEN` | 返回 `{enabled, self_service_creation, workspace_limit, max_owned_per_account}`，供前端决定是否显示切换/创建入口（杜绝 UI 显示后端会拒绝的按钮，参考 WeKnora 的 capability projection） |
| `POST /` | `ACCOUNT_TOKEN` | 创建本地空间：仅接受 `name(1-128)`、`description(≤512)`、`type`（默认 team）；校验 policy 开关/总数上限/每账号拥有上限/名称冲突；`workspace_service.create_local_workspace(created_by_account_uuid=account.uuid)`（现有原语已自动建 owner membership）；返回 workspace payload。成功后可立即 `selectWorkspace` |
| `PATCH /{uuid}` | `permission=WORKSPACE_UPDATE`（且 `X-Workspace-Id == uuid`） | 重命名/改描述（需 `is_local_multi` 且 `workspace.source == 'local'`） |
| `POST /{uuid}/leave` | `ACCOUNT_TOKEN` + 当前空间匹配 | 成员主动退出非最后空间（owner 需先转让；阶段二） |
| `DELETE /{uuid}` | `permission=WORKSPACE_DELETE`（仅 owner）+ 当前空间匹配 | 软删除/归档（`status=archived`）；禁止删除自己唯一拥有的空间；数据清理走异步（阶段二） |
| `POST /{uuid}/transfer-owner` | owner + 当前空间匹配 | 转让给同空间 active 成员（阶段二） |

业务实现放新模块 `src/langbot/pkg/workspace/local_multi_service.py`（或 `local_multi.py` 内的 service 部分）：

- `ensure_default_local_workspace(ap)`：启动时若没有任何 local workspace，创建一个无 owner 的 `Default Workspace`（复用现有 `create_local_workspace(created_by=None)`）；有则不动。
- `create_workspace_for_account(ap, account, name, description, type)`：事务内校验 policy/统计/名称，创建空间 + execution state + owner membership；记录 operation log（可选）。
- `bootstrap_local_account` 适配：首次注册时若已有多个本地空间（边缘场景）应认领“默认/无 owner 的本地空间”，不再抛 `WorkspaceInvariantError`。实现为本地多空间分支调用新方法，上游 `workspace/service.py` 仅加 3 行 dispatch。
- 共享逻辑（名称、slug 校验、owner 保护、默认空间选择）全部在新模块；路由只做参数解析与调用。
- 现有 `/api/v1/workspaces/bootstrap`、`/workspaces/{uuid}/members|invitations` 全部复用，不改。

### 账户与邀请流

- 实例初始化：首个本地账号仍通过现有注册流程创建（`create_initial_account` → `bootstrap_local_account`），成为默认空间 owner。**注意**：`user.py` 当前把“multi_workspace_enabled”当成“必须 Cloud 目录”，本地多空间必须保留本地注册/邀请路径（见 §4）。
- 新成员：沿用现有“邀请 → 接受邀请 → 注册本地账号并加入目标空间”（`register_invited_account` / `accept_invitation` 已经按 invitation 的 workspace 绑定，不依赖单空间）。不新增“自助注册”，与现有 OSS 安全模型一致。
- 成员进入后的空间列表 = `/workspaces/bootstrap` 返回的 memberships；不新增会话协议。

## 6. 前端切换器设计（重点，尽量少动上游）

现有可复用：`WorkspaceSwitcher`（已支持 `footer` 插槽、现有切换逻辑）、`useWorkspaceBootstrap`、`workspaces/select` 页、`selectWorkspace` / `switchWorkspaceAndReload`、`X-Workspace-Id` 自动注入（`BaseHttpClient` 已带）。**无需引入 WeKnora 的 `X-Tenant-ID` 或新会话机制。**

### 6.1 上游文件只改 2 处

1. `web/src/app/home/components/home-sidebar/HomeSidebar.tsx`（约 6 行）：
   - 读取新 hook `useLocalWorkspaceCapabilities()`；
   - `showWorkspaceSwitcher = workspaces.length > 1 || currentWorkspace?.workspace.source === 'cloud_projection' || (localWorkspace.enabled && localWorkspace.can_see_switcher)`，本地多空间开启时即使只有 1 个空间也显示切换器（否则用户找不到创建入口）；
   - 给 `<WorkspaceSwitcher footer={<LocalWorkspaceMenu ... />} />` 传入新菜单组件（复用已有 `footer` 插槽，不改 `WorkspaceSwitcher.tsx`）。
2. `web/src/i18n/index.ts`（约 3 行）：合并新的本地多空间文案模块（避免改 9 个大 locale 文件）。

### 6.2 新增前端文件（全部新文件，无上游冲突）

| 新文件 | 作用 |
| --- | --- |
| `web/src/app/infra/http/localWorkspaceClient.ts` | 调 `/api/v1/local-workspaces/*`（复用 `backendClient.post/patch/delete` 或 `BaseHttpClient` 的公开方法），含 capability 类型与错误码映射；不修改 `BackendClient.ts` |
| `web/src/hooks/useLocalWorkspaceCapabilities.ts` | 一次性拉取 capabilities 并缓存（模块级 promise），返回 `{enabled, canCreate, limit, ...}`；请求失败时安全降级为 disabled（不阻塞单空间用户） |
| `web/src/app/home/components/workspace-settings/LocalWorkspaceMenu.tsx` | 作为 `WorkspaceSwitcher` 的 footer 菜单：`＋ 创建新空间`（capability 允许时显示）、`当前空间设置`（可选）；阶段二再加 重命名 / 退出 / 删除 |
| `web/src/app/home/components/workspace-settings/LocalCreateWorkspaceDialog.tsx` | 创建弹窗：name（必填 1-128）、description（可选）；提交后调 API → `await selectWorkspace(newUuid)`（已有 helper，会刷新 bootstrap 快照并初始化当前空间）→ `window.location.replace('/home/monitoring')`；失败按错误码提示（`workspace_limit`、`name_taken`、`creation_disabled`、`forbidden`） |
| `web/src/i18n/local-workspace.ts` | 新文案（zh-Hans/zh-Hant/en-US/ja-JP 等 9 语），在 `i18n/index.ts` 以 `localWorkspace` 命名空间合并 |
| `web/src/app/workspaces/select/` 内新增（可选，阶段一后可加） | 选择页上的「创建新空间」按钮（复用同一弹窗）；MVP 可先只在切换器里放 |

### 6.3 交互流程

1. 登录 → 现有 `bootstrapWorkspaceSession()`：
   - 1 个空间：自动选中，正常进入；
   - ≥2 个空间：返回 `selection-required` → 现有 `/workspaces/select` 选择页（已实现，无需改）。
2. 侧栏切换器下拉 → 列出全部空间（现有 `WorkspaceSwitcher` 逻辑），点击调用现有 `switchWorkspaceAndReload()`（清快照、设 active uuid、整页 reload 到安全地址），前端所有请求自动带 `X-Workspace-Id`。
3. 切换器 footer →「创建新空间」→ 弹窗 → API 创建 → `selectWorkspace(newUuid)` → 硬跳转到 `/home/monitoring`；新建空间直接在切换器列表出现。
4. 成员/邀请：切到目标空间后使用现有「空间设置 → 成员」面板（接口/面板已存在）。
5. 无能力/开关关闭时：切换器与创建入口表现与当前完全一致（单空间用户看不到切换器，若只有一个空间且开启本地多空间则可见）。

### 6.4 借鉴 WeKnora 的 UX 细节（只借模式，不搬代码）

- 切换后整页 hard reload + 跳安全入口（LangBot 已有 `switchWorkspaceAndReload`，保持）。
- 创建能力由后端 capability 投影决定 UI（不写死）。
- 阶段二可选：把「上次所在空间」持久化到服务端偏好（WeKnora `last_active_tenant_id`）、切换成功 toast 跨 reload（sessionStorage）、成员页的「创建空间」引导。LangBot 现有 localStorage active uuid + bootstrap 逻辑已够用，先不引入偏好服务端化。

## 7. 数据隔离与配置边界（需要一起确认/补测）

- **空间级（已按 workspace_uuid 存，需验证多空间下全部生效）**：bots、pipelines/agents、providers/models、knowledge bases + 向量集合、plugins/skills/MCP、workflows、schedules、monitoring/sessions、API keys、storage/files、workspace settings（语言/时区/search/render/sandbox）、message quota。
- **实例级（不改）**：账号/登录/安全策略、实例邮件、Space/云/Models 开关与白标配置、Plugin Runtime 进程、Box 宿主后端、`system.limitation` 基线、DB/config、默认渲染/检索全局默认。
- **必须补的隔离审计**（云模式的隔离测试不能直接证明 OSS SQLite 路径）：
  - 向量后端（Chroma/LangRAG/seekdb 等）的 collection/key 是否带 workspace 前缀，OSS 单空间时代是否隐式共享集合；
  - 文件/媒体存储路径、workspace/agent 文件目录、临时目录、plugin/box 文件隔离；
  - 后台任务：`build_app.py` 的 `resolve_singleton_execution_context()` 在 multi 下抛 `WorkspaceRequiredError`，需确认 schedules/alerts/上传清理/invitation cleanup/plugin reconcile 等每个实例级循环都有正确 workspace 归属（Cloud 是按 workspace 记录跑的；本地多空间若有没有 owner 的后台任务，需要一个明确的“主空间”策略或逐空间遍历）；
  - 全局 API Key 行为（决策 D3）；
  - workspace 级 setting 默认值/缓存 key 是否唯一带 workspace。
- **迁移**：无需 Alembic（表与列已在 0009+ 存在）。现有唯一 workspace 作为默认空间保留；`workspace_uuid` 数据不动。`ensure_default_local_workspace` 只在新装（无空间）时建默认空间。

## 8. 上游文件最小改动清单（预估）

| 上游文件 | 改动 | 约行数 |
| --- | --- | --- |
| `src/langbot/pkg/cloud/bootstrap.py` | `resolve_deployment` 无 Cloud 候选分支调用 `resolve_local_deployment` | ~5 |
| `src/langbot/pkg/core/stages/build_app.py` | Cloud-only 多空间初始化改按 `VerifiedCloudDeployment` 判断；加本地多空间启动分支（默认空间 + prime bindings） | ~15 |
| `src/langbot/pkg/api/http/controller/group.py` | `_resolve_entitlement_revision` local multi 返回 0 / 走 OSS 默认 | ~2 |
| `src/langbot/pkg/workspace/service.py` | `_require_directory_projection` 仅 cloud；本地多空间首次 bootstrap 认领默认空间 dispatch | ~4 |
| `src/langbot/pkg/api/http/service/user.py` | 区分 cloud directory vs local multi（`_uses_control_plane_directory` 等） | ~4 |
| `src/langbot/pkg/api/http/controller/groups/plugins.py` | legacy 本地插件解析在 local multi 使用显式 Workspace 上下文 | ~3 |
| `src/langbot/pkg/api/http/service/apikey.py` | 全局 API Key 的 local multi 策略 | ~3 |
| `src/langbot/pkg/box/config.py`、`pkg/box/service.py` | `_cloud_managed` 仅 cloud | ~2×2 |
| 其他雷区（`persistence/mgr.py`、`skill/migration.py`、`vector/mgr.py`、`storage/migration.py`、`cloud/launch.py`、`mcp/mount.py`） | 视审计结果每处 1–2 行条件收窄 | ~6 |
| `src/langbot/templates/config.yaml` | `system.multi_workspace.*` 配置块 | ~8 |
| `web/src/app/home/components/home-sidebar/HomeSidebar.tsx` | 切换器显示条件 + footer 传新菜单组件 | ~6 |
| `web/src/i18n/index.ts` | 合并新文案模块 | ~3 |
| （可选）`web/src/app/workspaces/select/page.tsx` | 选择页「创建新空间」入口 | ~5 |

**新增文件（不与上游冲突）**：

- 后端：`pkg/workspace/local_multi.py`、`pkg/workspace/local_multi_service.py`、`pkg/api/http/controller/groups/local_workspaces.py`，以及对应单测/集成测试文件。
- 前端：`infra/http/localWorkspaceClient.ts`、`hooks/useLocalWorkspaceCapabilities.ts`、`workspace-settings/LocalWorkspaceMenu.tsx`、`LocalCreateWorkspaceDialog.tsx`、`i18n/local-workspace.ts`。
- 合计上游改动 ~12–14 文件、≤80 行；其余全为新文件，冲突面最小。

## 9. 分阶段实施与工作量（1 人估算）

| 阶段 | 内容 | 估计 |
| --- | --- | --- |
| **P0 策略贯通（先做）** | 新 policy/deployment + 配置开关 + `bootstrap.py`/`build_app.py` seam；用 feature flag 开启后能启动、能通过 `/workspaces/bootstrap` 看到多 membership；单空间全量回归。处理 §4 雷区判定（先写单测）。 | 2–3 天 |
| **P1 创建/切换 MVP** | 新 group：capabilities + POST create；新 service（默认空间、owner membership、limit/名称校验）；前端 capability hook + footer 菜单 + 创建弹窗；`selectWorkspace` → reload；成员邀请沿用现有。 | 3–4 天 |
| **P2 管理能力** | PATCH 重命名、leave、DELETE/归档、owner 转让、选择页创建入口、操作日志；WeKnora 式策略（自助创建开关/上限）。 | 3–5 天 |
| **P3 隔离与背景任务审计** | 向量/文件/临时目录、后台循环、全局 API Key、Box/plugin、scheduler/alerts 逐项验证与修复；越权矩阵测试；单空间回归 + 并发/邀请边界。 | 4–7 天 |
| 合计 | MVP（P0+P1）约 **1 周**；含 P2 约 **1.5–2 周**；完整（含 P3）**2.5–3.5 周** | |

## 10. 验证清单

- 策略/部署：flag off 与现有单空间行为一致（现有测试全绿）；flag on 启动成功、默认空间被创建、legacy 本地账号/邀请路径正常（不被 Cloud 目录检查误伤）。
- 创建：未登录/无权限/关闭开关/超总数/超每账号上限/重名/非法名/超长描述被拒绝；创建者自动成为 owner；新空间出现在 bootstrap。
- 切换与越权：A 空间账号访问 B 空间资源（HTTP API、WebSocket、MCP、定时任务、插件/Box、文件、知识库/向量、监控）全部 fail-closed；未带 `X-Workspace-Id` 的会员请求返回 400；只读角色不能改空间/成员。
- 成员/邀请：在 B 空间邀请新账号 → 该账号注册并只看到 B 空间（或同时看到被邀请的其他空间）；角色变更/移除只作用于目标空间；owner 不能移除/降级最后一个 owner；邀请 token 跨空间使用失败。
- 前端：单空间+flag on 显示切换器与创建入口；多空间下拉切换整页 reload 且所有请求带新 `X-Workspace-Id`；创建后自动进入新空间；刷新页面保持当前空间；退出登录清空选择。
- 数据：跨空间不共享（重建索引/缓存后仍隔离）；已存在的默认空间数据在升级后可见可用。
- 工程：`python scripts/gates/check_module_graph.py`；新增模块遵守分层；web `pnpm build` + `pnpm test:unit` + 新增组件测试；后端新增/既有相关单测 + 集成测试；上游同步回归 grep 确认新改动只在受控 seam。

## 11. 风险与回退

- **上游同步冲突**：集中在 ~12 个上游文件的几行条件判断与 1 个前端文件；后续 upstream 改动这些文件时需人工合并。缓解：所有新逻辑在新模块、旧条件尽量改为 `is_cloud_deployment()` 调用（一行）、开关默认关闭可整体禁用。
- **隐藏的 Cloud 假设**：§4 已列 15+ 处，可能还有未列出的；P0 必须依赖全量单测 + 新写“local multi 冒烟”尽早暴露；若某处清理延误，先以 cloud-only 收窄并记录 TODO 清单。
- **背景任务无 workspace 归属**：最可能的功能回归点（定时任务/告警/队列在 multi 下抛 `WorkspaceRequiredError`）。方案是逐空间遍历或显式绑定“默认/主空间”，P0/P3 先验证再启用创建入口。
- **回退**：feature flag 关闭即回退单空间（要求 <2 个本地空间；≥2 时启动 fail-closed 并给出提示/手动归档指引）；不做 schema 变更，回退无需迁移。

## 12. 待拍板决策点

| # | 决策项 | 选项 | 建议 |
| --- | --- | --- | --- |
| D1 | 开关默认值 | A 默认关闭（需改配置开启）/ B 本 fork 模板默认开启 | **已定：B（模板默认 true，可配置关闭）** |
| D2 | 谁可以创建新空间 | A 任意已登录账号（WeKnora 自助模式，受 max_owned 限制）/ B 仅当前空间的 owner/admin / C 仅实例首个 owner | **已定：A（任意已登录账号，受 max_owned_per_account 限制）** |
| D3 | `api.global_api_key` 在本地多空间下 | A 失效（与 Cloud 多空间一致）/ B 绑定默认空间 / C 必须带 `X-Workspace-Id` 才生效 | **C**（兼容性与安全兼顾） |
| D4 | 阶段范围 | A MVP：创建+切换+成员邀请 / B 加 rename/leave/delete/owner 转让 / C 全量含配额与审计 | **已定：A（MVP 先上线，再 B）** |
| D5 | 空间配额/用量 | A 仅沿用现有 message-quota + 空间数/拥有数上限 / B 增加存储/资源配额（WeKnora 式） | **A**（后续再扩展） |
| D6 | 是否在 `/workspaces/select` 增加创建入口 | A 只放切换器 footer / B 两处都放 | **B**（后续小改） |


## 13. MVP 实施记录（P0 + P1 已落地，未提交）

按 D1（默认开启）、D2（任意已登录账号可创建）、D4（MVP：创建+切换+成员邀请）、D3=C、D5=A、D6=B 实施。

### 后端

**创建空间的内容边界（2026-12-18 修订）**：新空间按“全新安装”语义创建——不复制任何 bot、pipeline/Agent 或用户插件；只为向导准备默认 Runner（`langbot-team/LocalAgent`）；模型 Provider/模型配置（账户级设置）从创建者当前空间带过去，避免新空间无可用模型。此前的“全量插件继承”已收窄。

- 新增：
  - `src/langbot/pkg/workspace/local_multi.py`：`LocalMultiWorkspacePolicy`、配置读取、`ensure_default_local_workspace`、`create_workspace_for_account`、`workspace_capabilities`、错误类型
  - `src/langbot/pkg/cloud/local_multi.py`：`LocalMultiWorkspaceDeployment(OpenSourceDeployment)`、`resolve_local_deployment`
  - `src/langbot/pkg/api/http/controller/groups/local_workspaces.py`：自动注册的 `/api/v1/local-workspaces` 组（`GET /capabilities`、`POST /`）
  - `src/langbot/pkg/persistence/alembic/versions/0080_local_multi_workspace.py`：删除 `uq_workspaces_local_instance` 部分唯一索引，允许同一 instance 存在多个 `source='local'` 空间
- 上游最小改动（共 15 文件）：
  - `cloud/bootstrap.py`：无 Cloud bootstrap 时改调 `resolve_local_deployment`
  - `core/stages/build_app.py`：Cloud-only 多空间初始化按 `VerifiedCloudDeployment` 收窄；本地多空间启动建默认空间
  - `workspace/service.py`：`_require_directory_projection` 本地多空间跳过；`create_local_workspace` 首个空间使用 canonical uuid、后续空间使用 uuid4；多空间下 bootstrap 认领 default 空间
  - `api/http/controller/group.py`：本地多空间 entitlement revision 返回 0；API Key 认证传入 `X-Workspace-Id`
  - `api/http/service/apikey.py`：`api.global_api_key` 在本地多空间下必须带 `X-Workspace-Id` 才生效（D3=C）
  - `api/http/service/user.py`：控制面目录/legacy token/邮箱替换判断改用 Cloud 部署而非 multi 标志
  - `api/mcp/mount.py`：本地多空间 MCP API Key 不要求 Cloud entitlement resolver
  - `box/config.py`、`box/service.py`：`_cloud_managed` 仅 Cloud 部署
  - `persistence/mgr.py`：本地多空间跳过 OSS PostgreSQL 单空间默认 RLS 作用域
  - `workspace/service.py` / `cloud/bootstrap.py` / `build_app.py` 等见 git diff
  - `templates/config.yaml`：新增 `system.multi_workspace.{enabled:true, workspace_limit:20, max_owned_per_account:5, self_service_creation:true}`

### 前端

- 新增：`web/src/app/infra/http/localWorkspaceClient.ts`、`web/src/hooks/useLocalWorkspaceCapabilities.ts`、`workspace-settings/LocalWorkspaceMenu.tsx`、`LocalCreateWorkspaceDialog.tsx`、`local-workspace-dialog-store.ts`、`web/src/i18n/local-workspace.ts`
- 上游改动：`HomeSidebar.tsx`（capability hook、显示条件、footer 菜单项、挂载创建弹窗）、`web/src/i18n/index.ts`（合并 `localWorkspace` 文案）、`workspaces/select/page.tsx`（选择页创建入口）

### 验证

- 新建临时实例（独立 SQLite）启动 → 首次注册 → `/workspaces/bootstrap` 1 个默认空间 → `POST /api/v1/local-workspaces` 创建 Team B → bootstrap 变为 2 个（均 owner）→ 重名返回 409 `workspace_name_taken` → `GET /workspaces/current` 带 `X-Workspace-Id` 返回 Team B、不带 header 拒绝。
- 后端单测：workspace/cloud/api key/user service/box deployment + 新增 `tests/unit_tests/workspace/test_local_multi_workspace.py`（196 passed）；route registration/tenant scope/entitlement/frontend assets（16 passed）；llms/mcp/web_operations（136 passed）。
- 前端：`pnpm build`（tsc + vite）通过；`pnpm test:unit` 335/335。
- `ruff check`（新增/改动后端文件）通过；`check_module_graph.py` 通过。

### 已知 MVP 限制 / 后续（P2/P3）

- 未实现 rename / leave / delete / owner 转让（P2）；已创建空间暂不能删除/改名。
- 后台实例级任务与跨空间隔离（向量集合、文件/临时目录、Box、插件公开资源、PostgreSQL OSS RLS 多空间）仍需 P3 全量验证；`plugins._require_public_plugin_runtime_context` 在本地多空间下保持 fail-closed（无 token 的公开插件资源不可用）。
- `storage/migration.py` 的 legacy 公共媒体迁移与 `vector/mgr.py` 的 legacy collection 标记只在单空间复用；已有默认空间若含 legacy 标记需回归验证。
- 贡献/已有 DB：这次在本地开发库 `data/langbot.db` 上已执行到 revision `0080_local_multi_workspace`（`uq_workspaces_local_instance` 已删除）；需重启服务以加载新后端代码；此前启动的旧进程不会识别新接口。

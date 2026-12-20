# DSimbot 分支管理与上游同步流程

本仓库以 `langbot-app/LangBot` 为上游，DSimbot 的白标化改动需要可重复地接收上游更新，同时避免上游新代码把已关闭的托管服务、旧品牌或桌面更新链路带回来。流程参考 Octop 的 `oss` / `develop` / `main` 双轨做法和 WeKnora 的 `whitelabel/wisdomhub` 流程，结合 LangBot 当前三个远程落地。

## 1. 远程与分支职责

| 远程 | 地址 | 定位 |
|---|---|---|
| `upstream` | `https://github.com/langbot-app/LangBot.git` | 官方上游，只读；默认分支 `master` |
| `origin` | `https://github.com/kolehank/LangBot.git` | 公开白标线 / fork；GitHub CI 来源 |
| `dstech` | `https://git.dstyun.com/huang.ke/dsimbot.git` | 内网交付仓库；当前默认分支 `master` |

| 分支 | 流向 | 职责 |
|---|---|---|
| `rebrand` | 本地 → `origin` | **公开白标开发线**；唯一合并 `upstream/master` 的分支；所有白标产品改动先落这里 |
| `develop` | 本地 → `dstech` | **日常业务开发分支**（内网交付主线）；接收 `rebrand` 同步，日常业务/定制开发在这里提交；**永不推送 `origin`** |
| `sync/upstream-YYYYMMDD` | 临时分支 → `origin` PR / 合回 `rebrand` | 从 `rebrand` 切出，专门合上游、解冲突、跑回归 |
| `release/x.y.z` | `origin` / `dstech` | 发布候选：公开发布从 `rebrand` 切，内网交付从 `develop` 切；只做冻结、版本号和发布修复 |
| `origin/master` | GitHub | 公开发布基线；只接收 `release/*` 合并和 DSimbot tag |
| `dstech/master` | 内网 Git | 内网交付基线；只接收 `release/*` 合并和 tag |

规则：

1. **上游同步只在 `rebrand` 线上做**，且使用 `git merge`，不要 rebase、不要用 `read-tree`/复制树重建历史。merge 会保留与上游的 merge-base，下一次同步只处理增量。
2. **`rebrand` 是公开白标线**：不放入客户私有配置、内部评估截图或业务数据。真正内部的资料只留在 `develop` 和 `dstech`，或保持本地不提交（`RESEARCH.md`、`reports/` 已加入 `.gitignore`）。
3. **`rebrand → develop` 单向同步**。上游同步验证完成后，把 `rebrand` 合并进 `develop` 再推 `dstech`；`develop` 是日常业务开发分支，允许在 `develop` 直接提交业务/定制改动。内网通用修复回流公开线时只 `cherry-pick` 单个产品性提交；禁止 `git merge develop` 进 `rebrand`，否则内部资料进入公开历史。
4. `master` 不参与日常开发；发布通过 `release/*` 合入。公开发布从 `rebrand` 切 `release/*` 合入 `origin/master`；内网发布从 `develop` 切 `release/*` 合入 `dstech/master`。
5. 上游同步前工作区必须干净（`git status --porcelain` 为空）；同步脚本会检查。

## 2. 上游同步固定流程

### 推荐：同步脚本

```bash
git switch rebrand
git status --porcelain          # 必须为空
./scripts/whitelabel/sync-upstream.sh upstream/master
```

脚本会：

1. `git fetch upstream --prune`；
2. 打 `pre-sync-<时间>` 备份 tag；
3. 从 `rebrand` 切出 `sync/upstream-<时间>`；
4. `git merge --no-ff --no-commit upstream/master`，冲突时停在当前状态并打印文件；
5. 干净时提交 `sync: merge upstream/master @ <sha>`，并执行 `python3 scripts/whitelabel/check.py`。

脚本不会自动 push，也不会在冲突时自动提交。解完冲突后手工提交、跑回归，再把 `sync/upstream-*` 以 merge commit 合回 `rebrand`，不要 squash。

### 手动等价流程

```bash
git fetch upstream --prune
git switch rebrand
git status --porcelain
git tag -a pre-sync-$(date +%Y%m%d-%H%M%S) -m "before upstream sync"
git switch -c sync/upstream-$(date +%Y%m%d)
git merge --no-ff upstream/master

# 解冲突 → 回归 → 提交
python3 scripts/whitelabel/check.py
git commit -m "sync: merge upstream/master @ <upstream-sha>"

git switch rebrand
git merge --no-ff sync/upstream-YYYYMMDD

# 同步给日常业务开发分支
git switch develop
git merge --no-ff rebrand
git push dstech develop
```

## 3. 白标边界与冲突处理

白标策略：**显示层 + 出网收口 + 本地多空间能力**。深水区契约不动：PyPI/SDK 包名、`lbp`/`lbctl`、`LANGBOT_*` 环境变量、数据目录/`langbot.db`/`~/.langbot`、桌面 identifier `app.langbot.desktop`、`X-LangBot-*` 头、JWT issuer、`langbot-team/*` 插件 ID、API/MCP 工具名、DB schema、Docker 镜像名。

冲突按类型处理，不要无脑 `ours` 或 `theirs`：

| 类型 | 处理 |
|---|---|
| 上游新增功能、业务代码 | 以上游为基底，在其上重新补 DSimbot 白标/多空间增量 |
| 纯品牌文件（`branding.py`、`brand.ts`、index 标题、桌面文案/图标、i18n） | 保留白标侧，或按新上游内容重新生成 |
| 上游新增品牌字符串、托管 URL、遥测/更新入口 | merge 后跑 `check.py`，补进白标常量/默认配置；不要把旧服务重新打开 |
| 上游修改了白标已删除/关闭的功能 | 按既有决策继续关闭（Space 登录回调入口、Models 网关、遥测、版本检查、桌面自动更新、lbctl 上游下载） |
| 删除冲突（UD / DU） | 先用 `git log --oneline --diff-filter=D -- <path>` 查是否有白标决策提交，再决定跟随删除或恢复 |
| `uv.lock` / `pnpm-lock.yaml` | 默认跟随上游；除非白标确实改了依赖，否则不要手工回退锁文件 |

重点白标 seam 文件（同步后逐一确认）：

- `src/langbot/pkg/utils/branding.py`
- `web/src/app/infra/brand.ts`
- `src/langbot/templates/config.yaml`（当前策略：`plugin.enable_marketplace: true` + `space.url` 指向官方市场，`marketplace_upgrade.plugins: []` 禁自动升级；Models 网关、OAuth、遥测、版本检查、execution trace 保持关闭）
- `desktop/src-tauri/tauri.conf.json`、`desktop/src-tauri/src/updates.rs`、`desktop/scripts/fetch-lbctl.mjs`
- `web/index.html`、`desktop/index.html`、`web/src/i18n/**`、`desktop/src/locales/**`
- 沙箱镜像（已放入本仓库）：`docker/dsimbot-sandbox/`（源于 `langbot-app/dockerfiles` 的 `langbot-sandbox/`，镜像名 `dsimbot-sandbox`；上游更新时人工比对同步，CI `.github/workflows/build-sandbox-image.yml` 构建并发布 `ghcr.io/<owner>/dsimbot-sandbox`；自托管配置 `box.local.image: dsimbot-sandbox:latest`）
- 本地多空间增量：`src/langbot/pkg/workspace/local_multi.py`、`src/langbot/pkg/cloud/local_multi.py`、`groups/local_workspaces.py`、alembic `0080_local_multi_workspace.py`，以及上游 seam 文件（`workspace/service.py`、`groups/files.py`、`groups/plugins.py`、`pipeline/pool.py`、`platform/botmgr.py`、`storage/mgr.py`、`vector/mgr.py`、`plugin/connector.py`、`box/*`）。

`scripts/whitelabel/check.py` 会自动检查品牌常量、i18n 旧品牌残留、模板配置关闭项、桌面更新阻断、内置市场和构建产物中的上游服务 URL。上游新增白标规则时，把断言补进这个脚本。

## 4. 回归与发布

上游同步后至少执行：

```bash
python3 scripts/whitelabel/check.py
bash scripts/test-git-hooks.sh
git diff --check

# 按改动范围运行相关单测；以下为白标/多空间常见集合
uv run --frozen pytest -q tests/unit_tests/workspace tests/unit_tests/agent/test_local_multi_workspace_agent_tables.py tests/unit_tests/box/test_box_local_multi_workspace.py
cd web && pnpm test:unit && pnpm build
python scripts/gates/check_module_graph.py
```

发布流程：

1. 公开发布从 `rebrand` 切 `release/vX.Y.Z`；内网交付从 `develop` 切 `release/vX.Y.Z`，只做版本冻结和发布修复；
2. 在 `release` 上跑完整相关回归；
3. 公开线：`release` 以 `--no-ff` 合入 `origin/master`，在合并后的 commit 上打 DSimbot tag（如 `vX.Y.Z-dsimbot.N`，不要复用上游 tag）；
4. 内网交付：`release` 以 `--no-ff` 合入 `dstech/master` 并打 tag；推送前确认 `origin` 不含内部资料；
5. 发布后 `develop` 继续作为日常业务开发分支，定期合并 `rebrand`；公开线 `rebrand` 继续接收上游同步，必要修复从 `develop` cherry-pick 回 `rebrand`。

## 5. 防回归与防泄漏

- `scripts/whitelabel/check.py`：每次同步/推送的快速白标残留检查；
- `scripts/git-hooks/pre-push` + `scripts/install-git-hooks.sh`：公开远程（`origin`/GitHub）拦截非白标分支和 `RESEARCH.md`、`reports/*` 等内部路径，并在每次推送前运行白标 check；
- `.github/workflows/whitelabel.yml`：在 `master`、`rebrand`、`whitelabel/**`、`release/**`、`sync/upstream-*` 和 PR 上运行白标 check 与 hook 测试；
- 首次启用钩子：`./scripts/install-git-hooks.sh`。应急绕过：`SKIP_HOOKS=1`；只跳过 check：`SKIP_WHITELABEL_CHECK=1`。

## 6. 同步记录模板

每次同步在合并提交说明或记录中写清：

```text
upstream: upstream/master @ <sha> (YYYY-MM-DD)
base tag: pre-sync-YYYYMMDD-HHMMSS
decision: 全量 / 部分 / 跳过项
conflicts: <文件与取舍说明>
verification: check.py / hook tests / pytest / web build / module graph
follow-up: 待补白标、待回流提交、待交付 dstech 项
```

## 7. 首次启用建议（当前仓库状态）

- `rebrand` 已完成首次上游同步（merge `upstream/master @ 050d57218`），并合并回 `rebrand`。
- `dstech/develop` 已创建并与 `rebrand` 对齐，本地 `develop` 跟踪 `dstech/develop`；后续**日常业务开发在 `develop` 进行**。
- `rebrand` 只用于公开白标线、上游同步和需要进入公开版本的产品改动；上游同步后在 `rebrand` 验证，再合并到 `develop`。
- `origin/rebrand` 尚未推送；需要公开发布时再按发布流程推送 `rebrand` / `release/*`。

```bash
# 日常开发
git switch develop
# ... 提交业务/定制改动 ...
git push dstech develop

# 上游同步（在公开白标线）
git switch rebrand
./scripts/whitelabel/sync-upstream.sh upstream/master
# 解冲突/验证后合回 rebrand，再同步到 develop
git switch develop
git merge --no-ff rebrand
git push dstech develop
```

# AGENTS.md

本文件是给 Codex/后续 agent 的项目入口。目标是用最少阅读量快速定位上下文，同时保证代码、部署流程和项目文档持续同步演进。

## 先读什么

按任务类型渐进阅读，不要一上来把所有文档都塞进上下文。

- 产品/玩法/大功能：先读 `idea.md`、`TODO.md`、`docs/ai/progressive-execution.md`、`docs/decisions.md`。
- API/后端行为：先读 `docs/api.md`，再看 `backend/app/routers/*`、`backend/app/services/*`、`backend/app/models.py`、`backend/app/schemas.py`。
- 前端页面/组件：先读 `docs/frontend-architecture.md`，再看 `frontend/src/app/AppContent.tsx`、对应 `frontend/src/features/*`、`frontend/src/shared/common.tsx`。
- 部署/线上服务/端口：先读 `docs/deployment.md` 和 `docs/runbook.md`。
- 测试/回归/排障：先读 `docs/runbook.md` 的回归与常见问题部分。
- 项目总览：读 `README.md`，它只做入口，不替代更细文档。

## 项目边界

HeroCraft 是一个在线合成游戏，不是营销页或纯 Demo。核心体验是玩家用已发现对象进行合成、收集对象、设置阵容并参与异步战斗。改动时优先保护这些原则：

- 合成体验是主线，交易、广场、兑换、运营工具都不能让游戏退化成 pay-to-win。
- 玩家资产相关写入必须可回滚、可审计、可测试，包括发现对象、体力/次数、ELO、兑换码、广场次数。
- LLM 功能必须保留 mock/test 路径，测试不能依赖真实模型调用。
- 前端首屏应是可玩的游戏工作台，不做无功能的宣传页。

## 代码定位

后端：

- `backend/app/main.py`：FastAPI 应用入口、路由注册、lifespan。
- `backend/app/routers/`：HTTP API 路由。
- `backend/app/services/`：业务规则、事务边界、缓存、后台任务。
- `backend/app/models.py`：SQLAlchemy 模型。
- `backend/app/schemas.py`：请求/响应 schema。
- `backend/alembic/versions/`：数据库迁移。
- `backend/tests/`：pytest 回归。

前端：

- `frontend/src/App.tsx`：只保留入口包装，不放业务。
- `frontend/src/app/`：应用壳层、导航、hash tab。
- `frontend/src/features/`：按业务拆分页面与面板。
- `frontend/src/features/objects/ObjectLibrary.tsx`：`ObjectGrid`、`ObjectCard`、对象详情。
- `frontend/src/shared/common.tsx`：共享类型、常量、hooks、格式化与空/加载态。
- `frontend/src/api.ts`：API client。
- `frontend/src/db.ts`：IndexedDB 与本地偏好。
- `frontend/src/styles.css` 与 `frontend/src/styles/index.css`：当前样式入口，后续可继续拆模块。

## 文档更新纪律

只要行为、接口、流程或架构变了，就同步更新对应文档。文档更新要小步、贴近本次改动，避免复制大段重复内容。

- API 变更：更新 `docs/api.md`。
- 前端模块、组件职责、入口位置变化：更新 `docs/frontend-architecture.md`。
- 部署、端口、环境变量、Nginx、screen/systemd、发布命令变化：更新 `docs/deployment.md` 和 `docs/runbook.md`，必要时同步 `README.md`。
- 重要产品/技术取舍：在 `docs/decisions.md` 增加日期记录。
- 阶段性能力、完成状态或后续执行策略变化：更新 `docs/ai/progressive-execution.md`，必要时更新 `TODO.md`。
- 新脚本、新检查命令、新故障处理方式：更新 `docs/runbook.md`。

完成任何非纯内部重构前，做一次文档检查：这次改动会不会让现有文档过期？如果会，顺手更新。

## 开发规则

- 先读现有代码和局部模式，再动手。优先复用已有 service、schema、组件和样式约定。
- 数据库结构变化必须新增 Alembic 迁移，并考虑现有线上数据。
- 玩家资产、ELO、兑换码、广场次数、bitmap/发现事件必须保持事务一致，不要只改一边。
- 合成配方和对象创建走现有服务层，避免绕过 ID 连续性、缓存刷新和发现写入规则。
- 前端新页面优先放入对应 `features/*`；跨 feature 共享逻辑放 `shared/common.tsx` 或 `gameRules.ts`。
- `App.tsx` 保持轻量；导航新增或调整放 `frontend/src/app/tabs.ts` 和 `AppContent.tsx`。
- UI 使用既有 `ObjectCard`、工具栏、按钮、空状态和加载态模式，避免无关视觉重做。
- 不提交 `.env`、真实 API key、生产数据库、日志大文件或临时输出。

## 测试流程

按风险选择最小有效测试；发布或改跨模块行为前跑完整回归。

后端常用：

```bash
cd /ssd/herocraft
pytest -q backend/tests
pytest -q backend/tests/test_units.py
alembic -c backend/alembic.ini upgrade head
python backend/scripts/check_consistency.py
```

前端常用：

```bash
cd /ssd/herocraft/frontend
npm test
npm run build
VITE_API_BASE_URL=/api npm run build
```

快速选择：

- 纯规则改动：跑对应 unit/Vitest。
- API 或数据库改动：跑相关 pytest，加迁移检查。
- 前端组件/状态改动：跑 `npm test` 和 `npm run build`。
- 线上发布前：跑 `pytest -q backend/tests`、`npm test`、`VITE_API_BASE_URL=/api npm run build`。

## 部署流程

当前线上约定：

- `http://toogle.club:36024`：生产前端，Nginx 托管 `frontend/dist`。
- `http://herocraft.toogle.club`：CDN 入口，回源到本机 `36024`。
- `http://toogle.club:36034`：前端测试服务，Vite dev，源码热更新。
- `http://toogle.club:36025`：正式后端 API 与健康检查，浏览器端统一经当前来源 `/api` 访问。

生产前端发布：

```bash
cd /ssd/herocraft/frontend
VITE_API_BASE_URL=/api npm run build
restorecon -Rv /ssd/herocraft/frontend/dist
nginx -t
nginx -s reload
curl -I http://127.0.0.1:36024/
```

测试前端服务：

```bash
cd /ssd/herocraft/frontend
npm run dev -- --host 0.0.0.0 --port 36034 --strictPort
```

正式后端重启前先确认是否有迁移；有迁移先备份/升级，再重启服务。后端代码、配置或迁移修改并通过对应测试后，除非属于高危变更（例如破坏性迁移、批量数据修复、凭据/网络入口调整、不可逆资产写入），默认重启正式后端服务并做健康检查；高危时先暂停并向用户确认。当前 screen 检查命令：

```bash
screen -ls
ss -ltnp | grep -E ':(36024|36025|36034)\b'
curl http://127.0.0.1:36025/health
curl -i http://127.0.0.1:36024/api/plaza/status
```

注意：修改前端源码只会自动影响 `36034`；`36024` 必须重新 production build 才会变化。

## 完成检查

结束任务前确认：

- 代码已实现用户最新请求，不是旧上下文里的残留目标。
- 已运行与风险匹配的测试，并记录未能运行的测试。
- 后端代码、配置或迁移已修改且测试通过时，除高危变更外，已重启正式后端服务并验证健康检查。
- 涉及线上服务时，已验证端口、健康检查和静态资源。
- 涉及行为/接口/部署/架构时，已更新对应文档。
- 没有覆盖用户已有改动，没有使用破坏性 git/数据库操作。

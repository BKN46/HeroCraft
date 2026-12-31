# HeroCraft

HeroCraft 是一个基于合成、人物装备和异步 LLM 场景战斗的在线页面游戏。当前仓库已经具备首个可运行纵向切片：注册/登录、初始元素、全局合成缓存、IndexedDB 对象缓存、按场景保存阵容、异步战斗、场景胜场榜、好友/消息/兑换码基础接口，以及后续 AI 执行文档。

## 本地启动

完整启动与部署细节见 [docs/deployment.md](./docs/deployment.md)。如果使用 `.env`，启动前需要用 `set -a; source .env; set +a` 导入环境变量。

后端：

```bash
cd /ssd/herocraft
set -a; source .env; set +a
python -m uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

前端：

```bash
cd /ssd/herocraft/frontend
npm install
npm run dev
```

默认前端地址是 `http://localhost:5173`，后端 API 是 `http://localhost:8000/api`。

当前线上部署约定：`http://toogle.club:36024` 是 Nginx 托管的生产静态站，`http://herocraft.toogle.club` 可通过 CDN 访问同一站点，`http://toogle.club:36034` 是前端 Vite 测试服务；浏览器端 API 统一走当前来源的 `/api`。

## 验证

```bash
pytest -q backend/tests
cd frontend && npm run build
```

数据库迁移：

```bash
alembic -c backend/alembic.ini upgrade head
```

LLM 默认使用 mock 模式。真实环境可同时配置 DeepSeek、自部署 Qwen 与智谱官方 GLM，管理员在后台切换当前供应商；密钥和服务地址只保存在服务端 `.env`。

## 文档入口

- [AGENTS.md](./AGENTS.md)：Codex/后续 agent 的快速索引、文档更新纪律、开发/部署/测试流程。
- [idea.md](./idea.md)：原始产品设想。
- [TODO.md](./TODO.md)：完整构建任务拆解。
- [docs/ai/progressive-execution.md](./docs/ai/progressive-execution.md)：后续 AI 渐进式执行指南。
- [docs/api.md](./docs/api.md)：首版 API 地图。
- [docs/frontend-architecture.md](./docs/frontend-architecture.md)：前端模块拆分与 agent 索引地图。
- [docs/deployment.md](./docs/deployment.md)：本地启动与生产部署。
- [docs/decisions.md](./docs/decisions.md)：实现决策记录。
- [docs/runbook.md](./docs/runbook.md)：运行、测试与排障。

## 开源许可证

HeroCraft 源代码采用 GNU General Public License 第 3 版（仅此版本，`GPL-3.0-only`），完整条款见 [LICENSE](./LICENSE)。

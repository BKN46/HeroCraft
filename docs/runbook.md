# 运行手册

## 环境变量

复制 `.env.example` 到 `.env` 后按需调整。首轮开发默认 `HEROCRAFT_LLM_MOCK=true`，不消耗真实 LLM 额度。后端不会自动读取 `.env`，shell 启动前需要执行 `set -a; source .env; set +a`。

完整本地启动和生产部署步骤见 [deployment.md](./deployment.md)。

## 后端

```bash
cd /ssd/herocraft
set -a; source .env; set +a
python -m uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

对外调试端口：

```bash
cd /ssd/herocraft
set -a; source .env; set +a
HEROCRAFT_CORS_ORIGINS=http://localhost:36024,http://127.0.0.1:36024,http://toogle.club:36024,https://toogle.club:36024,http://localhost:36034,http://127.0.0.1:36034,http://toogle.club:36034,https://toogle.club:36034,http://toogle.club,https://toogle.club \
python -m uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 36025
```

迁移数据库：

```bash
alembic -c backend/alembic.ini upgrade head
```

健康检查：

```bash
curl http://localhost:8000/health
```

OpenAPI：

```text
http://localhost:8000/docs
```

## 后台任务与日志

后端启动时会创建后台调度器，默认任务：

- 每 10 分钟刷新 Solo/小队排行榜缓存。
- 每小时执行当前赛季维护，归档旧 active 赛季并在需要时重置 ELO。
- 每 30 分钟执行 bitmap/发现事件与 recipe cache/SQLite 一致性检查。

可通过环境变量调整：

```bash
HEROCRAFT_BACKGROUND_TASKS_ENABLED=true
HEROCRAFT_LEADERBOARD_REFRESH_INTERVAL_SECONDS=600
HEROCRAFT_SEASON_MAINTENANCE_INTERVAL_SECONDS=3600
HEROCRAFT_CONSISTENCY_CHECK_INTERVAL_SECONDS=1800
HEROCRAFT_LOG_LEVEL=INFO
```

运行日志为结构化 JSON 字段，覆盖 API 请求、LLM 调用、合成锁等待、合成失败、战斗判定和后台任务结果；日志脱敏会屏蔽 password、token、cookie、secret、api key 等字段。

## 前端

生产前端由 Nginx 托管 `frontend/dist`，入口为 `http://toogle.club:36024`。测试前端由 Vite dev 服务运行在 `http://toogle.club:36034`，用于验证源码修改，避免影响线上静态站。

```bash
cd /ssd/herocraft/frontend
set -a; source ../.env; set +a
npm install
npm run dev
```

对外调试端口：

```bash
cd /ssd/herocraft/frontend
VITE_API_BASE_URL=http://toogle.club:36025/api npm run dev -- --host 0.0.0.0 --port 36034 --strictPort
```

生产构建与发布：

```bash
cd /ssd/herocraft/frontend
VITE_API_BASE_URL=/api npm run build
restorecon -Rv /ssd/herocraft/frontend/dist
nginx -t
nginx -s reload
```

常用服务检查：

```bash
screen -ls
ss -ltnp | grep -E ':(36024|36025|36034)\b'
curl -I http://127.0.0.1:36024/
curl -I http://127.0.0.1:36034/
curl http://127.0.0.1:36025/health
curl -i http://127.0.0.1:36024/api/plaza/status
```

前端手动验收要点：

- 修改前端源码后，`36034` 应热更新，`36024` 应保持上一次构建结果。
- 合成对象搜索框支持按 `/` 快捷聚焦。
- 对象列表支持搜索、类型筛选、拖拽放入合成槽和星标收藏。
- 合成中切换到其他 tab 后，请求返回仍应更新对象库、结果状态，并通过 toast 提示。
- 移动端打开对象详情时应出现底部抽屉，长内容可在抽屉内滚动且不遮挡底部导航。
- 对象列表在大对象库下启用虚拟滚动，新合成对象会有出现动效。
- 大对象库搜索会做短防抖，快速输入时列表应保持可操作且输入框不掉字。
- IndexedDB `client_schema_version` 应为 2，旧 v1 本地对象缓存升级后仍可见。
- 合成失败后，只在合成结果区显示当前失败原因；前端不展示失败组合历史。

## 回归

```bash
cd /ssd/herocraft
pytest -q backend/tests
cd frontend && npm test
cd frontend && VITE_API_BASE_URL=/api npm run build
```

可单独运行快速后端单元测试：

```bash
cd /ssd/herocraft
pytest -q backend/tests/test_units.py
```

一致性检查：

```bash
cd /ssd/herocraft
python backend/scripts/check_consistency.py
```

数据库备份：

```bash
cd /ssd/herocraft
python backend/scripts/backup_database.py
```

生产部署最少需要覆盖环境变量、静态资源构建、后端进程托管、SQLite 持久化路径/备份和反向代理；示例配置见 [deployment.md](./deployment.md)。

当前 smoke 测试覆盖：

- 注册后获得水、火、土、风。
- 注册会初始化最后登录时间，登录会刷新最后登录时间，管理员玩家摘要可查看该字段。
- A+B 与 B+A 命中同一合成结果。
- 缓存命中不重新生成新对象。
- 合成出装备与生物后保存 Solo 阵容。
- 两个玩家异步竞技战斗并更新 ELO。
- 当前赛季榜单快照、管理员手动刷新、旧赛季归档与 ELO 重置。
- 管理员合成数据库浏览、标记失败、重新生成并同步缓存。
- 兑换码批次备注、查询、单码/整批禁用、重复/过期兑换失败。
- 好友切磋、战斗详情权限、消息已读、未发现对象反作弊校验。
- 管理员玩家搜索、审计日志查询、一致性检查和 SQLite 备份脚本。
- 管理员运行指标快照，包括 HTTP 状态段、LLM 调用、合成缓存和战斗计数。
- 休闲战斗不改变 ELO，战斗 LLM 判定失败会回滚次数扣减与战斗写入。
- 同一玩家参与的战斗写入会按用户 ID 加锁串行化，防止并发发起时重复消耗或 ELO 覆盖。
- 对象 ID 必须保持 1 到 2,000,000 范围内连续；一致性检查发现 ID 缺口或越界会失败。
- 并发相同合成只允许一次 LLM 生成；SQLite 提交成功后才刷新内存配方缓存。
- 手动同步只在 `page=1` 计数，每日限 2 次；分页同步能覆盖大对象库。

当前 unit 测试覆盖：

- LLM 合成/战斗 schema 与游戏字段约束。
- 合成配方 key 规范化和 recipe cache 加载。
- ELO 差值计算。
- 运营查询相关模型索引声明。
- 每日战斗/同步次数重置。
- bitmap set/has、重复设置、发现 ID 解析和范围校验。
- 前端 IndexedDB 对象缓存、meta 读写和发现数据导出。
- 前端对象类型/名称筛选与 Solo/小队阵容合法性规则。

## 常见问题

- 前端登录后没有对象：确认后端 `HEROCRAFT_DATABASE_URL` 指向同一个 SQLite 文件，并检查浏览器是否允许 localhost cookie。
- 真实 LLM 没有生效：确认 `DEEPSEEK_API_KEY` 已设置，且 `HEROCRAFT_LLM_MOCK=false`。
- 战斗匹配失败：至少需要另一个玩家保存同模式阵容。
- 后台指标为空：先执行一次合成、战斗或刷新接口；当前指标为单进程内存快照，重启后会重新计数。
- 一致性检查报对象 ID 缺口：不要继续直接写入对象表，先确认是否有手工删除或异常导入，再用备份恢复或编写迁移修复引用关系。
- 合成生成返回 502：通常是 LLM 连续失败或超时；该组合不会写入配方缓存，玩家可稍后重试。

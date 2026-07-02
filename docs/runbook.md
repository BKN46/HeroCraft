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
HEROCRAFT_CORS_ORIGINS=http://localhost:36024,http://127.0.0.1:36024,http://toogle.club:36024,https://toogle.club:36024,http://herocraft.toogle.club,https://herocraft.toogle.club,http://localhost:36034,http://127.0.0.1:36034,http://toogle.club:36034,https://toogle.club:36034,http://toogle.club,https://toogle.club \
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

运行日志为结构化 JSON 字段，覆盖 API 请求、LLM 调用、合成锁等待、合成失败、战斗判定和后台任务结果；日志脱敏会屏蔽 password、token、cookie、secret、api key 等字段。合成生成异常的 `craft.generation_failed` 和 `llm.craft_failed` 只记录错误类型、简短原因和材料对，不写入完整 traceback。

## 前端

生产前端由 Nginx 托管 `frontend/dist`，入口为 `http://toogle.club:36024`，并可通过 CDN 域名 `http://herocraft.toogle.club` 访问。测试前端由 Vite dev 服务运行在 `http://toogle.club:36034`，用于验证源码修改，避免影响线上静态站。前端默认请求当前来源的 `/api`，由 Nginx 或 Vite dev proxy 转发到后端。

```bash
cd /ssd/herocraft/frontend
set -a; source ../.env; set +a
npm install
npm run dev
```

对外调试端口：

```bash
cd /ssd/herocraft/frontend
npm run dev -- --host 0.0.0.0 --port 36034 --strictPort
```

生产构建与发布：

```bash
cd /ssd/herocraft
./update_service.sh -f   # 只更新生产前端
./update_service.sh -b   # 只迁移并重启后端
./update_service.sh      # 前后端都更新
```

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

## 离线分析工具

对象内容审查工具会扫描现有对象，按当前 LLM 内容边界封禁色情/性化内容和中国政治敏感内容。默认会执行清理：先规则命中，再用 LLM 复核未命中对象；命中后保留对象行但从玩家发现、bitmap、分类、阵容、广场展示和今日日赛榜单中移除。正式执行前默认自动备份数据库，测试或 CI 可用 `HEROCRAFT_LLM_MOCK=true` 走 mock 审查。

预演报告：

```bash
cd /ssd/herocraft
python tools/review_objects.py --dry-run --output-json tools/output/object_review_latest.json
```

正式清理：

```bash
cd /ssd/herocraft
python tools/review_objects.py --output-json tools/output/object_review_latest.json
python backend/scripts/check_consistency.py
```

仅本地规则扫描可加 `--no-llm`；如果已经手动备份过，可加 `--skip-backup`。

生产库对象量较大时，先跑规则-only 高置信清理，再把剩余对象分片交给 LLM 复核。2026-07-02 对约 3.4 万个对象做全量真实 LLM 串行审查时，运行约 99 分钟仍未完成且被中断；同规模规则-only 扫描约 12-17 秒。建议定期任务先执行：

```bash
cd /ssd/herocraft
python tools/review_objects.py --no-llm --output-json tools/output/object_review_rules_latest.json
python tools/review_objects.py --dry-run --no-llm --output-json tools/output/object_review_rules_final_check.json
```

如果要补 LLM 复核，使用 `--limit`/`--offset` 分片在低峰期跑，并保留每片报告。

装备词条补齐工具会为既有 `equipment` 补充 `background`、`specialty`、`weakness`。默认 scope 为已使用装备，即当前阵容装备和历史战斗快照中出现过的装备；其余旧装备会在未来参战前由战斗预检懒加载补齐。工具使用当前 LLM/mock 配置，正式写入前默认自动备份数据库，写入 `equipment_enrichment` 审计。

预演报告：

```bash
cd /ssd/herocraft
python tools/enrich_equipment.py --dry-run --output-json tools/output/equipment_enrichment_latest.json
```

正式补齐已使用装备：

```bash
cd /ssd/herocraft
python tools/enrich_equipment.py --output-json tools/output/equipment_enrichment_latest.json
python backend/scripts/check_consistency.py
```

如果已经人工备份过，可加 `--skip-backup`；如需分片可加 `--limit`/`--offset`，如需覆盖已有运营编辑字段才使用 `--overwrite`。测试或 CI 可用 `HEROCRAFT_LLM_MOCK=true` 走确定性 mock 补齐。

玩家昵称审查工具会扫描 `users.nickname`，复用当前色情/性化内容与中国政治敏感内容规则。命中后会把昵称改成随机安全昵称，并同步对象首发现者、日赛提交等公开展示快照；私信、战斗摘要、审计详情等自由文本不做替换。正式执行前默认自动备份数据库。

```bash
cd /ssd/herocraft
python tools/review_nicknames.py --dry-run --output-json tools/output/nickname_review_latest.json
python tools/review_nicknames.py --output-json tools/output/nickname_review_latest.json
python tools/review_nicknames.py --dry-run --output-json tools/output/nickname_review_final_check.json
```

如果已经手动备份过，可加 `--skip-backup`。

物品聚类图工具会只读访问当前数据库，按物品文本与成功合成依赖自动聚类，并用真实 DeepSeek LLM 为簇生成中文标签。运行前需要确保 `.env` 或当前 shell 中存在 `DEEPSEEK_API_KEY`，且 `HEROCRAFT_DATABASE_URL` 指向要分析的数据库；工具不使用 mock 标签。

```bash
cd /ssd/herocraft
python tools/object_cluster_map.py \
  --output-dir tools/output \
  --reuse-from tools/output/object_clusters_latest.json
```

默认会在 16-32 个簇之间自动选择较细粒度，并在图中为每个簇绘制约 95% 主体对象边界。默认输出 `tools/output/object_clusters_<timestamp>.json` 与 `.png`，并同步更新 `object_clusters_latest.json/png`。如果 `--reuse-from` 指向的 JSON 与当前数据库指纹和关键参数完全一致，工具会直接复用旧坐标、簇和标签并重绘；数据变化时会重新聚类，并尽量复用相似旧簇的 LLM 标签，只为新增或变化较大的簇重新调用 LLM。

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
- 管理员可撤下广场展示，撤下会写入审计日志且不删除历史广场合成记录。
- 对象内容审查工具可封禁并清理色情/性化和中国政治敏感对象，同时保持全局对象 ID 连续。
- 兑换码批次备注、查询、单码/整批禁用、重复/过期兑换失败。
- 好友切磋、战斗详情权限、消息已读、未发现对象反作弊校验。
- 管理员玩家搜索、审计日志查询、一致性检查和 SQLite 备份脚本。
- 管理员运行指标快照，包括 HTTP 状态段、LLM 调用、合成缓存、战斗计数和 DB 连接池状态。
- 战斗前会检查封禁对象，并对明显低估的生物背景执行自动纠偏，写入 `battle_background_correction` 审计；参战旧装备如果缺背景/特长/弱点，会先补齐并写入 `equipment_enrichment` 审计，再进入战斗快照与降权判定。
- 战斗环境/天气由战斗 LLM 按双方阵容画风生成；mock 模式使用确定性环境/天气。
- 休闲战斗不改变 ELO，战斗 LLM 判定失败会回滚次数扣减与战斗写入；战斗前背景纠偏属于审查结果，会保留审计和对象背景更新。
- 同一玩家参与的战斗写入会按用户 ID 加锁串行化，防止并发发起时重复消耗或 ELO 覆盖。
- 对象 ID 必须保持 1 到 2,000,000 范围内连续；一致性检查发现 ID 缺口或越界会失败。
- 并发相同合成只允许一次 LLM 生成；SQLite 提交成功后才刷新内存配方缓存。
- 手动同步只在 `page=1` 计数，每日限 2 次；分页同步能覆盖大对象库。

当前 unit 测试覆盖：

- LLM 合成/战斗 schema、动态战斗环境、装备降权、内容边界与对象审查规则。
- 合成配方 key 规范化和 recipe cache 加载。
- ELO 差值计算。
- 运营查询相关模型索引声明。
- 每日战斗/同步次数重置。
- bitmap set/has、重复设置、发现 ID 解析和范围校验。
- 前端 IndexedDB 对象缓存、meta 读写和发现数据导出。
- 前端对象类型/名称筛选与 Solo/小队阵容合法性规则。

## 数据库连接池排障

`/api/admin/metrics` 的 `db_pool` 字段会返回 pool size、checked in/out、overflow、checkout 等待均值/最大值和 timeout 计数。PostgreSQL 部署默认通过应用连接参数设置 `idle_in_transaction_session_timeout=60000` 与 `statement_timeout=30000`；可用 `.env` 中的 `HEROCRAFT_DB_*` 变量调整。

当前机器没有 `psql` 时，用项目已有 `psycopg` 直接查询：

```bash
cd /ssd/herocraft
set -a; source .env; set +a
python - <<'PY'
import os
import psycopg

dsn = os.environ["HEROCRAFT_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
with psycopg.connect(dsn) as conn:
    with conn.cursor() as cur:
        cur.execute("""
            select state, count(*), max(now() - state_change)
            from pg_stat_activity
            where datname = current_database()
            group by state
            order by count(*) desc
        """)
        print(cur.fetchall())
        cur.execute("""
            select pid, state, now() - state_change as age, left(query, 160)
            from pg_stat_activity
            where datname = current_database()
              and state = 'idle in transaction'
            order by state_change asc
            limit 20
        """)
        for row in cur.fetchall():
            print(row)
PY
```

紧急止血流程：先确认 `idle in transaction` 数量和年龄，再重启后端进程，随后检查 `curl http://127.0.0.1:36025/health` 与 `.logs/hcback.log`。如果旧会话没有随重启退出，确认 PID 属于旧后端后再执行清理：

```bash
cd /ssd/herocraft
set -a; source .env; set +a
python - <<'PY'
import os
import psycopg

dsn = os.environ["HEROCRAFT_DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://")
with psycopg.connect(dsn, autocommit=True) as conn:
    with conn.cursor() as cur:
        cur.execute("""
            select pg_terminate_backend(pid)
            from pg_stat_activity
            where datname = current_database()
              and pid <> pg_backend_pid()
              and state = 'idle in transaction'
              and now() - state_change > interval '60 seconds'
        """)
        print(cur.fetchall())
PY
```

## 常见问题

- 前端登录后没有对象：确认后端 `HEROCRAFT_DATABASE_URL` 指向同一个 SQLite 文件，并检查浏览器是否允许 localhost cookie。
- 真实 LLM 没有生效：确认 `DEEPSEEK_API_KEY` 已设置，且 `HEROCRAFT_LLM_MOCK=false`。
- 战斗匹配失败：至少需要另一个玩家保存同模式阵容。
- 后台指标为空：先执行一次合成、战斗或刷新接口；当前指标为单进程内存快照，重启后会重新计数。
- 一致性检查报 `dictionary changed size during iteration`：新版后台检查会基于 recipe cache 快照运行；若仍出现该异常，优先确认 36025 后端已部署并重启到新代码，避免旧 screen 进程继续服务。
- 一致性检查报对象 ID 缺口：不要继续直接写入对象表，先确认是否有手工删除或异常导入，再用备份恢复或编写迁移修复引用关系。
- 合成生成返回 502：通常是 LLM 连续失败或超时；该组合不会写入配方缓存，玩家可稍后重试。

# 运行手册

## 本机服务恢复（2026-09-10）

正式后端使用 `herocraft.service` 开机自启，不再依赖 `hcback` screen 会话。
检查和恢复：

```bash
systemctl status herocraft
systemctl restart herocraft
journalctl -u herocraft -n 50 --no-pager
curl -f http://127.0.0.1:36025/health
curl -I http://127.0.0.1:36024/
```

启动会加载现有数据缓存，本次约需 37 秒；检查到进程 active 后仍应等待健康接口。
内存上限 8 GiB（恢复后缓存占用已超过 3 GiB，因此留出余量），检查
`systemctl show herocraft -p MemoryCurrent -p MemoryMax`。
发布脚本自动检测此单元；不要同时手工启动另一个 36025 后端。

## 环境变量

复制 `.env.example` 到 `.env` 后按需调整。首轮开发默认 `HEROCRAFT_LLM_MOCK=true`，不消耗真实 LLM 额度。后端不会自动读取 `.env`，shell 启动前需要执行 `set -a; source .env; set +a`。

文本 LLM 支持 DeepSeek、自部署 Qwen 与智谱官方 GLM。DeepSeek 使用 `DEEPSEEK_*` 和 `HEROCRAFT_LLM_MODEL`，神灯在 DeepSeek 模式下使用独立的 `HEROCRAFT_WISH_LAMP_LLM_MODEL`；Qwen 使用 `HEROCRAFT_QWEN_CHAT_COMPLETIONS_URL`、`HEROCRAFT_QWEN_API_KEY`、`HEROCRAFT_QWEN_MODEL`；智谱使用 `HEROCRAFT_ZHIPU_CHAT_COMPLETIONS_URL`、`HEROCRAFT_ZHIPU_API_KEY`、`HEROCRAFT_ZHIPU_MODEL`。管理员后台“运营 -> AI 服务”切换当前供应商，选择保存到数据库并写 `switch_llm_provider` 审计，重启不会回退。战斗图片镜头词复用当前文本供应商，成图仍读取 `HEROCRAFT_BATTLE_IMAGE_*`。真实或 mock LLM 请求尝试会按实际 provider/model 写入 `llm_token_usage_records`。上游 AI 返回 429 时立即停止重试，玩家接口会明确提示“当前AI引擎忙，请稍后再试”，不消耗合成、体力、战斗次数或其他业务资产。

完整本地启动和生产部署步骤见 [deployment.md](./deployment.md)。

## 好友钻石挑战计费

好友挑战的 `payment_method=diamonds` 只适用于好友战。发起时玩家钻石余额必须至少 100；成功战斗不消耗今日对战次数，而是按同一 `request_id` 下发起方的 `battle` 与 `equipment_enrichment` LLM token 流水扣费。每条流水使用其记录的 `diamonds_per_million_tokens` 快照，费用为 `ceil(sum(total_tokens * rate) / 1000000)`，新配置默认每百万 token 9000 钻石，`total_tokens=0` 时费用为 0。真实费用可以超过当前余额并让钻石短暂为负数，这是当前按实际 token 开销计费的既定口径。

排查扣费时优先查战斗行的 `payment_method`、`llm_total_tokens`、`diamond_cost`，再用审计 action `friend_diamond_challenge_billed` 对齐 battle id、双方玩家、request_id、扣费前后余额。`status=timeout` 的 token 流水永不参与钻石折算，即使上游意外返回了 token 数；若 LLM 失败、超时、装备预检失败或战斗未写入，不应出现该审计，也不应扣钻石或次数。mock LLM 的 token 用量为 0，钻石挑战可能产生 0 钻石费用。

## 体力余额

玩家有两类体力：每日免费体力 `stamina` 每个游戏日刷新至 30，永久体力 `permanent_stamina` 无上限且不过期。新玩家注册获得 100 点永久体力；`POST /api/wallet/exchange` 使用 `target=stamina` 时每 100 钻石购买 1 点永久体力。成功合成按每日免费体力优先、永久体力其次扣除 1 点，失败合成不扣除。迁移 `0041_daily_and_permanent_stamina` 会把旧 `stamina_reserve` 余额复制到永久体力，旧列只用于回滚兼容。

排查体力时先查 `/api/auth/me` 的 `stamina`、`permanent_stamina` 和 `stamina_refresh_at`，必要时再查用户表的 `stamina_date` 并核对成功合成写入前后的余额。跨日首次请求会把免费体力结算到 30 并持久化；永久体力不会因跨日、退出登录或对象进度重置而过期或清零。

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

- 每 10 分钟刷新各战斗场景匹配胜场 TOP10 缓存。
- 每 30 分钟执行 bitmap/发现事件与 recipe cache/SQLite 一致性检查。

旧 ELO/赛季/自动平衡数据库结构保留历史兼容，但不再注册排行榜、赛季维护或自动平衡后台任务，战斗快照也不再注入平衡备注。

可通过环境变量调整：

```bash
HEROCRAFT_BACKGROUND_TASKS_ENABLED=true
HEROCRAFT_SCENE_LEADERBOARD_REFRESH_INTERVAL_SECONDS=600
HEROCRAFT_CONSISTENCY_CHECK_INTERVAL_SECONDS=1800
HEROCRAFT_LOG_LEVEL=INFO
HEROCRAFT_LLM_USAGE_RECORDING_ENABLED=true
```

运行日志为结构化 JSON 字段，覆盖 API 请求、LLM 调用、合成锁等待、合成失败、战斗判定和后台任务结果；日志脱敏会屏蔽 password、token、cookie、secret、api key 等字段。合成生成异常的 `craft.generation_failed` 和 `llm.craft_failed` 只记录错误类型、简短原因和材料对，不写入完整 traceback。管理员可用 `/api/admin/llm-token-usage` 查询每次 LLM provider 请求尝试的 token 流水，用 `request_id` 对齐一次前端操作触发的多次模型调用。

带广场材料的 LLM 超时或内容校验失败会把 `plaza_craft_uses.result_status` 标为 `llm_error`，该记录只用于审计，不计入 `/api/plaza/status` 的 `used_today`；正常 `failed` 配方仍计一次。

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
- 移动端断网或合成等待超过 75 秒时，按钮应解除“合成中”，结果区提示服务端可能仍在处理，并在后续 3/30/75 秒自动对账对象库和体力；不要通过重复点击验证，以免旧版本产生重复消耗。
- 移动端打开对象详情时应出现底部抽屉，长内容可在抽屉内滚动且不遮挡底部导航。
- 同一玩家第二次打开相同对象详情或展开已经读取过的合成来源时，不应再次出现 `GET /api/objects/{id}`；切换账号后详情缓存不能串用。
- 对象列表在大对象库下启用虚拟滚动，新合成对象会有出现动效。
- 大对象库搜索会做短防抖，快速输入时列表应保持可操作且输入框不掉字。
- IndexedDB `client_schema_version` 应为 5，包含 `objects`、`recipes`、`objectDetails` 和 `meta`；旧 v1 本地对象缓存升级后仍可见。
- 合成失败后，只在合成结果区显示当前失败原因；前端不展示失败组合历史。
- 销毁非初始对象后顶部许愿值应增加；神灯页 `#/lamp` 在余额不足时禁用许愿，余额足够时成功结果应加入对象库并显示扭曲说明。
- 阵容页切换严格场景时保存按钮显示“审核并保存”，不合场景的生物或装备应展示 LLM 拒绝原因；休闲场景保存不触发审核。
- 战斗页应只有场景选择和 Solo/小队选择，不再显示竞技/ELO入口；胜利后结果页和顶部余额应体现许愿值 +1，好友切磋不增加许愿值。
- 战斗页同屏显示当前场景胜场 TOP10 和更新时间；榜单只统计匹配战胜利，好友战不计入。

## 回归

```bash
cd /ssd/herocraft
pytest -q backend/tests
alembic -c backend/alembic.ini upgrade head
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

## 日赛运营

日赛投稿资格与排序由 LLM 评审。主题生成按比赛日期在历史文明、奇幻神话、科幻未来、自然极境、生物生态、概念悖论、艺术文化、荒诞混搭、冒险谜题和日常发明十类主题族间稳定轮换；同一天的生成重试不会换大类。当前 prompt 仍会把“日常用品”按普通生活语境审慎处理，并要求拒绝缺少自洽依据的粗暴定语累加对象；不要额外用本地词表批量封禁对象，除非对象本身命中内容安全或运营明确要全局封禁。

日赛评审若因 LLM 返回内容未通过 schema 或简体中文等 validation 校验而失败，玩家提交接口会返回 502，并在 `detail` 中展示校验原因；这类失败不写提交记录、不消耗今日日赛次数。评审说明仍要求以简体中文为主，但允许 `iPhone`、`NASA`、`OpenAI` 这类对象名、品牌、作品名、角色名、地点名或术语缩写保留英文原文。

部署新的主题生成规则不会改写已经落库的当日比赛。如果今日主题或榜单已经被不合理对象污染，优先使用后台“日赛主题”表单保存一个新主题。该接口为 `PATCH /api/admin/daily-contest/today`，保存后会清空今日所有提交和前五榜单，所有玩家日赛提交次数自然恢复为 3 次，并写入 `update_daily_contest` 审计。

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

神话级尺度归池工具会扫描未封禁、`background=幻想` 的生物对象，若其文本呈现宇宙/法则/因果/命运/创灭等尺度并带绝对掌控、重塑、逆转、斩断、凌驾等表达，则提升到 `background=神话`。工具不改名称、描述、特长、弱点、发现记录、配方、分类、阵容或战斗历史，正式写入前默认自动备份数据库，写入 `promote_mythic_scale_creature_background` 审计。

预演报告：

```bash
cd /ssd/herocraft
python tools/promote_mythic_scale_creatures.py --output-json tools/output/mythic_scale_promote_latest.json
```

正式归池：

```bash
cd /ssd/herocraft
python tools/promote_mythic_scale_creatures.py --apply --output-json tools/output/mythic_scale_promote_latest.json
python backend/scripts/check_consistency.py
```

如果已经人工备份过，可加 `--skip-backup`；如需分片可加 `--limit`/`--offset`。审计查询 action 为 `promote_mythic_scale_creature_background`。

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
- 账号对象进度重置会回到水、火、土、风，清空分类/偏好/广场展示/阵容，并保留每日免费体力、永久体力、对战次数、钻石、许愿值和同步次数；旧 ELO 字段仅在数据库中历史保留。
- 注册会初始化最后登录时间，登录会刷新最后登录时间，管理员玩家摘要可查看该字段。
- A+B 与 B+A 命中同一合成结果。
- 缓存命中不重新生成新对象。
- 合成出装备与生物后保存 Solo 阵容。
- 两个玩家可按场景异步匹配战斗；严格场景要求双方同场景同模式阵容审核通过，休闲场景继续按背景池匹配。
- 旧排行榜与赛季接口下线；场景胜场榜只统计匹配战胜利，好友战不计入。
- 管理员运营概览、合成数据库搜索、对象搜索/手动编辑、配方标记失败、重新生成并同步缓存。
- 彩蛋对象从 `backend/app/data/easter_egg_objects.json` 启动加载，也可通过 `HEROCRAFT_EASTER_EGG_OBJECTS_PATH` 指向外部 JSON；JSON 是彩蛋事实源，重启会覆盖同 key 或同名同类型对象字段。彩蛋只通过管理员手工配方或后台发放进入玩家资产。
- 管理员可手动新增/修改配方并立即同步 recipe cache；可给玩家发放已有未封禁对象，发放会写 bitmap、发现记录 `admin_grant` 和审计，且不受对象库容量上限限制。
- 管理员可撤下广场展示，撤下会写入审计日志且不删除历史广场合成记录。
- 对象内容审查工具可封禁并清理色情/性化和中国政治敏感对象，同时保持全局对象 ID 连续。
- 兑换码批次备注、查询、单码/整批禁用、重复/过期兑换失败。
- 每日免费体力跨日刷新、新玩家 100 点永久体力、永久体力无上限购买、免费体力优先扣除和失败合成不扣体力。
- 好友切磋、好友钻石挑战按 token 扣费、战斗详情权限、消息已读、未发现对象反作弊校验。
- 战斗详情图片按玩家隔离；首次生成/重绘预扣 500 钻石，相同 token 不重复扣费，失败/重启退款，重绘失败保留旧图，另一名参战者不能读取图片文件。
- 管理员玩家搜索、封禁/解封、改昵称、审计日志查询、一致性检查和 SQLite 备份脚本。
- 管理员运行指标快照，包括 HTTP 状态段、LLM 调用、LLM token 用量聚合、合成缓存、战斗计数和 DB 连接池状态。
- 战斗前会检查封禁对象，并对明显低估的生物背景执行自动纠偏，写入 `battle_background_correction` 审计；参战旧装备如果缺背景/特长/弱点，会先补齐并写入 `equipment_enrichment` 审计，装备快照随后会高置信重推 `inferred_background` 进入降权判定。
- 幻想生物若呈现宇宙法则、因果命运、创世灭世、无限全能等神话级尺度，会在生成校验或战斗前纠偏中归入神话池；历史数据可用神话级尺度归池工具批量处理。
- 自动平衡任务停用；新战斗快照不包含 `battle_balance_adjustments`。
- 严格场景固定使用所选场景，休闲战斗环境/天气由战斗 LLM 按双方阵容画风生成；mock 模式使用确定性环境/天气。
- 匹配战胜利方同事务获得 1 点许愿值；平局 `winner_user_id` 为空且不发许愿值，好友切磋也不发。
- 同一玩家参与的战斗写入会按用户 ID 加锁串行化，防止并发发起时重复消耗或许愿值覆盖。
- 对象 ID 必须保持 1 到 2,000,000 范围内连续；一致性检查发现 ID 缺口或越界会失败。
- 悬赏撤销排查：`DELETE /api/bounties/{id}` 只允许发布人撤销 `active` 悬赏，成功应全额退回 `reward_diamonds` 并写入 `bounty_cancelled` 审计；`cancelled` 记录仍计入当天发布次数，已提交悬赏不能退款。
- 并发相同合成只允许一次 LLM 生成；SQLite 提交成功后才刷新内存配方缓存。
- 手动同步只在 `page=1` 计数，每日限 2 次；分页同步能覆盖大对象库。

当前 unit 测试覆盖：

- LLM 合成/战斗 schema、动态战斗环境、装备降权、内容边界与对象审查规则。
- 合成配方 key 规范化和 recipe cache 加载。
- 旧 ELO 差值 helper（仅历史兼容）。
- 运营查询相关模型索引声明。
- 每日战斗/同步次数重置。
- bitmap set/has、重复设置、发现 ID 解析和范围校验。
- 前端 IndexedDB 对象缓存、全量替换、meta 读写和发现数据导出。
- 前端对象类型/名称筛选与 Solo/小队阵容合法性规则。

## 历史自动平衡数据排障

自动平衡任务已停用，不再分析新战斗，也不会把 `battle_balance_adjustments` 注入战斗快照。下列查询只用于排查旧数据或手工回滚历史自动平衡写入。

```sql
-- 查看当前生效的平衡备注
select target_type, target_key, last_decision, hit_count, expires_at, adjustment_note
from battle_balance_adjustments
where status = 'active' and expires_at > now()
order by updated_at desc;

-- 查看自动平衡审计
select action, target, detail_json, created_at
from admin_audits
where action in ('auto_balance_soft_adjust', 'auto_balance_object_adjust', 'auto_balance_review_failed')
order by created_at desc
limit 50;

-- 查看自动平衡触发的背景纠偏
select target, detail_json, created_at
from admin_audits
where action = 'auto_balance_background_correction'
order by created_at desc
limit 50;

-- 手动停用某个目标的软约束
update battle_balance_adjustments
set status = 'disabled', updated_at = now()
where target_key = 'creature:123';
```

历史对象字段自动收紧只会改 `objects.specialty` 和 `objects.weakness`。如需回滚，从 `auto_balance_object_adjust` 审计的 `old_specialty`/`old_weakness` 恢复对应对象，并将该 `target_key` 的 `status` 改为 `disabled` 或把 `expires_at` 调到过去。历史背景纠偏只改 `objects.background`；如需回滚，从 `auto_balance_background_correction` 审计的 `old_background` 恢复对应对象。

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
- 真实 LLM 没有生效：确认 `HEROCRAFT_LLM_MOCK=false`，再从管理员 `GET /api/admin/llm-provider` 核对当前供应商、实际模型、调用参数与 `configured`。DeepSeek 需要 `DEEPSEEK_API_KEY`；Qwen 至少需要完整的 `HEROCRAFT_QWEN_CHAT_COMPLETIONS_URL`，若上游要求认证再配置 `HEROCRAFT_QWEN_API_KEY`；智谱需要 `HEROCRAFT_ZHIPU_API_KEY` 和完整的 `HEROCRAFT_ZHIPU_CHAT_COMPLETIONS_URL`。切换失败先查 `switch_llm_provider` / `update_llm_provider_profile` 审计和 `llm_token_usage_records.provider/model/error_message`。调用参数保存后只影响新请求，不能设置 `model`、`messages`、`response_format`、`stream`。
- `hcback` 重启后立即消失并报其他项目 venv 路径或 `ModuleNotFoundError`：使用新版 `./update_service.sh -b`，脚本会忽略调用终端已激活的 venv并固定后端解释器；需要覆盖时设置 `HEROCRAFT_BACKEND_PYTHON=/path/to/python`。当前配方缓存约 57 万条，启动约需 25 秒，在脚本健康检查成功前不要按端口暂未监听判断失败。
- 战斗匹配失败：至少需要另一个玩家保存同模式阵容。
- 后台指标为空：先执行一次合成、战斗或刷新接口；当前指标为单进程内存快照，重启后会重新计数。
- 一致性检查报 `dictionary changed size during iteration`：新版后台检查会基于 recipe cache 快照运行；若仍出现该异常，优先确认 36025 后端已部署并重启到新代码，避免旧 screen 进程继续服务。
- 合成日志出现 `uq_recipe_operation_pair`：新版会在内存缓存未命中时先按唯一键回查数据库，并通过 `craft.cache_db_hits` 与 `craft.cache_rehydrated` 记录回填；若仍出现唯一约束错误，先确认 36025 已重启到新代码，再检查是否有其他后端进程或外部写入方共享同一数据库。
- LLM 日志出现 `must use Simplified Chinese`：新版不再因模型展示文本语言问题重试或向玩家报错；先确认 36025 已重启到新代码。阵容审核、自定义场景审核和装备补齐的最终内部降级分别记录 `llm.loadout_review_internal_fallback`、`llm.custom_scene_review_internal_fallback`、`llm.equipment_enrichment_internal_fallback`，应按 feature 与模型统计频率后修 prompt/供应商，不要求玩家重复操作。
- 午夜首次读取日赛时出现 `IdleInTransactionSessionTimeout`：新版会在等待主题生成锁前释放查询事务；若仍出现，确认旧后端进程已退出，并检查 `idle in transaction` 会话是否来自其他长耗时 LLM 功能。
- 大量对象详情请求后出现 `QueuePool limit`：新版会在鉴权后立即结束只读事务，并对 `GET /objects/{id}` 设置全局并发和玩家级 1 QPS 保护；先确认 36025 已重启到新代码，再从 `http.rate_limited.object_detail.*` 指标判断是瞬时并发还是持续高频。默认阈值由 `HEROCRAFT_OBJECT_DETAIL_MAX_CONCURRENT=16`、`HEROCRAFT_OBJECT_DETAIL_RATE_LIMIT=1` 和 `HEROCRAFT_OBJECT_DETAIL_RATE_WINDOW_SECONDS=1` 控制。限流 429 只计指标、不逐条写请求日志；生产 `screen` 启动关闭重复的 Uvicorn access log。数据库池超时只记录一条简短结构化错误并返回 503，不应再为同一请求输出重复 traceback。
- 手机端合成长期停在“合成中”：先聚合后端 `path=/api/craft` 的 `duration_ms`，再检查 Nginx `/api/craft` 的 499；499 表示客户端在服务端返回前断开。前端 v5 会在 75 秒解除等待并自动对账，正常成功响应只增量写一个对象，不再在按钮锁定期间重写整个对象库或等待 `/auth/me`。若仍集中出现，继续核对 CDN/移动 WebView 的连接时限和 LLM 三次尝试耗时。
- 一致性检查报对象 ID 缺口：不要继续直接写入对象表，先确认是否有手工删除或异常导入，再用备份恢复或编写迁移修复引用关系。
- 战斗图片长期停在“生成中”：先查 `battle_image.*` 与 `llm.battle_image_prompt.*` 指标和错误日志；正常失败会自动退款。若服务在生成期间重启，启动恢复会把遗留 pending 标记失败/ready 并退款。若一致性检查报告图片文件缺失，从与数据库同一时间点的 `data/battle_images` 备份恢复，不能只恢复数据库。
- 合成生成返回 502：通常是 LLM 连续失败或超时；结构化校验失败的后续尝试会携带脱敏校验摘要，网络超时仍按原请求重试。该组合不会写入配方缓存，玩家可稍后重试。

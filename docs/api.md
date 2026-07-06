# API 地图

基础路径：`/api`

错误响应统一包含 `error` 与 `detail` 字段。参数校验错误额外包含 `fields`，且不会回显请求输入值。

## 认证

- `POST /auth/register`：注册，昵称会按当前内容安全规则拦截色情/性化内容和中国政治敏感内容；成功后写入四个初始元素发现记录，并记录首次登录时间与真实 IP。
- `POST /auth/login`：登录，并刷新 `last_login_at` 与 `last_login_ip`；`last_login_ip` 仅管理员玩家接口返回。
- `POST /auth/logout`：退出。
- `GET /auth/me`：当前用户；用户字段包含普通体力 `stamina/stamina_max/stamina_next_recovery_at`，以及满体后自然恢复写入的休息储备 `stamina_reserve/stamina_reserve_max/stamina_reserve_next_recovery_at`。
- `PATCH /auth/profile`：修改昵称，同样执行昵称内容安全拦截。
- `PATCH /auth/password`：修改密码。
- `POST /auth/reset-objects`：重置当前玩家对象进度，清空额外解锁、对象分类/偏好、广场展示和阵容后重新发放水、火、土、风；体力、对战次数、ELO、钻石、账号资料和历史记录不变，返回 `{ user }`。

## 对象与同步

- `GET /objects/mine`：玩家已发现对象，支持 `type`、`q`、`limit`、`offset`；对象响应包含 `first_discoverer_id`、`discovery_method` 与 `is_first_discoverer`，前端用首发者 ID/布尔值识别“我的首发”。
- `GET /objects/{object_id}`：对象详情，服务端校验发现权限；同样返回该玩家的 `first_discoverer_id`、`discovery_method` 与 `is_first_discoverer`。
- `GET /object-categories` / `POST /object-categories` / `PATCH /object-categories/{id}` / `DELETE /object-categories/{id}`：玩家自定义对象分类。
- `POST /object-categories/auto-classify`：自动生成/复用对象分类。请求包含分类名和 50 字以内分类要求，后端只把玩家全仓库未封禁对象的名字分批交给 LLM/mock 判断，成功后增量加入该分类并按参与分类对象数扣费：2000 个以下 1000 钻石，3000 个以下 2000 钻石，4000 个以下 3000 钻石，之后继续按每 1000 个对象增加 1000 钻石；LLM 或写库失败不扣费，零命中也算成功请求并扣费。
- `PUT /objects/{object_id}/categories`：更新单个对象的自定义分类归属。
- `GET /object-preferences`：读取当前玩家保存到服务器的对象库收纳信息，包含 `category_tab_order`、`object_order` 与 `object_groups`。
- `PUT /object-preferences`：上传当前玩家对象库收纳信息；服务端会清理非法 tab、非本人分类、未发现对象 ID、重复项、非法收纳组和少于 2 个成员的组。
- `GET /sync/pull`：手动分页同步，每天首个 page=1 调用计数，限 2 次。
- 对象响应字段包含 `background`、`specialty`、`weakness`；生物与装备会使用这些字段，装备背景只用于展示、战斗审查和战斗裁决降权，不参与 ELO 池匹配。
- 对象响应字段包含 `source`，取值为 `system`、`llm` 或 `easter_egg`；彩蛋对象由启动 JSON 加载，不会作为未缓存合成的 LLM 输入或 LLM 结果复用对象。

## 合成

- `POST /craft`：提交两个对象 ID。服务端校验 bitmap、查询全局缓存、未命中时调用 LLM/mock，并写入 recipe cache；若两个材料在当前玩家对象库中拥有共同自定义分类，成功产物会自动增量加入这些共同分类。新生成对象的名称、描述、角色简介、特长、弱点和依据说明强烈建议使用自然简体中文或通行中文译名，但服务端不再因为这些字段是英文或中英混合而拒绝；它们仍会拦截无效控制字符、色情/性化内容和中国政治敏感内容。新生成的 `equipment` 与 `creature` 都会带 `background`、`specialty`、`weakness`，装备不需要 `character_summary`。

## 广场

- `GET /plaza/status`：返回广场解锁状态、每日广场合成次数、今日已购买次数、下一次购买价格、当前展示对象。若当前展示对象已被封禁，服务端会清理该展示并返回空展示。
- `GET /plaza/displays`：分页返回广场展示，支持搜索、类型筛选和热度/最新排序；封禁对象不会出现在广场列表中。
- `PUT /plaza/display`：设置自己的展示对象，只允许展示自己已发现且未封禁的对象。
- `DELETE /plaza/display`：清除自己的展示对象。
- `POST /craft` 带 `ingredient_sources` 时支持广场材料；后端会校验展示记录仍有效、对象未封禁、且不能使用自己的展示对象作为广场材料。
- 广场每日基础合成次数为 3 次；玩家可在兑换中购买额外广场合成次数，当天第 1/2/3 次购买价格分别为 1000/2000/4000 钻石，之后继续翻倍。

## 阵容与战斗

- `GET /loadouts`：获取 Solo/小队阵容。
- `PUT /loadouts/{mode}`：保存阵容，校验生物/装备类型和发现权限。
- `POST /battles/match`：异步匹配并战斗，支持 `casual` 与 `ranked`，战斗 LLM 根据双方阵容生成环境/天气并返回摘要、阵容快照、双方昵称、ELO 变化、挑战时间和判定耗时；战斗前会拦截封禁对象、纠明显低估的生物背景池，并为参战的旧装备懒加载补齐背景/特长/弱点。竞技匹配会避开短时间内同模式同背景池交手过的对手；休闲匹配不受该冷却影响。
- `POST /battles/friend`：好友切磋。
- `GET /battles/mine`：战斗日志，返回 `created_at`、`attacker_nickname`、`defender_nickname` 供前端展示挑战时间和对手昵称；平局战斗的 `winner_user_id` 为 `null`。
- `GET /battles/{battle_id}`：战斗详情，只有参战双方可见，包含双方昵称、双方阵容快照与 LLM 审计字段；平局战斗的 `winner_user_id` 为 `null`。
- `GET /leaderboard/{mode}`：读取最近一次全局刷新的 ELO TOP 100 缓存；普通玩家请求不会触发服务端重算。
- `GET /leaderboard/{mode}/snapshot`：读取最近一次全局刷新的当前赛季榜单快照，包含更新时间、胜平负场与当前玩家缓存排名；普通玩家请求不会触发服务端重算。
- `POST /admin/leaderboard/{mode}/refresh`：管理员手动刷新榜单快照。
- `GET /seasons/current`：当前月赛季。
- `GET /seasons/standings`：历史赛季归档排名。

## 好友与消息

- `GET /friends/search`：按昵称搜索。
- `GET /friends`：好友列表。
- `POST /friends/requests`：发送好友申请。
- `GET /friends/requests`：收到的待处理申请。
- `POST /friends/requests/accept`：接受申请。
- `POST /friends/requests/reject`：拒绝申请。
- `DELETE /friends/{friend_id}`：删除好友。
- `GET /messages`：消息与战斗日志。
- `POST /messages/{message_id}/read`：标记消息已读。

## 兑换码与后台

- `GET /daily-contest/today`：读取今日日赛主题、前五榜单、当前玩家剩余提交次数和我的提交；同一个日赛中同名对象只能被提交一次。
- `POST /daily-contest/submit`：提交当前玩家已发现且未封禁对象进入日赛评审；如果同名对象今天已由任意玩家提交过，返回 409 且不消耗提交次数、不调用 LLM；评审说明和比较说明必须以简体中文为主，但对象名、品牌、作品名、角色名、地点名和术语缩写可保留英文原文；如果 LLM 评审结果未通过 schema 或文本校验，返回 502，`detail` 包含可直接展示给玩家的校验原因且不消耗提交次数。
- `POST /codes/redeem`：兑换钻石。
- `POST /wallet/exchange`：钻石兑换钱包资源，`target` 支持 `stamina`、`battle_chance`、`plaza_craft`、`object_storage`；购买体力只补普通体力且不能超过 `stamina_max`，不补休息储备；购买广场合成次数要求广场已解锁；购买对象库容量按每 100 钻石增加 100 上限，最高 5000；响应返回更新后的体力/储备、对象库数量/上限、广场每日上限、剩余次数和下一次价格。
- `POST /admin/codes/batches`：管理员批量生成兑换码。
- `GET /admin/codes/batches`：管理员查看兑换码批次与备注。
- `GET /admin/codes`：管理员查询兑换码，支持批次和状态筛选。
- `PATCH /admin/codes/{code_id}`：管理员启用或禁用单个兑换码。
- `PATCH /admin/codes/batches/{batch}`：管理员启用或禁用整个兑换码批次。
- `GET /admin/overview`：管理员查看运营概览，包含非管理员注册玩家数、24h 活跃玩家数、对象数和配方数。
- `GET /admin/recipes`：管理员搜索合成数据库，支持材料/结果搜索、成功/失败状态、结果类型筛选；前端后台默认不展示全量列表，搜索后加载。
- `POST /admin/recipes`：管理员手动新增配方。材料和成功产物都必须是已有未封禁对象；加法配方会规范化材料顺序，重复组合返回冲突；写入后立即同步内存 recipe cache。
- `GET /admin/objects`：管理员搜索对象，支持对象名/ID 与类型筛选。
- `PATCH /admin/objects/{object_id}`：管理员编辑对象详情、封禁状态和封禁原因。
- `DELETE /admin/plaza/displays/{display_id}`：管理员撤下指定广场展示，保留历史广场合成记录并写入审计日志。
- `PATCH /admin/recipes/{recipe_id}`：管理员手动修改配方结果或标记失败，清空旧 LLM 原始响应/耗时并同步内存 recipe cache。
- `POST /admin/recipes/{recipe_id}/regenerate`：管理员重新调用 LLM/mock 生成配方结果，并同步内存缓存。
- `GET /admin/players`：管理员搜索玩家并查看登录名、昵称、ELO、普通体力、休息储备、发现数、战斗数、好友数、最后登录时间和最后登录 IP；支持登录名、昵称、最近登录 IP 和数字 ID 搜索。
- `GET /admin/players/{user_id}`：管理员查看单个玩家摘要。
- `POST /admin/players/{user_id}/objects`：管理员给玩家发放已有未封禁对象，忽略对象库容量上限，写入 bitmap、发现记录 `method=admin_grant` 和审计日志；重复发放返回 `granted=false`。
- `PATCH /admin/players/{user_id}/ban`：管理员封禁或解封玩家，禁止封禁自己或管理员账号；被封禁玩家无法登录，现有登录态也无法继续调用接口。
- `PATCH /admin/players/{user_id}/nickname`：管理员修改玩家昵称，复用昵称安全与唯一性校验，并同步首发现者、日赛提交和排行榜缓存。
- `PATCH /admin/daily-contest/today`：管理员重置今日日赛主题，保存后会删除今日所有提交记录并恢复所有玩家今日可提交次数；日赛评审由 LLM 执行资格与排序判断，prompt 会把“日常用品”作为普通生活语境硬门槛，并要求拒绝缺少自洽依据的粗暴定语累加对象。
- `GET /admin/audits`：管理员查看审计日志；离线工具产生的系统审计 `admin_user_id` 可为空。
- `GET /admin/metrics`：管理员查看进程启动时间、HTTP/LLM/合成缓存/战斗计数、延迟聚合和 `db_pool` 连接池实时状态；`db_pool` 包含 pool size、checked in/out、overflow、checkout 等待均值/最大值和 timeout 计数。

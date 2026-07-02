# API 地图

基础路径：`/api`

错误响应统一包含 `error` 与 `detail` 字段。参数校验错误额外包含 `fields`，且不会回显请求输入值。

## 认证

- `POST /auth/register`：注册，昵称会按当前内容安全规则拦截色情/性化内容和中国政治敏感内容；成功后写入四个初始元素发现记录，并记录首次登录时间与真实 IP。
- `POST /auth/login`：登录，并刷新 `last_login_at` 与 `last_login_ip`；`last_login_ip` 仅管理员玩家接口返回。
- `POST /auth/logout`：退出。
- `GET /auth/me`：当前用户。
- `PATCH /auth/profile`：修改昵称，同样执行昵称内容安全拦截。
- `PATCH /auth/password`：修改密码。

## 对象与同步

- `GET /objects/mine`：玩家已发现对象，支持 `type`、`q`、`limit`、`offset`；对象响应包含 `first_discoverer_id`、`discovery_method` 与 `is_first_discoverer`，前端用首发者 ID/布尔值识别“我的首发”。
- `GET /objects/{object_id}`：对象详情，服务端校验发现权限；同样返回该玩家的 `first_discoverer_id`、`discovery_method` 与 `is_first_discoverer`。
- `GET /object-categories` / `POST /object-categories` / `PATCH /object-categories/{id}` / `DELETE /object-categories/{id}`：玩家自定义对象分类。
- `POST /object-categories/auto-classify`：自动生成/复用对象分类。请求包含分类名和 50 字以内分类要求，后端只把玩家全仓库未封禁对象的名字分批交给 LLM/mock 判断，成功后增量加入该分类并扣 1000 钻石；LLM 或写库失败不扣费，零命中也算成功请求并扣费。
- `PUT /objects/{object_id}/categories`：更新单个对象的自定义分类归属。
- `GET /object-preferences`：读取当前玩家保存到服务器的对象库收纳信息，包含 `category_tab_order`、`object_order` 与 `object_groups`。
- `PUT /object-preferences`：上传当前玩家对象库收纳信息；服务端会清理非法 tab、非本人分类、未发现对象 ID、重复项、非法收纳组和少于 2 个成员的组。
- `GET /sync/pull`：手动分页同步，每天首个 page=1 调用计数，限 2 次。
- 对象响应字段包含 `background`、`specialty`、`weakness`；生物与装备会使用这些字段，装备背景只用于展示、战斗审查和战斗裁决降权，不参与 ELO 池匹配。

## 合成

- `POST /craft`：提交两个对象 ID。服务端校验 bitmap、查询全局缓存、未命中时调用 LLM/mock，并写入 recipe cache；若两个材料在当前玩家对象库中拥有共同自定义分类，成功产物会自动增量加入这些共同分类。新生成的 `equipment` 与 `creature` 都会带 `background`、`specialty`、`weakness`，装备不需要 `character_summary`。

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
- `POST /battles/match`：异步匹配并战斗，支持 `casual` 与 `ranked`，战斗 LLM 根据双方阵容生成环境/天气并返回摘要、阵容快照、ELO 变化和判定耗时；战斗前会拦截封禁对象、纠明显低估的生物背景池，并为参战的旧装备懒加载补齐背景/特长/弱点。
- `POST /battles/friend`：好友切磋。
- `GET /battles/mine`：战斗日志。
- `GET /battles/{battle_id}`：战斗详情，只有参战双方可见，包含双方阵容快照与 LLM 审计字段。
- `GET /leaderboard/{mode}`：当前 ELO TOP 100。
- `GET /leaderboard/{mode}/snapshot`：当前赛季榜单快照，包含更新时间、胜负场与当前玩家排名。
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

- `POST /codes/redeem`：兑换钻石。
- `POST /wallet/exchange`：钻石兑换钱包资源，`target` 支持 `stamina`、`battle_chance`、`plaza_craft`；购买广场合成次数要求广场已解锁，并返回更新后的广场每日上限、剩余次数和下一次价格。
- `POST /admin/codes/batches`：管理员批量生成兑换码。
- `GET /admin/codes/batches`：管理员查看兑换码批次与备注。
- `GET /admin/codes`：管理员查询兑换码，支持批次和状态筛选。
- `PATCH /admin/codes/{code_id}`：管理员启用或禁用单个兑换码。
- `PATCH /admin/codes/batches/{batch}`：管理员启用或禁用整个兑换码批次。
- `GET /admin/recipes`：管理员浏览合成数据库，支持材料/结果搜索、成功/失败状态、结果类型筛选。
- `PATCH /admin/objects/{object_id}`：管理员编辑对象详情。
- `DELETE /admin/plaza/displays/{display_id}`：管理员撤下指定广场展示，保留历史广场合成记录并写入审计日志。
- `PATCH /admin/recipes/{recipe_id}`：管理员手动修改配方结果或标记失败。
- `POST /admin/recipes/{recipe_id}/regenerate`：管理员重新调用 LLM/mock 生成配方结果，并同步内存缓存。
- `GET /admin/players`：管理员搜索玩家并查看 ELO、发现数、战斗数、好友数、最后登录时间和最后登录 IP。
- `GET /admin/players/{user_id}`：管理员查看单个玩家摘要。
- `GET /admin/audits`：管理员查看审计日志；离线工具产生的系统审计 `admin_user_id` 可为空。
- `GET /admin/metrics`：管理员查看进程启动时间、HTTP/LLM/合成缓存/战斗计数、延迟聚合和 `db_pool` 连接池实时状态；`db_pool` 包含 pool size、checked in/out、overflow、checkout 等待均值/最大值和 timeout 计数。

# API 地图

基础路径：`/api`

错误响应统一包含 `error` 与 `detail` 字段。参数校验错误额外包含 `fields`，且不会回显请求输入值。

## 认证

- `POST /auth/register`：注册，昵称会按当前内容安全规则拦截色情/性化内容和中国政治敏感内容；成功后写入四个初始元素发现记录，并记录首次登录时间与真实 IP。
- `POST /auth/login`：登录，并刷新 `last_login_at` 与 `last_login_ip`；`last_login_ip` 仅管理员玩家接口返回。
- `POST /auth/logout`：退出。
- `GET /auth/me`：当前用户；用户字段包含每日免费体力 `stamina/stamina_max`（每天刷新至 30）、下一次刷新时间 `stamina_refresh_at` 和永久体力 `permanent_stamina`。新玩家注册时获得 100 点永久体力，永久体力可购买、无上限且不过期；还包含 `craft_category_inheritance_enabled` 合成分类继承偏好和 `wish_points` 许愿值。
- `PATCH /auth/profile`：更新账号资料/偏好。请求体支持可选 `nickname` 和 `craft_category_inheritance_enabled`；传入昵称时同样执行昵称内容安全拦截和唯一性校验，昵称实际变化时会在同一事务同步对象首发人、日赛公开昵称，并清除普通排行榜与场景排行榜昵称缓存；传入分类继承偏好时保存布尔值。
- `PATCH /auth/password`：修改密码。
- `POST /auth/reset-objects`：重置当前玩家对象进度，清空额外解锁、对象分类/偏好、广场展示和阵容后重新发放水、火、土、风；体力、对战次数、钻石、许愿值、账号资料和历史记录不变，返回 `{ user }`。

## 对象与同步

- `GET /objects/mine`：玩家已发现对象，支持 `type`、`q`、`limit`、`offset`；对象响应包含 `first_discoverer_id`、`discovery_method` 与 `is_first_discoverer`，前端用首发者 ID/布尔值识别“我的首发”。
- `GET /objects/{object_id}`：对象详情，服务端通过玩家 bitmap 校验发现权限，未发现返回 403；同样返回该玩家的 `first_discoverer_id`、`discovery_method` 与 `is_first_discoverer`。接口有全局并发保护，并限制每个登录玩家最多 1 QPS，超过限制返回带 `Retry-After` 的 429。
- `DELETE /objects/{object_id}`：销毁当前玩家已发现的非初始对象，同事务清理 bitmap、发现记录、阵容和对象分类/偏好引用，并给玩家增加 1 点 `wish_points`；响应返回对象库数量、上限、被销毁对象 ID 和最新许愿值。水、火、土、风四个初始元素不可销毁。
- `GET /object-categories` / `POST /object-categories` / `PATCH /object-categories/{id}` / `DELETE /object-categories/{id}`：玩家自定义对象分类。
- `POST /object-categories/auto-classify`：自动生成/复用对象分类。请求包含分类名和 50 字以内分类要求，后端只把玩家全仓库未封禁对象的名字分批交给 LLM/mock 判断，成功后增量加入该分类并按参与分类对象数扣费：2000 个以下 1000 钻石，3000 个以下 2000 钻石，4000 个以下 3000 钻石，之后继续按每 1000 个对象增加 1000 钻石；LLM 或写库失败不扣费，零命中也算成功请求并扣费。
- `PUT /objects/{object_id}/categories`：更新单个对象的自定义分类归属。
- `GET /object-preferences`：读取当前玩家保存到服务器的对象库收纳信息，包含 `category_tab_order`、`object_order` 与 `object_groups`。
- `PUT /object-preferences`：上传当前玩家对象库收纳信息；服务端会清理非法 tab、非本人分类、未发现对象 ID、重复项、非法收纳组和少于 2 个成员的组。
- `GET /sync/pull`：手动分页同步，每天首个 page=1 调用计数，限 2 次。
- 对象响应字段包含 `background`、`specialty`、`weakness`；生物与装备会使用这些字段。旧现实/历史/幻想/神话背景池只用于 `casual` 休闲场景匹配；严格场景保存和战斗按场景规则审核。
- 对象响应字段包含 `source`，取值为 `system`、`llm` 或 `easter_egg`；彩蛋对象由启动 JSON 加载，不会作为未缓存合成的 LLM 输入或 LLM 结果复用对象。

## 合成

- `POST /craft`：提交两个对象 ID。服务端校验 bitmap、查询进程内全局缓存；内存未命中时会按配方唯一键回查数据库，数据库仍未命中才调用 LLM/mock，并写入 recipe cache。若玩家的 `craft_category_inheritance_enabled` 开启且两个材料在当前玩家对象库中拥有共同自定义分类，成功产物会自动增量加入这些共同分类，关闭后只影响后续合成且不删除已有分类。新生成对象的名称、描述、角色简介、特长、弱点和依据说明强烈建议使用自然简体中文或通行中文译名，但服务端不再因为这些字段是英文或中英混合而拒绝；它们仍会拦截无效控制字符、色情/性化内容和中国政治敏感内容。新生成的 `equipment` 与 `creature` 都会带 `background`、`specialty`、`weakness`，装备不需要 `character_summary`。模型生成有 65 秒服务端总时限，早于前端 75 秒等待时限；超时返回 504 和“AI调用超时，本次不扣费，请稍后再试”，不写配方、不扣每日免费/永久体力、不消耗广场次数或悬赏临时材料。供应商错误或返回内容校验失败时同样不扣体力；上游 AI 返回 429 时接口 detail 明确为“当前AI引擎忙，请稍后再试”，并立即停止本次重试；成功合成按“每日免费体力优先、永久体力其次”扣 1 点。
- `POST /craft` 带 `ingredient_sources` 时除广场材料外还支持 `source=bounty_temp`。临时悬赏材料必须携带 `bounty_temp_material_id`，且一次合成只能和 1 个自有对象搭配，不能与广场材料或另一个临时材料叠加；只有成功合成会扣 1 次临时使用次数，失败配方、缓存失败和 LLM 错误都不扣次数。

## 竞速

- `GET /speedruns/bootstrap`：返回竞速上限、当前玩家的基础四元素、官方主挑战和主挑战榜。主挑战默认对象 ID 为 `96449`；如果对象不存在或已封禁，返回空对象和可展示说明。
- `POST /speedruns/craft`：竞速合成。请求体 `{ step_index, inventory_object_ids, previous_step_token, ingredient_ids, operation }`；服务端验证基础四元素起局、签名步骤链、材料属于当前竞速对象清单且不超过 200 步。成功和逻辑失败都会返回 `step_token` 并计入步数；体力不足、满仓、非法链路等错误不计步。竞速成功产物照常进入玩家对象库并受容量限制，发现方式为 `speedrun`。
- `POST /speedruns/submit`：提交当前局产物。请求体 `{ result_object_id, steps: [{ token }] }`；后端验签并重放步骤链，只允许提交本局成功产出的非基础对象。同一玩家同一对象只保留最低步数，所有有效提交都会累计 `challenge_count`，响应返回本次提交对象的榜单。
- `GET /speedruns/leaderboard`：读取官方主挑战最少步 TOP10，返回对象、榜单、当前玩家条目、总有效提交次数和挑战人数；排序为 `step_count asc, updated_at asc, id asc`。玩家端不支持通过对象 ID 查询任意竞速榜。
- `GET /speedruns/records/{record_id}`：读取单条竞速最佳记录和完整合成顺序。

## 神灯

- `POST /wishing-lamp/wish`：请求体 `{ "wish": "1-20 字愿望" }`，成功时花费 200 点 `wish_points`，生成一个对象加入当前玩家对象库，并返回 `{ object, cost_wish_points, wish_points, first_discovery, twist_note }`。神灯使用独立模型配置 `HEROCRAFT_WISH_LAMP_LLM_MODEL`，默认 `deepseek-v4-pro`，不复用标准 `HEROCRAFT_LLM_MODEL`。结果必须字面满足愿望但明显扭曲玩家本意，直接写目标词条时不能返回该词条或同义替代；对象仍执行普通 LLM 内容安全、文本规范、背景池和神话尺度校验，发现记录 `method=wish`，不写 recipe cache。余额不足、对象库满、愿望违规、模型/审核失败、结果无扭曲、已拥有结果或撞到封禁/彩蛋对象时都不扣费。

## 广场

- `GET /plaza/status`：返回广场解锁状态、每日广场合成次数、今日已购买次数、下一次购买价格、当前展示对象。若当前展示对象已被封禁，服务端会清理该展示并返回空展示。
- `GET /plaza/displays`：分页返回广场展示，支持搜索、类型筛选和热度/最新排序；封禁对象不会出现在广场列表中。
- `PUT /plaza/display`：设置自己的展示对象，只允许展示自己已发现且未封禁的对象。
- `DELETE /plaza/display`：清除自己的展示对象。
- `POST /craft` 带 `ingredient_sources` 时支持广场材料；后端会校验展示记录仍有效、对象未封禁、且不能使用自己的展示对象作为广场材料。
- 广场每日基础合成次数为 3 次；玩家可在兑换中购买额外广场合成次数，当天第 1/2/3 次购买价格分别为 1000/2000/4000 钻石，之后继续翻倍。LLM 超时、供应商错误或返回内容校验失败的广场合成会保留失败审计，但不计入已用次数。

## 悬赏

- `GET /bounties/status`：返回当前玩家今日发布次数、剩余发布次数和仍可使用的临时悬赏材料。
- `GET /bounties`：分页返回进行中的悬赏，支持 `query` 按目标名搜索。
- `GET /bounties/mine`：分页返回我发布的悬赏和我完成的悬赏。
- `POST /bounties`：发布悬赏，请求体 `{ target_names, reward_diamonds }`。每名玩家每天最多发布 1 个悬赏，目标名 1-5 个，发布时直接扣除全额钻石。
- `POST /bounties/{bounty_id}/submit`：提交对象完成悬赏，请求体 `{ object_id }`。提交者必须拥有该对象，不能提交自己的悬赏；对象名经规范化后必须精确匹配任一目标名。首个有效提交者获得 `floor(reward_diamonds * 0.8)` 钻石，悬赏关闭，发布者获得该对象 3 次临时合成材料使用权。
- `DELETE /bounties/{bounty_id}`：仅发布人可撤销自己的进行中悬赏；全额退回预扣奖励钻石，悬赏保留在我的历史记录并标记为 `cancelled`，当天发布次数不恢复。已完成或已撤销的悬赏不可再次撤销。

## 阵容与战斗

- `GET /battle-scenes`：返回所有活跃官方/玩家自定义场景，字段包含 `{ id, icon, title, description, kind, source, creator_user_id, creator_nickname, heat, revision }`。按近 7 日非好友匹配战去重参战人数 `heat desc` 排序；同热度官方场景优先。自定义场景 ID 为 `custom-{id}` 且统一使用严格场景规则。
- `GET /battle-scenes/mine`：返回当前玩家创建的全部自定义场景，包含 `status`、`next_edit_at`、`description_edit_window_ends_at`、`in_description_edit_window`、`can_edit`、`can_restore` 和管理员下架原因。
- `POST /battle-scenes/custom`：请求 `{ icon, title, description }`。本地校验无效控制字符、色情和政治敏感词，LLM `custom_scene_review` 只审核政治敏感、现实暴恐、色情、极端血腥和现实宗教冲突五类禁止内容；荒诞、模糊、跨时代、跨作品、力量失衡或非中文场景不能作为拒绝理由。只有明确命中禁止内容才返回 400；模型语言、格式或供应商异常会在内部重试后使用保守规则放行，不要求玩家重复提交。审核通过后同事务扣 5000 钻石、创建公开场景、初始化场景榜缓存并写审计；余额不足不扣费。完全相同的并发/重复请求复用既有场景，不重复扣费。
- `PATCH /battle-scenes/custom/{scene_id}`：创建者免费修改自定义场景。创建后 24 小时描述调试窗内可不限次数修改 `description`，但 `icon` 和 `title` 仍受冷却限制；调试窗结束后，每次成功创建或修改按最近一次发布时间滚动冷却 168 小时。所有修改仍执行本地内容校验和 LLM 审核，审核失败不进入冷却。成功修改会 `revision + 1`，将该场景已有阵容标记为 `stale`，重置当前版本场景榜统计起点和缓存。
- `POST /battle-scenes/custom/{scene_id}/archive` / `restore`：创建者可随时归档且不退款；恢复必须等待当前冷却结束，恢复后重新开始 168 小时周期。管理员下架场景不能由创建者恢复。
- `GET /battle-scenes/{scene_id}/leaderboard`：读取该场景匹配战胜场 TOP10 缓存，返回 `{ scene, generated_at, entries, current_player }`。缓存每 10 分钟由后台任务刷新；统计只包含非好友匹配胜利，Solo/小队合并。
- `GET /loadouts`：官方场景返回全部 Solo/小队组合，未保存项 `members=[]`；自定义场景只返回玩家实际保存过的阵容，避免公开场景增长导致响应膨胀。
- `PUT /loadouts/{mode}`：保存阵容。请求体 `{ scene_id, members }`；`mode` 为 `solo` 或 `team`。休闲场景只做常规生物/装备/发现权限校验。严格场景会先为缺少背景/特长/弱点的装备走补齐流程，再调用 LLM `loadout_review` 审核；审核输入会忽略装备 `background` 与背景推断降权字段，只按装备文本事实和场景规则判断。对玩家自定义场景，安全和 JSON 结构之后以原始 `scene.description` 为最高世界设定依据，内部 `review_rules` 与通用现实性/背景/装备规则只能补充、不能收窄明确允许的高概念或跨界设定。模型明确判定阵容不符合玩家所选场景时返回带原因的 400；模型语言、格式、装备补齐或供应商异常由后端重试并以本地保守结果兜底，不阻止保存。
- `DELETE /loadouts/{mode}/{scene_id}`：清空当前玩家指定场景和模式的已保存阵容，响应 `{ mode, scene_id, deleted }`；接口幂等。删除后该阵容立即退出匹配和好友挑战候选，另一模式及历史战斗不受影响。
- `POST /battles/match`：请求体 `{ mode, scene_id }`。竞技模式、ELO 和赛季榜单已下线；传旧 `battle_type=ranked` 会返回 400。严格场景只在同 `scene_id + mode` 且审核通过的阵容中匹配，不使用 ELO、排名、背景池或重复对手冷却；休闲场景继续按双方最高生物背景池匹配。自定义场景的战斗判定同样以原始描述为世界设定真值，通用背景降权、装备适配和平衡规则只处理描述未定义部分。非好友匹配战胜利方同事务获得 1 点许愿值，平局或失败不发；严格场景中挑战方获胜时，还会按旧竞技战利品规则从防守方对象库复制 1 个挑战方未拥有的未封禁对象。
- `POST /battles/friend`：好友切磋。请求体 `{ friend_id, mode, scene_id, payment_method? }`，双方必须都有同场景同模式阵容；不发许愿值、不计场景榜。`payment_method=chance` 消耗发起方 1 次今日对战次数；`diamonds` 时发起方至少 100 钻石，不消耗今日对战次数，并按本次请求实际 LLM token 流水中各模型保存的费率计价：每条流水按 `total_tokens * diamonds_per_million_tokens` 累加后除以 1,000,000 向上取整，默认每百万 token 9,000 钻石。LLM 失败、校验失败或未写入战斗都不扣费。
- `GET /battles/mine`：战斗日志，返回场景信息、`created_at`、双方昵称、支付字段、`wish_points_awarded`、`trophy`、阵容快照摘要，以及当前查看者自己的 `image_generation`；平局战斗的 `winner_user_id` 为 `null`。
- `GET /battles/{battle_id}`：战斗详情，只有参战双方可见，包含双方昵称、双方阵容快照、场景、支付字段、许愿值奖励、战利品结果、LLM 审计字段和当前查看者自己的图片生成状态；新战斗的 ELO 变化字段固定为 `null`。
- `POST /battles/{battle_id}/image-generation`：请求 `{ request_token, style_prompt? }`，只有参战者可为自己生成该记录的 3:2 战斗图片。`style_prompt` 为 1–1000 字符的纯画风偏好，省略时使用服务端默认战斗插画风格；它作为低优先级不可信数据与场景、战报和双方快照一起交给当前文本 LLM 供应商，不能覆盖战斗事实、自定义场景或安全规则。每次首次生成或重绘预扣 500 钻石并返回 `202`；相同 token 幂等且保持首次提交的画风，已有任务进行中返回 409。后台生成镜头提示词后调用 Seedream；成功保存玩家私有 WebP，失败或服务重启自动退款，重绘失败保留旧图。
- `GET /battles/{battle_id}/image-generation`：轮询当前玩家对该战斗的图片状态与最新钻石余额，状态为 `pending`、`ready` 或 `failed`。
- `GET /battle-images/{token}.webp`：读取当前登录玩家自己的战斗图片；即使另一名参战者知道 token 也不能读取。图片 token 随成功重绘更新。

## 好友与消息

- `GET /friends/search`：按昵称搜索。
- `GET /friends`：好友列表，当前每名玩家最多 50 名好友。
- `POST /friends/requests`：发送好友申请。
- `GET /friends/requests`：收到的待处理申请。
- `POST /friends/requests/accept`：接受申请。
- `POST /friends/requests/reject`：拒绝申请。
- `DELETE /friends/{friend_id}`：删除好友；删除后双方不再能发起好友切磋。
- `GET /messages`：消息与战斗日志。
- `POST /messages/{message_id}/read`：标记消息已读。

## 兑换码与后台

- `GET /daily-contest/today`：读取今日日赛主题、前五榜单、当前玩家剩余提交次数和我的提交；同一个日赛中同名对象只能被提交一次。首次生成主题时按日期在历史、奇幻、科幻、自然、生物、概念、文化、荒诞、冒险和日常发明十类主题族间稳定轮换，当天已落库主题保持不变。
- `POST /daily-contest/submit`：提交当前玩家已发现且未封禁对象进入日赛评审；如果同名对象今天已由任意玩家提交过，返回 409 且不消耗提交次数、不调用 LLM。Prompt 要求评审说明和比较说明以简体中文为主，但模型返回英文或繁体展示文本时由后端规范化或保留，不再把语言质量问题作为玩家错误；排名 ID、资格与名次一致性等会改变比赛结果的结构仍严格校验。
- `POST /codes/redeem`：兑换钻石。
- `POST /wallet/exchange`：钻石兑换钱包资源，`target` 支持 `stamina`、`battle_chance`、`plaza_craft`、`object_storage`；`target=stamina` 按每 100 钻石增加 1 点永久体力，无上限且不过期；购买广场合成次数要求广场已解锁；购买对象库容量按每 100 钻石增加 100 上限，最高 5000；响应返回更新后的每日免费/永久体力、对象库数量/上限、广场每日上限、剩余次数和下一次价格。
- `POST /admin/codes/batches`：管理员批量生成兑换码。
- `GET /admin/codes/batches`：管理员查看兑换码批次与备注。
- `GET /admin/codes`：管理员查询兑换码，支持批次和状态筛选。
- `PATCH /admin/codes/{code_id}`：管理员启用或禁用单个兑换码。
- `PATCH /admin/codes/batches/{batch}`：管理员启用或禁用整个兑换码批次。
- `GET /admin/overview`：管理员查看运营概览，包含非管理员注册玩家数、24h 活跃玩家数、对象数和配方数。
- `GET /admin/recipes`：管理员搜索合成数据库，支持材料/结果搜索、成功/失败状态、结果类型筛选；前端后台默认不展示全量列表，搜索后加载。
- `POST /admin/recipes`：管理员手动新增配方。材料和成功产物都必须是已有未封禁对象；加法配方会规范化材料顺序，重复组合返回冲突；写入后立即同步内存 recipe cache。
- `GET /admin/objects`：管理员搜索对象，支持对象名/ID 与类型筛选；搜索结果会把 ID 精确命中和名称完全匹配排在模糊匹配之前。
- `GET /admin/objects/{object_id}/craft-path`：管理员分析指定对象从水、火、土、风出发的最短合成路径；只读取成功配方，不调用 LLM、不写库，返回可达状态、运行耗时、扫描配方数、步骤列表和嵌套路径树。
- `PATCH /admin/objects/{object_id}`：管理员编辑对象详情、封禁状态和封禁原因。
- `DELETE /admin/plaza/displays/{display_id}`：管理员撤下指定广场展示，保留历史广场合成记录并写入审计日志。
- `PATCH /admin/recipes/{recipe_id}`：管理员手动修改配方结果或标记失败，清空旧 LLM 原始响应/耗时并同步内存 recipe cache。
- `POST /admin/recipes/{recipe_id}/regenerate`：管理员重新调用 LLM/mock 生成配方结果，并同步内存缓存。
- `GET /admin/players`：管理员搜索玩家并查看登录名、昵称、钻石、许愿值、每日免费体力、永久体力、发现数、战斗数、好友数、最后登录时间和最后登录 IP；支持登录名、昵称、最近登录 IP 和数字 ID 搜索。
- `GET /admin/players/{user_id}`：管理员查看单个玩家摘要。
- `POST /admin/players/{user_id}/objects`：管理员给玩家发放已有未封禁对象，忽略对象库容量上限，写入 bitmap、发现记录 `method=admin_grant` 和审计日志；重复发放返回 `granted=false`。
- `POST /admin/players/{user_id}/wish-points`：管理员给指定玩家增加许愿值。请求体 `{ amount, note? }`，`amount` 必须为正整数；成功后返回后台玩家操作响应并写 `add_player_wish_points` 审计。
- `PATCH /admin/players/{user_id}/ban`：管理员封禁或解封玩家，禁止封禁自己或管理员账号；被封禁玩家无法登录，现有登录态也无法继续调用接口。
- `PATCH /admin/players/{user_id}/nickname`：管理员修改玩家昵称，复用昵称安全与唯一性校验，并同步首发现者、日赛提交昵称，清除普通排行榜与场景排行榜缓存。
- `PATCH /admin/daily-contest/today`：管理员重置今日日赛主题，保存后会删除今日所有提交记录并恢复所有玩家今日可提交次数；日赛评审由 LLM 执行资格与排序判断，prompt 会把“日常用品”作为普通生活语境硬门槛，并要求拒绝缺少自洽依据的粗暴定语累加对象。
- `GET /admin/speedruns/main-challenge` / `PATCH /admin/speedruns/main-challenge`：读取或切换官方竞速主挑战对象 ID；保存时要求对象存在且未封禁，并写入 `update_speedrun_main_challenge` 审计。
- `GET /admin/battle-scenes/custom`：管理员查看全部自定义场景、创建者、状态、审核结论、版本和热度。
- `PATCH /admin/battle-scenes/custom/{scene_id}`：请求 `{ status: "active" | "admin_disabled", reason }`，管理员强制下架或恢复场景并写审计；原因必填。
- `GET /admin/audits`：管理员查看审计日志；离线工具产生的系统审计 `admin_user_id` 可为空。
- `GET /admin/metrics`：管理员查看进程启动时间、HTTP/LLM/合成缓存/战斗计数、延迟聚合、`db_pool` 连接池实时状态和 LLM token 用量聚合；`db_pool` 包含 pool size、checked in/out、overflow、checkout 等待均值/最大值和 timeout 计数，`llm_token_usage` 包含 prompt/completion/total tokens 与按 feature 汇总的 total tokens。
- `GET /admin/llm-token-usage`：管理员分页查询 LLM token 用量流水，支持 `user_id`、`feature`、`model`、`status`、`created_from`、`created_to`、`limit`、`offset` 过滤。流水按每一次实际发给模型供应商的请求尝试记录，包含 `request_id`、玩家归因、来源、feature、operation、provider、model、mock 标记、attempt、status、token 数、调用时的 `diamonds_per_million_tokens` 费率快照、延迟、错误和上下文摘要；普通玩家不可访问。
- `GET /admin/llm-provider`：管理员读取当前文本 LLM 供应商及 DeepSeek/Qwen/智谱 GLM 候选项，返回每个供应商的生效模型、调用参数 JSON、每百万 token 钻石比例、配置状态和更新时间，不返回 API URL 或密钥。
- `PATCH /admin/llm-provider`：请求 `{ provider: "deepseek" | "qwen" | "zhipu" }`，立即切换后续文本 LLM 调用并持久化到 `llm_provider_settings`；未配置的真实供应商不能启用，切换写 `switch_llm_provider` 管理员审计。已开始的调用继续使用开始时选定的供应商。
- `PATCH /admin/llm-provider/{provider}/profile`：管理员更新单个供应商的 `{ model, request_parameters, diamonds_per_million_tokens }`。调用参数必须是 JSON 对象，不能覆盖 `model`、`messages`、`response_format`、`stream` 等核心字段；保存写 `update_llm_provider_profile` 审计并立即影响之后开始的调用，但不会自动切换当前供应商。token 流水会保存调用当时的费率快照，保证后续改价不改变历史扣费。

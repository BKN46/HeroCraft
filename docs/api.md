# API 地图

基础路径：`/api`

错误响应统一包含 `error` 与 `detail` 字段。参数校验错误额外包含 `fields`，且不会回显请求输入值。

## 认证

- `POST /auth/register`：注册，成功后写入四个初始元素发现记录。
- `POST /auth/login`：登录，并刷新 `last_login_at`。
- `POST /auth/logout`：退出。
- `GET /auth/me`：当前用户。
- `PATCH /auth/profile`：修改昵称。
- `PATCH /auth/password`：修改密码。

## 对象与同步

- `GET /objects/mine`：玩家已发现对象，支持 `type`、`q`、`limit`、`offset`。
- `GET /objects/{object_id}`：对象详情，服务端校验发现权限。
- `GET /sync/pull`：手动分页同步，每天首个 page=1 调用计数，限 2 次。

## 合成

- `POST /craft`：提交两个对象 ID。服务端校验 bitmap、查询全局缓存、未命中时调用 LLM/mock，并写入 recipe cache。

## 阵容与战斗

- `GET /loadouts`：获取 Solo/小队阵容。
- `PUT /loadouts/{mode}`：保存阵容，校验生物/装备类型和发现权限。
- `POST /battles/match`：异步匹配并战斗，支持 `casual` 与 `ranked`，返回环境、天气、摘要、阵容快照、ELO 变化和 LLM 判定耗时。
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

- `POST /codes/redeem`：兑换对战次数。
- `POST /admin/codes/batches`：管理员批量生成兑换码。
- `GET /admin/codes/batches`：管理员查看兑换码批次与备注。
- `GET /admin/codes`：管理员查询兑换码，支持批次和状态筛选。
- `PATCH /admin/codes/{code_id}`：管理员启用或禁用单个兑换码。
- `PATCH /admin/codes/batches/{batch}`：管理员启用或禁用整个兑换码批次。
- `GET /admin/recipes`：管理员浏览合成数据库，支持材料/结果搜索、成功/失败状态、结果类型筛选。
- `PATCH /admin/objects/{object_id}`：管理员编辑对象详情。
- `PATCH /admin/recipes/{recipe_id}`：管理员手动修改配方结果或标记失败。
- `POST /admin/recipes/{recipe_id}/regenerate`：管理员重新调用 LLM/mock 生成配方结果，并同步内存缓存。
- `GET /admin/players`：管理员搜索玩家并查看 ELO、发现数、战斗数、好友数、最后登录时间。
- `GET /admin/players/{user_id}`：管理员查看单个玩家摘要。
- `GET /admin/audits`：管理员查看审计日志。
- `GET /admin/metrics`：管理员查看进程启动时间、HTTP/LLM/合成缓存/战斗计数和延迟聚合。

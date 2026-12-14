# 前端架构索引

HeroCraft 前端使用 React + TypeScript + Vite。入口文件保持轻量，业务页面按 feature 拆分，方便后续 agent 快速定位修改点。

## 入口与全局状态

- `frontend/index.html`：在应用入口上方显示 2026 年 12 月 31 日停服公告，访客和已登录玩家打开页面均可看到。
- `frontend/src/App.tsx`：只包装 `GameStateProvider` 并渲染 `AppContent`，不要继续添加业务页面。
- `frontend/src/app/AppContent.tsx`：应用壳层，负责顶栏、导航、主工作区、移动端功能页、每日免费/永久体力/许愿值展示和跨 feature 的 slot 传递；竞速页作为独立主工作区渲染，不挂在普通合成页侧栏。
- `frontend/src/app/tabs.ts`：导航 tab 定义与 hash route 解析。
- `frontend/src/app/useHashTab.ts`：轻量 hash 路由 hook，支持刷新后回到当前功能页。
- `frontend/src/gameStore.tsx`：用户、对象库、分类、阵容、通知等全局事实状态。

## 共享层

- `frontend/src/shared/common.tsx`：跨 feature 使用的类型、常量、格式化函数、hooks、`LoadingState`、`EmptyState`。
- `frontend/src/api.ts`：后端 API client。
- `frontend/src/db.ts`：IndexedDB v5 缓存、收藏、导出等本地存储；`objects` 保存对象库，`recipes` 保存成功/失败公式，`objectDetails` 按“玩家 ID + 对象 ID”保存详情和已知合成来源。
- 对象库分类 tab 顺序、自定义对象顺序和同类项收纳组默认使用 `localStorage`；同步弹窗内的收纳信息按钮再通过 `objectPreferences` / `updateObjectPreferences` 与服务器交换。
- `frontend/src/gameRules.ts`：可测试的纯业务规则，如对象筛选、阵容校验、日赛预筛。

## Feature 模块

- `features/auth/AuthScreen.tsx`：登录与注册。
- `features/craft/CraftPanel.tsx`：合成台、对象库工具栏、AI 自动分类入口、分类 tab 条、自定义排序、同类项收纳组、同步、销毁、详情侧栏承载；两材料槽之间提供紧凑的加减切换与顺序调换控件，交换时保留自有/广场/悬赏临时材料来源；合成按钮按每日免费体力加永久体力判断是否可用，成功结果使用单对象增量缓存且不等待详情/用户刷新，网络中断或 75 秒超时后解除操作锁并延迟对账；AI 自动分类弹窗按当前未封禁对象数预估阶梯价格，销毁非初始对象成功后刷新许愿值。
- `features/speedrun/SpeedrunPanel.tsx`：竞速台，从基础四元素开始，本地保存当前局、步骤 token 和对象清单；当前局对象复用合成页方块卡且不展示对象 ID；支持撤销上一竞速步骤与重置二次确认，移动端操作按钮使用独立布局避免挤压；移动端用“合成/榜单”切换避免榜单覆盖操作区；调用竞速合成/提交 API，展示主挑战最少步榜、有效提交次数、提交结果榜和完整合成顺序，玩家端不提供对象 ID 榜单查询。
- `features/objects/ObjectLibrary.tsx`：`ObjectGrid`、`ObjectCard`、收纳组折叠卡、对象详情、分类编辑、合成来源树；对象网格在普通排序和自定义排序下都使用虚拟滚动承载大对象库。
- `features/objects/objectDetailCache.ts`：对象详情 cache-first 读取和同对象并发请求去重；首次 API 响应同时写入按玩家隔离的详情缓存与本地公式缓存，后续打开详情和展开来源树不重复请求。
- `features/plaza/PlazaPanel.tsx`：广场状态、展示对象选择、广场列表；管理员可在列表中撤下展示。
- `features/bounties/BountyPanel.tsx`：悬赏发布、进行中悬赏列表、发布人撤销并退回奖励、提交对象选择、我的悬赏记录和临时悬赏材料入口；临时材料通过 `CraftSlotItem.source=bounty_temp` 放入合成台。
- `features/lamp/WishingLampPanel.tsx`：神灯许愿页，展示许愿值余额、20 字愿望输入、200 点消耗、扭曲说明和生成结果；成功后更新全局用户与对象库缓存。
- `features/account/AccountPanel.tsx`：账号资料、改密、显示偏好、游戏偏好（合成结果继承共同分类）、每日免费/永久体力展示和对象进度重置；重置成功后由应用壳层刷新用户、对象库、分类和阵容。
- `features/loadouts/LoadoutPanel.tsx`：按场景保存或清空 Solo/小队阵容；复用按热度排序的横向紧凑场景选择器，严格场景保存时展示 LLM 审核状态和拒绝原因，休闲场景沿用旧背景池。清空操作二次确认，并在成功后刷新全局阵容状态。
- `features/battle/BattlePanel.tsx`：横向热度场景选择、Solo/小队匹配、场景胜场 TOP10、许愿值与严格场景战利品提示、带 UTC+8 挑战时间和对手昵称的战斗日志、钻石挑战费用摘要和战斗快照。
- `features/battle/BattleImagePanel.tsx`：完整战斗详情复用的玩家私有 AI 图片区；生成/重绘使用带默认、写实照片、四格和美漫预设的确认卡片，可编辑纯画风 System Prompt，并在确认时写入浏览器级 `localStorage` 作为下次默认。组件同时承载 500 钻石确认、pending 轮询、旧图保留、3:2 预览、放大、下载和错误/退款状态，不在日志摘要行加载。
- `features/battle/SceneCarousel.tsx`：战斗页、阵容页和好友页共享的三排紧凑场景选择器；场景按每列三张向右延伸，移动端触摸横滑，桌面端提供左右滚动按钮，卡片只显示 emoji、标题和近 7 日热度，选中场景详情在下方摘要展示。
- `features/battle/SceneWorkshop.tsx`：玩家自定义场景创建与管理弹窗，承载 5000 钻石创建、LLM 审核等待、创建后 24 小时不限次描述调试、后续每周修改、归档和恢复状态；调试窗内编辑表单锁定标题与 emoji，只开放描述。
- `features/daily/DailyContestPanel.tsx`：日赛主题、提交对象、提交历史和榜单。
- `features/admin/AdminPanel.tsx`：管理员后台在页面内按“总览、内容、运营、场景审核、玩家”拆分子 tab，切换时保留各模块已输入的筛选和表单状态；总览承载运营概览、运行指标和审计日志，内容承载配方/合成路径/对象管理，运营承载文本 AI 供应商切换、各供应商模型/JSON 调用参数/每百万 token 钻石比例编辑、日赛和竞速主挑战。供应商控件只展示后端返回的固定候选，不接收 URL 或密钥；配置保存与当前供应商切换分离。场景审核支持按状态、标题、创建者或 ID 本地筛选，列表默认仅展示紧凑摘要，场景说明和审核结论按需展开，并保留强制下架/恢复操作；配方、对象和玩家列表默认搜索后展示，对象搜索结果显示来源。
- `features/social/SocialPanel.tsx`：好友搜索、申请、50 人上限提示、删除好友；复用紧凑场景选择器横向滑动选场景，并在下方显示选中简介；支持按场景发起次数切磋和钻石切磋，钻石不足 100 时禁用钻石入口，成功后刷新账号余额。
- `features/messages/MessagesPanel.tsx`：消息中心；战斗消息可在消息卡片内联展开完整战斗详情，复用战斗页详情组件并展示钻石挑战 token、钻石费用和当前玩家自己的战斗图片生成入口。
- `features/redeem/RedeemPanel.tsx`：兑换码、钱包兑换、永久体力购买、对象库容量购买、每日免费体力/永久体力展示、广场合成次数购买、管理员兑换码批次。

## 样式入口

- `frontend/src/main.tsx` 只导入 `frontend/src/styles/index.css`。
- `styles/index.css` 当前兼容导入旧 `styles.css`；后续拆 CSS 时从这里继续拆成 `base.css`、`layout.css`、`objects.css`、`craft.css` 等模块。
- 组件迁移时优先保持既有 className，避免无关视觉回归。

## 修改约定

- 新功能优先放入对应 `features/*`；跨页面复用逻辑放入 `shared/common.tsx` 或 `gameRules.ts`。
- 纯规则优先放 `gameRules.ts` 并配套 Vitest；涉及 API、IndexedDB 或 React 状态的逻辑留在 feature 或 store。
- `CraftSlotItem` 等跨广场/合成台的共享类型在 `shared/common.tsx`，避免 feature 之间互相深依赖。
- `App.tsx` 和 `main.tsx` 应保持入口职责；新增页面导航改 `app/tabs.ts` 与 `AppContent.tsx`。

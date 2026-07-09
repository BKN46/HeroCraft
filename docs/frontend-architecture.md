# 前端架构索引

HeroCraft 前端使用 React + TypeScript + Vite。入口文件保持轻量，业务页面按 feature 拆分，方便后续 agent 快速定位修改点。

## 入口与全局状态

- `frontend/src/App.tsx`：只包装 `GameStateProvider` 并渲染 `AppContent`，不要继续添加业务页面。
- `frontend/src/app/AppContent.tsx`：应用壳层，负责顶栏、导航、主工作区、移动端功能页、体力/休息储备/许愿值展示和跨 feature 的 slot 传递；竞速页作为独立主工作区渲染，不挂在普通合成页侧栏。
- `frontend/src/app/tabs.ts`：导航 tab 定义与 hash route 解析。
- `frontend/src/app/useHashTab.ts`：轻量 hash 路由 hook，支持刷新后回到当前功能页。
- `frontend/src/gameStore.tsx`：用户、对象库、分类、阵容、通知等全局事实状态。

## 共享层

- `frontend/src/shared/common.tsx`：跨 feature 使用的类型、常量、格式化函数、hooks、`LoadingState`、`EmptyState`。
- `frontend/src/api.ts`：后端 API client。
- `frontend/src/db.ts`：IndexedDB 缓存、收藏、导出等本地存储。
- 对象库分类 tab 顺序、自定义对象顺序和同类项收纳组默认使用 `localStorage`；同步弹窗内的收纳信息按钮再通过 `objectPreferences` / `updateObjectPreferences` 与服务器交换。
- `frontend/src/gameRules.ts`：可测试的纯业务规则，如对象筛选、阵容校验、日赛预筛。

## Feature 模块

- `features/auth/AuthScreen.tsx`：登录与注册。
- `features/craft/CraftPanel.tsx`：合成台、对象库工具栏、AI 自动分类入口、分类 tab 条、自定义排序、同类项收纳组、同步、销毁、详情侧栏承载；合成按钮按普通体力加休息储备判断是否可用，AI 自动分类弹窗按当前未封禁对象数预估阶梯价格，销毁非初始对象成功后刷新许愿值。
- `features/speedrun/SpeedrunPanel.tsx`：竞速台，从基础四元素开始，本地保存当前局、步骤 token 和对象清单；当前局对象复用合成页方块卡且不展示对象 ID；支持撤销上一竞速步骤与重置二次确认，移动端操作按钮使用独立布局避免挤压；移动端用“合成/榜单”切换避免榜单覆盖操作区；调用竞速合成/提交 API，展示主挑战最少步榜、有效提交次数、提交结果榜和完整合成顺序，玩家端不提供对象 ID 榜单查询。
- `features/objects/ObjectLibrary.tsx`：`ObjectGrid`、`ObjectCard`、收纳组折叠卡、对象详情、分类编辑、合成来源树；对象网格在普通排序和自定义排序下都使用虚拟滚动承载大对象库。
- `features/plaza/PlazaPanel.tsx`：广场状态、展示对象选择、广场列表；管理员可在列表中撤下展示。
- `features/bounties/BountyPanel.tsx`：悬赏发布、进行中悬赏列表、提交对象选择、我的悬赏记录和临时悬赏材料入口；临时材料通过 `CraftSlotItem.source=bounty_temp` 放入合成台。
- `features/lamp/WishingLampPanel.tsx`：神灯许愿页，展示许愿值余额、20 字愿望输入、200 点消耗、扭曲说明和生成结果；成功后更新全局用户与对象库缓存。
- `features/account/AccountPanel.tsx`：账号资料、改密、显示偏好、游戏偏好（合成结果继承共同分类）、普通体力/休息储备展示和对象进度重置；重置成功后由应用壳层刷新用户、对象库、分类和阵容。
- `features/loadouts/LoadoutPanel.tsx`：按场景保存 Solo/小队阵容；严格场景保存时展示 LLM 审核状态和拒绝原因，休闲场景沿用旧背景池。
- `features/battle/BattlePanel.tsx`：场景选择、Solo/小队匹配、场景胜场 TOP10、许愿值与严格场景战利品提示、带 UTC+8 挑战时间和对手昵称的战斗日志、钻石挑战费用摘要和战斗快照。
- `features/daily/DailyContestPanel.tsx`：日赛主题、提交对象、提交历史和榜单。
- `features/admin/AdminPanel.tsx`：管理员运营概览、配方搜索/新增/改结果、合成最短路径分析、对象搜索/编辑、玩家封禁/改昵称/发放对象/加许愿值、日赛、竞速主挑战对象切换、指标和审计工具；配方、对象和玩家列表默认搜索后展示，对象搜索结果显示来源。
- `features/social/SocialPanel.tsx`：好友搜索、申请、按场景发起次数切磋和钻石切磋；钻石不足 100 时禁用钻石入口，成功后刷新账号余额。
- `features/messages/MessagesPanel.tsx`：消息中心；战斗消息可在消息卡片内联展开完整战斗详情，复用战斗页详情组件并展示钻石挑战 token 与钻石费用。
- `features/redeem/RedeemPanel.tsx`：兑换码、钱包兑换、普通体力购买、对象库容量购买、休息储备展示、广场合成次数购买、管理员兑换码批次。

## 样式入口

- `frontend/src/main.tsx` 只导入 `frontend/src/styles/index.css`。
- `styles/index.css` 当前兼容导入旧 `styles.css`；后续拆 CSS 时从这里继续拆成 `base.css`、`layout.css`、`objects.css`、`craft.css` 等模块。
- 组件迁移时优先保持既有 className，避免无关视觉回归。

## 修改约定

- 新功能优先放入对应 `features/*`；跨页面复用逻辑放入 `shared/common.tsx` 或 `gameRules.ts`。
- 纯规则优先放 `gameRules.ts` 并配套 Vitest；涉及 API、IndexedDB 或 React 状态的逻辑留在 feature 或 store。
- `CraftSlotItem` 等跨广场/合成台的共享类型在 `shared/common.tsx`，避免 feature 之间互相深依赖。
- `App.tsx` 和 `main.tsx` 应保持入口职责；新增页面导航改 `app/tabs.ts` 与 `AppContent.tsx`。

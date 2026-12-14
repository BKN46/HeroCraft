# 部署与启动指南

本文档覆盖本地直接启动和单机生产部署。当前项目不依赖 Docker；所有命令默认在 `/ssd/herocraft` 执行。

## 本地启动

### 1. 安装依赖

后端：

```bash
cd /ssd/herocraft
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
```

前端：

```bash
cd /ssd/herocraft/frontend
npm install
```

### 2. 配置环境变量

复制模板：

```bash
cd /ssd/herocraft
cp .env.example .env
```

后端不会自动读取 `.env` 文件；本地 shell 启动前需要显式导入：

```bash
cd /ssd/herocraft
set -a
source .env
set +a
```

默认建议保持 `HEROCRAFT_LLM_MOCK=true`，这样本地测试和开发不会消耗真实 LLM 额度。接入真实供应商时设置：

```bash
DEEPSEEK_API_KEY=...
HEROCRAFT_LLM_DEFAULT_PROVIDER=deepseek
HEROCRAFT_QWEN_CHAT_COMPLETIONS_URL=https://qwen.example/v1/chat/completions
HEROCRAFT_QWEN_API_KEY=
HEROCRAFT_QWEN_MODEL=qwen38
HEROCRAFT_ZHIPU_CHAT_COMPLETIONS_URL=https://open.bigmodel.cn/api/paas/v4/chat/completions
HEROCRAFT_ZHIPU_API_KEY=...
HEROCRAFT_ZHIPU_MODEL=glm-5.3-flash
HEROCRAFT_LLM_MOCK=false
HEROCRAFT_LLM_USAGE_RECORDING_ENABLED=true
```

真实客户端 IP 依赖反向代理传入 `eo-ip`、`X-Forwarded-For` 或 `X-Real-IP`。后端只信任来自 `HEROCRAFT_TRUSTED_PROXY_CIDRS` 的代理请求，默认包含 localhost 与内网段；如果后续接入 CDN/边缘代理，需要把代理出口 CIDR 加入该变量。

### 3. 数据库迁移

```bash
cd /ssd/herocraft
alembic -c backend/alembic.ini upgrade head
```

默认 SQLite 文件位于 `data/herocraft.db`。如果设置了 `HEROCRAFT_DATABASE_URL`，迁移、后端、备份脚本都必须使用同一个值。

### 4. 启动后端

```bash
cd /ssd/herocraft
set -a; source .env; set +a
python -m uvicorn backend.app.main:app --reload --host 0.0.0.0 --port 8000
```

健康检查：

```bash
curl http://localhost:8000/health
```

OpenAPI：

```text
http://localhost:8000/docs
```

### 5. 启动前端

如果需要覆盖 API 地址，确保启动前已经导出 `VITE_API_BASE_URL`：

```bash
cd /ssd/herocraft
set -a; source .env; set +a
cd frontend
npm run dev
```

默认前端地址：

```text
http://localhost:5173
```

当前线上约定：

- `http://toogle.club:36024`：Nginx 托管的生产静态资源，不随源码热更新变化。
- `http://herocraft.toogle.club`：CDN 入口，回源到本机 `36024`。
- `http://toogle.club:36034`：Vite dev 测试服务，用于前端开发验收。
- `http://toogle.club:36025`：后端 API 与健康检查端口，仅作为服务端/Nginx 回源端口；浏览器端 API 统一走当前来源的 `/api`。

## 生产部署

### 本机 systemd 托管（2026-09-10）

正式后端已由 `/etc/systemd/system/herocraft.service` 托管并启用开机自启，
工作目录 `/ssd/herocraft`，加载现有 `.env`，使用 `/usr/bin/python3` 在
`0.0.0.0:36025` 启动 Uvicorn。内存预算为 8 GiB，异常退出后自动重启。
当前 PostgreSQL 容器 `herocraft-postgres` 沿用已有 Docker 重启策略。
生产前端仍由 Nginx 托管 `frontend/dist`。

`./update_service.sh -b` 会自动识别已安装的 `herocraft.service`；没有该单元
时才使用原来的 screen 启动方式，也可显式设置 `HEROCRAFT_BACKEND_SERVICE`。
纯服务恢复用 `systemctl restart herocraft`，无需重复构建或执行迁移。

本次恢复确认数据库迁移为 `0043_llm_provider_profiles`，与源码 head 一致；
`/health` 返回 200，Nginx `/api/plaza/status` 未登录返回预期 401。

### 环境变量

生产环境需要独立的 `HEROCRAFT_SECRET_KEY`。未配置时，应用会在当前进程内生成临时密钥。

生产环境至少应配置：

```bash
HEROCRAFT_DATABASE_URL=sqlite:////var/lib/herocraft/herocraft.db
HEROCRAFT_SECRET_KEY=<long-random-secret>
HEROCRAFT_CORS_ORIGINS=https://game.example.com
DEEPSEEK_API_KEY=<deepseek-key>
HEROCRAFT_LLM_MOCK=false
HEROCRAFT_LLM_MODEL=deepseek-v4-pro
HEROCRAFT_WISH_LAMP_LLM_MODEL=deepseek-v4-pro
HEROCRAFT_LLM_DEFAULT_PROVIDER=deepseek
HEROCRAFT_QWEN_CHAT_COMPLETIONS_URL=https://qwen.example/v1/chat/completions
HEROCRAFT_QWEN_API_KEY=
HEROCRAFT_QWEN_MODEL=qwen38
HEROCRAFT_LLM_USAGE_RECORDING_ENABLED=true
HEROCRAFT_BATTLE_IMAGE_API_KEY=<volcengine-ark-key>
HEROCRAFT_BATTLE_IMAGE_API_URL=https://ark.cn-beijing.volces.com/api/v3/images/generations
HEROCRAFT_BATTLE_IMAGE_MODEL=doubao-seedream-5-0-260128
HEROCRAFT_BATTLE_IMAGE_SIZE=2400x1600
HEROCRAFT_BATTLE_IMAGE_STORAGE_DIR=/ssd/herocraft/data/battle_images
HEROCRAFT_BATTLE_IMAGE_MOCK=false
HEROCRAFT_ADMIN_LOGIN=admin
HEROCRAFT_ADMIN_PASSWORD=<bootstrap-password>
HEROCRAFT_ADMIN_NICKNAME=管理员
HEROCRAFT_SCENE_LEADERBOARD_REFRESH_INTERVAL_SECONDS=600
HEROCRAFT_DB_POOL_SIZE=40
HEROCRAFT_DB_MAX_OVERFLOW=40
HEROCRAFT_DB_POOL_TIMEOUT=20
HEROCRAFT_DB_POOL_RECYCLE=1800
HEROCRAFT_DB_IDLE_TX_TIMEOUT_MS=60000
HEROCRAFT_DB_STATEMENT_TIMEOUT_MS=30000
HEROCRAFT_OBJECT_DETAIL_MAX_CONCURRENT=16
HEROCRAFT_OBJECT_DETAIL_RATE_LIMIT=1
HEROCRAFT_OBJECT_DETAIL_RATE_WINDOW_SECONDS=1
HEROCRAFT_EASTER_EGG_OBJECTS_PATH=/ssd/herocraft/backend/app/data/easter_egg_objects.json
VITE_API_BASE_URL=/api
```

后台调度器默认启用；当前只刷新场景胜场 TOP10 缓存并执行一致性检查。场景榜默认每 10 分钟刷新，可通过 `HEROCRAFT_SCENE_LEADERBOARD_REFRESH_INTERVAL_SECONDS` 调整。旧 ELO/赛季/自动平衡结构保留历史兼容，但不再注册活跃后台任务。

DeepSeek 使用 `DEEPSEEK_BASE_URL`、`DEEPSEEK_API_KEY`、`HEROCRAFT_LLM_MODEL`，神灯在 DeepSeek 模式下可单独使用 `HEROCRAFT_WISH_LAMP_LLM_MODEL`。自部署 Qwen 使用完整的 `HEROCRAFT_QWEN_CHAT_COMPLETIONS_URL`、可选 Bearer key 和 `HEROCRAFT_QWEN_MODEL`，并附加 `enable_thinking=false`。智谱官方 GLM 使用 `HEROCRAFT_ZHIPU_CHAT_COMPLETIONS_URL`、Bearer `HEROCRAFT_ZHIPU_API_KEY` 和 `HEROCRAFT_ZHIPU_MODEL`；当前 `glm-5.3-flash` 始终思考，调用时不发送关闭思考参数。三者均使用 OpenAI Chat Completions 请求体。`HEROCRAFT_LLM_DEFAULT_PROVIDER` 只在数据库尚无选择记录时生效，之后由管理员后台切换并持久化；所有配置都只留在服务端。管理员还可在“运营 -> AI 服务”给每个供应商保存生效模型、额外 JSON 调用参数和每百万 token 钻石比例，profile 保存在 `llm_provider_profiles`，不覆盖核心 `model/messages/response_format/stream` 字段，保存不会自动切换当前供应商。所有文本功能共用当前供应商，已开始的调用不受中途切换影响。战斗图片成图仍使用独立 Ark/Seedream 配置；每次真实或 mock LLM 请求尝试继续写入 `llm_token_usage_records`，其中 `provider`、`model` 和 `diamonds_per_million_tokens` 为实际调用快照。

彩蛋对象 JSON 默认读取仓库内 `backend/app/data/easter_egg_objects.json`，生产也可以把 `HEROCRAFT_EASTER_EGG_OBJECTS_PATH` 指到受运维管理的外部文件。后端启动时会按该文件覆盖 `source=easter_egg` 对象字段。

不要把生产 `.env` 提交到仓库。`HEROCRAFT_SECRET_KEY` 更换会让旧登录 cookie 失效。`HEROCRAFT_DB_*` 连接池和 Postgres 超时参数只影响 PostgreSQL 部署；SQLite 保持原有连接行为。对象详情接口默认全局最多 16 个并发，并对同一登录账号限制为 1 QPS；`HEROCRAFT_OBJECT_DETAIL_*` 可按数据库容量调整，超过限制返回 429。

### 静态资源构建

常规发布可直接使用仓库脚本：

```bash
cd /ssd/herocraft
./update_service.sh -f   # 只构建并发布前端静态资源
./update_service.sh -b   # 只迁移并重启后端
./update_service.sh      # 前后端都更新
```

```bash
cd /ssd/herocraft
set -a; source .env; set +a
cd frontend
npm ci
VITE_API_BASE_URL=/api npm run build
restorecon -Rv /ssd/herocraft/frontend/dist
```

构建产物位于 `frontend/dist/`，由 Nginx 静态托管。前端默认使用 `/api`，生产站和 CDN 入口都通过同源 `/api` 反代到后端；显式构建时仍建议使用 `VITE_API_BASE_URL=/api`，避免环境变量中的旧绝对地址污染产物。在启用 SELinux 的主机上，`frontend/dist` 需要 `httpd_sys_content_t` 上下文；已配置持久规则后每次构建运行 `restorecon -Rv /ssd/herocraft/frontend/dist` 即可恢复。

测试前端继续使用 Vite dev 服务：

```bash
cd /ssd/herocraft/frontend
npm run dev -- --host 0.0.0.0 --port 36034 --strictPort
```

Vite dev server 已将 `/api` 代理到 `http://127.0.0.1:36025`，因此测试前端也保持浏览器同源请求。

### 后端进程

示例启动：

```bash
cd /ssd/herocraft
source .venv/bin/activate
set -a; source .env; set +a
alembic -c backend/alembic.ini upgrade head
python -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

生产建议用 systemd、supervisor 或同等进程管理器托管，并把环境变量注入到服务环境中。单机 SQLite 部署只运行一个后端写进程最简单；多进程部署前需要重新评估内存缓存、进程内锁和指标聚合策略。
`update_service.sh` 默认使用当前线上 `screen` 会话 `hcback` 重启 36025 后端；如果设置 `HEROCRAFT_BACKEND_SERVICE`，则改用 `systemctl restart`。
脚本会为迁移和 Uvicorn 固定使用同一个解释器：优先 `HEROCRAFT_BACKEND_PYTHON`，其次项目 `.venv/bin/python`，最后使用不受当前激活 venv 影响的系统 `python3`。停止现有服务前会先验证 `sqlalchemy`、`alembic` 和 `uvicorn` 均可导入。当前约 57 万条配方需要在进程启动时载入内存缓存，健康检查通常要等待约 25 秒。
`screen` 模式会关闭 Uvicorn 的重复 access log，正常 API 请求继续由 `api.request` 结构化日志记录；对象详情限流产生的高频 429 只累加指标，不逐条写日志。

### SQLite 文件与备份

战斗图片默认持久化到 `data/battle_images`，它与数据库中的付费生成记录共同构成玩家资产。无论生产数据库使用 SQLite 还是 PostgreSQL，备份和恢复都必须同时覆盖该目录；部署用户需要对目录有读写权限。前端重新构建不会改动这里的文件。

建议将数据库放在持久化目录，例如：

```text
/var/lib/herocraft/herocraft.db
```

目录需要后端进程可读写。备份使用在线备份脚本：

```bash
cd /ssd/herocraft
set -a; source .env; set +a
python backend/scripts/backup_database.py --dest /var/backups/herocraft
mkdir -p /ssd/herocraft/data/battle_images
tar -C /ssd/herocraft/data -czf /var/backups/herocraft/battle_images_$(date +%Y%m%d_%H%M%S).tar.gz battle_images
```

恢复前先停止后端进程，再替换 SQLite 文件并运行：

```bash
alembic -c backend/alembic.ini upgrade head
python backend/scripts/check_consistency.py
```

### 反向代理

Nginx 示例：

```nginx
server {
    listen 36024;
    server_name _;

    root /ssd/herocraft/frontend/dist;
    index index.html;

    location /assets/ {
        try_files $uri =404;
        expires 1y;
        add_header Cache-Control "public, max-age=31536000, immutable" always;
    }

    location /api/ {
        proxy_pass http://127.0.0.1:36025/api/;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location /health {
        proxy_pass http://127.0.0.1:36025/health;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

线上生产入口为 `toogle.club:36024` 与 `herocraft.toogle.club`，测试前端入口为 `toogle.club:36034`。`HEROCRAFT_CORS_ORIGINS` 需要包含测试前端来源；生产静态站和 CDN 入口走同源 `/api`，不依赖 CORS。
上述 Nginx 配置中的 `X-Real-IP` 与 `X-Forwarded-For` 会被后端用于刷新 `users.last_login_ip`；若前面还有 CDN，可额外透传 `eo-ip` 并更新可信代理 CIDR。

## 发布前检查

```bash
cd /ssd/herocraft
pytest -q backend/tests
cd frontend && VITE_API_BASE_URL=/api npm run build
restorecon -Rv /ssd/herocraft/frontend/dist
cd /ssd/herocraft
alembic -c backend/alembic.ini upgrade head
python backend/scripts/check_consistency.py
nginx -t
curl http://localhost:36025/health
curl -I http://localhost:36024/
```

这些命令全部通过后，再切换流量或重启生产进程。

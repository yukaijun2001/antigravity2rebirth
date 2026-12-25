# Antigravity 验活与申诉复活管理平台

面向千级 Google Antigravity 账号的自动化验活、申诉提交、定时复查与人工 noVNC 接管管理平台。

## 架构概览

- **后端（FastAPI + SQLAlchemy + PostgreSQL/SQLite + Redis）**：
  - 账号凭据（密码、2FA TOTP Secret、Cookie、代理密码）统一 Fernet 加密落盘。
  - **HTTP 协议引擎（`curl_cffi`）**：直接调用 `https://antigravity.google.com/appeal` 与 `batchexecute` RPC（`x1XYxc` 查官方状态，`UA1Goc` 提交申诉），支撑千级账号高并发巡检。
  - **有头 Chrome 辅助引擎（Playwright + 真实桌面 Chrome + Xvfb）**：在 Cookie 缺失或过期时执行完整 Google 登录（邮箱 → 密码 → 自动计算 6 位 TOTP / `Try another way` 切 Authenticator），并将有效 Cookie 回流给 HTTP 引擎；默认申诉采用 `browser_hybrid` 模式以捕获真实 `Your appeal is under review...` 瞬时页面截图。
  - **noVNC 人工接管**：登录遇到 CAPTCHA / Google 风控时，暂停在当前 Chrome 实例、代理与 Cookie 上下文中，通过 Xvfb + x11vnc + websockify 暴露实时画面，在 React 弹窗中完成人机验证后一键恢复继续执行。
  - **nocaptcha.io 自动打码**：可在“调度配置”启用 reCAPTCHA 自动求解。系统识别当前 Google 登录页的 sitekey、类型与 action，将 Token 及配套 UA / CH 指纹注入同一个有头 Chrome 会话；关闭、缺少 Token、接口失败或页面未推进时，自动回退原 noVNC 人工接管。
  - **双状态模型**：严格区分官方接口事实（`official_state`: `ACTIVE / APPEALABLE_SUSPENDED / FAMILY_MANAGER_RESTRICTED`）与本地申诉回执（`appeal_state`: `NOT_SUBMITTED / ACCEPTED_PENDING_REVIEW / RESOLVED_ACTIVE`），解决官网刷新后 `x1XYxc` 仍返回 `[2]` 导致的误重复申诉问题。
- **前端（React + TypeScript + Tailwind CSS + Vite）**：
  - 账号管理、批量导入（支持 `邮箱----密码`、`邮箱----密码----2FA Secret`、CSV、JSON）、本地 TOTP 校验器、粘性代理池与分组策略、截图留证、执行日志、noVNC 弹窗接管、全局调度配置。
  - **管理员认证**：首次部署后在登录侧栏创建管理员账号与密码，之后登录进入控制台；支持退出登录、会话过期自动回登录页与未认证路由守卫。

## 目录结构

```text
antigravity2rebirth/
├── backend/
│   ├── app/
│   │   ├── api/                 # FastAPI 路由（auth / accounts / groups / proxies / tasks / takeovers / screenshots / settings）
│   │   ├── services/            # 核心业务（管理员认证、HTTP RPC、有头 Chrome、noVNC 管理、导入、代理、调度编排）
│   │   ├── config.py            # 配置项
│   │   ├── crypto.py            # Fernet 密钥库 + RFC 6238 TOTP 本地算码
│   │   ├── database.py          # 数据库连接
│   │   ├── models.py            # ORM 数据模型
│   │   ├── schemas.py           # Pydantic DTO
│   │   └── main.py              # FastAPI 入口
│   ├── tests/                   # 自动化测试
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/                 # API 客户端
│   │   ├── components/          # 状态标签、批量导入弹窗、账号抽屉、noVNC 弹窗
│   │   ├── pages/               # 代理池与分组页、全局配置页
│   │   ├── types/               # TypeScript 类型定义
│   │   ├── App.tsx
│   │   └── main.tsx
│   └── package.json
├── deploy/
│   ├── Dockerfile.backend       # Python 3.12 + Chrome + Xvfb + x11vnc + noVNC
│   ├── Dockerfile.frontend      # Node 构建 + Nginx 静态与 API 反代
│   ├── resource_agent.py        # 宿主机内存/磁盘自动扩容代理（systemd timer 驱动）
│   ├── systemd/                 # antigravity-resource-agent service/timer
│   └── nginx.conf
├── data/
│   ├── screenshots/             # 截图留证存储目录
│   └── profiles/                # 持久化数据目录
├── docker-compose.yml
├── deploy.sh                    # 自动拉取、环境初始化、Docker 部署与健康检查
└── .env.example
```

## 快速启动

### 方式一：一键自动部署（推荐生产部署）

```bash
git clone https://github.com/yukaijun2001/antigravity2rebirth.git
cd antigravity2rebirth
./deploy.sh
```

`deploy.sh` 会自动完成以下步骤：

1. 快进拉取当前分支最新代码；本地已跟踪文件有未提交改动时会安全停止。
2. Linux 服务器未安装 Docker 时自动安装 Docker Engine 与 Compose v2；macOS 需预先启动 Docker Desktop。
3. 首次运行时基于 `.env.example` 生成 `.env`（`600` 权限），自动写入随机 PostgreSQL 密码、`INTERNAL_API_TOKEN` 与 `AUTH_REQUIRED=true`；应用加密密钥自动生成并持久化到 `data/.fernet.key`。后续部署沿用已有数据库凭据、内部令牌与密钥，重建容器后仍可解密已保存账号。
4. 构建前后端镜像并启动 PostgreSQL、Redis、backend、frontend。
5. 等待后端与 Nginx 反向代理健康检查通过后再报告成功。
6. Linux systemd 环境自动安装并启用宿主机资源代理，定时按账号规模调整容器内存上限与数据盘容量。

默认对公网监听 `0.0.0.0:10006` 并提供 Web 控制台（请确保云服务器安全组/防火墙放行 TCP `10006`）。noVNC 通过前端 Nginx 的 `/novnc/<端口>/` 代理自动复用 `10006` 端口，无需额外开放 `6080-6085`。

```bash
# 修改对外端口 / 仅本机监听
./deploy.sh --web-port 10006
./deploy.sh --bind-host 127.0.0.1
```

- Web 控制台：`http://<服务器IP>:10006`
- 首次部署后的业务参数在 Web 控制台“调度配置”中设置，无需修改代码或 `.env`；noVNC 单端口代理会自动沿用浏览器当前访问的域名/IP（旧版遗留的 `127.0.0.1` 地址也会自动纠正）
- “调度配置 → 弹性资源扩容”可设置内存预算、账号增量、宿主机安全占比、磁盘水位与扩容步长；保存后立即触发宿主机代理巡检
- “调度配置 → 人机验证自动打码”可启用/关闭 nocaptcha.io，并设置 User-Token 与请求超时；账号配置了代理时会自动把该代理传给打码请求，未配置则使用打码服务默认出口
- 更新部署：再次执行 `./deploy.sh`
- 查看参数：`./deploy.sh --help`；仅校验配置：`./deploy.sh --dry-run --no-pull`
- 如确实需要绕过 Nginx 直连 noVNC，可将 `.env` 中 `NOVNC_BIND_HOST` 改为 `0.0.0.0` 并放行 `6080-6085`（x11vnc 无密码，不建议公网暴露）

如需手工使用 Compose，可先运行一次 `./deploy.sh` 自动生成 `.env`，再执行 `docker compose up -d --build`。

### 首次部署初始化管理员

首次部署不会预置任何默认账号或密码。第一次打开 Web 控制台时，登录侧栏会自动切换为“初始化管理员”：

1. 设置管理员账号（3–64 个字符，不能包含空白或控制字符）。
2. 设置管理员密码（8–512 个字符），并再次输入确认。
3. 提交后自动创建管理员、写入 HttpOnly 会话 Cookie 并进入控制台。

管理员密码使用随机盐 PBKDF2-SHA256（310,000 次迭代）保存为哈希，不落明文；初始化接口只允许创建一次。之后登录入口仅显示管理员账号与密码表单。`deploy.sh` 为生产环境启用 `AUTH_REQUIRED=true`，保护除 `/api/health` 与 `/api/auth/*` 外的全部 API；宿主机资源代理通过自动生成并持久化的 `INTERNAL_API_TOKEN`（`X-Internal-Token` 请求头）访问内部接口。

### 自动扩容说明

- **容器内存**：Compose 为 backend / PostgreSQL / Redis 提供基线内存上限；宿主机代理按账号数、浏览器并发与配置的策略计算目标值，通过 `docker update --memory` 在线提升，只增不减，并受宿主机内存安全占比约束。
- **Chrome 共享内存**：按 `max(2, browser_concurrency + 1)` GB 计算；需要增加时，仅在当前无排队/运行任务和人工接管时更新 `.env` 并受控重建 backend。
- **磁盘容量**：持续监控 `./data` 与 Docker 数据目录。达到高水位后支持 LVM（`lvextend --resizefs`）以及具备可用空间的分区（`growpart + resize2fs/xfs_growfs`）在线扩容；无法识别或底层云盘尚未扩展时会在页面给出明确提示，不会执行删除或缩容。
- **运行状态**：前端每 10 秒读取宿主机代理上报；支持“立即巡检”。macOS 本地开发环境不安装 systemd 代理，但会安全显示演练/未连接状态。

### 方式二：本地开发运行

```bash
# 启动后端
cd backend
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000

# 启动前端（另开终端）
cd frontend
npm run dev
```

前端访问 `http://127.0.0.1:5173`，Vite 自动代理 `/api` 到 `127.0.0.1:8000`。

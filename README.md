# Antigravity 验活与申诉复活管理平台

面向千级 Google Antigravity 账号的自动化验活、申诉提交、定时复查与人工 noVNC 接管管理平台。

## 架构概览

- **后端（FastAPI + SQLAlchemy + PostgreSQL/SQLite + Redis）**：
  - 账号凭据（密码、2FA TOTP Secret、Cookie、代理密码）统一 Fernet 加密落盘。
  - **HTTP 协议引擎（`curl_cffi`）**：直接调用 `https://antigravity.google.com/appeal` 与 `batchexecute` RPC（`x1XYxc` 查官方状态，`UA1Goc` 提交申诉），支撑千级账号高并发巡检。
  - **有头 Chrome 辅助引擎（Playwright + 真实桌面 Chrome + Xvfb）**：在 Cookie 缺失或过期时执行完整 Google 登录（邮箱 → 密码 → 自动计算 6 位 TOTP / `Try another way` 切 Authenticator），并将有效 Cookie 回流给 HTTP 引擎；默认申诉采用 `browser_hybrid` 模式以捕获真实 `Your appeal is under review...` 瞬时页面截图。
  - **noVNC 人工接管**：登录遇到 CAPTCHA / Google 风控时，暂停在当前 Chrome 实例、代理与 Cookie 上下文中，通过 Xvfb + x11vnc + websockify 暴露实时画面，在 React 弹窗中完成人机验证后一键恢复继续执行。
  - **双状态模型**：严格区分官方接口事实（`official_state`: `ACTIVE / APPEALABLE_SUSPENDED / FAMILY_MANAGER_RESTRICTED`）与本地申诉回执（`appeal_state`: `NOT_SUBMITTED / ACCEPTED_PENDING_REVIEW / RESOLVED_ACTIVE`），解决官网刷新后 `x1XYxc` 仍返回 `[2]` 导致的误重复申诉问题。
- **前端（React + TypeScript + Tailwind CSS + Vite）**：
  - 账号管理、批量导入（支持 `邮箱----密码`、`邮箱----密码----2FA Secret`、CSV、JSON）、本地 TOTP 校验器、粘性代理池与分组策略、截图留证、执行日志、noVNC 弹窗接管、全局调度配置。

## 目录结构

```text
antigravity2rebirth/
├── backend/
│   ├── app/
│   │   ├── api/                 # FastAPI 路由（accounts / groups / proxies / tasks / takeovers / screenshots / settings）
│   │   ├── services/            # 核心业务（HTTP RPC、有头 Chrome、noVNC 管理、导入、代理、分布式锁、调度编排）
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
│   └── nginx.conf
├── data/
│   ├── screenshots/             # 截图留证存储目录
│   └── profiles/                # 持久化数据目录
├── docker-compose.yml
└── .env.example
```

## 快速启动

### 方式一：Docker Compose（推荐生产部署）

```bash
cp .env.example .env
# 按需修改 .env 中的 POSTGRES_PASSWORD、BIND_HOST、NOVNC_PUBLIC_BASE_URL
docker compose up -d --build
```

- Web 控制台：`http://127.0.0.1:8080`
- FastAPI 文档：`http://127.0.0.1:8000/docs`
- noVNC 端口池：`6080-6085`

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

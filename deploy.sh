#!/usr/bin/env bash
set -Eeuo pipefail

# Git 拉取可能更新本文件，因此先复制到临时文件再执行。
if [[ "${_ANTIGRAVITY_DEPLOY_REEXEC:-0}" != "1" ]]; then
  _source="${BASH_SOURCE[0]}"
  if [[ "$_source" != /* ]]; then
    _source="$(pwd -P)/$_source"
  fi
  _repo_root="$(cd -- "$(dirname -- "$_source")" && pwd -P)"
  _tmp_script="$(mktemp "${TMPDIR:-/tmp}/antigravity-deploy.XXXXXX")"
  cp "$_source" "$_tmp_script"
  chmod 700 "$_tmp_script"
  export _ANTIGRAVITY_DEPLOY_REEXEC=1
  export _ANTIGRAVITY_DEPLOY_REPO="$_repo_root"
  export _ANTIGRAVITY_DEPLOY_TMP="$_tmp_script"
  exec bash "$_tmp_script" "$@"
fi

ROOT="${_ANTIGRAVITY_DEPLOY_REPO:?缺少部署仓库路径}"
TMP_SCRIPT="${_ANTIGRAVITY_DEPLOY_TMP:-}"
ENV_FILE="$ROOT/.env"
COMPOSE_FILE="$ROOT/docker-compose.yml"
LOCK_DIR="$ROOT/.deploy.lock"
LOCK_HELD=0

if [[ -t 1 ]]; then
  C_RESET=$'\033[0m'
  C_BLUE=$'\033[1;34m'
  C_GREEN=$'\033[1;32m'
  C_YELLOW=$'\033[1;33m'
  C_RED=$'\033[1;31m'
else
  C_RESET=""
  C_BLUE=""
  C_GREEN=""
  C_YELLOW=""
  C_RED=""
fi

log() {
  printf '%s[deploy]%s %s\n' "$C_BLUE" "$C_RESET" "$*"
}

warn() {
  printf '%s[deploy]%s %s\n' "$C_YELLOW" "$C_RESET" "$*" >&2
}

die() {
  printf '%s[deploy]%s %s\n' "$C_RED" "$C_RESET" "$*" >&2
  exit 1
}

cleanup() {
  local status=$?
  if [[ "$LOCK_HELD" == "1" ]]; then
    rm -rf "$LOCK_DIR"
  fi
  if [[ -n "$TMP_SCRIPT" ]]; then
    rm -f "$TMP_SCRIPT"
  fi
  if [[ "$status" -ne 0 ]]; then
    printf '%s[deploy]%s 部署未完成，退出码 %s。\n' "$C_RED" "$C_RESET" "$status" >&2
  fi
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

usage() {
  cat <<'EOF'
用法：./deploy.sh [选项]

默认流程：
  1. 快进拉取当前分支最新代码
  2. 首次运行时自动生成 .env 与随机数据库密码
  3. 构建并启动全部 Docker 服务
  4. 等待后端与前端健康检查通过

选项：
  --branch <名称>      部署指定 Git 分支（默认当前分支）
  --bind-host <地址>   设置并持久化 BIND_HOST（默认 0.0.0.0，对公网开放 Web 端口）
  --web-port <端口>    设置并持久化 Web 控制台对外端口（默认 10006）
  --no-pull            跳过 Git 拉取
  --no-install         缺少 Docker 时停止，不自动安装
  --pull-base          构建时拉取最新基础镜像
  --dry-run            仅检查配置和打印计划，不构建、不启动
  -h, --help           显示本帮助

常用环境变量：
  BIND_HOST                 同 --bind-host
  WEB_PORT                  同 --web-port
  DEPLOY_BRANCH             同 --branch
  DEPLOY_SKIP_PULL=1        同 --no-pull
  DEPLOY_DRY_RUN=1          同 --dry-run
  DEPLOY_HEALTH_TIMEOUT=180 健康检查超时秒数
  AUTO_INSTALL_DOCKER=0     同 --no-install
  DEPLOY_PULL_BASE_IMAGES=1 同 --pull-base
EOF
}

BRANCH_OPT="${DEPLOY_BRANCH:-}"
BIND_HOST_OVERRIDE="${BIND_HOST:-}"
WEB_PORT_OVERRIDE="${WEB_PORT:-}"
SKIP_PULL="${DEPLOY_SKIP_PULL:-0}"
DRY_RUN="${DEPLOY_DRY_RUN:-0}"
AUTO_INSTALL_DOCKER="${AUTO_INSTALL_DOCKER:-1}"
PULL_BASE_IMAGES="${DEPLOY_PULL_BASE_IMAGES:-0}"
HEALTH_TIMEOUT="${DEPLOY_HEALTH_TIMEOUT:-180}"
DOCKER_AS_ROOT=0

parse_args() {
  while [[ "$#" -gt 0 ]]; do
    case "$1" in
      --branch)
        [[ "$#" -ge 2 ]] || die "--branch 缺少参数"
        BRANCH_OPT="$2"
        shift 2
        ;;
      --bind-host)
        [[ "$#" -ge 2 ]] || die "--bind-host 缺少参数"
        [[ -n "$2" ]] || die "--bind-host 不能为空"
        BIND_HOST_OVERRIDE="$2"
        shift 2
        ;;
      --web-port)
        [[ "$#" -ge 2 ]] || die "--web-port 缺少参数"
        WEB_PORT_OVERRIDE="$2"
        shift 2
        ;;
      --no-pull)
        SKIP_PULL=1
        shift
        ;;
      --no-install)
        AUTO_INSTALL_DOCKER=0
        shift
        ;;
      --pull-base)
        PULL_BASE_IMAGES=1
        shift
        ;;
      --dry-run)
        DRY_RUN=1
        shift
        ;;
      -h|--help)
        usage
        exit 0
        ;;
      *)
        die "未知参数：$1（使用 --help 查看用法）"
        ;;
    esac
  done

  case "$SKIP_PULL$DRY_RUN$AUTO_INSTALL_DOCKER$PULL_BASE_IMAGES" in
    *[!01]*) die "布尔开关仅支持 0 或 1" ;;
  esac
  case "$HEALTH_TIMEOUT" in
    ''|*[!0-9]*) die "DEPLOY_HEALTH_TIMEOUT 必须是正整数" ;;
  esac
  if [[ "$HEALTH_TIMEOUT" -lt 10 ]]; then
    die "DEPLOY_HEALTH_TIMEOUT 不能小于 10 秒"
  fi

  if [[ -n "$BIND_HOST_OVERRIDE" ]]; then
    case "$BIND_HOST_OVERRIDE" in
      *[!A-Za-z0-9._:%-]*) die "BIND_HOST 格式不合法：$BIND_HOST_OVERRIDE" ;;
    esac
  fi
  if [[ -n "$WEB_PORT_OVERRIDE" ]]; then
    local wp
    case "$WEB_PORT_OVERRIDE" in
      ''|*[!0-9]*) die "WEB_PORT 必须是 1-65535 的整数" ;;
    esac
    wp=$((10#$WEB_PORT_OVERRIDE))
    if (( wp < 1 || wp > 65535 )); then
      die "WEB_PORT 必须在 1-65535 之间"
    fi
    if (( wp >= 6080 && wp <= 6085 )); then
      die "WEB_PORT 不能使用 6080-6085（noVNC 端口段）"
    fi
  fi
  if [[ -n "$BRANCH_OPT" ]] && command -v git >/dev/null 2>&1; then
    git check-ref-format --branch "$BRANCH_OPT" >/dev/null 2>&1 \
      || die "Git 分支名称不合法：$BRANCH_OPT"
  fi
}

acquire_lock() {
  if mkdir "$LOCK_DIR" 2>/dev/null; then
    printf '%s\n' "$$" > "$LOCK_DIR/pid"
    LOCK_HELD=1
    return
  fi

  local old_pid=""
  if [[ -f "$LOCK_DIR/pid" ]]; then
    old_pid="$(cat "$LOCK_DIR/pid" 2>/dev/null || true)"
  fi
  if [[ -n "$old_pid" ]] && kill -0 "$old_pid" 2>/dev/null; then
    die "已有部署进程正在运行（PID $old_pid）"
  fi

  warn "清理上次遗留的部署锁"
  rm -rf "$LOCK_DIR"
  mkdir "$LOCK_DIR" || die "无法获取部署锁：$LOCK_DIR"
  printf '%s\n' "$$" > "$LOCK_DIR/pid"
  LOCK_HELD=1
}

git_dirty() {
  [[ -n "$(git status --porcelain --untracked-files=no)" ]]
}

pull_latest() {
  if [[ "$SKIP_PULL" == "1" ]]; then
    log "已跳过 Git 拉取"
    return
  fi
  command -v git >/dev/null 2>&1 || die "未找到 git，请先安装 Git"
  [[ -d "$ROOT/.git" ]] || die "当前目录不是 Git 仓库：$ROOT"

  cd "$ROOT"
  if git_dirty; then
    die "检测到未提交的已跟踪文件修改，已停止以避免覆盖服务器本地改动"
  fi
  git remote get-url origin >/dev/null 2>&1 || die "未配置 Git 远程仓库 origin"

  local current_branch target_branch before_rev after_rev
  current_branch="$(git symbolic-ref --quiet --short HEAD || true)"
  target_branch="$BRANCH_OPT"
  if [[ -z "$target_branch" ]]; then
    if [[ -n "$current_branch" ]]; then
      target_branch="$current_branch"
    else
      target_branch="$(git symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null || true)"
      target_branch="${target_branch#origin/}"
      target_branch="${target_branch:-main}"
    fi
  fi

  log "拉取 origin/$target_branch"
  git fetch --prune origin
  git show-ref --verify --quiet "refs/remotes/origin/$target_branch" \
    || die "远程分支不存在：origin/$target_branch"

  if [[ "$current_branch" != "$target_branch" ]]; then
    if git show-ref --verify --quiet "refs/heads/$target_branch"; then
      git checkout "$target_branch"
    else
      git checkout -b "$target_branch" --track "origin/$target_branch"
    fi
  fi

  before_rev="$(git rev-parse --short HEAD)"
  if ! git merge --ff-only "origin/$target_branch"; then
    die "本地分支与 origin/$target_branch 已分叉，无法安全快进合并"
  fi
  after_rev="$(git rev-parse --short HEAD)"
  if [[ "$before_rev" == "$after_rev" ]]; then
    log "代码已是最新：$after_rev"
  else
    log "代码已更新：$before_rev -> $after_rev"
  fi

  # 本次运行的脚本是拉取前复制到临时目录的副本；若仓库中的 deploy.sh 也更新了，
  # 本次继续使用当前版本以保证流程一致，下次运行自动使用新版。
  if [[ -n "$TMP_SCRIPT" && -f "$ROOT/deploy.sh" ]] && ! cmp -s "$ROOT/deploy.sh" "$TMP_SCRIPT"; then
    warn "检测到 deploy.sh 在本次拉取中有更新，将在下次部署时生效"
  fi
}

install_resource_agent() {
  if [[ "$DRY_RUN" == "1" ]]; then
    log "Dry-run：跳过宿主机资源代理 systemd 安装"
    return 0
  fi
  if [[ "$(uname -s)" != "Linux" ]]; then
    log "当前系统不是 Linux，跳过宿主机资源代理安装（自动扩容仅支持 Linux systemd）"
    return 0
  fi
  if ! command -v systemctl >/dev/null 2>&1; then
    warn "未检测到 systemctl，跳过宿主机资源代理安装与自动扩容"
    return 0
  fi
  if [[ "$EUID" -ne 0 ]] && ! command -v sudo >/dev/null 2>&1; then
    warn "当前用户缺少 root/sudo 权限，跳过宿主机资源代理安装"
    return 0
  fi

  local unit_dir="$ROOT/deploy/systemd"
  local service_src="$unit_dir/antigravity-resource-agent.service"
  local timer_src="$unit_dir/antigravity-resource-agent.timer"
  local env_file="/etc/default/antigravity-resource-agent"
  if [[ ! -f "$service_src" || ! -f "$timer_src" ]]; then
    warn "缺少 deploy/systemd 单元文件，跳过宿主机资源代理安装"
    return 0
  fi

  if ! command -v python3 >/dev/null 2>&1; then
    if command -v apt-get >/dev/null 2>&1; then
      log "未检测到 python3，尝试通过 apt 安装"
      if as_root env DEBIAN_FRONTEND=noninteractive apt-get update -y >/dev/null 2>&1 \
        && as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y python3 >/dev/null 2>&1; then
        hash -r
      else
        warn "python3 自动安装失败"
      fi
    else
      warn "未检测到 python3 且无 apt-get，无法安装资源代理"
    fi
  fi
  if ! command -v python3 >/dev/null 2>&1; then
    warn "缺少 python3，跳过宿主机资源代理安装（Web 服务不受影响）"
    return 0
  fi

  local env_tmp escaped_root
  if ! env_tmp="$(mktemp "${TMPDIR:-/tmp}/antigravity-resource-env.XXXXXX")"; then
    warn "无法创建资源代理环境文件临时文件，Web 服务不受影响"
    return 0
  fi
  escaped_root="${ROOT//\\/\\\\}"
  escaped_root="${escaped_root//\"/\\\"}"
  printf 'RESOURCE_AGENT_ROOT="%s"\n' "$escaped_root" > "$env_tmp"

  if ! as_root install -d -m 0755 /etc/systemd/system /etc/default \
    || ! as_root install -m 0644 "$service_src" /etc/systemd/system/antigravity-resource-agent.service \
    || ! as_root install -m 0644 "$timer_src" /etc/systemd/system/antigravity-resource-agent.timer \
    || ! as_root install -m 0644 "$env_tmp" "$env_file"; then
    rm -f "$env_tmp"
    warn "写入宿主机资源代理 systemd 文件失败，Web 服务不受影响"
    return 0
  fi
  rm -f "$env_tmp"

  if ! as_root systemctl daemon-reload; then
    warn "systemctl daemon-reload 失败，宿主机资源代理未启用（Web 服务不受影响）"
    return 0
  fi
  if ! as_root systemctl enable --now antigravity-resource-agent.timer; then
    warn "启用宿主机资源代理 timer 失败，Web 服务不受影响"
  fi
  if ! as_root systemctl start antigravity-resource-agent.service; then
    warn "宿主机资源代理首次巡检启动失败，Web 服务不受影响"
    return 0
  fi
  log "宿主机资源代理已启用：timer 每 30 秒巡检，按策略自动扩容内存与磁盘"
  return 0
}

as_root() {
  if [[ "$EUID" -eq 0 ]]; then
    "$@"
  elif command -v sudo >/dev/null 2>&1; then
    sudo "$@"
  else
    die "需要 root 权限或 sudo 才能继续：$*"
  fi
}

download_file() {
  local url="$1"
  local output="$2"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$url" -o "$output"
  elif command -v wget >/dev/null 2>&1; then
    wget -qO "$output" "$url"
  else
    return 1
  fi
}

install_docker_apt() {
  local distro_id repo_distro codename arch
  distro_id="$(. /etc/os-release 2>/dev/null && printf '%s' "${ID:-}" || true)"
  case "$distro_id" in
    ubuntu) repo_distro="ubuntu" ;;
    debian) repo_distro="debian" ;;
    linuxmint) repo_distro="ubuntu" ;;
    *) return 1 ;;
  esac

  codename="$(. /etc/os-release 2>/dev/null && printf '%s' "${UBUNTU_CODENAME:-${VERSION_CODENAME:-}}" || true)"
  [[ -n "$codename" ]] || return 1
  arch="$(dpkg --print-architecture)"

  as_root apt-get update -y
  as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y \
    ca-certificates curl gnupg || return 1
  as_root install -m 0755 -d /etc/apt/keyrings || return 1
  curl -fsSL "https://download.docker.com/linux/$repo_distro/gpg" \
    | as_root tee /etc/apt/keyrings/docker.asc >/dev/null || return 1
  as_root chmod a+r /etc/apt/keyrings/docker.asc || return 1
  printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/%s %s stable\n' \
    "$arch" "$repo_distro" "$codename" \
    | as_root tee /etc/apt/sources.list.d/docker.list >/dev/null || return 1
  as_root apt-get update -y || return 1
  as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y \
    docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin || return 1
}

install_docker() {
  [[ "$(uname -s)" == "Linux" ]] \
    || die "未检测到 Docker。macOS 请先安装并启动 Docker Desktop，再重新运行"
  [[ "$AUTO_INSTALL_DOCKER" == "1" ]] \
    || die "未检测到 Docker，且已禁用自动安装"

  if ! command -v curl >/dev/null 2>&1 && ! command -v wget >/dev/null 2>&1; then
    if command -v apt-get >/dev/null 2>&1; then
      as_root apt-get update -y
      as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y ca-certificates curl
    else
      die "未找到 curl 或 wget，无法自动安装 Docker"
    fi
  fi

  log "未检测到 Docker，开始自动安装"
  local tmp_installer=""
  if command -v apt-get >/dev/null 2>&1 && install_docker_apt; then
    :
  else
    tmp_installer="$(mktemp "${TMPDIR:-/tmp}/docker-install.XXXXXX")"
    download_file "https://get.docker.com" "$tmp_installer" \
      || die "无法下载 Docker 安装脚本"
    as_root sh "$tmp_installer"
    rm -f "$tmp_installer"
  fi

  if command -v systemctl >/dev/null 2>&1; then
    as_root systemctl enable --now docker >/dev/null 2>&1 || true
  fi
  local login_user="${SUDO_USER:-${USER:-}}"
  if [[ -n "$login_user" && "$login_user" != "root" ]] && command -v usermod >/dev/null 2>&1; then
    as_root usermod -aG docker "$login_user" >/dev/null 2>&1 || true
  fi
  hash -r
  command -v docker >/dev/null 2>&1 || die "Docker 自动安装失败"
}

docker_ready() {
  if docker info >/dev/null 2>&1; then
    DOCKER_AS_ROOT=0
    return 0
  fi
  if command -v sudo >/dev/null 2>&1 && sudo docker info >/dev/null 2>&1; then
    DOCKER_AS_ROOT=1
    return 0
  fi
  return 1
}

docker_cmd() {
  if [[ "$DOCKER_AS_ROOT" == "1" ]]; then
    as_root docker "$@"
  else
    docker "$@"
  fi
}

compose() {
  docker_cmd compose --project-directory "$ROOT" -f "$COMPOSE_FILE" "$@"
}

start_docker_daemon() {
  if [[ "$(uname -s)" == "Darwin" && -d "/Applications/Docker.app" ]]; then
    open -a Docker
  elif command -v systemctl >/dev/null 2>&1; then
    as_root systemctl enable --now docker >/dev/null 2>&1 || true
  elif command -v service >/dev/null 2>&1; then
    as_root service docker start >/dev/null 2>&1 || true
  fi
}

ensure_docker() {
  if ! command -v docker >/dev/null 2>&1; then
    install_docker
  fi

  if ! docker_ready; then
    log "Docker 守护进程未就绪，尝试启动"
    start_docker_daemon
    local attempt
    for attempt in {1..60}; do
      if docker_ready; then
        break
      fi
      sleep 2
    done
  fi
  docker_ready || die "无法连接 Docker 守护进程"

  if ! docker_cmd compose version >/dev/null 2>&1; then
    if [[ "$(uname -s)" == "Linux" && "$AUTO_INSTALL_DOCKER" == "1" ]]; then
      log "检测到 Docker Compose v2 缺失，尝试自动安装"
      install_docker
      docker_ready || die "无法连接 Docker 守护进程"
    fi
    docker_cmd compose version >/dev/null 2>&1 \
      || die "缺少 Docker Compose v2（docker compose）"
  fi
  log "Docker 环境已就绪"
}

env_get() {
  local key="$1"
  local value
  value="$(
    AG_KEY="$key" awk '
      BEGIN { key = ENVIRON["AG_KEY"] }
      index($0, key "=") == 1 {
        print substr($0, length(key) + 2)
        exit
      }
    ' "$ENV_FILE" 2>/dev/null || true
  )"
  value="${value%$'\r'}"
  case "$value" in
    \"*\") value="${value#\"}"; value="${value%\"}" ;;
    \'*\') value="${value#\'}"; value="${value%\'}" ;;
  esac
  printf '%s' "$value"
}

env_set() {
  local key="$1"
  local value="$2"
  local tmp_file encoded
  tmp_file="$(mktemp "${TMPDIR:-/tmp}/antigravity-env.XXXXXX")"

  encoded="$value"
  case "$encoded" in
    *[!A-Za-z0-9_./:@%+,=~-]*)
      encoded="'$(printf '%s' "$value" | sed "s/'/'\\\\''/g")'"
      ;;
  esac

  if ! AG_KEY="$key" AG_VALUE="$encoded" awk '
    BEGIN {
      key = ENVIRON["AG_KEY"]
      value = ENVIRON["AG_VALUE"]
      done = 0
    }
    index($0, key "=") == 1 {
      print key "=" value
      done = 1
      next
    }
    { print }
    END {
      if (!done) print key "=" value
    }
  ' "$ENV_FILE" > "$tmp_file"; then
    rm -f "$tmp_file"
    return 1
  fi

  cat "$tmp_file" > "$ENV_FILE"
  rm -f "$tmp_file"
}

generate_secret() {
  local label="${1:-随机数据库密码}"
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 24
  elif [[ -r /dev/urandom ]] && command -v od >/dev/null 2>&1; then
    od -An -N24 -tx1 /dev/urandom | tr -d ' \n'
  else
    die "无法生成${label}"
  fi
}

existing_postgres_container() {
  compose ps -a -q postgres 2>/dev/null | sed -n '1p' || true
}

postgres_volume_exists() {
  local project_name volume_name
  project_name="$(compose config 2>/dev/null | awk '/^name:[[:space:]]/{print $2; exit}' || true)"
  [[ -n "$project_name" ]] || return 1
  volume_name="$(
    docker_cmd volume ls \
      --filter "label=com.docker.compose.project=$project_name" \
      --filter "label=com.docker.compose.volume=pg_data" \
      --format '{{.Name}}' 2>/dev/null | sed -n '1p' || true
  )"
  [[ -n "$volume_name" ]]
}

container_env_value() {
  local container_id="$1"
  local key="$2"
  docker_cmd inspect \
    --format '{{range .Config.Env}}{{println .}}{{end}}' \
    "$container_id" 2>/dev/null \
    | sed -n "s/^${key}=//p" \
    | sed -n '1p' || true
}

configure_environment() {
  [[ -f "$ROOT/.env.example" ]] || die "缺少 .env.example"
  [[ -f "$COMPOSE_FILE" ]] || die "缺少 docker-compose.yml"

  if [[ "$DRY_RUN" == "1" ]]; then
    if [[ -f "$ENV_FILE" ]]; then
      log "Dry-run：检测到 .env，跳过环境文件写入"
    else
      log "Dry-run：首次部署时将自动生成 .env、随机数据库密码、内部 API 令牌与加密密钥"
    fi
    return 0
  fi

  local created_env=0
  if [[ ! -f "$ENV_FILE" ]]; then
    cp "$ROOT/.env.example" "$ENV_FILE"
    chmod 600 "$ENV_FILE"
    created_env=1
    log "首次部署：已从 .env.example 自动生成 .env"
  fi

  local pg_user pg_db pg_password
  pg_user="$(env_get POSTGRES_USER)"
  pg_db="$(env_get POSTGRES_DB)"
  pg_password="$(env_get POSTGRES_PASSWORD)"
  pg_user="${pg_user:-antigravity}"
  pg_db="${pg_db:-antigravity}"

  local needs_password=0
  if [[ -z "$pg_password" || "$pg_password" == "change_me_strong_password" ]]; then
    needs_password=1
  fi

  local container_id="" existing_user="" existing_db="" existing_password=""
  container_id="$(existing_postgres_container)"
  if [[ -n "$container_id" ]]; then
    existing_user="$(container_env_value "$container_id" POSTGRES_USER)"
    existing_db="$(container_env_value "$container_id" POSTGRES_DB)"
    existing_password="$(container_env_value "$container_id" POSTGRES_PASSWORD)"
    if [[ -n "$existing_password" ]]; then
      # 数据卷的口令是容器首次初始化时写入的；以运行中的 PostgreSQL 容器为准，
      # 避免手工改过 .env 后重建导致认证失败。
      if [[ "$pg_user" != "${existing_user:-$pg_user}" || "$pg_db" != "${existing_db:-$pg_db}" || "$pg_password" != "$existing_password" ]]; then
        log "检测到已有 PostgreSQL 容器，已沿用其数据库用户/库名/密码"
      fi
      [[ -n "$existing_user" ]] && env_set POSTGRES_USER "$existing_user"
      [[ -n "$existing_db" ]] && env_set POSTGRES_DB "$existing_db"
      env_set POSTGRES_PASSWORD "$existing_password"
    elif [[ "$needs_password" == "1" ]]; then
      die "已有 PostgreSQL 容器但无法读取其密码，拒绝重建环境"
    fi
  elif [[ "$needs_password" == "1" ]]; then
    if [[ "$created_env" == "1" ]] && postgres_volume_exists; then
      die "检测到已有 pg_data 数据卷但缺少 .env，请恢复原 POSTGRES_PASSWORD 后再部署"
    fi
    if [[ "$created_env" == "0" ]] && postgres_volume_exists; then
      die "检测到已有 pg_data 数据卷但未配置数据库密码，请先恢复原 .env"
    fi
    env_set POSTGRES_USER "$pg_user"
    env_set POSTGRES_DB "$pg_db"
    env_set POSTGRES_PASSWORD "$(generate_secret)"
    log "已自动生成随机 PostgreSQL 密码"
  fi

  if [[ -n "$BIND_HOST_OVERRIDE" ]]; then
    env_set BIND_HOST "$BIND_HOST_OVERRIDE"
    log "已设置 BIND_HOST=$BIND_HOST_OVERRIDE"
  fi

  if [[ -n "$WEB_PORT_OVERRIDE" ]]; then
    env_set WEB_PORT "$WEB_PORT_OVERRIDE"
    log "已设置 WEB_PORT=$WEB_PORT_OVERRIDE"
  fi

  # 内部 API 令牌：仅在缺失或为空时生成，重复部署/更新绝不覆盖已有值，
  # 确保宿主机资源代理与后端容器始终使用同一个令牌。
  if [[ -z "$(env_get INTERNAL_API_TOKEN)" ]]; then
    env_set INTERNAL_API_TOKEN "$(generate_secret "随机内部 API 令牌")"
    log "已自动生成随机 INTERNAL_API_TOKEN 并写入 .env"
  fi

  if [[ -z "$(env_get AUTH_REQUIRED)" ]]; then
    env_set AUTH_REQUIRED "true"
    log "已设置 AUTH_REQUIRED=true"
  fi

  chmod 600 "$ENV_FILE"
  mkdir -p "$ROOT/data/screenshots" "$ROOT/data/profiles"

  # SECRET_KEY 留空时，后端会生成并持久化 data/.fernet.key，无需人工配置。
  if [[ -z "$(env_get SECRET_KEY)" ]]; then
    log "应用加密密钥将在首次写入账号凭据时自动生成并持久化到 data/.fernet.key"
  fi
}

run_deploy() {
  cd "$ROOT"
  compose config --quiet
  log "Docker Compose 配置校验通过"

  if [[ "$DRY_RUN" == "1" ]]; then
    log "Dry-run：将构建 backend/frontend 并启动 postgres、redis、backend、frontend"
    print_access_urls
    return
  fi

  if [[ "$PULL_BASE_IMAGES" == "1" ]]; then
    compose build --pull backend frontend
  else
    compose build backend frontend
  fi
  compose up -d --remove-orphans --no-build
  wait_until_healthy
  print_access_urls
}

probe_host() {
  local host="${BIND_HOST_OVERRIDE:-}"
  if [[ -z "$host" ]]; then
    host="$(env_get BIND_HOST)"
  fi
  host="${host:-127.0.0.1}"
  case "$host" in
    0.0.0.0|::|"[::]") host="127.0.0.1" ;;
  esac
  if [[ "$host" == *:* ]]; then
    printf '[%s]' "$host"
  else
    printf '%s' "$host"
  fi
}

effective_web_port() {
  local port="${WEB_PORT_OVERRIDE:-}"
  if [[ -z "$port" ]]; then
    port="$(env_get WEB_PORT)"
  fi
  printf '%s' "${port:-10006}"
}

wait_until_healthy() {
  local started=$SECONDS
  local web_port
  web_port="$(effective_web_port)"
  log "等待服务通过健康检查（最长 ${HEALTH_TIMEOUT} 秒）"

  until compose exec -T backend \
    curl -fsS --max-time 5 http://127.0.0.1:8000/api/health >/dev/null 2>&1; do
    if (( SECONDS - started >= HEALTH_TIMEOUT )); then
      compose ps || true
      compose logs --tail=80 backend frontend || true
      die "后端健康检查超时"
    fi
    sleep 2
  done

  if command -v curl >/dev/null 2>&1; then
    local url="http://$(probe_host):${web_port}/api/health"
    until curl -fsS --max-time 5 "$url" >/dev/null 2>&1; do
      if (( SECONDS - started >= HEALTH_TIMEOUT )); then
        compose ps || true
        compose logs --tail=80 frontend backend || true
        die "前端反向代理健康检查超时：$url"
      fi
      sleep 2
    done
  else
    warn "宿主机未安装 curl，跳过外部端口复检"
  fi

  log "健康检查通过"
}

print_access_urls() {
  local bind_host host web_port web_url
  bind_host="${BIND_HOST_OVERRIDE:-}"
  if [[ -z "$bind_host" ]]; then
    bind_host="$(env_get BIND_HOST)"
  fi
  bind_host="${bind_host:-0.0.0.0}"
  host="$(probe_host)"
  web_port="$(effective_web_port)"
  web_url="http://${host}:${web_port}"

  if [[ "$DRY_RUN" == "1" ]]; then
    printf '\n%sDry-run 完成（未构建、未启动）%s\n' "$C_GREEN" "$C_RESET"
  else
    printf '\n%s部署完成%s\n' "$C_GREEN" "$C_RESET"
  fi
  printf '  Web 控制台： %s\n' "$web_url"
  printf '  数据目录：   %s/data\n' "$ROOT"
  if [[ "$bind_host" == "127.0.0.1" || "$bind_host" == "::1" ]]; then
    printf '  远程访问：   SSH 隧道：ssh -L %s:127.0.0.1:%s <user>@<server>\n' "$web_port" "$web_port"
    printf '               如需直接对外：./deploy.sh --bind-host 0.0.0.0 --web-port %s\n' "$web_port"
  else
    printf '  对外访问：   http://<服务器IP或域名>:%s（云安全组/防火墙需放行 TCP %s）\n' "$web_port" "$web_port"
    printf '  noVNC 接管： 自动复用该端口（/novnc/<端口>/），无需额外开放 6080-6085\n'
  fi
  printf '  首次业务配置：登录 Web 控制台后，在“调度配置”中设置复查周期、并发、代理与 noVNC 地址。\n'
}

main() {
  parse_args "$@"

  if [[ "$EUID" -eq 0 && -n "${SUDO_USER:-}" ]]; then
    die "请直接运行 ./deploy.sh，不要用 sudo 运行整个脚本；脚本会在需要时自行调用 sudo"
  fi
  [[ -d "$ROOT" ]] || die "仓库目录不存在：$ROOT"
  cd "$ROOT"

  acquire_lock
  pull_latest
  ensure_docker
  configure_environment
  run_deploy
  if ! install_resource_agent; then
    warn "宿主机资源代理初始化异常，Web 服务不受影响"
  fi
}

main "$@"

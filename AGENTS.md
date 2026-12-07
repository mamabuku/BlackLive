# BlackLive 开发与运维指南（AGENTS.md）

## 1. 目录结构

- `backend/`：Python FastAPI (`:8080`) + SQLite 核心后端，提供 REST API、`/media/*` Range 206 静态服务、跨平台 ASR/LLM/VisionGate 编排与 `remotion/render_one.py` 调度。
- `frontend/`：React + Vite (`:5180`) 深色黑金 9:16 竖屏画廊工作台。
- `remotion/`：Remotion 视频渲染工程与 `render_one.py` CLI。
- `media/`：本地媒体根目录（`sessions/`、`clips/`、`anchors/`、`exports/`）。
- `docs/`：`API_SPEC.md`、`ARCHITECTURE_V2.md`。
- `scripts/`：`start.sh`、`stop.sh` 一键启停脚本、`blacklive_cli.py` 轻量 CLI。
- `skills/blacklive/SKILL.md`：AI Agent 可直装技能说明。

## 2. 端口与启停

| 服务 | 端口 | 说明 |
| :--- | :--- | :--- |
| `blacklive-unified` | `5180` / `8080` | 单进程 FastAPI 同时监听双端口：托管 `frontend/dist` SPA、REST API 与 `/media/*` Range 206 流服务（设置 `BLACKLIVE_DISABLE_PORT_5180=1` 可让出 `:5180` 供 `npm run dev` 热重载） |

```bash
./scripts/start.sh   # 一键启动 :8080 与 :5180
./scripts/stop.sh    # 一键停止
```

## 3. 安全与算力边界

1. **契约先行**：跨端接口变更必须先更新 `docs/API_SPEC.md`。
2. **严禁密钥泄漏**：API Key 统一放在 `.env`（已被 `.gitignore` 忽略），严禁提交任何真实密钥或个人配置。
3. **跨平台兼容**：视频编码在 macOS 优先 `h264_videotoolbox`，失败或非 macOS 自动回退 `libx264`；ASR 支持 `openai` / `faster_whisper` / `mlx_whisper`。

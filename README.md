# BlackLive

本地运行的电商直播切片与短视频投流工作台，覆盖直播流录制、语音转写、高光选段、千川违禁词校验、9:16 竖屏渲染以及剪映 Pro 草稿导出。

源码仓库：https://github.com/mamabuku/BlackLive

---

## 功能概览

- **直播录制与本地导入**：支持抖音直播间分段抓流（含 25s 前后重叠拼接，避免高光片段在分段边界截断），也支持直接导入本地录屏视频与 `.srt/.vtt/.json` 字幕。
- **跨平台语音转写（ASR）**：支持 `openai`（云端 Whisper API，超 23MB 自动分段合并）、`faster_whisper`（Windows/Linux 本地）与 `mlx_whisper`（Apple Silicon 本地），或直接导入剪映/听悟导出的字幕文件。
- **OpenAI 兼容模型接入（BYOK）**：支持 DeepSeek、OpenAI、SiliconFlow、OpenRouter 等兼容 `/v1/chat/completions` 的接口；未配置外部 API Key 时仍可运行离线规则引擎、手动精切、或通过外部 AI Agent（如 WorkBuddy）直接下发切片方案进行渲染。
- **千川 4 维评估与违禁词校验**：围绕前 3 秒钩子、卖点实证、真人讲解感与转化引导进行打分，内置 25 项常见广告极限词检测与合规替换，并支持生成差异化赛马 Hook 与水平镜像去重版本。
- **9:16 渲染与导出**：基于 Remotion + FFmpeg（macOS 优先 `h264_videotoolbox` 并在失败时回退 `libx264`，Windows/Linux 使用 `libx264`）输出 1080×1920 成片；支持打包千川批量上传素材（MP4 + UTF-8-BOM CSV）及导出本地剪映 Pro 草稿（未检测到本地剪映草稿目录时回退为草稿 ZIP 与 `.srt` 字幕下载）。

---

## 系统架构

```mermaid
flowchart LR
    U["Web UI / CLI / Agent"] --> FE["Frontend (React/Vite :5180)"]
    U --> CLI["scripts/blacklive_cli.py"]
    FE -->|"REST API & 上传"| BE["Backend (FastAPI :8080)"]
    CLI -->|"REST API"| BE
    FE -->|"<video> Range 206"| MEDIA["/media/* 静态流"]
    BE -->|"SQLite WAL"| DB[("liveclip.db")]
    BE -->|"openai / faster_whisper / mlx_whisper"| ASR["跨平台 ASR 适配器"]
    BE -->|"OpenAI 兼容接口"| LLM["高光选段 / 文案顾问"]
    BE -->|"Remotion + FFmpeg"| REM["remotion/render_one.py"]
    BE -->|"OpenCV 2fps + 违禁词规则"| VG["视觉与合规校验"]
    REM --> MEDIA
```

---

## 快速开始

### 环境要求

- Python 3.10+
- Node.js 18+ 与 npm
- `ffmpeg` / `ffprobe`（macOS: `brew install ffmpeg`；Ubuntu: `sudo apt install ffmpeg`；Windows: `winget install Gyan.FFmpeg`）

### 安装与启动

```bash
git clone https://github.com/mamabuku/BlackLive.git BlackLive
cd BlackLive

# 1. 检查系统环境
python3 scripts/setup.py --check

# 2. 创建虚拟环境、安装依赖并构建前端（国内网络可加 --china-mirror）
python3 scripts/setup.py --install --china-mirror

# 3. [可选] 配置外部 LLM Key（不配置也可使用本地工作台与 Agent 直驱模式）
python3 scripts/setup.py --provider deepseek --api-key YOUR_API_KEY
```

启动服务：

- **macOS / Linux**：`./scripts/start.sh`（停止使用 `./scripts/stop.sh`）
- **Windows**：双击 `scripts/start.bat` 或运行 `backend\.venv\Scripts\python.exe backend\main.py`

启动后访问工作台 `http://127.0.0.1:5180`（API 地址 `http://127.0.0.1:8080`，默认仅监听本地回环接口）。

---

## 跨平台与配置说明

| 平台 | 视频编码 | 推荐 ASR 方案 |
| :--- | :--- | :--- |
| **macOS (Apple Silicon)** | `h264_videotoolbox`（失败回退 `libx264`） | 已有字幕 `.srt` / `mlx_whisper` / 云端 Whisper |
| **Linux** | `libx264` | 已有字幕 `.srt` / `faster_whisper` / 云端 Whisper |
| **Windows** | `libx264` | 已有字幕 `.srt` / `faster_whisper` / 云端 Whisper |

完整环境变量说明见 [.env.example](.env.example)。

---

## Agent 与 CLI 集成

- **CLI**：通过 `scripts/blacklive_cli.py` 执行环境检查、视频导入（`ingest`）、下发切片方案渲染（`render-plan`）、Hook 裂变（`fission`）、导出剪映草稿（`jianying`）与打包千川素材（`pack`）。
- **Agent 技能与接入文档**：
  - [SKILL.md](skills/blacklive/SKILL.md)：适用于 WorkBuddy / Claude Code / Codex / Antigravity
  - [DOUBAO_COZE_PROMPT.md](skills/blacklive/DOUBAO_COZE_PROMPT.md)：纯对话平台（豆包 / 扣子）提示词模板
  - [CONNECTOR_GUIDE.md](skills/blacklive/CONNECTOR_GUIDE.md)：OpenAPI（`/openapi.json`）接入说明
  - `workbuddy-expert/blacklive-director/`：WorkBuddy 专家包源码

---

## License

[MIT](LICENSE)

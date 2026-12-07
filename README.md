# BlackLive — 开源免费直播切片与千川投流工作台

> **免费开源（MIT）· 0 Key 可跑（WorkBuddy 直驱 / 导 SRT）+ 可选 BYOK · 跨平台（macOS / Windows / Linux）· 一键导入剪映**
>
> 市面上不少付费工具/专家只给你输出「选题文案和口播建议」，而 **BlackLive** 直接交付完整闭环：**抖音直播自动跟播抓流 / 本地导入 → 语音转写或 `.srt` 字幕直通 → AI（WorkBuddy 免费额度或可选 BYOK）高光选段与 4 维投流诊断 → 违禁词预检与一键合规替换 → Remotion 9:16 电影级花字成片 → 一键打包千川直投包（ZIP + CSV）与一键导入本地剪映草稿箱**。

---

## 核心特性

- **0 Key 即可跑通 + 全开放可选 BYOK**：
  - **免配外部 Key**：可直接由 **WorkBuddy** 等 AI Agent 吃用户已有对话额度完成选高光、写 Hook、裂变变体，通过直驱接口（`/api/sessions/ingest` + `/api/sessions/{id}/render-plan`）推给本地工作台渲染出 MP4；也可直接导入剪映/通义听悟/飞书妙记导出的 `.srt`/`.vtt` 字幕零本地算力切分。
  - **可选自备 Key（BYOK）**：如需本机无人值守全自动跟播与工作台内置 AI 改写，可在 `.env` 选填 DeepSeek、OpenAI、硅基流动（SiliconFlow）、OpenRouter 或任意兼容 `/v1/chat/completions` 的接口，绝不设付费墙。
- **一键导入本地剪映草稿箱**：点击「一键导入剪映」优先从母片截取无硬烧花字的 1080×1920 干净底片 + 可编辑字幕轨 + 纯净 `.srt`，自动探测 macOS / Windows 剪映 Pro 草稿目录直接写入（绝不覆盖已有草稿）；若未安装剪映则自动打包下载草稿 ZIP + `.srt` 字幕。
- **直播跟播 + 本地导入双通道**：填入抖音直播间链接/房间号即可无人值守分段抓流（支持 25s 前后重叠拼接防高光截断），也可直接拖入本地录屏文件。
- **3 合 1 跨平台语音转写（ASR）**：支持 `mlx_whisper`（Apple Silicon 本地，自动走 `hf-mirror.com` 镜像）、`faster_whisper`（Windows / Linux / Intel Mac 本地，自动走 `hf-mirror.com` 镜像）、`openai`（独立 `ASR_API_KEY` / 原生 OpenAI Whisper API，自动分段突破 25MB 限制，绝不把 DeepSeek 等纯聊天 Key 误送去调 Whisper）。
- **跨平台 H.264 编码与 Windows 一键启动**：macOS 自动优先 `h264_videotoolbox` 硬编（失败自动回退 `libx264`），Windows / Linux 自动使用 `libx264`；Windows 直接双击或运行 `scripts/start.bat` 即可启动，默认监听本机 `127.0.0.1` 保障局域网安全。
- **千川投流 4 维诊断与合规门禁**：前 3 秒钩子、卖点实证、真人感、转化引导 4 维打分 + 25 项极限词与自定义违禁词实时预检替换 + 一键裂变 3 条差异化赛马 Hook（支持水平镜像去重）。
- **多 Agent 零门槛上架**：内置 `skills/blacklive/SKILL.md`（WorkBuddy / Claude Code / Codex / Antigravity 直装）与 `skills/blacklive/DOUBAO_COZE_PROMPT.md`（豆包 / 扣子零代码免费专家模板）。

---

## 系统架构

```mermaid
flowchart LR
    U["运营 / WorkBuddy / AI Agent"] --> FE["Frontend (React/Vite :5180)"]
    U --> CLI["scripts/blacklive_cli.py"]
    FE -->|"REST API & 上传"| BE["Backend (FastAPI 127.0.0.1:8080)"]
    CLI -->|"0-Key 直驱 ingest / render-plan"| BE
    FE -->|"<video> Range 206"| MEDIA["/media/* 静态流"]
    BE -->|"SQLite WAL"| DB[("liveclip.db")]
    BE -->|"SRT直通 / mlx_whisper / faster_whisper / openai"| ASR["跨平台 ASR 适配器"]
    BE -->|"WorkBuddy 0-Key 或可选 BYOK"| LLM["选段 / 文案顾问"]
    BE -->|"Bundle Cache + FFmpeg"| REM["remotion/render_one.py"]
    BE -->|"OpenCV 2fps + 动态违禁词库"| VG["Vision Gate 质检"]
    BE -->|"一键写入本地草稿箱 / ZIP+SRT"| JY["剪映 Pro & 千川直投包"]
    REM --> MEDIA
```

---

## 5 分钟快速启动

### 前置依赖
- Python 3.10+
- Node.js 18+ & npm
- `ffmpeg` / `ffprobe`（macOS: `brew install ffmpeg`；Ubuntu: `sudo apt install ffmpeg`；Windows: `winget install Gyan.FFmpeg` 后重开终端）

### 方式一：一键安装脚本（推荐，自动走国内镜像）

```bash
git clone https://github.com/mamabuku/BlackLive.git BlackLive
cd BlackLive

# 1. 环境体检
python3 scripts/setup.py --check

# 2. 一键创建虚拟环境、安装前后端/Remotion 依赖并构建前端（国内镜像）
python3 scripts/setup.py --install --china-mirror

# 3.（可选）安装本地离线语音转写（Apple Silicon 自动装 mlx-whisper，Win/Linux/Intel Mac 装 faster-whisper）
python3 scripts/setup.py --install-asr --china-mirror

# 4.（可选）如需无人值守自动跟播或内置 AI 改写，再写入 .env（不配 Key 也可直接用 WorkBuddy 直驱或人工精切）
python3 scripts/setup.py --provider deepseek --api-key YOUR_API_KEY

# 5. 启动服务
./scripts/start.sh          # macOS / Linux
scripts\start.bat           # Windows 一键启动器
```

打开工作台：**http://localhost:5180**（本机后端 API 地址：`http://127.0.0.1:8080`）。

### 方式二：手动配置

```bash
cp .env.example .env
# （可选）编辑 .env 填入 OPENAI_BASE_URL / OPENAI_API_KEY / OPENAI_MODEL

python3 -m venv backend/.venv
backend/.venv/bin/pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r backend/requirements.txt

cd frontend && npm install --registry=https://registry.npmmirror.com && npm run build && cd ..
cd remotion && npm install --registry=https://registry.npmmirror.com && cd ..

./scripts/start.sh          # macOS / Linux（Windows 运行 scripts\start.bat）
```

---

## 跨平台支持矩阵

| 平台 | 视频编码（自动选择） | 推荐 ASR 方案（0 Key 优先） | 一键导入剪映路径 | 启动命令 |
| :--- | :--- | :--- | :--- | :--- |
| **macOS (Apple Silicon)** | `h264_videotoolbox`（失败回退 `libx264`） | 导入 `.srt` 或本地 `mlx_whisper`（`--install-asr`） | `~/Movies/JianyingPro/.../com.lveditor.draft` | `./scripts/start.sh` |
| **macOS (Intel)** | `libx264` | 导入 `.srt` 或本地 `faster_whisper` | `~/Movies/JianyingPro/.../com.lveditor.draft` | `./scripts/start.sh` |
| **Windows** | `libx264` | 导入 `.srt` 或本地 `faster_whisper`（`--install-asr`） | `%LOCALAPPDATA%/JianyingPro/.../com.lveditor.draft` | `scripts\start.bat` |
| **Linux** | `libx264` | 导入 `.srt` 或本地 `faster_whisper` / 云端 `openai` | 未安装自动下载草稿 ZIP + `.srt` | `./scripts/start.sh` |

> 提示：也支持通过环境变量 `JIANYING_DRAFT_DIR` 手动指定自定义剪映草稿根目录。

---

## 让任意 AI Agent 帮你用 / 上架

| 平台 / Agent | 使用方式 | 说明文件 |
| :--- | :--- | :--- |
| **WorkBuddy / Claude Code / Codex / Antigravity** | 安装 `skills/blacklive/` 技能（0 额外 Key 直驱本地工作台渲染） | [SKILL.md](skills/blacklive/SKILL.md) |
| **豆包智能体 / 扣子 (Coze) / 无终端对话 Agent** | 零代码复制系统提示词上架免费专家 | [DOUBAO_COZE_PROMPT.md](skills/blacklive/DOUBAO_COZE_PROMPT.md) |
| **OpenAPI 连接器 / 插件调用** | 导入 `http://127.0.0.1:8080/openapi.json` | [CONNECTOR_GUIDE.md](skills/blacklive/CONNECTOR_GUIDE.md) |

---

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。

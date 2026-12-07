---
name: blacklive
description: 免费开源的直播带货切片与千川投流工作台技能（兼容 WorkBuddy / Claude Code / Codex / Antigravity）。当用户要求安装配置 BlackLive、录制抖音直播间、导入本地录屏自动切片、裂变赛马 Hook、或导出千川直投素材包时激活本技能。
---

# BlackLive AI Agent 使用指南

BlackLive 是一个跨平台（macOS / Windows / Linux）、自备 API Key（BYOK）的开源直播切片与千川投流工具，支持「抖音自动跟播 / 本地视频上传 → 语音转写 → AI 选高光 → 违禁词清洗 → Remotion 9:16 花字成片 → 一键导出千川直投包」。

## 1. 环境体检与一键安装

先运行无副作用体检：

```bash
python3 scripts/setup.py --check --json
```

- 若 `ffmpeg_ok` 或 `node_ok` 为 `false`，先提示用户安装系统依赖（macOS: `brew install ffmpeg node`；Ubuntu: `sudo apt install ffmpeg nodejs npm`；Windows: `winget install Gyan.FFmpeg OpenJS.NodeJS.LTS`）。
- 若 `venv_ok` 或 `frontend_dist_ok` 为 `false`，运行一键安装（默认走国内镜像）：

```bash
python3 scripts/setup.py --install --china-mirror
```

## 2. 配置 API Key（BYOK，严禁打印密钥）

若 `llm_key_configured` 为 `false`，询问用户使用哪家 Key（推荐 **DeepSeek** 或 **硅基流动 SiliconFlow**，也支持 OpenAI / OpenRouter），引导用户提供 Key 后写入 `.env`（**绝不在回复中回显或记录 Key**）：

```bash
python3 scripts/setup.py --provider deepseek --api-key "<USER_KEY>" --asr auto
```

> 提示：DeepSeek 不提供 Whisper 语音接口，若本机未装 `mlx-whisper` / `faster-whisper`，可在 `.env` 中补充 `ASR_API_KEY`（如 OpenAI 或硅基流动 Key）走云端转写。

## 3. 启动服务与健康检查

- **macOS / Linux**：
  ```bash
  ./scripts/start.sh
  ```
- **Windows**：
  ```powershell
  backend\.venv\Scripts\python.exe backend\main.py
  ```

验证服务在线：

```bash
python3 scripts/blacklive_cli.py health
```

工作台地址：`http://localhost:5180`（API：`http://127.0.0.1:8080`）。

## 4. 常用操作指令（全部通过 `scripts/blacklive_cli.py`）

### 导入本地直播录屏并等待出片
```bash
python3 scripts/blacklive_cli.py upload /path/to/live_recording.mp4 --title "今日带货场次" --wait
```

### 添加抖音直播间并开启自动跟播抓流
```bash
python3 scripts/blacklive_cli.py room add "https://live.douyin.com/房间号" --start
python3 scripts/blacklive_cli.py room list
```

### 查看已生成的切片、评分与违禁词状态
```bash
python3 scripts/blacklive_cli.py clips
```

### 为高分切片裂变 3 条防判重赛马 Hook
```bash
python3 scripts/blacklive_cli.py fission <clip_id> --count 3
```

### 一键打包千川直投包（ZIP + 5 组标题 CSV）
```bash
python3 scripts/blacklive_cli.py pack --batch-name "今日千川直投"
```
打包完成后提示用户前往工作台 `http://localhost:5180` 或直接下载返回 JSON 中的 `zip_url`（`http://127.0.0.1:8080/media/exports/...`）。

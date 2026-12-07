# BlackLive 架构设计（ARCHITECTURE_V2）

## 1. 第一性原理重塑

从 1.0 的「Go + PG + 第三方云剪辑协议兼容层」收敛为**单机极简高内聚架构（0 Key 可跑 + 可选 BYOK）**：
- **去掉冗余层**：移除 Go 中间层与 PostgreSQL 依赖，由 **FastAPI (`127.0.0.1:8080`) + SQLite WAL** 直接承担业务编排、状态机与 `/media/*` 静态服务，默认仅监听回环地址保障本机文件安全。
- **0 Key 自由联动 AI Agent**：支持「大脑留在 WorkBuddy，手脚落在本地」模式——WorkBuddy 消耗用户已有对话额度完成选高光、4 维诊断与写 Hook，通过 `POST /api/sessions/ingest`（支持 `.srt`/`.vtt` 零算力直通）与 `POST /api/sessions/{id}/render-plan` 直接推送到本地工作台渲染出片；同时保留全开放可选 BYOK 供无人值守全自动跟播使用。
- **渲染与导出闭环**：用 **Remotion (`remotion/render_one.py`)** 替代简陋的 FFmpeg 硬烧录，支持动态 Hook 标题卡、角标、CTA、逐词高亮字幕与 9:16 1080×1920 电影级排版（重渲染保留 `keptIntervals` 去静音区间确保音画同步）；导出侧同时支持**千川直投包（ZIP + UTF-8-BOM CSV）**与**一键导入本地剪映 Pro 草稿箱**（自动提取无字幕干净底片 + 可编辑字幕轨 + 纯净 `.srt`）。
- **即开即用诚实工作台**：前端 (`:5180`) 采用黑金（`#0B0C10` + `#F5C754`）9:16 竖屏画廊，实时拉取 `/api/health` 诚实展示 LLM/ASR/FFmpeg/Remotion 运行态，开源本地版移除误导性的计费余额与占位虚拟主播。

## 2. 系统架构图

```mermaid
flowchart LR
    U["投手 / 运营 / WorkBuddy"] --> FE["Frontend (React/Vite :5180)"]
    U --> CLI["scripts/blacklive_cli.py"]
    FE -->|"REST API & 文件上传"| BE["Backend (FastAPI 127.0.0.1:8080)"]
    CLI -->|"0-Key 直驱 ingest / render-plan"| BE
    FE -->|"<video> Range 206"| MEDIA["/media/* 静态挂载"]
    BE -->|"SQLite WAL"| DB[("liveclip.db")]
    BE -->|"SRT直通 / mlx_whisper / faster_whisper / openai"| ASR["跨平台语音转写"]
    BE -->|"WorkBuddy 0-Key 或可选 BYOK"| LLM["选段 / 文案顾问"]
    BE -->|"npx / npx.cmd + keptIntervals"| REM["remotion/render_one.py"]
    BE -->|"OpenCV 2fps + 动态违禁词库"| VG["Vision Gate 质检"]
    BE -->|"干净底片 + 草稿箱直写 / ZIP+SRT"| EXP["backend/exporter.py"]
    REM --> MEDIA
```

## 3. 核心数据流

1. **上传与切片（全自动或 0-Key 直驱）**：
   - 浏览器上传 `POST /api/sessions/upload` -> `transcribe_audio` 转写 -> 可选 BYOK LLM 选段 -> `remotion/render_one.py` 渲染 -> OpenCV 2fps 视觉门禁 & 动态违禁词扫描 -> 写入 SQLite `clips` 表。
   - WorkBuddy / CLI 0-Key 直驱：`POST /api/sessions/ingest`（支持直传 `.srt`/`.vtt` 跳过本地 ASR）-> Agent 选段 -> `POST /api/sessions/{id}/render-plan` 直接走 `prep_clip` + Remotion 渲染 + 质检入库（0 LLM 调用）。
2. **精修重渲染**：`POST /api/clips/{id}/rerender` 更新 `hook_text` / `badge_text` / `cta_text` / `captions` / `mirror_horizontal` -> 复放 `keptIntervals` 去静音底片 -> 调用 `remotion/render_one.py` 重新出片。
3. **Hook 裂变赛马**：`POST /api/clips/{id}/fission` 支持外部传入 `variants[]`（0 LLM 调用）或调用可选 BYOK LLM 生成 3 个差异化 Hook -> 渲染 3 条子卡片（`parent_clip_id = id`）。
4. **一键导入剪映 & 千川打包**：`POST /api/clips/{id}/jianying-draft` 提取无硬烧字幕干净底片并自动写入本机剪映 Pro 草稿目录（未安装自动回退 ZIP + `.srt` 下载）；`POST /api/publish/qianchuan-pack` 输出规范命名 MP4 + 千川计划 CSV。

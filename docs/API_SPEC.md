# BlackLive API 契约（API_SPEC）

> 后端默认绑定：`127.0.0.1:8080`（可通过 `BLACKLIVE_HOST` / `BLACKLIVE_PORT` 覆写，默认仅监听回环保障本机文件安全）
> 前端端口：`5180`（React + Vite，代理或直连 `http://127.0.0.1:8080`）

---

## 1. 静态媒体挂载 `/media/*`

- **路径**：`GET /media/*`、`HEAD /media/*`
- **目录映射**：`./media/`
- **必须支持**：
  - `Accept-Ranges: bytes` 与 `206 Partial Content`（HTTP Range 206，确保 `<video>` 拖拽进度条与 `preload="metadata"` 正常）。
  - CORS：`Access-Control-Allow-Origin: *`、`Access-Control-Allow-Methods: GET, HEAD, OPTIONS`、`Access-Control-Allow-Headers: Range, Content-Type`、`Access-Control-Expose-Headers: Content-Range, Content-Length, Accept-Ranges`。

---

## 2. 健康检查与本机运行态

### `GET /api/health`
- **响应 `200 OK`**：
  ```json
  {
    "status": "ok",
    "service": "blacklive",
    "version": "2.0.0",
    "llm_configured": false,
    "llm_provider": "none",
    "asr_provider": "mlx_whisper",
    "asr_ready": true,
    "asr_hint": "",
    "ffmpeg_ok": true,
    "remotion_ready": true
  }
  ```
  - `llm_configured`：是否配置了外部 OpenAI 兼容 LLM Key；为 `false` 时工作台进入「本地免 Key 模式」（支持 WorkBuddy 直驱或本地规则引擎）。
  - `asr_provider`：`"mlx_whisper"` | `"faster_whisper"` | `"openai"`。
  - `asr_ready` / `asr_hint`：当前 ASR 引擎是否就绪以及缺失时的中文安装/配置指引。
  - `ffmpeg_ok` / `remotion_ready`：本机 FFmpeg 与 Remotion 渲染环境就绪状态。

---

## 3. 场次导入、转写与 WorkBuddy 0-Key 直驱

### `GET /api/sessions`
- **响应 `200 OK`**：
  ```json
  {
    "sessions": [
      {
        "id": "s_1122",
        "title": "示例直播场次（本地样本）",
        "source_url": "/media/sessions/s_1122/source_clean.mp4",
        "duration_sec": 726.5,
        "status": "completed",
        "progress_msg": "已完成 5 条切片",
        "clip_count": 5,
        "created_at": "2026-11-24T14:00:00Z"
      }
    ]
  }
  ```
  - `status` 枚举：`"processing"` | `"transcribing"` | `"selecting"` | `"rendering"` | `"ready_for_plan"` | `"completed"` | `"failed"`。当 `status === "failed"` 时，`progress_msg` 携带具体失败原因并在前端顶部展示红色告警条。

### `POST /api/sessions/upload`
- **Content-Type**：`multipart/form-data`
- **表单字段**：`file`（视频文件）、`title`（可选，默认文件名）
- **响应 `200 OK`**：
  ```json
  {
    "id": "s_xxxx",
    "title": "直播录屏",
    "source_url": "/media/sessions/s_xxxx/source.mp4",
    "status": "processing"
  }
  ```
- **后台流水线**：落盘 -> `transcribe_audio`（`mlx_whisper` / `faster_whisper` / `openai`）转写 -> 可选 BYOK LLM 选段与违禁词清洗 -> `remotion/render_one.py` 渲染 -> OpenCV 2fps 视觉门禁 & 违禁词扫描 -> 入库 SQLite。

### `POST /api/sessions/ingest`（WorkBuddy / 本机 CLI 0-Key 直驱导入）
- **安全限制**：仅允许回环来源 IP（`127.0.0.1` / `::1` / `testclient`，非回环返回 `403`），严格校验视频与字幕后缀白名单与文件存在性。
- **请求 Body**：
  ```json
  {
    "video_path": "/abs/path/to/live_recording.mp4",
    "title": "晚场女装源头直播",
    "product_id": "prod_01",
    "subtitle_path": "/abs/path/to/live_recording.srt",
    "mode": "transcribe_only"
  }
  ```
  - `subtitle_path`（可选）：支持 `.srt` / `.vtt` / `.json`。传入时直接解析落盘 `transcript.json`，**0 本地 ASR 算力秒入库**，场次状态立即置为 `ready_for_plan`。
  - `mode`：`"transcribe_only"`（默认，只做画幅标准化与 ASR 落盘，**不调用任何 LLM**）或 `"full"`（走完整自动流水线）。
- **响应 `200 OK`**：返回创建的场次对象（含 `id`、`status`、`source_url`、`progress_msg` 等）。

### `POST /api/sessions/{id}/render-plan`（0-Key 直驱渲染切片方案）
- **用途**：接收由 WorkBuddy 或其他外部 AI Agent 生成的高光切片时间轴与花字方案，直接执行静音精剪（`prep_clip`）+ Remotion 渲染 + OpenCV VisionGate + 动态违禁词扫描并入库，**全程 0 次后端 `magpie.py` LLM 调用**。
- **请求 Body**：
  ```json
  {
    "silence_cut": true,
    "clips": [
      {
        "title": "316L 内胆拆机实测对比",
        "start": 42.0,
        "end": 78.5,
        "hook_text": "千万别再用普通 304 泡酸性饮品了！",
        "badge_text": "316L 母婴级内胆",
        "cta_text": "点击下方小黄车立减补贴",
        "selling_angle": "痛点反差 + 参数实测",
        "score": 92,
        "score_dims": { "hook_3s": 9, "proof": 9, "human_feel": 8, "cta_clarity": 8 },
        "bottleneck": "结尾价格锚点可再提前 2 秒",
        "ad_titles": ["标题1", "标题2", "标题3", "标题4", "标题5"],
        "captions": [{ "start": 0.0, "end": 2.4, "text": "千万别再用普通 304 泡酸性饮品了" }]
      }
    ]
  }
  ```
- **响应 `200 OK`**：返回已提交/生成的切片列表与场次状态。

---

## 4. 切片画廊、精修裂变与一键导入剪映

### `GET /api/sessions/{id}/clips`
- **响应 `200 OK`**：
  ```json
  {
    "session_id": "s_1122",
    "trashed_count": 0,
    "clips": [
      {
        "id": "clip_01",
        "title": "保温随行杯为什么敢给 316L 内胆",
        "video_url": "/media/clips/clip_01.mp4",
        "poster_url": "/media/clips/clip_01.jpg",
        "duration_sec": 32.4,
        "start_sec": 120.5,
        "end_sec": 152.9,
        "score": 94,
        "selling_angle": "痛点反差+核心参数实证",
        "hook_text": "千万别再用普通 304 泡酸性饮品了！",
        "badge_text": "316L 母婴级内胆",
        "cta_text": "点击下方小黄车立减补贴",
        "vision_mode": "single_face_ready",
        "risk_words": [],
        "captions": [
          { "start": 0.0, "end": 2.4, "text": "千万别再用普通 304 泡酸性饮品了" }
        ],
        "status": "completed",
        "parent_clip_id": null
      }
    ]
  }
  ```
  - `vision_mode` 枚举：`"single_face_ready"`、`"multi_person"`、`"product_closeup"`、`"blocked"`。
  - `status` 枚举：`"pending"` | `"rendering"` | `"completed"` | `"failed"`。

### `POST /api/clips/{id}/rerender`
- **请求 Body**：
  ```json
  {
    "hook_text": "新Hook文案",
    "badge_text": "新角标",
    "cta_text": "新CTA",
    "mirror_horizontal": false,
    "captions": [
      { "start_sec": 0.0, "end_sec": 2.4, "text": "修改后的字幕" }
    ]
  }
  ```
- **行为**：更新 props JSON（自动复放 `keptIntervals` 去静音区间防止重出音画漂移）-> 真实调用 `remotion/render_one.py` 重渲染 MP4 与 `.jpg` 封面 -> 更新 SQLite。
- **响应 `200 OK`**：返回更新后的完整 Clip 对象。

### `POST /api/clips/{id}/fission`
- **请求 Body**：
  ```json
  {
    "count": 3,
    "variants": [
      {
        "hook_text": "买贵了一半？工厂直发实测对比",
        "badge_text": "源头实测 · 316L内胆",
        "cta_text": "点击小黄车领补贴",
        "ad_titles": ["标题1", "标题2", "标题3", "标题4", "标题5"]
      }
    ]
  }
  ```
  - `variants`（可选）：由 WorkBuddy / 外部 Agent 直接传入防判重变体列表时，后端**跳过 `generate_fission_hooks()` LLM 调用**直接渲染。未传时走 BYOK LLM 或本地规则兜底生成 `count` 条变体。
- **响应 `200 OK`**：
  ```json
  {
    "parent_clip_id": "clip_01",
    "children": [ /* 生成的子 Clip 对象数组 */ ]
  }
  ```

### `POST /api/clips/{id}/jianying-draft`（一键导入本地剪映草稿箱）
- **行为**：
  1. 优先从 `props.json` 读取 `sourceVideoPath`、`startSec`、`endSec`（及 `keptIntervals`），用 FFmpeg 提取无硬烧花字字幕的 1080×1920 干净竖屏底片并挂载可编辑字幕轨；若原母片不存在则回退复制成片 MP4（`used_clean_source: false`）并省略文字轨避免字幕重影。
  2. 同步生成标准 UTF-8 `.srt` 字幕（`srt_url`）及跨平台完整剪映 Pro 草稿包（同时含 `draft_content.json`、`draft_info.json`、`draft_meta_info.json`、`template.tmp`、`导入剪映说明.txt`）。
  3. 自动探测本地剪映 Pro 草稿目录（`JIANYING_DRAFT_DIR` → macOS 默认目录 → Windows `%LOCALAPPDATA%` 默认目录）：命中则以唯一目录名直接写入草稿箱（绝不覆盖用户已有草稿）；未命中则回退返回 ZIP 与 SRT 下载链接。
- **响应 `200 OK`**：
  ```json
  {
    "clip_id": "clip_01",
    "mode": "local_imported",
    "draft_name": "BlackLive_316L内胆实测_clip_01",
    "local_draft_dir": "/Users/.../com.lveditor.draft/BlackLive_316L内胆实测_clip_01",
    "zip_url": "/media/exports/jianying_clip_01.zip",
    "srt_url": "/media/exports/jianying_clip_01.srt",
    "used_clean_source": true,
    "message": "已一键导入本地剪映草稿箱，直接打开剪映 Pro 即可编辑"
  }
  ```
  - 未检测到本机剪映目录时，`mode` 为 `"zip_download"`，`local_draft_dir` 为 `""`，前端自动触发 `zip_url` 下载并提示解压导入或直接拖入 `.srt`。

### `POST /api/clips/{id}/generate-titles`
- **响应 `200 OK`**：返回更新后的完整 Clip 对象，并附带 `titles_mode: "llm" | "fallback"` 标识当前标题来自外部 LLM 还是本地免 Key 规则模板。

---

## 5. 动态词库管理

### `GET /api/lexicon` / `POST /api/lexicon` / `DELETE /api/lexicon/{id}`
- `POST /api/lexicon` 请求 Body：
  ```json
  {
    "kind": "risk_word",
    "source_term": "全网最低",
    "target_term": "源头直降"
  }
  ```
  - `kind`：`"typo"`（同音错字纠错）或 `"risk_word"`（千川违禁词）。
  - 对 `risk_word` 选填 `target_term` 时，一键合规替换会替换为该安全词；留空则直接剔除该违禁词。前后端实时对齐生效。

---

## 6. AI 文案与方案顾问 & 安全撤回扩展

### `POST /api/advisor/polish-clip`
- **请求 Body**：`{ "clip_id": "clip_01", "angle": "auto" | "pain" | "price" | "proof", "current_hook"?: "...", "current_badge"?: "...", "current_cta"?: "..." }`
- **响应 `200 OK`**：
  ```json
  {
    "hook_text": "...",
    "badge_text": "...",
    "cta_text": "...",
    "reason": "...",
    "model": "gpt-4o-mini",
    "mode": "llm"
  }
  ```
  - 未配置外部 Key 时返回 `"mode": "fallback"`（已执行千川违禁词清洗），前端如实告知用户为本地免 Key 模式。

### `POST /api/advisor/draft-cut`
- **请求 Body**：`{ "session_id": "s_1122", "start_sec": 40.0, "end_sec": 75.0 }`
- **响应 `200 OK`**：`{ "title": "...", "hook_text": "...", "badge_text": "...", "product_id": "prod_sample_01", "reason": "..." }`

### 软删除、撤回与彻底清理
- `DELETE /api/clips/{id}` / `POST /api/clips/batch-delete`：将 `review_status` 设为 `'trashed'`（保留磁盘文件），返回 `{ "status": "trashed", "previous_statuses": { "clip_01": "pending" } }`。
- `POST /api/clips/restore`：`{ "previous_statuses": { "clip_01": "pending" } }` -> 恢复原状态。
- `DELETE /api/clips/{id}/purge` / `POST /api/clips/empty-trash`：彻底删除回收站切片及磁盘 `.mp4/.jpg/.props.json`。
- `POST /api/clips/batch-basket`：仅挑选 `score >= 82`、`duration_sec >= 18`、`risk_words == []`、`status == 'completed'` 且非回收站的优质成片入篮，返回 `{ "updated": N, "clip_ids": [...], "previous_statuses": {...} }`。
- `POST /api/clips/{id}/undo-rerender`：恢复 `prev_snapshot_json` 中保存的上一版文案/字幕并后台重渲染。

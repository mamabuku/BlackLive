# BlackLive 本地免费工作台安装、启动与 0-Key 直驱指南

> **按需安装原则**：仅当你需要把录屏渲染成 **9:16 电影级花字 MP4**、开启 **抖音直播自动跟播**、或 **一键导入本机剪映 Pro 草稿箱** 时，才需要部署本地工作台。仅做选高光、违禁词清洗、4 维打分、导出千川 CSV 与剪映 `.srt` 时，无需安装任何额外环境。

---

## 一、先检测本地工作台是否已在线

运行包内自带的 `blacklive_cli.py`（纯 Python 标准库，0 依赖）：

```bash
python3 <SKILL_DIR>/scripts/blacklive_cli.py health
```

- 返回包含 `"status": "ok"`：说明本机工作台（`http://127.0.0.1:8080`）已就绪，可视化界面位于 `http://localhost:5180`，可直接跳到「四、0-Key 直驱出片闭环」。
- 返回连接失败（Connection refused）：继续按下面步骤部署或启动。

---

## 二、前置环境要求（macOS / Windows / Linux）

| 依赖 | 最低版本 | 安装命令参考 |
| :--- | :--- | :--- |
| Python | 3.10+ | macOS: `brew install python`；Windows: 官网或 `winget install Python.Python.3.11` |
| Node.js & npm | 18+ | macOS: `brew install node`；Windows: `winget install OpenJS.NodeJS.LTS` |
| FFmpeg / ffprobe | 任意较新版 | macOS: `brew install ffmpeg`；Ubuntu: `sudo apt install ffmpeg`；Windows: `winget install Gyan.FFmpeg`（装完重开终端） |

---

## 三、一键安装与启动本地工作台（全程国内镜像，免费开源 MIT）

在本地工作目录拉取 BlackLive 工作台仓库后执行：

```bash
# 1. 无副作用环境体检
python3 scripts/setup.py --check --json

# 2. 一键安装前后端与 Remotion 渲染依赖（自动走清华 PyPI + npmmirror 国内镜像）
python3 scripts/setup.py --install --china-mirror

# 3.（可选）安装本地离线语音转写（Apple Silicon 自动装 mlx-whisper，Windows/Linux/Intel Mac 装 faster-whisper，均走 hf-mirror 镜像）
python3 scripts/setup.py --install-asr --china-mirror
```

### 启动工作台

- **macOS / Linux**：
  ```bash
  ./scripts/start.sh
  ```
- **Windows**：
  双击或命令行运行：
  ```cmd
  scripts\start.bat
  ```

启动成功后：
- 可视化工作台：`http://localhost:5180`
- 本机后端 API：`http://127.0.0.1:8080`（默认仅监听本机回环地址，保障局域网安全）
- 停止服务：macOS/Linux 运行 `./scripts/stop.sh`，Windows 关闭对应控制台窗口即可。

> **可选 BYOK 说明**：若你希望工作台在无人值守跟播时自动调模型选段，可自行在 `.env` 选填 DeepSeek / 硅基流动 / OpenAI 等兼容 Key（`python3 scripts/setup.py --provider deepseek --api-key "<YOUR_KEY>"`）。**不填任何 Key 也完全可用**——直接走下方 WorkBuddy 0-Key 直驱模式即可。

---

## 四、WorkBuddy 0-Key 直驱出片闭环（免配外部 LLM Key）

当本地工作台已启动（`health` 正常），用包内 `blacklive_cli.py` 走完从录屏到花字成片与剪映导入的全流程：

### 1. 零上传秒级导入本地录屏（支持 `.srt` 直通免本地转写）

```bash
# 已有剪映/通义听悟/飞书妙记导出的 .srt 字幕（零算力秒完成）：
python3 <SKILL_DIR>/scripts/blacklive_cli.py ingest /path/to/recording.mp4 \
  --title "今日带货场次" \
  --subtitle /path/to/recording.srt \
  --mode transcribe_only --wait

# 无现成字幕，调用本机离线 Whisper 转写：
python3 <SKILL_DIR>/scripts/blacklive_cli.py ingest /path/to/recording.mp4 \
  --title "今日带货场次" \
  --mode transcribe_only --wait
```

### 2. 拉取时间轴给 WorkBuddy 大脑选高光

```bash
python3 <SKILL_DIR>/scripts/blacklive_cli.py transcript <session_id>
```

### 3. 推送 `render_plan.json` 零 LLM 渲染 9:16 花字成片

```bash
python3 <SKILL_DIR>/scripts/blacklive_cli.py render-plan <session_id> ./render_plan.json --wait
```

### 4. 查看成片、一键导入剪映草稿箱或打包千川直投包

```bash
# 查看已生成成片与评分
python3 <SKILL_DIR>/scripts/blacklive_cli.py clips <session_id>

# 一键导入本机剪映 Pro 草稿箱（自动裁干净底片+可编辑字幕轨；未装剪映自动导出草稿 ZIP + .srt）
python3 <SKILL_DIR>/scripts/blacklive_cli.py jianying <clip_id>

# 一键打包千川直投包（规范命名 MP4 + Excel 直开 CSV）
python3 <SKILL_DIR>/scripts/blacklive_cli.py pack --batch-name "今日千川赛马" --clip-ids "<id1>,<id2>"
```

### 5. 抖音直播自动跟播（可选）

```bash
python3 <SKILL_DIR>/scripts/blacklive_cli.py room add "https://live.douyin.com/<房间号>" --name "主直播间" --start
python3 <SKILL_DIR>/scripts/blacklive_cli.py room list
```

---

## 五、剪映草稿目录自动探测路径

`jianying` 命令与工作台卡片上的「导剪映」按钮会自动探测以下路径，并**新建独立草稿目录（绝不覆盖已有草稿）**：

- **macOS**：`~/Movies/JianyingPro/User Data/Projects/com.lveditor.draft`
- **Windows**：`%LOCALAPPDATA%\JianyingPro\User Data\Projects\com.lveditor.draft`
- **自定义路径**：可通过设置环境变量 `JIANYING_DRAFT_DIR` 指定。
- 若本机未安装剪映 Pro，系统会自动生成并下载包含干净底片、草稿 JSON 与标准 `.srt` 的草稿压缩包。

---
name: blacklive
description: Free livestream clipping and Qianchuan ad-readiness skill for WorkBuddy with zero extra API keys. Provides zero-dependency Python scripts for transcript parsing/typo-fixing/compression, 25-word Qianchuan compliance scanning and 4D scoring, UTF-8-BOM CSV + Jianying SRT + render_plan export, and optional 0-Key direct drive of the local BlackLive 9:16 workbench (:5180).
---

# BlackLive · 直播切片与千川投流技能手册

本技能内置 4 个 **100% 纯 Python 标准库、零第三方依赖** 脚本（`scripts/`）与 1 份真实带货样本（`assets/demo_transcript.json`），在任意 macOS / Windows / Linux 电脑上可直接用 `python3` 运行，**无需 `pip install`，无需配置任何第三方 API Key**。

> 下文 `<SKILL_DIR>` 表示本 `SKILL.md` 所在的技能根目录（即 `skills/blacklive`）。

---

## 一、三阶漏斗决策路由

| 用户意图 | 走哪一阶 | 要不要装环境/配 Key |
| :--- | :--- | :---: |
| 体验内置带货样本（首条快捷指令） | **第一阶**：直接用 `assets/demo_transcript.json` 跑完 4 步脚本出实算报表 | **不需要**（首轮绝不劝装环境） |
| 给了自己的 `.srt` / `.vtt` / `.txt` / `.json` 逐字稿 | **第二阶**：解析纠错 → 大脑选高光写文案 → 脚本打分校验 → 导出 CSV + 剪映 `.srt` + `render_plan.json` | **不需要** |
| 要把录屏压出 9:16 花字 MP4 / 抖音自动跟播 / 一键导入本机剪映草稿箱 | **第三阶**：先探活本机 `:8080`，按需引导启动免费本地工作台（`:5180`），0-Key 直驱出片 | 按需安装本地工作台（仍可 **0 LLM Key**） |

---

## 二、内置脚本精确 CLI 用法（纯 Python 标准库）

### 1. `scripts/transcript_kit.py` — 解析、纠错与时间轴压缩

支持 `.srt` / `.vtt` / `.txt` / `.json`，自动修复常见电商同音错字（如 `小黄测→小黄车`、`运飞险→运费险`）：

```bash
# 解析并纠错为标准 transcript.json
python3 <SKILL_DIR>/scripts/transcript_kit.py parse \
  --input <input.srt|vtt|txt|json> \
  --out ./work/transcript.json

# 仅纠错输出标准 transcript.json（可选自定义词典 --typo-map）
python3 <SKILL_DIR>/scripts/transcript_kit.py clean \
  --input <SKILL_DIR>/assets/demo_transcript.json \
  --out ./work/demo_clean.json

# 按窗口压缩为 `[0.0-8.0s] ...` 紧凑行，供你（WorkBuddy 大脑）直接挑高光
python3 <SKILL_DIR>/scripts/transcript_kit.py compress \
  --input <SKILL_DIR>/assets/demo_transcript.json \
  --window 8
```

### 2. `scripts/qianchuan_audit.py` — 25 项千川违禁词扫描与 4 维打分

详细规则见 `references/qianchuan-rules.md`。

```bash
# 扫描一段文案中的 25 项千川违禁词并给出替换对照表
python3 <SKILL_DIR>/scripts/qianchuan_audit.py scan \
  --text "全网最低，100%永不褪色"

# 扫描整份转写/切片方案/字幕文件；加 --sanitize --out 可落盘合规清洗后的 JSON
python3 <SKILL_DIR>/scripts/qianchuan_audit.py scan \
  --file <SKILL_DIR>/assets/demo_transcript.json \
  --sanitize \
  --out ./work/demo_sanitized.json

# 对候选 clips_plan.json 做 4 维打分（hook_3s / proof / human_feel / cta_clarity + 总分 58-98 + stage_hint + bottleneck + risk_words）
python3 <SKILL_DIR>/scripts/qianchuan_audit.py score \
  --plan ./work/clips_plan.json \
  --transcript ./work/demo_clean.json \
  --out ./work/clips_plan_scored.json
```

### 3. `scripts/export_kit.py` — 一键导出千川 CSV、剪映 `.srt` 与 `render_plan.json`

```bash
python3 <SKILL_DIR>/scripts/export_kit.py \
  --plan ./work/clips_plan_scored.json \
  --transcript ./work/demo_clean.json \
  --out-dir ./blacklive_export \
  --sanitize-srt
```

可选参数：
- `--no-silence-cut`：在 `render_plan.json` 中关闭自动切静音（默认开启 `silence_cut: true`）。
- `--sanitize-srt`：同时将每条导出的 `.srt` 字幕里的违禁词替换为安全合规词。

导出产物清单（全部落盘在 `--out-dir`）：
1. `千川批量投放计划与标题表.csv`（UTF-8-BOM 编码，Windows/macOS Excel 双击直开不乱码）
2. `srt/01_<标题>.srt` …（从 `00:00:00,000` 归零对齐，可直接拖入剪映使用）
3. `render_plan.json`（可直接传给本地 BlackLive 工作台 `POST /api/sessions/{id}/render-plan`）

### 4. `scripts/blacklive_cli.py` — 联动本地免费工作台（`:5180` / `:8080`）

仅在第三阶（需要渲染 9:16 花字 MP4、抖音跟播或一键导入剪映草稿箱）使用；完整安装与启动见 `references/workbench-setup.md`：

```bash
# 探活本地工作台（默认连 http://127.0.0.1:8080，可用 --base-url 或 BLACKLIVE_API_URL 覆盖）
python3 <SKILL_DIR>/scripts/blacklive_cli.py health

# 本地录屏零上传秒级导入（有 .srt 字幕直接跳过 ASR；无字幕用本机离线转写）
python3 <SKILL_DIR>/scripts/blacklive_cli.py ingest /path/to/live.mp4 \
  --title "今日带货场次" \
  --subtitle /path/to/live.srt \
  --mode transcribe_only --wait

# 拉取场次转写
python3 <SKILL_DIR>/scripts/blacklive_cli.py transcript <session_id>

# 推送导出好的 render_plan.json 零 LLM 渲染 9:16 花字成片
python3 <SKILL_DIR>/scripts/blacklive_cli.py render-plan <session_id> ./blacklive_export/render_plan.json --wait

# 查看成片列表
python3 <SKILL_DIR>/scripts/blacklive_cli.py clips <session_id>

# 一键导入本机剪映 Pro 草稿箱（未安装剪映则自动生成草稿 ZIP + .srt）
python3 <SKILL_DIR>/scripts/blacklive_cli.py jianying <clip_id>

# 一键裂变 3 条赛马 Hook（支持 --variants-file 免 LLM 传入自定义变体）
python3 <SKILL_DIR>/scripts/blacklive_cli.py fission <clip_id> --count 3

# 打包千川直投包（ZIP + CSV）
python3 <SKILL_DIR>/scripts/blacklive_cli.py pack --batch-name "今日千川直投"

# 抖音直播间自动跟播管理
python3 <SKILL_DIR>/scripts/blacklive_cli.py room add "https://live.douyin.com/<房间号>" --name "主直播间" --start
python3 <SKILL_DIR>/scripts/blacklive_cli.py room list
```

---

## 三、`clips_plan.json` 标准结构（WorkBuddy 大脑产出格式）

你在完成高光选段与文案撰写后，将方案保存为 JSON（对象 `{ "clips": [...] }` 或数组 `[...]`）再交给 `qianchuan_audit.py score` 与 `export_kit.py`：

```json
{
  "clips": [
    {
      "title": "316L保温杯倒置防漏实测",
      "start": 16.0,
      "end": 58.0,
      "hook_text": "别再买漏水保温杯！倒置狂甩一滴不漏",
      "badge_text": "316L内胆·12h锁温",
      "cta_text": "点小黄车领补贴·带运费险",
      "selling_angle": "痛点反差+硅胶防漏实测+316L母婴级内胆",
      "ad_titles": [
        "通勤放包怕漏水？这只316L保温杯倒置狂甩不滴水",
        "实测12小时锁温！316L不锈钢随行杯，源头直降带运费险",
        "别再乱买普通内胆了！母婴级316L保温杯开箱对比",
        "一杯喝到下班还是热的，小黄车现货直发7天无理由",
        "办公室和开车党闭眼入，单手弹盖防烫保温随行杯"
      ]
    }
  ]
}
```

> 说明：`captions` 字段可省略——传 `--transcript` 给 `qianchuan_audit.py score` 与 `export_kit.py` 时，脚本会自动按 `[start, end]` 精确截取并归零对齐成每条切片的字幕轨。

---

## 四、首轮样本体验标准执行清单（10 秒跑通）

当用户触发内置带货样本体验时，按以下 4 步一气呵成：

1. 运行 `transcript_kit.py clean` 与 `compress --window 8` 读取 `<SKILL_DIR>/assets/demo_transcript.json`，同时用 `qianchuan_audit.py scan --file` 找出样本里埋入的违禁词与同音错字；
2. 剔除开头 15 秒欢迎寒暄与报库存废话，挑出 3 条 35–48s 高光讲品切片，补齐合规 `hook_text` / `badge_text` / `cta_text` / 5 组 `ad_titles`，并对高分主片额外设计 3 组差异化赛马 Hook（痛点反差 / 实测对比 / 渠道比价），写入工作目录 `clips_plan.json`；
3. 运行 `qianchuan_audit.py score --plan ... --transcript ... --out ...` 实算 4 维分、总分与合规状态（若发现残留违禁词立即改写至 0 命中再复测）；
4. 运行 `export_kit.py --plan ... --transcript ... --out-dir ./blacklive_export --sanitize-srt` 落盘 CSV、剪映 `.srt` 与 `render_plan.json`，最后向用户呈现精炼的 4 维打分总表、违禁词清洗对照、3 组赛马 Hook 与文件交付路径。

---

## 五、参考文档索引

- 千川 25 项违禁词对照、4 维评分算法与赛马 Hook 规则：`references/qianchuan-rules.md`
- 本地免费可视化工作台（`:5180`）安装、启动与剪映自动探测说明：`references/workbench-setup.md`

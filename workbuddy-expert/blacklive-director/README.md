# BlackLive · 直播切片导演（WorkBuddy 专家包）

> **作者**：黑娃 · **协议**：MIT · **分类**：`07-SalesCommerce`（销售与电商）
> **架构定位**：大脑留在 WorkBuddy（吃当前对话额度，0 额外 API Key）+ 手脚落在包内纯 Python 脚本（零第三方依赖）与可选本地免费工作台（`:5180`）。

## 这个专家帮你解决什么问题

市面上的直播切片助手大多只停留在「口头给脚本建议」，而 **BlackLive · 直播切片导演** 直接走完千川带货短视频从选段到落地投放的实操闭环：

1. **10 秒零门槛实算体验（内置带货样本）**：安装即可用内置 3 分钟带货转写样本跑通全流程——自动纠错同音错字、剔除开场寒暄与报库存废话、挑出 3 条 35–48s 挂车黄金带高光、完成 25 项千川违禁词清洗与 4 维量化打分、裂变 3 组赛马 Hook，并真实导出文件。
2. **自带逐字稿 / `.srt` 字幕直接出投放包**：直接把剪映、通义听悟或飞书妙记导出的 `.srt` / `.vtt` / `.txt` / `.json` 交给专家，自动产出：
   - Excel 双击不乱码的 UTF-8-BOM `千川批量投放计划与标题表.csv`（含 4 维分、违禁词状态、Hook/角标/CTA 与 5 组千川标题）
   - 每条切片独立归零的 `.srt` 字幕（可直接拖入剪映）
   - 标准 `render_plan.json`
3. **按需联动本地免费工作台（`:5180`）**：需要把录屏压出 **9:16 电影级花字成片 MP4**、开启 **抖音直播自动跟播**、或 **一键导入本机剪映 Pro 草稿箱** 时，专家通过包内 `blacklive_cli.py` 以 0-Key 直驱模式把 `render_plan.json` 推给本地开源工作台渲染交付。

## 目录结构

```text
blacklive-director/
├── .codebuddy-plugin/
│   └── plugin.json                        # WorkBuddy 专家清单（作者：黑娃，07-SalesCommerce）
├── avatars/
│   └── expert.png                         # 专家头像
├── agents/
│   └── blacklive-director.md              # 主专家提示词与三阶漏斗 SOP
├── skills/
│   └── blacklive/
│       ├── SKILL.md                       # 技能路由与 4 脚本精准操作手册
│       ├── assets/
│       │   └── demo_transcript.json       # 内置 3 分钟电商带货样本（含违禁词与错字陷阱）
│       ├── references/
│       │   ├── qianchuan-rules.md         # 25 项千川违禁词对照 + 4 维打分 + 赛马 Hook 规则
│       │   └── workbench-setup.md         # 本地免费工作台安装、启动与剪映自动探测指南
│       └── scripts/                       # 100% 纯 Python 标准库（0 第三方依赖）
│           ├── transcript_kit.py          # 解析 .srt/.vtt/.txt/.json + 同音纠错 + 时间轴压缩
│           ├── qianchuan_audit.py         # 25 项千川违禁词扫描 + 4 维量化打分
│           ├── export_kit.py              # 导出 UTF-8-BOM CSV + 剪映 .srt + render_plan.json
│           └── blacklive_cli.py           # 0-Key 直驱本地 BlackLive 工作台 CLI
└── README.md
```

## 推荐开场指令（内置 3 条快捷提示词）

1. **零门槛样本体验**：`先用内置带货样本体验一遍：挑出3条千川高光切片、做4维打分和违禁词清洗，再裂变3组赛马Hook`
2. **自带素材出切片方案**：`我有自己的直播逐字稿/SRT字幕或录屏文件，帮我清洗违禁词、挑高光并输出可直接剪辑/渲染的切片方案`
3. **联动本地可视化工作台**：`帮我体检环境并启动本地免费可视化工作台（:5180），支持抖音直播自动跟播、9:16花字渲染和一键导入剪映`

## 开源许可

本专家包采用 **MIT License** 开源免费提供，不设付费墙，不要求购买或填写任何第三方 API Key。

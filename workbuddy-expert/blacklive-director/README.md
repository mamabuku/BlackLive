# 黑娃直播切片工作台（BlackLive Desk）

> **作者**：黑娃 · **协议**：MIT · **分类**：`07-SalesCommerce` · **仓库**：https://github.com/mamabuku/BlackLive

面向电商直播切片与短视频投流的工作台专家包：利用当前对话额度完成高光选段与文案生成，配合包内纯 Python 标准库脚本完成合规校验与格式导出，并可按需联动本地 BlackLive 工作台（`:5180`）执行 9:16 渲染与剪映草稿导入。

## 核心能力

1. **内置带货转写样本演练**：使用包内 3 分钟电商转写样本跑通纠错、高光筛选（30–52s 挂车带 / 18–30s 引流带）、25 项千川违禁词校验与 4 维评分、Hook 变体生成及文件导出。
2. **字幕与逐字稿处理**：支持 `.srt` / `.vtt` / `.txt` / `.json` 解析与电商同音纠错，输出 UTF-8-BOM `千川批量投放计划与标题表.csv`、独立归零 `.srt` 字幕及 `render_plan.json`。
3. **联动本地 BlackLive 工作台（`:5180`）**：通过 `blacklive_cli.py` 将 `render_plan.json` 推送至本地工作台，完成静音精剪、9:16 竖屏渲染及剪映 Pro 草稿导出。

## 目录结构

```text
blacklive-director/
├── .codebuddy-plugin/plugin.json
├── avatars/expert.png
├── agents/blacklive-director.md
└── skills/blacklive/
    ├── SKILL.md
    ├── assets/demo_transcript.json
    ├── references/
    │   ├── qianchuan-rules.md
    │   └── workbench-setup.md
    └── scripts/
        ├── transcript_kit.py
        ├── qianchuan_audit.py
        ├── export_kit.py
        └── blacklive_cli.py
```

## License

[MIT](https://github.com/mamabuku/BlackLive/blob/main/LICENSE)

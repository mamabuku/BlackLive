# BlackLive 连接器 / OpenAPI 对接指南

BlackLive 后端基于 FastAPI 构建，启动后自动在 `/openapi.json` 暴露完整的 OpenAPI 3.x 接口定义，可直接对接 **WorkBuddy 连接器**、**扣子 (Coze) 插件** 或其他支持 OpenAPI / REST 的 Agent 平台。

## 1. 获取 OpenAPI Schema

启动服务后访问：
- `http://127.0.0.1:8080/openapi.json`
- 交互式 API 文档：`http://127.0.0.1:8080/docs`

## 2. 高频核心接口（建议优先导入连接器）

| 方法与路径 | 用途 |
| :--- | :--- |
| `GET /api/health` | 检查服务健康状态 |
| `GET /api/sessions` | 查询全部直播场次与处理进度 |
| `GET /api/sessions/{session_id}/clips` | 获取切片列表、4 维评分、违禁词扫描结果与视频地址 |
| `POST /api/rooms` | 添加抖音直播间（可选 `auto_start: true` 直接开启跟播） |
| `POST /api/clips/{clip_id}/fission` | 为指定切片裂变 3 条差异化赛马 Hook 并触发渲染 |
| `POST /api/advisor/polish-clip` | AI 润色单条切片 Hook / 角标 / CTA |
| `POST /api/publish/qianchuan-pack` | 一键打包千川直投 ZIP（含改名 MP4 与 5 组标题 CSV） |

## 3. 远程 / 局域网对接安全提醒

- 默认仅在本地回环或内网使用（`127.0.0.1:8080`）。
- 若需通过内网穿透（如 frp / Cloudflare Tunnel / Tailscale）让云端扣子/WorkBuddy 调用本机服务，**请务必在反向代理层加上 Bearer Token 校验或 IP 白名单**，切勿将未鉴权的媒体与管理端口直接暴露在公网。

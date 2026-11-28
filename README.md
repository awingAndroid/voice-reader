# 语音朗读面板 (AGY Voice Reader v3.0.0)

Google Antigravity (AGY) 原生常驻语音朗读插件（MCP App + Lifecycle Hooks + Windows 置顶迷你悬浮栏），支持朗读 **当前对话上下文**、**本地工作区文档**、**划选任意屏幕文本** 与 **自定义文本**，内置 **DeepSeek 官方 TTS**（排首位）及多引擎 **主 API + 副 API 自动续力**。

---

## 核心特性

1. **8 大 TTS 引擎与主/副自动续力**
   - **DeepSeek 语音合成（`deepseek_tts` · 首选首位）**：调用官方 `/v1/tools/tts`，内置 `stella`（海星女声）与 `tide`（暗潮男声），自动识别中/粤/英/日/韩等 10 种语种，支持流式 WAV 头部修复与精确时长解析。
   - 同时支持 **火山引擎豆包语音（V3 大模型 / V1 经典接口）**、**OpenAI 兼容协议**（OpenAI / 硅基流动 SiliconFlow / 阶跃星辰 StepFun / 本地 Kokoro 等）、**MiniMax T2A v2**、**Fish Audio**、**ElevenLabs** 与 **Google Gemini TTS**。
   - **主/副故障转移**：主 API 遇限流、欠费或网络异常时，在冷却期内自动无缝切换至副 API 队列继续合成，并在顶部提示恢复主 API。

2. **Windows 置顶迷你悬浮栏与全局快捷键**
   - 支持拖拽定位、一键收起为 **40×40 迷你圆球**、悬停提示（`TkTooltip`）以及自绘 Canvas 实时感知音量滑块（滚轮/拖拽调节、一键静音）。
   - 默认全局热键（可在「音色与配置」中自定义）：
     - `Alt + →`：划选朗读（自动等待左右 `Alt` 松开后采集选中文本，并自动还原原剪贴板内容）
     - `Alt + ←`：全局暂停 / 继续朗读
     - `Alt + ↓`：全局停止全部朗读并清空待播任务

3. **按对话严格隔离与切回补读**
   - 通过官方 `SessionStart` / `PreInvocation` / `Stop` Hooks 实现会话级隔离：仅响应对应对话的最终回复正文，**自动过滤 `<think>` / `<thought>` 思考过程与工具调用步骤**，不与后台子代理（Subagent）串音。
   - **切走静音、切回补读**：切换到其他对话时自动停止上一对话的朗读；后台对话任务完成后会暂存最近一条有效回复（24 小时内有效），切回对应对话并重新展示面板时自动补读（或通过悬浮栏待读标记一键补读）。

4. **AGY 侧边栏 4 大视图（React 19 + Radix UI + Tailwind v4）**
   - **对话**：按角色筛选（如「仅 AI」）、长文本自然句切分（默认 140 字）、音频播放时文字同步扫光高亮与一键滚回当前朗读位置。
   - **文档**：快速定位工作区/常用目录，读取并分段朗读本地 Markdown / 文本等文档。
   - **自由文本**：粘贴或传入任意片段即点即读。
   - **音色与配置**：管理主/副 API 配置链、连通性试听、音频缓存清理（上限 200 文件 / 200 MB）、全局快捷键及清理规则。
   - **新对话自动展开**：通过 `rules/AGENTS.md` 在顶层新对话首轮静默调用 `open_reader` 展开侧边栏（子代理对话禁止调用）。

---

## 目录结构

```text
voice-reader/
├── plugin.json             # 插件元数据 (v3.0.0)
├── mcp_config.json         # MCP Server 启动配置（通过 python 运行 server.py）
├── hooks.json              # AGY 生命周期 Hook 配置
├── rules/AGENTS.md         # 新建顶层对话自动展开侧边栏规则
├── skills/voice-reader/    # open_reader 使用引导 Skill
├── assets/logo.svg         # 插件图标
├── server.py               # MCP Server & SEP-1865 MCP App 宿主（纯标准库）
├── tts_providers.py        # 8 引擎适配、主/副续力、WAV 头修复、音频缓存
├── transcript_store.py     # 对话记录/本地文档读取与自然句切分
├── hook_handler.py         # Lifecycle Hook 处理器
├── background_player.py    # 后台播放调度进程
├── floating_bar.py         # Windows tkinter 置顶迷你悬浮栏与全局热键监听
├── win_helpers.py          # Win32 剪贴板、SendInput、MCI 实时音控（纯 ctypes）
├── dist/app.html           # 预构建单文件前端产物（无外部脚本/样式依赖，满足 CSP）
└── ui-src/                 # React 19 + TypeScript + Vite 前端源码
```

---

## 安装与运行前提

### 环境要求
- **Python 3.10+**（已在 Windows Python 3.12 验证；需确保系统 `PATH` 中的 `python` 可用，且包含标准库 `tkinter` 以启用桌面悬浮栏）。
- **纯 Python 标准库后端**：无需执行 `pip install` 安装第三方 Python 依赖。

### 安装方式
将本仓库克隆至 AGY 插件目录即可直接使用（仓库内已包含预编译的 `dist/app.html`）：

```bash
git clone https://github.com/awingAndroid/voice-reader.git ~/.gemini/config/plugins/voice-reader
```

> Windows PowerShell 下对应路径为：`$HOME\.gemini\config\plugins\voice-reader`。安装后在 AGY 插件管理器中启用并刷新 MCP 服务即可。

### 密钥与数据安全说明
- 所有 API Key、音色配置、音频缓存及运行时状态均保存在独立的插件数据目录 `${PLUGIN_DATA}`（如 `~/.gemini/antigravity/plugin_data/voice-reader/config.json`），**不会写入插件源码目录**。
- 可直接在面板「音色与配置」页填写 DeepSeek / 豆包等 API Key 并点击测试连通性。

---

## 前端二次开发与构建（可选）

如果修改了 `ui-src/` 下的前端源码，可重新打包单文件 `dist/app.html`：

```bash
cd ui-src
npm install
npm run build
```

> Windows PowerShell 若受执行策略限制，请改用 `npm.cmd install` 与 `npm.cmd run build`。

---

## 常见问题排查

- **豆包返回 401 / 403 或 `Invalid X-Api-Key`**：请确认密钥来自火山引擎 **「豆包语音 / 语音技术」** 控制台，而非火山方舟（Ark）对话模型 Key，并确认 `X-Api-Resource-Id` 与所选音色版本一致。
- **桌面悬浮栏未显示或修改后未更新**：先确认 `python -c "import tkinter"` 可正常执行；若更新了 `floating_bar.py`，需先关闭旧悬浮栏进程再重新打开，避免单实例互斥锁拦截新版启动。
- **如何开启某对话自动朗读**：在侧边栏「对话」页或桌面悬浮栏点击 **「本对话自动朗读」** 开关，插件会按 `conversation_id` 独立保存开关状态。

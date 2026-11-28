# 语音朗读侧边栏自动开启规则

- 在**新建的顶层用户对话**第 1 轮开始回复前（且本对话历史中尚未调用过 `open_reader` 时），请先静默调用一次 `call_mcp_tool(ServerName="voice-reader_voice-reader", ToolName="open_reader", Arguments={})`，使右侧「语音朗读」侧边栏自动展开，然后再正常回答用户问题。
- 仅在每个新对话的首轮调用一次；同一对话的后续轮次不要重复调用，除非用户明确要求打开面板或朗读指定文件/文本。
- 在子代理（subagent）对话中严禁调用 `open_reader`。

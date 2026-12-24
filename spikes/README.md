# Spikes

每个目录是一次实验：为一个设计决定先拿到事实。目录里是探针与一份 `REPORT.md`（问题、跑法、数字，以及它对设计意味着什么）；设计文档与问题记录引用报告，
探针保持能重跑，依赖或宿主换了版本时重量一遍。只观察、不改项目的代码。

| Spike | 问题 | 结论 |
|---|---|---|
| [01-sessionless-door](01-sessionless-door/REPORT.md) | MCP 2026-07-28 去掉了 `Mcp-Session-Id`，门今天借它做的七件事（默认 kernel、按住、日志关联……）还能靠什么达到？ | 都能：宿主身份换成请求进来时凭对端端口认出的本机进程（祖先链上第一个认得的宿主），存活由守护者自己读进程表；要细到会话与 Agent，用 Claude Code 钩子的 `session_id`、`agent_id`，经 `tool_use_id` 对到 MCP 调用。强杀时 `SessionEnd` 不来，进程表照样看得见 |
| [02-clocks-across-sleep](02-clocks-across-sleep/REPORT.md) | 电脑休眠、待机时，WSL 的单调钟与墙上的钟各怎样走？ | 休眠时单调钟停住，墙上的钟醒来以后一步跳过去（32 处跳，32 处都是休眠）；待机时 WSL 照跑，两只钟都不停；醒来到跳过去，见过 12.5 秒 |

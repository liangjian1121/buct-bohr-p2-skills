# examples

本地夹具在仓库外的 `local-fixtures` / 本目录旁的测试输入中使用。正式提交包不附带官方案例结果。

分支 B 交接产物示例字段：

- `image_gen_brief.json`: case_id, language_version, labels[].required, labels[].position
- `IMAGE_GEN_PROMPT.txt`: 可直接喂给生图/改图模型的约束与逐条替换
- `label_check.json`: required 已填，measured 待 Agent 回填

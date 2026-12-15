# SUBMISSION

## 好任务

同一份材料有时要新建汇报，有时要在已有草稿上改。忽略起始稿、改一页时删掉图、或说不清这一页改了什么，后面无法复核，也回不到上一版。

## 好作品

同一个 `build_deck.py` 看 `mode` 和 `starting_deck.pptx`。编辑模式按大纲改已有页的标题、正文和备注，保留已有图片，追加不够的页，删掉多余的草稿占位页，其余未覆盖的页记为未改。写出 `page_diff.json`、`change_log.json` 和 `rollback_text.json`。新建模式可用模板版式；论文里的小表画进双栏，单元格必须来自原文。受众只限制要点条数。脚本不翻译；换语言要由大纲完成，且数字仍须在原文中。

## 好效果

本地自编材料，不是官方案例。

- 三页起始稿的前两页标题是 DRAFT。编辑后标题换成聚合物膜论文的主张，第一页上原来的 200×80 图片还在，宽高比 2.5。`page_diff.json` 的第一页 before 为 “DRAFT: todo”。`rollback_text.json` 保存了编辑前文字。`case.audience` 为导师时，结果里写了“每页最多 3 条”。
- `max_slides` 为 2 时，第三页标题 “Keep this measured 92% note” 不是占位，被留下，变更记录为 `left_unchanged`。
- `mode=generate` 且目录里同时有起始稿：成稿中没有 DRAFT。Markdown 表画成了表格，单元格是 membrane / uptake / swelling 和 piperidinium / 18% / 7%。
- 空论文且无大纲会失败。本机 LibreOffice 导出了编辑稿和新建稿的 PDF/PNG。

未跑主办方的 3 个隐藏案例。

## 对抗后保留的做法

编辑路径、追加页、变更记录和预览留下了。把起始稿整本清空再套电化学句式的做法没有留。多出来的真实页面不删，只记录。

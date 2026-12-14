# SUBMISSION

## 好任务

套模板不是换配色。母版/版式不继承、只改主题色，交付进不了单位统一版式。本题要求真正打开 `template.pptx`，用其版式装内容，并留下可查的继承记录。

## 好作品

脚本 `Presentation(template)` 打开模板，清空旧页但保留母版/版式，按 role 匹配版式名写入内容与备注，写出 `template_inheritance.json`（slide 尺寸、layout 列表、每页 layout/master）。无模板则 `status=failed`。另有证据映射与预览。

## 好效果

本地合成样例：输出 pptx 的 slide_width 与模板一致（widescreen），首页 layout 为 Title Slide（按名匹配）；对照「只在空白稿上改颜色」弱候选明确未打开模板。数字与备注保留；PDF/PNG 预览成功。**未跑官方案例**。

# examples

本地自建样例在构建目录 `local-fixtures/`，不放入提交包。

```bash
python submission/scripts/fix_labels.py \
  --input-dir /path/to/local-fixtures \
  --case /path/to/local-fixtures/case_en.json \
  --work-dir /tmp/work --output-dir /tmp/out-en
```

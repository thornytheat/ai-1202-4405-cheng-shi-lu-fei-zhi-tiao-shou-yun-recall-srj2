# 值班操作

车队派单员可在终端用 `PYTHONPATH=src python3 -m branchhaul demo --dirty` 复核登记册变更。

1. 查看 `initial` 下的业务结果及其版本。`changes.feed.rejected` 列出应退回的数据行。
2. 使用 `current.binding` 核对新目录、词典、限制和观测世代。`signals.reason` 告知某个建议所用的兜底来源。
3. 使用新的请求编号重试被版本变化拦下的回读。若需要恢复目录内容，先通过 `versions` 取当前世代，再用 `load restore` 提交恢复请求。
4. 调度员确认占车后，用 `booking <booking_id>` 回读保留量、缺口、已释放量与车辆余量。名册规则更新后旧占位会失效；停运只收回该车占位；额载缩小按预约声明的 `capacity`（保留可用部分）或 `redispatch`（整单退回重排）处理。

`sample_data/working_register.json` 是值班开始时的登记。`sample_data/operational_changes.json` 给出来源重发、冲突条目、过期时段及迟到的观测。运行目录 `state/` 存放 SQLite 持久化数据。启用多进程查询时只共享数据库卷，避免运行中复制 WAL 文件。

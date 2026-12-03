# 城市绿废枝条收运召回接口约定

## 查询

请求使用 JSON 对象。`request_id` 在同一读者下唯一，完全相同的重试读取已签发回执。`subject` 关联同一次业务，`text` 是原始查询。`district`、`category` 可限制地区与枝条类别，`branch_cm` 描述请求规格。`amount` 与 `limit` 为正整数。`from_request` 关联本读者同一业务的前序回执。

`at` 是 UTC Unix 秒，可省略。目录、词典和观测取当时版本。历史请求仍需通过现在的授权和禁令。目录条目、关闭令和有效期均使用 `[opens, closes)`。

## 目录与限制

一个目录条目由 `identifier`、`title`、`detail`、`source`、`district`、`category`、`tags`、`audience`、`opens`、`closes`、`capacity`、`branch_cm`、`quality`、`fallback`、`flags` 和 `partner` 给出。`sequence` 为来源端单调游标，`upsert` 替换条目，`withdraw` 保留游标并移出当前目录。`fallback` 的单位为 kg，在没有可用观测时使用。枝条直径、夹杂树根和装斗方式导向不同车次。

`POST /api/admin/stage` 使用 `draft, expected_generation, changes` 准备增量，`publish` 使用 `draft, effective_at` 签发，`restore` 使用 `target_generation, expected_generation, effective_at` 恢复旧内容并保留当前游标。相同编号和版本的相同操作可重试，提交到旧世代会得到 409。`restrictions` 用 `rules` 全量替换现行限制，包含 `kind, selector, subject, opens, closes, reason`。授权的 `subject` 为 `principal:role`，角色须出现在条目 `audience`。

## 检索与在线特征

主通道采用超额词频相对背景，只统计可见且通过准入的目录。第二候选来源为 `ordered_titles`。系统以 `weight / (rrf_floor + rank)` 合并两个通道，原始分数不跨通道直接比较。名次和平分按标识稳定打破。

`observations` 用 `rows` 追加 `spare_kg`，包含 `identifier, field, sampled, received, schema, unit, value, origin`。`lexicon` 用 `entries` 提交 `source, target, priority, scope`。两者均带 `expected_generation` 与 `effective_at`。第 2 版使用 kg，第 1 版的 t 按 `legacy_factor` 转换。采样与交付两时刻都不晚于查询时才可用，并受 `feature_ttl` 约束。选择最近截面中的保守分位点，不将单个延迟事件重复计入。

## 签发与反馈

`haul_slots` 是最终列表，`selection` 是给园林收运调度员的业务摘要。`rejected` 给出过滤原因汇总，未授权条目不参与候选统计。`binding` 记录目录、词典、限制和观测版本。上游换版后旧回执返回 `edition_changed`，客户端以新请求编号重新查询。反馈字段为 `request_id, action_id, kind, item_id, note`，同一 `action_id` 可安全重试。

## 确认占车

调度员从推荐车次中选定车次和装车时段后，按公斤确认占用。请求字段为 `request_id`、`booking_id`（可省略，由参数指纹生成）、`resolution`（`capacity` 或 `redispatch`，默认 `capacity`）和 `items`。每项含 `identifier`、`kilograms` 与 `opens`、`closes`；时段须落在该车次 `opens, closes` 公布的窗口内，按 `[opens, closes)` 判定。`POST /api/haul/booking` 写入并回读，`GET /api/haul/booking?booking_id=…`（可带 `at`）只回读。

- 同一 `booking_id` 且参数相同的重试返回原占位并标记 `duplicate`，不新增记录；参数不同返回 `booking_conflict`。省略 `booking_id` 时按参数指纹生成，因此同样的并发重试也只留下一条占位。
- 回读以当前名册和当前限制重放全部占位：`retained_kg` 为本次已占量，`remaining_kg` 为该车余量。余量按「重叠时段共享额定载重、不重叠时段各自可用整额」计算，绝不每单从整额另算。后确认的重叠占位只会吃到前序占位扣减后的余量，并回写使先前回读的余量同步减少。
- 名册规则（来源、去向、类别、装载窗口、枝条上限、装斗方式、合作方等）变化后，受影响的旧占位失效并释放（`reason=roster_changed`）。停运只收回该车占位（`vehicle_suspended`）；同一预约其他车仍有效，整体状态为 `partially_confirmed`；整单失车为 `withdrawn`。已生效车次的关闭窗口不再为新的确认接受。
- 额载缩小使已确认量超过现余载时，由预约声明的 `resolution` 裁定：`capacity` 按现余载保留可用部分（`reason=capacity_shrunk`），`redispatch` 整单退回后按现时余载重新安排（`reason=redispatch_required`）。

回读的整单与每行均列出 `requested_kg`、`retained_kg`（保留量）、`gap_kg`（缺口）、`released_kg`（已释放量）、`remaining_kg`（车辆余量）和 `capacity_kg`（现额载）。状态取值 `confirmed`、`partially_confirmed`、`needs_redispatch`、`invalidated`、`suspended`、`withdrawn`、`released`。

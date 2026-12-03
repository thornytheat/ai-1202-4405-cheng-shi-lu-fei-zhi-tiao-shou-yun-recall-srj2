# 城市绿废枝条收运召回的数据处理

- 领域 AI/ML / 搜索与推荐

## 功能模块

| 模块 | 操作 | 对外入口 | 核心文件 | 测试 |
|---|---|---|---|---|
| M1 词典与上下文 | 输入“树枝上门”，查找当前有效叫法“枝条收运”并保留位置。 | lexicon | `src/branchhaul/waste_intake/contracts.py` `src/branchhaul/waste_intake/phrases.py` `src/branchhaul/waste_intake/service.py` | `tests/test_waste_intake.py` |
| M2 目录增量与签发 | 车队派单员隔离坏行，签发或恢复修枝废料上门收运预约相关名册。 | stage、publish、restore | `src/branchhaul/hauler_rotas/contracts.py` `src/branchhaul/hauler_rotas/changes.py` `src/branchhaul/hauler_rotas/service.py` | `tests/test_hauler_rotas.py` |
| M3 准入和限制 | 枝条直径、夹杂树根和装斗方式导向不同车次。窗口与限制版本按请求时刻读取。 | restrictions | `src/branchhaul/load_acceptance/contracts.py` `src/branchhaul/load_acceptance/eligibility.py` `src/branchhaul/load_acceptance/service.py` | `tests/test_load_acceptance.py` |
| M4 候选发现 | 在可见条目上构建倒排表，结合当前业务的第二个候选来源。 | haul | `src/branchhaul/haul_sources/contracts.py` `src/branchhaul/haul_sources/matching.py` `src/branchhaul/haul_sources/service.py` | `tests/test_haul_sources.py` |
| M5 特征兼容 | 按采样和到达双时点读取余载千克，并提供明确的目录兜底。 | observations | `src/branchhaul/truck_payload/contracts.py` `src/branchhaul/truck_payload/history.py` `src/branchhaul/truck_payload/service.py` | `tests/test_truck_payload.py` |
| M6 业务裁决 | 按照目录、匹配证据和实测信号编排符合装车规则的绿废清运车次。 | haul | `src/branchhaul/collection_assignment/contracts.py` `src/branchhaul/collection_assignment/selection.py` `src/branchhaul/collection_assignment/service.py` | `tests/test_collection_assignment.py` |
| M7 签发和回读 | 生成符合装车规则的绿废清运车次的可追溯摘要，根据实时生效版本校验反馈与回读。 | receipt、feedback | `src/branchhaul/dispatch_note/contracts.py` `src/branchhaul/dispatch_note/audit.py` `src/branchhaul/dispatch_note/service.py` | `tests/test_dispatch_note.py` |
| M8 确认占车 | 调度员从推荐车次中选定车次与装车时段，按公斤确认占用并回读已占量与车辆余量。 | booking | `src/branchhaul/pickup_booking/contracts.py` `src/branchhaul/pickup_booking/ledger.py` `src/branchhaul/pickup_booking/service.py` | `tests/test_pickup_booking.py` |

## 边界与回归验证

| 编号 | 场景 | 常见错误 | 处理方式 | 实现 | 用例 |
|---|---|---|---|---|---|
| TRAP-19 | 同一短语有多个词条 | 解析顺序左右最终词 | 显式优先级和稳定平局规则 | `src/branchhaul/waste_intake/service.py` | `tests/test_waste_intake.py::TestGlossary::test_competing_rules_have_deterministic_priority` |
| TRAP-23 | 相邻窗口共用边界 | 边界时刻重复放行 | 按半开区间读取有效窗口 | `src/branchhaul/load_acceptance/eligibility.py` | `tests/test_load_acceptance.py::TestEligibility::test_adjacent_windows_are_half_open` |
| TRAP-26 | 两位审核员准备同一版增量 | 迟到签发覆盖新目录 | 发布时比较目录世代 | `src/branchhaul/hauler_rotas/service.py` | `tests/test_hauler_rotas.py::TestEdition::test_concurrent_review_cannot_overwrite_newer_generation` |
| TRAP-35 | 准入条件过滤全部候选 | 空候选仍计算相关性或回退旧结果 | 掩码后无结果直接返回原因 | `src/branchhaul/haul_sources/service.py` | `tests/test_service_entry.py::TestBusinessEntry::test_rollback_must_not_resurrect_suspended_result` |
| TRAP-42 | 特征已采集但请求时尚未交付 | 事后看到的读数改变历史顺序 | 同时检查采样与接收时刻 | `src/branchhaul/truck_payload/history.py` | `tests/test_truck_payload.py::TestSignal::test_future_and_late_arrival_never_enter_early_decision` |
| TRAP-43 | 可见目录为空或没有相关条目 | 空集上错误打分 | 为全过滤与无召回分别编码 | `src/branchhaul/haul_sources/service.py` | `tests/test_haul_sources.py::TestRecall::test_empty_corpus_and_zero_relevant_terms_are_distinct` |
| TRAP-45 | 混用全角标识、组合重音与符号 | 替换时偏移落在相邻词 | 每个词保留原文位置范围 | `src/branchhaul/waste_intake/phrases.py` | `tests/test_waste_intake.py::TestGlossary::test_original_offsets_with_fullwidth_and_combining_mark` |
| TRAP-50 | 两个通道原始分数尺度不同 | 原始分值较大的路线盖过其他候选 | 按名次融合并用固定输入对账 | `src/branchhaul/haul_sources/matching.py` | `tests/test_haul_sources.py::TestRecall::test_reciprocal_rank_resists_raw_score_scale` |
| TRAP-53 | 无关的长查询和当前请求混跑 | 跨请求状态影响当前分数 | 每个查询用自己的词集合与上下文 | `src/branchhaul/haul_sources/service.py` | `tests/test_haul_sources.py::TestRecall::test_prior_query_does_not_change_scores_for_current_request` |
| TRAP-54 | 更新词典、目录或权限后继续使用旧回执 | 新版本仍返回旧候选或旧证据 | 为索引键和回执绑定上游版本 | `src/branchhaul/dispatch_note/audit.py` | `tests/test_dispatch_note.py::TestReceipt::test_stale_receipt_rejected_even_on_repeat` |
| TRAP-58 | 重叠装车时段各按车辆整额确认 | 每单都从整额另算，超卖同一辆车 | 按「重叠共享额载、不重叠各自整额」计算余量 | `src/branchhaul/pickup_booking/ledger.py` | `tests/test_pickup_booking.py::TestConfirmation::test_overlapping_windows_deduct_from_the_shared_load` |
| TRAP-59 | 同一预约并发重试重复占位 | 重试绕开去重多扣余载 | 以 `booking_id` 与参数指纹判重，重试只回读 | `src/branchhaul/pickup_booking/service.py` | `tests/test_pickup_booking.py::TestConfirmation::test_same_booking_retry_does_not_add_a_second_place` |
| TRAP-60 | 名册或停运变化后继续使用旧占位 | 失效占位仍占用余载，或停运连带清空同单其他车 | 按名册签名与现限制逐行重放，只收回失效行 | `src/branchhaul/pickup_booking/ledger.py` | `tests/test_pickup_booking.py::TestInvalidation::test_roster_rule_change_releases_the_old_place` |
| TRAP-61 | 额载缩小后整单静默失效或静默截断 | 不裁定保留或退回，回读缺保留量、缺口与已释放量 | 由 `resolution` 显式裁定并逐行列明数量 | `src/branchhaul/pickup_booking/ledger.py` | `tests/test_pickup_booking.py::TestShrunkenLoad::test_redispatch_resolution_returns_the_whole_order` |

版本、金额和数量均以响应中的来源数据复核。单候选倒排分数与解析式对账，放大一路分数后名次融合结果须保持稳定。

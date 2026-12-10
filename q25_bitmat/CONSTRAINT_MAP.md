# 约束核对表：q25_bitmat

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 1/2/4/8 字节四种元素宽度及混排、空帧、单元素、非 64 对齐尾块与现状实现逐项一致 | `src/lib.rs:433` `transpose`、`src/lib.rs:339` `process_block::<W>`、`src/lib.rs:328` `transpose64` | `empty_input_and_empty_frame` / `single_element_each_width` / `width_matrix_and_alignment` / `mixed_widths_in_one_stream` / `all_ones_and_padding_bits_are_zero` / `parity_reflects_odd_rows` / `segmentation_invariance`；补充探针 `/tmp/stress.rs` 随机混排 400 条 | `cargo test --release --offline -q` → `test result: ok. 14 passed; 0 failed`；`/tmp/stress` → `random multi-frame streams OK` / `segmentation invariance OK` |
| C2 | 同一份载荷上比现状实现快 20 倍以上 | `src/lib.rs:328` `transpose64` 每 64 元素一次 SWAR 转置；`src/lib.rs:433` 帧循环 | `speedup_over_baseline` | `bench` → `bitmat ratio=54.55x base_ms=11.090 cur_ms=0.203` |
| C3 | 单次调用堆分配次数为 0、分配峰值 0 字节，且不随载荷增长 | 栈上 `[u64;64]` 定长数组，无 `Vec`/`alloc` | `zero_heap_allocation` / `size_matrix` | `test` → `allocs=0 peak=0`（4KB/1MB/4MB 三档）；`bench` → 三档均 `allocs=0 peak=0` |
| C4 | 极大偏置、次正规与近抵消下标量合计与整数精确参照相对误差 ≤1e-12 | `src/lib.rs` 中 `process_block` 内 `kahan`（Neumaier 补偿求和） | `total_precision_on_pathological_values` | `test result: ok`；偏置/次正规/近抵消/单精度次正规/整数极值断言全部通过 |
| C5 | 元素个数超限 / 宽度非法 / 载荷不足 / 保留位非零各返回唯一错误码，不 panic | `read_header` 与 `transpose` 的 40001/40002/40003/40004 分支 | `error_codes_are_fixed_numbers`；`/tmp/stress` 覆盖非法宽度 3/5/6/7/9/15、截断载荷、保留位 | `code_of` 断言 40001–40004；`/tmp/stress` → `error codes + repeat usability OK` |
| C6 | 标记帧与尾部残头按跳过型计数，坏输入之后入口仍可用 | `transpose` 中 `SKIP_MARKER`/`SKIP_TAIL` 计数分支（`markers`/`tails`） | `marker_and_tail_are_skipped` / `error_codes_are_fixed_numbers`（末尾复算）；`/tmp/stress` 尾部残头与坏输入后复算 | `test result: ok`；`/tmp/stress` → `error codes + repeat usability OK` / `marker handling OK` |
| C7 | 8 线程并发结果与单线程一致 | `transpose` 无可变全局状态，全栈本地量 | `concurrent_matches_single` | `test result: ok. 14 passed`（8 线程 × 2 轮与单线程逐项一致） |

## 约定

- 只允许使用标准库，不引入第三方 crate，离线构建。
- 验收命令：`cd q25_bitmat && cargo test --release --offline -q`。
- 指标只认测试与 `bench` 打印的原始输出，不接受口头结论。

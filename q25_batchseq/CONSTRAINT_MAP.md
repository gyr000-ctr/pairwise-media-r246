# 约束核对表：q25_batchseq

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 六类块形态在整块 / 逐字节 / 条目对齐 / 随机 300 组切分下六项输出逐位相同 | `core/core.py` `merge` 片段循环 + `_take`；`carry` 只存未读完块前缀 | `check.py` 第一段（`whole/byte/entry/random 2/9/300`）；另做 3000 组随机切分与只读参照逐位比对 | `python check.py` → `OK batchseq`（六类 × 6 种切分全部通过） |
| C2 | 每个分片只采用轮次最高的一条，旧轮次与重复条目不影响合计 | `core/core.py:118-119`（`if att > pick[sh]: pick[sh] = att`） | `check.py` 第三段（`retry/dup` 连续与条目切分）；`witness.py` 对照 | `case=retry blocks=6 shards=4 n=40 skip={} ms=0.012 sum=26 sq=8` |
| C3 | 与只读参照逐项一致，取值合计与平方合计相对误差 ≤1e-12（含 1e150 与近抵消） | `core/core.py:57-84` `_exact_sum/_exact_total/_exact_mean`（整数精确累加，最后一次舍入） | `check.py` 第四段（`numeric` 1e150/1e300/次正规/近抵消，`whole/byte/random`）；另做 3000 组随机流与 `check.exact` **逐位**比对（mismatch=0） | `case=numeric ... sum=4.9999999999999999e+149 sq=2.2500000000000003e+300`；随机比对 `checked 1753 bitwise mismatches 0` |
| C4 | 七类畸形逐类唯一编号：致命型终止、重复条目按跳过型去重并计数 | `core/core.py:95-122`（40003/40004/40005 即时抛，40006 读完再抛，40007 计数） | `check.py` 第五/六段（每类 × 3 种切分）；另做错误优先级比对 | 见 C7 原始行；`skip stats={40007: 2} result shards=1 n=5 sum=2.0` |
| C5 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB 且不随分片数增长 | `core/core.py:132` `carry`（≤644 字节复用）、`pick` 16×int、去重表按条目而非片段增长 | `check.py` 第八段 `tracemalloc` 峰值 | `mem 4KB len=444 peak_bytes=3159` / `mem 1MB len=524 peak_bytes=2841` / `mem 4MB len=524 peak_bytes=2649`（逐字节切分同为 2887） |
| C6 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每条目耗时上升 ≤10%；8 线程并发一致 | `core/core.py` 全程 `struct.unpack_from` 原地解析、无物化 | `check.py` 第九/十段 `best_pair`/`per_unit_pair`/8 线程 barrier | `perf witness_ms=29.513 core_ms=0.651 ratio=45.4x`；`scale per_entry_small=665.0ns per_entry_big=341.0ns ratio=0.513`；`OK batchseq`（并发段通过） |
| C7 | 错误编号精确匹配且坏输入之后仍可继续 | `core/core.py:97-113` 各 `raise ValueError(code)` | `check.py` 第五段（每类 × 整块/拼接/逐字节）+ 坏块后复算 | `code=40001/40002/40003/40004/40005/40006 ... OK`（18 次）；`fatal code (40006,)` → `after bad: {'shards': 1, 'n': 3, ...}` |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。
- 验收命令：`cd q25_batchseq && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。

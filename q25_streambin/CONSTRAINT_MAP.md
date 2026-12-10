# 约束核对表：q25_streambin

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 三种宽度及混排流在整块 / 逐字节 / 两字节 / 随机 1000 组切分下逐项一致 | `core/core.py:84` `parse`；片内快路径 141-176、残帧补全 97-139 | `check.py` main 第一段（`w1/w2/w4/mixed` × `whole/byte/pairs/random{2,5,23,1000}`） | `cd q25_streambin && python check.py` → `OK streambin`（各 28 组全部 `verify` 通过） |
| C2 | 短流枚举全部两个切点（宽度、填充、长度、采样中间）结果一致 | `core/core.py:98` 残帧前缀最短化、`core/core.py:152` 片头不足帧头时暂存 | `check.py` main 第三段（`tiny` 流 `n=70`，枚举全部 `(i,j)` 切点） | `python check.py` → `OK streambin`（0.9 s 内跑完全部 2556 种切点） |
| C3 | 与只读参照逐项一致：帧头摘要与采样数精确相等，取值合计相对误差 ≤1e-12 | `core/core.py:47` `_account`（逐帧 `math.fsum` + Neumaier 合并；`crc32(帧头8字节)` 异或，见 56/67/68-73） | `check.py` `verify`（对 `exact` 与 `witness` 双重比对）与 `both` | `bench.py`：`case=w1 ... sum=1.1249619581134122e+141 by_width=[24, 0, 0]`；`case=numeric ... sum=4.9999999999999999e+149`；`check.py` 对 12 个公开流 × 全部切分与参照逐位相同 |
| C4 | 尾部残帧按前缀丢弃不报错，已消费字节数与帧计数自报一致 | `core/core.py:169`（`end > n` 时进入暂存，输入结束不结算）；stat 汇总 177-185 | `check.py` main 第六段（`cut ∈ {0,1,2,3,5,11,13,17,len-1,len}` 前缀）与 `both`/资源段的 `st["bytes"]` 断言 | `bench.py`：`case=w1 bytes=2640 ... `；`check.py` 截断段全部 `verify` 通过，`staging` 恒为 0（整块输入）；`python check.py` → `OK streambin` |
| C5 | 4 KB / 1 MB / 4 MB 三档新增内存峰值与暂存峰值 ≤4 KB | `core/core.py:90` 逐片迭代（每片一个 `memoryview`，无整段复制）、`core/core.py:98` 暂存区上界 8+2048、`core/core.py:179` `staging` 峰值上报 | `check.py` main 第七段（`peak_of` + `MEM_MAX=4096`，`bulk/huge` 截断到 4 KB / 1 MB / 4 MB） | `python check.py` → `OK streambin`；独立 `tracemalloc` 实测：`4KB peak 1188`、`1MB peak 1308`、`4MB peak 1308`，`staging ≤ 64` |
| C6 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每字节耗时上升 ≤10%；8 线程并发一致 | `core/core.py:84` 整片 `memoryview` + 片内原地解析 + `_account` 单次走完，每帧仅一次 `fsum` | `check.py` main 第八段（`best_pair` 比值 ≥20，`no_drop` 10 倍规模）与第九段（`threading.Barrier(8)`） | `bench.py`：`bulk bytes=208896 frames=1024 bytes_per_s=203446104`；独立实测：参照 ~75 ms vs 本实现 ~1.04 ms = 72×，`per byte` 9.60→9.77 ns（+1.8%）；8 线程全部一致 |
| C7 | 错误编号精确匹配且坏输入之后仍可继续 | `core/core.py:54/58/60`（40004/40005）、`core/core.py:107/122/126`（残帧 40001/40002/40003）、`core/core.py:151/163/167`（片内 40001/40002/40003）、跳过计数 61-66 与 182-185 | `check.py` main 第五段（14 条畸形 × 整块/逐字节两种投喂 + `坏帧之后复算`） | `python check.py` → `OK streambin`；`skip` 用例 `digest=1574024434 skip={40006: 2, 40007: 1}` |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。
- 验收命令：`cd q25_streambin && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。

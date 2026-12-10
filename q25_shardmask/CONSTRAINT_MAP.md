# 约束核对表：q25_shardmask

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

运行方式（隔离模式，显式注入路径）：

```bash
python3 -I -c "import sys,runpy; sys.path.insert(0,'$PWD'); runpy.run_path('check.py', run_name='__main__')"
python3 -I -c "import sys,runpy; sys.path.insert(0,'$PWD'); runpy.run_path('bench.py', run_name='__main__')"
```

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 八类掩码形态在整块 / 逐字节 / 七字节 / 随机 1000 组切分下四项输出逐位相同 | `core/core.py` `_records()`（跨片重组，L51-76）、`merge()` 两趟扫描（L79-143）：只靠可重复迭代的 `chunks` 流式重组，不缓存任何记录，切分方式不影响状态 | `check.py` main 一（whole/byte/pairs/random×4，8 个 case）、七（9 个截断前缀）；另加全切点比对 | `check.py` → `OK shardmask`；独立压测 `C1 random-split mismatches: 0`、`byte split match: True`、`all cut points identical: OK` |
| C2 | 全局掩码取活跃位并集，只有恰好等于并集的记录才计入合计 | `core/core.py` 第一趟 `global_mask \|= active`（L112）；第二趟 `(mask & _ACTIVE) == global_mask` 才产出取值（L135-140），标记记录在两趟均排除（L109-111、L133-134） | `check.py` main 三（覆盖语义两组）、一（dense/sparse/uniform 等掩码形态）；独立用例 `marker-excluded` | `OK shardmask`；`marker-excluded: {'mask': 7, 'records': 2, 'total': 12.0, 'max_abs': 7.0}`（标记位 999.0 未计入） |
| C3 | 与只读参照逐项一致，取值合计相对误差 ≤1e-12（含 1e150 与近抵消） | `core/core.py` `math.fsum(covered_values())`（L142），生成器流式喂入、正确舍入；空输入短路返回全零（L123-124） | `check.py` main 一/四（同时比对 `exact()` 与 `witness.merge()`）、二（空输入） | `numeric ... total=4.9999999999999999e+149 max=9.9999999999999998e+149`；独立近抵消 `near-cancel total=1 frac=1 diff=0.000e+00`；`empty OK` |
| C4 | 七类畸形逐类唯一编号：致命型终止、标记与残字节按跳过型计数 | `core/core.py` L97-111，顺序 40002→40003→40004→40005→40001（n 自增后判定）→40006 跳过；40007 由 `total_len % 16` 计数（L117-119） | `check.py` main 五（8 个致命构造，整块与逐字节两种喂入）、六（40006/40007 各 1）、八（40001） | `OK shardmask`；独立压测 `precedence (expect 40002): 40002`、`precedence (expect 40003): 40003`、`skip result: True True True {40006: 1, 40007: 1}` |
| C5 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB 且不随规模增长 | `core/core.py` 全程不拼接输入、不建记录/取值列表；`_records()` 仅保留 ≤15 字节 `carry`（L57、L64-75），`fsum` 内部缓冲经实测仅 48 字节 | `check.py` main 九（tracemalloc 三档峰值 + 结果比对） | 实测 `4KB peak new alloc = 1176 bytes`、`1MB peak new alloc = 1240 bytes`、`4MB peak new alloc = 1240 bytes (limit 4096)`；`OK shardmask` |
| C6 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每条耗时上升 ≤10%；8 线程并发一致 | `core/core.py` 单趟仅一次 `Struct.unpack_from` 与位运算（L67、L72），两趟 O(n)、每记录常量工作；`_STATS_LOCK` 保护共享计数（L34、L38、L45） | `check.py` main 十（交错计时 20 倍 + `no_drop` 25 轮）、十一（8 线程 Barrier） | `witness 68.273 ms core 0.542 ms speedup 126.0x`；`per-record 234.0 ns -> 233.9 ns growth -0.02%`；独立压测 `8-thread errors: []`；`OK shardmask` |
| C7 | 错误编号精确匹配且坏输入之后仍可继续 | 同 C4，致命型直接 `raise ValueError(code)`，不污染调用方局部状态；跳过型只累加模块计数（L114-119），入口无残留状态 | `check.py` main 五（错误码断言 + 坏流后 `bulk` 复算）、六（跳过计数后继续汇总） | `OK shardmask`；独立压测 `recover after bad input: True` |

## 约定

- 只允许使用 Python 标准库（`math`、`struct`、`threading`）；不允许引入第三方依赖。
- 验收命令：`python check.py`（桩必须失败、参考实现必须通过）；隔离环境用上方 `-I` 包装命令。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。

## bench 原始输出（`python bench.py` 等价调用）

```
case=single records=1 mask=0x5 cover=1 skip={} ms=0.004 total=1.5 max=1.5
case=dense records=64 mask=0xfffffffffffffff cover=64 skip={} ms=0.020 total=7.6783844627173607 max=3.300308194821385
case=sparse records=96 mask=0xfffffffffffffff cover=0 skip={} ms=0.024 total=0 max=0
case=uniform records=256 mask=0x1f cover=31 skip={} ms=0.059 total=10.092646709375122 max=2.600745112302556
case=marker records=77 mask=0xffff cover=64 skip={40006: 13} ms=0.021 total=64 max=1
case=numeric records=8 mask=0x1 cover=8 skip={} ms=0.004 total=4.9999999999999999e+149 max=9.9999999999999998e+149
bulk records=2048 records_per_s=4104842
done
OK shardmask
```

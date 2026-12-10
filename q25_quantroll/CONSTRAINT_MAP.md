# 约束核对表：q25_quantroll

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

实现只落在 `core/core.py`（`core/__init__.py` 仍为 `from .core import *` 透传，未改
`check.py` / `cases.py` / `bench.py` / `witness.py`）。所有结论均来自下列命令的真实输出；
验收命令 `cd q25_quantroll && python check.py` 连续三次退出码 0，末行 `OK quantroll`。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 六类样本流（tiny/boundary/jitter/burst/gaps/markers）在整块 / 逐字节 / 样本对齐 / 随机 2、5、23、1000 切分下六项输出逐位相同；同数据任意切分六项逐位一致 | 残帧跨片重组 `core/core.py:110-133`；记录按序解析 `core/core.py:135-138`；有序 Shewchuk 累加 `core/core.py:60-80,166,183,193`；窗口单调切换即结算 `core/core.py:168-191` | `check.py:199-209`（第一节，含 `random,1000`）；`check.py:212-225`（第二、三节：重复重放 + tiny 全量 `(i,j)` 双切点枚举）；`check.py:270-272`（第七节截断） | `python check.py` → `EXIT=0`，末行 `OK quantroll`（连续 run1/run2/run3 均如此，日志 `/tmp/qr_inspect/check_run1.log`、`check_run2.log`、`check_run3.log`）。补充差分脚本对 9 个公开 case × 6 种子 × 7 切分并与 `check.exact` 及 `witness.rollup` 做**浮点 bit 级**比对：`section1a done, fails: 0` / `section1b done, fails: 0` / `section2 done, fails: 0` / `section3 done, fails: 0` |
| C2 | 边界归属只按 tick 所属窗口（`tick >> 12`）判定；短流枚举全部两个切点结果一致；空窗口不计 | `w = tick >> _WINDOW_SHIFT` `core/core.py:168`；窗口状态 `cur_w/cur_cnt/cur_wt/win_p` `core/core.py:104-108`；切换/收尾结算 `core/core.py:169-191`；空输入 `cur_cnt==0` 不产生窗口、`best=None→0.0` `core/core.py:186,199` | `check.py:219-225`（tiny seed19，`n=48` 字节，枚举 `(i,j)` 共 49×50/2 组三片段）；`check.py:271` cut=0/1/8/15 全残 | 同上 `OK quantroll`；差分脚本 `section2 done, fails: 0`（另对 seed 1/7/19/42 全切点枚举） |
| C3 | 与只读参照逐项一致；`total`/`max_window` 相对误差 ≤1e-12；窗口序再相加=总合计（参照内部不变量）；病态取值与高精度参照差 ≤1e-12 | Shewchuk 误差无关部分和 `_shew_add` `core/core.py:60-80`，结算 `math.fsum(partials)` `core/core.py:172,187,193`（与 witness 的 `math.fsum` 同输入序列→正确舍入结果逐位相同）；整数权重/计数直接累加 `core/core.py:164-165,181-182`；摘要 `zlib.crc32(struct.pack("<IIQ",w,cnt,wwt))` 异或 `core/core.py:174,189` | `check.py:158-170`（`verify` 容差 `REL=1e-12`）；`check.py:187-195`（`both` 同时对 `exact` 与 `witness`）；`check.py:228-231`（numeric/padded/uniform × whole/byte/record）；`check.py:104-155`（第二条参照 `exact`，含窗口合并不变量自检） | `python -u /tmp/qr_inspect/evidence.py` 原始行：`[C3] numeric: core.total=5e+149 highprec=5e+149 absdiff=0.000e+00 rel=0.000e+00`；`[C3] nearcancel: core=0.0 fsumref=0.0 highprec=0.0 core_vs_hp_rel=0.000e+00`（高精度参照为 `fractions.Fraction` 逐位求和）。差分脚本对全部公开流与 40 组随机病态流（1e150/±1e150/5e149/1e16/次正规/近抵消）bit 级比对 witness：`section5 done (witness adv 22), fails: 0`；独立差分总复跑（含 C1-C8 全部章节）末行 `==== TOTAL FAILS: 0 ====`、脚本退出码 0（日志 `/tmp/qr_inspect/diff_clean2.log`） |
| C4 | 七类畸形各返回唯一编号 40001..40007；40001-40004 致命型终止；40005-40007 跳过型整条丢弃并计入跳过计数 | 判定严格按编号升序、与两条参照同序：40001 `kind>=2` `core/core.py:141-142`；40002 保留字节 `core/core.py:143-144`；40003 NaN/±Inf `core/core.py:145-146`；40004 `tick<last_tick`（`last_tick` 只在计入分支推进）`core/core.py:147-148,163`；40005 `tick>=2^31` `core/core.py:149-152`；40006 `wt==0` `core/core.py:153-156`；40007 `kind==1` `core/core.py:157-160`；计数写模块 `_STATS["skip"]`（带锁）`core/core.py:40-44,150-160`；`reset_stats/stats` `core/core.py:46-57` | `check.py:233-255`（八组畸形 × 整块与逐字节两种喂法，断言 `ValueError.args[0]==code`）；`check.py:257-267`（三类跳过各 1）；`check.py:193-195`（每次 `both` 后 skip 计数与 `exact` 一致） | `python -u /tmp/qr_inspect/final_evidence.py` 原始行：`code 40001: raised ValueError(40001) -> OK` … `code 40004 … -> OK`；`stats={'calls': 1, 'skip': {40007: 1, 40006: 1, 40005: 1}}`；`python check.py` 三次 `OK quantroll`（第五节全过）。组合触发（如 `kind=1 且 weight=0`）按升序取小号，与 `check.exact` 计数逐键一致：`exact combo skip: {40006: 2, 40005: 1}` == `mine combo skip: {40006: 2, 40005: 1}` |
| C5 | 4 KB / 1 MB / 4 MB 三档单次调用新增内存峰值 ≤4 KB 且不随规模增长 | 不拼接全量片段；每片零拷贝按偏移解析，跨片残帧仅拼 16 字节 `core/core.py:116-133`；所有聚合状态为标量 + 当前窗口/全局各一条 Shewchuk 短部分和表（部分和条数与样本数无关）`core/core.py:96-108`；窗口摘要结算后即释放 `win_p=[]` `core/core.py:177` | `check.py:274-282`（`peak_of` 用 `tracemalloc`，阈值 `MEM_MAX=4096`，三档后立即 `verify`） | `python -u /tmp/qr_inspect/evidence.py`（复用 `check.peak_of`）：`[C5] 4KB: len=4096 peak_new=824 B limit=4096 pass=True`；`[C5] 1MB: len=32768 peak_new=664 B …`（注：check 的 mid 取 `cases.stream("uniform",4)[:1<<20]`，该 case 仅 32768 B，切片上限 1 MiB）；`[C5] 4MB: len=4194304 peak_new=680 B pass=True`。补测真实 1 MiB：`[C5] exact-1MiB len=1048576 records=65536 peak_new=744 B pass=True`；4 MB 每记录一个窗口（262144 窗口）：`[C5-extra] … windows=262144 peak_new=785 B pass=True`；4 MB 中点切两片（片段在追踪窗口外构造）：`MEM 4MB-split2 peak= 873 B OK`、生成器喂法 `peak=1209 B OK` |
| C6 | 吞吐 ≥ 只读参照 20 倍；规模放大 10 倍每样本耗时涨幅 ≤10%；8 线程并发一致 | 单趟 O(n)、每记录一次 `struct.Struct.unpack_from` + 紧凑判定；热路径无函数调用/无全量物化；模块级仅一个统计锁且只在计数时短持有 `core/core.py:85-94,135-160` | `check.py:284-303`（第九节：`best_pair(reps=3)` 交错计时比倍数；`per_unit_pair(reps=25)` + `no_drop` 1024→10240）；`check.py:305-333`（第十节：`Barrier(8)`，每线程 2 轮 × 4 文档 × 随机切分，失败收集后 `fail`） | `python -u /tmp/qr_inspect/evidence.py`（直接调用 `check.best_pair`/`check.per_unit_pair`）：`[C6] perf1024: witness_best=17.774 ms core_best=0.433 ms ratio=41.02x threshold=20.0 pass=True`；`[C6] scale: 397.6 ns/sample (1024) -> 399.8 ns/sample (10240), growth=+0.57% limit=+10% pass=True`。差分脚本自测（`/tmp/qr_inspect/diff_clean2.log`）：`PERF perf1024 witness=17.833ms mine=0.418ms ratio=42.7x`、`SCALE per-sample small=388.9ns big=388.0ns growth=-0.23%`、4 MB/262144 记录 `107.0 ms -> 2,450,567 rec/s`；`python check.py` 第十节通过（三次运行均 `OK quantroll`），差分脚本 `section8 done, fails: 0` |
| C7 | 错误编号精确匹配且坏输入之后入口仍可继续 | 解析状态全部为 `rollup` 局部变量，异常即栈展开、无全局解析状态残留；模块全局只有 `_STATS` 计数器 `core/core.py:38-57,83-108`；坏流后新调用从 `tail=b""; last_tick=-1` 重新开始 | `check.py:245-255`（坏样本两种喂法断言编号后，紧接 `verify(run(cases.split(good,"byte")), exact([good]), "坏样本之后复算")`）；`check.py:332-333`（并发后对四份文档 record 切分复算） | `python -u /tmp/qr_inspect/final_evidence.py`：`[C7] recovery after bad input: samples=400 windows=10 total=-0.01507223290706989`（与 `check.exact([burst5])` 一致，check 第五节内 `verify` 通过）；三次 `python check.py` 退出码 0。并发：`check.py` 第十节 8 线程无 `errors`，否则 `fail("并发不一致: …")`；三次验收均到达 `OK quantroll` |

## 复现实验命令

```bash
cd /home/gyr/feedback/uid80289/q25_quantroll
python check.py        # 官方验收：功能/不变量/精度/资源/边界/性能/并发/工具链，期望末行 OK quantroll、退出码 0
python bench.py        # 只看指标（六流 + long 吞吐），本次原始输出见下
```

`python bench.py` 本次原始输出（`/tmp/qr_inspect/bench.log`）：

```
case=uniform samples=2048 counted=2048 windows=251 weight=4095 skip={} ms=1.327 total=33.307049674769551
case=boundary samples=334 counted=334 windows=300 weight=988 skip={} ms=0.174 total=14
case=jitter samples=800 counted=800 windows=161 weight=1280 skip={} ms=0.539 total=14.750892038214474
case=burst samples=400 counted=400 windows=10 weight=799 skip={} ms=0.278 total=41.47401130513294
case=gaps samples=96 counted=96 windows=96 weight=96 skip={} ms=0.054 total=-4.5488175043551573
case=markers samples=320 counted=240 windows=3 weight=240 skip={40007: 80} ms=0.127 total=2.6767904833122675
long samples=8192 samples_per_s=1476091
done
```

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖（实现仅用 `math`/`struct`/`threading`/`zlib`）。
- 验收命令：`cd q25_quantroll && python check.py`（桩必须失败、参考实现必须通过；
  本组件已三次运行通过，输出 `OK quantroll`）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。
- `witness.py` 为 marshal+base64 打包的只读字节码，未修改；其 `rollup` 算法已通过
  反汇编核对（字节拼接→16 字节定长记录→同序判定→`math.fsum` 归集→
  `crc32(_PACK(w,cnt,wwt))` 异或→窗口最大值），本实现的判定顺序、归集顺序与
  舍入路径与其及 `check.exact` 完全对齐。

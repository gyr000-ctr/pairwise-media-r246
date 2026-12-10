
"""公开检查：功能 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条参照同时比对。"""
import math
import struct
import threading

import cases
import core
import witness

"""公开检查公共部分：指标阈值、交错计时与峰值观测。"""
import gc
import sys
import time
import tracemalloc

REL = 1e-12
MEM_MAX = 4096
ACCEL = 20.0
DROP = 0.10


def fail(msg):
    print("FAIL %s" % msg)
    sys.exit(1)


def best_pair(a, b, reps=3):
    """参照实现与当前实现交错计时，各取最小值，抵消机器抖动。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            a()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            b()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta, tb
    finally:
        gc.enable()


def per_unit_pair(small, big, n_small, n_big, reps=9):
    """大小两档交错计时并各取最小值，返回每个单位的耗时（秒）。"""
    gc.disable()
    try:
        ta = float("inf")
        tb = float("inf")
        for _ in range(reps):
            t0 = time.perf_counter()
            small()
            dt = time.perf_counter() - t0
            if dt < ta:
                ta = dt
            t0 = time.perf_counter()
            big()
            dt = time.perf_counter() - t0
            if dt < tb:
                tb = dt
        return ta / n_small, tb / n_big
    finally:
        gc.enable()


def peak_of(fn):
    tracemalloc.start()
    tracemalloc.reset_peak()
    r = fn()
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return r, peak


def no_drop(measure, unit="每单位", tries=4):
    best = None
    for _ in range(tries):
        t_small, t_big = measure()
        if best is None or t_big / t_small < best[1] / best[0]:
            best = (t_small, t_big)
        if t_big <= (1.0 + DROP) * t_small:
            return
    t_small, t_big = best
    fail("规模放大 10 倍后%s耗时从 %.1f ns 涨到 %.1f ns（超过 %.0f%%）"
         % (unit, t_small * 1e9, t_big * 1e9, DROP * 100))


ACTIVE = (1 << 60) - 1
SENT = 1 << 63
RESV = 3 << 60
MARK = 1 << 62
_INF = float("inf")


def exact(chunks):
    """第二条参照：整段摊平后先求并集再挑覆盖记录（与只读参照的重扫算法不同）。"""
    raw = b"".join(chunks)
    cut = len(raw) - (len(raw) % 16)
    recs = []
    skip = {}
    n = 0
    for o in range(0, cut, 16):
        mask = int.from_bytes(raw[o:o + 8], "little")
        val = struct.unpack_from("<d", raw, o + 8)[0]
        if not mask & SENT:
            raise ValueError(40002)
        if mask & RESV:
            raise ValueError(40003)
        if val != val or val == _INF or val == -_INF:
            raise ValueError(40004)
        if not mask & ACTIVE:
            raise ValueError(40005)
        n += 1
        if n > 262144:
            raise ValueError(40001)
        if mask & MARK:
            skip[40006] = skip.get(40006, 0) + 1
            continue
        recs.append((mask & ACTIVE, val))
    if len(raw) % 16:
        skip[40007] = skip.get(40007, 0) + 1
    g = 0
    for m, _v in recs:
        g |= m
    vals = [v for m, v in recs if m == g]
    return {"mask": g, "records": len(vals), "total": math.fsum(vals),
            "max_abs": max((abs(v) for v in vals), default=0.0), "skip": skip}


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("mask", "records"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    for k in ("total", "max_abs"):
        try:
            g = float(got.get(k))
        except (TypeError, ValueError):
            fail("%s %s 不是数值" % (tag, k))
        if abs(g - exp[k]) > REL * max(abs(exp[k]), 1e-300):
            fail("%s %s=%r 期望 %r" % (tag, k, g, exp[k]))


def run(parts, tally=False):
    if tally:
        core.reset_stats()
    got = core.merge(parts)
    return got


def both(raw, parts, tag):
    exp = exact([raw])
    core.reset_stats()
    got = run(parts)
    verify(got, exp, tag + "/整段重算")
    verify(got, witness.merge(parts), tag + "/只读参照")
    st = core.stats()
    if st.get("skip") != {k: v for k, v in exp["skip"].items() if v}:
        fail("%s 跳过计数 %r 期望 %r" % (tag, st.get("skip"), exp["skip"]))


def main():
    # 一、功能：八类掩码形态 × 任意切分（整块 / 逐字节 / 七字节 / 随机千组）
    for case in ("single", "dense", "sparse", "uniform", "marker", "numeric",
                 "tiny", "tail"):
        raw = cases.stream(case, 7)
        exp = exact([raw])
        for mode, k in (("whole", 0), ("byte", 0), ("pairs", 0), ("random", 2),
                        ("random", 5), ("random", 23), ("random", 1000)):
            parts = cases.split(raw, mode, seed=k, k=k)
            got = run(parts)
            verify(got, exp, "%s/%s%d" % (case, mode, k))
        verify(witness.merge(cases.split(raw, "whole")), exp, case + "/只读参照")

    # 二、空输入与零长片段
    for parts in ([b""], [b"", b""]):
        verify(run(parts), {"mask": 0, "records": 0, "total": 0.0, "max_abs": 0.0},
               "空输入")

    # 三、覆盖语义：并集随记录扩大，只有恰好等于并集的记录计入
    one = cases.rec(SENT | 0b001, 1.0)
    two = cases.rec(SENT | 0b011, 2.0)
    four = cases.rec(SENT | 0b111, 4.0)
    got = core.merge([one + two + four + one])
    if got["mask"] != 0b111 or got["records"] != 1 or abs(got["total"] - 4.0) > 1e-12:
        fail("覆盖语义不对：%r" % (got,))
    got = core.merge([four + one])
    if got["records"] != 1 or abs(got["total"] - 4.0) > 1e-12:
        fail("并集后再筛不对：%r" % (got,))

    # 四、精度：1e150 尺度混排、1e16 近抵消、次正规
    for case in ("numeric",):
        raw = cases.stream(case, 9)
        for mode in ("whole", "byte", "random"):
            both(raw, cases.split(raw, mode, seed=3, k=4), case + "/" + mode)

    # 五、边界与畸形：逐类唯一错误编号，坏流之后仍可继续
    good = cases.stream("bulk", 5)
    bad = [
        (40002, cases.rec(0, 1.0)),
        (40002, cases.rec(SENT ^ SENT, 1.0)),
        (40003, cases.rec(SENT | RESV, 1.0)),
        (40003, cases.rec(SENT | (1 << 61), 1.0)),
        (40004, cases.rec(SENT | 1, float("nan"))),
        (40004, cases.rec(SENT | 1, float("inf"))),
        (40004, cases.rec(SENT | 1, float("-inf"))),
        (40005, cases.rec(SENT, 1.0)),
    ]
    for code, chunk in bad:
        for parts in ([chunk], [chunk[i:i + 1] for i in range(len(chunk))]):
            try:
                core.merge(parts)
                fail("畸形记录 %d 未报错" % code)
            except ValueError as e:
                if not e.args or e.args[0] != code:
                    fail("畸形记录错误码 %r 期望 %d" % (e.args[:1], code))
            except Exception as e:  # noqa: BLE001
                fail("畸形记录抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    verify(run([good]), exact([good]), "坏记录之后复算")

    # 六、跳过型：标记记录与尾部残字节各计一次，坏输入之后入口仍可用
    core.reset_stats()
    chunk = (cases.rec(SENT | 0b11, 1.0) + cases.rec(SENT | MARK | 0b111, 9.0)
             + cases.rec(SENT | 0b11, 2.0) + b"\x00\x01")
    got = run([chunk])
    st = core.stats()
    if got["mask"] != 0b11 or got["records"] != 2 or abs(got["total"] - 3.0) > 1e-12:
        fail("跳过型记录汇总不对：%r" % (got,))
    if st.get("skip") != {40006: 1, 40007: 1}:
        fail("跳过型计数 %r 期望各 1" % (st.get("skip"),))

    # 七、尾部截断：任意前缀只丢尾部残字节
    raw = cases.stream("numeric", 21)
    for cut in (0, 1, 7, 8, 15, 16, 17, len(raw) - 1, len(raw)):
        verify(run([raw[:cut]]), exact([raw[:cut]]), "截断%d" % cut)

    # 八、记录数上限：超过 262144 条即终止
    over = cases.rec(SENT | 1, 0.5) * 262145
    try:
        core.merge([over])
        fail("记录数超限未报错")
    except ValueError as e:
        if not e.args or e.args[0] != 40001:
            fail("记录数超限错误码 %r 期望 40001" % (e.args[:1],))

    # 九、资源：4 KB / 1 MB / 4 MB 三档，新增内存峰值与规模无关
    huge = cases.stream("huge", 4)
    for name, blob in (("4KB", cases.stream("bulk", 3)[:4096]),
                       ("1MB", huge[:1 << 20]), ("4MB", huge[:4 << 20])):
        got, peak = peak_of(lambda: core.merge([blob]))
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        verify(got, exact([blob]), "资源/" + name)

    # 十、性能：与只读参照比吞吐，且规模放大 10 倍后每条耗时涨幅 ≤10%
    perf = cases.stream("bulk", 12)
    exp = exact([perf])
    tb, tn = best_pair(lambda: witness.merge([perf]), lambda: core.merge([perf]))
    verify(core.merge([perf]), exp, "性能档")
    verify(core.merge([perf]), witness.merge([perf]), "性能档/只读参照")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.3f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    s1 = cases.rec(SENT | 0x3F, 0.5) * 1024
    s10 = cases.rec(SENT | 0x3F, 0.5) * 10240
    core.merge([s1])
    core.merge([s10])

    def again():
        return per_unit_pair(lambda: core.merge([s1]),
                             lambda: core.merge([s10]), 1024, 10240, reps=25)

    no_drop(again, "每条")

    # 十一、稳定性：8 线程并发结果与单线程一致
    docs = []
    for case in ("dense", "sparse", "uniform", "marker"):
        raw = cases.stream(case, 41)
        docs.append((raw, exact([raw])))
    errors = []
    barrier = threading.Barrier(8)

    def work(k):
        try:
            barrier.wait()
            for r in range(2):
                raw, exp = docs[(k + r) % len(docs)]
                verify(run(cases.split(raw, "random", seed=k + 1, k=7)), exp,
                       "并发%d" % k)
        except SystemExit:
            errors.append("线程 %d 断言失败" % k)
        except Exception as e:  # noqa: BLE001
            errors.append("线程 %d 抛 %r" % (k, e))

    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        fail("并发不一致: " + errors[0])
    for raw, exp in docs:
        verify(run(cases.split(raw, "byte")), exp, "并发后复算")

    # 十二、工具链
    import bench
    bench.main()
    print("OK shardmask")
    sys.exit(0)


if __name__ == "__main__":
    main()

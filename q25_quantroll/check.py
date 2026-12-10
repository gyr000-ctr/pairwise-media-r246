
"""公开检查：不变量 / 精度 / 资源 / 边界 / 性能 / 稳定性，与两条参照同时比对。"""
import math
import struct
import threading
import zlib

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


WINDOW = 1 << 12
_PACK = struct.Struct("<IIQ").pack
_INF = float("inf")


def unpack_u32(raw, o):
    return raw[o] | (raw[o + 1] << 8) | (raw[o + 2] << 16) | (raw[o + 3] << 24)


def exact(chunks):
    """第二条参照：整段摊平后按窗口归集（与只读参照的逐条重算算法不同）。"""
    raw = b"".join(chunks)
    cut = len(raw) - (len(raw) % 16)
    per = {}
    skip = {}
    last = -1
    weight = 0
    samples = 0
    for o in range(0, cut, 16):
        tick = unpack_u32(raw, o)
        kind = raw[o + 4]
        if kind >= 2:
            raise ValueError(40001)
        if raw[o + 5]:
            raise ValueError(40002)
        val = struct.unpack_from("<d", raw, o + 8)[0]
        if val != val or val == _INF or val == -_INF:
            raise ValueError(40003)
        if tick < last:
            raise ValueError(40004)
        wt = raw[o + 6] | (raw[o + 7] << 8)
        if tick >= 0x80000000:
            skip[40005] = skip.get(40005, 0) + 1
            continue
        if not wt:
            skip[40006] = skip.get(40006, 0) + 1
            continue
        if kind:
            skip[40007] = skip.get(40007, 0) + 1
            continue
        last = tick
        samples += 1
        weight += wt
        per.setdefault(tick >> 12, []).append((wt, val))
    total = math.fsum(v for w in sorted(per) for _wt, v in per[w])
    wsum = math.fsum(math.fsum(v for _wt, v in per[w]) for w in sorted(per))
    abss = math.fsum(abs(v) for w in per for _wt, v in per[w])
    if abs(wsum - total) > REL * max(abss, 1e-300):
        fail("窗口合并不变量不成立：窗口合计 %.17g 与总合计 %.17g" % (wsum, total))
    digest = 0
    best = None
    for w in per:
        cnt = len(per[w])
        wwt = sum(x[0] for x in per[w])
        digest ^= zlib.crc32(_PACK(w, cnt, wwt))
        x = math.fsum(v for _wt, v in per[w])
        if best is None or x > best:
            best = x
    return {"windows": len(per), "samples": samples, "weight": weight,
            "total": total, "max_window": 0.0 if best is None else best,
            "digest": digest & 0xFFFFFFFF, "skip": skip}


def verify(got, exp, tag):
    if not isinstance(got, dict):
        fail("%s 返回值不是字典" % tag)
    for k in ("windows", "samples", "weight", "digest"):
        if got.get(k) != exp[k]:
            fail("%s %s=%r 期望 %r" % (tag, k, got.get(k), exp[k]))
    for k in ("total", "max_window"):
        try:
            g = float(got.get(k))
        except (TypeError, ValueError):
            fail("%s %s 不是数值" % (tag, k))
        if abs(g - exp[k]) > REL * max(abs(exp[k]), 1e-300):
            fail("%s %s=%r 期望 %r" % (tag, k, g, exp[k]))


def run(parts):
    pulled = {"n": 0}

    def feed():
        for p in parts:
            pulled["n"] += 1
            yield p

    got = core.rollup(feed())
    if parts and pulled["n"] != len(parts):
        fail("片段消费次数不对")
    return got


def both(raw, parts, tag):
    exp = exact([raw])
    core.reset_stats()
    got = run(parts)
    verify(got, exp, tag + "/整段重算")
    verify(got, witness.rollup(parts), tag + "/只读参照")
    st = core.stats()
    if st.get("skip") != {k: v for k, v in exp["skip"].items() if v}:
        fail("%s 跳过计数 %r 期望 %r" % (tag, st.get("skip"), exp["skip"]))


def main():
    # 一、边界与不变量：六类样本流 × 任意切分（整块 / 逐字节 / 样本对齐 / 随机千组）
    for case in ("tiny", "boundary", "jitter", "burst", "gaps", "markers"):
        raw, _k = cases.stream(case, 7)
        exp = exact([raw])
        for mode, k in (("whole", 0), ("byte", 0), ("record", 0), ("random", 2),
                        ("random", 5), ("random", 23), ("random", 1000)):
            parts = cases.split(raw, mode, seed=k, k=k)
            got = run(parts)
            verify(got, exp, "%s/%s%d" % (case, mode, k))
            verify(got, witness.rollup(cases.split(raw, mode, seed=k, k=k)),
                   "%s/%s%d" % (case, mode, k))

    # 二、窗口归属：同一批样本重复重放与整体重算一致，空窗口不计
    for case in ("boundary", "jitter", "gaps"):
        raw, _k = cases.stream(case, 13)
        exp = exact([raw])
        for _ in range(2):
            verify(run(cases.split(raw, "whole")), exp, case + "/连续")
        verify(run(cases.split(raw, "byte")), exp, case + "/逐字节")

    # 三、任意切分等价：短流枚举全部两个切点
    raw, _k = cases.stream("tiny", 19)
    exp = exact([raw])
    n = len(raw)
    for i in range(n + 1):
        for j in range(i, n + 1):
            verify(run([raw[:i], raw[i:j], raw[j:]]), exp, "切点(%d,%d)" % (i, j))

    # 四、精度：1e150 尺度混排、1e16 近抵消、次正规
    for case in ("numeric", "padded", "uniform"):
        raw, _k = cases.stream(case, 9)
        for mode in ("whole", "byte", "record"):
            both(raw, cases.split(raw, mode), case + "/" + mode)

    # 五、边界与畸形：逐类唯一错误编号，坏流之后仍可继续
    good = cases.stream("burst", 5)[0]
    bad = [
        (40001, cases.sample(0, 1.0, kind=2)),
        (40001, cases.sample(0, 1.0, kind=9)),
        (40002, cases.sample(0, 1.0, flags=1)),
        (40003, cases.sample(0, float("nan"))),
        (40003, cases.sample(0, float("inf"))),
        (40003, cases.sample(0, float("-inf"))),
        (40004, cases.sample(100) + cases.sample(99)),
        (40004, cases.sample((1 << 12) + 5) + cases.sample(3)),
    ]
    for code, chunk in bad:
        for parts in ([chunk], [chunk[i:i + 1] for i in range(len(chunk))]):
            try:
                core.rollup(parts)
                fail("畸形样本 %d 未报错" % code)
            except ValueError as e:
                if not e.args or e.args[0] != code:
                    fail("畸形样本错误码 %r 期望 %d" % (e.args[:1], code))
            except Exception as e:  # noqa: BLE001
                fail("畸形样本抛了 %r 期望 ValueError(%d)" % (type(e).__name__, code))
    verify(run(cases.split(good, "byte")), exact([good]), "坏样本之后复算")

    # 六、跳过型：标记样本、零权重、超界 tick 逐类计数
    core.reset_stats()
    chunk = (cases.sample(5, 1.0) + cases.sample(9, 2.0, kind=1)
             + cases.sample(11, 3.0, weight=0) + cases.sample((1 << 31) + 7, 4.0)
             + cases.sample(13, 5.0))
    got = run([chunk])
    st = core.stats()
    if got["samples"] != 2 or abs(got["total"] - 6.0) > 1e-12:
        fail("跳过型样本汇总不对：%r" % (got,))
    if st.get("skip") != {40005: 1, 40006: 1, 40007: 1}:
        fail("跳过型计数 %r 期望各 1" % (st.get("skip"),))

    # 七、尾部截断：任意前缀只丢尾部残字节
    raw, _k = cases.stream("numeric", 21)
    for cut in (0, 1, 8, 15, 16, 17, len(raw) - 1, len(raw)):
        verify(run([raw[:cut]]), exact([raw[:cut]]), "截断%d" % cut)

    # 八、资源：4 KB / 1 MB / 4 MB 三档，新增内存峰值与规模无关
    small = cases.stream("burst", 3)[0][:4096]
    mid = cases.stream("uniform", 4)[0][:1 << 20]
    big = cases.stream("huge", 5)[0][:4 << 20]
    for name, blob in (("4KB", small), ("1MB", mid), ("4MB", big)):
        got, peak = peak_of(lambda: core.rollup([blob]))
        if peak > MEM_MAX:
            fail("%s 单次调用新增内存峰值 %d 字节超过 %d" % (name, peak, MEM_MAX))
        verify(got, exact([blob]), "资源/" + name)

    # 九、性能：与只读参照比吞吐，且规模放大 10 倍后每样本耗时涨幅 ≤10%
    perf = b"".join(cases.sample(k * 8 + 1, 0.5) for k in range(1024))
    tb, tn = best_pair(lambda: witness.rollup([perf]), lambda: core.rollup([perf]))
    verify(core.rollup([perf]), exact([perf]), "性能档")
    verify(core.rollup([perf]), witness.rollup([perf]), "性能档/只读参照")
    ratio = tb / max(tn, 1e-9)
    if ratio < ACCEL:
        fail("吞吐只有只读参照的 %.2f 倍（参照 %.3f ms，当前 %.3f ms）"
             % (ratio, tb * 1e3, tn * 1e3))
    s1 = b"".join(cases.sample(k * 4 + 1, 0.5) for k in range(1024))
    s10 = b"".join(cases.sample(k * 4 + 1, 0.5) for k in range(10240))
    core.rollup([s1])
    core.rollup([s10])

    def again():
        return per_unit_pair(lambda: core.rollup([s1]),
                             lambda: core.rollup([s10]),
                             len(s1) // 16, len(s10) // 16, reps=25)

    no_drop(again, "每样本")

    # 十、稳定性：8 线程并发结果与单线程一致，并发后复算一致
    docs = []
    for case in ("boundary", "jitter", "markers", "numeric"):
        raw, _k = cases.stream(case, 41)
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
        verify(run(cases.split(raw, "record")), exp, "并发后复算")

    # 十一、工具链
    import bench
    bench.main()
    print("OK quantroll")
    sys.exit(0)


if __name__ == "__main__":
    main()

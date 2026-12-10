
"""分片统计块的对齐合并（现象：重传的旧轮次与重复块混在一起，各块直接相加就与
整体对不上，跨块拼接处还会整块丢失）。

一个块是 [载荷字节数 u32 LE][载荷]；载荷由若干 40 字节条目组成，条目布局是
[分片号 u32 LE][轮次 u32 LE][样本数 u32 LE][保留 u32 LE][合计 f64 LE]
[平方合计 f64 LE][绝对值上界 f64 LE]。每个分片只采用轮次最高的那一条，旧轮次忽略。
返回 {"shards", "n", "sum", "mean", "sumsq", "max_abs"}：采用的分片数、样本总数、
取值合计、加权均值（空输入取 0.0）、平方合计、绝对值上界。
错误码：40001 载荷字节数超过 640、40002 载荷字节数不是 40 的倍数、40003 条目保留
字段非零、40004 分片号超出 0..15、40005 取值含 NaN 或无穷、40006 同一分片同一轮次
重复且内容不一致为致命型；40007 同一分片同一轮次重复且内容一致为跳过型，整条丢弃
不抛错。同一分片命中多条时按编号从小到大取第一条。输入结束时不足一个块的尾部字节
直接丢弃，不报错。

实现要点：
- 流式状态机只缓存"当前未读完的块"的前缀（最多 4+640 字节），与片段大小、片段数
  无关；完整块直接在原片段对象上 unpack_from，不复制、不物化整段字节。
- 精简状态：每个分片只记当前轮次最高的轮次号（16 个 int），内容只在去重表里存一份；
  去重表按 (分片号, 轮次) 记录首次出现内容，用于区分跳过型与致命型。
- 校验顺序：结构错误 40001..40005 随条目顺序即时抛出；内容不一致的重复（40006）
  读完整个输入后再抛，于是尾部残块不会掩盖致命错误（与只读参照一致）。
- 精确求和：被采用的 ≤16 条目标量以精确整数（或整数对）累加，最后只做一次正确
  舍入的除法/转换；取值合计、平方合计、加权均值都与"精确有理求和再转回"逐位一致。
- 线程安全：全部状态是调用内局部变量，模块级只有计数器；8 线程并发结果一致。
"""

import math  # noqa: F401  (文档性；精确求和走整数路径)
import struct

_U32 = struct.Struct("<I")
_ENTRY = struct.Struct("<IIIIddd")
_CONTENT = struct.Struct("<Iddd")
_SHARDS = 16
_MAXPAY = 640
_MAXDBL = 1.7976931348623157e308

_STATS = {"calls": 0, "skip": {}}


def reset_stats():
    _STATS["calls"] = 0
    _STATS["skip"] = {}


def stats():
    """返回本模块计数器：调用次数与跳过型编号各自的条数。"""
    d = dict(_STATS)
    d["skip"] = dict(_STATS["skip"])
    return d


def _nonfinite(x):
    # NaN 与 ±inf 都判为 40005；直接比较省去一次函数调用与额外分配。
    return x != x or x > _MAXDBL or x < -_MAXDBL


def _exact_sum(values):
    """把若干有限 double 的精确和表示成整数对 (acc, k)，即 acc / 2^k。

    double 都是有理数 n / 2^k；求和时统一到最大 k，全程整数运算，不丢位。
    返回 (acc, k) 后一次正确舍入转换为 float，与"精确有理和再转回"逐位一致。
    """
    acc = 0
    k = 0
    for v in values:
        n, d = v.as_integer_ratio()
        e = d.bit_length() - 1
        if e > k:
            acc <<= e - k
            k = e
        else:
            n <<= k - e
        acc += n
    return acc, k


def _exact_total(values):
    acc, k = _exact_sum(values)
    return acc / (1 << k)


def _exact_mean(values, count):
    acc, k = _exact_sum(values)
    return acc / ((1 << k) * count)


def _take(data, off, end, seen, pick, st):
    """按条目编号顺序校验并归集一个完整块的载荷。"""
    unpack = _ENTRY.unpack_from
    pack = _CONTENT.pack
    skip = st[0]
    fatal = st[1]
    while off < end:
        sh, att, c, res, s, sq, mx = unpack(data, off)
        if res:
            raise ValueError(40003)
        if sh >= _SHARDS:
            raise ValueError(40004)
        if _nonfinite(s) or _nonfinite(sq) or _nonfinite(mx):
            raise ValueError(40005)
        if not fatal:
            # ±0 归一：重复判定按数值相等口径（-0.0 与 0.0 视为同一内容）。
            if s == 0.0:
                s = 0.0
            if sq == 0.0:
                sq = 0.0
            if mx == 0.0:
                mx = 0.0
            key = (sh << 32) | att
            blob = pack(c, s, sq, mx)
            prev = seen.get(key)
            if prev is None:
                seen[key] = blob
            elif prev != blob:
                fatal = True          # 读完输入再抛，结构错误仍先于它
            else:
                skip += 1             # 同轮次同内容：跳过型 40007
            if att > pick[sh]:
                pick[sh] = att        # 每个分片只采用轮次最高的一条
        off += 40
    st[0] = skip
    st[1] = fatal


def merge(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。"""
    _STATS["calls"] += 1
    u32 = _U32.unpack_from
    seen = {}                     # (分片号<<32)|轮次 -> 首次出现内容（±0 已归一）
    pick = [-1] * _SHARDS         # 分片号 -> 当前采用的最高轮次
    st = [0, False]               # [跳过条数, 是否已出现内容不一致的重复]
    carry = bytearray()           # 尚未读完的块前缀（≤ 644 字节，跨片段复用）

    for chunk in chunks:
        if not chunk:
            continue
        i = 0
        L = len(chunk)
        if carry:
            if len(carry) < 4:
                want = 4 - len(carry)
                if L < want:
                    carry += chunk
                    continue
                carry += chunk[:want]
                i = want
            pay = u32(carry, 0)[0]
            if pay > _MAXPAY:
                raise ValueError(40001)
            if pay % 40:
                raise ValueError(40002)
            need = 4 + pay - len(carry)
            if need > L - i:
                carry += chunk[i:]
                continue
            if need > 0:
                carry += chunk[i:i + need]
                i += need
            _take(carry, 4, 4 + pay, seen, pick, st)
            del carry[:]          # 复用同一缓冲，不随片段数增长
        while i < L:
            if L - i < 4:
                carry += chunk[i:]
                break
            pay = u32(chunk, i)[0]
            if pay > _MAXPAY:
                raise ValueError(40001)
            if pay % 40:
                raise ValueError(40002)
            off = i + 4
            end = off + pay
            if end > L:
                carry += chunk[i:]
                break
            _take(chunk, off, end, seen, pick, st)
            i = end

    if st[1]:
        raise ValueError(40006)

    n = 0
    picked_s = []
    picked_sq = []
    max_abs = 0.0
    unpack_content = _CONTENT.unpack_from
    for sh in range(_SHARDS):
        att = pick[sh]
        if att < 0:
            continue
        c, s, sq, mx = unpack_content(seen[(sh << 32) | att], 0)
        n += c
        picked_s.append(s)
        picked_sq.append(sq)
        if mx > max_abs:           # 只取计入记录的上界；空输入为 0.0
            max_abs = mx
    total = _exact_total(picked_s)
    sq_total = _exact_total(picked_sq)
    if st[0]:
        _STATS["skip"][40007] = _STATS["skip"].get(40007, 0) + st[0]
    return {
        "shards": len(picked_s),
        "n": n,
        "sum": total,
        "mean": _exact_mean(picked_s, n) if n else 0.0,
        "sumsq": sq_total,
        "max_abs": max_abs,
    }


"""分片日志帧的流式解析（现象：同一份日志按不同粒度切开后帧数时多时少，切点落进
长度字段或采样数组中间就丢帧，跨片段残帧还会把采样数算歪）。

一帧是 [宽度字节 w][w-1 个零填充][w 字节长度][载荷]；宽度字节取 1/2/4，表示长度
字段的字节宽度。载荷是 [键 u32 LE][标志 u16 LE][采样数 u16 LE][采样数 个 f64 LE]，
长度等于 8 + 8×采样数。
返回 {"frames", "by_width", "samples", "value_sum", "digest"}：计入帧数、三种宽度
各自的帧数（按 1/2/4 排列）、采样总数、采样取值合计、各计入帧头 8 字节 crc32 的异或。
错误码：40001 宽度字节不属于 1/2/4、40002 填充字节非零、40003 载荷长度小于 8 或大于
2048、40004 声明采样数与载荷长度不符、40005 采样含 NaN 或无穷，以上为致命型；
40006 键超出 0..1048575、40007 标志位非零为跳过型，整帧作废不抛错。同一帧命中多条
时按编号从小到大取第一条。输入结束时不足一帧的尾部字节直接丢弃，不报错。

实现要点：逐片推进的一遍状态机。只有“帧头还缺字节”或“载荷跨到下一片”时，才把该帧
剩下的字节镜像进暂存区；暂存长度上界为各宽度帧头与载荷之和，即 8+2048=2056 字节，
与输入规模无关。帧完整后立即校验并计入，然后清空暂存。片内完整的帧直接原地解析，
不复制。单帧内用 math.fsum 精确求和，跨帧用 Neumaier 补偿加法合并，与参照的求和
顺序逐位一致。
"""

import math
import struct
import zlib

_MAXLEN = 2048
_INF = float("inf")
_NINF = float("-inf")

_STATS = {"bytes": 0, "staging": 0, "frames": 0, "skip": {}}


def reset_stats():
    _STATS["bytes"] = 0
    _STATS["staging"] = 0
    _STATS["frames"] = 0
    _STATS["skip"] = {}


def stats():
    """返回本模块计数器：已消费字节数、暂存峰值字节数、计入帧数与跳过型编号条数。"""
    d = dict(_STATS)
    d["skip"] = dict(_STATS["skip"])
    return d


def _account(buf, start, w, hs, ln, acc):
    """校验并计入一个已完整、帧头合法的帧。buf 可为 bytes/bytearray/memoryview。

    acc = [frames, c1, c2, c4, total, comp, digest, samples, sk6, sk7]。
    """
    key, flags, cnt = struct.unpack_from("<IHH", buf, start + hs)
    if ln != 8 + 8 * cnt:
        raise ValueError(40004)
    try:
        s = math.fsum(memoryview(buf)[start + hs + 8:start + hs + ln].cast("d"))
    except ValueError:  # fsum 对 +inf/-inf 混排抛 ValueError，统一归入致命型 40005
        raise ValueError(40005) from None
    if s - s != 0.0:  # NaN 或 ±inf
        raise ValueError(40005)
    if key >= 1048576:
        acc[8] += 1
        return
    if flags:
        acc[9] += 1
        return
    acc[6] ^= zlib.crc32(buf[start + hs:start + hs + 8])
    t = acc[4] + s
    if abs(acc[4]) >= abs(s):
        acc[5] += (acc[4] - t) + s
    else:
        acc[5] += (s - t) + acc[4]
    acc[4] = t
    acc[7] += cnt
    acc[0] += 1
    if w == 1:
        acc[1] += 1
    elif w == 2:
        acc[2] += 1
    else:
        acc[3] += 1


def parse(chunks):
    """chunks: 可迭代的字节片段（任意切分，每片可为空）。"""
    acc = [0, 0, 0, 0, 0.0, 0.0, 0, 0, 0, 0]
    nbytes = 0
    maxstage = 0
    stage = bytearray()
    for chunk in chunks:
        if not chunk:
            continue
        mv = memoryview(chunk)
        n = len(mv)
        nbytes += n
        pos = 0
        # ---- 先补完上一片遗留的残帧（仅当存在残帧时进入）----
        if stage:
            w = stage[0]
            if w == 1:
                hs = 2
            elif w == 2:
                hs = 4
            elif w == 4:
                hs = 8
            else:
                raise ValueError(40001)
            if len(stage) < hs:
                k = hs - len(stage)
                if k > n:
                    k = n
                stage += mv[0:k]
                if len(stage) > maxstage:
                    maxstage = len(stage)
                pos = k
                if len(stage) < hs:
                    continue
            if w != 1:
                t = 1
                while t < w:
                    if stage[t]:
                        raise ValueError(40002)
                    t += 1
            ln = int.from_bytes(stage[w:hs], "little")
            if ln < 8 or ln > _MAXLEN:
                raise ValueError(40003)
            need = hs + ln
            if len(stage) < need:
                k = need - len(stage)
                if k > n - pos:
                    k = n - pos
                stage += mv[pos:pos + k]
                if len(stage) > maxstage:
                    maxstage = len(stage)
                pos += k
                if len(stage) < need:
                    continue
            _account(stage, 0, w, hs, ln, acc)
            stage.clear()
        # ---- 片内完整帧原地解析 ----
        while pos < n:
            p = pos
            w = mv[p]
            if w == 1:
                hs = 2
            elif w == 2:
                hs = 4
            elif w == 4:
                hs = 8
            else:
                raise ValueError(40001)
            if n - p < hs:
                stage += mv[p:]
                if len(stage) > maxstage:
                    maxstage = len(stage)
                pos = n
                break
            if w != 1:
                q = p + 1
                endq = p + w
                while q < endq:
                    if mv[q]:
                        raise ValueError(40002)
                    q += 1
            ln = int.from_bytes(mv[p + w:p + hs], "little")
            if ln < 8 or ln > _MAXLEN:
                raise ValueError(40003)
            end = p + hs + ln
            if end > n:
                stage += mv[p:]
                if len(stage) > maxstage:
                    maxstage = len(stage)
                pos = n
                break
            _account(mv, p, w, hs, ln, acc)
            pos = end
    frames, c1, c2, c4, total, comp, digest, samples, sk6, sk7 = acc
    _STATS["bytes"] += nbytes
    if maxstage > _STATS["staging"]:
        _STATS["staging"] = maxstage
    _STATS["frames"] += frames
    if sk6:
        _STATS["skip"][40006] = _STATS["skip"].get(40006, 0) + sk6
    if sk7:
        _STATS["skip"][40007] = _STATS["skip"].get(40007, 0) + sk7
    return {"frames": frames, "by_width": [c1, c2, c4],
            "samples": samples, "value_sum": total + comp,
            "digest": digest & 0xFFFFFFFF}

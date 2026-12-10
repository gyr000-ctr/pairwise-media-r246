
import time

import cases
import core


def main():
    for case in ("w1", "w2", "w4", "mixed", "sparse", "numeric"):
        raw, _k = cases.stream(case, 11)
        core.reset_stats()
        t0 = time.perf_counter()
        got = core.parse([raw])
        dt = (time.perf_counter() - t0) * 1e3
        st = core.stats()
        print("case=%s bytes=%d frames=%d staging=%d skip=%r ms=%.3f sum=%.17g by_width=%s"
              % (case, len(raw), st["frames"], st["staging"], st["skip"], dt,
                 got["value_sum"], got["by_width"]))
    raw, k = cases.stream("bulk", 12)
    best = 0.0
    for _ in range(3):
        t0 = time.perf_counter()
        core.parse([raw])
        dt = time.perf_counter() - t0
        rate = len(raw) / dt if dt > 0 else 0.0
        if rate > best:
            best = rate
    print("bulk bytes=%d frames=%d bytes_per_s=%.0f" % (len(raw), k, best))
    print("done")


if __name__ == "__main__":
    main()

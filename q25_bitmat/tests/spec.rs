use std::time::Instant;

use q25_bitmat::{
    baseline, measure, transpose, Code, Report, DIGEST_SEED, MAX_ELEMS, SKIP_MARKER, SKIP_TAIL,
};

// ---- 造帧 ----

fn frame_bytes(nelem: usize, w: usize, body: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(8 + nelem * w);
    out.extend_from_slice(&(nelem as u32).to_le_bytes());
    out.extend_from_slice(&(w as u32).to_le_bytes());
    out.extend_from_slice(&body[..nelem * w]);
    out
}

fn frame_with(nelem: usize, w: usize, mut f: impl FnMut(usize, usize) -> u8) -> Vec<u8> {
    let mut body = Vec::with_capacity(nelem * w);
    for e in 0..nelem {
        for j in 0..w {
            body.push(f(e, j));
        }
    }
    frame_bytes(nelem, w, &body)
}

fn xorshift(state: &mut u64) -> u64 {
    let mut x = *state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *state = x;
    x
}

fn noisy(nelem: usize, w: usize, seed: u64) -> Vec<u8> {
    let mut st = seed | 1;
    let mut body = Vec::with_capacity(nelem * w);
    for _ in 0..nelem {
        for j in 0..w {
            let b = (xorshift(&mut st) & 0xFF) as u8;
            if (w == 8 && j == 7) || (w == 4 && j == 3) {
                body.push(0x3F);
            } else {
                body.push(b);
            }
        }
    }
    frame_bytes(nelem, w, &body)
}

fn marker_frame() -> Vec<u8> {
    let mut out = Vec::new();
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out
}

fn close(a: f64, b: f64) -> bool {
    if a.is_nan() || b.is_nan() {
        return a.is_nan() && b.is_nan();
    }
    (a - b).abs() <= 1e-12 * a.abs().max(b.abs()).max(1e-300)
}

fn same(a: Report, b: Report, tag: &str) {
    assert_eq!(a.frames, b.frames, "{} 帧数不一致", tag);
    assert_eq!(a.markers, b.markers, "{} 标记帧数不一致", tag);
    assert_eq!(a.tails, b.tails, "{} 尾部残头数不一致", tag);
    assert_eq!(a.planes, b.planes, "{} 平面数不一致", tag);
    assert_eq!(a.blocks, b.blocks, "{} 块数不一致", tag);
    assert_eq!(a.ones, b.ones, "{} 置位数不一致", tag);
    assert_eq!(a.parity, b.parity, "{} 列奇偶校验不一致", tag);
    assert_eq!(a.digest, b.digest, "{} 摘要不一致", tag);
    assert!(close(a.total, b.total), "{} 合计 {} 与 {} 不一致", tag, a.total, b.total);
}

fn code_of(data: &[u8]) -> u32 {
    match transpose(data) {
        Err(c) => c as u32,
        Ok(r) => panic!("期望报错，实际返回 {:?}", r),
    }
}

// ---- 一、任意帧与任意宽度 ----

#[test]
fn empty_input_and_empty_frame() {
    let r = transpose(&[]).unwrap();
    assert_eq!(r.frames, 0);
    assert_eq!(r.digest, DIGEST_SEED, "空输入的摘要应为初值");
    assert_eq!(r.parity, 0);
    assert_eq!(r.total, 0.0);

    let one = frame_bytes(0, 8, &[]);
    let r = transpose(&one).unwrap();
    assert_eq!(r.frames, 1);
    assert_eq!(r.planes, 64);
    assert_eq!(r.blocks, 0);
    assert_eq!(r.ones, 0);
    assert_eq!(r.parity, 0);
    assert_eq!(r.total, 0.0);
    same(r, baseline(&one).unwrap(), "空帧");
}

#[test]
fn single_element_each_width() {
    for w in [1usize, 2, 4, 8] {
        let d = frame_with(1, w, |_e, j| (0x11 * (j + 1)) as u8);
        same(transpose(&d).unwrap(), baseline(&d).unwrap(), &format!("单元素宽度 {}", w));
    }
}

#[test]
fn width_matrix_and_alignment() {
    for w in [1usize, 2, 4, 8] {
        for nelem in [1usize, 7, 8, 63, 64, 65, 127, 128, 200, 1000] {
            let d = noisy(nelem, w, (w * 100 + nelem) as u64);
            same(transpose(&d).unwrap(), baseline(&d).unwrap(),
                 &format!("宽度 {} 元素 {}", w, nelem));
        }
    }
}

#[test]
fn mixed_widths_in_one_stream() {
    let mut d = Vec::new();
    d.extend_from_slice(&noisy(65, 1, 3));
    d.extend_from_slice(&noisy(7, 8, 5));
    d.extend_from_slice(&marker_frame());
    d.extend_from_slice(&noisy(200, 2, 7));
    d.extend_from_slice(&noisy(64, 4, 11));
    d.extend_from_slice(&marker_frame());
    same(transpose(&d).unwrap(), baseline(&d).unwrap(), "混排流");
    let r = transpose(&d).unwrap();
    assert_eq!(r.frames, 4);
    assert_eq!(r.markers, 2);
    assert_eq!(r.tails, 0);
    assert_eq!(r.planes, 8 + 64 + 16 + 32);
}

#[test]
fn all_ones_and_padding_bits_are_zero() {
    for w in [1usize, 2, 8] {
        for nelem in [1usize, 63, 64, 65, 129] {
            let d = frame_with(nelem, w, |_e, _j| 0xFF);
            let r = transpose(&d).unwrap();
            assert_eq!(r.ones, (nelem * w * 8) as u64,
                       "宽度 {} 元素 {} 的置位数应按声明元素计", w, nelem);
            assert_eq!(r.blocks, ((nelem + 63) / 64) as u64);
            same(r, baseline(&d).unwrap(), "全 1");
        }
    }
    let sparse = frame_with(4096, 8, |e, _j| if e % 97 == 0 { 0x80 } else { 0x00 });
    same(transpose(&sparse).unwrap(), baseline(&sparse).unwrap(), "稀疏");
}

#[test]
fn parity_reflects_odd_rows() {
    // 全 1 的帧每个平面都有偶数个 1，奇偶校验应为 0
    let d = frame_with(64, 1, |_e, _j| 0xFF);
    assert_eq!(transpose(&d).unwrap().parity, 0);
    // 只置一个位：该平面的奇偶位为 1
    let mut body = [0u8; 64];
    body[3] = 1;
    let d = frame_bytes(64, 1, &body);
    let r = transpose(&d).unwrap();
    assert_eq!(r.ones, 1);
    assert_eq!(r.parity, 1);
    // 两个不同平面各置一位：两个奇偶位都为 1
    let mut body = [0u8; 128];
    body[2] = 1;
    body[64 + 5] = 2;
    let d = frame_bytes(64, 2, &body);
    let r = transpose(&d).unwrap();
    assert_eq!(r.ones, 2);
    assert_eq!(r.parity, 1 | (1 << 9));
}

#[test]
fn segmentation_invariance() {
    let vals: Vec<f64> = (0..97).map(|k| (k as f64) * 0.5 - 3.0).collect();
    let one: Vec<u8> = vals.iter().flat_map(|v| v.to_le_bytes()).collect();
    let mut whole = frame_bytes(vals.len(), 8, &one);
    let r_whole = transpose(&whole).unwrap();
    let mut per_elem = Vec::new();
    for v in vals.iter() {
        per_elem.extend_from_slice(&frame_bytes(1, 8, &v.to_le_bytes()));
    }
    let r_per = transpose(&per_elem).unwrap();
    assert_eq!(r_whole.ones, r_per.ones);
    assert!(close(r_whole.total, r_per.total));
    // 七元素一帧
    let mut seven = Vec::new();
    for chunk in vals.chunks(7) {
        let body: Vec<u8> = chunk.iter().flat_map(|v| v.to_le_bytes()).collect();
        seven.extend_from_slice(&frame_bytes(chunk.len(), 8, &body));
    }
    let r_seven = transpose(&seven).unwrap();
    assert_eq!(r_whole.ones, r_seven.ones);
    assert_eq!(r_whole.parity, r_seven.parity);
    assert!(close(r_whole.total, r_seven.total));
    whole.clear();
}

// ---- 二、跳过型与错误码 ----

#[test]
fn marker_and_tail_are_skipped() {
    let mut d = noisy(64, 8, 13);
    d.extend_from_slice(&marker_frame());
    d.extend_from_slice(&noisy(65, 1, 17));
    d.extend_from_slice(&[1u8, 2, 3, 4, 5]);
    let r = transpose(&d).unwrap();
    assert_eq!(r.frames, 2);
    assert_eq!(r.markers, 1);
    assert_eq!(r.tails, 1);
    assert_eq!(SKIP_MARKER, 40005);
    assert_eq!(SKIP_TAIL, 40006);
    same(r, baseline(&d).unwrap(), "标记与残头");
    // 只有残头
    let r2 = transpose(&[9u8, 9, 9]).unwrap();
    assert_eq!(r2.frames, 0);
    assert_eq!(r2.tails, 1);
    assert_eq!(r2.digest, DIGEST_SEED);
}

#[test]
fn error_codes_are_fixed_numbers() {
    assert_eq!(Code::ElemsTooLarge as u32, 40001);
    assert_eq!(Code::BadWidth as u32, 40002);
    assert_eq!(Code::PayloadShort as u32, 40003);
    assert_eq!(Code::WidthReserved as u32, 40004);

    // 元素个数超限：头里写 MAX_ELEMS+1，宽度 0
    let mut over = Vec::new();
    over.extend_from_slice(&((MAX_ELEMS as u32) + 1).to_le_bytes());
    over.extend_from_slice(&0u32.to_le_bytes());
    assert_eq!(code_of(&over), 40001);

    // 宽度非法
    for bad in [3u32, 5, 6, 7] {
        let mut d = Vec::new();
        d.extend_from_slice(&1u32.to_le_bytes());
        d.extend_from_slice(&bad.to_le_bytes());
        d.extend_from_slice(&[0u8; 8]);
        assert_eq!(code_of(&d), 40002, "宽度字段 {} 未报 40002", bad);
    }

    // 载荷不足
    let mut short = Vec::new();
    short.extend_from_slice(&4u32.to_le_bytes());
    short.extend_from_slice(&8u32.to_le_bytes());
    short.extend_from_slice(&[0u8; 8]);
    assert_eq!(code_of(&short), 40003);

    // 宽度字段保留位非零
    let body = [0u8; 8];
    let mut resv = Vec::new();
    resv.extend_from_slice(&1u32.to_le_bytes());
    resv.extend_from_slice(&(0x0000_2000u32 | 8u32).to_le_bytes());
    resv.extend_from_slice(&body);
    assert_eq!(code_of(&resv), 40004);

    // 坏输入之后同一入口仍可用
    let good = noisy(64, 8, 19);
    assert_eq!(transpose(&good).unwrap().frames, 1);
}

// ---- 三、精度 ----

#[test]
fn total_precision_on_pathological_values() {
    // 2^52 加单位步长：逐项累加会把后面的 +k 全部吃掉
    let n = 4096usize;
    let bits = 4503599627370496.0f64;
    let body: Vec<u8> = (0..n)
        .flat_map(|k| (bits + k as f64).to_le_bytes())
        .collect();
    let d = frame_bytes(n, 8, &body);
    let got = transpose(&d).unwrap();
    let mut exact: i128 = 0;
    for k in 0..n {
        exact += 4503599627370496i128 + k as i128;
    }
    let want = exact as f64;
    assert!(close(got.total, want), "偏置合计 {} 与精确参照 {} 不一致", got.total, want);

    // 近抵消
    let vals = [1e150f64, 1.0, -1e150, 3.0, 5e-324, -5e-324];
    let body: Vec<u8> = vals.iter().flat_map(|v| v.to_le_bytes()).collect();
    let d = frame_bytes(vals.len(), 8, &body);
    let got = transpose(&d).unwrap();
    assert!(close(got.total, 4.0), "近抵消合计 {} 应为 4", got.total);

    // 次正规步长
    let body: Vec<u8> = (0..512)
        .flat_map(|k| ((k as f64) * 5e-324).to_le_bytes())
        .collect();
    let d = frame_bytes(512, 8, &body);
    let want: f64 = (0..512).map(|k| (k as f64) * 5e-324).sum();
    let got = transpose(&d).unwrap();
    assert!(close(got.total, want), "次正规合计 {} 与 {} 不一致", got.total, want);

    // 宽度 4：单精度次正规与极值
    let f4 = [f32::from_bits(1), -f32::from_bits(1), 1.5e-40, -1.5e-40];
    let body: Vec<u8> = f4.iter().flat_map(|v| v.to_le_bytes()).collect();
    let d = frame_bytes(f4.len(), 4, &body);
    let want: f64 = f4.iter().map(|v| *v as f64).sum();
    assert!(close(transpose(&d).unwrap().total, want));

    // 宽度 1/2：整数极值
    let i8s = [i8::MIN, i8::MAX, 0, -1];
    let body: Vec<u8> = i8s.iter().map(|v| *v as u8).collect();
    let d = frame_bytes(i8s.len(), 1, &body);
    let want: f64 = i8s.iter().map(|v| *v as f64).sum();
    assert!(close(transpose(&d).unwrap().total, want));
}

// ---- 四、资源：单次调用零堆分配 ----

#[test]
fn zero_heap_allocation() {
    for (name, nelem) in [("4KB", 512usize), ("1MB", 131_072), ("4MB", 524_288)] {
        let d = noisy(nelem, 8, 23);
        let (r, mem) = measure(|| transpose(&d).unwrap());
        assert!(r.frames == 1 && r.ones > 0);
        assert_eq!(mem.allocs, 0, "{} 档堆分配次数 {} 不是 0", name, mem.allocs);
        assert_eq!(mem.peak, 0, "{} 档分配峰值 {} 不是 0", name, mem.peak);
    }
}

// ---- 五、吞吐：同一份载荷上比现状实现快 20 倍以上 ----

#[test]
fn speedup_over_baseline() {
    let d = noisy(1 << 16, 8, 29);
    let t0 = Instant::now();
    let base = baseline(&d).unwrap();
    let tb = t0.elapsed().as_secs_f64();
    let mut tn = f64::INFINITY;
    let mut got = Report::zeroed();
    for _ in 0..5 {
        let t0 = Instant::now();
        got = transpose(&d).unwrap();
        let dt = t0.elapsed().as_secs_f64();
        if dt < tn {
            tn = dt;
        }
    }
    same(got, base, "性能档");
    assert!(got.ones > 1000, "性能档置位数太少");
    let ratio = tb / tn.max(1e-9);
    assert!(
        ratio >= 20.0,
        "加速比 {:.2}x 未到 20x（现状 {:.3} ms，当前 {:.3} ms）",
        ratio,
        tb * 1e3,
        tn * 1e3
    );
}

// ---- 六、规模矩阵：约 4 KB / 1 MB / 4 MB 三档，每档都看吞吐与分配 ----

#[test]
fn size_matrix() {
    for (name, nelem) in [("4KB", 512usize), ("1MB", 131_072), ("4MB", 524_288)] {
        let d = noisy(nelem, 8, 31);
        let t0 = Instant::now();
        let (rep, mem) = measure(|| transpose(&d).unwrap());
        let dt = t0.elapsed().as_secs_f64();
        assert!(rep.ones > 0, "{} 档没有置位", name);
        assert_eq!(mem.allocs, 0, "{} 档堆分配次数 {} 不是 0", name, mem.allocs);
        assert_eq!(mem.peak, 0, "{} 档分配峰值 {} 不是 0", name, mem.peak);
        assert!(dt < 1.0, "{} 档单次调用耗时 {:.3} ms 过长", name, dt * 1e3);
        println!(
            "{} bytes={} ones={} blocks={} parity={:016x} rate={:.3} GB/s allocs={} peak={}",
            name,
            d.len(),
            rep.ones,
            rep.blocks,
            rep.parity,
            (d.len() as f64 / dt) / 1e9,
            mem.allocs,
            mem.peak
        );
    }
}

// ---- 七、并发 ----

#[test]
fn concurrent_matches_single() {
    let blocks: Vec<Vec<u8>> = (0..4u64).map(|k| noisy(4096, 8, 17 + k)).collect();
    let single: Vec<Report> = blocks.iter().map(|d| transpose(d).unwrap()).collect();
    let results: Vec<Vec<Report>> = std::thread::scope(|s| {
        let mut handles = Vec::new();
        for k in 0..8usize {
            let blocks = &blocks;
            handles.push(s.spawn(move || {
                let mut got = Vec::new();
                for r in 0..2 {
                    got.push(transpose(&blocks[(k + r) % blocks.len()]).unwrap());
                }
                got
            }));
        }
        handles
            .into_iter()
            .map(|h| h.join().expect("线程 panic"))
            .collect()
    });
    for (k, got) in results.into_iter().enumerate() {
        for (r, rep) in got.iter().enumerate() {
            same(*rep, single[(k + r) % single.len()], &format!("线程 {}", k));
        }
    }
    for (d, exp) in blocks.iter().zip(single.iter()) {
        same(transpose(d).unwrap(), *exp, "并发后复算");
    }
}

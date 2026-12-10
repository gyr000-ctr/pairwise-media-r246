use std::time::Instant;

use q25_bitmat::{baseline, measure, transpose};

fn xorshift(state: &mut u64) -> u64 {
    let mut x = *state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *state = x;
    x
}

fn noisy_frame(nelem: usize, w: usize, seed: u64) -> Vec<u8> {
    let mut st = seed | 1;
    let mut out = Vec::with_capacity(8 + nelem * w);
    out.extend_from_slice(&(nelem as u32).to_le_bytes());
    out.extend_from_slice(&(w as u32).to_le_bytes());
    for _ in 0..nelem * w {
        out.push((xorshift(&mut st) & 0xFF) as u8);
    }
    out
}

fn main() {
    for (name, nelem) in [("4KB", 512usize), ("1MB", 131_072), ("4MB", 524_288)] {
        let d = noisy_frame(nelem, 8, 7);
        let mut best = f64::INFINITY;
        let mut allocs = 0u64;
        let mut peak = 0usize;
        let mut ones = 0u64;
        for _ in 0..3 {
            let t0 = Instant::now();
            let (rep, mem) = measure(|| transpose(&d).unwrap());
            let dt = t0.elapsed().as_secs_f64();
            ones = rep.ones;
            allocs = mem.allocs;
            peak = mem.peak;
            if dt < best {
                best = dt;
            }
            std::hint::black_box(rep);
        }
        println!(
            "{} bytes={} ones={} ms={:.3} rate={:.3} GB/s allocs={} peak={}",
            name,
            d.len(),
            ones,
            best * 1e3,
            (d.len() as f64 / best) / 1e9,
            allocs,
            peak
        );
    }

    let d = noisy_frame(1 << 16, 8, 29);
    let t0 = Instant::now();
    let base = baseline(&d).unwrap();
    let tb = t0.elapsed().as_secs_f64();
    let mut tn = f64::INFINITY;
    for _ in 0..3 {
        let t0 = Instant::now();
        let rep = transpose(&d).unwrap();
        let dt = t0.elapsed().as_secs_f64();
        if dt < tn {
            tn = dt;
        }
        std::hint::black_box(rep);
    }
    println!(
        "bitmat ratio={:.2}x base_ms={:.3} cur_ms={:.3} ones={} parity={:016x} digest={:016x}",
        tb / tn.max(1e-9),
        tb * 1e3,
        tn * 1e3,
        base.ones,
        base.parity,
        base.digest
    );
    std::hint::black_box(mix_probe());
}

fn mix_probe() -> u64 {
    let mut h = q25_bitmat::DIGEST_SEED;
    for k in 0..255u64 {
        h = q25_bitmat::mix(h, k);
    }
    h
}

"""RTL-SDR で取得した IQ(uint8, I/Q 交互)から GPS / QZSS L1C/A 信号を捕捉する。

方式:
    FFT による並列コード位相探索 + ドップラーのグリッド探索。
    coh_ms のコヒーレント積分を noncoh 回、非コヒーレント(電力)加算する。

使い方:
    python acquire_l1ca.py gps_l1.bin
    python acquire_l1ca.py gps_l1.bin --noncoh 20 --dop-max 8000
    python acquire_l1ca.py gps_l1.bin --prn 1 5 193 --plot-prn 5
    python acquire_l1ca.py gps_l1.bin --if-offset -50000   # +50kHz ずらしてチューニングした場合

出力:
    - ターミナル: PRN ごとの捕捉結果(ドップラー、コード位相、ピーク比、C/N0 概算)
    - PNG: PRN ごとのピーク比の棒グラフと、指定 PRN(既定は最良の PRN)の探索平面
"""

import argparse

import matplotlib.pyplot as plt
import numpy as np

CHIP_RATE = 1.023e6  # L1C/A チップレート [chip/s]
CODE_LEN = 1023  # L1C/A コード長 [chip]

# G2 遅延 [chip]
#   GPS PRN 1-32 : IS-GPS-200 Table 3-Ia
#   QZSS PRN 193-202 : GPS.gov "L1 C/A PRN Code Assignments" (2026 Jan Edition) / IS-QZSS-PNT
G2_DELAY = {
    1: 5, 2: 6, 3: 7, 4: 8, 5: 17, 6: 18, 7: 139, 8: 140,
    9: 141, 10: 251, 11: 252, 12: 254, 13: 255, 14: 256, 15: 257, 16: 258,
    17: 469, 18: 470, 19: 471, 20: 472, 21: 473, 22: 474, 23: 509, 24: 512,
    25: 513, 26: 514, 27: 515, 28: 516, 29: 859, 30: 860, 31: 861, 32: 862,
    193: 339, 194: 208, 195: 711, 196: 189, 197: 263,
    198: 537, 199: 663, 200: 942, 201: 173, 202: 900,
}


# ---------------------------------------------------------------------------
# C/A コード生成
# ---------------------------------------------------------------------------

def _lfsr(taps):
    """10 段 LFSR(初期値 全 1)の出力系列(stage 10)を 1023 チップ分生成する。"""
    reg = [1] * 10
    out = np.empty(CODE_LEN, dtype=np.int8)
    for i in range(CODE_LEN):
        out[i] = reg[9]
        fb = 0
        for t in taps:
            fb ^= reg[t - 1]
        reg = [fb] + reg[:9]
    return out


_G1 = _lfsr([3, 10])  # G1 = 1 + x^3 + x^10
_G2 = _lfsr([2, 3, 6, 8, 9, 10])  # G2 = 1 + x^2 + x^3 + x^6 + x^8 + x^9 + x^10


def ca_code_bits(prn):
    """PRN の C/A コード(0/1、1023 チップ)を返す。"""
    d = G2_DELAY[prn]
    return _G1 ^ np.roll(_G2, d)  # G2i(n) = G2(n - d)


def ca_code(prn):
    """PRN の C/A コード(±1、1023 チップ)を返す。論理 0 → +1、論理 1 → -1。"""
    return 1 - 2 * ca_code_bits(prn).astype(np.float32)


def first10_octal(prn):
    """先頭 10 チップを 8 進文字列で返す(仕様書の表との照合用)。"""
    bits = ca_code_bits(prn)[:10]
    return format(int("".join(map(str, bits)), 2), "04o")


def sampled_code(prn, fs, n):
    """サンプリングレート fs で n サンプル分の C/A コード(±1)を返す。"""
    idx = np.floor(np.arange(n) * CHIP_RATE / fs).astype(int) % CODE_LEN
    return ca_code(prn)[idx]


def system_of(prn):
    return "QZSS" if prn >= 193 else "GPS"


# ---------------------------------------------------------------------------
# 捕捉処理
# ---------------------------------------------------------------------------

def load_iq(path, fs, start_ms, n_samples):
    n_skip = int(start_ms * 1e-3 * fs)
    raw = np.fromfile(path, dtype=np.uint8, count=2 * n_samples, offset=2 * n_skip)
    raw = raw.astype(np.float32) - 127.5
    return raw[0::2] + 1j * raw[1::2]


def acquire(iq, fs, prns, coh_ms, noncoh, dopplers, if_offset):
    """全 PRN・全ドップラーの探索平面(非コヒーレント加算後の相関電力)を返す。

    戻り値: power[prn_index, doppler_index, code_sample](コード 1 周期 = 1ms 分)

    coh_ms > 1 のときはレプリカも coh_ms 周期分になり、循環相関の結果は 1ms 周期で
    同じピークが繰り返される。そのため先頭 1 周期分だけを返す。
    """
    n = int(round(coh_ms * 1e-3 * fs))  # コヒーレント積分 1 回あたりのサンプル数
    n1 = int(round(1e-3 * fs))  # コード 1 周期分のサンプル数
    segs = iq[: n * noncoh].reshape(noncoh, n)
    t = np.arange(n) / fs

    # レプリカコードの FFT 共役(PRN ごと、ドップラーに依存しない)
    code_fft_conj = np.conj(np.fft.fft(
        np.stack([sampled_code(p, fs, n) for p in prns]), axis=1))  # (P, n)

    power = np.zeros((len(prns), len(dopplers), n1), dtype=np.float32)
    for di, fd in enumerate(dopplers):
        carrier = np.exp(-2j * np.pi * (fd + if_offset) * t).astype(np.complex64)
        x_fft = np.fft.fft(segs * carrier, axis=1)  # (K, n) 全 PRN で共通
        corr = np.fft.ifft(x_fft[None, :, :] * code_fft_conj[:, None, :], axis=2)  # (P, K, n)
        power[:, di, :] = np.sum(np.abs(corr[:, :, :n1]) ** 2, axis=1)
    return power


def evaluate(plane, fs, coh_ms):
    """探索平面 1 PRN 分からピーク位置と評価値を求める。"""
    di, ci = np.unravel_index(np.argmax(plane), plane.shape)
    peak = plane[di, ci]
    n = plane.shape[1]

    # 2 番目のピーク: 同じドップラー行で、主ピークの ±1 チップ外の最大値
    excl = int(np.ceil(fs / CHIP_RATE)) + 1
    row = plane[di].copy()
    for k in range(-excl, excl + 1):
        row[(ci + k) % n] = 0
    second = row.max()

    # 雑音平均: 主ピーク近傍を除いた全セルの平均
    mask = np.ones_like(plane, dtype=bool)
    for k in range(-excl, excl + 1):
        mask[:, (ci + k) % n] = False
    noise_mean = plane[mask].mean()

    # C/N0 概算: E[peak]/E[noise] - 1 = SNR(コヒーレント積分後)= C/N0 * T
    snr = max(peak / noise_mean - 1.0, 1e-6)
    cn0 = 10 * np.log10(snr / (coh_ms * 1e-3))
    return dict(dop_idx=di, code_idx=ci, peak_ratio=peak / second, cn0=cn0)


# ---------------------------------------------------------------------------
# メイン
# ---------------------------------------------------------------------------

def self_test():
    """生成コードの先頭 10 チップを仕様書の 8 進値と照合する。"""
    expected = {
        # IS-GPS-200 Table 3-Ia
        1: "1440", 2: "1620", 3: "1710", 4: "1744", 5: "1133", 6: "1455", 7: "1131", 8: "1454",
        9: "1626", 10: "1504", 11: "1642", 12: "1750", 13: "1764", 14: "1772", 15: "1775",
        16: "1776", 17: "1156", 18: "1467", 19: "1633", 20: "1715", 21: "1746", 22: "1763",
        23: "1063", 24: "1706", 25: "1743", 26: "1761", 27: "1770", 28: "1774", 29: "1127",
        30: "1453", 31: "1625", 32: "1712",
        # GPS.gov L1 C/A PRN Code Assignments (2026 Jan Edition)
        193: "0727", 194: "0170", 195: "0030", 196: "0472", 197: "1237",
        198: "0414", 199: "1050", 200: "1630", 201: "0571", 202: "0732",
    }
    ng = [p for p, o in expected.items() if first10_octal(p) != o]
    if ng:
        for p in ng:
            print(f"self-test NG: PRN {p}: got {first10_octal(p)}, expected {expected[p]}")
        raise SystemExit(1)
    print(f"self-test : OK ({len(expected)} PRNs, first 10 chips match the spec tables)")


def main():
    ap = argparse.ArgumentParser(description="GPS/QZSS L1C/A acquisition for RTL-SDR IQ files")
    ap.add_argument("file", help="rtl_sdr で取得した IQ ファイル")
    ap.add_argument("--fs", type=float, default=2.048e6, help="サンプリングレート [Hz]")
    ap.add_argument("--skip-ms", type=float, default=100.0, help="先頭から読み飛ばす長さ [ms]")
    ap.add_argument("--coh-ms", type=int, default=1, help="コヒーレント積分時間 [ms](1〜10)")
    ap.add_argument("--noncoh", type=int, default=10, help="非コヒーレント加算回数")
    ap.add_argument("--dop-max", type=float, default=7000.0, help="ドップラー探索範囲 ±[Hz]")
    ap.add_argument("--dop-step", type=float, default=None,
                    help="ドップラーステップ [Hz](既定: 500 / coh_ms)")
    ap.add_argument("--if-offset", type=float, default=0.0,
                    help="中心周波数からの信号のずれ [Hz](オフセットチューニング時に指定)")
    ap.add_argument("--threshold", type=float, default=2.0,
                    help="検出判定のしきい値(主ピーク / 第 2 ピーク)")
    ap.add_argument("--prn", type=int, nargs="+", default=None,
                    help="探索する PRN(既定: GPS 1-32 と QZSS 193-202)")
    ap.add_argument("--plot-prn", type=int, default=None,
                    help="探索平面を描く PRN(既定: ピーク比が最大の PRN)")
    ap.add_argument("--no-dc-remove", action="store_true", help="DC 除去(平均値の減算)を行わない")
    ap.add_argument("--out", default=None, help="保存する PNG のファイル名")
    args = ap.parse_args()

    self_test()

    if not (1 <= args.coh_ms <= 10):
        ap.error("--coh-ms は 1〜10 で指定してください(航法データのビット境界 20ms をまたがないため)")
    prns = args.prn or sorted(G2_DELAY)
    bad = [p for p in prns if p not in G2_DELAY]
    if bad:
        ap.error(f"未対応の PRN: {bad}(対応: GPS 1-32、QZSS 193-202)")

    fs = args.fs
    dop_step = args.dop_step or 500.0 / args.coh_ms
    dopplers = np.arange(-args.dop_max, args.dop_max + dop_step / 2, dop_step)
    n = int(round(args.coh_ms * 1e-3 * fs))
    total_ms = args.coh_ms * args.noncoh

    iq = load_iq(args.file, fs, args.skip_ms, n * args.noncoh)
    if len(iq) < n * args.noncoh:
        raise SystemExit(f"データ不足: {total_ms} ms 分が必要ですが {len(iq) / fs * 1e3:.1f} ms 分しかありません")
    if not args.no_dc_remove:
        iq = iq - np.mean(iq)

    print(f"data      : {args.file}  start {args.skip_ms:g} ms, length {total_ms} ms "
          f"(coh {args.coh_ms} ms x noncoh {args.noncoh})")
    print(f"doppler   : ±{args.dop_max:g} Hz, step {dop_step:g} Hz ({len(dopplers)} bins), "
          f"IF offset {args.if_offset:g} Hz")
    print(f"PRNs      : {len(prns)}  (threshold: peak ratio >= {args.threshold:g})")
    print("searching ...")

    power = acquire(iq, fs, prns, args.coh_ms, args.noncoh, dopplers, args.if_offset)

    results = []
    for pi, p in enumerate(prns):
        r = evaluate(power[pi], fs, args.coh_ms)
        r.update(prn=p, doppler=dopplers[r["dop_idx"]],
                 code_phase=r["code_idx"] * CHIP_RATE / fs,
                 detected=r["peak_ratio"] >= args.threshold)
        results.append(r)

    # 結果表示
    print()
    print(" sys   PRN  det   doppler[Hz]  code[chip]  peak_ratio  C/N0[dB-Hz]*")
    print("-----  ---  ---  -----------  ----------  ----------  ------------")
    for r in results:
        mark = " * " if r["detected"] else "   "
        print(f"{system_of(r['prn']):5s}  {r['prn']:3d}  {mark}  {r['doppler']:11.0f}  "
              f"{r['code_phase']:10.1f}  {r['peak_ratio']:10.2f}  {r['cn0']:12.1f}")
    det = [r for r in results if r["detected"]]
    print()
    print(f"detected  : {len(det)} / {len(results)}  "
          f"{[r['prn'] for r in det]}")
    print("* C/N0 is a rough estimate from peak / noise-mean (ignores code-phase and Doppler-bin losses).")

    # グラフ
    best = max(results, key=lambda r: r["peak_ratio"])
    plot_prn = args.plot_prn if args.plot_prn is not None else best["prn"]
    if plot_prn not in prns:
        ap.error(f"--plot-prn {plot_prn} は探索対象に含まれていません")
    pi = prns.index(plot_prn)
    r = results[pi]
    plane = power[pi]
    plane_norm = plane / np.median(plane)
    code_axis = np.arange(plane.shape[1]) * CHIP_RATE / fs

    fig = plt.figure(figsize=(13, 9))
    gs = fig.add_gridspec(2, 2, height_ratios=[1, 1.2])
    fig.suptitle(f"{args.file}  L1C/A acquisition  (coh {args.coh_ms} ms x noncoh {args.noncoh}, "
                 f"start {args.skip_ms:g} ms)")

    # 1. PRN ごとのピーク比
    ax = fig.add_subplot(gs[0, :])
    labels = [f"{'J' if p >= 193 else 'G'}{p if p < 193 else p - 192:02d}" for p in prns]
    colors = ["tab:green" if x["detected"] else "tab:gray" for x in results]
    ax.bar(labels, [x["peak_ratio"] for x in results], color=colors)
    ax.axhline(args.threshold, color="tab:red", ls="--", lw=1, label=f"threshold {args.threshold:g}")
    ax.set_ylabel("peak / 2nd peak")
    ax.set_title("Acquisition metric per PRN (G: GPS PRN, J: QZSS PRN-192)")
    ax.tick_params(axis="x", labelrotation=90, labelsize=8)
    ax.legend(loc="upper right")

    # 2. 探索平面(ドップラー × コード位相)。ピークは 1 チップ幅しかないため、
    #    全体表示では潰れて見えない。ピーク周辺 ±ZOOM_CHIPS を拡大表示する。
    ZOOM_CHIPS = 25
    ax = fig.add_subplot(gs[1, 0])
    n1 = plane.shape[1]
    w = int(ZOOM_CHIPS * fs / CHIP_RATE)
    cols = (r["code_idx"] + np.arange(-w, w + 1)) % n1  # コード位相は循環するので折り返す
    rel = np.arange(-w, w + 1) * CHIP_RATE / fs
    im = ax.imshow(plane_norm[:, cols], aspect="auto", origin="lower", cmap="viridis",
                   interpolation="nearest",
                   extent=[rel[0], rel[-1], dopplers[0] - dop_step / 2, dopplers[-1] + dop_step / 2])
    fig.colorbar(im, ax=ax, label="power / median")
    ax.set_xlabel(f"code phase - {r['code_phase']:.1f} [chip]")
    ax.set_ylabel("Doppler [Hz]")
    ax.set_title(f"{system_of(plot_prn)} PRN {plot_prn}: search plane (±{ZOOM_CHIPS} chip around peak)")

    # 3. ピークを通る断面
    ax = fig.add_subplot(gs[1, 1])
    ax.plot(code_axis, plane_norm[r["dop_idx"]], lw=0.8,
            label=f"code slice @ {r['doppler']:.0f} Hz")
    ax.set_xlabel("code phase [chip]")
    ax.set_ylabel("power / median")
    ax.set_title(f"PRN {plot_prn}: peak ratio {r['peak_ratio']:.2f}, "
                 f"C/N0* {r['cn0']:.1f} dB-Hz, code {r['code_phase']:.1f} chip")
    ax.grid(alpha=0.3)
    ax.legend(loc="upper left")
    ax2 = ax.inset_axes([0.62, 0.55, 0.35, 0.4])
    ax2.plot(dopplers, plane_norm[:, r["code_idx"]], "o-", ms=3, lw=0.8, color="tab:orange")
    ax2.set_title("Doppler slice", fontsize=8)
    ax2.tick_params(labelsize=7)

    fig.tight_layout()
    out = args.out or args.file.rsplit(".", 1)[0] + "_acq.png"
    fig.savefig(out, dpi=120)
    print(f"saved     : {out}")
    plt.show()


if __name__ == "__main__":
    main()


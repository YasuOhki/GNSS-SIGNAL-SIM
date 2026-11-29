#!/usr/bin/env python3
"""
rtl_power のCSVから、周波数ごとの受信電力とSNR(雑音フロア比)を表示する。

使い方:
  rtl_power -f 76M:95M:10k -g 30 -i 1 -e 30s fm_scan.csv   # FM帯を30秒スキャン
  python3 fm_scan_view.py fm_scan.csv

CSVの各行: 日付, 時刻, 開始Hz, 終了Hz, ステップHz, サンプル数, dB値...
"""
import argparse
import csv

import matplotlib.pyplot as plt
import numpy as np
from scipy.ndimage import median_filter


def load(path):
    rows = {}
    with open(path) as fp:
        for r in csv.reader(fp):
            if len(r) < 7:
                continue
            ts = f"{r[0].strip()} {r[1].strip()}"
            lo, step = float(r[2]), float(r[4])
            db = np.array([float(x) for x in r[6:]])
            hz = lo + step * np.arange(len(db))
            rows.setdefault(ts, []).append((hz, db))
    sweeps = []
    for ts in sorted(rows):
        hz = np.concatenate([h for h, _ in rows[ts]])
        db = np.concatenate([d for _, d in rows[ts]])
        o = np.argsort(hz)
        sweeps.append((hz[o], db[o]))
    n = min(len(h) for h, _ in sweeps)
    hz = sweeps[0][0][:n]
    db = np.array([d[:n] for _, d in sweeps])
    return hz, db


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--threshold", type=float, default=10.0, help="局として表示するSNR [dB]")
    ap.add_argument("--out", default=None)
    a = ap.parse_args()

    hz, db = load(a.file)
    mean_db = 10 * np.log10(np.mean(10 ** (db / 10), axis=0))
    step = hz[1] - hz[0]
    # 雑音フロア: 1MHz幅の移動中央値(局のピークに引きずられにくい)
    floor = median_filter(mean_db, size=max(3, int(1e6 / step)), mode="nearest")
    snr = mean_db - floor

    # 閾値を超えた区間の最大点を局として列挙
    peaks, _ = __import__("scipy.signal", fromlist=["find_peaks"]).find_peaks(
        snr, height=a.threshold, distance=max(1, int(200e3 / step)))
    print(f"{'周波数[MHz]':>12} {'SNR[dB]':>8}")
    for i in peaks:
        print(f"{hz[i]/1e6:12.2f} {snr[i]:8.1f}")

    fig, ax = plt.subplots(3, 1, figsize=(12, 9), sharex=True)
    ax[0].plot(hz / 1e6, mean_db, lw=0.7, label="power")
    ax[0].plot(hz / 1e6, floor, lw=0.7, label="noise floor")
    ax[0].set(ylabel="dB (relative)")
    ax[0].legend()
    ax[1].plot(hz / 1e6, snr, lw=0.7)
    ax[1].plot(hz[peaks] / 1e6, snr[peaks], "rv")
    ax[1].axhline(a.threshold, color="gray", ls="--", lw=0.7)
    ax[1].set(ylabel="SNR [dB]")
    ax[2].pcolormesh(hz / 1e6, np.arange(len(db)), db, shading="auto")
    ax[2].set(xlabel="Frequency [MHz]", ylabel="sweep #")
    for x in ax:
        x.grid(alpha=0.3)
    fig.tight_layout()
    if a.out:
        fig.savefig(a.out, dpi=120)
        print(f"saved: {a.out}")
    else:
        plt.show()


if __name__ == "__main__":
    main()

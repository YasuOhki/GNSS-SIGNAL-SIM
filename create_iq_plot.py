"""RTL-SDR の IQ 生データ(uint8, I/Q 交互)を 2x2 のグラフで確認する。

使い方:
    python create_iq_plot.py gps_l1.bin              # 既定: 先頭 100ms を飛ばして 10ms 分
    python create_iq_plot.py gps_l1.bin --ms 50      # 50ms 分をプロット
    python create_iq_plot.py gps_l1.bin --ms 20 --skip-ms 500

    --ms の上限は 100ms(MAX_MS)。超える値を指定するとエラーで終了する。

表示するグラフ:
    1. IQ 散布図(2次元ヒストグラム): I/Q バランス、DC オフセット、クリップの確認
    2. I/Q 値のヒストグラム: 8bit レンジの使い方、クリップの確認
    3. 時間波形(先頭 2ms): I/Q の時間変化
    4. パワースペクトル密度: アンテナのフィルタ形状、DC スパイクの確認
"""

import argparse

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LogNorm

MAX_MS = 100.0  # プロットする長さの上限 [ms]


def load_iq(path, fs, dur_ms, skip_ms):
    """先頭 skip_ms を飛ばし、dur_ms 分の複素 IQ を読み込む。"""
    n_skip = int(skip_ms * 1e-3 * fs)
    n = int(dur_ms * 1e-3 * fs)
    raw = np.fromfile(path, dtype=np.uint8, count=2 * n, offset=2 * n_skip)
    raw = raw.astype(np.float32) - 127.5
    iq = raw[0::2] + 1j * raw[1::2]
    return raw, iq


def psd(iq, fs, nfft=4096, min_seg=8):
    """Hann 窓のピリオドグラムを平均してパワースペクトル密度(dB)を求める。

    データが短いときは、平均回数を確保するため FFT 長を小さくする(最小 256)。
    """
    while nfft > 256 and len(iq) // nfft < min_seg:
        nfft //= 2
    nseg = len(iq) // nfft
    seg = iq[: nseg * nfft].reshape(nseg, nfft)
    win = np.hanning(nfft)
    spec = np.fft.fftshift(np.fft.fft(seg * win, axis=1), axes=1)
    p = np.mean(np.abs(spec) ** 2, axis=0) / (fs * np.sum(win**2))
    f = np.fft.fftshift(np.fft.fftfreq(nfft, 1 / fs))
    return f, 10 * np.log10(p)


def main():
    ap = argparse.ArgumentParser(description="RTL-SDR IQ quick-look plots")
    ap.add_argument("file", help="rtl_sdr で取得した IQ ファイル")
    ap.add_argument("--fs", type=float, default=2.048e6, help="サンプリングレート [Hz]")
    ap.add_argument("--fc", type=float, default=1575.42e6, help="中心周波数 [Hz]")
    ap.add_argument("--ms", type=float, default=10.0,
                    help=f"プロットする長さ [ms](既定 10、上限 {MAX_MS:g})")
    ap.add_argument("--skip-ms", type=float, default=100.0,
                    help="先頭から読み飛ばす長さ [ms](既定 100。起動直後の過渡を除く)")
    ap.add_argument("--out", default=None, help="保存する PNG のファイル名")
    args = ap.parse_args()

    if not (0 < args.ms <= MAX_MS):
        ap.error(f"--ms は 0 より大きく {MAX_MS:g} 以下で指定してください(指定値: {args.ms:g})")
    if args.skip_ms < 0:
        ap.error("--skip-ms は 0 以上で指定してください")

    raw, iq = load_iq(args.file, args.fs, args.ms, args.skip_ms)
    if len(iq) == 0:
        raise SystemExit("データが読み込めません。ファイル名や --skip-ms を確認してください。")
    n_req = int(args.ms * 1e-3 * args.fs)
    if len(iq) < n_req:
        print(f"warning   : ファイル末尾に達したため {len(iq) / args.fs * 1e3:.2f} ms 分のみ読み込みました")

    # 基本統計
    clip = np.mean((raw <= -127) | (raw >= 127))
    print(f"samples   : {len(iq)}  ({len(iq) / args.fs * 1e3:.2f} ms, "
          f"start {args.skip_ms:g} ms)")
    print(f"mean (DC) : {np.mean(iq):.3f}")
    print(f"std I / Q : {np.std(iq.real):.3f} / {np.std(iq.imag):.3f}")
    print(f"clip ratio: {clip:.2e}")

    fig, axes = plt.subplots(2, 2, figsize=(12, 9))
    fig.suptitle(f"{args.file}  (fs={args.fs / 1e6:.3f} MHz, fc={args.fc / 1e6:.2f} MHz, "
                 f"{args.skip_ms:g}-{args.skip_ms + len(iq) / args.fs * 1e3:g} ms)")

    # 1. IQ 散布図(点数が多いので 2 次元ヒストグラムで表示)
    ax = axes[0, 0]
    edges = np.arange(-128, 129)  # 値は ±0.5 刻みなので整数境界で 1 段ずつ数える
    _, _, _, im = ax.hist2d(iq.real, iq.imag, bins=[edges, edges], norm=LogNorm(), cmap="viridis")
    fig.colorbar(im, ax=ax, label="count")
    lim = max(np.max(np.abs(raw)), 8) + 2
    ax.set_xlim(-lim, lim)
    ax.set_ylim(-lim, lim)
    ax.set_aspect("equal")
    ax.axhline(0, color="w", lw=0.5)
    ax.axvline(0, color="w", lw=0.5)
    ax.set_xlabel("I")
    ax.set_ylabel("Q")
    ax.set_title("IQ scatter (2D histogram)")

    # 2. I/Q 値のヒストグラム
    ax = axes[0, 1]
    ax.hist(iq.real, bins=edges, alpha=0.6, label="I")
    ax.hist(iq.imag, bins=edges, alpha=0.6, label="Q")
    ax.set_yscale("log")
    ax.set_xlim(-130, 130)
    ax.set_xlabel("value (uint8 - 127.5)")
    ax.set_ylabel("count")
    ax.set_title(f"Amplitude histogram (clip ratio {clip:.1e})")
    ax.legend()

    # 3. 時間波形(先頭 2ms。全体を描くと点が多すぎて判読できないため)
    ax = axes[1, 0]
    n_show = min(int(2e-3 * args.fs), len(iq))
    t_ms = args.skip_ms + np.arange(n_show) / args.fs * 1e3
    ax.plot(t_ms, iq.real[:n_show], lw=0.6, label="I")
    ax.plot(t_ms, iq.imag[:n_show], lw=0.6, label="Q")
    ax.set_xlabel("time [ms]")
    ax.set_ylabel("value")
    ax.set_title(f"Time series (first {n_show / args.fs * 1e3:g} ms)")
    ax.legend(loc="upper right")

    # 4. パワースペクトル密度
    ax = axes[1, 1]
    f, p_db = psd(iq, args.fs)
    ax.plot(f / 1e6, p_db, lw=0.8)
    for x in (-1.023, 1.023):
        ax.axvline(x, color="gray", ls="--", lw=0.6)
    ax.set_xlabel(f"frequency offset from {args.fc / 1e6:.2f} MHz [MHz]")
    ax.set_ylabel("PSD [dB/Hz] (relative)")
    ax.set_title("Power spectral density (dashed: L1 C/A main lobe ±1.023 MHz)")
    ax.grid(alpha=0.3)

    fig.tight_layout()
    out = args.out or args.file.rsplit(".", 1)[0] + "_quicklook.png"
    fig.savefig(out, dpi=120)
    print(f"saved     : {out}")
    plt.show()


if __name__ == "__main__":
    main()


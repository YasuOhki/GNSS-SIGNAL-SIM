#!/usr/bin/env python3
"""
rtl_sdr で保存したIQデータ(8bit符号なし, I/Q交互)を可視化する。

使い方:
  rtl_sdr -f 89.6M -s 2.4M -g 30 -n 24000000 fm.iq   # 10秒分を保存
  python3 fm_iq_view.py fm.iq --fc 89.6e6 --fs 2.4e6 --target 89.9e6

表示内容:
  1. PSD(Welch法)          : 帯域内の電波の様子
  2. スペクトログラム       : 時間変化(ウォーターフォール)
  3. IQ散布図               : 目的局だけを切り出した後のコンステレーション
  4. 瞬時周波数(FM復調波形)
  標準出力: 目的局の SNR 推定値
"""
import argparse

import matplotlib.pyplot as plt
import numpy as np
from scipy import signal


def load_iq(path, max_samples=None):
    raw = np.fromfile(path, dtype=np.uint8)
    if max_samples:
        raw = raw[: 2 * max_samples]
    raw = raw[: len(raw) // 2 * 2]
    iq = (raw[0::2].astype(np.float32) - 127.5) + 1j * (raw[1::2].astype(np.float32) - 127.5)
    return iq / 127.5


def estimate_snr(f, psd_db, f_target, sig_bw=100e3, guard=50e3, noise_bw=200e3):
    """目的局±sig_bw の平均電力と、その外側の雑音帯の中央値から SNR を推定(相対値)。"""
    df = np.abs(f - f_target)
    sig = (df <= sig_bw)
    noise = (df > sig_bw + guard) & (df <= sig_bw + guard + noise_bw)
    if not sig.any() or not noise.any():
        return None
    sig_p = np.mean(10 ** (psd_db[sig] / 10))
    noise_p = np.median(10 ** (psd_db[noise] / 10))
    return 10 * np.log10(sig_p / noise_p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--fc", type=float, required=True, help="rtl_sdr の中心周波数 [Hz]")
    ap.add_argument("--fs", type=float, default=2.4e6, help="サンプリングレート [Hz]")
    ap.add_argument("--target", type=float, help="注目する局の周波数 [Hz]")
    ap.add_argument("--seconds", type=float, default=2.0, help="解析に使う秒数")
    ap.add_argument("--out", default=None, help="画像の保存先(省略時は画面表示)")
    a = ap.parse_args()

    iq = load_iq(a.file, int(a.fs * a.seconds))
    iq -= np.mean(iq)  # DC成分(中心のスパイク)を除去

    # 1. PSD
    f, p = signal.welch(iq, fs=a.fs, nperseg=4096, return_onesided=False, scaling="density")
    f = np.fft.fftshift(f) + a.fc
    p_db = 10 * np.log10(np.fft.fftshift(p) + 1e-20)

    fig, ax = plt.subplots(2, 2, figsize=(13, 8))
    ax[0, 0].plot(f / 1e6, p_db, lw=0.7)
    ax[0, 0].set(title="PSD", xlabel="Frequency [MHz]", ylabel="dB/Hz (relative)")
    ax[0, 0].grid(alpha=0.3)

    # 2. スペクトログラム
    ff, tt, s = signal.spectrogram(iq, fs=a.fs, nperseg=2048, noverlap=1024, return_onesided=False)
    ff = np.fft.fftshift(ff) + a.fc
    s_db = 10 * np.log10(np.fft.fftshift(s, axes=0) + 1e-20)
    ax[0, 1].pcolormesh(ff / 1e6, tt, s_db.T, shading="auto",
                        vmin=np.percentile(s_db, 5), vmax=np.percentile(s_db, 99.9))
    ax[0, 1].set(title="Spectrogram", xlabel="Frequency [MHz]", ylabel="Time [s]")

    if a.target:
        snr = estimate_snr(f, p_db, a.target)
        for axis in (ax[0, 0], ax[0, 1]):
            axis.axvline(a.target / 1e6, color="r", ls="--", lw=0.8)
        print(f"target {a.target/1e6:.3f} MHz  SNR(推定) = {snr:.1f} dB" if snr is not None
              else "SNR を推定できる帯域が足りません")

        # 目的局をベースバンドへ周波数変換 → 200kHz に帯域制限・間引き
        n = np.arange(len(iq))
        bb = iq * np.exp(-2j * np.pi * (a.target - a.fc) / a.fs * n)
        dec = int(a.fs // 240e3)
        bb = signal.decimate(bb, dec, ftype="fir")
        fs_bb = a.fs / dec

        # 3. IQ散布図(FMは包絡線一定なので理想的には円になる)
        m = bb[:20000]
        ax[1, 0].scatter(m.real, m.imag, s=1, alpha=0.3)
        ax[1, 0].set(title=f"IQ @ {a.target/1e6:.1f} MHz", xlabel="I", ylabel="Q", aspect="equal")
        ax[1, 0].grid(alpha=0.3)

        # 4. 瞬時周波数 = 位相差分(FM復調)
        inst_f = np.angle(bb[1:] * np.conj(bb[:-1])) * fs_bb / (2 * np.pi)
        t = np.arange(len(inst_f)) / fs_bb
        k = int(fs_bb * 0.05)  # 先頭50msを表示
        ax[1, 1].plot(t[:k] * 1e3, inst_f[:k] / 1e3, lw=0.6)
        ax[1, 1].set(title="Instantaneous frequency (FM demod)", xlabel="Time [ms]", ylabel="Δf [kHz]")
        ax[1, 1].grid(alpha=0.3)
    else:
        ax[1, 0].axis("off")
        ax[1, 1].axis("off")

    fig.tight_layout()
    if a.out:
        fig.savefig(a.out, dpi=120)
        print(f"saved: {a.out}")
    else:
        plt.show()


if __name__ == "__main__":
    main()

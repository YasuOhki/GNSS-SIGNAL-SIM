# RTL-SDR Blog V3 による GPS/QZSS L1C/A IQ取得手順

## 概要

RTL-SDR Blog V3 で GPS/QZSS の L1 帯(1575.42 MHz)の IQ データを取得し、PC 上で確認するまでの手順をまとめる。捕捉・追尾などの信号処理は PC 側で別途実装する前提とする。

### 前提環境

| 項目 | 内容 |
|---|---|
| SDR | RTL-SDR Blog V3(R820T2、1ppm TCXO、Bias-T内蔵) |
| PC | MacBook Pro(M3) |
| ドライバ | rtl-sdr-blog 版をビルド・導入済み(`rtl_test` 動作確認済み) |
| アンテナ | L1 用アクティブアンテナ(LNA 内蔵、3〜5V 給電、SMA) |
| 対象信号 | GPS L1C/A、QZSS L1C/A |

### 全体の流れ

0. 作業準備(ドライバディレクトリへの移動、Python 仮想環境のアクティベート)
1. デバイス認識とサンプル欠落の確認
2. Bias-T をオン(アンテナ接続後)
3. IQ データの取得
4. Bias-T をオフ
5. PC 上で IQ を確認
6. (次工程)PC 側で捕捉処理
7. 作業終了(Python 仮想環境のディアクティベート)

---

## 0. 作業準備

### 0-1. SDR ドライバのディレクトリへ移動

rtl-sdr-blog をソースからビルドした場合、コマンド群はビルドディレクトリの `build/src` に生成される。

```bash
cd ~/rtl-sdr-blog/build/src
```

- パスはクローン先に合わせて読み替える(上記は `~/` 直下にクローンした場合の例)。
- ビルド時に `sudo make install` を実行済みであれば、コマンドにパスが通っているため移動は不要。確認方法は次のとおり。

```bash
which rtl_test rtl_sdr rtl_biast
```

- パスが表示されればインストール済み。表示されない場合は、上記ディレクトリへ移動し、各コマンドを `./rtl_test` のように `./` 付きで実行する。

### 0-2. Python 仮想環境の作成(初回のみ)

```bash
cd ~/gnss-work          # 作業ディレクトリ(任意の場所)
python3 -m venv .venv
source .venv/bin/activate
python -m pip install numpy
```

- `~/gnss-work` は例。IQ ファイルや解析スクリプトを置く場所に読み替える。
- 仮想環境名 `.venv` も任意。
- `pip install` ではなく **`python -m pip install`** を使う。`pip` 単体だと、PATH の順序によって pyenv 側の pip が使われ、仮想環境ではなく pyenv の Python にインストールされることがある。

**インストール済みかの確認**

```bash
python -m pip show numpy
```

- バージョン情報が表示されればインストール済み。

**再インストールが必要になるケース**

numpy は `.venv` ディレクトリ内に保存されるため、インストールは初回のみでよい(`deactivate` やターミナル終了では消えない)。ただし次の場合は再インストールが必要。

- `.venv` を削除・作り直した場合
- 別のディレクトリに新しい仮想環境を作った場合
- pyenv で元の Python のバージョンを削除・変更した場合(仮想環境が壊れることがある)

### 0-3. Python 仮想環境のアクティベート(2回目以降)

```bash
cd ~/gnss-work
source .venv/bin/activate
```

- アクティベートされると、プロンプトの先頭に `(.venv)` が表示される。
- 確認方法(`which` より確実):

```bash
python -c "import sys; print(sys.executable)"
# ~/gnss-work/.venv/bin/python が表示されれば OK
```

**トラブル時**

| 症状 | 原因 | 対処 |
|---|---|---|
| `~/.pyenv/shims/python` が表示される | 仮想環境が未アクティベート | `source .venv/bin/activate` を実行 |
| `ModuleNotFoundError: No module named 'numpy'` | 実行中の Python に numpy が入っていない(pyenv 側に入った等) | アクティベート後に `python -m pip install numpy` |
| `.venv/bin/activate` が見つからない | 仮想環境が未作成、または別ディレクトリ | 作業ディレクトリで `python3 -m venv .venv` |

### ディレクトリ運用の注意

- `rtl_sdr` で取得した IQ ファイルは、コマンドを実行したディレクトリに保存される。
- ドライバのディレクトリ(`build/src`)で `rtl_sdr` を実行する場合は、出力先を作業ディレクトリに指定しておくと整理しやすい。

```bash
./rtl_sdr -f 1575420000 -s 2048000 -g 40 -n 20480000 ~/gnss-work/gps_l1.bin
```

---

## 1. デバイス認識とサンプル欠落の確認

```bash
rtl_test -t
```

- チューナー(R820T / R820T2)が認識されることを確認する。

```bash
rtl_test -s 2048000
```

- 2.048 MHz でサンプル欠落がないかを確認する。
- 数十秒動作させて `Ctrl+C` で停止し、`lost at least N bytes` が出ないことを確認する。
- 欠落する場合は、USB ハブを外す、またはサンプリングレートを下げる。

---

## 2. Bias-T をオン

**必ずアクティブアンテナを接続してから実行する。**

```bash
rtl_biast -d 0 -b 1
```

| オプション | 意味 |
|---|---|
| `-d` | デバイス番号またはシリアル(既定 0) |
| `-b` | Bias-T の状態(1: オン、0: オフ、既定 0) |
| `-g` | 制御する GPIO(既定 0。通常は変更不要) |

**注意事項**

- Bias-T は LNA やアクティブアンテナなど、給電を必要とする機器を接続した状態でのみ使用する。出力を長時間短絡させると故障の恐れがある。
- パッシブアンテナ接続時はオンにしない。
- RTL-SDR Blog のガイドには `rtl_sdr` / `rtl_tcp` 側の `-T` オプションの記載がない。コメント欄でも `-T` が認識されなかったという報告があるため、`rtl_biast` を先に実行する方法を採る。

---

## 3. IQ データの取得

```bash
rtl_sdr -f 1575420000 -s 2048000 -g 40 -n 20480000 gps_l1.bin
```

| オプション | 設定値 | 説明 |
|---|---|---|
| `-f` | 1575420000 | L1 中心周波数(Hz) |
| `-s` | 2048000 | サンプリングレート(Hz) |
| `-g` | 40 | チューナーゲイン(dB)。30〜40 dB から調整 |
| `-n` | 20480000 | 取得する複素サンプル数(約10秒、約41 MB) |
| `-p` | (任意) | 周波数補正(ppm)。V3 の TCXO なら 0 で可 |

### 実行時のログについて

正常に取得できた場合の出力例:

```
Found 1 device(s):
  0:  Realtek, RTL2838UHIDIR, SN: 00000001

Using device 0: Generic RTL2832U OEM
Found Rafael Micro R820T tuner
Enabled direct sampling mode, input 2
Sampling at 2048000 S/s.
[R82XX] PLL not locked!
Disabled direct sampling mode
Tuned to 1575420000 Hz.
Tuner gain set to 40.20 dB.
Reading samples in async mode...

User cancel, exiting...
```

| メッセージ | 意味・判断 |
|---|---|
| `Found Rafael Micro R820T tuner` | V3 は R820T2 搭載だが、ドライバは R820T と区別せずに表示する |
| `[R82XX] PLL not locked!` | チューナー(R820T2)内部の LO 用 PLL がロックしていないという意味。`Tuned to ...` の**前**に出る場合は、初期化中の一時的なものと考えられ、通常は問題ない |
| `User cancel, exiting...` | `-n` で指定したサンプル数を読み終えて**正常終了した場合にも表示される**。Ctrl+C で中断した場合も同じ表示になる |

**取得完了の確認方法**

`User cancel` の表示だけでは、正常終了と中断を区別できない。ファイルサイズで確認する。

```bash
ls -l gps_l1.bin
```

- 期待サイズ = `-n` の値 × 2 バイト(I/Q 各 1 バイト)
- `-n 20480000` の場合は **40,960,000 バイト**
- これより小さければ途中で中断されている

**要注意のケース**

- `Tuned to ...` の**後**に `PLL not locked!` が出る場合は、LO が目的周波数にロックしていない可能性がある。取得し直し、改善しなければチューナーの温度上昇(L 帯で不安定になりやすい)を疑う。
- `Library error ..., exiting...` と表示された場合は、USB 接続などの異常で停止している。

### 出力ファイル形式

- 8 bit 符号なし整数、I / Q の交互配置(I0, Q0, I1, Q1, ...)
- 中心値は約 127.5(使用時にオフセットを引く)

### DC スパイク対策(任意)

RTL-SDR は 0 Hz 付近に DC オフセットや LO リークが出やすく、L1C/A のスペクトルピークと重なる。対策は次のいずれか。

- PC 側で DC 除去(平均値の減算、ハイパスなど)を行う
- 少しずらしてチューニングし(例:`-f 1575470000`、+50 kHz)、PC 側の NCO で −50 kHz を補正する
  - ずらし幅が大きいほど、主ローブの端が帯域外に出るので小さく抑える

---

## 4. Bias-T をオフ

```bash
rtl_biast -d 0 -b 0
```

---

## 5. PC 上で IQ を確認

### 読み込みと基本統計

```python
import numpy as np

raw = np.fromfile("gps_l1.bin", dtype=np.uint8).astype(np.float32) - 127.5
iq = raw[0::2] + 1j * raw[1::2]

print("samples:", len(iq))
print("mean:", np.mean(iq))
print("std I/Q:", np.std(iq.real), np.std(iq.imag))
print("clip ratio:", np.mean((raw <= -127) | (raw >= 127)))
```

### 確認ポイント

| 項目 | 判断基準 | 対処 |
|---|---|---|
| 振幅 | 標準偏差が数〜数十程度(8 bit レンジ内) | 小さすぎ → `-g` を上げる |
| クリップ率 | ほぼ 0 | 多い → `-g` を下げる |
| DC 成分 | 平均値が 0 から大きくずれていない | ずれていれば DC 除去を実施 |
| Bias-T の効き | オン/オフで取得し、ノイズレベルを比較 | オン時に明確に上がらなければ給電を疑う |

- **Bias-T の効き確認**:アンテナの LNA が給電されていれば、ノイズフロアが大きく上がる。フォーラムでは SDR# 上で約 30 dB 上昇した報告がある。
- **PSD**:`np.fft` で見ると、アンテナのフィルタ形状による盛り上がりは見える可能性がある。ただし衛星信号は熱雑音以下なので、PSD には直接現れない。

---

## 6. 次工程:PC 側での捕捉処理

信号の有無は、PRN ごとのレプリカとの相関(捕捉処理)で初めて確認できる。

### レプリカの構成

- **レプリカ** = PRN コード × 搬送波 NCO(複素ベースバンド)
- **搬送波 NCO の周波数** = ドップラー + ドングルの周波数誤差 (+ オフセットチューニング量)

| 要素 | 目安 |
|---|---|
| ドップラー(静止受信) | 約 ±5 kHz |
| TCXO 誤差(1 ppm @ L1) | 最大約 ±1.6 kHz |
| 推奨探索範囲 | 約 ±7 kHz |

### PRN

| システム | PRN | 備考 |
|---|---|---|
| GPS L1C/A | 1〜32 | IS-GPS-200 |
| QZSS L1C/A | 193〜202(要確認) | IS-QZSS-PNT。G2 遅延も仕様書で確認 |

- QZSS の L1C/A は 2号機・4号機・5号機が送信。初号機後継機・3号機・6号機・7号機は L1C/B を送信(L1C/A と排他)。

### 実装上の注意

- **サンプリングレート**:2.048 MHz は 1.023 MHz の整数倍ではないため、コード位相は非整数ステップで扱う。非同期のほうが、コード位相の偏りが起きにくい。
- **積分時間**:安価なアンテナで信号が弱い場合、1 ms のコヒーレント積分に加えて、非コヒーレント積分(数 ms〜数十 ms)を組み合わせる。

---

## 7. 作業終了

### 7-1. Bias-T がオフになっていることを確認

手順 4 を実施済みであれば不要。未実施なら実行する。

```bash
rtl_biast -d 0 -b 0
```

### 7-2. Python 仮想環境のディアクティベート

```bash
deactivate
```

- プロンプト先頭の `(.venv)` が消えれば OK。
- 仮想環境自体(`.venv` ディレクトリ)は残るので、次回は手順 0-3 のアクティベートから再開できる。

---

## 確度が低い点・要確認事項

- `rtl_biast` 実行後に `rtl_sdr` がデバイスを開き直しても、Bias-T がオンのまま保たれるかは、ドライバの版や環境で報告が分かれている。手順 5 のノイズ比較で実機確認する。
- ゲインの推奨値(30〜40 dB)は経験則で、アンテナの LNA 利得やケーブル長に依存する。
- QZSS L1C/A の PRN 範囲と G2 遅延は記憶に基づく記載のため、IS-QZSS-PNT で確認する。
- DC スパイクの大きさや、オフセットチューニングの効果は個体差があり、V3 での実測データは未確認。
- 起動時の `PLL not locked!` が無害という判断は、ログの順序からの推測であり、公式の説明は確認できていない。最終的には PC 側の捕捉処理で相関ピークが得られるかで確認する。
- `User cancel` が正常終了時にも表示されるという説明は、rtl_sdr のソースコード構造の記憶に基づく(ソースは再確認していない)。

---

## 参考資料

- [RTL-SDR Blog V3 Dongles User Guide](https://www.rtl-sdr.com/v3)
- [rtl_biast(1) man page (Arch Linux)](https://man.archlinux.org/man/rtl_biast.1.en)
- [rtl_biast(1) (Debian)](https://manpages.debian.org/testing/rtl-sdr/rtl_biast.1)
- [In Testing: Customized Drivers for RTL-SDR Blog V3 SDRs](https://www.rtl-sdr.com/in-testing-customized-drivers-for-rtl-sdr-blog-v3-sdrs/)
- [Weak GPS reception with RTL-SDR blog V3 bias tee (rtl-sdr.com forum)](https://www.rtl-sdr.com/forum/viewtopic.php?t=5335)
- [GNSS-SDR Signal Source docs](https://gnss-sdr.org/docs/sp-blocks/signal-source/)
- [IS-QZSS-PNT-005 (QZSS)](https://qzss.go.jp/en/technical/download/pdf/ps-is-qzss/is-qzss-pnt-005.pdf)
- [ASNAV presskit (JAXA) - みちびき送信信号一覧](https://fanfun.jaxa.jp/countdown/h3f9/files/ASNAV_presskit_20260811.pdf)

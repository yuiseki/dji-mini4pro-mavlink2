<!-- 原文: README.md (3aa34cd) -->
# dji-mini4pro-mavlink2

DJI Mini 4 Pro を MAVLink 2 の機体として見せるブリッジです。QGroundControl に手を加えなくても、そのまま DJI Mini 4 Pro が表示されます。

![DJI Mini 4 Pro の電源を入れると、送信機につないだスマートフォンのアプリが機体を見つける。機体を手で回すと、QGroundControl に映るライブ映像も動く](docs/demo.gif)

実時間の映像です。場面の間はカットしています。[より滑らかな動画、音声なし (MP4)](docs/demo.mp4)

| [MAVLink のマイクロサービス](https://mavlink.io/en/services/) | | 使えるもの |
|---|---|---|
| Heartbeat (生存通知)、Telemetry (テレメトリー) | ✅ | 姿勢、位置、速度、GPS、バッテリー、ホーム、飛行状態 |
| Command (コマンド) | ✅ | 離陸、着陸、帰還、停止、続行 |
| Mission (ミッション) | ✅ | アップロード、飛行、進み具合の追跡。QGroundControl と DroneTM の計画に対応 |
| Camera v2 (カメラ) | ✅ | 写真、動画、ライブ映像 |
| Gimbal v2 (ジンバル) | ✅ | チルト |
| Standard Modes (標準モード) | ✅ | ホールド、帰還、ミッション、着陸、離陸 |
| Time Synchronization (時刻同期) | ✅ | テレメトリーは 1 つの時計にそろえ、写真には UTC を付ける |
| Offboard Control (外部からの連続制御) | 🟡 | 速度とヨーの角速度。位置の指定は不可 |
| Parameter (パラメーター)、Component Metadata (コンポーネントのメタデータ) | 🟡 | 読み取り専用の値が 2 つと、その意味の説明 |
| File Transfer (ファイル転送) | 🟡 | 上記の説明ファイルのみ。写真は不可 |

✅ は使えるもの、🟡 は一部だけ使えるものです。すべてを実際の飛行で試したわけではありません。それぞれをどこまで試したか、どんな制限があるかは [MAVLINK_COMPATIBILITY.ja.md](MAVLINK_COMPATIBILITY.ja.md) にあります。

これは独立したプロジェクトです。DJI、MAVLink、Dronecode、QGroundControl が作ったものでも、承認やサポートをしているものでもありません。これらの名前は、何と組み合わせて動くかを示すためだけに使っています。

## 必要なもの

| | |
|---|---|
| **DJI Mini 4 Pro** と **DJI RC-N2** | 機体とその送信機。市販のままで使い、改造はしません |
| **Android のスマートフォン**と、DJI RC-N2 につなぐケーブル | DJI 純正アプリの代わりに、このリポジトリのアプリを動かします。試したのは Pixel 7 だけです |
| **コンピューター** | このブリッジ (Python 3.10 以降) と地上局を動かします。macOS では実機と、Linux では模擬の機体と組み合わせて試しました |
| スマートフォンとコンピューターをつなぐ**ネットワーク** | 同じ Wi-Fi か、屋外ならテザリング |
| **[QGroundControl](https://qgroundcontrol.com/)** | 無料。配布されているものをそのまま使えます。ほかの MAVLink 2 対応プログラムでもかまいません |
| **DJI のアプリキー** | 無料。[developer.dji.com](https://developer.dji.com/) で取得します。このキーを使って自分でアプリをビルドするので、Android SDK が必要です。ビルド済みの APK はありません |

模擬の機体とは、`--mock` を付けるとブリッジが作り出す架空の機体のことです。

DJI のほかの機体は認識しません。

## できること

- **QGroundControl で機体を見る。** 地図、姿勢、バッテリー、ライブ映像を、ほかの MAVLink の機体と同じように表示します。
- **測量の計画を描き、機体に飛ばせて、地図を作る。** 2026-12-30 に、DJI Mini 4 Pro がこれを 2 回行いました。機体は自分で離陸し、27 枚の写真をすべて撮り、帰還して着陸しました。どちらも約 4 分です。2 回目は、QGroundControl の画面からミッションを送って開始しました。
- **機体を飛ばすプログラムを書く。** pymavlink と標準のメッセージを使います。ミッションを飛ばす方法と、1 秒に何度も速度を送る方法があります。[examples/](examples/) に例が 1 つずつあります。

初期設定では、機体の状態を見るだけです。飛行には 2 か所での許可が必要です。コンピューターでは `--commands` を付け、アプリでも許可します。

このすべてを実際の飛行で試したわけではありません。ミッションは実際に飛びましたが、それは 1 日だけ、1 か所で、無風のときに、同じコードを以前の構成で動かしたものです。速度による操縦と、コマンドによる離陸、着陸、帰還は、機体内蔵のシミュレーターで試しました。何を試し、何を試していないかは、[docs/TESTS.ja.md](docs/TESTS.ja.md) に正確に書いてあります。

### ほかのオープンソースのツールと組み合わせる

飛行の計画から、ほかの人も使える地図まで、どの段階にも既存のツールがあります。

| 段階 | ツール | このブリッジとの組み合わせ |
|---|---|---|
| 飛行を計画する | [DroneTM](https://github.com/hotosm/drone-tm)、または QGroundControl の Survey | DroneTM の計画は**実際に 2 回飛び**、どちらも 27 枚中 27 枚を撮りました。QGroundControl の Survey は、模擬の機体でしか試していません |
| 飛ばす | [QGroundControl](https://qgroundcontrol.com/)、または [pymavlink](https://github.com/ArduPilot/pymavlink) を使うプログラム | QGroundControl からも、自作の小さなプログラムからも**実際に飛びました**。このリポジトリにある pymavlink の例は、模擬の機体でしか試していません |
| 写真から地図を作る | [OpenDroneMap](https://github.com/OpenDroneMap/ODM) | 2 回の飛行の写真で**作成済み**。それぞれ GeoTIFF になりました。[WebODM](https://github.com/WebODM/WebODM) は同じソフトウェアを Web 画面から使えるようにしたものですが、ここでは試していません |
| 地図を共有する | [OpenAerialMap](https://openaerialmap.org/) | 試していません。このような GeoTIFF を、オープンなライセンス (CC BY 4.0) で受け付けています。DroneTM も、自身で写真を処理して地図を渡せますが、これも試していません |

ブリッジが受け持つのは 2 番目の段階だけで、ほかのツールとは直接やり取りしません。計画のファイルを受け取るだけです。写真は、自分でコピーするまで機体のカードに残ります。GPS の位置が入った普通の JPEG なので、変換は要りません。

QGroundControl 以外の MAVLink 対応ソフトウェアも、模擬の機体で試しました。[どのソフトウェアで何が動くか](MAVLINK_COMPATIBILITY.ja.md#ほかのソフトウェアとの組み合わせ)をご覧ください。

## 仕組み

![DJI Mini 4 Pro、DJI の無線、DJI RC-N2、USB、アプリを入れたスマートフォン、Wi-Fi、このブリッジを動かすコンピューター、UDP 上の MAVLink 2、地上局の順につながる。DJI RC-N2、スマートフォン、コンピューターがテレメトリー無線機の代わりになり、安全のための操縦者が DJI RC-N2 を持つ](docs/overview.png)

DJI Mini 4 Pro は MAVLink を話しません。機体のソフトウェアにも手を加えません。ただし DJI は、Android アプリ用の公式ライブラリ Mobile SDK V5 を提供しています。これを組み込んだアプリを、送信機につないだスマートフォンで動かすと、機体の状態を読み取り、機体に指示を出せます。そこで、変換を 2 段階に分けています。

1. **アプリ** ([android/](android/README.ja.md)) は、DJI の SDK を通じて機体の状態を読み取り、値、イベント、ライブ映像をすべて Wi-Fi で送ります。逆向きに指示も受け取りますが、アプリ自身が守らせる制限の範囲に限ります。
2. **ブリッジ** (`src/`、Python) は、それを MAVLink 2 に変換します。単位、軸、高さ、状態に加えて、コマンドやミッションのやり取りも扱います。DJI が教えない値は「不明」として送り、値を作り出すことはありません。

主なものは、次のように対応します。

| MAVLink では | 機体では |
|---|---|
| ミッション | 全体を検査し、DJI 独自のミッションファイル (KMZ) に変換して、**機体自身が**飛びます。ネットワークが切れても飛び続けます |
| 離陸、着陸、帰還 | DJI 自身の機能を使います |
| 速度 | DJI の「virtual stick」(仮想スティック) を使います。速度、高さ、距離はアプリの制限内に収めます |
| ライブ映像 | 機体の H.264 をスマートフォンでエンコードし直し、RTP で送ります |

ブリッジは、PX4 でも ArduPilot でもない機体だと正直に名乗り、何のふりもしません。そのため QGroundControl では、専用のボタンを使って飛ばします。ボタンの定義は [qgc/](qgc/mini4pro.json) のファイルにあります。

**主導権は常に送信機にあります。** 一般的な MAVLink の構成では、テレメトリー無線機を地上局につなぎ、安全のための操縦者 (safety pilot) が送信機を持ちます。ここでは DJI RC-N2、スマートフォン、コンピューターの 3 つを合わせたものが無線機にあたり、DJI RC-N2 は送信機の役目も果たします。つまり、誰かが DJI RC-N2 を持って機体を見守り、一時停止ボタンかスティックですべてを止めます。そのあとは、スマートフォンでロックを解除するまで、コンピューターからの指示を拒否します。

**飛行は自己責任で行ってください。** 一時停止ボタンの使い方を覚え、まず機体内蔵のシミュレーターですべてを試し、その場所の法律を守ってください。

## 試してみる

機体がなくても試せます。同じコンピューターで QGroundControl を開き、[uv](https://docs.astral.sh/uv/) をインストールした状態で、次を実行します。

```
uv run dji-mini4pro-mavlink2 --mock --takeoff-amsl 0
```

模擬の機体が自動で現れます。

## 続きを読む

| | |
|---|---|
| [HOWTO.ja.md](HOWTO.ja.md) | 使い方を順を追って説明します。機体、コマンド、ミッション、カメラ、ライブ映像、自作のプログラム |
| [android/README.ja.md](android/README.ja.md) | アプリのビルド方法、画面の見方、アプリの制限 |
| [MAVLINK_COMPATIBILITY.ja.md](MAVLINK_COMPATIBILITY.ja.md) | MAVLink のすべてのサービスとメッセージ、それぞれの制限 |
| [docs/TESTS.ja.md](docs/TESTS.ja.md) | 実際の飛行やそれ以外で何を試し、何が分かったか |
| [AGENTS.md](AGENTS.md) | コーディングエージェントと、コードを変更する人のための文書 (英語) |

## ライセンス

MIT です。MAVLink のジェネレーターが出力したコードも MIT ライセンスです。他者が作った部分は [THIRD_PARTY.md](THIRD_PARTY.md) にまとめています。DJI の Mobile SDK はこのリポジトリに含まれていません。Gradle が取得し、[DJI 独自のライセンス](https://developer.dji.com/policies/eula/)が適用されます。

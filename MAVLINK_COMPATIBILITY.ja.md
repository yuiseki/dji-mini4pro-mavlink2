# MAVLink との互換性

[English](MAVLINK_COMPATIBILITY.md)

このブリッジが DJI Mini 4 Pro をどのような MAVLink の機体として見せるかを、[MAVLink のマイクロサービス](https://mavlink.io/en/services/)ごとに説明します。いつ何を試し、その途中で何が分かったかは、[docs/TESTS.ja.md](docs/TESTS.ja.md) にあります。

## 一覧

| マイクロサービス | 状態 | 使えるもの | 使えないもの | どこまで試したか |
|---|---|---|---|---|
| [Heartbeat](#heartbeat) (生存通知) | ✅ | 機体とカメラの発見、喪失、再発見 | | 実際の飛行 |
| [Telemetry](#telemetry) (テレメトリー) | ✅ | 姿勢、位置、速度、GPS、バッテリー、ホーム、飛行状態、障害物までの距離 (距離は実機で未確認) | 角速度、対気速度、スロットル。DJI が教えないため | 実際の飛行 |
| [Command](#command) (コマンド) | ✅ | 操縦権の取得、離陸、着陸、帰還、停止、続行、ミッションの開始 | アームだけの操作、指定した場所への移動、離陸時の高さや機首方位の指定 | ミッションの開始は実際の飛行。残りは機体内蔵のシミュレーター |
| [Mission](#mission) (ミッション) | ✅ | アップロード、ダウンロード、開始、進み具合。DroneTM と QGroundControl の Survey の計画に対応 | フェンス、ラリーポイント、途中からの開始 | 実際の飛行 |
| [Camera v2](#camera-v2) (カメラ) | ✅ | 写真、動画、モード、カード、写真 1 枚ごとのメッセージ、ライブ映像 | ズーム、フォーカス、一定時間ごとの連続撮影 | 写真のメッセージとモードは実際の飛行。残りは机の上の機体 |
| [Gimbal v2](#gimbal-v2) (ジンバル) | ✅ | -90～20 度のチルト | ヨーとロール (その軸がない)、角速度の指定、指定した場所に向けること | 机の上の機体 |
| [Standard Modes](#standard-modes) (標準モード) | ✅ | ホールド、帰還、ミッション、着陸、離陸を標準モードとして伝える。DO_SET_STANDARD_MODE で選べる | 周回、巡航、高度維持。QGroundControl は、この種類の機体ではモードの選択肢を出さない | 名前の表示は QGroundControl。離陸と着陸の選択は機体内蔵のシミュレーター。残りは自動テスト |
| [Time Synchronization](#time-synchronization) (時刻同期) | ✅ | テレメトリーの時計による TIMESYNC、SYSTEM_TIME、写真の UTC | 映像には時刻が付かない | 自動テスト、pymavlink と模擬の機体 |
| [Parameter](#parameter) (パラメーター) | 🟡 | 2 つの値の読み取り | 書き込み。意図して拒否 | QGroundControl |
| [Offboard Control](#offboard-control) (外部からの連続制御) | 🟡 | 小さな制限の範囲での速度とヨーの角速度 | 位置、加速度、機首方位、姿勢。いずれも拒否 | 機体内蔵のシミュレーター |
| [Component Metadata](#component-metadata) (コンポーネントのメタデータ) | ✅ | 2 つのパラメーターの意味 | アクション、イベント | QGroundControl |
| [File Transfer](#file-transfer) (ファイル転送) | 🟡 | 上記の説明ファイルの読み取り | 写真はカードに残る。書き込みは意図して拒否 | QGroundControl |

✅ は、ここに挙げた制限の範囲で使えるものです。🟡 は一部だけ使えるものです。

**どこまで試したか**は、確かなものから順に次のとおりです。*実際の飛行*、*機体内蔵のシミュレーター* (実物の DJI Mini 4 Pro が自分は飛んでいると思い込み、プロペラは回らない)、*机の上の機体*、模擬の機体 (`--mock` でブリッジが作り出す架空の機体) を使った *QGroundControl* v5.1.5、*自動テスト*。コマンドとミッションには `--commands` が必要です。

## PX4 でも ArduPilot でもない機体

ブリッジは、自分が何かを `MAV_AUTOPILOT_GENERIC` と正直に名乗ります。PX4 や ArduPilot のふりはしません。その代わり、次の不便があります。

- **QGroundControl** は、このような機体には、離陸、着陸、帰還、一時停止、指定地点への移動、ミッション開始を送りません。[カスタムアクション](https://docs.qgroundcontrol.com/master/en/qgc-user-guide/custom_actions/custom_actions.html)なら送れます。[qgc/mini4pro.json](qgc/mini4pro.json) にボタンの定義があります。地図、計器、Plan View、カメラパネル、映像には何も要りません。
- **MAVSDK** は、ホールド、帰還、offboard、ミッション開始を PX4 の番号で呼び出します。MAVSDK の `modes` プラグインは同じことを標準モードで行うので、使えます。
- **pymavlink** はすべてを送れます。[examples/](examples/) をご覧ください。

詳しくは[ほかのソフトウェアとの組み合わせ](#ほかのソフトウェアとの組み合わせ)にあります。

## Heartbeat

機体 (コンポーネント 1、クアッドローター) とカメラ (コンポーネント 100) から、それぞれ毎秒 1 回送ります。スマートフォンからの最後の通信から 1.5 秒たつと止まります。機体がなければ送りません。「アーム」は、モーターが回っていることを意味します。

## Telemetry

| メッセージ | Hz | MSDK の値 | 制限 |
|---|---|---|---|
| HEARTBEAT | 1 | `AreMotorsOn`, `FCFlightMode`, `VirtualStickEnabled` | 種類はクアッドローター、オートパイロットは generic。最後のテレメトリーから 1.5 秒で止まる |
| ATTITUDE | 10 | `AircraftAttitude` (度) | DJI は角速度を出さないので NaN |
| GLOBAL_POSITION_INT | 5 | `AircraftLocation3D`, `Altitude`, `AircraftVelocity` (NED、m/s) | `--takeoff-amsl` が必要 |
| VFR_HUD | 5 | `AircraftVelocity` | 対気速度は NaN。スロットルには「不明」を表す値がなく、常に 0 |
| GPS_RAW_INT | 2 | `GPSSatelliteCount`, `GPSSignalLevel` | 測位状態は**推定**で、レベル 3 以上を 3D fix とする。DOP は不明。高度は離陸地点からの高さに `--takeoff-amsl` を足したもので、GNSS の高度ではない |
| BATTERY_STATUS | 1 | `ChargeRemainingInPercent`, `CellVoltages`, `Voltage`, `Current`, `BatteryTemperature` | セルごとの電圧がないときは、合計を 1 つのセルとして送る |
| EXTENDED_SYS_STATE | 2 | `IsFlying`, `AreMotorsOn`, `FCFlightMode` |  |
| HOME_POSITION | 0.5 | `HomeLocation` | `--takeoff-amsl` が必要。高度は離陸地点のもの |
| SYS_STATUS | 1 | 上と同じバッテリーの値、`GPSSignalLevel`、`AreMotorsOn` | 載せるのは GPS とモーターだけ。ビジョンセンサーが働いているかどうかは OBSTACLE_DISTANCE で伝える |
| CURRENT_MODE | 0.5 | `FCFlightMode` | AVAILABLE_MODES と対になる |
| OBSTACLE_DISTANCE | 5 | `ObstacleData`, `PerceptionInfo` | 5 度ごとに最も近い距離。機首から時計回りで、12 m まで。詳しくは下に書く |
| SYSTEM_TIME | 1 | | UTC はコンピューターの時計、もう一方の時刻はスマートフォンの時計 |
| STATUSTEXT | 接続時 |  |  |

分からないものは MAVLink の「不明」として送り、値を作り出すことはありません。送る頻度は SET_MESSAGE_INTERVAL で変えられます。上限は 20 Hz です。

**障害物。** ブリッジは、機体のビジョンセンサーに見えているものを伝えます。止まることも、よけることもしません。それは操縦するプログラムの仕事です。

- 前、右、後ろ、左の値は、そのセンサーが働いていると DJI が言う間だけ使います。それ以外は「不明」(65535) と送り、「何もない」(1201) とは決して送りません。地上の Mini 4 Pro はセンサーを切っていて、壁があっても全方向を 60 m と答えます。
- 「何もない」と言うのは 12 m までです。これは左右のセンサーが測れる範囲です。前はもっと遠くまで測れますが、このメッセージでは方向ごとに範囲を変えられません。
- `time_usec` は、DJI がその距離を伝えた時刻です。時計は `time_boot_ms` と同じです。DJI は値が変わったときにしか伝えないので、古い値がまだ正しいこともあります。
- 最初の距離がどの方向のものかは、DJI の文書に書かれていません。機首から時計回りという並びは、DJI のサンプルアプリの描き方から読み取ったものです。**飛行中にはまだ確かめていません**。距離の値そのものも同じです。
- 上と下の距離は送りません。
- QGroundControl は、Fly View の設定で「Show obstacle distance overlay on map and video」を入れると、機体のまわりに距離を描きます。最初は切れています。
- プログラムが操縦している間 (offboard control) にも自分で障害物をよける機体の一覧が、DJI の文書にあります。Mini 4 Pro はその中に入っていません。

**高さ。** DJI の海抜の高さは使えません。同じ場所から離陸して 5 日に分けて撮った写真では、その場所の高さが 182、178、302、157、92 m とばらばらでした。そこで、離陸地点の高さは操作する人が `--takeoff-amsl` で指定します。指定がなければ位置を送らず、ブリッジがそのことを知らせます。

## Command

コマンドはすべて、スマートフォンのアプリにある安全のための層を通り、そこで拒否されることがあります。常に送信機が優先です。

| コマンド | 働き | ACCEPTED の意味 | 制限 |
|---|---|---|---|
| NAV_GUIDED_ENABLE | 操縦権を取る、または返す | 完了した | 以下のすべてに先立って必要。地上では 60 秒続く。同時に持てる地上局は 1 つ |
| NAV_TAKEOFF | 機体自身の離陸機能 | 0.9 m 以上の高さで飛んでいる | 約 1.2 m。高さ、場所、機首方位を指定すると DENIED |
| NAV_LAND | その場に着陸する | モーターが止まった | |
| NAV_RETURN_TO_LAUNCH | DJI の帰還機能 | モーターが止まった | 機体の帰還高度で帰る。ただしホームの近くからは、先にその高度まで上昇しない |
| MISSION_START | アップロード済みのミッションを、離陸も含めて飛ぶ | 機体が開始した | 最初から最後まで通して飛ぶ場合だけ |
| DO_PAUSE_CONTINUE 0 | ミッション、離陸、着陸、帰還を止める | ホバリングしている | |
| DO_PAUSE_CONTINUE 1 | ミッションを続行する | 再び飛んでいる | 送信機側で操縦を引き取ったあとは、スマートフォンでロックを解除するまで不可 |
| COMPONENT_ARM_DISARM | 何もしない | 返ることはない | DENIED。モーターの始動と停止は、離陸と着陸の一部 |

- 終わるまでは、IN_PROGRESS を毎秒 2 回返します。FAILED には理由の文が付きます。スマートフォンが拒否した、送信機で止められた、接続が切れた、時間がかかりすぎた、のいずれかです。
- 同じ要求が繰り返されても、機体に届くのは 1 回です。
- 着陸は、高さ約 0.5 m で、人が左スティックを下に倒し続けるまで待つことがあります。ブリッジはそのことを知らせますが、人の代わりに確認を済ませることはありません。
- これ以外はすべて UNSUPPORTED です。

## Mission

計画は、届いた時点で全体を検査します。それを DJI 独自のミッションファイルに変換し、機体自身が飛びます。ネットワークが切れても飛び続けます。

| 項目 | 変換後の動作 | 拒否するもの |
|---|---|---|
| NAV_TAKEOFF、最初に 1 回だけ | 実際の離陸場所の真上にある最初の点 | 機首方位の指定 |
| NAV_WAYPOINT、離陸地点からの相対高さ | 点。機体はそこで止まる。待ち時間はホバリングになる。到達とみなす半径は使わない | 海抜または地形からの高さ、機首方位の指定、前の点から 0.5 m 未満、制限の外 |
| DO_CHANGE_SPEED | それ以降の速度 (それまでは 3 m/s) | 10 m/s を超えるもの |
| DO_MOUNT_CONTROL | その点でのチルト | ロールとヨー、-90～20 の範囲外 |
| DO_DIGICAM_CONTROL (撮影)、写真 1 枚の IMAGE_START_CAPTURE | その点で写真 1 枚 | 連続撮影、ズーム、フォーカス |
| DO_SET_CAM_TRIGG_DIST (QGC の Survey) | 経路に沿って指定の距離 (m) ごとに止まり、写真を撮る点。指示があれば、始点と終点でも 1 枚ずつ撮る | 1 m 未満 |
| 写真モードへの SET_CAMERA_MODE | 何もしない。開始時にカメラが写真モードになっている必要がある | 動画、survey |
| NAV_RETURN_TO_LAUNCH、最後 | 機体自身の帰還機能。機体の帰還高度で帰る。ホームの近くからはそのときの高さで帰る | |

計画に含まれるこれ以外のものは、その項目と理由を示してすべて拒否します。最後に帰還がなければ、機体は最後の点でホバリングします。送信機との通信が切れると、ホームに帰ります。

| プロトコル | |
|---|---|
| MISSION_COUNT, _REQUEST_INT, _ITEM_INT, _ACK, _REQUEST_LIST, _CLEAR_ALL | アップロードとダウンロード。要求の繰り返しにも対応する。計画を拒否したときは、前の計画が残る。ミッションの飛行中は不可 |
| MISSION_CURRENT, MISSION_ITEM_REACHED | 1 Hz と、各点への到達時。どの点に着いたかは DJI が知らせる |
| MAV_CMD_MISSION_START | KMZ をスマートフォンに渡して開始する。機体が開始すると ACCEPTED |
| DO_PAUSE_CONTINUE | `pauseMission`, `resumeMission` |
| 途中の項目からの開始、フェンス、ラリーポイント、一部だけのリスト | 拒否 |
| 古い形式の MISSION_ITEM | 理由を付けて拒否する。位置が 1 m 以上の単位に丸められるため。正確な位置は MISSION_REQUEST_INT で要求する |

QGroundControl の Survey は、本来は飛びながら写真を撮ります。このブリッジでは 1 枚ごとに機体が止まるので、QGroundControl が示すより時間がかかります。シミュレーターでは 500 点まで使えます。実際の飛行では、スマートフォンが小さなミッションだけを通します。30 点まで、25 m 以内です。測量用の許可では、高さ 40 m 以上で 120 点まで、150 m 以内です ([使い方](HOWTO.ja.md#ミッション)を参照)。

## Camera v2

| メッセージまたはコマンド | MSDK の値 | 制限 |
|---|---|---|
| CAMERA_INFORMATION | | 焦点距離は写真から得た 6.72 mm。センサーと画像の大きさは不明とする。`--commands` がなければ、何の機能もないと伝える |
| CAMERA_SETTINGS | `CameraWorkMode` | 写真か動画か。ズームとフォーカスは不明 |
| CAMERA_CAPTURE_STATUS | `IsShootingPhoto`, `IsRecording`, `RecordingTime`, `SDCardRemainSpace` | 写真の枚数は、ブリッジの起動後に数えたもの |
| STORAGE_INFORMATION | `CameraSDCardInserted`, `CameraSDCardState`, `SDCardTotalSpace` | "NORMAL" 以外の状態は、すべて使用不可とする |
| CAMERA_IMAGE_CAPTURED | `IsShootingPhoto` が true から false に変わること | 送信機で撮った写真でも送る。位置と角度は、シャッターが動き始めたときのもの。UTC はコンピューターの時計で、GPS の時刻ではない。ファイル名はない。位置がなければ送らない |
| VIDEO_STREAM_INFORMATION, _STATUS | | `--video` を付けたとき |
| IMAGE_START_CAPTURE | `KeyStartShootPhoto` | 写真 1 枚。連続撮影は DENIED。スマートフォンが受け付けると ACCEPTED、撮影が終わると CAMERA_IMAGE_CAPTURED |
| VIDEO_START_CAPTURE, VIDEO_STOP_CAPTURE | `KeyStartRecord`, `KeyStopRecord` | `IsRecording` が変わると ACCEPTED |
| SET_CAMERA_MODE | `KeyCameraMode` | `CameraWorkMode` が変わると ACCEPTED |

ライブ映像は、スマートフォンの H.264 を RTP で送るもので、`--video` を付けたときに使えます。QGroundControl では "Low Latency Mode" (低遅延モード) が必要です。ズーム、フォーカス、タイムラプス、CAMERA_FOV_STATUS は扱いません。

## Gimbal v2

ArduPilot と同じく、機体のコンポーネントに属するジンバル 1 です。

| メッセージまたはコマンド | MSDK の値 | 制限 |
|---|---|---|
| GIMBAL_MANAGER_INFORMATION, _STATUS, GIMBAL_DEVICE_ATTITUDE_STATUS | `GimbalAttitude`, `YawRelativeToAircraftHeading` | 軸はピッチの 1 つ。-90～20 度 (機体ではなくスマートフォンの制限) |
| DO_GIMBAL_MANAGER_CONFIGURE | なし | ジンバルを操作できる地上局は、同時に 1 つ |
| DO_GIMBAL_MANAGER_PITCHYAW | `KeyRotateByAngle` | 角度の指定。角速度、格納、中立は DENIED。ヨーの軸がないので、ヨーの値は見ない。QGC がクリックのたびにヨーも送ってくるため |

GIMBAL_MANAGER_SET_ATTITUDE (QGroundControl のジョイスティックのボタン) と ROI は扱いません。

## Standard Modes

AVAILABLE_MODES は、DJI のモードを名前付きで一覧にします。現在のモードは、CURRENT_MODE と heartbeat が伝えます。

| 標準モード | DJI のモード | DO_SET_STANDARD_MODE と同じ働きをするもの |
|---|---|---|
| POSITION_HOLD | GPS_ATTI | DO_PAUSE_CONTINUE 0 |
| SAFE_RECOVERY | GO_HOME | NAV_RETURN_TO_LAUNCH |
| MISSION | NAVI_GO | MISSION_START、または一時停止中のミッションの続行 |
| LAND | AUTO_LANDING | NAV_LAND |
| TAKEOFF | AUTO_TAKE_OFF | NAV_TAKEOFF |

決まりは、対応するコマンドと同じです。`--commands` が必要で、先に操縦権を取っておきます。機体がすでにそのモードなら ACCEPTED です。ほかの標準モードは FAILED です。モード番号は、DJI の番号に 100 を足したものです。pymavlink と、それを使うソフトウェアは、どのマルチコプターのモード番号も ArduCopter のものとして読みます。そのため、DJI の 6 (ホバリング) が RTL と表示されていました。DJI のほかのモードはすべて `NON_STANDARD` で、"not user selectable" (利用者は選べない) とします。`--commands` がなければ、全部のモードがこの扱いになります。モード番号を指定する DO_SET_MODE は UNSUPPORTED です。

## Time Synchronization

`time_boot_ms` はスマートフォンの時計です。TIMESYNC にも同じ時計で答えますが、ブリッジ側から分かる範囲の精度です。ネットワークを最も速く通ったときの時間だけ、数ミリ秒遅れます。SYSTEM_TIME は、この時計と UTC を一緒に伝えます。CAMERA_IMAGE_CAPTURED には、スマートフォンがシャッターを知った時刻が UTC で入ります。**この UTC は、ブリッジを動かすコンピューターの時計で、GPS の時刻ではありません。** そのため、正確さはそのコンピューターの時計合わせ次第です。RTP の映像には、これらのどの時計とも対応付ける情報がありません。

## Parameter

RTH_HEIGHT と HEIGHT_LIMIT を読み取れます。PARAM_SET には、変わらない値をそのまま返します。機体の設定は、送信機を持つ人が決めるものだからです。

## Offboard Control

SET_POSITION_TARGET_LOCAL_NED で、速度と、必要ならヨーの角速度を送ります。[examples/fly_velocities.py](examples/fly_velocities.py) が使い方の例です。`--commands` を付け、先に操縦権を取り、機体が飛んでホバリングしている必要があります。

- **座標系:** BODY_NED、BODY_OFFSET_NED、BODY_FRD は、機体から見た向きです。LOCAL_NED と LOCAL_OFFSET_NED は、北と東です。下向きが正です。
- **拒否するもの:** 位置、加速度、機首方位、一部の成分が欠けた速度、ほかの座標系、SET_POSITION_TARGET_GLOBAL_INT、SET_ATTITUDE_TARGET。MAVLink には、このような目標値 (setpoint) に答える仕組みがありません。そのため、理由は STATUSTEXT で伝えます (最後の 2 つには何も返しません)。
- **最初の速度でスティックの操作権を取ります。** その前にモードを選ぶ必要はありません。
- **5 Hz 以上で送ってください。** 0.4 秒間届かないと、機体はホバリングします。2 秒たつと、ブリッジがスティックの操作権を返します。3 秒たつと、スマートフォンが自分で返します。
- **何を求めても、スマートフォンが制限します。** アプリを飛行用に起動したときの制限は、1 m/s、速度による操縦を始めた場所から 10 m、高さ 10 m です。
- **一度止めると、止まったままになります。** ほかのコマンドを送ったあとや、人がスティックか一時停止ボタンで操縦を引き取ったあとは、目標値を無視します。プログラムが 2 秒間何も送らずにいると、再び受け付けます。人が操縦を引き取ったあとは、スマートフォンでのロック解除も必要です。

アプリのこの部分は、別のプログラムからの速度の指示で、実際の飛行で人を追いかけたことがあります。このブリッジを通す経路では、実物の DJI Mini 4 Pro を内蔵のシミュレーターで操縦しましたが、実際にはまだ飛んでいません。QGroundControl はこの機能を使いません。

## Component Metadata

COMPONENT_METADATA は `mftp:///general.json` を指し、そのファイルが `parameter.json` を指します。`parameter.json` には、2 つのパラメーターの名前、単位、意味が入っています。どちらのファイルも mavlink/mavlink のスキーマに従っています。古い COMPONENT_INFORMATION は UNSUPPORTED です。

## File Transfer

読み取り用の MAVLink FTP です。一覧、オープン、読み取り、バースト読み取り、チェックサムに対応します。あるのは、ブリッジが作る上の 2 つのファイルだけです。コンピューターやスマートフォンのディスクにあるものには、一切届きません。書き込みになる操作は、すべて FILE_PROTECTED で拒否します。写真は USB で機体から取り出します。

## ほかのソフトウェアとの組み合わせ

ブリッジと、その模擬の機体で試しました。試すのに使ったプログラムは `interop/` にあります。詳しくは [docs/TESTS.ja.md](docs/TESTS.ja.md#ほかのソフトウェアとの組み合わせ) をご覧ください。どれも実機では試していません。

| ソフトウェア | 機体を見る | ミッションを送る | 飛ばす | 知っておくこと |
|---|---|---|---|---|
| [pymavlink](#pymavlink-2450) 2.4.50 | ✅ | ✅ | ✅ | このリポジトリの例で使っている |
| [MAVSDK](#mavsdk-480-for-python) 4.8.0 for Python | ✅ | ✅ | ✅ | `action.hold` などではなく `modes` を使う |
| [MAVProxy](#mavproxy-1875) 1.8.75 | ✅ | ✅ | ✅ | コマンドは `long` で入力する |
| [MAVLink Server](#mavlink-server-0111) 0.11.1 | ✅ | ✅ | ✅ | Web のプログラム向け。**ポートは自分のコンピューターの中だけに開く** |
| [MAVROS](#mavros-2180-ros-2-jazzy) 2.18.0 | ✅ | ✅ | ✅ | `cmd_vel` も使える |
| [MAVLink Camera Manager](#mavlink-camera-manager-t3264) t3.26.4 | 映像を受け取る | | | ブリッジの映像をほかの相手に見せる |
| [Mission Planner](#mission-planner-1383) 1.3.83 | ✅ | ✅ | ❌ | 操縦権を取るボタンがない |

どのソフトウェアでも、先に NAV_GUIDED_ENABLE (92) に 1 を付けて送り、操縦権を取る必要があります。ミッションの点では、機首方位に「成り行きに任せる」を表す NaN を指定します。0 は北という意味になり、この機体には指示できません。

### pymavlink 2.4.50

使えるもの: ブリッジが提供するすべての機能。`mavutil`、`mavwp`、`mavparm`、`mavftp`、`mavlogdump` からも使えます。dialect は `common` と `ardupilotmega` です。

| | |
|---|---|
| `flightmode` | `Mode(106)` のように表示される。pymavlink が知っているのは PX4 と ArduPilot のモードだけ。`set_mode()` で選べるモードは、この機体にはない |
| `mavparm.mavset()` | 成功したと返し、新しい値を保持する。実際にはブリッジが拒否している。`param_fetch_one()` で問い合わせ直すこと |
| AVAILABLE_MODES, CURRENT_MODE, COMPONENT_METADATA | 未知のメッセージとして届く。2.4.50 がこれらのメッセージより古いため。`packet_loss()` はこれらを損失として数える |

### MAVSDK 4.8.0 for Python

使えるもの: `telemetry`、`param` (読み取り)、`ftp` (読み取り)、`component_metadata`、`modes`、QGroundControl の計画を使う `mission_raw`、`camera`、`gimbal`、`offboard.set_velocity_body`、`action.land`。

| | 代わりの方法 |
|---|---|
| 操縦権を取る呼び出しがない | 機体を動かすものより先に、`mavlink_direct` で NAV_GUIDED_ENABLE を送る |
| `action.takeoff()` は 2.5 m を求めるので DENIED になる | 一度 `action.set_takeoff_altitude(0)` を呼ぶ。または `modes.set_mode("Takeoff")` |
| `action.hold()`, `action.return_to_launch()`, `mission_raw.start_mission()` | `modes.set_mode("Position")`, `("Safe Recovery")`, `("Mission")` |
| `offboard.start()` と `stop()` は UNKNOWN の例外を出す | それでも目標値は送られ、機体はそのとおりに飛ぶ。`stop()` で終わる |
| `telemetry.health_all_ok` は決して true にならない | `health.is_global_position_ok`。DJI はキャリブレーションについて何も教えない |
| `telemetry.flight_mode` は常に不明 | `modes.current_mode` |
| `param.set_param_*` は TIMEOUT で終わる | 書き込みは意図して拒否している |
| `action.arm()`, `goto_location()` | 対応していない |

### MAVProxy 1.8.75

使えるもの: テレメトリー (`status`)、`param show`、`ftp list`、`wp load` と `wp list`、`velocity`。ブリッジのコマンドは、すべて `long` で送れます。まず `long NAV_GUIDED_ENABLE 1` を送り、続けて `long MISSION_START`、`long NAV_TAKEOFF`、`long NAV_LAND`、`long NAV_RETURN_TO_LAUNCH`、`long DO_PAUSE_CONTINUE 0` を使います。

| | |
|---|---|
| `wp load` が "a heading of its own" (独自の機首方位) で拒否される | ウェイポイントファイルでは、点の 4 番目の値が機首方位で、0 は北を表す。「成り行きに任せる」なら `nan` と書く。先頭にホームの行を入れないこと。それは ArduPilot の流儀 |
| `mode RTL`, `arm throttle` | 拒否される。MAVProxy が知っているのは ArduPilot のモードだけ。`long` を使う。標準モードなら `long 262 5` |
| `Mode(106)` と表示され、開始時に "fence breach" (フェンス逸脱) と出る | 前者は DJI の P-GPS。後者は、この機体がフェンスについて何も伝えないというだけの意味 |

### MAVLink Server 0.11.1

Web のプログラム向けの [bluerobotics/mavlink-server](https://github.com/bluerobotics/mavlink-server) です。使えるもの: REST での機体、パラメーター、メッセージ、ファイル転送。REST でのコマンド。WebSocket でのテレメトリーと、アップロードから着陸までのミッション全体。

- **`--web-server 127.0.0.1:8080` を付けて起動してください。** 初期設定ではネットワーク全体に開いていて、誰が接続しても身元を確かめません。ブリッジは同じコンピューターからのコマンドしか受け付けませんが、このサーバーはそのコンピューターで動いています。そのため、サーバーのポートに届く人なら誰でも、機体を飛ばせることになります。
- JSON には NaN がありませんが、ミッションで「機首方位の指定なし」を表すには NaN が必要です。サーバーは JSON5 を読むので、`NaN` をそのまま送ってください。
- 送るメッセージには、機体の 1 ではなく、自分用の system id を使ってください。

### MAVLink Camera Manager t3.26.4

[mavlink/mavlink-camera-manager](https://github.com/mavlink/mavlink-camera-manager) は、ブリッジの映像を受け取り、Web ページなどのほかの相手に提供できます。使えるもの: ソースを `Redirect`、アドレスを `udp://127.0.0.1:5600` としたストリーム。テスト映像で試しました。このとき機体のカメラは 2 つになります。100 はブリッジのカメラで、写真と動画を撮ります。106 は Camera Manager のカメラで、映すだけです。どちらも自分宛ての要求にだけ答えます。

- ポート 5600 で受信できるのは、同時に 1 つだけです。同じコンピューターでは、Camera Manager か QGroundControl のどちらか一方で、両方は使えません。
- ブリッジと Camera Manager はどちらも MAVLink を話すので、両者をつなぐものが必要です。MAVLink Server を `udpserver:127.0.0.1:14550 tcpserver:127.0.0.1:5777` で、Camera Manager を `--mavlink=tcpout:127.0.0.1:5777` で起動します。
- Camera Manager の Web ページも、`--rest-server 127.0.0.1:6020` を付けて起動しないかぎり、ネットワーク全体に開いています。

### MAVROS 2.18.0 (ROS 2 Jazzy)

`mavros_node` を `fcu_url:=udp://127.0.0.1:14550@` で起動します。PX4 用と ArduPilot 用の launch ファイルは、この機体には使えません。使えるもの: `state`、`global_position`、`imu/data` (姿勢だけ)、`battery`、`home_position`、`extended_state`、`mission/push`、`pull`、`clear`、`reached`、すべての値を 0 にした `cmd/takeoff`、`cmd/land`、`setpoint_velocity/cmd_vel`。

| | |
|---|---|
| 先に操縦権を取る必要がある | `cmd/command` で command 92、`param1: 1` を送る |
| 離陸と着陸が `success: False, result: 5` を返す | 5 は「進行中」の意味で、MAVROS はその先を待たない。終わりは `extended_state` で確かめる |
| ミッションの開始 | `cmd/command` で command 300 を送る。各ウェイポイントの機首方位は NaN にする |
| `set_mode`, `cmd/arming` | 拒否される。MAVROS が知っているのは PX4 と ArduPilot のモードだけ。`state.mode` は `CMODE(106)` となる |
| `cmd_vel` | ROS の流儀どおり、東と北。5 Hz 以上で送る。[Offboard Control](#offboard-control) の制限も当てはまる |

### Mission Planner 1.3.83

2026-12-28 の [Linux 用開発ビルド](https://github.com/ArduPilot/MissionPlanner/releases/tag/linux-latest)で試しました。Windows 版は試していません。UDP、ポート 14550 で接続します。使えるもの: 姿勢、高さ、速度、位置と軌跡、バッテリー、GPS、パラメーター。ミッションの Load File (ファイルの読み込み) と Write (書き込み)。

| | |
|---|---|
| 機体を飛ばす操作は、この画面からは何も始められない | NAV_GUIDED_ENABLE を送るボタンがない。ミッションは別のプログラムから開始する。その飛行は Mission Planner に表示される |
| "Write" が INVALID_PARAM4 で拒否される | 離陸と各ウェイポイントの P4 の欄、またはファイルに `NaN` と書く。`nan` は通じない |
| モードが "Unknown"、対気速度が `NaN` と表示される | Mission Planner が知っているのは ArduPilot のモードだけ。DJI は対気速度を教えない |

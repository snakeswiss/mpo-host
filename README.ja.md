[English](README.md) | 日本語

# MPO Host

MPO Host は、METAL GEAR SOLID PORTABLE OPS（以下 MPO）と PORTABLE OPS PLUS（以下 MPO+）のゲームを、あなたが借りた Linux サーバーから SaveMGO 上で24時間ホストし続けるためのものです。空いた席はボット（**ドール**）が埋め、本物のプレイヤーと同じルールでプレイします。デスクトップ用のプログラムがすべてをセットアップします。1ページ入力して GO を押すだけです。

**ダウンロード：** [Windows](https://github.com/snakeswiss/mpo-host/releases/latest/download/MPO_Host_windows.zip) | [Linux](https://github.com/snakeswiss/mpo-host/releases/latest/download/MPO_Host_linux-x86_64.tar.gz)（build 1.00 beta 3u、2027年1月2日）。これと自分のディスク、借りたサーバーがあれば、ドールのいる自分のルームを立てられます。

![WESTERN WILDERNESS で敵を探し、狙い、ヘッドショットを決めるドール](docs/img/play/headshot.gif)

> SaveMGO コミュニティによる無料・非営利のファンプロジェクトです。株式会社コナミデジタルエンタテインメント（Konami Digital Entertainment Co., Ltd.）および Sony Interactive Entertainment とは関係がなく、両社による推奨、後援、承認を受けたものではありません。METAL GEAR、METAL GEAR SOLID および KONAMI は、株式会社コナミデジタルエンタテインメントの商標または登録商標です。PSP および PlayStation は株式会社ソニー・インタラクティブエンタテインメント（Sony Interactive Entertainment Inc.）の登録商標です。
>
> **このリポジトリとそのダウンロードには、ゲームのコードもデータも一切含まれていません。** ホストは**あなた自身のサーバー上で、あなた自身のディスクから**ビルドされます。そこからビルドされたものは、あなた自身が使うためのものであり、他の人と共有するためのものではありません。

## 概要

**ホスト**は、あなたのディスクからビルドしたゲーム自身のコードで、画面を持たずに動きます。SaveMGO のロビーにルームを立て、PSP と PPSSPP のプレイヤーは、ほかのルームと同じように参加できます。標準ではホスト自身はプレイせず、席も使いません。

**ドール**は、空いた席に入るボットです。1体ごとにゲームが1つ動き、仮想のプレイヤーがボタンを操作しています。

- ドールが知っているのは、プレイヤーが知ることだけです。自分の画面とチームのレーダーです。壁越しに狙うことも、位置を読み取ることもなく、反応が人間より速くなることもありません（最高レベルで 0.25 秒、待ち構えている相手には 0.15 秒）。
- 止まりません。横ステップや走りで位置を変え、ロックオンし、主観で頭に3発撃って、またすぐに動きます。左右に動きながら撃ち、RPG-7 で倒した相手にはリボルバーで追い打ちをかけ、グレネードも投げ、物陰でリロードします。
- どのルールでも目的に沿って行動します：DEATHMATCH、TEAM DEATHMATCH、CAPTURE MISSION、TEAM CAPTURE MISSION、SHOOTING RANGE。リアルコンバットでは、プレイヤーと同じようにフルトン回収や白旗で兵士を守ります。
- あいさつ、敬礼、チームの無線に応えます。
- 最初から強く、相手に合わせて変わります。強い相手には上がり、弱い相手には下がります。1から10の固定レベルにもできます。
- 本物のプレイヤーが席を必要とするときは退出します。ルームに本物のプレイヤーがいない間は、ドール同士で戦わずに待ちます。
- 名前は SAVEMGO_BOT_1、SAVEMGO_BOT_2 のようになり、ホストが変えない限りボットだとすぐに分かります。

**MPO Host** は、SSH 経由でインストール、設定、監視を行うプログラムです。Windows と Linux で動き、日本語を含む11言語に対応しています。言語は OPTIONS の LANGUAGE で切り替えます。このページでは、ボタンやページの名前を英語表示のまま書いています。

| | |
|---|---|
| ![ネイキッド・スネークを使うドール](docs/img/play/snake.gif) | ![ジーンを使うドール](docs/img/play/gene.gif) |
| 敵を探すネイキッド・スネーク | 物陰から飛び出すジーン |

## ソースについて

ホストに必要なものは、すべてこのリポジトリにあります。デスクトップ用のプログラム、ドールの頭脳と移動、サーバー側のスクリプト、そしてホストプログラムのソース（`engine/`、PPSSPP を利用）です。ホストプログラムは、あなたのサーバーがあなた自身のディスクを使ってビルドします。

次の3つの小さな部分だけは、ソースではなくコンパイル済みで入っています（[`prebuilt/`](prebuilt/README.md)）。ロビー側、セーブデータの処理、SaveMGO のカスタムマップを読み込む部分です。SaveMGO のサーバーとプラグインのコードは、ここにはありません。

## 必要なもの

- ホストするゲームの**自分のディスクのイメージ**（`.iso` または `.cso`）。MPO または MPO+ の日本版、北米版、欧州版のいずれか1枚で足ります。
- 同じディスクで作った、最初のミッションをクリアした後の**セーブデータ**（`PSP/SAVEDATA/ULJM05261001` のようなフォルダー）。
- 自分がプレイするものとは別の、**ホスト用の SaveMGO アカウント**。ゲームの中で作ります（INFRASTRUCTURE から CREATE ACCOUNT）。ドールには要りません。
- **Linux サーバー**：[借りるサーバーの選び方](#借りるサーバーの選び方)を参照。
- プログラムを動かす PC：Windows 10 または 11（64ビット）、または Linux。

## クイックスタート

1. サーバーを借ります。条件は x86-64、**Ubuntu 24.04**、root 権限、2コアとメモリ 4 GB 以上、空きディスク 10 GB、パブリック IPv4、UDP 5730 から 5733 が開いていることです。アドレスとパスワードが届きます。
2. MPO Host（Windows 版または Linux 版）をダウンロードし、フォルダーごと展開して、`MPO Host.exe`（Windows）または `MPO-Host`（Linux）を起動します。QUICK SETUP のページが開きます。
3. ページを入力して **GO** を押します。入力するのは、サーバーのアドレスとパスワード、ホストの SaveMGO アカウント、ディスクイメージ、セーブデータです。

GO を押すと、すべてがインストールされ、ルームが立ち、ドールが入ります。初回はサーバーがあなたのディスクからホストをビルドします。4コアで約12分、2コアで約30分かかり、これにディスクイメージの送信時間が加わります。アップデートは1、2分で終わります。途中で失敗した場合は、理由とどうすればよいかがページに表示されます。もう一度 GO を押すと、そこから再開します。

| | |
|---|---|
| ![QUICK SETUP：1ページと GO](docs/img/mpohost/ja/quick_setup.png) | ![QUICK SETUP の実行中](docs/img/mpohost/ja/quick_setup_running.png) |
| 1ページ入力して GO | ステップが順番に進みます |

まず友だちとだけ試したいときは、このページでルームにパスワードを付けます。ルームがオンラインになれば、PC の電源を切ってもかまいません。

## しくみ

```
   あなたの PC                    借りたサーバー                                 SaveMGO
┌────────────┐   SSH    ┌──────────────────────────────────────┐             ┌───────────┐
│  MPO Host  │ ───────► │  host: game, no screen, no seat      │ ──────────► │   lobby   │
│ (program)  │          │  doll 1 ┐                            │             └─────┬─────┘
└────────────┘          │  doll 2 ├ own game + brain           │                   │
                        │  doll 3 ┘                            │ ◄──────────  PSP / PPSSPP
                        └──────────────────────────────────────┘   UDP 5730
```

- ルームは6席です。1席はいつも本物のプレイヤーのために空けてあります。プレイヤーが1人なら最大4体、2人なら3体のドールがいます。
- ドールは、サーバーの中だけにある専用の小さなロビーから参加します。SaveMGO からは見えず、アカウントも成績もありません。
- ルームは標準で**ランクなし**です。成績はサーバーの外に出ません。ランクありのリアルコンバットはホストが選べます。その場合も、数えられるのは本物のプレイヤーの成績だけです。
- ルームが失われたりサーバーが再起動したりしても、ホストは自動で戻ります。
- マップリストにはすべてのマップを入れられます。自分のディスクにあるマップと、MPO+ では SaveMGO のカスタムマップ（TANKER DECK、HELIPORT、GROZNYJ GRAD、SHAGOHOD'S HANGAR など）です。カスタムマップはサーバーが自動で取得し、ドールはどのマップでも動けます。

## 借りるサーバーの選び方

プレイヤーはあなたのサーバーに接続するので、サーバーの場所でプレイヤーの ping が決まります。どのルームも同じ SaveMGO のロビーに表示されるので、地域ごとの名前（`EU PLUS 1`、`US PLUS 1`、`JP PLUS 1`）を付けてください。

ホストもドールも、それぞれがゲーム1つ分です。1コアで4つ動きます。満員のルームはホスト1つとドール4体、つまりゲーム5つ分です。MPO Host は、サーバーが支えられる数を超えて起動しません。

| 地域 | サーバー | 場所 | コア、メモリ | 満員のルーム数 | 月額 |
|---|---|---|---|---|---|
| 日本 | ConoHa VPS 4 GB | 東京 | 4、4 GB | 3 | 3,608 円 |
| 日本 | Vultr Regular 2 vCPU | 東京、大阪 | 2、4 GB | 1 | 20 USD |
| 日本 | Vultr Regular 4 vCPU | 東京、大阪 | 4、8 GB | 3 | 40 USD |
| ヨーロッパ | Hetzner CX23 | ドイツ、フィンランド | 2、4 GB | 1 | 5.49 EUR |
| ヨーロッパ | Hetzner CX33 | ドイツ、フィンランド | 4、8 GB | 3 | 8.49 EUR |
| アメリカ | OneProvider EPYC 2 vCores | アッシュバーン | 2、8 GB | 1 | 22 USD（通常 37） |
| アメリカ | OneProvider EPYC 4 vCores | アッシュバーン | 4、16 GB | 3 | 40 USD（通常 50） |
| アメリカ | Hetzner CPX21 | アッシュバーン、ヒルズボロ | 3、4 GB | 2 | 37.49 USD |

料金はすべて**月額**で、2026年12月に確認したものです。Hetzner と Vultr は税抜き（Hetzner は IPv4 アドレスが約 0.50 EUR 別）、ConoHa は税込みです。料金も在庫も変わり、Hetzner の一番安いプランは売り切れていることもあります。注文する前に各社のサイトで確認してください。

日本のプレイヤー向けには、東京か大阪のサーバーをおすすめします。Vultr のサイトは英語、ConoHa のサイトは日本語です。

条件を満たしていれば、ほかの事業者でもかまいません。x86-64（Hetzner の CAX のような **Arm は不可**）、Ubuntu 24.04、2コア、メモリ 4 GB、空きディスク 10 GB、パブリック IPv4、受信の UDP 5730 から 5733。1台だけにするなら、米国西部は日本とアメリカの両方に届きます。アッシュバーンはヨーロッパに近い場所です。

支払いを止めるには、事業者のサイトでサーバーを削除してください。ホストが動いていなくても、借りているサーバーには料金がかかります。

## スクリーンショット

| | |
|---|---|
| ![ダッシュボード](docs/img/mpohost/ja/dashboard.png) | ![プレイヤー](docs/img/mpohost/ja/players.png) |
| DASHBOARD：ルーム、マップ、参加者 | PLAYERS：プレイヤーとドール。キック、ブラックリスト、ホワイトリスト |
| ![ドール](docs/img/mpohost/ja/dolls.png) | ![ドールエディター](docs/img/mpohost/ja/doll_editor_unit.png) |
| DOLLS：人数、強さ、名前、指示 | DOLL EDITOR：最大4人の兵士、スキルと武器 |
| ![CREATE GAME](docs/img/mpohost/ja/create_game.png) | ![Game Report](docs/img/mpohost/ja/game_report.png) |
| CREATE GAME：ゲームのすべての設定、最大16ラウンド | GAME REPORT：何が起きたかを時刻付きで |

## うまくいかないとき

- **UDP ポートが閉じている（P519）**：事業者のファイアウォールで UDP 5730 の受信を許可し、START HOST を押します。
- **アカウントが拒否される**：同じ ID とパスワードをゲームの中で試してください。使えるのは大文字と数字だけです。
- **ルームが見えない**：同じゲームで探してください。MPO+ のルームは MPO には表示されません。
- **ルーム一覧に C.BASE と出る**：ゲーム本来のマップは、どのホストでもすべて C.BASE と表示されます。ラウンドは選んだマップで行われます。
- それ以外：LOG のページの **SAVE A PROBLEM REPORT**。アカウント、パスワード、アドレス、プレイヤー名は隠されます。

サーバーを借りるところから遊ぶまでの詳しいガイドは、プログラムに付いています（英語の [`README.txt`](panel/guide/README.txt)）。

## 自分でビルドする

自分で何かをビルドする必要はありません。QUICK SETUP があなたのサーバー上でホストをビルドします。プログラムを自分でビルドする場合は、Ubuntu 24.04 で次のコマンドを使います。

```bash
git clone https://github.com/snakeswiss/mpo-host.git && cd mpo-host
bash host/make_package.sh --public --out out/server --label source    # server package
SERVER_PKG=$PWD/out/server bash panel/build_linux.sh                  # Linux
SERVER_PKG=$PWD/out/server bash panel/build.sh                        # Windows (needs g++-mingw-w64-x86-64)
```

ディスクからビルドしたホストにはゲームのコードが含まれています。自分のサーバーだけで使ってください。

## ドキュメント（英語）

| ファイル | 内容 |
|---|---|
| [`panel/guide/README.txt`](panel/guide/README.txt) | ガイド：最初から最後まで、日々の使い方、うまくいかないとき |
| [`panel/README.md`](panel/README.md) | プログラム：すべてのページ |
| [`host/README.md`](host/README.md) | サーバー側：動いているもの、設定、コマンド |

## クレジットとライセンス

METAL GEAR ONLINE と PORTABLE OPS を生かし続けている SaveMGO と SaveMPO のコミュニティに感謝します。

MPO Host 自身のコードは GPL バージョン 2 以降です（[`LICENSE`](LICENSE)）。

プログラムは Dear ImGui（MIT）、GLFW（zlib）、libssh2（BSD-3-Clause）、OpenSSL（Apache-2.0）、stb（MIT）と、フォント Barlow Condensed、Fira、M PLUS 1p（SIL Open Font License 1.1）を使っています。ホストは PPSSPP（GPL-2.0-or-later）を使ってビルドされ、ドールの移動には Recast & Detour（zlib）を使っています。各ライセンスはパッケージの `licenses` フォルダーとソースの中にあります。

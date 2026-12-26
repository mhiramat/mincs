"""Chapter 7: Single-Application Bundling with polecat (7 slides)."""

from diagrams import callout, card, code_block, diagram_box, steps_list, svg_polecat_bundle

CH = "07. アプリケーション単体コンテナ化：polecat"

SLIDES = [
    # Slide 54: Section 07
    {
        "kind": "section",
        "ch_num": 7,
        "chapter": CH,
        "title": "アプリケーション単体コンテナ化：polecat",
        "en_title": "Dynamic File Trapping (minc-trapper) & Self-Executable SquashFS Bundles",
        "goals": [
            "OSイメージ全体ではなく「実行時に参照された最小ファイル群」だけをパッケージ化する発想を理解する",
            "minc-trapper が strace・ELF解析・シェバング追跡・ポート/FD監視で依存を網羅する仕組みを追える",
            "polecat が生成する自己実行型シェル＋SquashFS バンドルの構造と root/ルートレス実行方式を説明できる",
        ],
    },
    # Slide 55: Minimal App Container Concept
    {
        "chapter": CH,
        "title": "最小コンテナの発想：アプリと最小依存だけを 1 ファイルに固める",
        "tag": "設計思想",
        "body_html": (
            '<div class="lead">通常のコンテナイメージにはシェル・パッケージマネージャ・未使用ライブラリなど大量のファイルが含まれます。<strong><code>polecat</code></strong> は「実際に実行して触れたファイルだけ」を抽出し、<strong>MINCS 本体すら未導入の Linux で動く 1 ファイルの自己実行コンテナ</strong>を作ります。</div>'
            '<div class="cols-3">'
            + card("1. 極小フットプリント", (
                "<p>攻撃面（未使用ツール・不要ライブラリ）を劇的に削減し、SquashFS（<code>zstd</code> / <code>gzip</code>）で高圧縮。</p>"
                "<p>例：単体 CLI ツールや軽量サーバが数 MB の 1 ファイルに収まる。</p>"
            ), "indigo")
            + card("2. MINCS ランタイム同梱", (
                "<p>抽出先の <code>/opt/libexec/</code> に <code>minc-exec</code> / <code>core</code> / <code>coat</code> / <code>leash</code> をそのまま埋め込む。</p>"
                "<p>配布先ホストに Docker も MINCS も不要！</p>"
            ), "teal")
            + card("3. そのまま実行可能な CLI", (
                "<p>生成物 <code>app.sh</code> は <code>-p</code>, <code>-b</code>, <code>-n</code>, <code>-B</code>, <code>--readonly</code>, <code>--info</code> 等の <code>minc</code> 互換オプションをそのまま受け付ける。</p>"
            ), "amber")
            + '</div>'
            + '<div style="margin-top:6px;">'
            + diagram_box(svg_polecat_bundle(), "図 7-1: polecat のビルドパイプラインと自己実行型シェル＋SquashFS バンドル構造")
            + '</div>'
        ),
    },
    # Slide 56: minc-trapper Deep Dive
    {
        "chapter": CH,
        "title": "libexec/minc-trapper：動的依存ファイル・ELF・シェバング完全収集",
        "tag": "依存抽出エンジン",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + steps_list([
                "<strong><code>strace</code> による実アクセス記録</strong>: <code>MINC_DEBUG_PREFIX=\"strace -f -q -e trace=file -o $TRACEOUT\"</code> を付けてコンテナ内で対象コマンドを実行。失敗した <code>-1</code>（<code>ENOENT</code> 等）探索を除外し、実際に開かれたパスだけ抽出。",
                "<strong>シンボリックリンクと重複の厳密処理</strong>: 相対/絶対ディレクトリシンボリックリンクを正規化保持しつつ、<code>upperdir</code> 既存ファイルの二重コピーや <code>EXCLUDE_PATHS</code> / <code>--exclude</code> を除外。",
                "<strong>推移的 <code>#!</code> シェバング解決</strong>: スクリプト先頭の <code>#!/usr/bin/env python3</code> 等を再帰追跡し、インタプリタ本体を取り込む。",
                "<strong>アーキ非依存の ELF 依存解決</strong>: <code>readelf -d</code>（<code>NEEDED</code> 共有ライブラリ）・<code>readelf -l</code>（<code>PT_INTERP</code> 動的ローダ）と <code>chroot ldconfig -p</code> で推移的に全 <code>.so</code> を回収。",
            ])
            + '</div>'
            '<div>'
            + card("なぜ静的な ldd だけではダメなのか？", (
                "<ul>"
                "<li><code>ldd</code> は <code>dlopen()</code> で動的ロードされるプラグイン、設定ファイル（<code>/etc/nsswitch.conf</code>, <code>/etc/ssl/certs</code>）、タイムゾーンやテンプレートファイルを一切見つけられない。</li>"
                "<li>逆に <code>strace</code> だけでは実行経路に乗らなかった共有ライブラリの遅延依存や <code>PT_INTERP</code> が抜けることがある。</li>"
                "<li><code>minc-trapper</code> は<strong>「動的トレース（strace）＋静的ELF/シェバング推移解析」のハイブリッド</strong>で両方の弱点を補完する！</li>"
                "</ul>"
            ), "indigo")
            + '<div style="margin-top:8px;">'
            + callout("note", "ルートレスでの polecat ビルド", "非 root 時は自動的に仮想 root モードへ切替わり、<code>unshare -m --map-root-user [--map-auto]</code> 内でステージング・コピーを完結します。")
            + '</div>'
            '</div></div>'
        ),
    },
    # Slide 57: Server Trapping & test_command()
    {
        "chapter": CH,
        "title": "サーバアプリの自動トラップ：polecat -s と test_command()",
        "tag": "サーバ対応",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("常駐サーバをどう自動トレースして終了させるか？", (
                "<p>CLI コマンドは実行が終われば自動終了しますが、HTTP サーバやデーモンは自分で止まりません。<code>polecat -s build.sh</code> ではビルドスクリプトに 3 つの要素を定義します：</p>"
                "<ul>"
                "<li><strong><code>install_command</code></strong>: ベースコンテナ内へアプリをインストールする手順。</li>"
                "<li><strong><code>TARGET_CMD</code></strong>: 実際にパッケージ化して起動するサーバコマンド。</li>"
                "<li><strong><code>test_command()</code></strong>: 独立 <code>sh -eu</code> でサーバへ実リクエストを送り、必要なコードパスを踏ませたうえで <code>netstat</code>・<code>/proc/$PID/fd</code> スナップショットを採取し停止する。</li>"
                "</ul>"
            ), "teal")
            + '<div style="margin-top:8px;">'
            + callout("tip", "環境変数の正規化", "ホスト固有のロケールやプロキシが混入しないよう既定で <code>LC_ALL=C</code> へ正規化し（<code>--keep-env</code> で無効化可）、ビルド後のゴミは <code>RMDIRS</code> → <code>MKDIRS</code> でクリーン化します。")
            + '</div>'
            '</div>'
            '<div>'
            + code_block(
                """# samples/polecat/ 風の polecat -s ビルドスクリプト例
BASE_IMAGE="alpine"
TARGET_CMD="python3 -m http.server 8080 --directory /srv/www"
OUTFILE="my-httpd.sh"
MKDIRS="/srv/www /tmp"

install_command() {
  apk add --no-cache python3
  mkdir -p /srv/www && echo "Hello MINCS" > /srv/www/index.html
}

test_command() {
  # サーバがポート 8080 で待機するのを待って実際に GET リクエスト
  sleep 1
  wget -qO- http://127.0.0.1:8080/ | grep -q "Hello MINCS"
}""",
                title="polecat -s によるサーバ自動ビルドスクリプト",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 58: Packaging & Self-Extracting Stub Anatomy
    {
        "chapter": CH,
        "title": "パッケージ形式と自己実行スタブの内部構造",
        "tag": "バンドル構造",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("4 つの出力フォーマット (-f) と圧縮選択 (--comp)", (
                "<ul>"
                "<li><strong><code>-f sh</code>（既定）</strong>: POSIX シェルスタブ＋SquashFS ペイロードを連結した単一実行ファイル。</li>"
                "<li><strong><code>-f squashfs</code> / <code>sfs</code></strong>: 純粋な SquashFS イメージ（他ツールや組込み向け）。</li>"
                "<li><strong><code>-f tgz</code></strong>: 最小 rootfs の <code>.tar.gz</code> アーカイブ。</li>"
                "<li><strong>圧縮 <code>--comp auto</code></strong>: <code>mksquashfs</code> が <code>zstd</code> 対応なら <code>zstd</code> を優先し、非対応環境では <code>gzip</code> へ自動フォールバック。</li>"
                "</ul>"
            ), "indigo")
            + '<div style="margin-top:8px;">'
            + card("バンドル内蔵メタデータ (--info で閲覧可能)", (
                "<p>トレース時に <code>minc-trapper</code> が収集した待受 TCP/UDP ポート（<code>trapped.ports</code>）、開いていたファイル/FIFO/Unix ソケット（<code>trapped.fds</code>）、対象アーキテクチャ（<code>POLECAT_ARCH</code>）がスタブ先頭に埋め込まれます。</p>"
            ), "amber")
            + '</div>'
            '</div>'
            '<div>'
            + code_block(
                """#!/bin/sh
# === polecat-out.sh 自己実行スタブ（概念構造） ===
POLECAT_ARCH="x86_64"
POLECAT_SQUASHFS_SIZE="4829184"
POLECAT_TRAPPED_PORTS="tcp:8080"
# --info 指定時は検出済みポート・FD・アーキ情報を表示して終了
# 末尾の SquashFS 開始バイト位置を自身のファイルサイズから逆算！
TOTAL=$(wc -c < "$SELF")
OFFS=$((TOTAL - POLECAT_SQUASHFS_SIZE))

# SquashFS を読み取り専用マウント（または展開）し、
# 内蔵の /opt/libexec/minc-exec で隔離起動！
...
exit $?
# ↓↓↓ この直後からバイナリの SquashFS イメージが連結される ↓↓↓
hsqs...<SquashFS binary payload>...""",
                title="自己実行型バンドルの 2 層構造",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 59: Runtime Stub Execution (root vs rootless)
    {
        "chapter": CH,
        "title": "自己実行スタブの起動メカニズム：root / ルートレス両対応",
        "tag": "実行時動作",
        "body_html": (
            '<div class="cols-2">'
            + card("特権 (root) 実行パス", (
                "<ol>"
                "<li><code>mount -t squashfs -o ro,loop,offset=$OFFS \"$SELF\" \"$MINC_BASEDIR\"</code> で自分自身の末尾をゼロコピーでループバックマウント。</li>"
                "<li>展開待ち時間ゼロ・ディスク消費ゼロで即座に <code>minc-exec</code> を起動。</li>"
                "<li>終了時 trap で <code>umount</code> と一時ディレクトリ削除を実行。</li>"
                "</ol>"
            ), "indigo")
            + card("ルートレス（一般ユーザー）実行パス", (
                "<ol>"
                "<li>自動的に <code>MINC_ROOTLESS=1</code> を設定。</li>"
                "<li><strong>優先</strong>: <code>squashfuse -o offset=$OFFS \"$SELF\" \"$MINC_BASEDIR\"</code> で FUSE マウント（展開不要・終了時 <code>fusermount3 -u</code>）。</li>"
                "<li><strong>フォールバック</strong>: <code>squashfuse</code> が無ければ <code>tail -c +$((OFFS + 1))</code> ＋ <code>unsquashfs</code> で一時展開して起動。</li>"
                "<li><code>-B</code>（バックグラウンド）時は終了時アンマウントを <code>MINC_BACKGROUND</code> 経由でバックグラウンド側へ委譲。</li>"
                "</ol>"
            ), "teal")
            + '</div>'
            + callout("note", "クロスアーキ自動検出", "実行ホストの <code>uname -m</code> とバンドル内の <code>POLECAT_ARCH</code> が異なる場合、スタブは自動的に <code>binfmt_misc</code> 経由の QEMU ユーザ空間エミュレーションを有効化して実行します！")
        ),
    },
    # Slide 60: polecat Hands-on Examples
    {
        "chapter": CH,
        "title": "実演レシピ：CLI ツールとサーバの 1 ファイル・コンテナ化",
        "tag": "実演・ハンズオン",
        "body_html": (
            code_block(
                """# 例 1: ホスト上の jq を依存ライブラリごと 1 ファイルの自己実行コンテナへ
$ polecat -o jq-portable.sh jq --version
$ ls -lh jq-portable.sh
-rwxr-xr-x 1 user user 2.4M ... jq-portable.sh

# 内蔵メタデータ（アーキ・検出ポート・FD等）を確認
$ ./jq-portable.sh --info

# 別のホストへコピーしてそのまま実行（-- 以降がアプリ引数）
$ echo '{"mincs":"awesome"}' | ./jq-portable.sh -- -r .mincs
awesome

# 例 2: ビルドスクリプト (-s) でサーバを自動トラップ＆バンドル化
$ polecat -s samples/polecat/nginx.sh -o nginx-portable.sh

# 例 3: ルートレス + ポート公開 + 静的ファイルバインドで即座に起動！
$ ./nginx-portable.sh -n pasta -p 18080:80 -b ./www:/var/www/html:ro -B""",
                title="polecat ビルド＆実行コマンド集（root・ルートレス両対応）",
                size="sm",
            )
            + callout("tip", "CI / エッジ配布での活用", "コンテナレジストリを立てられない閉域エッジ端末や開発者間の単発ツール配布で、<code>scp</code> で 1 ファイルを送るだけで隔離実行できるのが <code>polecat</code> の強みです。")
        ),
    },
]

"""Chapter 1: UNIX Philosophy & Origins of MINCS (8 slides)."""

from diagrams import callout, card, code_block, svg_cover_architecture, table_html

CH = "01. UNIX哲学とMINCSの原点"

SLIDES = [
    # Slide 1: Cover
    {
        "kind": "cover",
        "chapter": CH,
        "title": "表紙: MINCS 完全解説講義",
        "headline_html": 'MINCS <span class="accent">完全解説講義</span><br>POSIXシェルで読み解く<br>Linuxコンテナの設計と実装',
        "subtitle": (
            "UNIX哲学に基づくデーモンレス・超軽量コンテナランタイムから、"
            "ルートレス技術、Cgroups、OCI連携、Micro-VM（Ermine）、"
            "そしてCRIU / QEMU / UMLによるチェックポイント＆ライブマイグレーションまでを体系的に学ぶ。"
        ),
        "tags": [
            "#!/bin/sh (POSIX)",
            "Namespaces",
            "Rootless",
            "Cgroups v2",
            "OCI / marten",
            "polecat",
            "Ermine Micro-VM",
            "CRIU / QEMU / UML C/R",
        ],
        "hero_svg": svg_cover_architecture(),
    },
    # Slide 2: Course Roadmap
    {
        "chapter": CH,
        "title": "本講義の全体マップ（12章・全100スライド）",
        "tag": "シラバス",
        "body_html": (
            '<div class="lead">本講義は「Linuxの標準コマンドとPOSIXシェルだけで現代的なコンテナ基盤のすべてを構築する」'
            '<strong>MINCS (Minimum Container Shellscripts)</strong> を題材に、基礎から最先端のルートレスVMマイグレーションまで段階的に解き明かします。</div>'
            '<div class="cols-3">'
            + card("Part I: 基礎とコンテナの正体", (
                "<ul>"
                "<li><strong>Ch.01 UNIX哲学とMINCS</strong><br>なぜシェルスクリプトなのか</li>"
                "<li><strong>Ch.02 フロント/バック分離</strong><br>4 CLI + 15 libexec の設計</li>"
                "<li><strong>Ch.03 名前空間と基本構築</strong><br>unshare / OverlayFS / pivot_root</li>"
                "<li><strong>Ch.04 ルートレスコンテナ</strong><br>keep-id / subuid / userxattr / pasta</li>"
                "</ul>"
            ), "indigo")
            + card("Part II: リソース・イメージ・配布", (
                "<ul>"
                "<li><strong>Ch.05 Cgroups リソース分離</strong><br>v1/v2・ルートレス委譲制御</li>"
                "<li><strong>Ch.06 OCI イメージ連携</strong><br>minc-smuggler / marten / farm</li>"
                "<li><strong>Ch.07 単体アプリ化 polecat</strong><br>strace収集・自己実行SquashFS</li>"
                "<li><strong>Ch.08 クロスアーキ実行</strong><br>binfmt_misc / 異アーキVM</li>"
                "</ul>"
            ), "teal")
            + card("Part III: 高隔離VMと状態移行", (
                "<ul>"
                "<li><strong>Ch.09 Ermine Micro-VM</strong><br>専用最小カーネル・BusyBox・QEMU/UML</li>"
                "<li><strong>Ch.10 CRIU による C/R</strong><br>プロセス凍結・SSHライブ移行</li>"
                "<li><strong>Ch.11 ルートレス QEMU/UML C/R</strong><br>sudo不要・blk CoW・UMLハイバネーション</li>"
                "<li><strong>Ch.12 まとめ＆ハンズオン演習</strong><br>実践課題とソースコード案内</li>"
                "</ul>"
            ), "amber")
            + '</div>'
            + callout("tip", "学習のコツ", "操作バーの <code>T</code>（目次）・<code>G</code>（一覧グリッド）・<code>/</code>（キーワード検索）を使って、気になるカーネル機能やモジュールへ即座にジャンプできます。")
        ),
    },
    # Slide 3: Section 01
    {
        "kind": "section",
        "ch_num": 1,
        "chapter": CH,
        "title": "UNIX哲学とMINCSの原点",
        "en_title": "UNIX Philosophy, POSIX Shell Simplicity & Daemonless Transparency",
        "goals": [
            "「Linuxコンテナとは何か」をカーネル機能の組み合わせとして説明できる",
            "MINCSがGo/C++ではなく純粋なPOSIXシェル（#!/bin/sh）を選ぶ設計上の理由を理解する",
            "デーモンレス構造と --debug トレースが学習・デバッグ・組み込み環境にもたらす価値を把握する",
        ],
    },
    # Slide 4: What is a Linux container?
    {
        "chapter": CH,
        "title": "「コンテナ」の正体：魔法ではなくカーネル機能の組合せ",
        "tag": "Linux基礎",
        "body_html": (
            '<div class="lead">Linuxカーネルのソースコード内に「Container」という単一の構造体は存在しません。'
            'コンテナとは<strong>通常のLinuxプロセスに対して複数のカーネル隔離プリミティブを重ね合わせた状態</strong>です。</div>'
            '<div class="cols-4">'
            + card("1. 視界の分離<br>Namespaces", (
                "<p>プロセスから見える世界（PID・マウント・ネットワーク・ホスト名・UID等）を独立させる。</p>"
                "<p><code>unshare(2)</code> / <code>clone(2)</code></p>"
            ), "indigo")
            + card("2. ルートの隔離<br>OverlayFS + pivot_root", (
                "<p>読み取り専用ベースにCoW差分層を重ね、ホストのルート木を切り離す。</p>"
                "<p><code>mount(2)</code> / <code>pivot_root(2)</code></p>"
            ), "teal")
            + card("3. 資源の上限<br>Cgroups v2", (
                "<p>CPU・メモリ・PID数などの物理リソース消費量をグループ単位で制限する。</p>"
                "<p><code>/sys/fs/cgroup/*</code></p>"
            ), "amber")
            + card("4. 特権の削減<br>Capabilities / UserNS", (
                "<p>rootの万能権限を細かく剥奪し、最小特権または非特権UIDで実行する。</p>"
                "<p><code>setpriv(1)</code> / <code>prctl(2)</code></p>"
            ), "rose")
            + '</div>'
            + callout("note", "MINCSの出発点", "これら4つのプリミティブはすべて <code>util-linux</code>・<code>iproute2</code>・<code>nftables</code> といった標準Linuxコマンドから直接呼び出せます。ならば、それらを<strong>POSIXシェルで素直に繋ぐだけ</strong>で完全なコンテナランタイムが書けるのではないか——これがMINCSの原点です。")
        ),
    },
    # Slide 5: UNIX Philosophy
    {
        "chapter": CH,
        "title": "MINCSの背景にある UNIX 哲学の 4 原則",
        "tag": "設計思想",
        "body_html": (
            '<div class="cols-2">'
            + card("1. 一つのことをうまくやれ (Do One Thing Well)", (
                "<p>巨大な単一バイナリ（モノリス）を避け、ネットワーク担当 <code>minc-dens</code>、OverlayFS担当 <code>minc-coat</code>、Cgroup担当 <code>minc-cage</code> 等、単一責務の小さなツール群へ分割します。</p>"
            ), "indigo")
            + card("2. テキストストリームと環境変数で繋ぐ", (
                "<p>専用RPCプロトコルやバイナリDBを持たず、設定は <code>MINC_*</code> 環境変数とプレーンテキストファイル（<code>settings</code>, <code>pid</code>, <code>ipv4</code>）で表現します。<code>cat</code> と <code>ls</code> がそのまま管理ツールになります。</p>"
            ), "teal")
            + card("3. 既存の標準道具を最大限に活かす", (
                "<p>カーネル機能をCで再ラップせず、ディストリビューション標準の <code>unshare</code>, <code>mount</code>, <code>pivot_root</code>, <code>setpriv</code>, <code>nsenter</code>, <code>ip</code>, <code>nft</code> を直接組み合わせます。</p>"
            ), "amber")
            + card("4. 透過性 (Transparency) と監査容易性", (
                "<p>ブラックボックスを排し、どのシステムコール相当のコマンドがどの順で呼ばれたかを人間が読んで理解でき、<code>sh -x</code>（<code>--debug</code>）で即座に検証できることを重視します。</p>"
            ), "rose")
            + '</div>'
            + callout("tip", "教育教材としての設計ポリシー (AGENTS.md)", "MINCSのコードベースは「Linuxコンテナ内部実装の教材」としても保守されており、各カーネルフラグの意図を <code>#</code> コメントで明記し、<code>:;: 'ステップ説明' ;:</code> マーカーを残す規約を設けています。")
        ),
    },
    # Slide 6: Why Pure POSIX Shell?
    {
        "chapter": CH,
        "title": "なぜ純粋な POSIX シェル (#!/bin/sh) なのか？",
        "tag": "軽量性と可搬性",
        "body_html": (
            '<div class="cols-2-wide">'
            '<div>'
            + table_html(
                ["観点", "純粋 POSIX sh (MINCS)", "Go / C++ コンパイル型ランタイム"],
                [
                    ["<strong>実行バイナリ容量</strong>", "スクリプト合計 <strong>数100 KB</strong>（最小構成は数10 KB）", "数10 MB 〜 数100 MB（デーモン＋CLI＋ランタイム）"],
                    ["<strong>ビルド・依存関係</strong>", "<strong>ビルド不要</strong>。<code>dash</code> / BusyBox <code>ash</code> + <code>util-linux</code> のみ", "Goツールチェーン、libc、libseccomp、libcap 等"],
                    ["<strong>組み込み・initramfs</strong>", "BusyBox単体の最小initramfs（Ermine）上でそのまま稼働", "クロスコンパイルと大容量RAM/ストレージが必要"],
                    ["<strong>改変・実験の容易さ</strong>", "テキストエディタで1行書き換えて即再実行可能", "ソース変更 → 再ビルド → デーモン再起動が必要"],
                    ["<strong>禁止しているBash拡張</strong>", "配列, <code>[[ ]]</code>, プロセス置換, <code>local</code>, <code>echo -e/-n</code> を完全排除", "—"],
                ],
                compact=True,
            )
            + '</div>'
            '<div>'
            + card("MINCS 全体のコード規模（実測）", (
                "<ul>"
                "<li><strong>コア実行パイプライン</strong><br><code>minc</code> + <code>exec/core/coat/leash</code> ≒ <strong>2,184 行</strong></li>"
                "<li><strong>最小の専門モジュール</strong><br><code>minc-hunt</code> 28行 / <code>minc-coat</code> 89行 / <code>minc-smuggler</code> 94行 / <code>minc-cage</code> 152行</li>"
                "<li><strong>全20スクリプト合計</strong><br>OCI・polecat・Ermine・CRIU・QEMU/UML C/R 込みで <strong>約 11,958 行</strong></li>"
                "</ul>"
            ), "indigo")
            + '<div style="margin-top:10px;">'
            + callout("note", "品質保証ゲート", "全スクリプトが <code>dash -n</code> 構文検査と <code>shellcheck -s sh</code> 静的解析を通過することを自動テストで強制しています。")
            + '</div>'
            '</div></div>'
        ),
    },
    # Slide 7: Daemonless & Debug Transparency
    {
        "chapter": CH,
        "title": "デーモンレス構造と --debug による透過的トレーサビリティ",
        "tag": "学習・運用性",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("常駐デーモンを持たないメリット", (
                "<ul>"
                "<li><strong>プロセスツリーが素直</strong>: 呼び出し元シェル → <code>unshare</code> → コンテナ PID 1 が親子関係のまま繋がり、シグナルや終了コードが自然に伝播。</li>"
                "<li><strong>単一障害点なし</strong>: デーモン再起動による全コンテナ巻き込みや、特権ソケット（<code>docker.sock</code>）の攻撃面が存在しない。</li>"
                "<li><strong>既存UNIXツールと親和</strong>: <code>systemd</code>・<code>cron</code>・パイプ・シェルスクリプトの中から普通のコマンドとして呼べる。</li>"
                "</ul>"
            ), "teal")
            + '<div style="margin-top:10px;">'
            + callout("tip", "教育的トレース記法 :;: '...' ;:", "POSIXのヌルコマンド <code>:</code> を利用し、通常実行時は無害、<code>--debug</code>（<code>set -x</code>）時だけステップ見出しが標準エラーに浮かび上がる工夫です。")
            + '</div>'
            '</div>'
            '<div>'
            + code_block(
                """# --debug を付けるだけでカーネル操作が講義ノートのように流れる
$ minc --debug sh -c 'echo "UID=$(id -u) PID=$$"'
+ : Setup temporary working directory for this container
+ : Enter new namespace and execute command
+ unshare -iumpf -C --map-current-user --keep-caps \\
    ./libexec/minc-core sh -c ...
+ : Make current mount namespace private
+ mount --make-rprivate /
+ : Mount unprivileged overlayfs (Linux 5.11+ userxattr)
+ mount -t overlay -o userxattr,... overlayfs .../root
+ : Switch root filesystem using pivot_root
+ pivot_root . .orig
+ umount -n -l /.orig
+ exec /usr/bin/setpriv --bounding-set=-sys_chroot \\
    --ambient-caps=-all --inh-caps=-all -- /usr/bin/sh ...
UID=1000 PID=1""",
                title="minc --debug 実行イメージ（抜粋）",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 8: Comparison with Docker / Podman / runc
    {
        "chapter": CH,
        "title": "Docker / Podman / runc との位置づけ比較",
        "tag": "エコシステム比較",
        "body_html": (
            table_html(
                ["比較軸", "MINCS", "Docker (dockerd + containerd)", "Podman (libpod + crun/runc)"],
                [
                    ["<strong>実装言語</strong>", "純粋 POSIX シェル (<code>#!/bin/sh</code>)", "Go (+ runc)", "Go (+ C / crun)"],
                    ["<strong>常駐デーモン</strong>", "<span class='badge-ok'>なし（完全デーモンレス）</span>", "あり (<code>dockerd</code> + <code>containerd</code>)", "なし（fork/exec モデル）"],
                    ["<strong>ルートレス対応</strong>", "<span class='badge-ok'>自動切替</span>（既定 keep-id / <code>--user 0</code>）", "別途 rootlesskit 設定が必要", "<span class='badge-ok'>標準対応</span>"],
                    ["<strong>ホスト `/` の即時隔離</strong>", "<span class='badge-ok'><code>minc sh</code> 1行で即サンドボックス化</span>", "イメージ取得が必須", "イメージ取得が必須"],
                    ["<strong>Micro-VM 内蔵</strong>", "<span class='badge-ok'><code>--qemu</code> / <code>--um</code> で透過切替</span>", "別途 Kata Containers 等が必要", "<code>podman machine</code>（VM全体管理）"],
                    ["<strong>ルートレス C/R</strong>", "<span class='badge-ok'>QEMU <code>blk</code> ライブ移行 / UML 対応</span>", "CRIU のみ（root必須）", "CRIU のみ（root必須）"],
                    ["<strong>主な適材適所</strong>", "教育・カーネル検証・組込み・軽量隔離・単体配布(<code>polecat</code>)", "商用大規模運用・Compose連携", "本番ルートレス運用・Kube互換"],
                ],
                compact=True,
            )
            + callout("note", "重要な視点", "MINCSはDockerを置き換える大規模オーケストレータではなく、<strong>「ホスト環境を即座に隔離できる最小ツール」</strong>であり、同時に<strong>「OCIイメージ・Micro-VM・ルートレスライブ移行までを1つの透明な設計で貫く実験・学習プラットフォーム」</strong>です。")
        ),
    },
]

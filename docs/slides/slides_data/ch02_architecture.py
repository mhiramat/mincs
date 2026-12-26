"""Chapter 2: Architecture — Frontend & Backend Separation (8 slides)."""

from diagrams import callout, card, code_block, diagram_box, svg_pipeline_4stage, table_html

CH = "02. フロントエンドとバックエンドの分離"

SLIDES = [
    # Slide 9: Section 02
    {
        "kind": "section",
        "ch_num": 2,
        "chapter": CH,
        "title": "アーキテクチャ総論：フロントエンドとバックエンドの分離",
        "en_title": "Modular Separation, Mustelidae Taxonomy & Daemonless IPC",
        "goals": [
            "4つのフロントエンドCLIと15のバックエンドモジュール（libexec/）の責務境界を説明できる",
            "デーモンもRPCソケットも使わずに環境変数（MINC_*）とディレクトリ（$MINC_TMPDIR）で連携する仕組みを理解する",
            "minc → minc-exec → minc-core → minc-leash の4ステージ起動パイプラインの全体像を把握する",
        ],
    },
    # Slide 10: Mustelidae Naming
    {
        "chapter": CH,
        "title": "イタチ科（Mustelidae）に由来する命名体系とモジュール観",
        "tag": "用語・語彙",
        "body_html": (
            '<div class="lead">MINCSのモジュール名は <strong>MINC（ミンク）</strong> にちなみ、イタチ科の動物やその飼育・捕獲に関わる語彙で統一されており、名前から役割が直感的に連想できます。</div>'
            '<div class="cols-3">'
            + card("フロントエンド（4種の動物/飼育者）", (
                "<ul>"
                "<li><strong>minc</strong> (Mink): コア実行CLI</li>"
                "<li><strong>marten</strong> (テン): イメージ＆コンテナ管理</li>"
                "<li><strong>polecat</strong> (ケナガイタチ): 自己実行アプリバンドラー</li>"
                "<li><strong>ermine-breeder</strong> (オコジョ飼育者): 最小VMカーネル生成</li>"
                "</ul>"
            ), "indigo")
            + card("隔離・資源の比喩（libexec/）", (
                "<ul>"
                "<li><strong>minc-coat</strong> (毛皮): OverlayFS ルートFS層</li>"
                "<li><strong>minc-leash</strong> (リード): ルート切替＆権限削減</li>"
                "<li><strong>minc-cage</strong> (檻): Cgroups リソース制限</li>"
                "<li><strong>minc-dens</strong> (巣穴): ブリッジ・veth・NAT網</li>"
                "<li><strong>minc-farm</strong> (農場): 多層イメージ＆コンテナ庫</li>"
                "</ul>"
            ), "teal")
            + card("移動・観察・脱皮の比喩（libexec/）", (
                "<ul>"
                "<li><strong>minc-smuggler</strong> (密輸人): OCI Registry取得</li>"
                "<li><strong>minc-trapper</strong> (罠師): strace依存ファイル収集</li>"
                "<li><strong>minc-hunt</strong> (狩り): ftrace PIDトレース設定</li>"
                "<li><strong>minc-moult</strong> (換毛/脱皮): Micro-VM起動</li>"
                "<li><strong>minc-porter</strong> (運び屋): C/R・移行エンジン</li>"
                "<li><strong>minc-appraiser</strong> (鑑定士): 状態検査 (inspect)</li>"
                "</ul>"
            ), "amber")
            + '</div>'
            + callout("tip", "設計の美点", "単なる遊び心ではなく、各スクリプトに明確なメタファーを与えることで「この機能は <code>coat</code> か <code>leash</code> か？」という<strong>責務の境界判断</strong>を自然に維持する効果があります。")
        ),
    },
    # Slide 11: 4 Frontend CLIs
    {
        "chapter": CH,
        "title": "4つのフロントエンド CLI の責務と協調関係",
        "tag": "フロントエンド層",
        "body_html": (
            '<div class="lead">フロントエンドは<strong>「ユーザー体験（CLI引数解析・パス解決・既定値決定・後始末trap）」</strong>に専念し、カーネル操作の実体は一切直書きせず <code>libexec/</code> へ委譲します。</div>'
            + table_html(
                ["フロントエンド", "行数", "主な責務", "委譲先バックエンド"],
                [
                    ["<code>minc</code>", "540行", "一時/永続/クロス/Micro-VMコンテナ起動。非root自動検出、<code>-r</code>(dir/image/sshfs)解決、<code>-B</code>バックグラウンド化。", "<code>minc-exec</code>, <code>minc-farm</code>"],
                    ["<code>marten</code>", "448行", "イメージ(<code>pull/import/commit/li/rmi</code>)とコンテナ(<code>lc/inspect/exec/logs/stop/kill/checkpoint/restore/migrate</code>)管理。", "<code>minc-farm</code>, <code>minc-smuggler</code>, <code>minc-appraiser</code>, <code>minc-porter</code>"],
                    ["<code>polecat</code>", "977行", "アプリの動的依存ファイル・ライブラリ・ポートを抽出し、単一自己実行型シェル＋SquashFSバンドルを生成。", "<code>minc-trapper</code>, <code>minc-farm</code>, <code>minc-coat</code>, <code>minc-exec</code>"],
                    ["<code>ermine-breeder</code>", "1277行", "アップストリームLinuxカーネル＋静的BusyBox＋MINCSから最小ブートMicro-VM（QEMU/UML用）をビルド。", "<code>minc-moult</code> (<code>testrun</code>時), <code>minc</code> (<code>selfbuild</code>時)"],
                ],
            )
            + '<div class="cols-2" style="margin-top:4px;">'
            + callout("note", "bash補完スクリプト (completions/)", "4コマンドすべてに自己完結型 bash-completion v2 を提供。稼働中コンテナ名・チェックポイント名・SSHホストまで動的補完します。")
            + callout("tip", "共通の分離メリット", "<code>polecat</code> が出力する自己実行ファイルはフロントエンド <code>minc</code> を同梱せず、<code>libexec/minc-*</code> だけを直接叩いて軽量起動します。")
            + '</div>'
        ),
    },
    # Slide 12: 15 Backend Modules
    {
        "chapter": CH,
        "title": "バックエンドモジュール群 (libexec/) の全体マップ",
        "tag": "バックエンド層",
        "body_html": (
            table_html(
                ["分類", "モジュール", "行数", "責務（1行要約）"],
                [
                    ["<strong>実行コア</strong>", "<code>minc-exec</code> / <code>minc-core</code> / <code>minc-coat</code> / <code>minc-leash</code>", "548 / 420 / 89 / 587", "ホスト準備＆unshare → 内部FS構築 → OverlayFS → pivot_root＆権限削減＆exec"],
                    ["<strong>資源・網</strong>", "<code>minc-cage</code> / <code>minc-dens</code> / <code>minc-hunt</code>", "152 / 301 / 28", "Cgroups v1/v2制限 / ブリッジ・veth・nftables・flock IPリース / ftrace PIDフィルタ"],
                    ["<strong>保存・検査</strong>", "<code>minc-farm</code> / <code>minc-smuggler</code> / <code>minc-appraiser</code>", "428 / 94 / 599", "多層イメージ・コンテナストア / OCI Registry v2取得 / <code>jq</code>不要JSON検査"],
                    ["<strong>配布収集</strong>", "<code>minc-trapper</code>", "900", "<code>strace</code> + ELF <code>NEEDED</code>/<code>PT_INTERP</code> + シェバング + ポート/FD自動収集"],
                    ["<strong>Micro-VM</strong>", "<code>minc-moult</code> / <code>ermine-ifup</code>", "737 / 16", "QEMU(9アーキ) &amp; UML 起動（virtiofs/blk/9p/hostfs, SLIRP/TAP）"],
                    ["<strong>状態移行</strong>", "<code>minc-porter</code> / <code>minc-qmp</code> / <code>minc-mconsole</code>", "3275 / 380 / 162", "CRIU・QEMU・UML統一 C/R＆SSH移行 / 純POSIX QMPクライアント / UML mconsoleクライアント"],
                ],
                compact=True,
            )
            + callout("note", "呼び出し方式の使い分け", "独立プロセスとして <code>exec</code> 遷移するモジュール（<code>exec</code> → <code>core</code> → <code>leash</code>）と、同一シェル内で関数・変数を共有するため <code>.</code> (source) するモジュール（<code>minc-dens</code>, <code>minc-cage</code>, <code>minc-moult</code>）を明確に使い分けています。")
        ),
    },
    # Slide 13: Protocol 1 - Environment Variables
    {
        "chapter": CH,
        "title": "デーモンレス連携プロトコル①：環境変数 MINC_* の伝播と消去",
        "tag": "IPC設計",
        "body_html": (
            '<div class="lead"><code>execve(2)</code> と <code>unshare(1)</code> は<strong>環境変数を Namespace 境界の向こう側へそのまま運ぶ</strong>性質があります。MINCSはこれをゼロコストのIPCチャネルとして活用します。</div>'
            '<div class="cols-2">'
            '<div>'
            + code_block(
                """# 1. フロントエンド minc が CLI を MINC_* へ変換・export
export MINC_ROOTLESS=1 MINC_TMPDIR="/run/user/1000/minc..."
export MINC_BASEDIR="/var/lib/mincs/images/.../root"
export MINC_UTSNAME="mybox" MINC_NET="pasta"
export MINC_PORTMAP="18080:8080" MINC_MEM_LIMIT="256M"

# 2. minc-exec が $MINC_TMPDIR/settings へ永続保存
save_minc_settings "$MINC_TMPDIR/settings"

# 3. unshare 経由で minc-core → minc-leash へ自動伝播
unshare -iumpf -C --map-current-user --keep-caps \\
  "$MINCCORE" "$@"

# 4. 最後に minc-leash の wash() が ^MINC_ を完全消去！
wash "^MINC_"
exec setpriv ... -- "$@" """,
                title="MINC_* 環境変数ライフサイクル",
                size="sm",
            )
            + '</div>'
            '<div>'
            + card("なぜこの方式が優れているのか？", (
                "<ul>"
                "<li><strong>ソケット・JSONシリアライズ不要</strong>: プロセス起動コストだけで全設定がNamespace内へ届く。</li>"
                "<li><strong>復元（restore）との統合</strong>: <code>minc-exec</code> が POSIX シングルクォート形式で <code>settings</code> にダンプするため、<code>marten restore</code> や <code>marten inspect</code> がそのまま再利用できる。</li>"
                "<li><strong>漏洩防止 (<code>wash</code>)</strong>: コンテナ内のユーザープロセスが <code>env</code> を見ても <code>MINC_*</code> やホストの <code>DISPLAY</code> は一切見えない。</li>"
                "</ul>"
            ), "indigo")
            + '<div style="margin-top:10px;">'
            + callout("sec", "安全な設定読み込み (minc-appraiser)", "<code>marten inspect</code> は <code>settings</code> を独立サブシェル（<code>sh -s</code>）で評価し、呼び出し側の環境変数汚染を防ぎます。")
            + '</div>'
            '</div></div>'
        ),
    },
    # Slide 14: Protocol 2 - $MINC_TMPDIR
    {
        "chapter": CH,
        "title": "デーモンレス連携プロトコル②：状態ディレクトリ $MINC_TMPDIR",
        "tag": "透過的状態管理",
        "body_html": (
            '<div class="cols-2-wide">'
            '<div>'
            + code_block(
                """$MINCS_DIR/containers/<64文字UUID>/   # (一時実行時は /run/user/UID/minc*-XXXXXX)
├── baseid              # 親イメージのUUID（minc-farmがlowerdir合成に利用）
├── settings            # 永続化された MINC_* 環境変数（POSIXクォート済）
├── pid                 # ホスト名前空間から見たコンテナ PID 1 の数値
├── utsname             # コンテナのホスト名 / marten での人間向け名前
├── ipv4 / portmap      # リース済み IPv4 アドレス / 公開ポート一覧
├── cgroup              # 割り当てられた Cgroup v2 パス（cgroup.kill 用）
├── resolv.conf / hosts # コンテナ内 /etc/ へ bind する名前解決ファイル
├── log / debug         # -B バックグラウンド時の stdout / stderr ログ
├── storage/            # OverlayFS upperdir（コンテナ内の全変更差分）
├── work/               # OverlayFS workdir
├── root/               # OverlayFS merged マウントポイント
├── vm.meta / vm.sockdir# --qemu / --um 時の VM ハードウェア契約・ソケットパス
└── checkpoints/<NAME>/ # CRIU / QEMU / UML チェックポイント群""",
                title="コンテナ作業ディレクトリのファイル構造",
                size="sm",
            )
            + '</div>'
            '<div>'
            + card("ファイルシステムがそのままデータベース", (
                "<ul>"
                "<li><strong>SQLite も BoltDB も不要</strong>: 状態が1ファイル1値のためロック競合が最小限。</li>"
                "<li><strong>即座のデバッグ性</strong>: <code>cat pid</code>, <code>tail -f log</code>, <code>ls storage/</code> でコンテナ内部を外部から透過観察できる。</li>"
                "<li><strong>バックアップ・移行が容易</strong>: ディレクトリごと <code>rsync</code> / <code>tar</code> するだけで構成を丸ごと別ホストへ運べる。</li>"
                "</ul>"
            ), "teal")
            + '<div style="margin-top:10px;">'
            + callout("note", "配置場所の自動切替", "root実行時は <code>/var/lib/mincs</code>、非root実行時は XDG 規約に従い <code>~/.local/share/mincs</code>（一時領域は <code>$XDG_RUNTIME_DIR</code>）へ自動切替されます。")
            + '</div>'
            '</div></div>'
        ),
    },
    # Slide 15: 4-Stage Pipeline Diagram
    {
        "chapter": CH,
        "title": "4ステージ起動パイプライン：Namespace 境界をまたぐ旅",
        "tag": "実行フロー",
        "body_html": (
            diagram_box(svg_pipeline_4stage(), "図 2-1: minc からユーザーコマンド exec に至る 4 ステージ遷移（exec チェーンにより余計な中間プロセスを残さない）")
            + '<div class="cols-2" style="margin-top:4px;">'
            + card("なぜ Stage 2 (exec) と Stage 3 (core) を分けるのか？", (
                "<p><code>unshare(1)</code> は指定した外部コマンドを新 Namespace 内で起動します。ホスト側でのネットワーク/Cgroup構築（<code>minc-exec</code>）と、新 Namespace 突入後のマウント構築（<code>minc-core</code>）を別スクリプトに分離することで、<strong>「今どちら側の世界にいるか」が常に一目で明確</strong>になります。</p>"
            ), "indigo")
            + card("なぜ Stage 4 (leash) を exec で分離するのか？", (
                "<p><code>minc-core</code> はコンテナ内部環境を組み立てたあと <code>exec minc-leash</code> で自身を置き換えます。最後に <code>minc-leash</code> が <code>pivot_root</code> → <code>setpriv</code> → <code>exec CMD</code> することで、<strong>PID 1 がそのままユーザーコマンド自身</strong>になります。</p>"
            ), "rose")
            + '</div>'
        ),
    },
    # Slide 16: Common Invariants
    {
        "chapter": CH,
        "title": "全スクリプト共通の設計不変条件（堅牢な POSIX シェル技法）",
        "tag": "実装規約",
        "body_html": (
            '<div class="cols-2">'
            + card("1. 厳格モードと未定義変数ガード", (
                "<p>全実行スクリプトで <code>set -eu</code> を有効化し、任意変数は必ず <code>${VAR:-}</code> で保護。<code>A &amp;&amp; B || C</code> の罠（Bの失敗でCが走る）を避け明示的 <code>if</code> を使用します。</p>"
            ), "indigo")
            + card("2. Debian 系非 root 向けの PATH 補完", (
                "<p>非 root 環境では <code>/usr/sbin</code> や <code>/sbin</code> が <code>PATH</code> に含まれないことがあるため、全エントリポイント先頭で自動追加し、<code>pivot_root</code>・<code>ip</code>・<code>nft</code> の発見を保証します。</p>"
            ), "teal")
            + card("3. EXIT trap での終了コード完全保持", (
                "<p>クリーンアップ処理がコンテナ本体の終了コードを <code>0</code> で上書きしないよう、trap 先頭で必ず <code>_rc=$?</code> を退避して最後に <code>exit \"$_rc\"</code> します。</p>"
            ), "amber")
            + card("4. ルートレス subuid ファイル安全削除 (rm_rf_safe)", (
                "<p><code>--map-auto</code> で作られた subuid 所有ディレクトリは通常の <code>rm -rf</code> で消せないため、失敗時に <code>unshare --user --map-root-user --map-auto rm -rf</code> へ自動フォールバックします。</p>"
            ), "rose")
            + '</div>'
            + code_block(
                """# 全フロントエンド共通の PATH 補完と EXIT trap 終了コード保持パターン
case ":$PATH:" in *:/usr/sbin:*) ;; *) PATH="$PATH:/usr/sbin" ;; esac
case ":$PATH:" in *:/sbin:*)     ;; *) PATH="$PATH:/sbin"     ;; esac
on_exit() { _rc=$?; cleanup_resources; exit "$_rc"; }
trap on_exit EXIT""",
                title="POSIX シェル堅牢化イディオム",
                size="sm",
            )
        ),
    },
]

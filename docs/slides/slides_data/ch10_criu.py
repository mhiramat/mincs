"""Chapter 10: CRIU Checkpoint/Restore & Live Migration (8 slides)."""

from diagrams import callout, card, code_block, diagram_box, svg_criu_live_flow, table_html

CH = "10. CRIUを使ったチェックポイント・リストア"

SLIDES = [
    # Slide 76: Section 10
    {
        "kind": "section",
        "ch_num": 10,
        "chapter": CH,
        "title": "CRIU を使ったチェックポイント・リストアと移行",
        "en_title": "Process Freezing, minc-porter, Pre-Dump Live Migration & SSH Security",
        "goals": [
            "CRIU が稼働中プロセスのメモリ・レジスタ・FD・Namespace をユーザ空間から凍結・復元する原理を理解する",
            "libexec/minc-porter が単一多重化 SSH だけでコールド／ライブ移行を完結させるアーキテクチャを把握する",
            "TCP ソケットの挙動（--tcp-close / --tcp-established）と CRIU 方式の限界（root必須等）を説明できる",
        ],
    },
    # Slide 77: What is CRIU?
    {
        "chapter": CH,
        "title": "プロセス凍結の原理：CRIU (Checkpoint/Restore In Userspace)",
        "tag": "カーネル＆CRIU基礎",
        "body_html": (
            '<div class="lead"><strong>CRIU</strong> は稼働中の Linux プロセスツリーを完全に停止・直列化してディスクへ保存（Checkpoint）し、後で同じホストや別ホスト上で<strong>メモリ変数・実行位置・開いているファイル・ソケットごと復元（Restore）</strong>する技術です。</div>'
            '<div class="cols-2">'
            + card("Checkpoint (ダンプ) の 4 ステップ", (
                "<ol>"
                "<li><strong>ツリー凍結</strong>: <code>/proc/$PID/task</code> や Cgroup freezer・<code>ptrace(PTRACE_SEIZE)</code> でプロセス群を静止。</li>"
                "<li><strong>状態収集</strong>: <code>/proc/$PID/maps</code>, <code>fdinfo</code>, <code>mountinfo</code>, Namespace 情報を読み取る。</li>"
                "<li><strong>パラサイト注入</strong>: 対象プロセス内に小さなコード片を注入し、メモリページ・クレデンシャル・タイマ等を内部から吸い出す。</li>"
                "<li><strong>イメージ出力</strong>: <code>pages-*.img</code>, <code>core-*.img</code>, <code>mm-*.img</code> 等へ保存。</li>"
                "</ol>"
            ), "indigo")
            + card("Restore (復元) の 4 ステップ", (
                "<ol>"
                "<li><strong>名前空間＆ツリー再構築</strong>: <code>clone3()</code> 等で元の PID 番号・親子関係・Mount/UTS/IPC NS を再現。</li>"
                "<li><strong>資源の再オープン</strong>: ファイル・パイプ・待受ソケット・外部マウントを再接続。</li>"
                "<li><strong>メモリ＆レジスタ復帰</strong>: <code>mmap</code> で元アドレス空間を貼り直し、<code>rt_sigreturn</code> で全 CPU レジスタを復元。</li>"
                "<li><strong>実行再開</strong>: 凍結されたまさに次のマシン命令からシームレスに続行！</li>"
                "</ol>"
            ), "teal")
            + '</div>'
            + callout("note", "必須カーネル機能", "<code>CONFIG_CHECKPOINT_RESTORE=y</code>（ライブ移行の反復 <code>pre-dump</code> にはさらに <code>CONFIG_MEM_SOFT_DIRTY=y</code>）が必要です。<code>sudo criu check --feature mem_dirty_track</code> で確認できます。")
        ),
    },
    # Slide 78: minc-porter Architecture for CRIU
    {
        "chapter": CH,
        "title": "libexec/minc-porter：コンテナ全体の一貫チェックポイント設計",
        "tag": "MINCS統合",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("CRIU 単体では足りない「コンテナ文脈」の統合", (
                "<p>プロセスメモリだけを保存しても、コンテナのルートFS変更・外部バインド・隔離 NetNS・ポート転送まで一貫して復元しなければ意味がありません。<code>minc-porter</code> は以下を統合管理します：</p>"
                "<ul>"
                "<li><strong>自動 <code>ext-mounts</code> 生成</strong>: <code>/proc/$PID/mountinfo</code> を解析し、コンテナ外から持ち込まれた <code>-b</code> マウントや <code>resolv.conf</code> 等を <code>--external</code> マップへ自動登録。</li>"
                "<li><strong>隔離 NetNS の引継ぎ</strong>: リストア時は <code>minc-exec</code>（<code>MINC_CRIU_RESTORE=1</code>）が新 NetNS・新 IP・DNAT を作成し、<code>--inherit-fd fd[3]:minc_net</code> で CRIU へ渡す！</li>"
                "<li><strong>セッション＆端末の整合</strong>: <code>-B</code> 起動時の <code>setsid</code> と <code>pivot_root</code> 後の <code>&lt; /dev/null</code> により外部 TTY 依存を切断。</li>"
                "</ul>"
            ), "indigo")
            + '</div>'
            '<div>'
            + code_block(
                """$MINCS_DIR/containers/<UUID>/checkpoints/<NAME>/
├── meta             # backend='criu', arch, timestamp, mode, pre_dumps 等
├── ext-mounts       # /proc/$PID/mountinfo から抽出した外部マウント定義
├── log              # 静止時点の $DIR/log スナップショット
├── storage/         # --leave-running / 名前付き時の upperdir 独立コピー
├── pre-1/, pre-2/   # --pre-dump / --live の反復メモリ差分イメージ
└── criu/            # 最終 criu dump イメージ (pages-1.img, core-*.img...)

# リストア完了の正確な同期（ポーリングの曖昧さを排除）
# CRIU --action-script の post-resume フックで criu-restore.ok を生成！""",
                title="CRIU チェックポイント格納構造と同期設計",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 79: Local C/R & Named Snapshots
    {
        "chapter": CH,
        "title": "ローカル C/R・名前付きスナップショット・可搬アーカイブ",
        "tag": "実践操作",
        "body_html": (
            code_block(
                """# 1. バックグラウンド (-B) で状態を持つコンテナを起動（root + カーネル OverlayFS）
$ sudo minc -r alpine -B --name counter sh -c '
    i=0; while true; do i=$((i+1)); echo "TICK=$i"; sleep 1; done'

# 2. 稼働させたまま名前付きスナップショットを取得 (--leave-running)
$ sudo marten checkpoint --leave-running counter snap1

# 3. 停止チェックポイント（default）を取得して一覧を確認
$ sudo marten checkpoint counter
$ sudo marten checkpoint --list counter
NAME     BACKEND  CREATED               MODE     FS_SNAPSHOT  PRE_DUMPS
default  criu     2026-12-25T10:00:00Z  stopped  no           0
snap1    criu     2026-12-25T09:59:40Z  running  yes          0

# 4. 復元（または別ホストへ運べるスタンドアロン .tar.gz エクスポート）
$ sudo marten restore counter              # default から再開
$ sudo marten checkpoint --standalone --export counter.ckpt.tar.gz counter
$ sudo marten restore --import counter.ckpt.tar.gz --name counter-clone""",
                title="CRIU によるローカル C/R・タイムトラベル・エクスポート",
                size="sm",
            )
            + callout("tip", "ポータブルアーカイブのパイプ転送", "<code>--export -</code> と <code>--import -</code> を組み合わせれば一時ファイルを作らず <code>ssh</code> パイプ越しに直接クローン復元できます。")
        ),
    },
    # Slide 80: Cold vs Live Migration over Single SSH
    {
        "chapter": CH,
        "title": "単一多重化 SSH (ControlMaster) によるコールド／ライブ移行",
        "tag": "マイグレーション設計",
        "body_html": (
            diagram_box(svg_criu_live_flow(), "図 10-1: TCP 22 番（SSH ControlMaster）1本だけで完結する MINCS ライブマイグレーション")
            + '<div class="cols-2" style="margin-top:4px;">'
            + card("なぜ CRIU page-server ポートを開けないのか？", (
                "<p>通常の CRIU 移行は別途 TCP ポートを開放・暗号化設計する必要があり運用ハードルが高いです。MINCS は <strong>SSH <code>ControlMaster</code> 多重化 1 本（TCP 22 のみ）</strong>上で <code>probe</code>・不足レイヤー転送・<code>rsync</code>・<code>pre-dump</code>・<code>finish</code> をすべて完結させます。</p>"
            ), "indigo")
            + card("--live (既定) と --cold の自動制御", (
                "<p>既定は <code>--live</code>（反復 <code>pre-dump</code>）。移行元/先で <code>mem_dirty_track</code> 非対応なら自動で <code>--cold</code> へフォールバック。<code>--check</code> で停止前に完全な事前診断も可能です。</p>"
            ), "teal")
            + '</div>'
        ),
    },
    # Slide 81: Pre-dump Iterative Memory Copy
    {
        "chapter": CH,
        "title": "ライブ移行の要：pre-dump --track-mem によるダウンタイム極小化",
        "tag": "Pre-Copy 技術",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("反復 Pre-Copy の仕組み（Soft-Dirty ページ追跡）", (
                "<ol>"
                "<li><strong>準備フェーズ（無停止）</strong>: 移行先に不足しているベースイメージ層だけを転送し、<code>storage/</code> を初回 <code>rsync</code>。</li>"
                "<li><strong>Pre-Dump 1..N（無停止）</strong>: <code>criu pre-dump --track-mem</code> でコンテナを動かしたままメモリ全ページをダンプ＆転送し、カーネルの <code>soft-dirty</code> ビットをクリア。2回目以降は<strong>書き換わったダーティページだけ</strong>を連鎖（<code>--prev-images-dir</code>）転送！</li>"
                "<li><strong>最終 Stop-and-Copy（極短停止）</strong>: 収束したら元コンテナを停止し、残りの極小ダーティページ＋レジスタ＋<code>storage/</code> 最終差分を送って移行先で即座に <code>criu restore</code>。</li>"
                "</ol>"
            ), "indigo")
            + '</div>'
            '<div>'
            + code_block(
                """# 事前診断（コンテナ無停止で SSH/sudo/CRIU/不足層を一括チェック）
$ sudo marten migrate --check --remote-sudo \\
    -i /root/.ssh/id_mincs_migrate myweb minc-migrator@hostB

# ライブ移行（最大3回 pre-dump・失敗時自動ロールバック・完了後元削除）
$ sudo marten migrate --live --iterations 3 \\
    --rollback --remove-source \\
    --remote-sudo -i /root/.ssh/id_mincs_migrate \\
    -p 18080:80 -b /srv/hostB/data:/var/lib/app \\
    myweb minc-migrator@hostB

# 1台の実機で localhost 宛ループバック移行を検証するレシピ！
$ sudo marten migrate --live --remote-sudo \\
    --remote-mincs-dir /tmp/mincs-dst \\
    --name counter-b counter "$(whoami)@localhost" """,
                title="ライブマイグレーションの実践コマンドと安全オプション",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 82: Hardened SSH & TCP Socket Semantics
    {
        "chapter": CH,
        "title": "最小権限 SSH 硬化設定とネットワーク／TCP ソケットの挙動",
        "tag": "本番運用＆制約",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("最小権限 sudoers ＋ env_reset を緩めない設計", (
                "<p>移行先に専用非特権ユーザー <code>minc-migrator</code> を作り、公開鍵認証のみ・転送禁止にした上で <code>sudoers</code> は 2 バイナリのみ許可します：</p>"
                "<p><code>minc-migrator ALL=(root) NOPASSWD: /usr/local/bin/marten, /usr/bin/rsync</code></p>"
                "<p><strong>セキュリティの工夫</strong>: <code>--mincs-dir</code> や <code>--criu</code> を環境変数ではなく CLI 引数として渡すため、<code>sudo</code> の <code>env_reset</code> を一切緩和する必要がありません。</p>"
            ), "teal")
            + '</div>'
            '<div>'
            + card("TCP / UDP / Unix ソケット移行の正確な理解", (
                "<ul>"
                "<li><strong>待受ソケット (<code>0.0.0.0</code> / <code>::</code>)</strong>: そのまま移行・再開。移行先で新 IP＋<code>-p</code> DNAT が自動再設定される。</li>"
                "<li><strong><code>--tcp-close</code>（異ホスト移行の推奨）</strong>: 確立済み TCP をクリーン切断し、クライアント側の即座な再接続を促す。</li>"
                "<li><strong><code>--tcp-established</code> (<code>TCP_REPAIR</code>)</strong>: ループバック通信・同一ホスト C/R・同一 IP 維持可能な L2/VXLAN/Anycast (<code>-n raw,IF</code>) で有効（NAT 越し異ホストでは conntrack 非継承のため不可）。</li>"
                "<li><strong>コンテナ内完結 <code>AF_UNIX</code></strong>: 移行可（ホスト共有ソケットは不可）。</li>"
                "</ul>"
            ), "amber")
            + '</div></div>'
        ),
    },
    # Slide 83: Limitations of CRIU -> Bridge to Chapter 11
    {
        "chapter": CH,
        "title": "CRIU 方式の構造的限界 —— そして次章のブレイクスルーへ",
        "tag": "課題と展望",
        "body_html": (
            '<div class="lead">CRIU はネイティブコンテナのプロセスを直接凍結できる強力な仕組みですが、Linux カーネルの設計上、以下の<strong>避けられない 4 つの制約</strong>があります。</div>'
            '<div class="cols-2">'
            + card("CRIU の 4 つの壁", (
                "<ol>"
                "<li><strong>ホスト root 権限（<code>sudo</code>）が必須</strong>: <code>ptrace</code>・PID 指定復元・<code>/proc</code> 内部ダンプ・NetNS 再構築に特権が必要。</li>"
                "<li><strong>ルートレス <code>fuse-overlayfs</code> 非対応</strong>: CRIU は FUSE ベースルートFSのダンプを拒否する。</li>"
                "<li><strong>ホストへの CRIU 導入＆カーネル依存</strong>: Ubuntu 24.04+ 等でパッケージ欠如やカーネルバージョン差による復元失敗が起きやすい。</li>"
                "<li><strong>異アーキテクチャ・異カーネル不可</strong>: ホストの <code>uname -m</code> とカーネル機能に強く縛られる。</li>"
                "</ol>"
            ), "rose")
            + card("逆転の発想：次章のルートレス VM C/R へ！", (
                "<p>では、<strong>「プロセスを無理にホスト外から分解して凍結する」のをやめて、コンテナを包む Micro-VM ごと非特権で凍結・移行したらどうなるか？</strong></p>"
                "<ul>"
                "<li><strong>QEMU (<code>--qemu</code>)</strong>: 非特権 QMP + <code>blk</code> CoW + NBD/KVM Pre-Copy で<strong>完全ルートレス・CRIU レス・停止約 10 ms のライブ移行</strong>！</li>"
                "<li><strong>UML (<code>--um</code>)</strong>: <code>/dev/kvm</code> すら不要！6.4 MiB カーネル自身の自己ハイバネーションで<strong>123 ms / 3.2 MiB</strong> の超軽量ルートレス C/R！</li>"
                "</ul>"
            ), "teal")
            + '</div>'
        ),
    },
]

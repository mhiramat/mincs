"""Chapter 12: Summary, Hands-on Labs & References (5 slides)."""

from diagrams import callout, card, code_block, table_html

CH = "12. まとめ・ハンズオン演習・リファレンス"

SLIDES = [
    # Slide 96: Section 12
    {
        "kind": "section",
        "ch_num": 12,
        "chapter": CH,
        "title": "まとめ・ハンズオン演習・リファレンス",
        "en_title": "Architectural Synthesis, Progressive Labs & Source Navigation",
        "goals": [
            "UNIX哲学からルートレス VM ライブ移行まで、MINCS の全技術要素のつながりを俯瞰できる",
            "自分の手元の Linux 環境で段階的に試せるハンズオン演習メニューを持ち帰る",
            "自動テストスイート（runtests.sh）とドキュメント・ソースコードの読み方を把握する",
        ],
    },
    # Slide 97: Big Picture Synthesis
    {
        "chapter": CH,
        "title": "総括：POSIX シェル 1.2 万行が描く Linux コンテナ技術の全地図",
        "tag": "アーキテクチャ総括",
        "body_html": (
            '<div class="metrics-row">'
            '<div class="metric-card"><div class="metric-val">#!/bin/sh</div><div class="metric-lbl">100% 純粋 POSIX シェル</div></div>'
            '<div class="metric-card teal"><div class="metric-val">0</div><div class="metric-lbl">常駐デーモン・外部RPC</div></div>'
            '<div class="metric-card"><div class="metric-val">4 + 15</div><div class="metric-lbl">フロントCLI + libexec</div></div>'
            '<div class="metric-card amber"><div class="metric-val">3</div><div class="metric-lbl">C/R方式 (CRIU/QEMU/UML)</div></div>'
            '</div>'
            '<div class="cols-2" style="margin-top:6px;">'
            + card("MINCS が実証した 4 つの設計テーゼ", (
                "<ol>"
                "<li><strong>最小の抽象化は最大の教材になる</strong>: <code>unshare</code>・<code>mount</code>・<code>pivot_root</code>・<code>setpriv</code> をそのまま並べることで、コンテナの本質が透けて見える。</li>"
                "<li><strong>フロントとバックの疎結合は拡張性を生む</strong>: <code>MINC_*</code>＋<code>$MINC_TMPDIR</code> だけで、基本隔離から <code>polecat</code>、<code>Ermine</code>、<code>minc-porter</code> まで破綻なく積み上がった。</li>"
                "<li><strong>ルートレスを第一級市民にする</strong>: 既定 <code>keep-id</code>・<code>userxattr</code>・外付け <code>pasta</code>・<code>rm_rf_safe</code> で「sudo なし」を標準体験に。</li>"
                "<li><strong>隔離の境界（VM）を状態移行（C/R）の武器に変える</strong>: QEMU <code>blk</code>（停止 10ms）と UML（3.2MiB）により、CRIU と root の壁を越えた。</li>"
                "</ol>"
            ), "indigo")
            + card("次にあなたが試せる発展テーマ", (
                "<ul>"
                "<li><code>minc --debug</code> の出力を 1 行ずつ追いながら、自分で 50 行のミニコンテナを書いてみる。</li>"
                "<li><code>libexec/minc-smuggler</code>（94行）を読んで、自分のローカル Registry からのプル対応を追加してみる。</li>"
                "<li><code>ermine-breeder</code> で最新 Linux カーネルをビルドし、自作カーネルパッチを <code>minc --qemu</code> / <code>--um</code> 上で即座に検証してみる。</li>"
                "<li><code>marten checkpoint</code> + <code>restore --import</code> でステートフルサービスの分岐テスト環境を組んでみる。</li>"
                "</ul>"
            ), "teal")
            + '</div>'
        ),
    },
    # Slide 98: Progressive Hands-on Labs
    {
        "chapter": CH,
        "title": "段階的ハンズオン演習課題（初級 → 中級 → 上級）",
        "tag": "実践ラボ",
        "body_html": (
            '<div class="cols-3">'
            + card("Lab 1: 初級（基本隔離とルートレス）", (
                "<ol>"
                "<li><code>./minc --debug sh -c 'id; ps aux'</code> で Namespace 構築ログを観察する。</li>"
                "<li><code>./minc --user 0 sh</code> で <code>/etc/test</code> を作り、ホストに影響しない（OverlayFS CoW）ことを確認する。</li>"
                "<li><code>systemd-run --user --scope -p Delegate=yes ./minc --pid-max 16 sh</code> で fork 制限を検証する。</li>"
                "</ol>"
            ), "indigo")
            + card("Lab 2: 中級（OCI・polecat・クロス）", (
                "<ol>"
                "<li><code>marten pull alpine</code> → パッケージ導入 → <code>marten commit</code> で独自多層イメージを作る。</li>"
                "<li><code>polecat -o myjq.sh jq --version</code> で 1 ファイルの自己実行コンテナを生成し <code>--info</code> を見る。</li>"
                "<li><code>marten pull --arch arm64 alpine</code> → <code>minc --arch arm64</code> で <code>uname -m</code> を確認する。</li>"
                "</ol>"
            ), "teal")
            + card("Lab 3: 上級（Micro-VM & ルートレス C/R）", (
                "<ol>"
                "<li><code>./ermine-breeder --arch x86_64</code> で専用カーネルをビルドし <code>minc --qemu</code> を起動する。</li>"
                "<li><code>MINC_QEMU_FS=blk</code> で unlinked FD を持つコンテナの <code>--leave-running</code> 分岐クローンを同時実行する。</li>"
                "<li><code>marten migrate --live --remote-mincs-dir /tmp/dst</code> で <code>localhost</code> ルートレスライブ移行を体験する。</li>"
                "</ol>"
            ), "amber")
            + '</div>'
            + callout("tip", "環境を汚さずに安全に試すコツ", "MINCS はリポジトリ直下からそのまま <code>./minc</code>・<code>./marten</code> で実行でき、ルートレス時は <code>~/.local/share/mincs</code> しか使いません。システムへの導入は <code>./install.sh</code>（一般ユーザは <code>~/.local</code> へ）で行えます。")
        ),
    },
    # Slide 99: Automated Test Suite & Contributing
    {
        "chapter": CH,
        "title": "自動テストスイート (runtests.sh) と品質検証ゲート",
        "tag": "開発・テスト",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + code_block(
                """# 1. POSIX 構文 (sh -n) & shellcheck -s sh 静的解析ゲート
$ ./runtests.sh test.d/04_features/00_posix_syntax.sh

# 2. ルートレス自動テスト一式（基本機能 + 全フィーチャ）
$ ./runtests.sh --rootless test.d/00_basic test.d/04_features

# 3. ネットワーク有り環境で OCI / marten テストを実行
$ ./runtests.sh --rootless test.d/02_marten

# 4. ルートレス UML / QEMU C/R・ライブ移行テスト
$ ./runtests.sh --rootless test.d/04_features/18_uml_checkpoint_restore.sh
$ ./runtests.sh --rootless test.d/04_features/19_qemu_checkpoint_restore.sh""",
                title="MINCS 自動テストの実行方法",
                size="sm",
            )
            + '</div>'
            '<div>'
            + card("MINCS 開発に参加するための規約 (AGENTS.md)", (
                "<ul>"
                "<li><strong>厳格な POSIX 準拠</strong>: Bashism 一切禁止。<code>dash -n</code> と <code>shellcheck -s sh</code> を必ずグリーンに保つ。</li>"
                "<li><strong>教育的コメントとトレースマーカー</strong>: 新機能にも <code>#</code> でカーネルプリミティブの理由を書き、<code>:;: '...' ;:</code> を残す。</li>"
                "<li><strong>テストの分離</strong>: root 必須テストは <code># requires: root</code> を宣言し <code>run_root</code> ヘルパ経由で実行。</li>"
                "<li><strong>コミット規約</strong>: 論理単位の原子コミットに分割し、<code>Why / What / How</code> の3部構成で意図を残す。</li>"
                "</ul>"
            ), "indigo")
            + '</div></div>'
        ),
    },
    # Slide 100: References & Closing
    {
        "chapter": CH,
        "title": "リファレンス・ドキュメント案内（ご清聴ありがとうございました）",
        "tag": "クロージング",
        "body_html": (
            table_html(
                ["ドキュメント / リソース", "リポジトリ内パス", "主な内容"],
                [
                    ["<strong>アーキテクチャ総論</strong>", "<code>docs/ja/DESIGN.md</code>", "基本哲学・コンポーネント構成・モダン化方針"],
                    ["<strong>フロントエンド CLI 設計</strong>", "<code>docs/ja/frontends.md</code>", "<code>minc</code> / <code>marten</code> / <code>polecat</code> / <code>ermine-breeder</code> / 補完"],
                    ["<strong>バックエンド詳細リファレンス</strong>", "<code>docs/ja/backends.md</code>", "<code>libexec/minc-*</code> 全15モジュールの実装詳細"],
                    ["<strong>CRIU マイグレーションガイド</strong>", "<code>docs/ja/migration.md</code>", "CRIU 導入・SSH 硬化設定・<code>sudoers</code>・TCP 挙動"],
                    ["<strong>ルートレス QEMU C/R ガイド</strong>", "<code>docs/ja/rootless-qemu-snapshot.md</code>", "<code>virtiofs</code> / <code>blk</code> CoW・<code>minc-qmp</code>・ライブ移行"],
                    ["<strong>ルートレス UML C/R ガイド</strong>", "<code>docs/ja/rootless-um-snapshot.md</code>", "<code>topic/um-unified</code>・<code>hibernate.c</code>・<code>.minc-orphan</code>・SMP"],
                    ["<strong>コーディング＆開発規約</strong>", "<code>AGENTS.md</code>", "POSIX規約・セキュリティ・テスト要件"],
                ],
                compact=True,
            )
            + '<div style="margin-top:8px;">'
            + callout("note", "本講義スライドの再ビルド方法", "スライドのソースデータは <code>docs/slides/slides_data/</code> に章別で整理されています。修正後は <code>python3 docs/slides/build.py</code> を実行するだけで単一 HTML（<code>docs/slides/mincs-lecture-ja.html</code>）を再生成できます。ブラウザの <code>PDF</code> ボタン（<code>Ctrl+P</code>）から 16:9 PDF としてそのまま配布も可能です。")
            + '</div>'
        ),
    },
]

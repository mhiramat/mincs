"""Chapter 6: OCI Container Image Integration & marten (9 slides)."""

from diagrams import callout, card, code_block, diagram_box, svg_oci_layers, table_html

CH = "06. OCI準拠コンテナイメージ連携とmarten"

SLIDES = [
    # Slide 45: Section 06
    {
        "kind": "section",
        "ch_num": 6,
        "chapter": CH,
        "title": "OCI 準拠コンテナイメージ連携と marten",
        "en_title": "OCI Image/Distribution Specs, minc-smuggler, minc-farm & marten",
        "goals": [
            "OCI イメージの標準構造（Image Index / Manifest / Config / Layer tar.gz）を理解する",
            "curl + jq のみ94行で実装された minc-smuggler が Registry v2 からイメージを取得する流れを追える",
            "minc-farm の多層レイヤー合成と marten のコンテナライフサイクル管理を使いこなせる",
        ],
    },
    # Slide 46: OCI Image & Distribution Spec Basics
    {
        "chapter": CH,
        "title": "OCI Image Spec / Distribution Spec の基礎知識",
        "tag": "標準仕様",
        "body_html": (
            '<div class="lead">Docker Hub や GitHub Container Registry 上のコンテナイメージは、<strong>OCI (Open Container Initiative)</strong> の JSON メタデータ＋圧縮 tar レイヤー群という極めてシンプルな HTTP REST API で配信されています。</div>'
            '<div class="cols-4">'
            + card("1. Bearer 認証", (
                "<p><code>auth.docker.io/token</code> へ <code>scope=repository:REPO:pull</code> を投げ、匿名アクセストークンを取得。</p>"
            ), "indigo")
            + card("2. Image Index", (
                "<p>マルチアーキイメージの目次 JSON。<code>platform.os</code>・<code>architecture</code>・<code>variant</code> ごとの digest を列挙。</p>"
            ), "teal")
            + card("3. Image Manifest", (
                "<p>特定アーキテクチャ用の設計図。<code>config.digest</code> と順序付き <code>layers[].digest</code> を保持。</p>"
            ), "amber")
            + card("4. Config &amp; Blobs", (
                "<p><code>config.json</code>（環境変数・CMD等）と、ファイルシステム差分を収めた <code>tar+gzip</code> 形式のレイヤー blob 群。</p>"
            ), "rose")
            + '</div>'
            + '<div style="margin-top:6px;">'
            + diagram_box(svg_oci_layers(), "図 6-1: OCI Registry から minc-farm 多層ストア、そしてコンテナ OverlayFS 実行までのデータフロー")
            + '</div>'
        ),
    },
    # Slide 47: minc-smuggler (94 lines!)
    {
        "chapter": CH,
        "title": "ソース解剖：94 行の OCI クライアント libexec/minc-smuggler",
        "tag": "実装の美学",
        "body_html": (
            '<div class="cols-2-wide">'
            '<div>'
            + code_block(
                """# libexec/minc-smuggler（全 94 行の核心抜粋）
get_pull_token() {
  curl -f -s "https://auth.docker.io/token?service=registry.docker.io&scope=repository:$1:pull" \\
    | jq -r .token
}
get_manifest() {
  curl -f -s -L -H "Authorization: Bearer $3" \\
    -H "Accept: application/vnd.oci.image.index.v1+json, \\
        application/vnd.docker.distribution.manifest.list.v2+json, \\
        application/vnd.oci.image.manifest.v1+json, \\
        application/vnd.docker.distribution.manifest.v2+json" \\
    "https://index.docker.io/v2/$1/manifests/$2"
}
# マルチアーキ Image Index (.manifests != null) なら対象 arch/variant を解決
if jq -e '.manifests != null' < manifest.json >/dev/null 2>&1; then
  SUB_DIGEST=$(jq -r --arg arch "$ARCH" --arg var "$VARIANT" \\
    '.manifests[] | select(.platform.os=="linux"
      and .platform.architecture==$arch
      and .platform.variant==$var) | .digest' < manifest.json | head -n 1)
  get_manifest "$REPO" "$SUB_DIGEST" "$TOKEN" > manifest.json
fi
# config.json と全レイヤー blob を順次ダウンロード
jq -r '.layers[].digest' < manifest.json | while read -r d; do
  pull_layer "$d" "$REPO" "$TOKEN"
done""",
                title="libexec/minc-smuggler (わずか 94 行!)",
                size="xs",
            )
            + '</div>'
            '<div>'
            + card("94 行で実現していること", (
                "<ul>"
                "<li><strong>OCI &amp; Docker v2 両対応</strong>: 4種の <code>Accept</code> ヘッダで両フォーマットを受理。</li>"
                "<li><strong>8 アーキテクチャ自動マッピング</strong>: <code>amd64</code>, <code>arm64</code>, <code>arm</code> (<code>v7</code>/<code>v5</code>), <code>386</code>, <code>ppc64le</code>, <code>riscv64</code>, <code>s390x</code>, <code>loongarch64</code>。</li>"
                "<li><strong>依存は <code>curl</code> と <code>jq</code> のみ</strong>: 専用の Go/Rust ライブラリなしでプロトコルの全容を一望できる最高の教材。</li>"
                "</ul>"
            ), "indigo")
            + '</div></div>'
        ),
    },
    # Slide 48: minc-farm storage architecture
    {
        "chapter": CH,
        "title": "libexec/minc-farm：ファイルシステム透過な多層ストア設計",
        "tag": "ストレージ管理",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + code_block(
                """$MINCS_DIR/   # root: /var/lib/mincs  /  rootless: ~/.local/share/mincs
├── images/
│   ├── <SHA256-base>/
│   │   └── root/         # 読取専用レイヤー本体（Layer 0）
│   └── <SHA256-top>/
│       ├── baseid        # 親イメージの SHA256 を1行テキストで記録
│       ├── name          # タグ名（例: alpine, ubuntu:24.04）
│       ├── root/         # 差分レイヤー本体（Layer 1）
│       └── layer.sfs     # (QEMU blk モード時の SquashFS キャッシュ)
└── containers/
    └── <SHA256-cont>/
        ├── baseid        # 起動元イメージの SHA256
        ├── utsname       # コンテナ名（marten の ID 解決対象）
        ├── storage/      # OverlayFS upperdir（全変更差分）
        ├── work/         # OverlayFS workdir
        ├── root/         # OverlayFS merged
        ├── settings / pid / ipv4 / cgroup / log
        └── checkpoints/  # CRIU / QEMU / UML チェックポイント群""",
                title="$MINCS_DIR のディレクトリ構造",
                size="sm",
            )
            + '</div>'
            '<div>'
            + card("minc-farm の設計上の工夫", (
                "<ul>"
                "<li><strong>ID 解決（<code>c2uuid</code> / <code>i2uuid</code>）</strong>: 名前完全一致を最優先し、一致しなければ UUID の前方一致（短縮ハッシュ）で柔軟に解決。</li>"
                "<li><strong>生存確認の正確性</strong>: <code>lc</code> は <code>pid</code> ファイルの有無だけでなく <code>kill -0 \"$PID\"</code> で実プロセス生存を確認し、<code>RUNNING</code> / <code>CHECKPOINTED</code> / <code>STOPPED</code> を正確に判定。</li>"
                "<li><strong>安全な再帰削除 (<code>rmi -f</code>)</strong>: 親イメージに依存する子イメージ・コンテナをサブシェル再帰で検出し、<code>rm_rf_safe()</code> で subuid ファイルごと安全に一括削除。</li>"
                "<li><strong>設定ファイル上書き</strong>: <code>/etc/mincs.conf</code> や <code>~/.config/mincs.conf</code>、環境変数 <code>MINCS_DIR</code> で保存先を自在に変更可能。</li>"
                "</ul>"
            ), "teal")
            + '</div></div>'
        ),
    },
    # Slide 49: imagestack & marten commit
    {
        "chapter": CH,
        "title": "多層合成 (imagestack) と marten commit のシンプルな原理",
        "tag": "レイヤー操作",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("1. imagestack: 再帰で lowerdir 文字列を生成", (
                "<p>多層イメージからコンテナを起動する際、<code>minc-farm imagestack &lt;ID&gt;</code> は <code>baseid</code> ファイルを親へ親へと辿り、OverlayFS がそのまま受け取れるコロン区切り文字列を返します。</p>"
            ), "indigo")
            + '<div style="margin-top:8px;">'
            + code_block(
                """# minc-farm imagestack の出力例
$ marten li
e84c...  14M  my-python
9a1f...  7.8M alpine

$ ./libexec/minc-farm imagestack my-python
~/.local/share/mincs/images/e84c.../root:\\
~/.local/share/mincs/images/9a1f.../root
# -> そのまま minc-coat の lowerdir=... へ渡される！""",
                title="baseid チェーンから OverlayFS lowerdir へ",
                size="sm",
            )
            + '</div>'
            '</div>'
            '<div>'
            + card("2. marten commit: storage/ を新レイヤー化するだけ！", (
                "<p>コンテナ内で行ったファイル変更はすべて <code>containers/&lt;UUID&gt;/storage/</code> に集約されています。</p>"
                "<p>したがって <code>marten commit &lt;CID&gt;</code> は：</p>"
                "<ol>"
                "<li>新しいイメージ UUID ディレクトリを作成</li>"
                "<li>コンテナの <code>baseid</code> を新イメージの <code>baseid</code> にコピー</li>"
                "<li>コンテナの <code>storage/</code>（UML の <code>.minc-orphan</code> 等は除外）を新イメージの <code>root/</code> として取り込む</li>"
                "</ol>"
                "<p><strong>これだけで差分イメージレイヤーの完成です！</strong></p>"
            ), "teal")
            + '</div></div>'
        ),
    },
    # Slide 50: marten command reference
    {
        "chapter": CH,
        "title": "marten コマンド体系：イメージとコンテナのライフサイクル管理",
        "tag": "フロントエンドCLI",
        "body_html": (
            table_html(
                ["分類", "コマンド", "主な動作・バックエンド連携"],
                [
                    ["<strong>イメージ取得</strong>", "<code>marten pull [--arch A] [--name N] IMAGE</code>", "<code>minc-smuggler</code> で OCI 取得 → 非特権 tar 展開で各層を <code>minc-farm</code> 登録"],
                    ["<strong>インポート</strong>", "<code>marten import DIR | docker-save.tar</code>", "ローカル rootfs ディレクトリや <code>docker save</code> アーカイブを取り込み"],
                    ["<strong>レイヤー管理</strong>", "<code>marten li</code> / <code>commit</code> / <code>tag</code> / <code>rmi [-f]</code>", "イメージ一覧・差分確定・名前付与・依存込み再帰削除"],
                    ["<strong>一覧・検査</strong>", "<code>marten lc [-l] [-v/--wide]</code> / <code>inspect [--json]</code>", "稼働状態・IP・公開ポート・CKPT数表示、<code>minc-appraiser</code> で詳細 JSON 出力"],
                    ["<strong>操作・デバッグ</strong>", "<code>marten exec UUID [CMD]</code> / <code>logs [-f] [--debug]</code>", "<code>nsenter -t $PID -a</code> で稼働コンテナへ進入（ルートレスは <code>--preserve-credentials</code>）"],
                    ["<strong>終了・削除</strong>", "<code>marten stop</code> / <code>kill [SIG]</code> / <code>rm</code>", "<code>SIGTERM</code> → 5秒後 <code>cgroup.kill</code> で安全停止、<code>rm_rf_safe</code> で削除"],
                    ["<strong>状態移行</strong>", "<code>marten checkpoint</code> / <code>restore</code> / <code>migrate</code>", "<code>minc-porter</code> 経由で CRIU / QEMU / UML の C/R・スナップショット・SSH 移行"],
                ],
                compact=True,
            )
            + callout("tip", "minc と marten の役割分担", "<code>marten</code> はイメージや既存コンテナを「管理」し、<code>minc -r &lt;IMAGE&gt;</code> はそのイメージから新しいコンテナを「実行」します。<code>minc -t &lt;CONTAINER&gt;</code> で停止中コンテナを再起動することもできます。")
        ),
    },
    # Slide 51: Docker archive compat & unprivileged tar extract
    {
        "chapter": CH,
        "title": "Docker イメージ互換と非特権レイヤー展開の工夫",
        "tag": "互換性とルートレス",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("1. docker save との双方向互換 (import_docker)", (
                "<ul>"
                "<li>モダンな <strong><code>manifest.json</code></strong>（OCI <code>blobs/sha256/*</code> および Docker <code>*/layer.tar</code> 両形式）を優先解析。</li>"
                "<li>旧来の <code>repositories</code>＋<code>&lt;id&gt;/json</code> 親リンク形式も維持。</li>"
                "<li>オフライン環境やプライベートビルド済み Docker イメージを <code>docker save alpine | marten import</code> で即座に MINCS へ持ち込める。</li>"
                "</ul>"
            ), "indigo")
            + '</div>'
            '<div>'
            + card("2. ルートレスでの tar 所有権展開 (extract_layer_tar)", (
                "<ul>"
                "<li>OS イメージの tar には <code>root</code>・<code>www-data</code>・<code>nobody</code> など多様な UID が含まれる。</li>"
                "<li>非 root の <code>marten</code> は <code>unshare --user --map-root-user --map-auto tar -x</code> 内で展開し、すべての所有権を <strong>subuid 空間へ正確に再現</strong>。</li>"
                "<li>UserNS が制限された環境でも <code>tar --no-same-owner</code> へ自動フォールバックし失敗させない。</li>"
                "</ul>"
            ), "teal")
            + '</div></div>'
            + code_block(
                """# Docker でビルドしたイメージを MINCS へそのままインポートして実行！
$ docker save nginx:alpine -o nginx.tar
$ marten import nginx.tar
$ marten li
$ minc -r nginx -n pasta -p 18080:80 nginx -g 'daemon off;' """,
                title="Docker イメージとのシームレスな連携例",
                size="sm",
            )
        ),
    },
    # Slide 52: minc-appraiser
    {
        "chapter": CH,
        "title": "libexec/minc-appraiser：jq 非依存の純 POSIX コンテナ検査",
        "tag": "可観測性",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("設計のこだわり（599行の読み取り専用モジュール）", (
                "<ul>"
                "<li><strong>ストレージ参照のカプセル化</strong>: <code>$MINCS_DIR</code> 定義を重複させず、ID 解決や <code>lowerdir</code> 取得はすべて <code>minc-farm</code> へ委譲。</li>"
                "<li><strong>環境汚染ゼロの安全な設定読込</strong>: <code>$DIR/settings</code> を独立 <code>sh -s</code> サブシェルで評価し、<code>s_*</code> 変数群へ隔離取り込み。</li>"
                "<li><strong>稼働状態と静的設定の厳密分離</strong>: <code>kill -0</code> が成功した <code>RUNNING</code> 時のみ <code>/proc/$PID/cmdline</code>・<code>VmRSS</code>・稼働時間・<code>ipv4</code> を表示（停止時は <code>-</code> / <code>null</code>）。</li>"
                "<li><strong>純 POSIX JSON 生成</strong>: <code>awk</code> 製の <code>json_escape</code> で <code>jq</code> なしの最小環境でも妥当な <code>--json</code> を出力！</li>"
                "</ul>"
            ), "indigo")
            + '</div>'
            '<div>'
            + code_block(
                """$ marten inspect --json web
{
  "id": "e41481bf37d0...",
  "name": "web",
  "status": "RUNNING",
  "pid": 14820,
  "image": "alpine",
  "runtime": { "rootless": true, "mode": "keep-id", "vm": null },
  "network": { "mode": "pasta", "ports": ["18080:8080"] },
  "resources": { "vm_rss_kb": 4216, "uptime_sec": 84 },
  "checkpoints": [
    { "name": "snap1", "backend": "qemu", "mode": "running" }
  ]
}""",
                title="marten inspect --json の出力構造イメージ",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 53: Hands-on OCI + marten workflow
    {
        "chapter": CH,
        "title": "実演ワークフロー：pull → 起動 → exec → commit → 再利用",
        "tag": "実演・ハンズオン",
        "body_html": (
            code_block(
                """# 1. Docker Hub から Alpine イメージをルートレスで取得（sudo 不要）
$ marten pull alpine
Downloading manifest.json -> config.json -> sha256:...

# 2. 仮想 root (--user 0) でコンテナを起動し、パッケージを追加
$ minc -r alpine --user 0 --name my-dev sh -c 'apk add --no-cache curl jq && echo "ready" > /etc/my-dev'

# 3. 変更差分 (storage/) を新しい多層イメージとして確定＆タグ付け！
$ marten commit my-dev
$ marten tag <NEW_IMAGE_ID> alpine-tools
$ marten li
ID            SIZE  NAME
7f3a91c0...   12M   alpine-tools   # baseid -> alpine（差分レイヤーのみ保持！）
9a1f20b8...   7.8M  alpine

# 4. 作成したカスタムイメージでバックグラウンドサービスを起動＆操作
$ minc -r alpine-tools -B --name api -n pasta -p 18080:8080 sh -c 'while true; do sleep 60; done'
$ marten lc -v
$ marten exec api sh -c 'cat /etc/my-dev && curl --version | head -n 1'
$ marten stop api && marten rm api""",
                title="OCI イメージのライフサイクル実践（全ステップ非特権）",
                size="sm",
            )
            + callout("tip", "コンテナ再利用 (-t)", "停止済みコンテナ <code>my-dev</code> に対して <code>minc -t my-dev sh</code> を実行すると、<code>storage/</code> の変更を保持したまま同じコンテナへ再入できます。")
        ),
    },
]

"""Chapter 4: Rootless Container Technologies (10 slides)."""

from diagrams import (
    callout,
    card,
    code_block,
    diagram_box,
    svg_net_compare,
    svg_rootless_modes,
    table_html,
)

CH = "04. ルートレスコンテナ技術"

SLIDES = [
    # Slide 28: Section 04
    {
        "kind": "section",
        "ch_num": 4,
        "chapter": CH,
        "title": "ルートレスコンテナ技術",
        "en_title": "User Namespaces, keep-id vs Virtual Root, userxattr OverlayFS & pasta",
        "goals": [
            "User Namespace により非特権ユーザーが安全にコンテナを構築できる仕組みを理解する",
            "MINCSの2つのUIDモード（既定 keep-id vs --user 0 仮想root）の設計と使い分けを説明できる",
            "ルートレス特有の壁（OverlayFS・subuid削除・ネットワーク）をMINCSがどう突破しているか把握する",
        ],
    },
    # Slide 29: Why Rootless?
    {
        "chapter": CH,
        "title": "なぜルートレスか：User Namespace による特権境界の転換",
        "tag": "セキュリティ基礎",
        "body_html": (
            '<div class="lead">従来のコンテナは起動時にホスト <code>root</code>（<code>CAP_SYS_ADMIN</code>）を必要としました。万が一カーネル脆弱性や設定ミスで脱出されると<strong>ホスト全体の root を奪取される</strong>リスクがあります。</div>'
            '<div class="cols-2">'
            + card("User Namespace (CLONE_NEWUSER) の核心", (
                "<ul>"
                "<li>一般ユーザーでも <code>unshare -U</code> により<strong>自分専用の新しい User Namespace</strong> を作成できる。</li>"
                "<li>その空間の内部では、Mount/PID/UTS/IPC/Net の各 Namespace を作るための Capability を保持できる。</li>"
                "<li>しかしホスト空間に対しては<strong>最初から最後まで一般ユーザー UID（例: 1000）のまま</strong>であり、ホスト側の特権操作は一切不可能。</li>"
                "</ul>"
            ), "teal")
            + card("MINCS における自動ルートレス化", (
                "<ul>"
                "<li><code>[ \"$(id -u)\" -ne 0 ]</code> を検知するだけで自動的に <code>MINC_ROOTLESS=1</code> が有効化。特別な設定コマンドやデーモン切替は不要！</li>"
                "<li>ストレージ先も自動的に <code>~/.local/share/mincs</code>、一時作業領域は <code>$XDG_RUNTIME_DIR</code>（<code>0700</code>）へ切り替わる。</li>"
                "<li><code>minc</code>, <code>marten</code>, <code>polecat</code>, <code>--qemu</code>, <code>--um</code> すべてが一貫してルートレス動作に対応。</li>"
                "</ul>"
            ), "indigo")
            + '</div>'
            + callout("warn", "Ubuntu 24.04+ の AppArmor 制約について", "Ubuntu 24.04 等では <code>kernel.apparmor_restrict_unprivileged_userns=1</code> により非特権 UserNS が既定で制限される場合があります。MINCS には <code>samples/apparmor/</code> に専用プロファイル例を同梱しています。")
        ),
    },
    # Slide 30: Two Modes Diagram
    {
        "chapter": CH,
        "title": "MINCS の 2 つのルートレス UID マッピング戦略",
        "tag": "アーキテクチャ設計",
        "body_html": (
            diagram_box(svg_rootless_modes(), "図 4-1: MINCS ルートレスモードの二層設計（既定 keep-id vs --user 0 仮想 root）")
            + '<div style="margin-top:6px;">'
            + callout("note", "なぜ Podman の既定（仮想 root）ではなく keep-id を既定にしたのか？", "<code>minc sh</code> のようにホスト環境をそのままサンドボックス化するユースケースでは、<strong>ホストとコンテナで UID が一致し、かつアプリに余計な偽 root 権限すら渡さない keep-id 方式</strong>が最も自然で安全だからです。パッケージ導入時だけ明示的に <code>--user 0</code> を指定します。")
            + '</div>'
        ),
    },
    # Slide 31: keep-id deep dive
    {
        "chapter": CH,
        "title": "既定 keep-id モードの内部実装（最小特権の実現）",
        "tag": "keep-id 詳細",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("2 段階の巧妙な Capability ライフサイクル", (
                "<ol>"
                "<li><strong>構築フェーズ (<code>minc-exec</code> → <code>minc-core</code>)</strong>:<br>"
                "<code>unshare --map-current-user --keep-caps</code> で突入。UID 1000 のまま <strong>ambient / inheritable Capability</strong> を一時的に保持しているため、<code>mount</code>・<code>pivot_root</code>・<code>hostname</code> がすべて成功する！</li>"
                "<li><strong>実行直前フェーズ (<code>minc-leash</code>)</strong>:<br>"
                "ルート切替が終わった直後に <code>setpriv --ambient-caps=-all --inh-caps=-all --bounding-set=-sys_chroot</code> を適用し、構築用 Capability を<strong>完全に剥奪</strong>してからユーザーコマンドを <code>exec</code> する。</li>"
                "</ol>"
            ), "teal")
            + '</div>'
            '<div>'
            + code_block(
                """# 1. minc-exec: keep-id 時の unshare 引数
unshare -iumpf -C --map-current-user --keep-caps \\
  "$MINCCORE" "$@"

# 2. minc-leash: ユーザーコマンド実行直前に全 Capability を剥奪
exec setpriv \\
  --bounding-set=-sys_chroot \\
  --ambient-caps=-all \\
  --inh-caps=-all \\
  -- "$@"

# 確認: コンテナ内の CapEff / CapAmb はすべて 0000000000000000 !
$ minc grep -E '^(Uid|CapEff|CapAmb):' /proc/self/status
Uid:    1000    1000    1000    1000
CapEff: 0000000000000000
CapAmb: 0000000000000000""",
                title="keep-id における Capability 制御と実測確認",
                size="sm",
            )
            + '<div style="margin-top:8px;">'
            + callout("sec", "暗黙の権限昇格を許さない設計", "古い <code>util-linux</code> 等で <code>--map-current-user</code> や <code>setpriv --ambient-caps</code> が非対応の場合、MINCS は暗黙に仮想 root へフォールバックせず<strong>明示的にエラー終了</strong>します。")
            + '</div>'
            '</div></div>'
        ),
    },
    # Slide 32: Virtual Root & subuid
    {
        "chapter": CH,
        "title": "--user 0 仮想 root モードと /etc/subuid・--map-auto",
        "tag": "マルチUID対応",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("単一 UID マップの限界と --map-auto", (
                "<p><code>unshare --map-root-user</code>（<code>-r</code>）だけでは、コンテナ内の <code>UID 0</code> しかマップされません。そのため <code>apt</code> や <code>tar</code> が <code>chown 100:101</code> や <code>setuid(65534)</code> を行うと <code>EINVAL</code> で失敗します。</p>"
                "<p>そこで MINCS の <code>build_rootless_unshare_opts()</code> は以下を自動判定します：</p>"
                "<ol>"
                "<li><code>newuidmap</code>/<code>newgidmap</code> と <code>/etc/subuid</code>・<code>/etc/subgid</code> があれば <strong><code>--map-root-user --map-auto</code></strong>（65,536個のUID/GID領域を自動マッピング）。</li>"
                "<li>無ければ単一UIDの <code>--map-root-user</code>（BusyBox時は <code>-r</code>）へフォールバック。</li>"
                "</ol>"
            ), "indigo")
            + '</div>'
            '<div>'
            + code_block(
                """# /etc/subuid の例（ユーザー mhiramat に 65536 個の副 UID を割当）
$ grep "$USER" /etc/subuid /etc/subgid
/etc/subuid:mhiramat:100000:65536
/etc/subgid:mhiramat:100000:65536

# --user 0 で仮想 root に入り、uid_map を観察する
$ minc --user 0 cat /proc/self/uid_map
         0       1000          1    # コンテナ 0      -> ホスト 1000
         1     100000      65536    # コンテナ 1..65536 -> ホスト 100000..

# marten pull の非特権 tar 展開も --map-auto 内で実行！
unshare --user --map-root-user --map-auto \\
  tar -xpf "$layer_tar" -C "$dest" """,
                title="subuid マッピングと非特権レイヤー展開",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 33: Rootless OverlayFS
    {
        "chapter": CH,
        "title": "ルートレス FS の壁と突破：userxattr OverlayFS vs fuse-overlayfs",
        "tag": "ファイルシステム",
        "body_html": (
            '<div class="lead">かつて OverlayFS は削除/不透明ディレクトリのメタデータに <code>trusted.overlay.*</code> 拡張属性（ホスト root 専用）を使うため、User Namespace 内でマウントできませんでした。</div>'
            '<div class="cols-2">'
            + card("第1選択: Linux 5.11+ カーネル userxattr", (
                "<ul>"
                "<li><code>mount -t overlay -o userxattr,...</code> を指定すると、メタデータ格納先が非特権でも書ける <strong><code>user.overlay.*</code></strong> に切り替わる。</li>"
                "<li><strong>利点</strong>: FUSE デーモン不要、カーネル空間内で完結するためネイティブ並みの I/O 性能。</li>"
                "<li><strong>制約</strong>: <code>lowerdir</code> に <code>user.*</code> 非対応FSが混ざる場合や、カーネル 5.11 未満では失敗する。</li>"
                "</ul>"
            ), "teal")
            + card("第2選択: fuse-overlayfs 自動フォールバック", (
                "<ul>"
                "<li>カーネルマウントが失敗すると <code>minc-coat</code> が自動で <code>fuse-overlayfs</code> へ切替。</li>"
                "<li><strong>keep-id 時</strong>: <code>squash_to_uid=$UID,squash_to_gid=$GID,nosuid</code> を付与し、ホスト root 所有ディレクトリ配下の copy-up 失敗（<code>EINVAL</code>）を防止。</li>"
                "<li><strong>仮想 root 時</strong>: <code>squash_to_root,nosuid</code> でホスト root 所有ファイル（未マップ＝<code>nobody</code>）をコンテナ <code>0:0</code> に見せる。</li>"
                "</ul>"
            ), "indigo")
            + '</div>'
            + callout("tip", "さらに最小構成にしたい場合 (-D)", "OverlayFS も <code>fuse-overlayfs</code> も使えない極小環境では <code>-D/--direct</code> で直接 bind マウントする逃げ道も用意されています。")
        ),
    },
    # Slide 34: Rootless Pitfalls & Solutions
    {
        "chapter": CH,
        "title": "ルートレス実装で踏む 4 つのカーネルの罠と MINCS の解決策",
        "tag": "実戦エンジニアリング",
        "body_html": (
            table_html(
                ["ルートレス特有の罠（症状）", "カーネル内部の原因", "MINCS の解決策"],
                [
                    ["<code>&gt; /dev/null</code> が <code>EACCES</code> で失敗", "<code>/dev</code> の <code>tmpfs</code> が既定 <code>1777</code>（sticky）＋ <code>fs.protected_regular &gt;= 1</code> 下で異所有者ファイルを開けない", "<code>/dev</code> を必ず <code>mount -t tmpfs -o mode=0755,nosuid</code> でマウント (<code>minc-core</code>)"],
                    ["<code>remount,ro,bind</code> が <code>EPERM</code> で失敗", "非特権 UserNS では親マウントのロック済みフラグ（<code>nosuid,nodev,noexec,relatime</code>等）を省略した再マウントが拒否される", "<code>/proc/self/mountinfo</code> から既存フラグを読み取り保持する <code>remount_ro_bind()</code> を実装 (<code>minc-leash</code>)"],
                    ["<code>devpts</code> マウントや <code>setgroups</code> が失敗", "単一 UID マップでは <code>gid=5</code> (tty) が未マップ、かつ <code>/proc/self/setgroups</code> が <code>deny</code>", "<code>gid=5</code> 省略リトライ (<code>minc-core</code>)、<code>setgroups=deny</code> 時は <code>--clear-groups</code> をスキップ (<code>minc-leash</code>)"],
                    ["コンテナ削除時に <code>Permission denied</code>", "<code>--map-auto</code> 内で生成されたファイルがホスト側 subuid (100000+) 所有になり一般ユーザの <code>rm -rf</code> で消せない", "失敗時に <code>unshare --user --map-root-user --map-auto rm -rf</code> で消す <code>rm_rf_safe()</code> を共通化"],
                ],
                compact=True,
            )
            + callout("note", "教材としての価値", "これらの4点は Linux ルートレスコンテナを自作する誰もが必ず直面するカーネル仕様です。MINCS はすべて標準ツールと数行の POSIX シェルで解決しており、動作原理を直接読解できます。")
        ),
    },
    # Slide 35: Network Comparison Diagram
    {
        "chapter": CH,
        "title": "ネットワークの二極設計：特権 minc-dens vs ルートレス pasta",
        "tag": "ネットワーク仮想化",
        "body_html": (
            diagram_box(svg_net_compare(), "図 4-2: 特権モード (minc-dens: bridge/veth/nftables) とルートレスモード (pasta 外付け PID アタッチ) の対比")
            + '<div class="cols-2" style="margin-top:4px;">'
            + card("minc-dens（特権時）の堅牢化ポイント", (
                "<ul>"
                "<li><code>nftables</code>（専用 <code>table ip mincs</code>）優先、<code>iptables</code> フォールバック。</li>"
                "<li>並列起動時の IP 衝突を防ぐ <strong><code>flock -x</code></strong> 排他リース（<code>mkdir</code> スピンロック代替付き）。</li>"
                "<li><code>-p</code> ルールにコメントタグを付け、停止時にハンドル指定で精密削除。</li>"
                "</ul>"
            ), "indigo")
            + card("pasta / slirp4netns（ルートレス時）の利点", (
                "<ul>"
                "<li>ホスト側 <code>CAP_NET_ADMIN</code> 不要。一般ユーザーの通常 TCP/UDP ソケットへ変換して外部と通信。</li>"
                "<li><code>pasta</code> は Linux <code>splice(2)</code> による高速転送と、ホスト側と同じ IP/経路の自動コピー（<code>--config-net</code>）を提供。</li>"
                "</ul>"
            ), "teal")
            + '</div>'
        ),
    },
    # Slide 36: Why attach pasta from outside?
    {
        "chapter": CH,
        "title": "設計の勘所：なぜ pasta を「外側から PID アタッチ」するのか",
        "tag": "pasta 統合設計",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("やりがちなアンチパターン: pasta で unshare を包む", (
                "<p><code>pasta --config-net -- unshare ...</code> のように <code>pasta</code> に子コマンドを起動させると：</p>"
                "<ul>"
                "<li><code>pasta</code> 自身が独自の User Namespace を先に作ってしまうため、内側の <code>unshare --map-auto</code>（<code>newuidmap</code>）が<strong>二重 UserNS で破綻</strong>する。</li>"
                "<li>Ubuntu 等の AppArmor 環境で <code>pasta</code> 専用の追加プロファイルや遷移設定が必要になる。</li>"
                "</ul>"
            ), "rose")
            + '<div style="margin-top:8px;">'
            + card("MINCS の正解: unshare -n + 外部からの PID アタッチ", (
                "<ol>"
                "<li><code>minc-exec</code> が <code>unshare -n</code> で新しい NetNS を作成。</li>"
                "<li><code>minc-core</code> が <code>$MINC_TMPDIR/pid</code> を書き出した直後に、ホスト側の <code>minc-exec</code> が <code>pasta --config-net -q -P pasta.pid $_pports $PID</code> を実行！</li>"
                "<li>コンテナ終了時は <code>pasta.pid</code> を確実に後始末。</li>"
                "</ol>"
            ), "teal")
            + '</div>'
            '</div>'
            '<div>'
            + code_block(
                """# libexec/minc-exec のルートレス pasta アタッチ（概念抜粋）
# -p 18080:8080 -> pasta の "-t 18080:8080" へ変換
# -p 5353:53:udp -> pasta の "-u 5353:53" へ変換

# 1. バックグラウンドで unshare -iumpf -n -C --map-* を起動
# 2. $MINC_TMPDIR/pid の出現を待機
while [ ! -s "$MINC_TMPDIR/pid" ]; do sleep 0.05; done
_cpid=$(cat "$MINC_TMPDIR/pid")

# 3. 外側からコンテナの NetNS へ pasta をアタッチ！
pasta --config-net -q \\
  -P "$MINC_TMPDIR/pasta.pid" \\
  -t 18080:8080 "$_cpid" """,
                title="外付け pasta PID アタッチの実装フロー",
                size="sm",
            )
            + '<div style="margin-top:8px;">'
            + callout("tip", "slirp4netns フォールバック", "<code>pasta</code> が未導入の環境では自動的に <code>slirp4netns</code> へ切り替わり、<code>-n raw</code> 指定時はループバックのみの完全オフライン隔離になります。")
            + '</div>'
            '</div></div>'
        ),
    },
    # Slide 37: Hands-on comparison of root vs keep-id vs --user 0
    {
        "chapter": CH,
        "title": "実演コマンド比較：root / keep-id / --user 0 の挙動の違い",
        "tag": "実演・ハンズオン",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + code_block(
                """# 1. 既定ルートレス (keep-id): ホスト UID 維持・Capability ゼロ
$ minc sh -c 'id; touch /etc/test_fail 2>&1; touch /tmp/ok && ls -l /tmp/ok'
uid=1000(mhiramat) gid=1000(mhiramat)
touch: cannot touch '/etc/test_fail': Permission denied
-rw-rw-r-- 1 mhiramat mhiramat 0 /tmp/ok

# 2. ルートレス仮想 root (--user 0): コンテナ内のみ root 権限！
#    OverlayFS のおかげでホストの /etc は一切汚れない
$ minc --user 0 sh -c 'id; echo "in container" > /etc/demo; cat /etc/demo'
uid=0(root) gid=0(root)
in container
$ ls /etc/demo
ls: cannot access '/etc/demo': No such file or directory

# 3. ルートレス + ネットワーク隔離 + ポート公開 (-p)
$ minc -n pasta -p 18080:8080 python3 -m http.server 8080""",
                title="3つの実行モードの動作比較（すべて sudo 不要！）",
                size="sm",
            )
            + '</div>'
            '<div>'
            + table_html(
                ["項目", "既定 keep-id", "<code>--user 0</code>", "<code>sudo minc</code>"],
                [
                    ["<strong>sudo 要否</strong>", "不要", "不要", "必要"],
                    ["<strong>コンテナ内 UID</strong>", "実行者 (1000)", "0 (仮想root)", "0 (実root)"],
                    ["<strong>-b 共有ファイル所有権</strong>", "<span class='badge-ok'>完全一致</span>", "root 扱い", "root 所有化"],
                    ["<strong>apt / apk / chown</strong>", "不可", "<span class='badge-ok'>可 (subuid)</span>", "<span class='badge-ok'>可</span>"],
                    ["<strong>推奨用途</strong>", "日常サンドボックス・開発ツール隔離", "イメージ構築・パッケージ実験", "CRIU・mincbr0 ブリッジ網"],
                ],
                compact=True,
            )
            + '</div></div>'
        ),
    },
]

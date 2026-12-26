"""Chapter 3: Linux Namespaces & Basic Container Design (11 slides)."""

from diagrams import (
    callout,
    card,
    code_block,
    diagram_box,
    steps_list,
    svg_overlayfs,
    svg_pivot_root,
    table_html,
)

CH = "03. 名前空間と基本コンテナの設計"

SLIDES = [
    # Slide 17: Section 03
    {
        "kind": "section",
        "ch_num": 3,
        "chapter": CH,
        "title": "Linux名前空間と基本コンテナの構築",
        "en_title": "Namespaces, OverlayFS, pivot_root & Capability Dropping",
        "goals": [
            "7種類のLinux Namespaceそれぞれの役割と unshare(1) のオプション対応を理解する",
            "OverlayFS・合成/dev・/proc保護・pivot_root による安全かつ軽量なルートFS隔離を説明できる",
            "minc --debug の実トレースログを読み解き、コンテナ起動の全手順を追跡できる",
        ],
    },
    # Slide 18: 7 Namespaces
    {
        "chapter": CH,
        "title": "Linux の 7 つの名前空間 (Namespace) と unshare(1)",
        "tag": "カーネル基礎",
        "body_html": (
            '<div class="lead">MINCS の基本コンテナは <code>unshare -iumpf -C</code>（＋必要時 <code>-n</code>・<code>-U</code>）1回の呼び出しで複数のグローバル資源をまとめて隔離します。</div>'
            + table_html(
                ["Namespace", "unshare フラグ", "隔離されるカーネル資源", "MINCSでの利用"],
                [
                    ["<strong>Mount (mnt)</strong>", "<code>-m</code>", "マウントポイントの木構造", "OverlayFS・<code>/proc</code>・<code>/dev</code>・<code>pivot_root</code> の基盤（常時有効）"],
                    ["<strong>PID (pid)</strong>", "<code>-p -f</code>", "プロセスID空間（新空間の先頭が PID 1）", "ホストのプロセスを不可視化。<code>-f</code>(fork) で子プロセスを PID 1 にする"],
                    ["<strong>UTS (uts)</strong>", "<code>-u</code>", "ホスト名 (<code>hostname</code>)・NISドメイン名", "<code>--name</code> によるコンテナ独立ホスト名を設定（常時有効）"],
                    ["<strong>IPC (ipc)</strong>", "<code>-i</code>", "System V IPC・POSIX メッセージキュー", "ホストや他コンテナとの共有メモリ衝突を防止（常時有効）"],
                    ["<strong>Cgroup (cgroup)</strong>", "<code>-C</code>", "<code>/proc/self/cgroup</code> のルート視点", "対応カーネルで自動有効化し、コンテナ自身のcgroupを <code>/</code> として見せる"],
                    ["<strong>Network (net)</strong>", "<code>-n</code> / <code>ip netns</code>", "NIC・IP・ルーティング・ポート・iptables", "<code>-n</code> 指定時に有効化（rootは <code>ip netns</code>、rootlessは <code>-n</code>+<code>pasta</code>）"],
                    ["<strong>User (user)</strong>", "<code>-U</code> / <code>--map-*</code>", "UID/GID マッピングと独立 Capability 集合", "非root実行時（ルートレス）に自動有効化（第4章で詳解）"],
                ],
                compact=True,
            )
            + callout("note", "なぜ -p に -f (--fork) が必須なのか？", "<code>unshare(CLONE_NEWPID)</code> を呼んだプロセス自身は旧 PID 名前空間に残ります。その<strong>最初の子プロセス</strong>が新空間の PID 1 になるため、<code>-f</code> でフォークすることが不可欠です。")
        ),
    },
    # Slide 19: Stage 2 minc-exec
    {
        "chapter": CH,
        "title": "Stage 2: minc-exec — Namespace 突入前のホスト側準備",
        "tag": "libexec/minc-exec",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + steps_list([
                "<strong>設定の永続保存</strong>: <code>MINC_*</code> 変数を POSIX クォート形式で <code>$MINC_TMPDIR/settings</code> に書き出す。",
                "<strong>ネットワーク準備</strong>: 特権時は <code>ip netns add</code> + <code>minc-dens</code>（veth/ブリッジ/DNAT）、ルートレス時は <code>unshare -n</code> + 外部 <code>pasta</code> アタッチを予約。",
                "<strong>DNS と /etc/hosts の自動生成</strong>: <code>systemd-resolved</code> の <code>127.0.0.53</code>（独立NetNSから到達不可！）を避け、<code>/run/systemd/resolve/resolv.conf</code> の上流DNSを継承（無ければ <code>8.8.8.8</code>）。",
                "<strong>CPU親和性 &amp; Cgroups</strong>: <code>--cpu</code> を <code>taskset -ap</code> で適用し、<code>minc-cage --prepare $$</code> 実行後に <code>minc-cage</code> を source して自らを Cgroup に入れる。",
                "<strong>シグナル転送と unshare 突入</strong>: <code>INT</code>/<code>QUIT</code> をコンテナ PID へ転送する trap を張り、<code>unshare -iumpf -C ... minc-core</code> を起動。",
            ])
            + '</div>'
            '<div>'
            + code_block(
                """# minc-exec における DNS 上流解決の工夫
# 独立した NetNS 内ではホストの 127.0.0.53 に届かないため
# systemd-resolved の上流 resolv.conf を優先的に参照する
if [ -r /run/systemd/resolve/resolv.conf ]; then
  _src=/run/systemd/resolve/resolv.conf
else
  _src=/etc/resolv.conf
fi
# ループバック (127.*) 以外の nameserver だけを抽出
awk '$1 == "nameserver" && $2 !~ /^127\\./ { print }' "$_src" \\
  > "$MINC_TMPDIR/resolv.conf"

# 名前空間へ突入（rootless時は --map-* が追加される）
unshare -iumpf -C $ROOTLESS_OPT "$MINCCORE" "$@" """,
                title="libexec/minc-exec の主要処理（抜粋）",
                size="sm",
            )
            + '<div style="margin-top:8px;">'
            + callout("tip", "CRIU リストア時の再利用", "<code>MINC_CRIU_RESTORE</code> が立っている場合、<code>minc-exec</code> は NetNS・Cgroups・後処理の枠組みを丸ごと流用し、<code>minc-core</code> の代わりに <code>minc-porter _restore-exec</code> を起動します。")
            + '</div>'
            '</div></div>'
        ),
    },
    # Slide 20: Stage 3 minc-core & Host PID Trick
    {
        "chapter": CH,
        "title": "Stage 3: minc-core — PID 1 の最初の仕事とホスト PID 記録",
        "tag": "libexec/minc-core",
        "body_html": (
            '<div class="lead"><code>minc-core</code> は新 PID 名前空間の <strong>PID 1</strong> として動き始めます。しかしこの瞬間、<code>/proc</code> はまだ<strong>ホスト側の procfs</strong> が見えています——MINCSはこの一瞬の非対称性を巧みに利用します。</div>'
            '<div class="cols-2">'
            '<div>'
            + code_block(
                """# libexec/minc-core 冒頭: /proc 再マウント「前」に実行！
# /proc/self/stat の第 4 フィールド (PPID) は、
# 現在の /proc がホスト名前空間のものなので
# ホスト側から見た自分自身（または親）の PID を取得できる。
:;: 'Get the PID in parent namespace from procfs' ;:
if [ -r /proc/self/stat ]; then
  # $$ は新 PID NS では "1" になるが、
  # ホスト procfs 上の /proc/self はホスト側実 PID を指す！
  MINC_PID=$(cut -d' ' -f1 /proc/self/stat)
  echo "$MINC_PID" > "$MINC_TMPDIR/pid"
fi

# この直後に UTS ホスト名設定 & マウント伝搬を private 化
hostname "$MINC_UTSNAME"
mount --make-rprivate /""",
                title="なぜ /proc 再マウント前に PID を記録するのか",
                size="sm",
            )
            + '</div>'
            '<div>'
            + card("ホスト PID ($MINC_TMPDIR/pid) の 5 つの用途", (
                "<ol>"
                "<li><strong>シグナル転送</strong>: <code>minc-exec</code> が <code>Ctrl+C</code> (SIGINT) をコンテナへ届ける。</li>"
                "<li><strong>ルートレス網アタッチ</strong>: <code>pasta</code> / <code>slirp4netns</code> が外側から NetNS に接続。</li>"
                "<li><strong>ftrace フィルタ</strong>: <code>minc-hunt</code> が <code>set_event_pid</code> へ書き込む。</li>"
                "<li><strong>管理コマンド連携</strong>: <code>marten exec</code> (<code>nsenter -t $PID</code>)、<code>marten stop</code>、<code>marten lc</code> (<code>kill -0</code>) が参照。</li>"
                "<li><strong>検査・C/R</strong>: <code>minc-appraiser</code> や <code>minc-porter</code> の対象特定。</li>"
                "</ol>"
            ), "indigo")
            + '</div></div>'
        ),
    },
    # Slide 21: Mount Propagation & --make-rprivate
    {
        "chapter": CH,
        "title": "マウント伝搬の隔離：なぜ mount --make-rprivate / が必須なのか",
        "tag": "Mount Namespace",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("systemd 以降の Linux の落とし穴 (shared propagation)", (
                "<p>現代の Linux（systemd 起動環境）では、ルートマウント <code>/</code> の伝搬タイプは既定で <strong><code>shared</code></strong> です。</p>"
                "<p>そのまま <code>unshare -m</code> してもマウントイベントは親子 Namespace 間で双方向伝播するため、コンテナ内で <code>mount -t proc</code> や <code>umount</code> を行うと<strong>ホスト側のマウントテーブルが破壊される</strong>危険があります。</p>"
            ), "rose")
            + '<div style="margin-top:10px;">'
            + card("MINCS での 2 重の防御", (
                "<ul>"
                "<li><code>minc-core</code> 冒頭で <code>mount --make-rprivate /</code> を実行し、全サブツリーを完全独立（private）化。</li>"
                "<li><code>pivot_root</code> 直前にも <code>/.orig</code> を <code>--make-rprivate</code> してから <code>umount -n -l</code> することで、ホスト側のマウント解除事故をゼロにする。</li>"
                "</ul>"
            ), "teal")
            + '</div>'
            '</div>'
            '<div>'
            + table_html(
                ["伝搬タイプ", "子→親へ伝搬", "親→子へ伝搬", "コンテナでの評価"],
                [
                    ["<code>shared</code> (systemd既定)", "<span class='badge-no'>する（危険！）</span>", "する", "ホスト破壊の原因"],
                    ["<code>slave</code>", "しない", "する", "片方向同期（一部用途）"],
                    ["<code>private</code>", "<span class='badge-ok'>しない</span>", "<span class='badge-ok'>しない</span>", "<strong>コンテナ隔離の標準</strong>"],
                    ["<code>unbindable</code>", "しない", "しない", "bind不可の特殊用途"],
                ],
                compact=True,
            )
            + '<div style="margin-top:10px;">'
            + code_block(
                """# ホストの伝搬状態を確認する実験コマンド
$ findmnt -o TARGET,PROPAGATION /
TARGET PROPAGATION
/      shared

# コンテナ内（minc-core 実行後）では完全隔離
$ minc findmnt -o TARGET,PROPAGATION /
TARGET PROPAGATION
/      private""",
                title="findmnt による伝搬タイプ確認",
                size="sm",
            )
            + '</div></div></div>'
        ),
    },
    # Slide 22: OverlayFS
    {
        "chapter": CH,
        "title": "ファイルシステム仮想化：OverlayFS と Copy-on-Write (CoW)",
        "tag": "ストレージ基礎",
        "body_html": (
            '<div class="cols-2-wide">'
            + diagram_box(svg_overlayfs(), "図 3-1: OverlayFS の 4 ディレクトリ構造と多層 lowerdir 合成")
            + '<div>'
            + card("OverlayFS の 3 つのキー動作", (
                "<ul>"
                "<li><strong>読み取り（Read）</strong>: まず <code>upperdir</code> を探し、無ければ <code>lowerdir</code> を上位層から順に検索。コピーは一切起きない（起動が瞬時）。</li>"
                "<li><strong>書き換え（Copy-up）</strong>: <code>lowerdir</code> にあるファイルを書き込む瞬間だけ、<code>workdir</code> 経由で <code>upperdir</code> へコピーしてから変更。ベースOS（<code>/</code>）は1バイトも汚れない。</li>"
                "<li><strong>削除（Whiteout）</strong>: <code>lowerdir</code> のファイルを <code>rm</code> すると、<code>upperdir</code> に特殊な文字デバイス（major 0, minor 0）が作られ「消えたこと」を表現する。</li>"
                "</ul>"
            ), "indigo")
            + '<div style="margin-top:10px;">'
            + callout("tip", "ホスト `/` をそのままサンドボックス化", "<code>minc sh</code> は <code>lowerdir=/</code> として OverlayFS を張るため、<strong>イメージを1つもダウンロードせずに</strong>ホスト環境を破壊不能な使い捨てサンドボックスにできます。")
            + '</div>'
            '</div></div>'
        ),
    },
    # Slide 23: minc-coat anatomy
    {
        "chapter": CH,
        "title": "実装解剖：libexec/minc-coat（わずか 89 行）",
        "tag": "ソースコード精読",
        "body_html": (
            '<div class="cols-2-wide">'
            '<div>'
            + code_block(
                """# libexec/minc-coat の核心（抜粋・実コード準拠）
RD=$TMPDIR/root; UD=$TMPDIR/storage; WD=$TMPDIR/work
mkdir -p "$RD" "$UD" "$WD"

if [ -n "${MINC_DIRECT:-}" ]; then
  mount -o bind "$BASEDIR" "$RD"             # -D: CoW なし直接バインド
elif [ -n "${MINC_ROOTLESS:-}" ]; then
  # 1) まず Linux 5.11+ カーネルネイティブ userxattr を試行
  if ! mount -t overlay \\
       -o "userxattr,upperdir=$UD,lowerdir=$BASEDIR,workdir=$WD" \\
       overlayfs "$RD" 2>/dev/null; then
    # 2) 失敗時は fuse-overlayfs へ自動フォールバック
    #    keep-id: squash_to_uid/gid  /  仮想root: squash_to_root
    fuse-overlayfs -o "...,static_nlink,lowerdir=$BASEDIR,..." "$RD"
  fi
else
  # 特権モード: 標準カーネル OverlayFS
  mount -t overlay -o "upperdir=$UD,lowerdir=$BASEDIR,workdir=$WD" \\
    overlayfs "$RD"
fi""",
                title="libexec/minc-coat (89 lines total)",
                size="sm",
            )
            + '</div>'
            '<div>'
            + card("89行に凝縮された実戦ノウハウ", (
                "<ul>"
                "<li><strong><code>MINC_DIRECT (-D)</code></strong>: 変更をホストへ直接反映したいビルド用途や、Ermine ゲスト内で既にホスト側 OverlayFS が掛かっている場合に使用。</li>"
                "<li><strong><code>userxattr</code> 優先</strong>: Linux 5.11 以降なら FUSE のコンテキストスイッチなしで高速なルートレス OverlayFS が動く。</li>"
                "<li><strong><code>static_nlink</code> 最適化</strong>: <code>fuse-overlayfs</code> が巨大な <code>lowerdir</code>（ホスト <code>/dev</code> 等）のリンク数を毎回走査するのを省き、<strong>起動を約 330ms 短縮</strong>。</li>"
                "<li><strong>UML <code>ino=1</code> 衝突回避</strong>: ルートレス <code>/</code> 上で <code>dev/proc/sys/tmp</code> を <code>upperdir</code> に事前作成し、<code>hostfs</code> の inode エイリアス問題を防止。</li>"
                "</ul>"
            ), "teal")
            + '</div></div>'
        ),
    },
    # Slide 24: Synthetic /dev & /proc Hardening
    {
        "chapter": CH,
        "title": "合成 /dev と /proc・/sys の要塞化（minc-core）",
        "tag": "セキュリティ設計",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("1. 合成 /dev の構築（ホストデバイス露出の遮断）", (
                "<ul>"
                "<li><code>mount -t tmpfs -o mode=0755,nosuid tmpfs \"$RD/dev\"</code><br>"
                "★ <strong>重要</strong>: <code>tmpfs</code> 既定の <code>1777</code>（スティッキービット）にすると、<code>fs.protected_regular &gt;= 1</code> 環境下のルートレスで <code>&gt; /dev/null</code> が <code>EACCES</code> になるため <strong><code>0755</code> が必須</strong>！</li>"
                "<li>最小6デバイスのみ bind: <code>null, zero, full, random, urandom, tty</code></li>"
                "<li><code>/dev/fd</code>・<code>std{in,out,err}</code> リンク、独立 <code>/dev/shm</code> (<code>nosuid,nodev,noexec</code>)、新規 <code>devpts</code>（<code>newinstance,ptmxmode=0666</code>）を構成。</li>"
                "</ul>"
            ), "indigo")
            + '</div>'
            '<div>'
            + card("2. 新規 /proc マウントと危険パスの防御", (
                "<ul>"
                "<li><code>mount -t proc -o rw,nosuid,nodev,noexec proc \"$RD/proc\"</code><br>ホストのプロセスを完全不可視化し、コンテナ内 PID 1..N のみ表示。</li>"
                "<li><strong>2段階 Read-Only 化 (<code>bindmount_ro</code>)</strong>: <code>/proc/sys</code>, <code>/proc/sysrq-trigger</code>, <code>/proc/irq</code>, <code>/proc/bus</code> を <code>--bind</code> → <code>remount,ro,bind</code> で書込禁止。</li>"
                "<li><strong>/dev/null マスク</strong>: カーネルメモリや鍵情報を含む <code>/proc/kcore</code>, <code>/proc/keys</code>, <code>/proc/timer_list</code>, <code>/proc/sched_debug</code> を <code>/dev/null</code> で覆い隠す。</li>"
                "</ul>"
            ), "rose")
            + '</div></div>'
            + callout("note", "なぜ mknod ではなく bind mount なのか？", "非特権 User Namespace 内では <code>mknod(2)</code> によるキャラクタデバイス作成がカーネルに禁止されています。ホストの <code>/dev/null</code> 等を <code>mount --bind</code> することで、root・ルートレス両対応の安全な合成 <code>/dev</code> を実現しています。")
        ),
    },
    # Slide 25: pivot_root vs chroot
    {
        "chapter": CH,
        "title": "Stage 4: minc-leash — pivot_root(2) による完全なルート切替",
        "tag": "libexec/minc-leash",
        "body_html": (
            diagram_box(svg_pivot_root(), "図 3-2: pivot_root + umount -n -l /.orig によるホストルートツリーの完全切り離し")
            + '<div class="cols-2" style="margin-top:4px;">'
            + card("なぜ chroot だけでは不十分なのか？", (
                "<ul>"
                "<li><code>chroot(2)</code> はプロセスごとのルートポインタを変えるだけで、ホストのマウント木自体は残存する。</li>"
                "<li>特権を持つと <code>mkdir</code> + <code>chroot</code> + <code>cd ..</code> の繰り返しで容易にホストへ脱出（chroot breakout）できる。</li>"
                "<li><code>pivot_root(2)</code> ＋ <code>umount -n -l /.orig</code> なら旧ルートそのものが Mount NS から消滅するため脱出不能。</li>"
                "</ul>"
            ), "rose")
            + card("MINCS の実戦的フォールバックと -n オプション", (
                "<ul>"
                "<li><strong><code>umount -n</code> 必須</strong>: 切替直後は <code>/etc/mtab</code> 更新が失敗し得るため <code>--no-mtab</code> を常に付与。</li>"
                "<li><strong>initramfs 判定</strong>: <code>/proc/mounts</code> の最後の <code>/</code> 行が <code>rootfs</code> のときだけ（またはホスト側 <code>strace</code> 時）<code>chroot</code> へ自動フォールバック。</li>"
                "<li><strong><code>--readonly</code></strong>: <code>umount /.orig</code> 直後に <code>remount,ro /</code> を適用。</li>"
                "</ul>"
            ), "indigo")
            + '</div>'
        ),
    },
    # Slide 26: setpriv, wash, X11 scrubbing
    {
        "chapter": CH,
        "title": "権限削減と最終 exec：setpriv(1)・wash()・X11 遮断",
        "tag": "最小特権の徹底",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("1. setpriv(1) による libcap (capsh) 依存の廃止", (
                "<ul>"
                "<li>外部の <code>libcap</code> / <code>capsh</code> 依存を排し、<code>util-linux</code>・BusyBox 双方に標準搭載される <code>setpriv(1)</code> に一本化。</li>"
                "<li>既定で <code>-sys_chroot</code> を落とし、<code>--nocaps</code>（例: <code>sys_admin,net_raw</code>）や <code>--no-new-privs</code>、<code>--user UID:GID</code> を適用。</li>"
                "<li><code>setpriv --help</code> を実行時検査し、<code>--reuid</code> 非対応の BusyBox では <code>setpriv ... -- chpst -u</code> へ自動チェーン。</li>"
                "</ul>"
            ), "indigo")
            + '<div style="margin-top:8px;">'
            + card("2. X11 情報の自動遮断 (-X 未指定時)", (
                "<p><code>-X/--X11</code> 未指定時は <code>DISPLAY</code> と <code>XAUTHORITY</code> を自動消去。ホストGUIへの不正アクセス防止に加え、独立NetNS下で抽象Unixソケットに接続できずシェルプロファイルがエラーを出す問題も防ぎます。</p>"
            ), "rose")
            + '</div>'
            '</div>'
            '<div>'
            + code_block(
                """# minc-leash の高速 POSIX wash() 実装（抜粋）
# pivot_root 後に外部バイナリ (env/grep/cut) を起動せず
# シェル組み込みの "export -p" だけで ^MINC_ を一括削除！
wash() {
  if [ "$1" = "^MINC_" ]; then
    _ep=$(export -p)
    # 行ごとに "export MINC_*" を抽出して unset
    ...
    unset $_vars
  fi
  [ "${USE_X11:-0}" -eq 0 ] && unset DISPLAY XAUTHORITY
}

# -e KEY=VAL を反映してから最終 exec（PID 1 がユーザーコマンドに置換）
apply_env_list "${MINC_ENV_LIST:-}"
exec "$SETPRIV" $SETPRIV_OPTS -- "$@" """,
                title="libexec/minc-leash の最終ステージ",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 27: Real minc --debug walkthrough
    {
        "chapter": CH,
        "title": "実演トレース：minc --debug の実出力で追う起動シーケンス",
        "tag": "実機ログ解説",
        "body_html": (
            '<div class="cols-2-wide">'
            '<div>'
            + code_block(
                """$ ./minc --debug sh -c 'echo "UID=$(id -u) PID=$$ HOST=$(hostname)"'
+ : Setup temporary working directory for this container
+ : Enter new namespace and execute command
+ unshare -iumpf -C --map-current-user --keep-caps ./libexec/minc-core ...
+ : Get the PID in parent namespace from procfs
+ : Make current mount namespace private
+ mount --make-rprivate /
+ : Mount unprivileged overlayfs (Linux 5.11+ userxattr) or fuse-overlayfs
+ mount -t overlay -o userxattr,upperdir=.../storage,lowerdir=/,workdir=.../work overlayfs .../root
+ : Bind fundamental device files to new /dev
+ mount --bind /dev/null .../root/dev/null    # (zero, full, random, urandom, tty)
+ mount -t devpts -o noexec,nosuid,mode=0620,newinstance,ptmxmode=0666 devpts .../root/dev/pts
+ : Do not bind procfs, since it shows outside pids
+ mount -t proc -o rw,nosuid,nodev,noexec,relatime proc .../root/proc
+ mount -n -o remount,bind,ro,... .../root/proc/sys .../root/proc/sys
+ mount --bind /dev/null .../root/proc/kcore  # (keys, timer_list もマスク)
+ : Exec leash (pivot_root/setpriv) to run command in new rootfs
+ exec ./libexec/minc-leash .../root sh -c ...
+ pivot_root . .orig
+ umount -n -l /.orig
+ exec /usr/bin/setpriv --bounding-set=-sys_chroot --ambient-caps=-all --inh-caps=-all -- /usr/bin/sh ...
UID=1000 PID=1 HOST=devst16""",
                title="実機で取得した ./minc --debug トレース（抜粋）",
                size="xs",
            )
            + '</div>'
            '<div>'
            + card("このログから読み取れる 4 つの事実", (
                "<ol>"
                "<li><strong>自動ルートレス判定</strong>: 一般ユーザ実行のため <code>--map-current-user --keep-caps</code> が自動選択された。</li>"
                "<li><strong>カーネル OverlayFS</strong>: Linux 5.11+ の <code>userxattr</code> が1発で成功し FUSE 不要で起動。</li>"
                "<li><strong>段階的防御</strong>: <code>/proc/sys</code> 等の ro 再マウントと <code>/proc/kcore</code> マスクが明示的に見える。</li>"
                "<li><strong>結果の確認</strong>: <code>UID=1000</code>（keep-id）・<code>PID=1</code>（新PID NS）・Capability 全剥奪で完了！</li>"
                "</ol>"
            ), "teal")
            + '</div></div>'
        ),
    },
]

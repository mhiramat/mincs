"""Chapter 9: Secure Micro-VM Containers with Ermine (9 slides)."""

from diagrams import callout, card, code_block, diagram_box, svg_ermine_boot, table_html

CH = "09. VMを使ったよりセキュアなコンテナ：Ermine"

SLIDES = [
    # Slide 67: Section 09
    {
        "kind": "section",
        "ch_num": 9,
        "chapter": CH,
        "title": "VMを使ったよりセキュアなコンテナ：Ermine",
        "en_title": "Hypervisor Isolation, ermine-breeder, QEMU/KVM & User-Mode Linux",
        "goals": [
            "Namespace コンテナのカーネル共有リスクと、Micro-VM（ハードウェア/独立カーネル隔離）の意義を理解する",
            "ermine-breeder が最小 Linux カーネル＋静的 BusyBox＋MINCS から Ermine VM を構築する仕組みを把握する",
            "minc --qemu と minc --um の起動アーキテクチャ・高速化技法・ネットワーク構成を説明できる",
        ],
    },
    # Slide 68: Why Micro-VM Containers?
    {
        "chapter": CH,
        "title": "Namespace コンテナの限界と Micro-VM による強固な分離",
        "tag": "セキュリティ境界",
        "body_html": (
            '<div class="lead">Namespace + Cgroups コンテナは高速ですが、すべてのコンテナが<strong>単一のホスト Linux カーネル（300以上のシステムコール面）を共有</strong>しています。カーネル脆弱性1つで境界を突破され得ます。</div>'
            '<div class="cols-2">'
            + card("通常コンテナの攻撃面 (Shared Kernel)", (
                "<ul>"
                "<li>コンテナ内アプリが発行する全システムコールを<strong>ホストカーネルが直接処理</strong>する。</li>"
                "<li>信頼できないコードやマルチテナント処理、実験的カーネル機能のテストには隔離強度が不足する場合がある。</li>"
                "<li>ホストと異なるカーネル設定・バージョン・アーキテクチャの動作検証ができない。</li>"
                "</ul>"
            ), "rose")
            + card("Ermine Micro-VM の解決 (Dedicated Kernel)", (
                "<ul>"
                "<li>コンテナごとに<strong>軽量な専用 Linux カーネル（Ermine）</strong>を起動し、ハードウェア仮想化（KVM）または独立プロセス空間（UML）で完全隔離。</li>"
                "<li>ホストへ露出するインターフェースは最小限の VirtIO デバイス（FS/blk/net/serial）だけ。</li>"
                "<li>しかもユーザーから見た操作は通常の <code>minc</code> に <strong><code>--qemu</code> または <code>--um</code> を1つ足すだけ</strong>！</li>"
                "</ul>"
            ), "indigo")
            + '</div>'
            + callout("tip", "さらに大きな副産物（第11章への伏線）", "コンテナを専用 Micro-VM の中に閉じ込めることで、セキュリティ強化だけでなく<strong>「sudo 不要・CRIU 不要のルートレス Checkpoint/Restore とライブマイグレーション」</strong>が可能になります！")
        ),
    },
    # Slide 69: Ermine Boot Flow Diagram
    {
        "chapter": CH,
        "title": "Ermine の全体起動フロー：同じ MINCS がゲスト内でも動く！",
        "tag": "アーキテクチャ",
        "body_html": (
            diagram_box(svg_ermine_boot(), "図 9-1: ホスト minc-moult から Ermine Micro-VM 起動、そしてゲスト内 minc 実行までの透過パイプライン")
            + '<div class="cols-2" style="margin-top:4px;">'
            + card("POSIX シェル統一の究極の恩恵", (
                "<p>Ermine の initramfs には<strong>ホストとまったく同じ MINCS スクリプト群</strong>と静的リンク BusyBox が組み込まれています。そのためゲスト内部でも同じ <code>minc -r /mnt/root -D</code> パイプラインでコンテナ隔離・環境設定・シグナル処理を一貫実行できます。</p>"
            ), "indigo")
            + card("MINC_GUEST_MODE 高速化パス", (
                "<p>最新の MINCS ではゲスト内起動時に <code>MINC_GUEST_MODE=1</code>・BusyBox <code>NOFORK/STANDALONE</code>・ホスト生成済み <code>resolv.conf/hosts</code> 再利用・<code>minc.fs=</code> カーネル引数明示により、不要な fork とプローブを削ぎ落とした高速ブートを実現しています。</p>"
            ), "teal")
            + '</div>'
        ),
    },
    # Slide 70: ermine-breeder
    {
        "chapter": CH,
        "title": "ermine-breeder：最小 Linux カーネル＋BusyBox initramfs ビルダー",
        "tag": "VMイメージ生成",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("ermine-breeder のビルド構成（ermine/defaults.conf）", (
                "<ul>"
                "<li><strong>最新安定版の自動解決</strong>: <code>LINUX_URL</code>, <code>BUSYBOX_URL</code>, <code>IPROUTE2_URL</code> が空なら <code>kernel.org/releases.json</code> 等から自動取得。</li>"
                "<li><strong>専用ミニマルカーネル</strong>: <code>VIRTIO_FS</code>, <code>VIRTIO_BLK</code>, <code>VIRTIO_CONSOLE</code>, <code>SQUASHFS(ZSTD/XZ/LZ4)</code>, <code>EXT4_FS</code>, <code>OVERLAY_FS</code>, <code>RTC_HCTOSYS</code> 等を必要十分で有効化。</li>"
                "<li><strong>静的 BusyBox 必須アプレット明示有効化</strong>: <code>PIVOT_ROOT</code>, <code>SWITCH_ROOT</code>, <code>UNSHARE</code>, <code>NSENTER</code>, <code>SETPRIV</code>(+Caps), <code>CHPST</code>, <code>FLOCK</code>, <code>TASKSET</code>, <code>SETSID</code>, <code>RESIZE</code>, <code>NOFORK/STANDALONE</code>。</li>"
                "<li><strong>成果物</strong>: <code>libexec/ermine/vmlinuz.&lt;arch&gt;</code> ＋ <code>initramfs.&lt;arch&gt;</code>（＋SHA-256 sidecar）。</li>"
                "</ul>"
            ), "indigo")
            + '</div>'
            '<div>'
            + code_block(
                """# ネイティブ (x86_64) 用 Ermine QEMU イメージをビルド
$ ./ermine-breeder --arch x86_64

# 異アーキテクチャ (arm64 / riscv64 等) を自動クロスビルド
$ ./ermine-breeder --arch arm64

# User-Mode Linux (UML) イメージをビルド
# (SMP / HIBERNATION / UML_CHECKPOINT 自動有効化)
$ ./ermine-breeder --arch um

# コンテナ内でクリーンにセルフビルド (debootstrap + minc)
$ sudo ./ermine-breeder selfbuild ./work-deb --arch x86_64

# ビルド済み Ermine を対話テスト起動
$ ./ermine-breeder testrun --arch x86_64 --net""",
                title="ermine-breeder の主要コマンド",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 71: switch_root & Linux 7.x nullfs direct pivot_root
    {
        "chapter": CH,
        "title": "initramfs 上で pivot_root を動かす工夫と Linux 7.x 高速化",
        "tag": "カーネル内部詳細",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("問題：initramfs (rootfs) では pivot_root(2) が EINVAL になる", (
                "<p>Linux カーネル仕様上、初期 initramfs が展開される <code>rootfs</code> はマウント木の絶対根（親マウントなし）であるため、<code>pivot_root(2)</code> を呼ぶと <strong><code>EINVAL</code></strong> で失敗します。</p>"
                "<p><strong>従来の解決策 (<code>/init</code> の <code>switch_root</code> ブートストラップ)</strong>:</p>"
                "<ol>"
                "<li><code>/init</code> が新しい <code>tmpfs</code> を <code>/newroot</code> にマウント</li>"
                "<li>initramfs の全中身を <code>/newroot</code> へ移動</li>"
                "<li><code>exec /sbin/switch_root /newroot /sbin/init</code> でルート切替 → 以降の <code>/</code> は通常 <code>tmpfs</code> となり <code>pivot_root(2)</code> が正常動作！</li>"
                "</ol>"
            ), "amber")
            + '</div>'
            '<div>'
            + card("進化：Linux 7.x nullfs initramfs での直接 pivot_root", (
                "<p>新しい Linux 7.x カーネルでは、<code>rootfs</code> の下に <code>nullfs</code> マウントを挟むことで <strong><code>switch_root</code> の全ファイルコピーを省略し、initramfs から直接 <code>pivot_root(2)</code> できる</strong>ようになりました。</p>"
                "<p><code>ermine-breeder</code> と <code>minc-leash</code> はこれを自動判別し、対応カーネルではコピーレスの最短ブート経路を選択します。</p>"
            ), "teal")
            + '<div style="margin-top:8px;">'
            + callout("note", "minc-leash の誤判定防止", "<code>/proc/mounts</code> の<strong>最後（最上位）の <code>/</code> エントリ</strong>だけを検査するため、<code>switch_root</code> 後の <code>tmpfs</code> 環境を <code>rootfs</code> と誤認せず確実に <code>pivot_root</code> を使います。")
            + '</div>'
            '</div></div>'
        ),
    },
    # Slide 72: Backend 1 - QEMU/KVM (--qemu)
    {
        "chapter": CH,
        "title": "Micro-VM バックエンド①：QEMU/KVM (--qemu) の高速・最小構成",
        "tag": "libexec/minc-moult",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("ハードウェアエミュレーションの徹底した軽量化", (
                "<ul>"
                "<li><strong>不要レガシーデバイスの全廃 (<code>x86_64</code>)</strong>:<br><code>-M q35,sata=off,smbus=off,i8042=off,graphics=off</code>＋<code>-display none -nodefaults -no-reboot</code>。</li>"
                "<li><strong>高速ファームウェア &amp; KVM</strong>: <code>/dev/kvm</code> 利用可能時は <code>-enable-kvm -cpu host</code>、存在時は <code>-bios qboot.rom</code> で BIOS 初期化を極小化。<code>virtio-net-pci</code> の iPXE ROM も <code>romfile=</code> で無効化。</li>"
                "<li><strong>9 アーキテクチャ対応</strong>: <code>x86_64</code>, <code>i386</code>, <code>arm</code>, <code>arm64</code> (<code>-M virt,gic-version=3</code>), <code>powerpc</code>, <code>riscv</code>, <code>loongarch</code>, <code>s390</code>（＋<code>um</code>）。</li>"
                "</ul>"
            ), "indigo")
            + '</div>'
            '<div>'
            + card("3 つのホスト−ゲスト FS 共有方式 (MINC_QEMU_FS)", (
                "<ul>"
                "<li><strong><code>virtiofs</code>（既定）</strong>: <code>virtiofsd --sandbox=none --migration-mode=find-paths</code> ＋ <code>memory-backend-memfd,share=on</code> でホスト OverlayFS を高速共有。</li>"
                "<li><strong><code>blk</code>（完全C/R &amp; ライブ移行向け）</strong>: 各イメージ層を非特権 SquashFS（<code>/dev/vdb..</code>）、書込層をスパース <code>ext4</code>-in-<code>qcow2</code>（<code>/dev/vda</code>）として接続し、ゲスト内で OverlayFS 合成。</li>"
                "<li><strong><code>9p</code>（フォールバック）</strong>: <code>virtiofsd</code> 不在時に VirtIO-9p へ自動切替。</li>"
                "</ul>"
            ), "teal")
            + '<div style="margin-top:8px;">'
            + callout("note", "制御ポート標準装備", "QMP ソケット (<code>qmp.sock</code>) と <code>virtio-serial</code> ゲストエージェント (<code>minc.agent</code>) を常に接続し、C/R や時刻同期の基盤とします。")
            + '</div>'
            '</div></div>'
        ),
    },
    # Slide 73: Backend 2 - User-Mode Linux (--um)
    {
        "chapter": CH,
        "title": "Micro-VM バックエンド②：User-Mode Linux (--um) の設計",
        "tag": "KVM不要の独自カーネル",
        "body_html": (
            '<div class="lead"><strong>User-Mode Linux (UML)</strong> は、Linux カーネル自身を<strong>ホスト上の通常の ELF 実行ファイル（<code>vmlinuz.um</code>）</strong>としてコンパイルし、ハイパーバイザも <code>/dev/kvm</code> も無しで丸ごと 1 つの Linux カーネルを走らせる技術です。</div>'
            '<div class="cols-2">'
            '<div>'
            + card("UML が MINCS にもたらす独自の価値", (
                "<ul>"
                "<li><strong>KVM も QEMU も不要</strong>: ネスト仮想化が使えないクラウド VM や CI コンテナ内でも、<strong>ホスト CPU ネイティブ速度</strong>で独立カーネルが動く！</li>"
                "<li><strong>超軽量バイナリ</strong>: <code>vmlinuz.um</code> は stripped で約 <strong>6.4 MiB</strong>。<code>hostfs</code> でホスト側 OverlayFS をそのまま直結可能。</li>"
                "<li><strong>コンソール分離と端末リサイズ</strong>: <code>tty0</code>（カーネルログ <code>con0</code>）と <code>tty1</code>（アプリ入出力 <code>con1</code>）を分離し、対話 TTY 時は <code>nosetsid</code> でホスト <code>SIGWINCH</code> をゲストへ正確に転送。</li>"
                "</ul>"
            ), "teal")
            + '</div>'
            '<div>'
            + card("実行モードとセキュリティ設計", (
                "<ul>"
                "<li><strong>既定 1 vCPU (<code>ptrace</code>)</strong>: <code>PTRACE_SYSEMU</code> による強固な <code>physmem</code> 隔離（信頼できないワークロード向け）。</li>"
                "<li><strong>マルチ CPU (<code>--cpus N</code>, <code>N &gt;= 2</code>)</strong>: <code>CONFIG_SMP=y</code> カーネル上で自動的に <code>seccomp=auto</code> を有効化して並列実行（信頼済みワークロード向け高速モード）。</li>"
                "<li><strong><code>fuse-overlayfs</code> <code>ino=1</code> 対策</strong>: <code>minc-coat</code> が <code>upperdir</code> に <code>dev/proc/sys/tmp</code> を事前作成し、UML <code>hostfs_iget()</code> の inode 衝突を回避。</li>"
                "</ul>"
            ), "indigo")
            + '</div></div>'
        ),
    },
    # Slide 74: VM Networking Design
    {
        "chapter": CH,
        "title": "Micro-VM ネットワーク設計：特権 TAP vs ルートレス SLIRP / pasta+vec0",
        "tag": "VMネットワーク",
        "body_html": (
            table_html(
                ["モード", "バックエンド", "接続アーキテクチャ", "ポイント・利点"],
                [
                    ["<strong>特権 (root)</strong>", "<code>--qemu</code>", "TAP デバイス + <code>libexec/ermine-ifup</code> → <code>mincbr0</code> + <code>virtio-net-pci</code>", "<code>minc-dens</code> が IP リースしカーネル引数 <code>ip=...</code> で静的構成（DHCP待ちゼロ）"],
                    ["<strong>特権 (root)</strong>", "<code>--um</code>", "Vector I/O <code>vec0:transport=tap,ifup=ermine-ifup,gro=1</code> → <code>mincbr0</code>", "現行 Linux の高速 Vector I/O ドライバ採用。特権時は QEMU と同一ブリッジ網に参加"],
                    ["<strong>ルートレス</strong>", "<code>--qemu</code>", "ホスト NetNS 上で QEMU 内蔵 <strong>SLIRP</strong> (<code>-netdev user,hostfwd=...</code>)", "外側 <code>pasta</code> をスキップして<strong>二重 NAT を回避</strong>。ゲスト固定 IP <code>10.0.2.15</code>＋ホスト側 <code>-p</code> 即時公開"],
                    ["<strong>ルートレス</strong>", "<code>--um</code>", "非特権 NetNS 内で <code>pasta</code> (<code>umlnet0</code>) ↔ <code>umlbr0</code> ↔ <code>veth</code> ↔ <code>vec0:transport=raw</code>", "<strong><code>/dev/net/tun</code> 不要</strong>・DHCP不要。固定 MAC <code>02:55:4d:4c:00:01</code>＋<code>--no-splice</code> で <code>-p</code> 公開完全対応"],
                ],
                compact=True,
            )
            + callout("tip", "静的 ip= 引数による爆速ネットワーク起動", "全モードで Ermine カーネルのコマンドラインに <code>ip=&lt;IP&gt;::&lt;GW&gt;:255.255.255.0::&lt;IF&gt;:off:&lt;DNS&gt;:</code> を直接渡すため、ゲスト内で <code>udhcpc</code> を待つ数百ms〜数秒の遅延が一切ありません。")
        ),
    },
    # Slide 75: Hands-on Ermine QEMU & UML
    {
        "chapter": CH,
        "title": "実演：minc --qemu と minc --um の起動と違いを体感する",
        "tag": "実演・ハンズオン",
        "body_html": (
            code_block(
                """# 1. 通常コンテナ: ホストと同一カーネルを共有
$ uname -r
7.0.0-host-generic
$ minc uname -r
7.0.0-host-generic

# 2. QEMU/KVM Micro-VM コンテナ（ルートレス・専用 Ermine カーネルで起動！）
$ minc --qemu -r alpine --mem-limit 256M --cpus 2 -p 18080:8080 \\
    sh -c 'uname -a; nproc; ip -4 addr show eth0'
Linux minc... 7.x.y-ermine ... x86_64 Linux
2
    inet 10.0.2.15/24 ... eth0

# 3. User-Mode Linux Micro-VM コンテナ（/dev/kvm 不要・6.4MB 単一 ELF カーネル！）
$ minc --um -r alpine --mem-limit 128M -n pasta -p 18080:8080 \\
    sh -c 'uname -a; ip -4 addr show vec0'
Linux minc... 7.x.y-um ... x86_64 Linux
    inet 10.0.2.100/24 ... vec0""",
                title="通常コンテナ vs --qemu vs --um の実行比較（すべて非特権！）",
                size="sm",
            )
            + callout("note", "ユーザー体験の一貫性", "<code>-r</code>, <code>-B</code>, <code>-p</code>, <code>-b</code>, <code>--mem-limit</code>, <code>--cpus</code>, <code>--name</code> といったフラグが通常コンテナと完全に共通のため、学習コストゼロで隔離レベルを切り替えられます。")
        ),
    },
]

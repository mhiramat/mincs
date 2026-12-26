"""Chapter 8: Cross-Architecture Execution (6 slides)."""

from diagrams import callout, card, code_block, table_html

CH = "08. クロスアーキテクチャ実行"

SLIDES = [
    # Slide 61: Section 08
    {
        "kind": "section",
        "ch_num": 8,
        "chapter": CH,
        "title": "クロスアーキテクチャ実行",
        "en_title": "binfmt_misc, qemu-user, Multi-Arch OCI & Cross-Arch Micro-VMs",
        "goals": [
            "Linux カーネルの binfmt_misc と qemu-user による透過的な異アーキバイナリ実行の仕組みを理解する",
            "marten pull --arch と minc --arch/--cross がコンテナ内で異アーキを動かす仕組みを説明できる",
            "ユーザ空間エミュレーション（--arch）とフルカーネル異アーキ VM（--qemu --arch）の使い分けを判断できる",
        ],
    },
    # Slide 62: binfmt_misc + qemu-user
    {
        "chapter": CH,
        "title": "binfmt_misc + qemu-user による透過的ユーザ空間エミュレーション",
        "tag": "カーネル機構",
        "body_html": (
            '<div class="lead">Linux カーネルの <strong><code>binfmt_misc</code></strong> に ELF ヘッダのアーキテクチャ識別子（Magic Bytes）と <code>qemu-&lt;arch&gt;-static</code> を登録しておくと、<code>execve(2)</code> が異アーキバイナリを自動的に QEMU ユーザモード経由で実行してくれます。</div>'
            '<div class="cols-2">'
            '<div>'
            + card("ホストとコンテナの間の落とし穴", (
                "<p>コンテナ内で <code>pivot_root</code> すると、コンテナのルートFS内にはホストの <code>/usr/bin/qemu-aarch64-static</code> が存在しないため、そのままでは <code>ENOENT</code> で実行に失敗します。</p>"
                "<p><strong>2 つの解決策：</strong></p>"
                "<ol>"
                "<li><strong>F フラグ（fix-binary）</strong>: <code>qemu-user-binfmt</code> 等で登録時にバイナリをカーネルが事前オープンして保持する方式。</li>"
                "<li><strong>MINCS の自動 bind マウント (<code>minc-core</code>)</strong>: <code>/proc/sys/fs/binfmt_misc/</code> からインタプリタパスを読み取り、コンテナの <code>$RD</code> 内の同一パスへ自動 bind マウント（F フラグ非対応環境でも確実に動く！）。</li>"
                "</ol>"
            ), "indigo")
            + '</div>'
            '<div>'
            + code_block(
                """# /proc/sys/fs/binfmt_misc/qemu-aarch64 の中身を覗く
$ cat /proc/sys/fs/binfmt_misc/qemu-aarch64
enabled
interpreter /usr/libexec/qemu-binfmt/aarch64-binfmt-P
flags: POCF
offset 0
magic 7f454c460201010000000000000000000200b700
mask  ffffffffffffff00fffffffffffffffffeffffff

# 対応アーキテクチャ（MINCS で公式サポート）
# x86_64 / i386 / arm64(aarch64) / arm(armhf,armel)
# riscv64 / ppc64le / s390x / loongarch64""",
                title="binfmt_misc 登録情報と対応アーキテクチャ",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 63: marten pull --arch & minc --arch
    {
        "chapter": CH,
        "title": "marten pull --arch と minc --arch / --cross の内部動作",
        "tag": "MINCS統合",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("1. 取得フェーズ: marten pull --arch ARCH", (
                "<ul>"
                "<li><code>MINC_PULL_ARCH=arm64</code> を <code>minc-smuggler</code> へ渡す。</li>"
                "<li>OCI Image Index から <code>platform.architecture == \"arm64\"</code>（ARM 32bit なら <code>variant == \"v7\"/\"v5\"</code>）のサブマニフェストを自動選択。</li>"
                "<li>ダウンロードしたレイヤー群を <code>--name alpine-arm64</code> 等で <code>minc-farm</code> に登録。</li>"
                "</ul>"
            ), "indigo")
            + '<div style="margin-top:8px;">'
            + card("2. 実行フェーズ: minc --arch ARCH", (
                "<ul>"
                "<li><code>minc</code> が <code>/proc/sys/fs/binfmt_misc/qemu-*</code> を走査して該当インタプリタを特定。</li>"
                "<li><code>minc-core</code> がそのバイナリをコンテナ内の同一パスへ自動 bind マウント（<code>F</code> フラグ付き登録環境ならバイナリ不要で高速起動）。</li>"
                "<li>ルートレス・<code>-n pasta</code>・<code>-p</code>・<code>-b</code> すべてネイティブと同一操作で利用可能！</li>"
                "</ul>"
            ), "teal")
            + '</div>'
            '</div>'
            '<div>'
            + code_block(
                """# 1. x86_64 ホスト上で arm64 / riscv64 イメージを取得
$ marten pull --arch arm64 --name alpine-arm64 alpine
$ marten pull --arch riscv64 --name alpine-rv64 alpine

# 2. ルートレスでそのまま実行（sudo 不要！）
$ minc --arch arm64 -r alpine-arm64 uname -m
aarch64

$ minc --arch riscv64 -r alpine-rv64 uname -m
riscv64

# 3. クロスアーキの Web サーバをポート公開＆Unixソケット共有でテスト
$ minc --arch arm64 -r alpine-arm64 -n pasta -p 18080:8080 \\
    -b ./run:/run/app sh -c '...' """,
                title="異アーキテクチャコンテナの取得と実行",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 64: Building Cross-arch Rootfs & polecat --arch
    {
        "chapter": CH,
        "title": "異アーキ rootfs 構築とクロスアーキ polecat バンドル",
        "tag": "ビルド＆配布",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("1. Debian クロスアーキ rootfs ビルダー", (
                "<p>Docker Hub に頼らず、<code>samples/scripts/build-debian-rootfs.sh --arch</code> を使って <code>debootstrap --foreign</code> ＋ <code>minc --arch</code>（2nd stage）でクリーンな異アーキ Debian rootfs を構築し <code>marten import</code> できます。</p>"
                "<p><code>arm64</code> / <code>armhf</code> / <code>riscv64</code> / <code>ppc64le</code> / <code>s390x</code> / <code>loongarch64</code> 向けの開発・クロスコンパイル環境を数分で用意可能。</p>"
            ), "indigo")
            + '<div style="margin-top:8px;">'
            + card("2. polecat --arch による異アーキ単体配布", (
                "<p><code>polecat --arch arm64 -r alpine-arm64 ...</code> で x86_64 開発マシン上から <strong>ARM64 実機（Raspberry Pi や組み込みボード）でそのまま動く自己実行バンドル</strong>をビルドできます。</p>"
            ), "teal")
            + '</div>'
            '</div>'
            '<div>'
            + code_block(
                """# Debian arm64 rootfs を構築して marten へ取り込む
$ sudo ./samples/scripts/build-debian-rootfs.sh \\
    --arch arm64 --suite bookworm ./debian-arm64
$ marten import ./debian-arm64

# x86_64 上で arm64 向け polecat 単体バンドルを生成
$ polecat --arch arm64 -r alpine-arm64 -o tool-arm64.sh \\
    /usr/bin/mytool --help

# -> x86_64 上では binfmt_misc 経由で動作確認でき、
#    実機の arm64 Linux へコピーすればネイティブ速度で動作！""",
                title="クロスアーキ開発・配布ワークフロー",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 65: User-mode emulation vs Full-kernel Cross-Arch VM
    {
        "chapter": CH,
        "title": "使い分け：qemu-user (--arch) vs フルカーネル異アーキ VM (--qemu --arch)",
        "tag": "設計トレードオフ",
        "body_html": (
            table_html(
                ["比較項目", "ユーザ空間エミュレーション (<code>minc --arch</code>)", "フルカーネル異アーキ VM (<code>minc --qemu --arch</code>)"],
                [
                    ["<strong>実行されるカーネル</strong>", "ホストの Linux カーネル（syscall を変換）", "<strong>ターゲットアーキ専用の Ermine Linux カーネル</strong>"],
                    ["<strong>起動速度・軽さ</strong>", "<span class='badge-ok'>超高速（数10ms）・極軽量</span>", "数秒（QEMU TCG ソフトウェアエミュレーション）"],
                    ["<strong>カーネル依存機能検証</strong>", "不可（ホストの <code>/proc</code>, ioctl, エンディアンに依存）", "<span class='badge-ok'>完全検証可</span>（big-endian <code>s390x</code> やアーキ固有 ABI も忠実）"],
                    ["<strong>システムコール互換性</strong>", "一部最新 syscall / <code>io_uring</code> / ptrace に制限あり", "<span class='badge-ok'>実機と同等の 100% 互換</span>"],
                    ["<strong>ルートレス C/R 対応</strong>", "<span class='badge-no'>不可</span>", "<span class='badge-ok'>可</span>（<code>marten checkpoint</code> / <code>restore</code> がそのまま動作！）"],
                    ["<strong>適した用途</strong>", "日常のビルド・パッケージ作成・CI 高速単体テスト", "カーネル/ABI検証・異アーキ C/R・強隔離実行"],
                ],
                compact=True,
            )
            + callout("note", "シームレスな設計統一", "どちらの方式でもイメージ取得は同じ <code>marten pull --arch</code> を使い、起動コマンドに <code>--qemu</code> を足すか足さないかだけで切り替えられます。")
        ),
    },
    # Slide 66: Cross-arch Hands-on
    {
        "chapter": CH,
        "title": "実演：1 台の x86_64 マシンで異アーキコンテナ＆異アーキ VM を動かす",
        "tag": "実演・ハンズオン",
        "body_html": (
            code_block(
                """# === パターン A: 軽量なユーザ空間クロス実行 (binfmt_misc) ===
$ marten pull --arch arm64 --name alpine-arm64 alpine
$ minc --arch arm64 -r alpine-arm64 sh -c 'uname -a; file /bin/busybox'
Linux devst16 7.0.0 ... aarch64 Linux
/bin/busybox: ELF 64-bit LSB pie executable, ARM aarch64 ...

# === パターン B: フルカーネル異アーキ Micro-VM (Ermine + QEMU) ===
# 1. arm64 向け Ermine カーネル＆initramfs をクロスコンパイル
$ ./ermine-breeder --arch arm64

# 2. x86_64 上で arm64 Linux カーネルごと起動＆ルートレス C/R！
$ MINC_QEMU_FS=blk minc --qemu --arch arm64 -r alpine-arm64 \\
    -B --name arm-vm --mem-limit 256M \\
    sh -c 'i=0; while true; do i=$((i+1)); echo "$(uname -m) TICK=$i"; sleep 1; done'
$ marten checkpoint arm-vm && marten restore arm-vm""",
                title="ユーザ空間クロス実行と異アーキ Micro-VM の実践比較",
                size="sm",
            )
            + callout("tip", "ermine-breeder のクロスコンパイラ自動検出", "<code>ermine-breeder --arch</code> は <code>aarch64-linux-gnu-</code>, <code>arm-linux-gnueabihf-</code>, <code>riscv64-linux-gnu-</code>, <code>loongarch64-linux-gnu-</code> 等を自動検出し、ダウンロード前にツールチェーン存在確認まで行います。")
        ),
    },
]

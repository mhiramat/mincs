"""Chapter 11: Rootless C/R & Live Migration with QEMU and UML (12 slides)."""

from diagrams import (
    callout,
    card,
    code_block,
    diagram_box,
    svg_qemu_fs_modes,
    svg_qemu_live_migration,
    svg_uml_hibernate,
    table_html,
)

CH = "11. QEMUとUMLによるルートレスC/R"

SLIDES = [
    # Slide 84: Section 11
    {
        "kind": "section",
        "ch_num": 11,
        "chapter": CH,
        "title": "QEMU と User-Mode Linux (UM) によるルートレス C/R とライブ移行",
        "en_title": "Rootless & CRIU-less Checkpoint/Restore, CoW Clones & Live Pre-Copy Migration",
        "goals": [
            "「VM全体をルートレスで凍結する」ことで sudo 不要・CRIU 不要の C/R を実現する設計思想を理解する",
            "QEMU バックエンドの minc-qmp / blk モード CoW スナップショット / NBD+KVM ルートレスライブ移行（停止~10ms）の内部動作を追える",
            "User-Mode Linux (--um) の自己ハイバネーション・hostfs .minc-orphan・実測性能と 3 大 C/R 方式の選定基準を説明できる",
        ],
    },
    # Slide 85: Paradigm Shift
    {
        "chapter": CH,
        "title": "パラダイム転換：VM ごとルートレスで凍結すれば CRIU も sudo も不要",
        "tag": "核心アイデア",
        "body_html": (
            '<div class="lead">MINCS は同一の <code>marten checkpoint</code> / <code>restore</code> / <code>migrate</code> CLI の裏側に、<strong>CRIU（root）</strong> に加えて <strong>ルートレス QEMU（<code>--qemu</code>）</strong> と <strong>ルートレス UML（<code>--um</code>）</strong> という 2 つの革命的バックエンドを統合しています。</div>'
            '<div class="cols-2">'
            + card("アプローチ A: ルートレス QEMU (--qemu)", (
                "<ul>"
                "<li><strong>無改造アップストリーム Linux カーネル</strong>のまま動作！</li>"
                "<li>純 POSIX QMP クライアント（<code>minc-qmp</code>）で QEMU を制御。</li>"
                "<li><code>MINC_QEMU_FS=blk</code> で <strong>unlinked オープン FD 完全保持</strong>・<strong>瞬時 CoW スナップショット＆並列分岐クローン</strong>・<strong>ルートレス Live Pre-Copy Migration（停止約 10 ms）</strong>を実現。</li>"
                "<li><strong>異アーキテクチャ C/R</strong>（x86_64 ホストで arm64 コンテナを C/R）にも対応。</li>"
                "</ul>"
            ), "indigo")
            + card("アプローチ B: ルートレス UML (--um)", (
                "<ul>"
                "<li><strong>QEMU も <code>/dev/kvm</code> も不要</strong>（ネスト VM や CI でネイティブ CPU 速度）！</li>"
                "<li>単一約 <strong>6.4 MiB</strong> の <code>vmlinuz.um</code> カーネル自身が <code>kernel/power/snapshot.c</code> で自己ハイバネーション。</li>"
                "<li>空きページを自動除外して LZ4 圧縮するため、停止 C/R は <strong>約 123 ms・3.2 MiB</strong> という圧倒的な軽さ！</li>"
                "<li>拡張 <code>hostfs</code> により <strong>unlinked オープン FD</strong> と <code>-b</code> 差し替え・<code>marten commit</code> を完全両立。</li>"
                "</ul>"
            ), "teal")
            + '</div>'
            + callout("note", "なぜどちらも sudo 不要なのか？", "QEMU も UML もホスト側からは単なる一般ユーザー権限のプロセスであり、ゲスト内 OS の全プロセス・PID・メモリ・ソケット・ファイルシステム状態が非特権ファイル（<code>vmstate</code> / <code>qcow2</code> / <code>storage/</code>）に綺麗に閉じるからです。")
        ),
    },
    # Slide 86: QEMU Backend 1 - vm.sockdir, vm.meta & minc-qmp
    {
        "chapter": CH,
        "title": "QEMU C/R 基盤①：vm.sockdir・vm.meta と純 POSIX minc-qmp",
        "tag": "QEMU内部設計",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("1. SUN_LEN (108 バイト) 回避とハードウェア契約の固定", (
                "<ul>"
                "<li><code>~/.local/share/mincs/containers/&lt;64文字UUID&gt;/</code> 配下に直接ソケットを置くと Linux の <code>SUN_LEN</code> 上限を超えるため、<code>${XDG_RUNTIME_DIR:-/tmp}/mincs-vm-XXXXXX</code>（<code>0700</code>）を作り <code>vm.sockdir</code> に記録。</li>"
                "<li><strong><code>vm.meta</code> による決定論的リストア</strong>: 起動時に QMP <code>qom-get /machine type</code> から実バージョン（例: <code>pc-q35-10.2</code>）を解決保存。将来の QEMU 更新で <code>q35</code> エイリアスが変わっても vmstate 互換性を維持！</li>"
                "<li><code>-B</code> 時は <code>-chardev file,...,append=on</code> で復元後も <code>log</code> を切り詰めず追記。</li>"
                "</ul>"
            ), "indigo")
            + '</div>'
            '<div>'
            + card("2. libvirt 不要！純 POSIX QMP クライアント (minc-qmp)", (
                "<ul>"
                "<li><strong><code>socat</code> 2-FIFO 非ブロッキングループ</strong>（<code>python3</code> フォールバック付き）で QMP ソケットと対話。</li>"
                "<li><code>qmp_capabilities</code> 後に非同期 <code>{\"event\":...}</code> を読み飛ばし、<code>return</code> / <code>error</code> 到着と同時に<strong>固定 <code>sleep</code> なしで即時返却</strong>。</li>"
                "<li><code>status</code>, <code>machine</code>, <code>stop</code>, <code>cont</code>, <code>migrate-save</code>, <code>migrate-incoming</code>, <code>migrate-live</code>（<code>mapped-ram=false</code> 明示リセット）, <code>snapshot-blk</code>, <code>block-job-wait</code>, <code>agent</code> を完備。</li>"
                "</ul>"
            ), "teal")
            + '<div style="margin-top:8px;">'
            + code_block(
                """$vm_sockdir/ (0700)
├── qmp.sock    # QMP JSON 制御チャネル (minc-qmp)
├── vfs.sock    # virtiofsd vhost-user ソケット (virtiofs 時)
├── agent.sock  # virtio-serial ゲストエージェント (ermine-agent)
├── mig.sock    # ライブ RAM 受信ソケット (--live 移行先)
└── nbd.sock    # ライブ NBD ブロック受信ソケット (--live 移行先)""",
                title="短縮ランタイムソケットディレクトリ構成",
                size="xs",
            )
            + '</div></div></div>'
        ),
    },
    # Slide 87: QEMU Backend 2 - virtiofs vs blk storage
    {
        "chapter": CH,
        "title": "QEMU C/R 基盤②：2 つのストレージ方式 (virtiofs vs blk)",
        "tag": "ストレージ設計",
        "body_html": (
            diagram_box(svg_qemu_fs_modes(), "図 11-1: QEMU における virtiofs モード（既定）と blk モード（完全 POSIX C/R・CoW・ライブ移行）の構造比較")
            + '<div class="cols-2" style="margin-top:4px;">'
            + callout("note", "blk モードの完全非特権ビルド", "ロア層は初回のみ非特権 <code>mksquashfs</code> で <code>&lt;image&gt;/layer.sfs</code> へキャッシュ。アッパー層も非特権 <code>mke2fs -t ext4 -d</code> ＋ <code>qemu-img convert -O qcow2</code> で作成するため、<strong>マウント権限も <code>sudo</code> も一切不要</strong>です！")
            + callout("tip", "使い分けの指針", "ホストファイル共有（<code>-b</code>）や <code>marten commit</code> 重視なら <code>virtiofs</code>、unlinked FD・CoW クローン・ルートレスライブ移行が必要なら <code>MINC_QEMU_FS=blk</code> を選びます。")
            + '</div>'
        ),
    },
    # Slide 88: QEMU Backend 3 - ermine-agent, mapped-ram & CoW Clones
    {
        "chapter": CH,
        "title": "QEMU C/R 基盤③：ermine-agent 同期・mapped-ram・瞬時 CoW 分岐クローン",
        "tag": "スナップショット技術",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("1. ゲストエージェント (ermine-agent) による整合＆時刻補正", (
                "<ul>"
                "<li><code>mincinit</code> が <code>/dev/virtio-ports/minc.agent</code> 上で待機起動（<code>virtio_console</code> 単一オープン制約を守るため <code>exec 3&lt;&gt;\"$_port\"</code> で FD 3 を1回だけ開く）。</li>"
                "<li><strong>チェックポイント前</strong>: <code>minc-qmp agent sync</code> でダーティキャッシュを完全フラッシュしてから QMP <code>stop</code>。</li>"
                "<li><strong>リストア・移行直後</strong>: <code>-rtc base=utc,clock=host</code> ＋ <code>minc-qmp agent hwclock</code>（<code>hwclock -s -u</code>）で、何日後に復元してもゲスト時刻を瞬時に現在へ同期！</li>"
                "</ul>"
            ), "indigo")
            + '<div style="margin-top:8px;">'
            + card("2. RAM 保存形式の選択 (MINC_QEMU_CKPT_FORMAT)", (
                "<ul>"
                "<li><strong><code>mapped-ram</code>（既定）</strong>: スパース <code>vmstate.bin</code> へ直接出力。最高速かつ <code>tar -S</code> で高効率転送。</li>"
                "<li><strong><code>zstd</code></strong>: <code>exec:zstd -q -1 -T0</code> で圧縮ストリーム <code>vmstate.zst</code> 出力（省容量）。</li>"
                "</ul>"
            ), "amber")
            + '</div>'
            '</div>'
            '<div>'
            + card("3. blk モードの瞬時 CoW スナップショット＆並列分岐クローン", (
                "<ol>"
                "<li><strong>ライブ CoW スナップショット (<code>--leave-running</code>)</strong>:<br>RAM 保存直後の静止中に QMP <code>blockdev-snapshot-sync</code> で新差分 qcow2 へ瞬時ピボット → 即 <code>cont</code> で再開 → 裏で凍結バッキングを <code>qemu-img convert</code> で <code>checkpoints/&lt;NAME&gt;/qemu/disk.qcow2</code> へ平坦化。</li>"
                "<li><strong>非破壊リストア＆タイムトラベル</strong>:<br>リストア時は <code>qemu-img create -b &lt;ckpt&gt;/disk.qcow2</code> で新規 CoW オーバーレイを生成するため、<strong>チェックポイント本体は完全に不変</strong>。</li>"
                "<li><strong>並列分岐クローン</strong>:<br><code>--export --standalone</code> したアーカイブから別名コンテナを復元すれば、元コンテナが V2 へ進み続ける裏で <strong>V1 時点の分岐クローンを同時並行実行</strong>できる！</li>"
                "</ol>"
            ), "teal")
            + '</div></div>'
        ),
    },
    # Slide 89: QEMU Backend 4 - Rootless Live Pre-Copy Migration
    {
        "chapter": CH,
        "title": "QEMU C/R 基盤④：ルートレス Live Pre-Copy Migration（停止約 10 ms）",
        "tag": "ライブ移行",
        "body_html": (
            diagram_box(svg_qemu_live_migration(), "図 11-2: 単一 SSH トンネル (ssh -L) 上の NBD drive-mirror + KVM Pre-Copy ライブマイグレーション")
            + '<div class="cols-2" style="margin-top:4px;">'
            + callout("tip", "実測パフォーマンス（LAN/ループバック・256MB VM）", "<code>Migrated liveweb -&gt; user@host-b:... (mode=live, backend=qemu, total=818ms, downtime=11ms)</code> — <strong>sudo ゼロ・CRIU ゼロでダウンタイム約 10 ms！</strong>")
            + callout("sec", "障害時無停止＆ポート再バインド", "切替前に失敗したら <code>block-job-cancel</code>＋<code>abort</code> で元コンテナを一度も止めず維持。SLIRP <code>hostfwd</code> はホスト側管理のため移行時に <code>-p 18081:8080</code> へ自在に再バインド可能。")
            + '</div>'
        ),
    },
    # Slide 90: QEMU C/R Hands-on Commands
    {
        "chapter": CH,
        "title": "実演（QEMU）：unlinked FD・分岐クローン・ルートレスライブ移行",
        "tag": "実演・ハンズオン",
        "body_html": (
            code_block(
                """# 1. blk モードで unlinked オープン FD + ステートフル TCP サーバをルートレス起動
$ MINC_QEMU_FS=blk MINC_QEMU_CPU=x86_64-v2 \\
    minc --qemu -r alpine -B --name liveweb --mem-limit 256M --cpus 1 \\
    -p 18080:8080 sh -c '
      echo "UNLINKED_LIVE" > /var/secret.tmp; exec 4</var/secret.tmp; rm -f /var/secret.tmp
      while true; do
        printf "HTTP/1.0 200 OK\\r\\n\\r\\nOK:%s\\n" "$(cat /proc/self/fd/4)" | nc -l -p 8080 >/dev/null 2>&1
      done'

# 2. 稼働中のまま瞬時ライブ CoW スナップショット＋スタンドアロン出力 -> 並列分岐クローン起動！
$ marten checkpoint --leave-running --export /tmp/v1.tar.gz --standalone liveweb v1
$ marten restore --import /tmp/v1.tar.gz --name liveclone -p 18089:8080

# 3. 単一 SSH で別ホストへルートレス Live Pre-Copy Migration！（--remote-sudo 不要！）
$ marten migrate --check --remote-marten ~/.local/bin/marten liveweb user@host-b
$ marten migrate --live -p 18081:8080 --remote-marten ~/.local/bin/marten liveweb user@host-b
Migrated liveweb -> user@host-b:9c4a... (mode=live, backend=qemu, total=818ms, downtime=11ms)

# 4. 移行先の新ポート 18081 で unlinked FD 保持のまま即座に応答！
$ ssh user@host-b 'nc -w 2 127.0.0.1 18081'
HTTP/1.0 200 OK
OK:UNLINKED_LIVE""",
                title="ルートレス QEMU blk による分岐クローンとライブ移行の実践",
                size="xs",
            )
        ),
    },
    # Slide 91: UML Backend 1 - Why UML Self-Hibernation?
    {
        "chapter": CH,
        "title": "UML C/R 基盤①：なぜ User-Mode Linux の自己ハイバネーションなのか",
        "tag": "UML 設計思想",
        "body_html": (
            '<div class="lead"><code>/dev/kvm</code> が使えないクラウド VM・ネスト VM・CI 環境では QEMU は遅い TCG に落ちます。<strong>拡張 UML（<code>topic/um-unified</code>）</strong>は <strong>KVM なし・QEMU なし・6.4 MiB 単一 ELF</strong> でネイティブ CPU 速度とルートレス C/R を両立します。</div>'
            '<div class="cols-2">'
            + card("なぜ外部からのダンプ（CRIU なし）は破綻するのか？", (
                "<p>稼働中の <code>vmlinuz.um</code> はホスト上の多数オブジェクト（unlinked <code>physmem_fd</code>、数百の <code>vmalloc</code> <code>MAP_SHARED</code>、<code>epoll</code>、<code>[uml-userspace]</code> 子プロセス群、<code>hostfs</code>/<code>vec0</code> の FD、<code>libc.so.6</code>）にまたがっており、外部から再構築すると CRIU の再実装になってしまいます。</p>"
            ), "rose")
            + card("arch/um 内部の自己ハイバネーションが綺麗に成立する 5 条件", (
                "<ol>"
                "<li><strong>決定的仮想アドレス</strong>: 起動時に <code>ADDR_NO_RANDOMIZE</code> で自己再 exec し、<code>uml_reserved</code> も固定。</li>"
                "<li><strong>生 <code>kernel_setjmp</code></strong>: glibc の <code>PTR_MANGLE</code> を排しコンテキストを直接復帰。</li>"
                "<li><strong>使い捨て <code>[uml-userspace]</code> スタブ</strong>: 復元時に <code>start_userspace()</code> + <code>flush_tlb_mm()</code> で再生成可能。</li>"
                "<li><strong>再構築可能な <code>vmalloc</code></strong>: <code>init_mm</code> 走査 + <code>um_tlb_sync</code> でホスト <code>mmap</code> を自動復帰。</li>"
                "<li><strong>動的リンク <code>libc.so</code> の自然分離</strong>: 復元側プロセスの glibc ヒープを保存対象外として無傷に保護！</li>"
                "</ol>"
            ), "teal")
            + '</div>'
        ),
    },
    # Slide 92: UML Backend 2 - arch/um Memory Map & Restore Flow
    {
        "chapter": CH,
        "title": "UML C/R 基盤②：pfn_is_nosave() 境界設計とハイバネーション復元",
        "tag": "カーネル実装詳細",
        "body_html": (
            diagram_box(svg_uml_hibernate(), "図 11-3: vmlinuz.um の仮想アドレス保存境界 (pfn_is_nosave) と hibernate.c による自己復元シーケンス")
            + '<div class="cols-2" style="margin-top:4px;">'
            + card("VMAP スタック対応の swsusp_arch_resume()", (
                "<p><code>arch/um</code> は <code>HAVE_ARCH_VMAP_STACK</code> が有効なため、復元時はまず線形の <code>get_safe_page()</code>（<code>physmem</code> 内）へ <code>%rsp</code> を切り替えて全 PBE ページ復元と <code>vmalloc</code> 再構築を終えてから、<code>kernel_longjmp()</code> で復元済み <code>vmap</code> スタックへ安全に戻ります。</p>"
            ), "indigo")
            + card("なぜスナップショットがわずか ~3.2 MiB なのか？", (
                "<p>カーネル自身が <code>kernel/power/snapshot.c</code> を駆動するため、<strong>バディアロケータの空きページを自動除外</strong>し、真に使用中のメモリページだけを LZ4 圧縮して <code>vmstate.img</code> へ書き出すからです。</p>"
            ), "teal")
            + '</div>'
        ),
    },
    # Slide 93: UML Backend 3 - hostfs .minc-orphan & SMP
    {
        "chapter": CH,
        "title": "UML C/R 基盤③：hostfs の再配置・.minc-orphan と SMP 対応",
        "tag": "FS & マルチCPU",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("1. fs/hostfs の完全 C/R 対応（パス再配置 + unlinked FD）", (
                "<ul>"
                "<li><strong>ルートパス再配置</strong>: リストア時の新 <code>hostfs=</code> を <code>__nosavedata</code> に保持し、<code>PM_POST_RESTORE</code> で全スーパーブロックの <code>host_root_path</code> を新コンテナパスへ書換＆開いている全 inode の FD を再オープン。</li>"
                "<li><strong>unlink 済みオープンファイル (<code>.minc-orphan</code>)</strong>:<br>開いたままのファイルを <code>unlink</code> すると、即座に消さず <code>&lt;mount_root&gt;/.minc-orphan/&lt;seq&gt;-&lt;ino&gt;</code> へ原子的リネーム（別マウント越しは同一 dir 内 <code>.hostfs_deleted_*</code>）。</li>"
                "<li><code>hostfs_readdir()</code> がこれらを隠蔽し、最後の FD が閉じた <code>hostfs_evict_inode()</code> で実体削除。OverlayFS の <code>storage/.minc-orphan/</code> に実体化するため <code>cp -a</code> / <code>rsync</code> で自動複製・移行され、<code>marten commit</code> では自動除外！</li>"
                "</ul>"
            ), "teal")
            + '</div>'
            '<div>'
            + card("2. マルチ CPU (SMP: --cpus N) ハイバネーション対応", (
                "<ul>"
                "<li>単一の <code>CONFIG_SMP=y</code>（<code>CONFIG_NR_CPUS=min(nproc,8)</code>）<code>vmlinuz.um</code> で 1 vCPU (<code>ptrace</code>) と SMP (<code>seccomp=auto</code>) を両立。</li>"
                "<li>チェックポイント時は <code>CONFIG_HOTPLUG_CPU</code> によりセカンダリ CPU をパーク待機 <code>__nosavedata</code> ホスト <code>pthread</code> へ退避（<code>PR_SET_PDEATHSIG</code> によるスタブ強制終了を回避）。</li>"
                "<li><code>topic/um-unified</code> ブランチにはハイバネーション対応の単調増加 <code>sched_clock()</code> も統合済み。</li>"
                "</ul>"
            ), "indigo")
            + '<div style="margin-top:8px;">'
            + callout("note", "純 POSIX minc-mconsole", "<code>socat UNIX-SENDTO</code> + <code>od</code> + 8進 <code>printf</code> のみ（162行）で UML <code>mconsole</code> v2 データグラム通信を実装し、<code>uml_mconsole</code> バイナリ依存も不要にしています。")
            + '</div>'
            '</div></div>'
        ),
    },
    # Slide 94: UML Hands-on & Measured Benchmarks
    {
        "chapter": CH,
        "title": "実演（UML）：タイムトラベル・ポート/バインド差し替え・実測性能",
        "tag": "実演＆ベンチマーク",
        "body_html": (
            '<div class="cols-2-wide">'
            '<div>'
            + code_block(
                """# 1. ルートレス UML でステートフル TCP サーバ + バインドマウント起動
$ minc --um -t ./srv-cont -B --name web --mem-limit 160M \\
    -p 18080:8080 -b ./bind-v1:/mnt/conf:ro python3 -u srv.py
$ nc 127.0.0.1 18080
REQ=1 CFG=CONFIG_V1

# 2. 稼働したまま 'snap1' 取得 -> 2回目アクセス -> 停止チェックポイント
$ marten checkpoint --leave-running ./srv-cont snap1
$ nc 127.0.0.1 18080          # -> REQ=2 CFG=CONFIG_V1
$ marten checkpoint ./srv-cont

# 3. 新ポート 18081 & 新バインド ./bind-v2 へ差し替えてリストア！
$ marten restore -p 18081:8080 -b ./bind-v2:/mnt/conf:ro ./srv-cont
$ nc 127.0.0.1 18081
REQ=3 CFG=CONFIG_V2

# 4. ルートレス SSH コールド移行（--remote-sudo 不要・CRIU 不要・KVM 不要！）
$ marten migrate --cold --remote-marten ~/.local/bin/marten counter user@hostB""",
                title="UML による差し替えリストア＆ルートレス SSH 移行",
                size="xs",
            )
            + '</div>'
            '<div>'
            + card("実測パフォーマンス（Linux 7.0 / uid=1000 / KVMなし）", (
                "<ul>"
                "<li><strong>停止 Checkpoint (UP 1CPU)</strong>:<br><strong>約 123 ms</strong> / <strong>3.2 MiB</strong> (LZ4)</li>"
                "<li><strong>Restore (UP 1CPU, hostfs再配置込)</strong>:<br><strong>約 642 ms</strong></li>"
                "<li><strong>Checkpoint / Restore (SMP 2CPU)</strong>:<br><strong>約 430 ms (2.9 MiB)</strong> / <strong>約 331 ms</strong></li>"
                "<li><strong>単体アーカイブ (<code>--standalone</code>)</strong>:<br><strong>約 4.0 MiB</strong> (<code>.tar.gz</code>)</li>"
                "<li><strong>ルートレス SSH Cold 移行</strong>:<br><code>stop_and_copy</code> <strong>約 1220 ms</strong></li>"
                "</ul>"
            ), "teal")
            + '</div></div>'
        ),
    },
    # Slide 95: Comprehensive 3-Backend Comparison Table
    {
        "chapter": CH,
        "title": "3 大 C/R バックエンド徹底比較：CRIU vs QEMU vs UML",
        "tag": "選定ガイド",
        "body_html": (
            table_html(
                ["機能・要件", "ネイティブ CRIU (<code>minc</code>)", "QEMU <code>virtiofs</code> (<code>--qemu</code>)", "QEMU <code>blk</code> (<code>MINC_QEMU_FS=blk</code>)", "UML (<code>minc --um</code>)"],
                [
                    ["<strong>ルートレス（sudo不要）</strong>", "<span class='badge-no'>不可</span>", "<span class='badge-ok'>可</span>", "<span class='badge-ok'>可</span>", "<span class='badge-ok'>可</span>"],
                    ["<strong>CRIU 不要</strong>", "<span class='badge-no'>不可</span>", "<span class='badge-ok'>可</span>", "<span class='badge-ok'>可</span>", "<span class='badge-ok'>可</span>"],
                    ["<strong>無改造カーネル</strong>", "<span class='badge-ok'>可</span>", "<span class='badge-ok'>可</span>", "<span class='badge-ok'>可</span>", "<span class='badge-mid'>要 topic/um-unified</span>"],
                    ["<strong>/dev/kvm 不要＆高速</strong>", "<span class='badge-ok'>ネイティブ</span>", "<span class='badge-mid'>TCG低下</span>", "<span class='badge-mid'>TCG低下</span>", "<span class='badge-ok'>可（直接実行）</span>"],
                    ["<strong>Live Pre-Copy 移行</strong>", "<span class='badge-ok'>可</span> (soft-dirty)", "コールドのみ", "<span class='badge-ok'>可（NBD+KVM, ~10ms）</span>", "コールドのみ（~1.2s）"],
                    ["<strong>unlinked オープン FD</strong>", "<span class='badge-ok'>可</span>", "<span class='badge-no'>不可 (-EIO)</span>", "<span class='badge-ok'>可（ext4 Overlay）</span>", "<span class='badge-ok'>可 (.minc-orphan)</span>"],
                    ["<strong>瞬時 CoW 分岐クローン</strong>", "storage コピー", "storage コピー", "<span class='badge-ok'>可 (qcow2 CoW)</span>", "storage コピー"],
                    ["<strong>異アーキテクチャ C/R</strong>", "<span class='badge-no'>不可</span>", "<span class='badge-ok'>可</span>", "<span class='badge-ok'>可</span>", "<span class='badge-no'>不可 (x86)</span>"],
                    ["<strong>ホスト -b バインド差し替え</strong>", "<span class='badge-ok'>可</span>", "<span class='badge-ok'>可</span>", "blk rootfs外", "<span class='badge-ok'>可</span>"],
                    ["<strong>スナップショット容量目安</strong>", "数 MiB", "約 20〜48 MiB", "約 20〜50 MiB", "<strong>約 3〜4 MiB (LZ4)</strong>"],
                ],
                compact=True,
            )
            + callout("tip", "最適なバックエンドの選び方", "<strong>本番ルートレスライブ移行・CoW クローン・異アーキ C/R</strong> → <code>QEMU blk</code> ／ <strong>KVM なしの極小スナップショット＆-b 差し替え</strong> → <code>UML</code> ／ <strong>VM オーバーヘッドゼロの特権ライブ移行</strong> → <code>CRIU</code>。")
        ),
    },
]

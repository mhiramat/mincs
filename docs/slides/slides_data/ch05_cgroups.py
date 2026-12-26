"""Chapter 5: Cgroups Resource Isolation & Control (7 slides)."""

from diagrams import callout, card, code_block, steps_list, table_html

CH = "05. Cgroupsによるリソース分離と制御"

SLIDES = [
    # Slide 38: Section 05
    {
        "kind": "section",
        "ch_num": 5,
        "chapter": CH,
        "title": "Cgroups によるリソース分離と制御",
        "en_title": "Cgroups v1/v2, Rootless Delegation, Resource Limits & cgroup.kill",
        "goals": [
            "Namespaces（視界の分離）と Cgroups（物理資源の制限）の役割の違いを理解する",
            "Cgroups v2 の単一階層・subtree_control・cgroup.procs の基本操作を説明できる",
            "libexec/minc-cage の2段階プロトコルとルートレス環境での委譲（systemd-run）を実践できる",
        ],
    },
    # Slide 39: Cgroups v1 vs v2 Basics
    {
        "chapter": CH,
        "title": "Cgroups v1 と統一階層 Cgroups v2 の基礎",
        "tag": "カーネル基礎",
        "body_html": (
            '<div class="lead">Namespaces だけでは、1つのコンテナが CPU 100% やメモリ全量・PID 空間を食い尽くす（Noisy Neighbor 問題）を防げません。これを制御するのが <strong>Control Groups (Cgroups)</strong> です。</div>'
            '<div class="cols-2">'
            + card("Cgroups v1（旧世代・コントローラ別ツリー）", (
                "<ul>"
                "<li><code>/sys/fs/cgroup/memory/</code>, <code>cpu/</code>, <code>pids/</code> のように<strong>コントローラごとに別々の木</strong>が存在。</li>"
                "<li>プロセスを複数ツリーへ個別登録する必要があり、writeback I/O とメモリの連携制御が困難だった。</li>"
                "<li>非特権ユーザーへの安全な委譲が難しかった。</li>"
                "</ul>"
            ), "amber")
            + card("Cgroups v2（現代標準・単一統一階層）", (
                "<ul>"
                "<li><code>/sys/fs/cgroup/cgroup.controllers</code> が存在すれば統一 v2 階層。1プロセスは必ず1つの Cgroup に所属。</li>"
                "<li>親の <code>cgroup.subtree_control</code> に <code>+memory +cpu +pids</code> を書き込んで子へコントローラを有効化。</li>"
                "<li>ディレクトリ単位の権限委譲（Delegation）により<strong>ルートレスコンテナでも安全に制限可能</strong>。</li>"
                "</ul>"
            ), "indigo")
            + '</div>'
            + callout("note", "MINCS の自動判定", "<code>libexec/minc-cage</code> は <code>[ -f \"$CGROOT/cgroup.controllers\" ]</code> の1行で v2 / v1 を自動判定し、古い組み込みカーネルから最新ディストロまで透過的にサポートします。")
        ),
    },
    # Slide 40: minc-cage 2-stage protocol
    {
        "chapter": CH,
        "title": "libexec/minc-cage（152行）の 2 段階プロトコル設計",
        "tag": "ソースコード精読",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + steps_list([
                "<strong>Stage A: <code>minc-cage --prepare $$</code>（別プロセス実行）</strong><br>"
                "<code>$CGV2BASE/mincs/$CGNAME</code> ディレクトリを作成し、必要なコントローラ（<code>memory</code>, <code>cpu</code>, <code>pids</code>）を <code>cgroup.subtree_control</code> で有効化。パスを <code>$MINC_TMPDIR/cgroup</code> へ記録し、<strong>後始末コマンド <code>cleanup_cages ...</code> を標準出力へ返す</strong>。",
                "<strong>Stage B: <code>minc-exec</code> が <code>TRAPCMD</code> へ後始末を登録</strong><br>"
                "返された <code>cleanup_cages</code> 文字列を終了トラップに追加し、コンテナ終了時に確実に Cgroup ディレクトリを <code>rmdir</code> する。",
                "<strong>Stage C: <code>. minc-cage</code>（source 実行）</strong><br>"
                "各上限ファイル（<code>memory.max</code> 等）に値を書き込み、最後に <code>echo $$ &gt; $CGV2DIR/cgroup.procs</code> で <code>minc-exec</code> 自身を Cgroup へ移動 → 続く <code>unshare</code> の子プロセス全体へ自動継承！",
            ])
            + '</div>'
            '<div>'
            + code_block(
                """# libexec/minc-exec からの 2 段階呼び出し（概念抜粋）
if [ -n "${MINC_MEM_LIMIT:-}${MINC_CPU_QUOTA:-}${MINC_PID_MAX:-}" ]; then
  # 1. Cgroup 作成＆クリーンアップ命令を取得
  CG_CLEAN=$("$MINCCAGE" --prepare $$)
  TRAPCMD="$CG_CLEAN; $TRAPCMD"

  # 2. 同一シェル内で source して制限値を適用し $$ を登録
  . "$MINCCAGE"
fi

# 終了時 cleanup_cages(): 自身を親 cgroup へ戻してから rmdir
cleanup_cages() {
  echo $$ > "$CGV2BASE/cgroup.procs" 2>/dev/null ||:
  rmdir "$@" 2>/dev/null ||:
}""",
                title="2段階プロトコルと確実なクリーンアップ",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 41: Resource Limit Mapping
    {
        "chapter": CH,
        "title": "CPU・メモリ・PID 制限のパラメータ対応と換算ロジック",
        "tag": "リソース制御",
        "body_html": (
            table_html(
                ["minc オプション", "環境変数", "Cgroups v2 ファイル", "Cgroups v1 ファイル", "変換・挙動のポイント"],
                [
                    ["<code>--mem-limit</code>", "<code>MINC_MEM_LIMIT</code>", "<code>memory.max</code>", "<code>memory.limit_in_bytes</code>", "上限超過で Cgroup 内 OOM Killer 発動（<code>--qemu</code>/<code>--um</code> では VM RAM 容量へ直結）"],
                    ["<code>--mem-swap</code>", "<code>MINC_MEM_SWAP</code>", "<code>memory.swap.max</code>", "<code>memory.memsw.limit_in_bytes</code>", "スワップ使用量の上限を制御"],
                    ["<code>--cpu-shares</code>", "<code>MINC_CPU_SHARES</code>", "<code>cpu.weight</code> (1..10000)", "<code>cpu.shares</code> (既定 1024)", "v2 変換式: <code>(shares * 100 + 512) / 1024</code>（1..10000 へクランプ）"],
                    ["<code>--cpu-quota</code>", "<code>MINC_CPU_QUOTA</code>", "<code>cpu.max</code> (<code>Q 100000</code>)", "<code>cpu.cfs_quota_us</code>", "周期 100ms (100000μs) 中の使用上限（例: <code>50000</code> = 0.5コア、<code>-1</code> = <code>max</code>）"],
                    ["<code>--pid-max</code>", "<code>MINC_PID_MAX</code>", "<code>pids.max</code>", "<code>pids.max</code>", "プロセス/スレッド総数を制限し <strong>fork 爆弾</strong> からホストを完全防御"],
                ],
                compact=True,
            )
            + '<div class="cols-2" style="margin-top:6px;">'
            + callout("note", "v1 基準 CLI の後方互換", "ユーザーは v1/v2 を意識せず同じ <code>--cpu-shares</code> や <code>--cpu-quota</code> を指定でき、<code>minc-cage</code> が v2 の <code>cpu.weight</code> や <code>cpu.max</code> へ正確に翻訳します。")
            + callout("tip", "Cgroup Namespace (-C) との組合せ", "<code>unshare -C</code> を併用することで、コンテナ内から <code>/proc/self/cgroup</code> を見てもホスト側の親パスが隠蔽されます。")
            + '</div>'
        ),
    },
    # Slide 42: Rootless Cgroups v2 Delegation
    {
        "chapter": CH,
        "title": "ルートレス環境での Cgroup v2 委譲メカニズム",
        "tag": "ルートレスCgroup",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("なぜ一般ユーザーは /sys/fs/cgroup 直下に書けないのか？", (
                "<p>ルート Cgroup は <code>root:root</code> 所有のため、一般ユーザーが直接 <code>mkdir</code> しようとすると <code>EACCES</code> になります。</p>"
                "<p>Linux + systemd 環境では、ユーザーセッションへ<strong>委譲済みサブツリー（Delegate=yes）</strong>を割り当てることで、非特権プロセスのまま子 Cgroup の作成と制限設定が可能になります。</p>"
            ), "indigo")
            + '<div style="margin-top:10px;">'
            + card("minc-cage の自動委譲パス解決", (
                "<ol>"
                "<li>非 root かつ v2 環境なら <code>/proc/self/cgroup</code> の <code>0::&lt;path&gt;</code> を読み取る。</li>"
                "<li><code>CGV2BASE=/sys/fs/cgroup&lt;path&gt;</code> の書き込み権限を検証。</li>"
                "<li>未委譲で書けない場合は、そのままコピペできる <code>systemd-run --user --scope -p Delegate=yes minc ...</code> の案内を出して明確に終了する。</li>"
                "</ol>"
            ), "teal")
            + '</div>'
            '</div>'
            '<div>'
            + code_block(
                """# libexec/minc-cage 冒頭: ルートレス委譲パスの自動検出
if [ -z "${MINC_CGROOT:-}" ] && [ "$(id -u)" -ne 0 ] \\
   && [ -f "$CGROOT/cgroup.controllers" ]; then
  _self_cg=$(awk -F: '$1 == "0" { print $3; exit }' \\
    /proc/self/cgroup 2>/dev/null ||:)
  CGV2BASE="${CGROOT}${_self_cg}"
else
  CGV2BASE=$CGROOT
fi

# 実際のルートレス Cgroup 制限の起動例（sudo 不要！）
$ systemd-run --user --scope -p Delegate=yes \\
    minc --mem-limit 64M --pid-max 32 --cpu-quota 50000 \\
    sh -c 'cat /sys/fs/cgroup/memory.max /sys/fs/cgroup/pids.max'
67108864
32""",
                title="ルートレス Cgroup v2 検出と実行例",
                size="sm",
            )
            + '</div></div>'
        ),
    },
    # Slide 43: cgroup.kill & CPU affinity
    {
        "chapter": CH,
        "title": "確実なプロセス一括停止 (cgroup.kill) と CPU アフィニティ",
        "tag": "運用・ライフサイクル",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + card("1. fork 逃げ切りを防ぐ Cgroup v2 cgroup.kill", (
                "<p>PID を列挙して <code>kill -9</code> する素朴な実装では、停止途中に子プロセスを高速に <code>fork</code> されると取りこぼし（レース条件）が発生します。</p>"
                "<p>MINCS は <code>minc-cage --prepare</code> 時に <code>$MINC_TMPDIR/cgroup</code> へ Cgroup パスを記録しておき、<code>marten kill</code>（および <code>marten stop</code> のタイムアウト時）で <strong><code>echo 1 &gt; \"$CG/cgroup.kill\"</code></strong> を優先実行して、Cgroup 内の全プロセスをカーネルレベルで原子的に一括終了させます。</p>"
            ), "rose")
            + '</div>'
            '<div>'
            + card("2. CPU ピン留め (-c / --cpu MASK)", (
                "<p>Cgroup の時間割合制限（<code>cpu.max</code>）とは別に、特定の物理コアへ固定したい場合は <code>-c/--cpu</code> を指定します。<code>minc-exec</code> が <code>taskset -ap \"$MINC_CPUMASK\" $$</code> を適用してから <code>unshare</code> するため、コンテナ内全プロセスへ CPU アフィニティが継承されます。</p>"
            ), "indigo")
            + '<div style="margin-top:8px;">'
            + code_block(
                """# CPU コア 0,1 (マスク 0x3) に固定 + 50% クォータ + 128MB 制限
$ sudo minc -c 0x3 --cpu-quota 50000 --mem-limit 128M \\
    -B --name worker sh -c 'sleep 3600'

# 優雅に停止 (SIGTERM -> 5秒待機 -> 残存時は cgroup.kill で一掃)
$ sudo marten stop worker""",
                title="CPU アフィニティと安全な停止",
                size="sm",
            )
            + '</div></div></div>'
        ),
    },
    # Slide 44: Hands-on Cgroups verification
    {
        "chapter": CH,
        "title": "実演：メモリ制限・fork 爆弾防御・marten inspect 確認",
        "tag": "実演・検証",
        "body_html": (
            '<div class="cols-2">'
            '<div>'
            + code_block(
                """# 実験 1: --pid-max 16 で fork 爆弾からホストを守る
$ systemd-run --user --scope -p Delegate=yes \\
    minc --pid-max 16 sh -c '
      i=0
      while [ $i -lt 30 ]; do
        sleep 10 &
        i=$((i + 1))
      done
      wait
    '
# sh: fork: retry: Resource temporarily unavailable
# -> ホストに一切影響せずコンテナ内だけで上限ブロック！

# 実験 2: --mem-limit 32M で意図的に OOM を検証
$ systemd-run --user --scope -p Delegate=yes \\
    minc --mem-limit 32M python3 -c 'x = bytearray(64 * 1024 * 1024)'
# Killed (exit code 137: Cgroup OOM Killer がコンテナのみ終了)""",
                title="Cgroups v2 制限の動作確認実験",
                size="sm",
            )
            + '</div>'
            '<div>'
            + card("VM モード (--qemu / --um) での --mem-limit の違い", (
                "<ul>"
                "<li>通常コンテナでは <code>minc-cage</code> が Cgroup <code>memory.max</code> を設定。</li>"
                "<li>ルートレス <code>--qemu</code> / <code>--um</code> ではホスト Cgroup 委譲をスキップし、<code>--mem-limit 256M</code> をそのまま <strong>QEMU <code>-m 256M</code> / UML <code>mem=256M</code> の物理 RAM 容量</strong>へ直結します。</li>"
                "<li>このため <code>systemd-run</code> すら不要でメモリを厳密に制限でき、チェックポイント容量削減にも直結します。</li>"
                "</ul>"
            ), "teal")
            + '<div style="margin-top:8px;">'
            + callout("tip", "稼働中リソースの確認", "<code>marten inspect &lt;NAME&gt;</code> を実行すると、<code>/proc/$PID/status</code> から実測の <code>VmRSS</code> や Cgroup パス・設定上限をまとめて確認できます。")
            + '</div>'
            '</div></div>'
        ),
    },
]

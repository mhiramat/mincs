# MINCS バックエンドモジュール (`libexec/`)：役割・機能・実装詳細

> [アーキテクチャ概要](./DESIGN.md) へ戻る | [フロントエンド CLI](./frontends.md) | [English Version](../backends.md)

MINCS のコンテナ制御の実体は、すべて `libexec/` 配下の小さく焦点を絞った POSIX シェルスクリプト群に実装されています。責務ごとにモジュールを分離することで、コードの監査、`--debug`（`set -x`）によるデバッグ、そして Linux コンテナの内部構造を学ぶ教材としての読みやすさを両立しています。

## モジュール一覧

| モジュール | 呼び出し元 | 主な役割 |
| :--- | :--- | :--- |
| `libexec/minc-exec` | `minc` / `polecat` / `minc-trapper` が実行 | ホスト側セットアップ（netns, DNS, cgroups, CPU アフィニティ, シグナル）と `unshare` エントリ |
| `libexec/minc-core` | `minc-exec` が新 Namespace 内で実行 | コンテナ内部ワールドの構築（ホスト名, rootfs, `/dev`, `/proc`, `/sys`, `/tmp`, bind, QEMU 連携） |
| `libexec/minc-coat` | `minc-core`, `minc-farm`, `polecat` が実行 | OverlayFS（カーネル / `userxattr` / `fuse-overlayfs`）および direct bind マウント管理 |
| `libexec/minc-leash` | `minc-core` から `exec` | `pivot_root`/`chroot` ルート切替、`setpriv(1)` 権限削減、環境変数消去、最終 `exec` |
| `libexec/minc-cage` | `minc-exec` が `--prepare` 実行＆source | Cgroups v1 / 統一 Cgroup v2 / ルートレス委譲 Cgroup v2 によるリソース制限 |
| `libexec/minc-dens` | `minc-exec`, `ermine-ifup`, `install.sh` が source | ホストブリッジ (`mincbr0`)、veth、`flock` IP リース、`nftables`/`iptables` NAT & DNAT |
| `libexec/minc-farm` | `minc`, `marten`, `polecat`, `minc-trapper`, `minc-porter`, `minc-appraiser` が実行 | 多層イメージ・コンテナストア、`lowerdir` 合成、`kill -0` 生存確認、`lc -v/--wide`、再帰 `rmi -f` |
| `libexec/minc-appraiser` | `marten inspect` が実行 | コンテナ詳細メタデータ・稼働 `/proc` 状態検査（人間向け整形 / `jq` 非依存 `--json`） |
| `libexec/minc-porter` | `marten`, `minc-exec` が実行 | CRIU（root）・UML（`--um`）・QEMU（`--qemu`、`blk` CoW・ライブ Pre-Copy 移行含む）のチェックポイント／リストア／SSH 移行 |
| `libexec/minc-smuggler` | `marten pull` が実行 | Docker Registry HTTP API v2 / OCI Image Index マニフェスト・レイヤー blob ダウンローダ |
| `libexec/minc-trapper` | `polecat` が実行 | 動的アクセスファイル・ELF 共有ライブラリ収集器（`strace`, `objdump`, `readelf`, `ldconfig`） |
| `libexec/minc-hunt` | `minc-leash` が実行 | ホスト `tracefs`/`debugfs` への ftrace PID フィルタ設定 |
| `libexec/minc-moult` | `minc-core`, `ermine-breeder` が source | QEMU/KVM および User-Mode Linux マイクロ VM ランチャ（`virtiofs`/`blk`/`9p`/`hostfs`, QMP, `ermine-agent`, SLIRP user-net） |
| `libexec/minc-qmp` | `minc-moult`, `minc-porter` が実行 | 純粋 POSIX 非同期 QMP（`socat` 2-FIFO / `python3`）および `ermine-agent` 制御クライアント |
| `libexec/minc-mconsole` | `minc-moult`, `minc-porter` が実行 | 純粋 POSIX UML `mconsole` 制御・ハイバネーション C/R クライアント |
| `libexec/ermine-ifup` | QEMU TAP `-netdev` の script フック | 特権 VM モード時に QEMU TAP デバイスを `mincbr0` へ接続 |

---

## 1. `libexec/minc-exec` — ホスト側準備と Namespace エントリ

### 役割と提供機能
Linux Namespace の境界を越える前に必要なホスト側リソースをすべて準備し、`unshare(1)` で新しい Namespace に入って `minc-core` を起動します。終了時にはコンテナの終了コードを保持したままホスト側リソースを確実に後始末します。

### 実装詳細
- **設定の永続化**: 永続的な `MINC_*` 変数を POSIX シングルクォート形式で `$MINC_TMPDIR/settings` へ保存し（`save_minc_settings`）、復元時の再読み込みに対応します。
- **CRIU リストア分岐 (`MINC_CRIU_RESTORE`)**: `MINC_CRIU_RESTORE` 設定時は、`minc-exec` が netns・`minc-dens`・cgroups・後処理の枠組みをそのまま再利用し、`minc-core` の代わりに `unshare -m "$MINCPORTER" _restore-exec` を起動します。
- **ネットワーク準備**:
  - **特権モード (`dens` / `raw`)**: `ip netns add "$MINC_NETNS"` で名前付き Network Namespace を作成し、`ip netns exec` 配下で `unshare` を起動します。`dens` では `minc-dens` を読み込んで `mincbr0`・veth ペア・IP リース（`$MINC_TMPDIR/ipv4`）・`-p` DNAT ルールを設定します。`raw,<IF>` では既存インターフェースを `ip link set "$IF" netns` で移動します。
  - **ルートレスモード (`pasta` / `slirp4netns` / `raw`)**: `unshare` に `-n` を渡し、`minc-core` が `$MINC_TMPDIR/pid` を書き出した直後に外側から `pasta --config-net -q -P "$MINC_TMPDIR/pasta.pid" $_pports "$_cpid"`（または `slirp4netns`）をアタッチします。PID アタッチ方式を採ることで二重 User Namespace（`--map-auto` 破壊）と `pasta` 用の追加 AppArmor プロファイル要件を回避しています。
  - **QEMU モード (`--qemu`)**: `ip netns` は使わず、特権時は `minc-dens` で TAP 用 IP を確保して `MINC_KERNEL_OPT="ip=..."` を渡します。
- **DNS と `/etc/hosts` 生成**:
  - `--dns` 指定があればそれを使い、未指定時は `/run/systemd/resolve/resolv.conf`（独立 NetNS から到達不可な `127.0.0.53` を避けるため systemd-resolved の上流を優先）または `/etc/resolv.conf` から非ループバック `nameserver` を継承し、無ければ `8.8.8.8` へフォールバックします。
  - `$MINC_TMPDIR/hosts` に `127.0.0.1 localhost` と `$MINC_UTSNAME` を生成します。
- **CPU アフィニティ・Cgroups・シグナル転送**:
  - `--cpu` を `taskset -ap` で適用し、`minc-cage --prepare $$` 実行後に `minc-cage` を source します。
  - `INT` / `QUIT` を trap し、`$MINC_TMPDIR/pid` のコンテナ PID へ転送します。
- **Namespace エントリ (`unshare`)**:
  - `UNSHARE_OPT="-iumpf"` に加え、対応環境では `-C`（Cgroup Namespace）を付与します。
  - ルートレス時は `is_rootless_keep_id()` によりデフォルト（および実行ユーザーと同一の `--user` 指定時）で keep-id モードを選択し、`build_rootless_unshare_opts(1)` が `--map-current-user --keep-caps` を返します（非対応環境では暗黙に UID 0 へ昇格せずエラー終了）。`--user 0`（仮想 root）・別 UID/GID・`--qemu`/`--um` 指定時は `build_rootless_unshare_opts(0)` が `newuidmap`/`newgidmap` と `/etc/subuid`/`/etc/subgid` の有無を調べ、`--map-root-user --map-auto`、単一 UID の `--map-root-user`、または BusyBox `unshare` の `-r` を自動選択します。

---

## 2. `libexec/minc-core` — コンテナ内部ワールド構築

### 役割と提供機能
新しい Namespace 内の PID 1 として実行され、コンテナのルートファイルシステム、`/dev`、`/proc`、`/sys`、`/tmp`、ユーザー bind マウントを構築し、`minc-leash`（または `--qemu`/`--um` 時は `minc-moult`）へ制御を渡します。

### 実装詳細
- **ホスト側 PID 記録**: `/proc` を再マウントする**前**に `/proc/self/stat` の第 4 フィールドを読み取り、ホスト名前空間から見えるコンテナ PID を `$MINC_TMPDIR/pid` へ保存します（シグナル転送、`pasta` アタッチ、`minc-hunt`、`marten exec`/`stop`/`lc` が参照）。
- **UTS とマウント伝搬の隔離**: `hostname "$MINC_UTSNAME"` を設定し、`mount --make-rprivate /` でコンテナ内マウントがホストへ波及しないようにします。
- **ルートFS マウント**: `minc-coat bind "$MINC_TMPDIR" "$MINC_BASEDIR"` を呼び出して `$MINC_TMPDIR/root`（`$RD`）を構築します。
- **クロスアーキ & QEMU 連携**:
  - `--cross`/`--arch` 指定時はホストの静的 `qemu-*` バイナリを `$RD` 内へ bind マウントします。
  - `--qemu`/`--um` 指定時は、各コマンド引数を個別にシングルクォートエスケープした `$MINC_TMPDIR/run.sh` を生成して `minc_moult` を起動します。
- **合成 `/dev` の構築**:
  - `--usedev` 時は `devtmpfs` をマウントします。
  - 通常時は **`mount -t tmpfs -o mode=0755,nosuid tmpfs "$RD/dev"`** でマウントします（`tmpfs` デフォルトの `1777` スティッキービットにすると、`fs.protected_regular >= 1` 環境下のルートレスで `> /dev/null` が `EACCES` で失敗するため `0755` が必須です）。
  - `/dev/null`, `/dev/zero`, `/dev/full`, `/dev/random`, `/dev/urandom`, `/dev/tty` を bind し、`/dev/fd`・`/dev/std{in,out,err}` シンボリックリンク、専用 `/dev/shm`（`tmpfs` `nosuid,nodev,noexec`）、`/dev/mqueue`、`/dev/console`、新規 `devpts` インスタンス（`newinstance,ptmxmode=0666`、単一 UID ルートレス時は `gid=5` を省略してリトライ）を構築します。
- **`/proc` と `/sys` の保護**:
  - 新しい `proc` を `$RD/proc` へマウント（ホスト側 PID を不可視化）。
  - `bindmount_ro`（`mount --bind`＋`mount -o remount,ro,bind` の 2 段階）で `/proc/sys`, `/proc/sysrq-trigger`, `/proc/irq`, `/proc/bus` を読み取り専用化します。
  - `/proc/kcore`, `/proc/keys`, `/proc/timer_list`, `/proc/sched_debug` を `/dev/null` の bind マウントでマスクします。
  - 特権時は `/sys`（および `--debugfs` 時は `debugfs`）をマウントします。
- **コンテナ `/tmp` とユーザー bind**: 専用 `tmpfs` を `$RD/tmp` へマウントし、`--bind HOST:CONT[:ro]`（`:ro` は読み取り専用再マウント）を適用したうえで `exec "$MINCLEASH" "$RD" "$@"` します。

---

## 3. `libexec/minc-coat` — OverlayFS / Bind マウント管理

### 役割と提供機能
`$TMPDIR/root` のマウント（`bind`）とアンマウント（`unbind`）を管理します。`$BASEDIR` は単一ディレクトリでも、`minc-farm imagestack` が返すコロン区切りの多層スタックでも扱えます。

### 実装詳細
`$TMPDIR/root`（merged）、`$TMPDIR/storage`（upperdir）、`$TMPDIR/work`（workdir）を作成し、以下を自動選択します：
1. **Direct モード (`MINC_DIRECT=1`)**: `mount -o bind "$BASEDIR" "$RD"`（コピーオンライト層なし）。
2. **ルートレスモード (`MINC_ROOTLESS=1` / `MINC_NOPRIV=1`)**:
   - まず Linux 5.11+ のカーネルネイティブ非特権 OverlayFS（`mount -t overlay -o "userxattr,upperdir=$UD,lowerdir=$BASEDIR,workdir=$WD"`）を試行します。
   - 失敗した場合（カーネル 5.11 未満、または `lowerdir=/` と `upperdir` の重複等）は `fuse-overlayfs` へフォールバックします。keep-id モード（`MINC_KEEP_ID=1`）では `squash_to_uid=$UID,squash_to_gid=$GID,nosuid` を付けて `/home` 配下等の copy-up で `EINVAL` になるのを防ぎ、仮想 root モードでは `squash_to_root,nosuid` でホスト root 所有ファイルをコンテナ UID 0 として扱います。
3. **特権モード**: 標準カーネル `mount -t overlay`（古いカーネル向け `overlayfs` フォールバック付き）。

---

## 4. `libexec/minc-leash` — ルート切替・権限削減・最終 `exec`

### 役割と提供機能
コンテナ起動の最終段階として、ftrace 設定、`pivot_root`/`chroot` によるルート切替、`setpriv(1)` による Capability・UID/GID 削減、環境変数消去を行い、コンテナコマンドを `exec` します。

### 実装詳細
- **`pivot_root` 前の ftrace 設定**: ホストの `tracefs` と `$MINC_FTRACE` が見えている間に `minc-hunt` を実行します。
- **ルート切替 (`pivot_root` vs `chroot`)**:
  - `/proc/mounts` の**最上位（最後）の `/` エントリ**（`awk '$2 == "/" { fs = $3 } END { print fs }'`）を見て `rootfs`（initramfs）かどうかを判定します。これにより `switch_root(8)` で `tmpfs` へ切り替えた環境（Ermine 等）を誤判定しません。
  - **通常パス (`USE_PIVOT=1`)**: `cd "$RD"` → `mkdir -p .orig` → `pivot_root . .orig` → `PATH` 再設定 → `mount --make-rprivate /.orig 2>/dev/null ||:` → `umount -n -l /.orig`（`-n` で `/etc/mtab`/`utab` 更新エラーを防止）→ `rmdir /.orig`。`--readonly` 指定時はここで `mount -n -o remount,ro /` を適用し、`${WORKDIR:-/}` へ移動します。
  - **フォールバックパス (`USE_PIVOT=0`)**: initramfs 上または `MINC_DEBUG_PREFIX`（`minc-trapper` のホスト側 `strace` 等）実行時に `chroot` を使用します。
- **権限削減 (`setpriv` ＋ BusyBox `chpst` フォールバック)**:
  - `format_setpriv_caps()` が旧 `cap_sys_admin` 記法と `sys_admin` 記法の両方を `-sys_admin,-sys_chroot` へ正規化します。
  - `build_setpriv_opts()` が `setpriv --help` を実行時検査し、`util-linux` と BusyBox 双方の差異（`--bounding-set`, `--ambient-caps`, `--inh-caps`, `--no-new-privs`, `--reuid`, `--regid`, `--clear-groups`）を吸収します（`/proc/self/setgroups` が `deny` の単一 UID 環境では `--clear-groups` を自動スキップ）。
  - ルートレス keep-id モード（`MINC_KEEP_ID=1`）では `setpriv --ambient-caps=-all --inh-caps=-all --bounding-set=...` によりセットアップ用 Capability をすべて落として実行ユーザー UID/GID のまま起動します（`setpriv --ambient-caps` 非対応時は明示エラー終了）。
  - BusyBox `setpriv`（`--reuid` 非対応）上で `--user` が指定された場合は、`setpriv ... -- chpst -u "$USERSPEC"` として BusyBox の `chpst` をチェーンします。
- **環境変数の整理**: `wash "^MINC_"` で内部変数と（`-X` 未指定時の）`DISPLAY`/`XAUTHORITY` を消去し、`apply_env_list()` で `-e KEY=VAL` を適用してから `exec` します。

---

## 5. `libexec/minc-cage` — Cgroups リソース制限

### 役割と提供機能
`--mem-limit`, `--mem-swap`, `--mem-kmem`, `--cpu-shares`, `--cpu-quota`, `--pid-max` を、Cgroup v1・統一 Cgroup v2・ルートレス委譲 Cgroup v2 のすべてで適用します。

### 実装詳細
- **バージョン & ルートレス委譲の自動検出**:
  - `/sys/fs/cgroup/cgroup.controllers` の存在で統一 Cgroup v2 を判定します。
  - 非 root で実 `/sys/fs/cgroup` を操作する場合は `/proc/self/cgroup`（`0::<path>`）から自身の委譲済みサブツリー（`$CGV2BASE`）を取得し、書き込み不可であれば `systemd-run --user --scope -p Delegate=yes` の利用を案内します。
- **2 段階プロトコル**:
  - `--prepare`: サブ cgroup 作成、`cgroup.subtree_control` へのコントローラ有効化、`$MINC_TMPDIR/cgroup` へのパス記録（`marten kill` の `cgroup.kill` 用）を行い、`minc-exec` の `TRAPCMD` 用クリーンアップコマンドを出力します。
  - source 実行: `memory.max`, `memory.swap.max`, `cpu.weight`（1024 基準の shares を `(shares * 100 + 512) / 1024` で換算）, `cpu.max`, `pids.max` を書き込み、`$$` を `cgroup.procs` へ移動します。

---

## 6. `libexec/minc-dens` — ブリッジネットワーク・NAT・ポートマッピング

### 役割と提供機能
Docker 風のブリッジネットワーク（`mincbr0`、デフォルト `192.168.139.0/24`）、IPv4 マスカレード、`-p HOST:CONT[:proto]` DNAT ポート転送、並列起動対応の IP リースを提供します。

### 実装詳細
- **ブリッジ管理**: `ip link ... type bridge` / `ip link set ... master` をネイティブに使用し、`brctl` 互換も維持しています。
- **ファイアウォールバックエンド (`MINC_FW`)**:
  - **`nftables` (`nft`)** を優先し、無い場合は **`iptables`**（`-m conntrack --ctstate` / `-m state` フォールバック）を使用します。
  - 専用テーブル `table ip mincs`（`forward`, `prerouting`, `output`, `postrouting`）でルールを独立管理します。
  - `map_port()` は各ルールに `comment "minc-port-$ip-$h-$c-$proto"` を付与し、`unmap_port()` が `nft -a list chain` から該当ハンドルを特定して削除します。`discard_nat()` は `nft delete table ip mincs` 一発で安全に破棄します。
- **IP リース排他制御 (`_with_lease_lock`)**:
  - `/var/run/minc.lease` の読み書きを `flock -x`（`${MINC_LEASE}.lock`）で保護し、`flock` が無い最小環境ではアトミックな `mkdir` スピンロックへフォールバックします。

---

## 7. `libexec/minc-farm` — 多層イメージ・コンテナストレージ

### 役割と提供機能
`$MINCS_DIR`（root は `/var/lib/mincs`、非 root は `${XDG_DATA_HOME:-$HOME/.local/share}/mincs`、`/etc/mincs.conf`・`~/.config/mincs.conf` で上書き可）配下にファイルベースの多層ストアを提供します。

### 実装詳細
- **ディレクトリ構造**:
  - `images/<SHA256>/`: `root/`, `storage`（`root` へのシンボリックリンク）, 任意 `baseid`, 任意 `name`
  - `containers/<SHA256>/`: `baseid`, `storage/`（upperdir）, `work/`, `root/`, ランタイムメタデータ（`utsname`, `pid`, `log`, `cgroup` 等）
- **レイヤー合成 (`imagestack` / `_fabricate`)**: `baseid` を再帰的に辿って OverlayFS の `lowerdir` 用コロン区切り文字列（`top:...:base`）を生成します。
- **ID 解決 (`c2uuid` / `i2uuid`)**: 名前完全一致を優先し、次に UUID 前方一致で解決します。
- **運用性と安全性**: `lc` では `kill -0 "$PID"` で正確な `RUNNING`/`CHECKPOINTED`/`STOPPED` を表示し（`MINC_WIDE=1` で `IMAGE`, 稼働時 `IPV4`, `PORTS`, `CKPTS` を追加）、`rmi -f` はサブシェル再帰で依存コンテナ・子イメージを一括削除し、`rm_rf_safe()` で subuid 所有ファイルも確実に除去します。

---

## 8. `libexec/minc-smuggler` — Registry v2 / OCI ダウンローダ

### 役割と提供機能
`curl` と `jq` のみを使って Docker Hub Registry HTTP API v2 からマニフェスト、`config.json`、レイヤー blob をダウンロードします。

### 実装詳細
- `MINC_PULL_ARCH`（未指定時はホストの `uname -m`）を OCI プラットフォーム名（`amd64`, `arm64`, `arm`（`v7`/`v5` variant 対応）, `386`, `ppc64le`, `riscv64`, `s390x`, `loongarch64`）へ変換します。
- `auth.docker.io` から匿名 Bearer トークンを取得し、OCI Image Index・Docker Manifest List・OCI/Docker v2 Manifest に対応する `Accept` ヘッダでマニフェストを取得します。
- マルチアーキ Index（`.manifests != null`）の場合は一致する `linux/<arch>` のサブマニフェストへ解決し、`config.json` と `.layers[].digest` の全 blob を保存します。

---

## 9. `libexec/minc-trapper` — 動的依存ファイル収集器

### 役割と提供機能
`polecat` が生成する最小コンテナ向けに、コマンド実行時に必要なファイル・共有ライブラリ・動的ローダを自動収集します。

### 実装詳細
1. ホスト呼び出し元の既存 FD を除外リストとして記録し、バックグラウンド監視サンプラを起動したうえで `MINC_DEBUG_PREFIX="strace -f -q -e trace=file -o $TRACEOUT"` を付けて `minc-exec` 内でコマンドを実行します。
2. コンテナのプロセスツリー稼働中（および `--inspect` 呼び出し時）に、`netstat -lntup`/`-lnxp`（`ss`・`/proc/<PID>/net/*` フォールバック付き）で待受 TCP/UDP ポートと Unix ドメインソケットを `$MINC_TMPDIR/trapped.ports` へ、`/proc/<PID>/fd/*` で開いているファイル・名前付き FIFO・パイプ・ソケットを `$MINC_TMPDIR/trapped.fds` へ記録します。
3. ルートレス時は自動的に `unshare -m --map-root-user [--map-auto]` 内に入り、`minc-coat` で元 rootfs をマウントして失敗した `-1` 探索・upperdir 既存ファイル・`MINC_EXCLUDE_PATHS` を除外しつつ相対／絶対ディレクトリシンボリックリンクを正規化保持してステージングディレクトリへコピーします。続いて推移的 `#!` シェバングインタプリタ（`/usr/bin/env <cmd>` 含む）を取り込み、アーキテクチャ非依存の `readelf -d`（`objdump -p` フォールバック）と `readelf -l`、`chroot "$MINC_TMPDIR/root" ldconfig -p` で推移的依存ライブラリを解決して `$MINC_TMPDIR/storage` へマージします。

---

## 10. `libexec/minc-hunt` — ftrace / tracefs PID トレーサ

### 役割と提供機能
`minc --ftrace SCRIPT` 指定時に、コンテナの PID（およびフォークされた子孫プロセス）だけを対象にした Linux ftrace フィルタを設定します。

### 実装詳細
- `/proc/mounts` から `tracefs`（無ければ `<debugfs>/tracing`）を自動検出します。
- `set_event_pid` と `set_ftrace_pid` に `$MINC_PID` を書き込み、`options/event-fork` に `1` を設定したうえでユーザー指定の `$MINC_FTRACE` スクリプトを source します。

---

## 11. `libexec/minc-moult` & `libexec/ermine-ifup` — マイクロ VM ランチャ

### 役割と提供機能
Ermine マイクロ VM（`vmlinuz.<arch>`＋`initramfs.<arch>`）を `qemu-system-<arch>` または User-Mode Linux（`--um`）で起動します（9 アーキテクチャ対応：`x86_64`, `i386`, `arm`, `arm64`, `powerpc`, `riscv`, `loongarch`, `s390`, `um`）。

### 実装詳細
- **アーキテクチャ・KVM 最適化 (`prepare_arch`, `find_qboot`)**: `x86_64` では不要デバイスを省いた `-M q35,sata=off,smbus=off,i8042=off,graphics=off`（KVM 利用時は `-enable-kvm -cpu host`）と利用可能時の `-bios qboot.rom`、`arm64` ネイティブ KVM では `-M virt,gic-version=3 -enable-kvm -cpu host` を選択します。`virtio-net-pci` の iPXE ROM も `romfile=` で無効化し、x86 では `-display none -nodefaults` と `-no-reboot` を付与します。
- **メモリサイズ解決 (`resolve_vm_mem`)**: `MINC_MEM_LIMIT`（接尾辞付きまたはバイト数、最小 `128M`、デフォルト `2G`）を QEMU `-m` / UML `mem=` へ変換します。
- **ホスト共有とブロックストレージ (`virtiofs` / `blk` / `9p` / `hostfs`)**:
  - **制御ソケット・メタデータ管理 (`vm.sockdir`, `vm.meta`)**: `SUN_LEN`（108 バイト）上限を避けるため `${XDG_RUNTIME_DIR:-/tmp}/mincs-vm-XXXXXX`（`0700`）を作成して `$CDIR/vm.sockdir` に記録します。QEMU には `-qmp unix:$sockdir/qmp.sock,server=on,wait=off`、`-rtc base=utc,clock=host`、`virtio-serial-pci`＋`virtserialport,name=minc.agent`（`ermine-agent` 用）、`-B` 時の追記シリアルログ `-chardev file,id=ser0,path=$CDIR/log,append=on` を付与し、QMP から解決した実マシン名（例: `pc-q35-10.2`）・CPU モデル（`MINC_QEMU_CPU`）・メモリ・vCPU 数・FS 方式・カーネル／initramfs SHA-256 を `$CDIR/vm.meta` へ保存します。
  - **`virtiofs` モード（`virtiofsd` 存在時の既定）**: `virtiofsd --help` で `--migration-mode` 対応を検出し、`$sockdir/vfs.sock` 上で `virtiofsd --sandbox=none [--migration-mode=find-paths]` を起動して `memory-backend-memfd,share=on`＋`vhost-user-fs-pci`（`tag=minc`）で接続します。
  - **`blk` モード (`MINC_QEMU_FS=blk`)**: `prepare_qemu_blk_lowers()` が各イメージ層を非特権 `mksquashfs` で `<layer>/layer.sfs` へキャッシュし読み取り専用（`/dev/vdb..`）接続、`prepare_qemu_blk_rw()` が非特権 `mke2fs -t ext4 -d`＋`qemu-img convert` でスパース `ext4`-in-`qcow2`（`$CDIR/storage.qcow2`、既定 `MINC_QEMU_DISK_SIZE=1G`、`id=rw0,node-name=rw0-node`）を準備します。ゲスト側 `mincshell.sh` の `mount_blk()` がゲスト内 OverlayFS で合成し、unlinked オープン FD・瞬時 CoW スナップショット・ライブマイグレーションを実現します。
  - **QEMU リストア／ライブ移行待機 (`MINC_QEMU_RESTORE`, `MINC_QEMU_INCOMING`)**: 保存済み `vm_machine` と `-incoming defer`（コールドリストア：`migrate-incoming` → `cont` → `ermine-agent hwclock` → `$CDIR/qemu-restore.ok`）または `-incoming unix:$sockdir/mig.sock`（ライブ移行先：`$CDIR/qemu-incoming.ready` 通知）で起動します。
  - `virtiofsd` 不在時は VirtIO 9p（`-virtfs ...,mount_tag=minc`）、UML は `hostfs=$2` へフォールバックし、カーネル引数 `minc.fs=virtiofs|blk|9p|hostfs` の明示伝達とホスト `TERM`/`COLORTERM` のゲスト伝播を行います。
- **VM ネットワーク**:
  - **特権時 (`MINC_IP` 設定時)**:
    - QEMU は `-netdev type=tap,script=$LIBEXEC/ermine-ifup`＋`virtio-net-pci` を使用し、`libexec/ermine-ifup` が TAP を promiscuous モードで起動して `mincbr0` へ接続します。
    - UML は現行 Linux の Vector I/O ドライバ（`CONFIG_UML_NET_VECTOR`）を用い、`vec0:transport=tap,ifname=$MINC_NETNSIF,ifup=$LIBEXEC/ermine-ifup,gro=1` と `ip=...::vec0::8.8.8.8:` で接続します。
  - **ルートレス時 (`MINC_ROOTLESS=1`)**:
    - 非 UML の QEMU は二重 NAT 回避のため `minc-exec` 側で外側 `unshare -n`/`pasta` をスキップし、ホスト NetNS 上で QEMU 内蔵 SLIRP（`-netdev user,id=net0[,hostfwd=...]`、`build_qemu_usernet_opts()`）＋ゲスト静的 IP（`ip=10.0.2.15::10.0.2.2:255.255.255.0::eth0:off:10.0.2.3:`）を構成します。
    - UML（`-n` / `-n pasta` / `-n slirp4netns`）は非特権 NetNS へ `pasta`（`-I umlnet0 -a 10.0.2.100 -n 24 -g 10.0.2.2`）または `slirp4netns` を接続し、NetNS 内のブリッジ（`umlbr0`）経由で `veth` ペア（`umlv0`↔`umlv1`）と連結したうえで UML の `vec0:transport=raw,ifname=umlv1,gro=1`＋静的 `ip=10.0.2.100::10.0.2.2:255.255.255.0::vec0:off:10.0.2.3:` を構成します（DHCP 待ち不要・`/dev/net/tun` 不要）。`-n raw` では loopback のみの隔離構成となります。
- **User-Mode Linux (`--um`) のコンソール分離とランタイム制御**:
  - カーネルコンソール `tty0`（quiet 時は `con0=null`、デバッグ／`testrun` 時は `con0=null,fd:2`）とコンテナ入出力用 `tty1`（対話 TTY 時はホスト `SIGWINCH` をゲストへ届けるため `nosetsid` 付き `con1=fd:0,fd:1`、非 TTY 時は `con1=null,fd:1`）を分離し、`con=null ssl=null noreboot` を付与します。`uml_dir` は `vm.sockdir` 内に配置して `UNIX_PATH_MAX` に収め、`MINC_UML_RESTORE` によるハイバネーション復元にも対応します。
  - `--cpus` / `MINC_UM_NCPUS`・`MINC_UM_SECCOMP` 指定に対応します（既定は安全な単一 CPU `ptrace` モード、`--cpus N >= 2` 時は `CONFIG_SMP` 有効カーネル上で `seccomp=auto` を有効化）。
  - ルートレス `/` 上の `fuse-overlayfs` で `/dev`, `/proc`, `/sys` が同一 `ino=1` に衝突して UML `hostfs_iget()` でエイリアス化される問題を防ぐため、`minc-coat` が `upperdir` に非 opaque な `dev`/`proc`/`sys`/`tmp` を事前作成します。

---

## 12. `libexec/minc-porter` — マルチバックエンド C/R・ライブマイグレーション（CRIU / UML / QEMU）

### 役割と提供機能
`marten checkpoint`・`marten restore`・`marten migrate` から呼び出され、3 つのバックエンドを統一的に制御します：
- **ネイティブ CRIU (`backend=criu`、root)**: 詳細は [migration.md](./migration.md)。
- **ルートレス UML (`backend=uml`、`--um`)**: `minc-mconsole` によるホストファイル・ハイバネーション C/R（詳細は [rootless-um-snapshot.md](./rootless-um-snapshot.md)）。
- **ルートレス QEMU (`backend=qemu`、`--qemu`)**: QMP `mapped-ram`/`zstd` C/R、`blk` 瞬時 CoW スナップショット、および NBD＋KVM Pre-Copy ライブマイグレーション（詳細は [rootless-qemu-snapshot.md](./rootless-qemu-snapshot.md)）。

### 実装詳細
- **CRIU 経路 (`backend=criu`)**:
  - `minc-core`（`-B` 時 `setsid`）および `minc-leash`（`pivot_root` 後 `< /dev/null`）と連携し、`/proc/$PID/mountinfo` から `ext-mounts` を自動生成・隔離 NetNS を `--external`/`--inherit-fd` で引き継ぎます。
  - `--pre-dump` / `--live` で `criu pre-dump --track-mem` を `pre-<N>/` に連鎖させ、CRIU `--action-script` として `post-dump` 静止点保存と `post-resume` の `criu-restore.ok` 同期通知を行います。
- **ルートレス QEMU 経路 (`backend=qemu`)**:
  - **チェックポイント & CoW スナップショット**: `minc-qmp agent sync` → `stop` → `migrate-save`（既定 `file:... --mapped-ram`、`MINC_QEMU_CKPT_FORMAT=zstd` 時は `exec:zstd`）を実行。`blk` モードの `--leave-running` 時は `blockdev-snapshot-sync` で新規差分 qcow2 へ瞬時ピボット後に `cont` で再開し、凍結ディスクを `qemu-img convert` で `checkpoints/<NAME>/qemu/disk.qcow2` へ平坦化します。
  - **非破壊リストア**: `blk` モードでは `qemu-img create -b <ckpt>/qemu/disk.qcow2` で新規 CoW オーバーレイを作成（`virtiofs` は `storage/` 復元）し、`MINC_QEMU_RESTORE` 付きで `minc-exec` を起動して `qemu-restore.ok` を同期待機します。
  - **ルートレス Live Pre-Copy Migration (`marten migrate --live`, `blk` モード)**: `marten _migrate` へ `qemu-live-start`（移行先 QEMU を `-incoming unix:auto`＋QMP `nbd-server-start`＋`rw0-node` の `block-export-add` で待機起動）と `qemu-live-finish`（`block-export-del`＋`nbd-server-stop`＋`cont`＋`ermine-agent hwclock`）を追加。移行元は単一 `ssh -L` トンネルで両 Unix ソケットを転送し、QMP `drive-mirror`（`sync=full`）→ `migrate-live`（`downtime-limit=50ms`）を実行します（最終切替前に失敗した場合は移行元を無停止のまま安全維持）。
- **ルートレス UML 経路 (`backend=uml`)**: `minc-mconsole checkpoint` で `checkpoints/<NAME>/uml/vmstate.img` へハイバネーション出力し、`vmlinuz.um` SHA-256 検証のうえ `MINC_UML_RESTORE` で復元（`uml-restore.ok` 同期待機）します。
- **単一 SSH 多重化マイグレーション (`migrate` / `_migrate`) と可搬アーカイブ (`--export` / `--import`)**: SSH `ControlMaster` 上で不足レイヤーと `storage/`（`rsync` 優先・`tar` フォールバック）を転送し、`--check`・`--rollback`・`--remove-source`・スパース対応（`tar -S`）の `--standalone` アーカイブ入出力をサポートします。

---

## 13. `libexec/minc-appraiser` — コンテナ検査モジュール

### 役割と提供機能
`marten inspect [--json] UUID [UUID...]` を担う読み取り専用の POSIX モジュールです。`jq` に依存せず、`minc-farm` を多層ストレージ管理に専念させます。

### 実装詳細
- **ストレージ参照のカプセル化 (`resolve_inspect_target`)**: `settings` を含むディレクトリパスは直接受理し、ID／名前解決・ベースイメージ確認 (`idir`)・`lowerdir` 取得 (`imagestack`) は `minc-farm` へ委譲することで `$MINCS_DIR` や `/etc/mincs.conf` の定義を一元化します。
- **安全な設定読込 (`load_settings_vars`)**: `$DIR/settings` を独立した `sh -s` サブシェルで読み込んでシングルクォート済みの `s_*` 変数群として返すため、旧形式や未クォートの設定ファイルで自身の `MINC_*` 環境が汚染されません。
- **稼働状態と静的設定の切り分け**: `kill -0 "$PID"` で生存確認し、`/proc/<PID>/cmdline`・`/proc/<PID>/status`（`VmRSS`）・`/proc/<PID>/stat`（`starttime` → 稼働時間）・`$DIR/ipv4` は `STATUS = RUNNING` のときのみ出力します（停止／チェックポイント時は `-` / `null`）。
- **純粋 POSIX JSON 出力**: `awk` による文字列エスケープ（`json_escape`）で単一オブジェクトおよび複数ターゲット配列の JSON 出力に対応します。

---

## 14. `libexec/minc-qmp` & `libexec/minc-mconsole` — マイクロ VM 制御クライアント

### 役割と提供機能
`libvirt`・`uml_mconsole`・Python 専用ランタイムに依存せず、QEMU（`minc-qmp`）および User-Mode Linux（`minc-mconsole`）を制御する純粋 POSIX シェル実装のデーモンレスクライアントです。

### 実装詳細
- **`libexec/minc-qmp`**:
  - `socat` 2-FIFO 非ブロッキングループ（`socat` 不在時は `python3` フォールバック）で QEMU の QMP Unix ソケットへ接続し、`qmp_capabilities` ハンドシェイク後に非同期イベント `{"event":...}` を読み飛ばして `{"return":...}` / `{"error":...}` を即時返却します。
  - `status`, `machine`, `stop`, `cont`, `quit`, `call`, `migrate-save` / `migrate-incoming`（`--mapped-ram` 対応）, `migrate-live`（`unix:` 移行前に `mapped-ram` を明示的に `false` リセット）, `wait-migrate`, `snapshot-blk`（`blockdev-snapshot-sync`）, `block-job-wait`（`query-block-jobs`）, `agent`（`agent.sock` 経由の `ermine-agent` 実行）を提供します。
- **`libexec/minc-mconsole`**:
  - `socat`（`python3` / `uml_mconsole` フォールバック）を用いて UML の `mconsole` ソケットへ `AF_UNIX` `SOCK_DGRAM` パケットを送信し、複数パケット応答を結合して返します。
  - `version`, `checkpoint <path> [--leave-running]`, `halt`, `cad` および任意の mconsole コマンドに対応し、ルートレス UML ハイバネーション C/R を支えます。

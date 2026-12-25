# MINCS フロントエンド CLI：設計と実装

> [アーキテクチャ概要](./DESIGN.md) へ戻る | [バックエンドモジュール (`libexec/`)](./backends.md) | [English Version](../frontends.md)

MINCS はユーザー向けのトップレベル POSIX シェルコマンド（`#!/bin/sh`）を 4 つ提供しています。各フロントエンドは CLI オプション解析とユーザーレベルのパス・デフォルト解決を担当し、カーネル寄りの実処理は `libexec/` 配下の単一責務ヘルパー群へ委譲します。

---

## 1. フロントエンド・バックエンド間のインターフェース設計

MINCS には常駐デーモンも RPC ソケットもありません。フロントエンドと `libexec/` バックエンドは 2 つの標準的な UNIX の仕組みで連携します。

1. **環境変数プロトコル (`MINC_*`)**:
   フロントエンドが設定値（`MINC_BASEDIR`, `MINC_TMPDIR`, `MINC_ROOTLESS`, `MINC_NETNS`, `MINC_MEM_LIMIT`, `MINC_DROPCAPS` 等）を `export` します。`exec` や `unshare` は Namespace 境界をまたいで環境変数をそのまま引き継ぐため、`minc` → `minc-exec` → `minc-core` → `minc-leash` へと自然に伝播し、最後に `minc-leash` の `wash "^MINC_"` がユーザーコマンド実行直前にすべて消去します。
2. **コンテナごとの作業ディレクトリ (`$MINC_TMPDIR`)**:
   実行時状態は `$MINC_TMPDIR` 内のプレーンテキストファイル（`settings`, `pid`, `utsname`, `ipv4`, `portmap`, `cgroup`, `resolv.conf`, `hosts`, `log`, `debug`, `run.sh`）として保存されるため、`cat` や `ls` だけでコンテナの状態をそのまま観察できます。

### フロントエンド共通の不変条件
- **`PATH` 補完**: 全フロントエンドの先頭で `/usr/sbin`・`/sbin` が `PATH` に無ければ末尾へ追加します（Debian 系ディストリビューションの非 root 環境でも `pivot_root`, `chroot`, `ip`, `nft` を見つけられるようにするため）。
- **終了コードの保持**: `EXIT` trap ハンドラでは最初に `_rc=$?` を退避し、クリーンアップ後に `return "$_rc"` することでコンテナの終了ステータスを上書きしないようにしています。
- **ルートレス subuid クリーンアップ (`rm_rf_safe`)**: `unshare --map-auto` 内で subuid 所有のファイルが生成されたディレクトリを削除する際、通常の `rm -rf` が失敗したら `unshare --user --map-root-user --map-auto rm -rf` へフォールバックします。

---

## 2. `minc` — コンテナ実行フロントエンド

**ファイル**: `minc`  
**役割**: 一時コンテナ、永続コンテナ、クロスアーキテクチャコンテナ、マイクロ VM コンテナを起動するメイン CLI です。

### 主な機能
- **自動ルートレス切替**: `[ "$(id -u)" -ne 0 ]` を検知すると自動的に `MINC_ROOTLESS=1`・`MINC_NOPRIV=1` を有効化し、`TMPDIR` のデフォルトを `${XDG_RUNTIME_DIR:-/tmp/mincs-$(id -u)}`（`0700`）に設定します。従来の `--nopriv DIR` も後方互換エイリアスとして維持しています。
- **柔軟な rootfs 指定 (`-r`)**:
  - ホスト上のディレクトリ（デフォルトは `/`）
  - `minc-farm` 管理下のイメージ UUID / タグ（自動的に `$MINCS_DIR/containers/<UUID>` へ新規コンテナを fork）
  - リモート `sshfs://[USER@]HOST[:PORT]/[PATH]`（`$MINC_TMPDIR/sshfs` へマウントし終了時にアンマウント）
- **コンテナ再利用 (`-t`, `-k`)**: 既存の一時ディレクトリ（`-k` で終了時保持）または既存の `minc-farm` コンテナ UUID / 名前を再利用できます。
- **隔離・実行制御オプション**:
  - マウント・FS: `-D/--direct`, `-b/--bind HOST[:CONT[:ro]]`, `--readonly`, `--usedev`, `--debugfs`, `-X/--X11`
  - 環境・実行: `-e/--env KEY[=VAL]`, `-w/--workdir DIR`, `--name UTSNAME`, `--user UID[:GID]`, `--nocaps CAPS`, `--no-new-privs`, `--pivot`, `-B/--background`
  - ネットワーク: `-n/--net [raw[,IF]|dens|pasta|slirp4netns]`, `-p/--port HOST:CONT[:proto]`, `--dns IP`
  - リソース・トレース: `-c/--cpu MASK`, `--mem-limit`, `--mem-swap`, `--mem-kmem`, `--cpu-shares`, `--cpu-quota`, `--pid-max`, `--ftrace SCRIPT`
  - クロスアーキテクチャ・マイクロ VM: `--cross/--arch ARCH`（`/proc/sys/fs/binfmt_misc/` から `qemu-*` を解決）、`--qemu`（`MINC_QEMU_FS=auto|virtiofs|blk|9p`）、`--um`、`--cpus N`（`--qemu`/`--um` のゲスト vCPU 数）

### 実行フロー
1. CLI オプションを解析し、`MINC_*` 環境変数へエクスポートします。
2. `$MINC_TMPDIR` を準備（一時 `mktemp -d`、`minc-farm fork`、または既存コンテナの `minc-farm dir`）し、終了時 `TRAPCMD` を登録します。
3. `libexec/minc-exec` を起動します：
   - **フォアグラウンド**: ラッパー側で `INT`/`QUIT` を無視し（`minc-exec` がコンテナ PID へ転送）、`"$MINCEXEC" "$@"` を実行します。
   - **バックグラウンド (`-B`)**: `setsid "$MINCEXEC" "$@"` で切り離し、標準出力を `$MINC_TMPDIR/log`、標準エラーを `$MINC_TMPDIR/debug` へ保存して、一時ディレクトリの後始末を `MINC_BACKGROUND` 経由で `minc-exec` 側へ委譲します。

---

## 3. `marten` — イメージ・コンテナ管理マネージャ

**ファイル**: `marten`  
**役割**: 多層イメージ、永続コンテナ、および実行中コンテナのライフサイクルを管理する高レベル CLI です。

### コマンド一覧

| コマンド | バックエンド / 仕組み | 概要 |
| :--- | :--- | :--- |
| `lc [-l\|--long] [-v\|--wide]` / `list` | `minc-farm lc` | コンテナ一覧を表示（`RUNNING`/`CHECKPOINTED`/`STOPPED`、`-v`/`--wide` で `IMAGE`, `IPV4`, `PORTS`, `CKPTS` 追加） |
| `li` / `images` | `minc-farm li` | イメージ一覧（ID、ディスク使用量、名前／タグ）を表示 |
| `inspect [--json] UUID [UUID...]` | `minc-appraiser` | コンテナの詳細メタデータと稼働状態を表示（人間向け整形または `--json`） |
| `pull [--arch ARCH] [--name NAME] [USER/]NAME[:TAG]` | `minc-smuggler` + `minc-farm import` | Docker Hub からネイティブ／異アーキテクチャの OCI / Docker v2 イメージを取得し各レイヤーを登録 |
| `import DIR\|ARCHIVE` | `minc-farm import` | ディレクトリまたは `docker save` アーカイブ（`manifest.json` / 旧 `repositories`）を取り込み |
| `commit UUID` | `minc-farm commit` | コンテナの OverlayFS `storage/` 差分を新規イメージレイヤーとして確定 |
| `rm UUID` | `minc-farm rm` | コンテナを削除（`rm_rf_safe` で subuid ファイルにも対応） |
| `rmi [-f] UUID` | `minc-farm rmi` | イメージを削除（`-f` で依存する子イメージ・コンテナも再帰的に強制削除） |
| `rename` / `renamei` / `tag` | `minc-farm dir\|idir` | コンテナ（`utsname`）またはイメージ（`name`）に重複不可の名前を付与 |
| `exec UUID [CMD...]` | `nsenter -t $PID -a` | 稼働中コンテナの全 Namespace に入ってコマンドを実行（ルートレス時は `--preserve-credentials`） |
| `stop UUID` | `kill -TERM` → `do_kill KILL` | コンテナを安全に停止（最大 5 秒待機後に SIGKILL） |
| `kill UUID [SIG]` | `cgroup.kill` または `kill` | シグナル送信（SIGKILL 時は Cgroup v2 `cgroup.kill` を優先して全プロセスを一括終了） |
| `logs [-f] [--debug] UUID` | `cat` / `tail -f` | バックグラウンドコンテナの `$DIR/log`（または `debug`）を表示・追跡 |
| `checkpoint [OPTS] UUID [NAME]` | `minc-porter checkpoint` | 稼働中の `-B` コンテナを CRIU（root）、UML（`--um`・ルートレス）、または QEMU（`--qemu`・ルートレス QMP + `blk` CoW）でチェックポイント（`--leave-running`, `--pre-dump`, `--export`, `--standalone`, `--list`, `--rm` 対応） |
| `restore [OPTS] [UUID [NAME]]` | `minc-porter restore` | チェックポイント済みコンテナを復元（CRIU / UML / QEMU 対応。`--import`, `--no-start`, `--name`, `--bind`, `--port`, `--net` 対応） |
| `migrate [OPTS] UUID [USER@]HOST [NAME]` | `minc-porter migrate` | 多重化 SSH 経由で稼働中コンテナを移行（CRIU および QEMU `blk` は既定 `--live`、UML・QEMU `virtiofs` は `--cold`。詳細は [migration.md](./migration.md)・[rootless-qemu-snapshot.md](./rootless-qemu-snapshot.md)・[rootless-um-snapshot.md](./rootless-um-snapshot.md)） |

### 実装のポイント
- **非特権レイヤー展開 (`extract_layer_tar`)**: 非 root 実行時は `unshare --user --map-root-user --map-auto tar -x` 内で tar を展開して所有権を subuid 領域へマップします。非特権 User Namespace が制限されている環境では `tar --no-same-owner` へフォールバックします。
- **Docker アーカイブ互換**: `import_docker()` はモダンな `manifest.json`（OCI `blobs/sha256/*` や `*/layer.tar` 形式）を優先判定し、旧来の `repositories`＋`<id>/json` 親リンク形式にも対応します。

---

## 4. `polecat` — 自己実行型アプリバンドラー

**ファイル**: `polecat`  
**役割**: 単一アプリケーションと、その実行時に実際に参照されたファイル・共有ライブラリだけを抽出し、持ち運び可能な SquashFS イメージまたは自己実行型シェルスクリプト（`polecat-out.sh`）を生成します。

### ビルドパイプライン
1. **作業環境とランタイム埋め込み（root・ルートレス両対応）**: 非 root 実行時は自動的にルートレス仮想 root モードへ切り替わり、ホスト側 OverlayFS マウントを行わず `$MINC_TMPDIR/storage/opt/libexec/` へ直接 `libexec/minc*` を配置します。`--arch`/`--cross` 指定時は `binfmt_misc` からクロス実行用インタプリタを解決します。
2. **スクリプトによるインストール（`-s SCRIPT` 指定時）**: ビルドスクリプトを読み込んで `install_command` をコンテナ内で実行後、ホストのロケール／プロキシ環境変数を正規化（`LC_ALL=C`、`TRAP_ENV`/`-e` 反映、`--keep-env` で無効化可）して `minc-trapper` でトレースします。`test_command()` が定義されていれば独立した `sh -eu` プロセスで `set -e` を保ったまま自動試験・`netstat`＋`/proc/<PID>/fd` スナップショット取得・停止を実行し、`RMDIRS` → `MKDIRS` の順でクリーンな空ディレクトリを準備します。
3. **依存ファイル・シェバング・ポート・FD 収集**: `minc-trapper` が失敗した `-1` 探索を除外しつつオープン済みファイル（相対／絶対ディレクトリシンボリックリンク解決、upperdir 二重コピー回避、`EXCLUDE_PATHS`/`--exclude` 除外対応）、`/proc/<PID>/fd` のファイル／パイプ、`netstat` による待受ポート／Unix ソケット、推移的 `#!` シェバングインタプリタ（`/usr/bin/env <cmd>` 含む）、アーキテクチャ非依存の ELF `NEEDED` ライブラリ（`readelf -d`）、`PT_INTERP` ローダを `$MINC_TMPDIR/storage/` へ収集し、OverlayFS ホワイトアウトや一時ソケットを除去します。
4. **パッケージング (`-f sh|squashfs|sfs|tgz`, `--comp <algo>`)**:
   - `tgz`: 最小 rootfs を `.tar.gz` 化。
   - `squashfs` / `sfs`: `mksquashfs` で SquashFS イメージ化（`auto` 時は `zstd` 対応環境なら `zstd` 優先、非対応時は `gzip`）。
   - `sh`（デフォルト）: SquashFS ペイロードの先頭に自己展開 POSIX シェルスタブを連結して実行権限を付与。

### 自己実行スタブの動作
実行時、生成された `.sh` は `minc` 互換の実行時オプション（`-b/--bind`, `-p/--port`, `-n/--net`, `-e/--env`, `-w/--workdir`, `-B/--background`, `--name`, `--dns`, `--user`, `--readonly`, `--no-new-privs`, `--nocaps`, `--arch`/`--cross`, `--info`, `-- <cmd-args>`）を解釈し、検出済みポート／FD メタデータを内蔵します。ホストと `POLECAT_ARCH` が異なる場合は `binfmt_misc` 経由の QEMU 実行を自動有効化し、`OFFS=$((TOTAL - SIZE))` で末尾の SquashFS オフセットを計算します：
- **root 実行時**: `mount -t squashfs -o ro,loop,offset=$OFFS "$SELF" "$MINC_BASEDIR"` でループバックマウントし、`minc-coat` 経由で `minc-exec` を起動します。
- **ルートレス実行時**: 自動的に `MINC_ROOTLESS=1` を設定し、`squashfuse -o offset=$OFFS` で FUSE マウント（終了時は `fusermount3 -u` / `fusermount -u`）、`squashfuse` が無い環境では `tail -c +$((OFFS + 1))`＋`unsquashfs` で一時展開して起動します（`-B` 時は終了時アンマウントを `MINC_BACKGROUND` に委譲）。

---

## 5. `ermine-breeder` — マイクロ VM イメージビルダー

**ファイル**: `ermine-breeder`（デフォルト設定は `ermine/defaults.conf`）  
**役割**: `minc --qemu` / `minc --um` で使用する最小ブート可能な Linux カーネル（`vmlinuz.<arch>`）と BusyBox initramfs（`initramfs.<arch>`）を `libexec/ermine/` にビルドします。

### コマンド
- `build`（デフォルト）: カーネル、BusyBox、任意のネットワークツール（`BUILD_NET=yes`）、任意のカーネルモジュール（`BUILD_MOD=yes`）をビルドし、MINCS を組み込んで `initramfs.<arch>` を生成。
- `clean` / `distclean`: `work/`（および `download/`・`libexec/ermine/`）を削除。
- `selfbuild [DIR] [OPTS]`: `debootstrap` で Debian ビルド環境（`flex`, `bison`, `libelf-dev`, `libssl-dev`, `curl`, `jq` を含む）を作成し、`minc` 内で `ermine-breeder build` を実行。
- `testrun [--arch ARCH] [--work DIR] [--net] [--cmdline STR]`: ビルド済み Ermine を `minc-moult` で直接起動して対話検証。

### 実装のポイント
- **デフォルト設定の外出し (`ermine/defaults.conf`)**: ユーザー設定（`ermine.config` または `--config FILE`）より先に読み込まれます。`LINUX_URL`, `BUSYBOX_URL`, `IPROUTE2_URL` を空文字のままにすると、`kernel.org/releases.json`（`jq`＋HTML フォールバック）、`busybox.net/downloads/`、`kernel.org/pub/linux/utils/net/iproute2/` から最新安定版 tarball を自動解決します。
- **クロスコンパイル自動検出と事前検証**: `resolve_cross_compile()` はホストとターゲットが一致すればネイティブビルドを選び、`arm` では `arm-linux-gnueabihf-` 優先（`gnueabi` フォールバック）、`loongarch` ではディストロ標準 `loongarch64-linux-gnu-` 優先（外部 tarball フォールバック）、異アーキテクチャホストからの `x86_64` クロスビルドにも対応します。`check_toolchain()` でダウンロード前にコンパイラの存在を検証します。
- **BusyBox 必須アプレットの明示有効化**: `build_busybox()` で静的リンク BusyBox をビルドし、`minc` に必要なアプレット群（`PIVOT_ROOT`, `SWITCH_ROOT`, `CHROOT`, `UNSHARE`, `NSENTER`, `SETPRIV`＋Capability、`CHPST`, `MOUNT`/`UMOUNT` フラグ、`MOUNTPOINT`, `FLOCK`, `TASKSET`, `SETSID`, `CTTYHACK`, `RESIZE`, `POWEROFF`）を明示的に `kconfigs_y` します。
- **`switch_root` ブートストラップ、`blk` モード、および `ermine-agent`**: `setup_rootfs()` が生成する `/init` が initramfs (`rootfs`) の中身を `tmpfs` へコピーして `/sbin/switch_root /newroot /sbin/init` を実行することでゲスト VM 内でも `pivot_root(2)` が正常動作します。起動後、`mincinit` が `/dev/virtio-ports/minc.agent` 上で `/usr/libexec/ermine-agent`（`ping`・チェックポイント前 `sync`・復元後 `hwclock -s`・`poweroff`）を起動し、`mincshell.sh` が共有方式（`hostfs` / `virtiofs` / `9p` / `blk` の `mount_blk()` による SquashFS ロア＋`ext4` アッパーのゲスト内 OverlayFS 合成）をマウントして `/mnt/run.sh` を実行します。QEMU カーネルでは `EXT4_FS`・`SQUASHFS`（`ZSTD`/`XZ`/`LZ4`）・`VIRTIO_BLK`・`VIRTIO_CONSOLE`・`VIRTIO_FS`・`RTC_HCTOSYS` を有効化し、UML（`--arch um`）ではカーネルツリーが対応していれば `CONFIG_SMP`（`CONFIG_NR_CPUS=min(nproc, 8)`）・`CONFIG_HIBERNATION`・`CONFIG_UML_CHECKPOINT` を有効化します。

---

## 6. bash 補完スクリプト

4 つのフロントエンド CLI（`minc`, `marten`, `polecat`, `ermine-breeder`）向けの自己完結型 bash-completion v2 スクリプトを `completions/` 配下に配置しています。オプション・サブコマンド・アーキテクチャに加え、イメージ名／コンテナ名（サブコマンドに応じた `running` / `checkpointed` 絞り込み）、チェックポイント名、`marten migrate` の SSH ホスト（`~/.ssh/config`, `~/.ssh/known_hosts`）を動的に補完します。

- `install.sh` はデフォルトで `$PREFIX/share/bash-completion/completions/` にこれらをインストールします（`--minimum` / `--no-completion` でスキップ可、`COMPLETION_DIR` で変更可）。
- リポジトリから直接実行する場合は、`source ./samples/completion/mincs.bash` で 4 コマンド分を一括読み込みできます。

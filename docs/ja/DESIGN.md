# MINCS 設計思想とアーキテクチャ

> **ドキュメント目次**
> - **アーキテクチャ概要**: `docs/ja/DESIGN.md`（本ドキュメント）
> - **フロントエンド CLI（`minc`, `marten`, `polecat`, `ermine-breeder`）**: [frontends.md](./frontends.md)
> - **バックエンドモジュール（`libexec/minc-*`, `libexec/ermine-ifup`）**: [backends.md](./backends.md)
> - **マイグレーション・SSH 設定ガイド (CRIU)**: [migration.md](./migration.md)
> - **ルートレス UML C/R ガイド (`--um`)**: [rootless-um-snapshot.md](./rootless-um-snapshot.md)
> - **ルートレス QEMU C/R & Live Migration ガイド (`--qemu`)**: [rootless-qemu-snapshot.md](./rootless-qemu-snapshot.md)
> - **English Version**: [../DESIGN.md](../DESIGN.md)

## 1. 概要と基本哲学

**MINCS (Minimum Container Shellscripts)** は、**純粋な POSIX 準拠シェルスクリプト (`#!/bin/sh`)** のみで書かれた、軽量なコンテナランタイム・イメージマネージャ・アプリケーションバンドラー・マイクロ VM ビルダーです。

常駐デーモンや大規模なビルドツールチェイン、巨大なランタイム依存を必要とする Go / C++ 製のモノリシックなコンテナエンジンとは異なり、MINCS は UNIX 哲学に従います。

1. **純粋な POSIX シェル (`#!/bin/sh`)**:
   MINCS のすべてのスクリプトは厳格な POSIX シェル（`dash`、BusyBox `ash` 等）を対象としています。Bash 独自拡張（配列、`[[ ... ]]`、プロセス置換、`echo -n` 等）を排除することで、最小構成の組み込み Linux や initramfs、BusyBox ベースのマイクロ VM（**Ermine**）上でもそのまま動作します。
2. **デーモンレスかつ高い透明性**:
   コンテナは標準コマンドラインツール（`unshare`, `mount`, `ip`, `nft`/`iptables`, `setpriv`, `nsenter`, `pivot_root`, `chroot`）で Linux カーネルのプリミティブを組み合わせて作られる通常のプロセスです。コンテナ起動のすべてのステップが人間にとって読みやすく、`--debug`（`set -x`）でステップごとに追跡できます。
3. **最小の依存フットプリント**:
   コアのコンテナ実行（`minc --minimum`）に必要なのは POSIX シェルと `util-linux`（または `setpriv` を有効にした BusyBox >= 1.25）だけです。外部の `libcap`（`capsh`）への依存はありません。
4. **組み合わせ可能なモジュラー設計**:
   フロントエンド CLI（`minc`, `marten`, `polecat`, `ermine-breeder`）が、単一責務のバックエンドヘルパー群（`libexec/`）へ各処理を委譲します。

---

## 2. アーキテクチャとコンポーネント構成

```text
+-----------------------------------------------------------------------+
|                         フロントエンド CLI                            |
|                                                                       |
|   minc                 marten               polecat    ermine-breeder |
|   (コンテナ実行)       (イメージ・コンテナ  (自己実行  (マイクロLinux |
|                         管理マネージャ)     バンドラー) VMビルダー)   |
+----+--------------------+--------------------+----------+-------------+
     |                    |                    |          |
     v                    v                    v          v
+-----------------------------------------------------------------------+
|                    コア バックエンド (libexec/)                       |
|                                                                       |
|  minc-exec     : ホスト側準備 (netns, cgroups, ftrace, unshare)       |
|  minc-core     : Namespace 内部構築 (mounts, /dev, /proc, /sys)       |
|  minc-coat     : OverlayFS / bind-mount ルートFS 管理                 |
|  minc-leash    : pivot_root/chroot と setpriv(1) による権限削減       |
|  minc-cage     : Cgroups (v1 / v2 / ルートレス委譲) リソース制限      |
|  minc-dens     : ブリッジ, veth, flock IPリース, nftables/iptables    |
|  minc-farm      : 多層イメージ・コンテナストレージ (/var/lib/mincs)   |
|  minc-appraiser : コンテナ詳細・稼働状態検査 (--json)                 |
|  minc-porter    : CRIU / UML / QEMU チェックポイント・移行エンジン    |
|  minc-smuggler : Docker Registry v2 / OCI マニフェスト・blob 取得     |
|  minc-trapper  : strace + ELF 解析による動的依存ファイル収集          |
|  minc-hunt     : ftrace / tracefs のコンテナ PID トレース設定         |
|  minc-moult    : QEMU / User-Mode Linux マイクロVM ランチャ           |
|  minc-qmp      : 純粋 POSIX QMP / ゲストエージェント制御クライアント  |
|  minc-mconsole : 純粋 POSIX UML mconsole 制御・C/R クライアント       |
+-----------------------------------------------------------------------+
```

### 2.1. `minc` とコンテナ実行パイプライン

`minc` によるコンテナ起動は、Namespace 境界をまたぐ 4 つの明確なステージで進行します。

1. **`minc`（CLI 解析と作業ディレクトリ準備）**:
   - オプションを解析し、`MINC_*` 環境変数としてエクスポートします。非 root 実行時は自動的にルートレスモード（`MINC_ROOTLESS=1`）を有効化します。
   - 一時作業ディレクトリ（`$MINC_TMPDIR`）を確保するか、`minc-farm` 経由で永続イメージ／コンテナのレイヤースタックを解決します。
   - 終了時のクリーンアップ trap（subuid ファイル対応の `rm_rf_safe`）を登録します（`-B` 指定時はバックグラウンド側へ委譲）。

2. **`libexec/minc-exec`（ホスト側リソース準備と Namespace エントリ）**:
   - ホスト側の Network Namespace（`ip netns`）、veth ペア、ブリッジ接続、DNAT ポートマッピングを `minc-dens` 経由で設定します（ルートレス時は `unshare -n`＋外部からの `pasta` / `slirp4netns` PID アタッチ）。
   - CPU アフィニティ（`taskset`）および Cgroups リソース制限（`minc-cage`、ルートレス Cgroup v2 委譲含む）を適用します。
   - `unshare -iumpf -C`（ルートレス時はデフォルトで keep-id の `--map-current-user --keep-caps`、`--user 0` や別 UID 指定時は `--map-root-user --map-auto` または `-r`）で新しい Namespace を作成し、`minc-core` を起動します。

3. **`libexec/minc-core`（コンテナ内部ワールドの構築）**:
   - `/proc` を再マウントする**前**に `/proc/self/stat` からホスト側 PID を取得し `$MINC_TMPDIR/pid` に記録します。
   - ホスト名（UTS）を設定し、`mount --make-rprivate /` でマウント伝搬を隔離します。
   - `minc-coat` で OverlayFS（ルートレス時は Linux 5.11+ `userxattr`、または `fuse-overlayfs` で keep-id 時は `squash_to_uid/gid,nosuid`・仮想 root 時は `squash_to_root,nosuid`、`-D` 時は bind）をマウントします。
   - 合成 `/dev`（`mode=0755,nosuid` の `tmpfs`、基本デバイス、`/dev/shm`、`/dev/fd`、専用 `devpts`）、新しい `/proc`（`/proc/sys` 等の ro 化・`/proc/kcore` 等のマスク）、`/sys`、ユーザー指定の `--bind[:ro]`、専用 `/tmp` を構築します。
   - `--qemu` / `--um` 指定時は `minc-moult` へ制御を渡し、VirtIO-FS（`virtiofsd`）、VirtIO-blk（`MINC_QEMU_FS=blk`：SquashFS ロア＋スパース `ext4`-in-`qcow2` アッパー）、VirtIO 9p、または UML `hostfs` 経由で Ermine マイクロ VM を起動します。

4. **`libexec/minc-leash`（ルート切替・権限削減・プロセス実行）**:
   - ルート切替前にホスト側 ftrace PID フィルタ（`minc-hunt`）を設定します。
   - `pivot_root`＋`umount -n -l /.orig` でホストのルートツリーを完全に切り離します（initramfs 上やホスト側 `strace` 実行時は `chroot` へフォールバック）。`--readonly` 指定時はここで `/` を read-only 再マウントします。
   - `setpriv(1)`（BusyBox 上の `--user` は `chpst -u` と併用）で `sys_chroot` および `--nocaps` 指定の Capability 削除、`--user` UID/GID 切替、`--no-new-privs` を適用します。
   - 内部変数 `MINC_*`（および `-X` 未指定時の `DISPLAY`/`XAUTHORITY`）を消去し、`-e/--env` を反映して対象コマンドを `exec` します。

---

### 2.2. `marten`, `minc-farm`, `minc-smuggler`（イメージ・レイヤー管理）

MINCS は `$MINCS_DIR`（root 時は `/var/lib/mincs`、非 root 時は `~/.local/share/mincs`）配下にファイルシステム透過な多層イメージストアを実装しています。

- **イメージ (`$MINCS_DIR/images/<UUID>/`)**:
  - `root/`: イメージレイヤーの読み取り専用ディレクトリ本体。
  - `baseid`: 依存する親レイヤーの UUID（任意）。
  - `name`: 人間が読みやすいタグ／名前（任意）。
- **コンテナ (`$MINCS_DIR/containers/<UUID>/`)**:
  - `baseid`: ベースイメージの UUID。
  - `storage/`: コンテナ内の変更を記録する OverlayFS の upperdir。
  - `work/`: OverlayFS の workdir。
  - `root/`: OverlayFS のマージ済みマウントポイント。
  - `utsname`, `pid`, `cgroup`, `settings`, `log` 等: ランタイムメタデータ。
  - `checkpoints/<NAME>/`: `minc-porter` が管理するチェックポイント群（`criu/`、`uml/vmstate.img`、または `qemu/vmstate.{bin,zst}` + `qemu/disk.qcow2`）、`meta`、任意の `ext-mounts`・`storage/`・`log` スナップショット。

多層イメージからコンテナを起動すると、`minc-farm imagestack <ID>` が `baseid` を再帰的に辿り、OverlayFS 用のコロン区切り `lowerdir` スタック（`layerN:...:layer0`）を生成します。`marten commit` はコンテナの `storage/` ディレクトリを `baseid` 付きの新規イメージレイヤーとして取り込むだけで実現されています。

`minc-smuggler` は `curl` と `jq` のみで Docker Hub Registry HTTP API v2 と通信し、シングルアーキテクチャおよびマルチアーキテクチャ OCI Image Index / Docker Manifest List をホストアーキテクチャへ解決してダウンロードします。

---

### 2.3. `polecat` と `minc-trapper`（自己実行型アプリバンドラー）

`polecat` はアプリケーションと実行に必要な最小限の依存ファイル群を、単一の自己実行型シェル＋SquashFS ファイル（`polecat-out.sh`）にパッケージ化します。

1. `minc-trapper` がコンテナ内で `strace -f -q -e trace=file` を使って対象コマンドを実行し、アクセスされた全ファイルを記録します。
2. アクセスファイル、シンボリックリンク先、`objdump -p` による `NEEDED` 共有ライブラリ（`ldconfig -p` で解決）、`readelf -l` による ELF 動的ローダ（`PT_INTERP`）をコンテナの `storage/` へ収集します。
3. `polecat` が `libexec/minc*` を `/opt/libexec` に埋め込んで `mksquashfs` でパックし、実行時に SquashFS をマウント（root 時は `mount -o loop,offset=`、ルートレス時は `squashfuse` / `unsquashfs`）して `minc-exec` を起動する POSIX シェルスタブを先頭に付与します。

---

### 2.4. `ermine` と `ermine-breeder`（マイクロ VM ハイパーバイザコンテナ）

より強い隔離、異カーネル検証、または **ルートレス・CRIU レスのチェックポイント／リストアおよびライブマイグレーション** が必要な場合（`minc --qemu` / `minc --um`）、`minc-moult` が **Ermine**（`ermine-breeder` が `ermine/defaults.conf` に基づいてアップストリーム Linux カーネルと BusyBox からビルドする最小 initramfs イメージ）を起動します。

- 通常のホスト共有モード（`virtiofs` / `9p` / UML `hostfs`）では、ホスト側で OverlayFS ルートと `$MINC_TMPDIR/run.sh` を準備し、QEMU は `virtiofsd --migration-mode=find-paths`（または VirtIO 9p）、UML は `hostfs` 経由で `$MINC_TMPDIR` をゲストへ共有します。
- `MINC_QEMU_FS=blk` モードでは、`minc-moult` が読み取り専用イメージ層を非特権 SquashFS（`/dev/vdb..`）へキャッシュし、スパース `ext4`-in-`qcow2` アッパーディスク（`/dev/vda`）を作成して、Ermine の `mincshell.sh`（`mount_blk()`）がゲスト内 OverlayFS で合成します。これにより unlinked オープン FD 保持、瞬時 CoW スナップショット（`blockdev-snapshot-sync`）、およびルートレス Live Pre-Copy Migration（`marten migrate --live`）が実現されます。
- 起動時、Ermine の `/init` が initramfs (`rootfs`) の中身を `tmpfs` へ移して BusyBox `switch_root(8)` で切り替えることでゲスト内でも `pivot_root(2)` を利用可能にし、`mincinit` が `virtio-serial`（`minc.agent`）上の `/usr/libexec/ermine-agent`（チェックポイント前 `sync`・リストア後 `hwclock -s`）を起動したうえで、`mincshell.sh` が `minc -r /mnt/root -D` を実行します。

---

## 3. モダン化方針とコーディング規約

現代の Linux 環境および組み込み環境の両方で高い保守性・可搬性を維持するため、以下を規約としています（詳細は [AGENTS.md](../../AGENTS.md) 参照）。

1. **厳格な POSIX シェル準拠とスタイル統一**:
   - 全スクリプトが `shellcheck -s sh` と `sh -n`（`dash`）を通過すること（`test.d/04_features/00_posix_syntax.sh` で自動検証）。
   - 全実行スクリプトで `set -eu` を有効化し、任意変数は `${VAR:-}` でガードする。
   - 2 スペースインデント、`[ ... ]` 統一、`$(...)`、`printf`、`command -v`、変数展開のクォートを徹底する。
   - **教育的コメントの維持**: Linux コンテナの内部構造を学ぶ教材として、カーネルプリミティブの意図を `#` コメントで明記し、`--debug`（`set -x`）で手順が追える `:;: 'Step description' ;:` マーカーを保持する。

2. **モダン Linux カーネル・ユーザースペース互換**:
   - **Cgroups v1 & v2（root / ルートレス両対応）**: `minc-cage` が `/sys/fs/cgroup/cgroup.controllers` と `/proc/self/cgroup` 委譲パスを自動検出。
   - **`iproute2` & `nftables`**: `minc-dens` は `nft`（`table ip mincs`）と `ip link type bridge`、`flock` IP リースを優先しつつ `iptables` / `brctl` フォールバックを維持。ルートレス時は `pasta` / `slirp4netns` を使用。
   - **ルートレスコンテナ**: 非 root 実行時はデフォルトで実行ユーザーの UID/GID を維持する keep-id モード（`unshare --map-current-user --keep-caps`＋`setpriv --ambient-caps=-all`）、`--user 0` 指定時は仮想 root（`--map-root-user --map-auto`）を使用。Linux 5.11+ `userxattr` OverlayFS（`fuse-overlayfs` フォールバック）、XDG ストレージ（`~/.local/share/mincs`）、ルートレス `polecat` を自動有効化。
   - **`setpriv(1)` による権限制御統一**: `util-linux`・BusyBox 双方で利用可能な `setpriv`（BusyBox 上の `--user` は `chpst` 併用）に一本化し、外部 `libcap`/`capsh` 依存を廃止。
   - **マイクロ VM モダン化とルートレス C/R**: アップストリーム Linux（UML 含む）・BusyBox `setpriv`・`switch_root`・`virtiofs`（`--migration-mode=find-paths`）・`MINC_QEMU_FS=blk`（ルートレス SquashFS + `ext4`-in-`qcow2`）・`ermine-agent`（`virtio-serial`）・`minc-qmp` / `minc-mconsole` によるルートレス C/R およびライブ Pre-Copy マイグレーションに対応。

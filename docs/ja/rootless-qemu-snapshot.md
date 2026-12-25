# MINCS ルートレス・CRIU レス Checkpoint/Restore & Live Migration ガイド（QEMU `--qemu`）

> **ナビゲーション**: [README](../../README.md) | [設計思想・アーキテクチャ](./DESIGN.md) | [ルートレス UML C/R ガイド](./rootless-um-snapshot.md) | [CRIU マイグレーションガイド](./migration.md) | [English Version](../rootless-qemu-snapshot.md)

このドキュメントでは、QEMU 標準の QMP マイグレーション機構・KVM ダーティページ追跡・Ermine マイクロ VM を使い、**`sudo` なし・`criu` なし・カーネル無改造**で `--qemu` コンテナのチェックポイント、スナップショット、分岐クローン、および **ルートレス Live Pre-Copy Migration** を実行する方法を解説します。

---

## 1. 概要と `--um` / CRIU との比較

| 機能・特徴 | CRIU (`minc`) | UML (`minc --um`) | QEMU (`minc --qemu`) |
| :--- | :---: | :---: | :---: |
| **ルートレス実行（`sudo` 不要）** | 不可 | 可 | **可** |
| **CRIU 不要** | 不可 | 可 | **可** |
| **無改造の標準カーネルで動作** | 可 | 不可（`topic/um-hibernation-*` 必要） | **可** |
| **Live Pre-Copy Migration (`--live`)** | 可（`CONFIG_MEM_SOFT_DIRTY` 要） | Cold のみ（Phase 1） | **可（`MINC_QEMU_FS=blk`、ダウンタイム ~10 ms）** |
| **rootfs 上の unlinked オープン FD** | 可 | 可（`hostfs` `.minc-orphan`） | **可（`MINC_QEMU_FS=blk`）** / 不可（`virtiofs`） |
| **異アーキテクチャ C/R** | 不可 | 不可 | **可（`--qemu --arch arm64` 等）** |
| **スナップショットサイズ（256M VM）** | 数 MiB | 約 3〜4 MiB | 約 20〜48 MiB（`tar -S` / `zstd`） |

---

## 2. 前提条件とセットアップ

1. **ホスト側ツール（一般ユーザ権限で動作）**:
   - `qemu-system-x86_64`（または対象アーキテクチャの QEMU。`/dev/kvm` があると高速、無くても TCG で動作）
   - `socat`（推奨：`libexec/minc-qmp` で使用）または `python3`、および `jq`
   - `virtiofs` モード（既定）：`virtiofsd >= 1.13` および `QEMU >= 10.0`
   - `blk` モード（`MINC_QEMU_FS=blk`：unlinked FD・CoW スナップショット・ライブ移行に推奨）：`mksquashfs`, `mke2fs` (`e2fsprogs`), `qemu-img`
   - 任意：`zstd`（`MINC_QEMU_CKPT_FORMAT=zstd` 圧縮保存時）
2. **Ermine QEMU イメージのビルド（`libexec/ermine/vmlinuz.x86_64` と `initramfs.x86_64`）**:
   ```sh
   ./ermine-breeder --arch x86_64
   ```
   `ermine-breeder` が自動的に `EXT4_FS` / `SQUASHFS` / `VIRTIO_BLK` / `VIRTIO_CONSOLE` / `VIRTIO_FS` / `RTC_HCTOSYS`、`minc.fs=blk` ブート経路、およびチェックポイント前の `sync`・リストア後の `hwclock -s` 時刻同期を行う軽量 `virtio-serial` エージェント（`ermine-agent`）を組み込みます。

---

## 3. ストレージモード（`MINC_QEMU_FS`）

| モード | 仕組み | 利点 | 注意点 |
| :--- | :--- | :--- | :--- |
| **`auto` / `virtiofs`**（既定） | `virtiofsd --migration-mode=find-paths` でホスト側 OverlayFS を共有 | 変換不要、`-b` バインドマウントや `marten commit` と完全互換 | コンテナ rootfs 上の unlinked オープン FD はリストア時に `-EIO` で失敗。ライブ移行時は自動で `--cold` へフォールバック |
| **`blk`**（`MINC_QEMU_FS=blk`） | `marten` イメージ層をルートレス SquashFS (`/dev/vdb..`) にキャッシュし、書込層をスパース `ext4` 内蔵 `qcow2` (`/dev/vda`) にしてゲスト内で OverlayFS 構成 | **完全な C/R 互換**（unlinked FD・POSIX ロック・全 QEMU バージョン対応）、`blockdev-snapshot-sync` による瞬時 CoW スナップショット・分岐クローン、**真の Live Pre-Copy 移行（~10 ms 停止）** | 明示イメージ（`-r <image\|dir>`）および `mksquashfs` + `mke2fs` + `qemu-img` が必要 |
| **`9p`** | 従来の VirtIO 9p | `virtiofsd` 不在時のフォールバック | QEMU の仕様上マイグレーション不可 |

---

## 4. 実践サンプル

### 4.1 基本的なチェックポイント＆リストア（`virtiofs` モード）

```sh
marten pull alpine

# バックグラウンドでルートレス QEMU コンテナを起動
minc --qemu -r alpine -B --name qapp --mem-limit 256M --cpus 1 sh -c '
  i=0
  while true; do
    i=$((i + 1))
    echo "TICK=$i"
    sleep 1
  done
'

# 無停止スナップショット（QMP stop -> migrate -> cont）
marten checkpoint --leave-running qapp snap1

# 停止チェックポイントとメタデータ確認
marten checkpoint qapp
marten lc -v
marten inspect --json qapp | jq '{name, status, checkpoints}'

# リストア（sudo 不要・CRIU 不要。ermine-agent が hwclock -s で時刻を自動同期）
marten restore qapp
marten logs qapp
```

### 4.2 unlinked オープン FD・CoW ロールバック・分岐クローン（`MINC_QEMU_FS=blk`）

```sh
# virtio-blk モードで起動（SquashFS ロア + スパース ext4 qcow2 アッパー）
MINC_QEMU_FS=blk minc --qemu -r alpine -B --name blkapp --mem-limit 256M --cpus 1 sh -c '
  echo "V1" > /var/state.txt
  echo "UNLINKED_OK" > /tmp_unl
  exec 4</tmp_unl
  rm -f /tmp_unl
  i=0
  while true; do
    i=$((i + 1))
    [ "$i" -eq 5 ] && echo "V2" > /var/state.txt
    echo "TICK=$i STATE=$(cat /var/state.txt) UNL=$(cat /proc/self/fd/4)"
    sleep 1
  done
'

# QMP blockdev-snapshot-sync による瞬時 CoW スナップショット＋単体アーカイブ出力
marten checkpoint --leave-running --export /tmp/blkapp-v1.tar.gz --standalone blkapp v1

# 元コンテナを動かしたまま、独立した分岐クローンを同時起動
marten restore --import /tmp/blkapp-v1.tar.gz --name blkclone

# 元コンテナを v1 時点へロールバック
marten kill blkapp
marten restore blkapp v1
```

### 4.3 ポート再バインド付きルートレス Live Pre-Copy Migration（`marten migrate --live`）

`MINC_QEMU_FS=blk` モードでは、`marten migrate --live` が **SSH 接続 1 本（`ssh -L` Unix ソケット転送）** 上で QEMU 内蔵 NBD `drive-mirror`（ライブディスク同期）＋ KVM ダーティページ Pre-Copy RAM 移行を実行します（**`--remote-sudo` 不要・CRIU 不要**）。

```sh
# ホストポート 18080 で待ち受けるコンテナを起動
MINC_QEMU_FS=blk minc --qemu -r alpine -B --name web --mem-limit 256M --cpus 1 -p 18080:8080 \
  sh -c 'while true; do printf "HTTP/1.0 200 OK\r\n\r\nhello\n" | nc -l -p 8080; done'

# 別ホスト（または別ユーザ）へポート 18081 に再バインドしながらライブ移行
# ※ 異種 CPU 間で移行する場合は起動時に MINC_QEMU_CPU=x86_64-v2 を指定
marten migrate --live -p 18081:8080 web user@host-b
# Migrated web -> user@host-b:<uuid> (mode=live, backend=qemu, total=818ms, downtime=11ms)
```

---

## 5. アーキテクチャ補足と環境変数

- **ソケット配置**: `${XDG_RUNTIME_DIR:-/tmp}/mincs-vm-XXXXXX/` 配下へ短いパスで `qmp.sock` / `vfs.sock` / `agent.sock` / `mig.sock` / `nbd.sock` を作成し、`$CDIR/vm.sockdir` へ記録することで 64 文字 UUID パスの `SUN_LEN`（108 バイト）超過を回避します。
- **QMP クライアント（`libexec/minc-qmp`）**: `socat` の 2-FIFO 非ブロッキング実装（`python3` フォールバック）＋ `jq`（`sed` フォールバック）による純粋 POSIX `#!/bin/sh` 実装で、固定 `sleep` なしで応答を即時検知します。
- **ゲストエージェント（`ermine-agent`）**: `virtio-serial`（`name=minc.agent`）上で `ping` / `sync`（チェックポイント前） / `hwclock`（リストア・ライブ移行後） / `poweroff` を処理します。
- **主な環境変数**:
  - `MINC_QEMU_FS=auto|virtiofs|blk|9p`: QEMU ストレージバックエンド切替。
  - `MINC_QEMU_CKPT_FORMAT=mapped-ram|zstd`: スパース `mapped-ram`（`vmstate.bin`・既定・最速）または `zstd`（`vmstate.zst`・省容量）。
  - `MINC_QEMU_DISK_SIZE=1G`: `blk` モード時のスパース `ext4`-in-`qcow2` ディスク仮想容量。
  - `MINC_QEMU_CPU=x86_64-v2`: 異種 CPU ホスト間のライブ移行向けに `-cpu host` をポータブル CPU モデルへ上書き。

# MINCS の QEMU (`--qemu`) によるルートレス・CRIU レス Checkpoint/Restore & Live Migration ガイド

> **ナビゲーション**: [README](../../README.md) | [アーキテクチャ](./DESIGN.md) | [フロントエンド CLI](./frontends.md) | [バックエンドモジュール](./backends.md) | [ルートレス UML C/R ガイド](./rootless-um-snapshot.md) | [CRIU マイグレーションガイド](./migration.md) | [English Version](../rootless-qemu-snapshot.md)

本ドキュメントは、MINCS の QEMU/KVM マイクロ VM バックエンド（`minc --qemu`）を用いて、**`sudo` なし・CRIU なし・無改造アップストリームカーネル**でコンテナのチェックポイント／リストア、Copy-on-Write (CoW) スナップショット、分岐クローン、および **Live Pre-Copy Migration（ライブマイグレーション）** を実行するための**実践ガイド（サンプル付き）**および**内部動作リファレンス**です。

---

## 1. 概要と MINCS 各 C/R バックエンド比較

MINCS は同一の `marten checkpoint` / `restore` / `migrate` CLI の裏側で 3 つのチェックポイント／リストア方式をサポートしています。

| 機能・要件 | ネイティブ CRIU (`minc`) | UML (`minc --um`) | QEMU `virtiofs` (`minc --qemu`) | QEMU `blk` (`MINC_QEMU_FS=blk minc --qemu`) |
| :--- | :---: | :---: | :---: | :---: |
| **ルートレス実行（`sudo` 不要）** | 不可 | 可 | **可** | **可** |
| **CRIU 不要** | 不可 | 可 | **可** | **可** |
| **無改造アップストリームカーネル** | 可 | 不可（`topic/um-hibernation-smp` 必須） | **可** | **可** |
| **Live Pre-Copy Migration (`--live`)** | 可（`CONFIG_MEM_SOFT_DIRTY`） | コールドのみ | コールドへ自動フォールバック | **可（NBD `drive-mirror` + KVM Pre-Copy、停止約 10 ms）** |
| **rootfs 上の unlinked オープン FD** | 可 | 可（`hostfs` `.minc-orphan`） | 不可（`virtiofsd` `-EIO`） | **可（ゲスト内 ext4 OverlayFS）** |
| **瞬時 CoW スナップショット・分岐クローン** | `storage/` コピー | `storage/` コピー | `storage/` コピー | **可（`blockdev-snapshot-sync` + `qcow2` バッキング）** |
| **異アーキテクチャ C/R** | 不可 | 不可 | **可（`--qemu --arch arm64` 等）** | **可（`--qemu --arch arm64` 等）** |
| **ホスト `-b` バインドマウント** | 可 | 可 | 可 | `blk` rootfs 内には未マウント |
| **スナップショット容量（256M アイドル時）** | 数 MiB | 約 3〜4 MiB | 約 20〜48 MiB（`tar -S` / `zstd`） | 約 20〜50 MiB（`vmstate` + スパース `disk.qcow2`） |

**`virtiofs` と `blk` の使い分け:**
- **`virtiofs`**（既定、`MINC_QEMU_FS=auto`）: 変換不要でホスト OverlayFS をそのまま共有でき、`-b` ホストバインドマウントや `marten commit` と高い互換性を持ちます。unlinked オープン FD を使わないワークロードのコールド C/R に適しています。
- **`blk`**（`MINC_QEMU_FS=blk`）: **完全な POSIX C/R 互換性**（unlinked オープン FD・POSIX ロック・旧 QEMU 環境）、**瞬時 CoW スナップショット／タイムトラベルロールバック／並列分岐クローン**、そして**本格的なルートレス Live Pre-Copy Migration（`marten migrate --live`）** が必要な場合に推奨します。

---

## 2. クイックスタート＆実践使い方ガイド

### 2.1 前提条件とセットアップ

1. **ホスト側ツール（すべて非特権で動作 — `sudo` 不要・`criu` 不要）**:
   - `qemu-system-x86_64`（クロスアーキ時は `qemu-system-aarch64` 等）。KVM 高速実行のため `/dev/kvm` の読み書き権限（通常は `kvm` グループ所属）を強く推奨します（無い場合は TCG へ自動フォールバック）。
   - `socat`（純粋 POSIX 非同期 `libexec/minc-qmp` 用・推奨）または `python3`、および `jq`（QMP/JSON 解析高速化）。
   - 既定の **`virtiofs`** モード利用時: `virtiofsd >= 1.13` および `QEMU >= 10.0`（`virtiofsd --migration-mode=find-paths` に必要）。
   - **`blk`** モード（`MINC_QEMU_FS=blk`）利用時: `mksquashfs`（`squashfs-tools`）、`mke2fs`（`e2fsprogs`）、`qemu-img`（`qemu-utils`）。
   - 任意: `zstd`（`MINC_QEMU_CKPT_FORMAT=zstd` 圧縮スナップショット用）、`openssh-client` / `openssh-server`（および任意の `rsync`、SSH マイグレーション用）。
2. **Ermine QEMU マイクロ VM イメージのビルド（`libexec/ermine/vmlinuz.<arch>` & `initramfs.<arch>`）**:
   ```sh
   ./ermine-breeder --arch x86_64
   ```
   `ermine-breeder` はアップストリーム標準 Linux カーネルと BusyBox initramfs を以下の構成で自動ビルドします：
   - `CONFIG_EXT4_FS=y`, `CONFIG_SQUASHFS=y`（+ `ZSTD`/`XZ`/`LZ4`）, `CONFIG_OVERLAY_FS=y`, `CONFIG_VIRTIO_BLK=y`, `CONFIG_VIRTIO_FS=y`, `CONFIG_VIRTIO_CONSOLE=y`, `CONFIG_RTC_CLASS=y`, `CONFIG_RTC_DRV_CMOS=y`, `CONFIG_RTC_HCTOSYS=y`
   - `mincshell.sh` の `minc.fs=virtiofs` / `minc.fs=blk` / `minc.fs=9p` 起動対応
   - `virtio-serial`（`name=minc.agent`）上で待機する軽量ゲストエージェント `/usr/libexec/ermine-agent`（チェックポイント前 `sync`・リストア後 `hwclock -s`）
3. **対象コンテナの条件**:
   - `--qemu` とバックグラウンドモード（`-B` / `--background`）で起動されていること
   - 永続コンテナディレクトリを持つこと（`marten` イメージ `-r <image>`、または `-k` / `-t <dir>`）
   - `MINC_QEMU_FS=blk` モードでは、読み取り専用ロア層を SquashFS 化するため明示的な `-r <image|dir>` 指定が必要です。

> **ヒント（`--mem-limit` と `--cpus`）**: `--mem-limit 256M` はホスト Cgroup v2 委譲なしで QEMU のゲスト RAM（`-m 256M`、最小 `128M`、既定 `2G`）を直接指定します。メモリ容量を絞るほどチェックポイントサイズと移行時間が短縮されます。

---

### 2.2 例 1: 基本のルートレス Checkpoint & Restore（`virtiofs` モード）

```sh
# 1. ベースイメージを取得（未取得の場合）
marten pull alpine

# 2. ルートレス QEMU コンテナをバックグラウンド起動（既定 MINC_QEMU_FS=auto -> virtiofs）
minc --qemu -r alpine -B --name qapp --mem-limit 256M --cpus 1 sh -c '
  echo "STATE_OK" > /var/data.txt
  exec 3</var/data.txt
  i=0
  while true; do
    i=$((i + 1))
    echo "TICK=$i FD3=$(cat /proc/self/fd/3)"
    sleep 1
  done
'

# 3. 稼働ログを確認
sleep 3
marten logs qapp
# TICK=1 FD3=STATE_OK
# TICK=2 FD3=STATE_OK

# 4. 稼働したまま名前付きスナップショットを取得
marten checkpoint --leave-running qapp snap1
# Checkpointed qapp (snap1, backend=qemu)

# 5. 停止チェックポイント（既定のスパース mapped-ram 形式）
marten checkpoint qapp
# Checkpointed qapp (default, backend=qemu)

# 6. 状態とチェックポイント一覧を確認
marten lc -v
# ID            PID   STATUS        NAME  IMAGE   IPV4  PORTS  CKPTS
# e41481bf37d0  -     CHECKPOINTED  qapp  alpine  -     -      2

marten inspect --json qapp | jq '{name, status, checkpoints}'
# {
#   "name": "qapp",
#   "status": "CHECKPOINTED",
#   "checkpoints": [
#     { "name": "default", "backend": "qemu", "mode": "stopped", ... },
#     { "name": "snap1",   "backend": "qemu", "mode": "running", ... }
#   ]
# }

# 7. リストア（sudo 不要・CRIU 不要。ermine-agent が hwclock -s でゲスト時刻を再同期）
marten restore qapp
# Restored qapp (default, backend=qemu) pid=...

sleep 3
marten logs qapp
# TICK=1 FD3=STATE_OK
# TICK=2 FD3=STATE_OK
# TICK=3 FD3=STATE_OK
# TICK=4 FD3=STATE_OK
```

スパース `mapped-ram`（`vmstate.bin`）の代わりに省容量な zstd 圧縮形式を使いたい場合は `MINC_QEMU_CKPT_FORMAT=zstd` を指定します：

```sh
MINC_QEMU_CKPT_FORMAT=zstd marten checkpoint qapp compact1
```

---

### 2.3 例 2: unlinked オープン FD・CoW スナップショット・ロールバック・並列分岐クローン（`MINC_QEMU_FS=blk`）

`blk` モードではコンテナの rootfs が完全にゲスト側 VirtIO ブロックデバイス（SquashFS ロア層＋ext4-in-qcow2 アッパー層）内に閉じるため、unlinked オープン FD が完全に保持され、`blockdev-snapshot-sync` による瞬時 CoW スナップショットや同一スナップショットからの並列分岐クローンが可能です。

```sh
# 1. unlinked オープン FD と状態変化ファイルを持つコンテナを blk モードで起動
MINC_QEMU_FS=blk minc --qemu -r alpine -B --name blkapp --mem-limit 256M --cpus 1 sh -c '
  echo "V1" > /var/state.txt
  echo "UNLINKED_OK" > /var/unl.txt
  exec 4</var/unl.txt
  rm -f /var/unl.txt
  i=0
  while true; do
    i=$((i + 1))
    [ "$i" -eq 6 ] && echo "V2" > /var/state.txt
    echo "TICK=$i STATE=$(cat /var/state.txt) UNL=$(cat /proc/self/fd/4)"
    sleep 1
  done
'

# 2. STATE=V1 のタイミングで瞬時ライブ CoW スナップショット取得＋単体アーカイブ出力
sleep 3
marten checkpoint --leave-running \
  --export /tmp/blkapp-v1.tar.gz --standalone \
  blkapp v1

# 3. 元コンテナが TICK=6 を通過して V2 へ進むのを待つ
sleep 5
marten logs blkapp | tail -n 2
# TICK=7 STATE=V2 UNL=UNLINKED_OK

# 4. v1 アーカイブから独立した分岐クローンを元コンテナと同時並行で起動！
#    元コンテナは V2 で走り続け、blkclone は V1 時点かつ FD 4 (UNLINKED_OK) 保持のまま再開します。
marten restore --import /tmp/blkapp-v1.tar.gz --name blkclone
sleep 2
marten logs blkclone | tail -n 2
# TICK=4 STATE=V1 UNL=UNLINKED_OK

# 5. クローンを停止し、必要なら元コンテナも v1 時点へタイムトラベルロールバック
marten kill blkclone
marten kill blkapp
marten restore blkapp v1
```

---

### 2.4 例 3: ポート再バインド (`-p`) 付きステートフル TCP サーバーとコールド SSH 移行

ルートレス QEMU は SLIRP user-mode ネットワーク（`-netdev user,hostfwd=...`）を使用し、ホストポートの割り当てが VM 外側で管理されるため、リストア時やコールド移行時に任意のホストポートへ自在に再バインドできます。

```sh
# 1. コンテナ内 8080 番をホスト 18080 番で公開するステートフル TCP カウンターを起動
MINC_QEMU_FS=blk minc --qemu -r alpine -B --name websrv --mem-limit 256M --cpus 1 \
  -p 18080:8080 sh -c '
  n=0
  while true; do
    n=$((n + 1))
    printf "HTTP/1.0 200 OK\r\n\r\nREQ=%d\n" "$n" | nc -l -p 8080 > /dev/null 2>&1
  done
'

# 2. ポート 18080 で 1 回目のリクエスト
nc 127.0.0.1 18080
# HTTP/1.0 200 OK
# REQ=1

# 3. チェックポイントし、別ホストポート 18081 へ再バインドしてリストア
marten checkpoint websrv
marten restore -p 18081:8080 websrv
nc 127.0.0.1 18081
# HTTP/1.0 200 OK
# REQ=2

# 4. 別ホストへルートレス SSH コールド移行（--remote-sudo 不要）
marten migrate --cold -p 18082:8080 \
  --remote-marten ~/.local/bin/marten \
  websrv user@host-b
```

---

### 2.5 例 4: ルートレス Live Pre-Copy Migration（`marten migrate --live`）

`MINC_QEMU_FS=blk` モードでは、`marten migrate --live` が **SSH 接続 1 本（`ssh -L` Unix ソケット転送）** 上で NBD `drive-mirror`（稼働中ディスクのライブ同期）＋ KVM ダーティページ Pre-Copy RAM 転送を実行します（**`--remote-sudo` 不要・CRIU 不要**、LAN/ループバック実測で**ダウンタイム約 10 ms**）。

```sh
# 1. blk モードでステートフルなサーバーを起動
#    ※ 異なる CPU 世代のホスト間でライブ移行する場合は起動時に MINC_QEMU_CPU=x86_64-v2 を指定
MINC_QEMU_FS=blk MINC_QEMU_CPU=x86_64-v2 \
  minc --qemu -r alpine -B --name liveweb --mem-limit 256M --cpus 1 \
  -p 18080:8080 sh -c '
  echo "UNLINKED_LIVE" > /var/secret.tmp
  exec 4</var/secret.tmp
  rm -f /var/secret.tmp
  (while true; do
    printf "HTTP/1.0 200 OK\r\n\r\nLIVE_OK:%s\n" "$(cat /proc/self/fd/4)" \
      | nc -l -p 8080 > /dev/null 2>&1
  done) &
  i=0
  while true; do
    i=$((i + 1))
    echo "TICK=$i" >> /var/activity.log
    sleep 1
  done
'

# 2. 事前互換性チェック（アーキテクチャ、QEMU/QMP、カーネル SHA-256、不足レイヤーを確認）
marten migrate --check \
  --remote-marten ~/.local/bin/marten \
  liveweb user@host-b
# Migration preflight OK:
#   source: liveweb (<uuid>, backend=qemu, arch=x86_64)
#   dest:   user@host-b (uid=1000, arch=x86_64, kernel=..., backend=qemu, mincs_dir=/home/user/.local/share/mincs)
#   mode:   live, sync=rsync, missing_layers=0

# 3. ポート 18080 -> 18081 へ再バインドしながら host-b へライブマイグレーション！
#    ディスクミラー中も RAM 事前コピー中も移行元は稼働継続し、最終切替前に失敗した場合は
#    移行元コンテナが無停止のまま安全に残ります。
marten migrate --live -p 18081:8080 \
  --remote-marten ~/.local/bin/marten \
  liveweb user@host-b
# Migrated liveweb -> user@host-b:<dst-uuid> (mode=live, backend=qemu, total=818ms, downtime=11ms)

# 4. 移行先 host-b の新ポート 18081 で unlinked FD 保持のまま即座に応答することを確認！
ssh user@host-b 'nc -w 2 127.0.0.1 18081'
# HTTP/1.0 200 OK
# LIVE_OK:UNLINKED_LIVE
```

> **補足（`--live` と `virtiofs`）**: `virtiofs` モードで起動されたコンテナに対して `marten migrate --live`（または `--cold` 省略）を実行すると、`virtiofsd` は NBD ライブディスク同期に対応していないため、通知を出して自動的に `--cold` 移行へフォールバックします。

---

### 2.6 例 5: 異アーキテクチャ QEMU コンテナの Checkpoint & Restore

QEMU はゲスト CPU・デバイス状態をソフトウェアで完全再現するため、たとえば `x86_64` ホスト上の `arm64` コンテナもまったく同じコマンドでチェックポイント／リストアできます。

```sh
# 1. ターゲットアーキテクチャ用 Ermine カーネルのビルドと arm64 イメージ取得
./ermine-breeder --arch arm64
marten pull --arch arm64 --name alpine-arm64 alpine

# 2. x86_64 ホスト上でルートレス arm64 コンテナを実行し C/R
MINC_QEMU_FS=blk minc --qemu --arch arm64 -r alpine-arm64 -B --name armapp --mem-limit 256M \
  sh -c 'i=0; while true; do i=$((i + 1)); echo "$(uname -m) TICK=$i"; sleep 1; done'

marten checkpoint armapp
marten restore armapp
```

---

## 3. アーキテクチャと内部動作詳細

### 3.1 ランタイム構成と短縮ソケットディレクトリ（`vm.sockdir`）

QEMU の QMP・`virtiofsd`・`ermine-agent`・ライブ移行はすべて Unix ドメインソケットを使用します。`~/.local/share/mincs/containers/<64文字UUID>/` 配下にソケットを直接置くと Linux の `SUN_LEN`（108 バイト）上限を超過するため、`libexec/minc-moult` は短い一時ディレクトリ（権限 `0700`）を生成して `$CDIR/vm.sockdir` に記録します：

```text
${XDG_RUNTIME_DIR:-/tmp}/mincs-vm-XXXXXX/   (パスを $CDIR/vm.sockdir に記録)
├── qmp.sock          # QEMU Machine Protocol (QMP) 制御ソケット
├── vfs.sock          # virtiofsd vhost-user ソケット（virtiofs モード時）
├── agent.sock        # ゲスト ermine-agent 用 virtio-serial ソケット
├── mig.sock          # ライブ RAM 受信ソケット（--live 移行先 VM）
└── nbd.sock          # 移行先 NBD ブロックエクスポートソケット（--live 移行先 VM）
```

起動時、`minc-moult` は決定論的なリストアに必要な VM ハードウェア契約を `$CDIR/vm.meta` へ保存します：
- `vm_backend=qemu`, `vm_arch`, `vm_qemu_arch`, `vm_mem`, `vm_smp`
- `vm_machine`: QMP `qom-get /machine type` から実バージョン名（例: `pc-q35-10.2`）を解決して記録。将来の QEMU アップグレードで `q35` エイリアスの既定バージョンが変わっても vmstate 互換性を保ちます。
- `vm_cpu`（`host` または `MINC_QEMU_CPU`）, `vm_fs_mode`（`virtiofs` / `blk` / `9p`）, `vm_agent=1`
- `vmlinuz_sha256`, `initramfs_sha256`

`-B` バックグラウンド起動時は `-chardev file,id=ser0,path=$CDIR/log,append=on` を用いるため、リストアやライブ移行後もチェックポイント前のログを切り詰めずに `$CDIR/log` へ追記されます。

---

### 3.2 純粋 POSIX QMP クライアント（`libexec/minc-qmp`）

`libexec/minc-qmp` は QEMU Machine Protocol (QMP) を扱う独立したデーモンレス POSIX シェルスクリプトです。

- **通信方式**: `socat` による **2-FIFO 非ブロッキングループ**を採用（`qmp_capabilities` ハンドシェイク後にコマンド JSON を送信し、非同期イベント `{"event":...}` を読み飛ばしつつ `{"return":...}` または `{"error":...}` 到着と同時に即座に返却 — 固定 `sleep` なし）。`socat` が無い環境では `python3` へ自動フォールバックします。
- **JSON 抽出**: `jq` を優先し、無い場合は POSIX `sed` でフォールバックします。
- **主なサブコマンド**:
  - `status`, `machine`, `stop`, `cont`, `quit`, `call <json>`
  - `migrate-save <uri> [--mapped-ram] [--bandwidth N]` / `migrate-incoming <uri> [--mapped-ram]`
  - `migrate-live <uri> [--downtime-ms N] [--bandwidth N]`（過去に `--leave-running` ファイルスナップショットが有効化した `mapped-ram` 機能を明示的に `false` へリセットし、`unix:` ライブ移行の失敗を防止）
  - `wait-migrate [timeout_s]`
  - `snapshot-blk <dev> <file> [fmt]`（`blockdev-snapshot-sync`）
  - `block-job-wait <dev> [timeout_s]`（`query-block-jobs` が `ready: true` になるまで待機）
  - `agent <ping|sync|hwclock|poweroff> [timeout_s]`（`agent.sock` 経由で `ermine-agent` を実行）

---

### 3.3 2 つのストレージバックエンドの仕組み（`virtiofs` と `blk`）

```mermaid
flowchart TB
  subgraph VFS["方式 1: virtiofs (MINC_QEMU_FS=auto|virtiofs)"]
    HOV["ホスト側 OverlayFS<br/>lowerdir: イメージ層<br/>upperdir: $CDIR/storage"]
    VFSD["virtiofsd --sandbox=none<br/>--migration-mode=find-paths"]
    G1["ゲスト Ermine<br/>mount -t virtiofs minc /mnt<br/>minc -r /mnt/root -D"]
    HOV --> VFSD --> G1
  end

  subgraph BLK["方式 2: blk (MINC_QEMU_FS=blk)"]
    SFS["キャッシュ済みルートレス SquashFS 層<br/>$IMAGE/layer.sfs -> /dev/vdb.. (ro)"]
    QCOW["スパース ext4-in-qcow2 アッパー<br/>$CDIR/storage.qcow2 -> /dev/vda (rw0)"]
    G2["ゲスト Ermine mount_blk()<br/>ゲスト内 OverlayFS:<br/>lowerdir=/mnt/lowers/*<br/>upperdir=/mnt/rw/upper"]
    SFS --> G2
    QCOW --> G2
  end
```

1. **`virtiofs` モード**:
   - `minc-moult` が `virtiofsd --help` で `--migration-mode` 対応を確認し、`virtiofsd --sandbox=none --migration-mode=find-paths` と `memory-backend-memfd,share=on` で起動します。
   - チェックポイント時に `virtiofsd` がオープン中ファイルのパスを QEMU マイグレーションストリームへ直列化し、リストア時に再オープンします。
   - パス名ベースで再オープンするため、コンテナ rootfs 上で既に unlink されたオープン FD はリストア後に `-EIO` になります。

2. **`blk` モード（`MINC_QEMU_FS=blk`）**:
   - **読み取り専用ロア層 (`prepare_qemu_blk_lowers`)**: `$MINC_BASEDIR` の各イメージ層を非特権 `mksquashfs` で初回のみ `<image_dir>/layer.sfs` へビルド・キャッシュし、読み取り専用 VirtIO ブロックデバイス（`/dev/vdb`, `/dev/vdc`, ...）として接続します。
   - **読み書きアッパーディスク (`prepare_qemu_blk_rw`)**: `/upper`, `/work`, `/run.sh` を収めたスパース `ext4`（既定 `MINC_QEMU_DISK_SIZE=1G`、実占有数 MiB）を非特権 `mke2fs -t ext4 -d` で作成し、`qemu-img convert -O qcow2` で `$CDIR/storage.qcow2` へ変換して `-drive id=rw0,node-name=rw0-node,format=qcow2` として接続します。
   - **ゲスト内 OverlayFS (`mincshell.sh` の `mount_blk()`)**: ゲスト側で `/dev/vda` (`ext4`) を `/mnt/rw`、各 `/dev/vd[b-z]` (`squashfs`) を `/mnt/lowers/<i>` にマウントし、ゲストカーネル標準の OverlayFS を `/mnt/root` へ合成してから `minc -r /mnt/root -D` を起動します。
   - **CoW スナップショットと非破壊リストア**:
     - `--leave-running` 時: RAM 保存直後の停止中に QMP `blockdev-snapshot-sync`（`snapshot-blk rw0 storage.snap-<name>-<pid>.qcow2`）で新しい差分 qcow2 へ瞬時ピボットし、即座に `cont` で VM を再開したあと、凍結されたバッキングディスクを `qemu-img convert` で `checkpoints/<NAME>/qemu/disk.qcow2` へ平坦化保存します。
     - `marten restore` 時: `checkpoints/<NAME>/qemu/disk.qcow2` をバッキングファイルにした新規 CoW オーバーレイ（`qemu-img create -f qcow2 -F qcow2 -b ...`）を生成するため、チェックポイント本体は完全に不変のまま何度でもロールバック・並列分岐クローンが可能です。

---

### 3.4 ゲストエージェント（`ermine-agent`）による同期と時刻補正

Ermine の initramfs 内では `mincinit` が `/usr/libexec/ermine-agent` をバックグラウンド起動し、`/dev/virtio-ports/minc.agent`（`virtio-serial-pci`＋`virtserialport,name=minc.agent`）を待ち受けます。

- Linux `virtio_console` ドライバの単一オープン制約（2 重オープン時 `-EBUSY`）を守るため、`exec 3<>"$_port"` で FD 3 を読み書き 1 回だけオープンし、`ping` / `sync` / `hwclock` / `poweroff` を処理します。
- **チェックポイント前**: `minc-porter` が QMP `stop` の直前に `minc-qmp agent sync` を呼び出し、ゲストのダーティページキャッシュを確実に書き出します。
- **リストア／ライブ移行後**: QEMU は `-rtc base=utc,clock=host` でホストの実時刻を仮想 RTC へ供給しており、`cont` 直後に `minc-qmp agent hwclock`（`hwclock -s -u`）を実行することで、どれだけ長時間停止していたチェックポイントでもゲストの `CLOCK_REALTIME` を瞬時に現在時刻へ補正します。

---

### 3.5 コールド Checkpoint / Restore の流れとディレクトリ構造

チェックポイントは `$CDIR/checkpoints/<NAME>/` に以下の構成で保存されます：

```text
$CDIR/checkpoints/<NAME>/
├── meta                # メタデータ（backend=qemu, vm_machine, vm_fs_mode, vm_format, sha256 等）
├── log                 # 静止時点の $CDIR/log スナップショット
├── storage/            # OverlayFS upperdir スナップショット（virtiofs モードで --leave-running / 名前付き時）
└── qemu/
    ├── vmstate.bin     # ゲスト RAM + デバイス状態（既定のスパース mapped-ram 形式）
    │                   #   または vmstate.zst（MINC_QEMU_CKPT_FORMAT=zstd 指定時）
    └── disk.qcow2      # 自己完結した平坦化済み rw0 ディスクイメージ（blk モードのみ）
```

**チェックポイント処理 (`marten checkpoint`)**:
1. `minc-qmp agent sync`（ゲストキャッシュ書き出し）。
2. `minc-qmp stop`（vCPU 一時停止）。
3. `minc-qmp migrate-save`:
   - `mapped-ram`（既定）: `file:<ckpt>/qemu/vmstate.bin` を `mapped-ram=true` で出力（ゲスト物理アドレス配置のままスパース出力するため最高速かつ `tar -S` 転送効率が高い）。
   - `zstd`: `exec:zstd -q -1 -T0 -o <ckpt>/qemu/vmstate.zst`（圧縮ストリーム）。
4. ストレージ静止点保存（`blk` は `blockdev-snapshot-sync`、`virtiofs` は `storage/` コピー）と `$CDIR/log` 保存。
5. `--leave-running` なら `minc-qmp cont`（`blk` は再開後に凍結ディスクを `disk.qcow2` へ平坦化）、そうでなければ `minc-qmp quit`。

**リストア処理 (`marten restore`)**:
1. アーキテクチャと `vmlinuz` / `initramfs` の SHA-256 を検証し、ストレージを復元（`blk` は CoW `qemu-img create -b`、`virtiofs` は `storage/` 復元）。
2. `MINC_QEMU_RESTORE=<ckpt_dir>` 付きで `minc-exec` → `minc-moult` を起動（保存済み `vm_machine` と `-incoming defer` で待機起動）。
3. `qmp.sock` 接続後、`migrate-incoming` → `cont` → `agent hwclock` を実行し、`$CDIR/qemu-restore.ok` で同期完了通知します。

---

### 3.6 ルートレス Live Pre-Copy Migration の動作シーケンス（`marten migrate --live`）

```mermaid
sequenceDiagram
  autonumber
  participant Src as 移行元ホスト (minc-porter)
  participant SQ as 移行元 QEMU (稼働中)
  participant SSH as 単一 SSH トンネル (ControlMaster + ssh -L)
  participant Dst as 移行先ホスト (marten _migrate)
  participant DQ as 移行先 QEMU (-incoming unix:auto)

  Src->>Dst: probe（arch, QEMU/QMP, vmlinuz/initramfs SHA-256 検証）
  Src->>Dst: has-layers / recv-layer（不足ベースイメージ層のみ差分転送）
  Src->>Dst: init + recv-subdir container-meta（settings, vm.meta, run.sh, log）
  Src->>Dst: qemu-live-start <uuid> <disk_vsize> [-p H:C]
  Dst->>DQ: 空スパース qcow2 + -incoming unix:<mig.sock> で移行先 VM 待機起動
  DQ-->>Dst: QMP nbd-server-start (unix:<nbd.sock>) + block-export-add (rw0-node)
  Dst-->>Src: dst_mig_sock と dst_nbd_sock のパスを返却
  Src->>SSH: ssh -N -L fwd-mig:dst_mig_sock -L fwd-nbd:dst_nbd_sock を張る
  Src->>SQ: QMP drive-mirror (rw0 -> nbd+unix:///rw0?socket=fwd-nbd, sync=full)
  Note over SQ,DQ: 移行元 VM は稼働したまま全ディスク + リアルタイム書込を移行先へミラー同期
  SQ-->>Src: query-block-jobs -> ready: true
  Src->>SQ: QMP migrate-live (unix:fwd-mig, downtime-limit=50ms, mapped-ram=false)
  Note over SQ,DQ: KVM ダーティページ追跡により VM 無停止で RAM を反復 Pre-Copy 転送
  Note over SQ,DQ: 約 10 ms の極短切替停止 -> 最終ダーティページ + vCPU/デバイス状態転送
  SQ-->>Src: query-migrate -> status: completed (downtime ~11ms)
  Src->>SQ: QMP quit（postmigrate 状態の移行元 VM を終了）
  Src->>Dst: qemu-live-finish <uuid>
  Dst->>DQ: block-export-del + nbd-server-stop + cont + ermine-agent hwclock
  DQ-->>Dst: 移行先で新ポートバインド付きのままシームレスに稼働継続！
```

**障害時の安全性**: `drive-mirror` または `migrate-live` が最終切替前に失敗した場合、`minc-porter` は `block-job-cancel` でミラーを解除し、移行先を `marten _migrate abort` で後始末したうえで、**移行元コンテナを一度も停止させずに稼働継続**させます。

---

### 3.7 ルートレス QEMU SLIRP ネットワークとポート再バインド

非特権モードの `--qemu` はホスト Network Namespace 上で QEMU 内蔵 SLIRP（`-netdev user,id=net0[,hostfwd=...]`）を直接使用します：
- `libexec/minc-exec` は非 UML のルートレス `--qemu` に対して外側の `unshare -n`＋`pasta` をスキップし、二重 NAT を避けつつ `-p HOST:CONT` をホスト側へ直接バインドします。
- `libexec/minc-moult` は Ermine カーネルへ `ip=10.0.2.15::10.0.2.2:255.255.255.0::eth0:off:10.0.2.3:` を渡すため、DHCP 待ちなしで `eth0` が即座に利用可能になります。
- ゲスト IP（`10.0.2.15`）はリストア・移行後も不変で、`hostfwd` だけがホスト側で差し替わるため、`marten restore -p` および `marten migrate -p` で自在にポートを再バインドできます。
- **確立済み外部 TCP コネクションの扱い**: リスニングソケットはリストアおよびライブ移行後もそのまま維持されます。SLIRP user-mode NAT を通過中だった既存外部 TCP セッションはホスト切替時に切断されるため、クライアント側からの再接続が必要です。

---

## 4. 環境変数・CLI オプションリファレンス

| 環境変数 / オプション | 既定値 | 説明 |
| :--- | :--- | :--- |
| `MINC_QEMU_FS` | `auto` | ストレージ方式：`auto`（`virtiofsd` があれば `virtiofs`、無ければ `9p`）、`virtiofs`、`blk`（SquashFS + スパース ext4 qcow2）、`9p` |
| `MINC_QEMU_CKPT_FORMAT` | `mapped-ram` | RAM 保存形式：`mapped-ram`（`vmstate.bin`・スパース・最速）または `zstd`（`vmstate.zst`・省容量） |
| `MINC_QEMU_DISK_SIZE` | `1G` | `blk` モード時のスパース `ext4`-in-`qcow2` アッパーディスク仮想容量 |
| `MINC_QEMU_CPU` | `host` (KVM 時) | QEMU `-cpu` モデルの上書き（異種 CPU ホスト間ライブ移行時は `x86_64-v2`, `x86_64-v3`, `qemu64` 等を指定） |
| `--mem-limit SIZE` | `2G` | ゲスト VM メモリ容量（`-m`、最小 `128M`。例: `--mem-limit 256M`） |
| `--cpus N` | `1` | ゲスト vCPU 数（`-smp N`） |
| `marten checkpoint` | — | `--leave-running`, `--export FILE\|-`, `--standalone`, `--list`, `--rm` |
| `marten restore` | — | `--import FILE\|-`, `--no-start`, `--name NAME`, `-p H:C[:proto]`, `-b HOST:CONT[:ro]` |
| `marten migrate` | — | `--live`（既定：`blk` は NBD+Pre-Copy、`virtiofs` はコールドフォールバック）, `--cold`, `--check`, `--rollback`, `--remove-source`, `--name`, `-p`, `--remote-marten`, `--remote-mincs-dir`, `--ssh-port`, `--ssh-identity`, `--ssh-opt` |

---

## 5. 制約事項とトラブルシューティング

- **`virtiofsd` マイグレーションが起動失敗する**: `virtiofsd >= 1.13` および `QEMU >= 10.0`（`virtiofsd --help | grep migration-mode`）を確認するか、`virtiofsd` 不要の `MINC_QEMU_FS=blk` モードを使用してください。
- **`virtiofs` モードでリストア後に unlinked オープン FD が `I/O error` になる**: `virtiofsd --migration-mode=find-paths` の仕様です。rootfs 上で unlinked オープン FD を保持するワークロードには `MINC_QEMU_FS=blk` を使用してください。
- **異なる CPU 世代のホスト間でライブ移行が失敗する（`Unknown feature` 等）**: 移行元コンテナ起動時に共通ベースラインの CPU モデル（例: `MINC_QEMU_CPU=x86_64-v2` や `qemu64`）を指定してください。
- **`Error: QEMU blk mode requires an image or rootdir (-r)`**: `MINC_QEMU_FS=blk` はロア層を SquashFS 化するためホスト `/` の直接共有はできません。必ず `-r <martenイメージ|ディレクトリ>` を指定してください。
- **`blk` モードと `marten commit`**: `marten commit` はネイティブ／UML／`virtiofs` 用の `$CDIR/storage/` を対象とします。`blk` モードの変更は `storage.qcow2` 内に保持されます。
- **KVM が使えず起動や移行が遅い**: `ls -l /dev/kvm` を確認し、実行ユーザーを `kvm` グループへ追加してください（KVM 有効時はライブ移行ダウンタイム約 10 ms、TCG フォールバック時は大幅に低速になります）。

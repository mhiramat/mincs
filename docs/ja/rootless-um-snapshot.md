# MINCS ルートレス・CRIU レス Checkpoint/Restore ガイド（User-Mode Linux `--um`）

> **ナビゲーション**: [README](../../README.md) | [設計思想・アーキテクチャ](./DESIGN.md) | [フロントエンド CLI](./frontends.md) | [バックエンドモジュール](./backends.md) | [CRIU マイグレーションガイド](./migration.md) | [English Version](../rootless-um-snapshot.md)

このドキュメントでは、ハイバネーション拡張済みの **User-Mode Linux (`--um`)** バックエンド（`vmlinuz.um`）を用いた、**ルートレス・CRIU レスのコンテナ Checkpoint / Restore / スナップショット / Cold マイグレーション**の実践的な使い方（サンプル付き）およびカーネル・MINCS 側の設計アーキテクチャを解説します。

---

## 1. クイックスタート＆実践ガイド（サンプル集）

`CONFIG_UML_CHECKPOINT=y` を有効にした `vmlinuz.um` カーネルを使えば、一般ユーザ権限のまま **`sudo` なし・`criu` なし・`qemu` なし・`/dev/kvm` なし** で、状態を持つ `--um` コンテナのチェックポイント、スナップショット、ロールバック、アーカイブエクスポート／インポート、SSH コールドマイグレーションを実行できます。

### 1.1 前提条件とセットアップ

1. **ホスト CPU アーキテクチャ**: `x86_64` または `i386`（UML がホスト ISA をネイティブ実行するため）。
2. **ホスト側ツール（一般ユーザ権限で動作）**:
   - MINCS 標準のルートレス依存パッケージ（`util-linux`, `iproute2`, `tar`, `jq`）
   - `socat`（推奨：`libexec/minc-mconsole` の純粋 POSIX 実装で使用）または `python3` / `uml_mconsole`
   - `pasta`（`passt` パッケージ：ルートレスネットワークおよび `-p` ポート転送・ポート再バインドに使用）
   - `openssh-client` / `openssh-server`（および任意で `rsync`：ルートレス SSH コールドマイグレーションに使用）
3. **Checkpoint 対応 Ermine UML カーネル（`libexec/ermine/vmlinuz.um` と `initramfs.um`）**:
   - [`topic/um-unified`](https://github.com/mhiramat/linux/tree/topic/um-unified) ブランチの Linux カーネルソースからビルドします。このブランチにはすべての UML バグ修正、UP + SMP ハイバネーション C/R、ハイバネーション対応の単調増加高分解能 `sched_clock()`、および `nosetsid`（`SIGWINCH` 転送）パッチが含まれています（`ermine-breeder --arch um` が自動的に `CONFIG_SMP=y`, `CONFIG_NR_CPUS=min(nproc, 8)`, `CONFIG_HOTPLUG_CPU=y`, `CONFIG_SWAP=y`, `CONFIG_HIBERNATION=y`, `CONFIG_HIBERNATION_COMP_LZ4=y`, `CONFIG_UML_CHECKPOINT=y` を有効化します）。
   - MINCS リポジトリ直下に `ermine.config` を作成します（既存設定と分けたい場合は別ファイルにして `--config <file>` で指定できます）：
     ```sh
     # ermine.config - ルートレス C/R 対応（UP + SMP）Ermine UML カーネルビルド設定
     # Ref: https://github.com/mhiramat/linux/tree/topic/um-unified
     LINUX_URL="https://github.com/mhiramat/linux.git"
     LINUX_BRANCH="topic/um-unified"
     ```
     *（ローカルにチェックアウト済みのツリーを使う場合は `LINUX_URL="file:/path/to/linux"` も指定できます。）*
   - `ermine-breeder --arch um` を実行して `libexec/ermine/vmlinuz.um` と `libexec/ermine/initramfs.um` をビルドします：
     ```sh
     # 以前のビルドで work/linux が残っている場合は先に削除してください:
     # rm -rf work/linux
     ./ermine-breeder --arch um
     # 別の設定ファイルを使う場合:
     # ./ermine-breeder --arch um --config ermine-um-ckpt.config
     ```
   - 配置した `vmlinuz.um` で Checkpoint（および SMP）機能が有効になっていることを確認します：
     ```sh
     ./libexec/ermine/vmlinuz.um --showconfig | grep -E '^CONFIG_(SMP|NR_CPUS|HOTPLUG_CPU|HIBERNATION|UML_CHECKPOINT)='
     # 期待される出力:
     # CONFIG_SMP=y
     # CONFIG_NR_CPUS=8
     # CONFIG_HOTPLUG_CPU=y
     # CONFIG_HIBERNATION=y
     # CONFIG_UML_CHECKPOINT=y
     ```
4. **対象コンテナの条件**:
   - `--um` およびバックグラウンドモード（`-B` / `--background`）で起動されていること
   - 永続コンテナディレクトリを持つこと（`marten` 管理イメージ `-r <image>`、または `-k` / `-t <dir>`）
   - 既定（`--cpus 1`）は安全な `ptrace` 隔離で動作。`--cpus N`（`N >= 2`）を指定すると SMP モード（自動的に `seccomp=auto` 有効）で動作します（※ UML の `seccomp` モードはホスト `physmem` 隔離が `ptrace` より弱いため信頼できるワークロード向けです）。

> **ヒント（`--mem-limit`）**: ルートレス `--um` モードでは、`--mem-limit 128M`（または `256M`）を指定するとホスト側 Cgroup v2 委譲権限なしで UML ゲストの RAM 容量（`mem=128M`）が直接設定されます。必要最小限のメモリサイズにするとチェックポイント／リストアがさらに高速になります。

---

### 1.2 サンプル 1：基本的なチェックポイント＆リストア（メモリ状態＋unlink 済みオープン FD）

メモリ上のカウンタ変数、通常のオープン済みファイル、および **削除（unlink）済みだが開いたままのファイル** を `hostfs` OverlayFS 上に保持するルートレス `--um` コンテナを起動し、停止チェックポイント後にリストアする例です。

```sh
# 1. ベースイメージを取得またはインポート（未準備の場合）
marten pull alpine

# 2. メモリ状態とオープン FD を持つバックグラウンド UML コンテナを起動
minc --um -r alpine -B --name counter --mem-limit 128M sh -c '
  echo "REGULAR_OK" > /tmp/reg.txt
  echo "UNLINKED_OK" > /tmp/unl.txt
  exec 3</tmp/reg.txt
  exec 4</tmp/unl.txt
  rm -f /tmp/unl.txt
  i=0
  while true; do
    i=$((i + 1))
    echo "TICK=$i REG=$(cat /proc/self/fd/3) UNL=$(cat /proc/self/fd/4)"
    sleep 1
  done
'

# 3. 数秒待ってログを確認
sleep 3
marten logs counter
# TICK=1 REG=REGULAR_OK UNL=UNLINKED_OK
# TICK=2 REG=REGULAR_OK UNL=UNLINKED_OK

# 4. チェックポイント取得（UML VM を停止し LZ4 圧縮スナップショットを保存）
marten checkpoint counter
# Checkpointed counter (default, backend=uml)

# 5. CHECKPOINTED 状態とバックエンドメタデータを確認
marten lc -v
# ID            PID   STATUS        NAME     IMAGE   IPV4  PORTS  CKPTS
# a1b2c3d4e5f6  -     CHECKPOINTED  counter  alpine  -     -      1

marten inspect --json counter | jq '{name, status, checkpoints}'
# {
#   "name": "counter",
#   "status": "CHECKPOINTED",
#   "checkpoints": [
#     { "name": "default", "backend": "uml", "mode": "stopped", ... }
#   ]
# }

# 6. コンテナをリストア（sudo 不要、CRIU 不要）
marten restore counter
# Restored counter (default, backend=uml) pid=...

# 7. カウンタと 2 つのオープン FD（unlink 済み含む）がそのまま継続していることを確認
sleep 3
marten logs counter
# TICK=1 REG=REGULAR_OK UNL=UNLINKED_OK
# TICK=2 REG=REGULAR_OK UNL=UNLINKED_OK
# TICK=3 REG=REGULAR_OK UNL=UNLINKED_OK
# TICK=4 REG=REGULAR_OK UNL=UNLINKED_OK
```

---

### 1.3 サンプル 2：`--leave-running` による名前付きスナップショットとタイムトラベル復元

`--leave-running` とスナップショット名を指定すると、コンテナを動かしたままある時点の完全な状態（メモリ＋`storage/` upperdir の独立コピー）を保存できます。後からその時点へロールバックすることも可能です。

```sh
# 稼働中の 'counter' から名前付きスナップショット 'snap1' を取得
marten checkpoint --leave-running counter snap1
# Checkpointed counter (snap1, backend=uml)

# コンテナに保存されているチェックポイント一覧を確認
marten checkpoint --list counter
# NAME     BACKEND  CREATED               MODE     FS_SNAPSHOT  PRE_DUMPS
# default  uml      2026-12-22T14:00:00Z  stopped  no           0
# snap1    uml      2026-12-22T14:01:05Z  running  yes          0

# しばらく動作を進めたあと停止し、'snap1' の時点へ巻き戻して復元
sleep 5
marten stop counter
marten restore counter snap1

# 不要になった名前付きスナップショットを削除
marten checkpoint --rm counter snap1
```

---

### 1.4 サンプル 3：TCP サーバのポート再バインド（`-p`）とバインドマウント差し替え（`-b`）

ルートレス `--um` では外側を `pasta`、内側を UML の `vec0`（`10.0.2.100/24`）が担当します。ホスト側ポート転送は VM の外側の `pasta` が担うため、待ち受け中の TCP サーバをチェックポイントし、**別のホストポート（`-p`）** や **別のホスト側バインドディレクトリ（`-b`）** に差し替えてメモリ状態を保ったまま再開できます。

```sh
mkdir -p ./bind-v1 ./bind-v2 ./srv-cont
echo "CONFIG_V1" > ./bind-v1/conf.txt
echo "CONFIG_V2" > ./bind-v2/conf.txt

# 1. リクエストカウンタをメモリ上に持つ TCP サーバをポート 18080 で起動
minc --um -t ./srv-cont -B --name web --mem-limit 160M \
  -p 18080:8080 -b ./bind-v1:/mnt/conf:ro \
  python3 -u -c '
import socket
s = socket.socket()
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(("0.0.0.0", 8080))
s.listen(5)
print("READY", flush=True)
n = 0
while True:
    c, _ = s.accept()
    n += 1
    cfg = open("/mnt/conf/conf.txt").read().strip()
    c.sendall((f"REQ={n} CFG={cfg}" + chr(10)).encode())
    c.close()
'

# 2. ポート 18080 へ 1 回目のアクセス
nc 127.0.0.1 18080
# REQ=1 CFG=CONFIG_V1

# 3. 稼働中のままスナップショット 'snap1' を取得し、2 回目のアクセス
marten checkpoint --leave-running ./srv-cont snap1
nc 127.0.0.1 18080
# REQ=2 CFG=CONFIG_V1

# 4. 停止チェックポイントを取得
marten checkpoint ./srv-cont

# 5. 新しいホストポート 18081 と新しいバインドマウント ./bind-v2 へリストア
marten restore -p 18081:8080 -b ./bind-v2:/mnt/conf:ro ./srv-cont

# 6. メモリ上のカウンタ (n=2) を引き継いで REQ=3 が返り、差し替えたバインド内容を読む
nc 127.0.0.1 18081
# REQ=3 CFG=CONFIG_V2

# 7. 停止して 'snap1' 時点へタイムトラベル復元（カウンタが n=1 時点に巻き戻る）
kill -9 "$(cat ./srv-cont/pid)"
marten restore -p 18080:8080 -b ./bind-v1:/mnt/conf:ro ./srv-cont snap1
nc 127.0.0.1 18080
# REQ=2 CFG=CONFIG_V1
```

---

### 1.5 サンプル 4：ポータブルアーカイブのエクスポート／インポート（`--standalone --export` / `--import`）

`--standalone --export` を使うと、ベースイメージ層・`storage/`・設定メタデータ・`uml/vmstate.img` を 1 つのコンパクトな `.tar.gz`（最小 BusyBox/Alpine コンテナで約 4 MiB）へまとめ、別ディレクトリや同じ `vmlinuz.um` を持つ別ホストへ持ち運んで復元できます。

```sh
# スタンドアロンアーカイブとしてファイルへエクスポート
marten checkpoint --standalone --export ./counter.ckpt.tar.gz counter

# 別の MINCS_DIR（または別マシン）へインポートしてそのまま再開
MINCS_DIR=/tmp/other-mincs marten restore \
  --import ./counter.ckpt.tar.gz \
  --name counter-clone

# '-' を指定してパイプ／SSH 越しに直接ストリーム転送することも可能
marten checkpoint --standalone --export - counter \
  | ssh user@hostB 'marten restore --import - --name counter-clone'
```

> **注意**: 移行元と移行先では **完全に同一の `vmlinuz.um` バイナリ** を使用する必要があります（`meta` 内の SHA-256 とカーネルハイバネーションヘッダの `.text` CRC32 で自動検証されます）。

---

### 1.6 サンプル 5：ルートレス SSH Cold マイグレーション（`marten migrate --cold`）

`--um` コンテナでは、`marten migrate` が **完全ルートレス（`--remote-sudo` 不要・`root` 不要・`criu` 不要）** で動作します。移行元・移行先の双方で一般ユーザ向けに MINCS（既定の `./install.sh` により `~/.local` へ導入）および同一の `vmlinuz.um` を配置し、公開鍵認証 SSH を設定してください。

```sh
# 1. 事前チェック（アーキテクチャ、vmlinuz.um の SHA-256、不足ベースイメージ層を検証）
marten migrate --check \
  --remote-marten ~/.local/bin/marten \
  counter user@hostB
# Migration preflight OK:
#   source: counter (<uuid>, backend=uml, arch=x86_64)
#   dest:   user@hostB (uid=1000, arch=x86_64, kernel=..., backend=uml, mincs_dir=/home/user/.local/share/mincs)
#   mode:   cold, sync=rsync, missing_layers=0

# 2. 稼働中のコンテナを SSH 越しにコールド移行（UML では自動的に --cold を選択）
marten migrate --cold \
  --remote-marten ~/.local/bin/marten \
  --name counter-migrated \
  counter user@hostB
# Migrated counter -> user@hostB:<dst-uuid> (mode=cold, pre_dumps=0, stop_and_copy=1220ms)

# 主な併用オプション:
#   --rollback              移行先でのリストアに失敗した場合、移行元コンテナを自動で再開
#   --remove-source         移行完了後に移行元コンテナを削除
#   -p HPORT:CPORT          移行先で公開ホストポートを差し替え
#   -b HOST:CONT            移行先でホスト側バインドマウント先を差し替え
#   --remote-mincs-dir DIR  移行先の MINCS_DIR を明示指定
```

### 1.7 サンプル 6：マルチ CPU（SMP）コンテナのチェックポイント＆リストア（`--cpus N`）

`CONFIG_SMP=y` でビルドされた `vmlinuz.um`（マルチコア環境での `ermine-breeder --arch um` 既定設定、`CONFIG_NR_CPUS = min(nproc, 8)`）では、`--cpus N` を指定するだけで複数仮想 CPU のルートレス UML コンテナを起動・チェックポイント・リストアできます。`N > 1` 時は自動的に `seccomp=auto` が有効化され、CPU 数と `seccomp` 設定は `marten restore` 時にも自動復元されます。

```sh
# 2 vCPU のルートレス UML コンテナを起動
minc --um --cpus 2 -r alpine -B --name worker --mem-limit 128M sh -c '
  echo "CPUs=$(nproc)"
  i=0
  while true; do
    i=$((i + 1))
    echo "TICK=$i NPROC=$(nproc)"
    sleep 1
  done
'

# チェックポイント（CPU ホットプラグでセカンダリ CPU をパーク停止し LZ4 保存）＆リストア
marten checkpoint --leave-running worker snap1
marten checkpoint worker
marten restore worker
marten logs worker
```

---

## 2. 背景と位置づけ（なぜ UML カーネル拡張なのか）

MINCS はすでに CRIU ベースの Checkpoint/Restore・ライブマイグレーションを備えていますが、CRIU は **root 権限（`sudo`）**、カーネル OverlayFS（ルートレスの `fuse-overlayfs` 不可）、`CONFIG_CHECKPOINT_RESTORE`、およびホスト側への `criu` 導入を要求します。

コンテナの外側の仮想マシンごとダンプすれば CRIU と root 権限を回避できますが、各アプローチを比較すると **カーネル内自己チェックポイントを備えた User-Mode Linux (`--um`)** の独自性が明確になります。

| アプローチ | 配布・セットアップ | `/dev/kvm` なしで動作（CI・入れ子 VM） | ゲストユーザ空間の CPU 性能 | ルートレス・CRIU レス C/R |
| :--- | :--- | :---: | :---: | :---: |
| **ソフトエミュレータ型カーネル**（`go-linux`, `kakuji`, Wasm/ARM64 エミュレータ） | 単一バイナリ | 可 | 遅い（10〜50 倍のソフトエミュレーション負荷） | 容易（フラット配列）だが実行性能が低い |
| **QEMU マイクロ VM (`minc --qemu`)** | 重いホスト依存（`qemu-system`, `virtiofsd`, ファームウェア） | TCG に落ち低速 | ネイティブ（`/dev/kvm` 利用時のみ） | 可能（QMP `migrate` だが `9p` は非対応、`virtiofs` は unlink 済みオープンファイルで失敗） |
| **無改造 UML (`minc --um`)** | 単一 ELF（約 6〜16 MiB） | 可 | **ホスト CPU 直接実行（ネイティブ）** | アップストリーム未対応 |
| **本拡張 UML（本設計）** | **単一約 6.4 MiB stripped ELF（`vmlinuz.um`、`polecat` 同梱可）** | **可** | **ホスト CPU 直接実行（ネイティブ）** | **可能（カーネル内 `swsusp`/`snapshot.c`＋`hostfs` 再開）** |

MINCS における主な利点：
- **ハイパーバイザ・デーモン不要**: `vmlinuz.um` は `ermine-breeder` で生成される通常の非特権 ELF 実行ファイル（QEMU・`virtiofsd`・`/dev/kvm` 権限・`criu`・`sudo` すべて不要）。
- **ネイティブ CPU 速度**: CPU エミュレータと異なり、ゲストのユーザ空間コードはホスト CPU 上で直接実行されます（システムコール／ページフォルトのみ `PTRACE_SYSEMU` または `CONFIG_UML_SECCOMP` で捕捉）。
- **高速かつ軽量なスナップショット**: カーネル自身が `kernel/power/snapshot.c` を駆動するため、バディアロケータの空きページが自動除外され、使用中ページのみが LZ4 圧縮されます（BusyBox アイドルコンテナで単体 **約 3.2 MiB**／アーカイブ **約 4.0 MiB**、チェックポイント **約 123 ms**、リストア **約 642 ms**）。
- **将来のウォームブート展開**: 同一のリストア機構を応用し、起動済み `vmlinuz.um` テンプレートからの高速起動や、即座に再開できる `polecat --um` 単一ファイルアプリバンドルへ発展できます。

---

## 3. スコープとロードマップ

### 実装済み（UP + SMP）
1. **カーネル方針（方針 A：`v7.4` ベースの 3 層ブランチスタック）**:
   - `topic/um-fixes`：安定版バックポート候補の単独バグ修正群（RCU IRQ 解放、チャネル IRQ workqueue 遅延解放、`PM: hibernate` の `ARCH_HAS_SET_MEMORY` ガード、`vector_net_close()` の `timer_delete_sync()`、`init_new_context()` の `mm_list` リーク修正）。
   - `topic/um-hibernation-up`：UP ハイバネーション（`ARCH_HIBERNATION_POSSIBLE` は `!SMP && MMU` 依存）、`mconsole checkpoint` + `uml_restore=` ホストファイル LZ4 スナップショット、`vector` PM ops、`hostfs` FD 再オープン／再配置／`.minc-orphan`。
   - `topic/um-hibernation-smp`：per-CPU タイマ／`signalfd` 解放、パーク待機 `__nosavedata` ホスト `pthread` による `CONFIG_HOTPLUG_CPU`（`PR_SET_PDEATHSIG` によるスタブ強制終了を回避）、`seccomp`/SMP リストア安全性強化（`exec_fp_regs` の `__nosavedata` 化、ロックレス `vmalloc` 再構築、`stub_data` ゼロ初期化）、および SMP での `ARCH_HIBERNATION_POSSIBLE` 解禁。
   - `topic/um-unified`（**推奨統合ブランチ**）：上記すべてのパッチに加え、ハイバネーション時の単調性を保証した `os_nsecs()` ベースの高分解能 `udelay()` / `sched_clock()` および対話端末向け `SIGWINCH` 転送用 `nosetsid` オプションを統合。
2. **ストレージバックエンド（`hostfs` ネイティブ）**:
   - MINCS 既存の `minc-coat` OverlayFS + `hostfs` 構成をそのまま維持し、`marten` イメージ、`storage/`、`marten commit`、`-b` バインドマウントをディスクイメージ変換なしで利用可能。
3. **CPU 構成（`--cpus N`）**:
   - 単一の `CONFIG_SMP=y`（`CONFIG_NR_CPUS = min(nproc, 8)`）`vmlinuz.um` バイナリで、既定の 1 CPU（`ptrace`）とオプトインのマルチ CPU（`--cpus N`, `seccomp=auto`）の両方に対応。
4. **マイグレーション方式**:
   - ローカル `marten checkpoint`（停止＆`--leave-running` スナップショット）、`marten restore`（`--import`, `-p`, `-b`, `--name`, `-r`）、`--export`/`--standalone`、およびルートレス SSH **`marten migrate --cold`**。

### 今後の拡張予定
- **Pre-Copy ライブマイグレーション（`marten migrate --live`）**: `physmem` への書き込み保護フォルトまたは PTE `_PAGE_DIRTY` スキャンによるダーティページ差分転送。
- **異アーキテクチャ C/R**: UML はホスト ISA 直接実行のため、異アーキテクチャ用途は引き続き `--qemu --arch` または `--cross` が担当。
- **ウォームブートテンプレート＆`polecat --um` 即時復元バンドル**。

---

## 4. 無改造 UML で C/R ができなかった理由とカーネル改修による解決

### 4.1 外部からのダンプ（CRIU なし）が破綻する理由

稼働中の `vmlinuz.um` は単一のヒープ配列ではなく、ホスト Linux カーネル上の複数オブジェクトにまたがって動作します：
- 親プロセス `vmlinuz.um`：`physmem_fd`（unlinked `/dev/shm` `O_TMPFILE`）、数百個の `vmalloc` 非連続 `MAP_SHARED`、複数の `eventpoll` FD、`/memfd:uml-userspace` スタブ、`mconsole` Unix ソケット、POSIX タイマ、ホスト `libc.so.6`、および開いている `hostfs` / `vec0` のホスト FD 群。
- 子プロセス群 `[uml-userspace]` × N（ゲスト `mm_struct` ごとに 1 プロセス）：`ptrace(PTRACE_SYSEMU)` でアタッチされ、同一の `physmem_fd` を共有。

これらを外部から CRIU なしで再構築しようとすると事実上 CRIU の再実装になってしまいます。

### 4.2 `arch/um` 内部からの自己ハイバネーションが綺麗に成立する 5 つの特性

1. **決定的な仮想アドレス配置（ASLR 無効化済み）**: `arch/um/os-Linux/main.c` が起動時に `ADDR_NO_RANDOMIZE` で自己再 `execve` します。さらに `CONFIG_HIBERNATION` 下では `uml_reserved` を `ROUND_4M(&_end)` に固定しているため、同一の `vmlinuz.um` と `mem=` 容量であれば `argv` 長に依らず `.data`/`.bss`・`uml_reserved`・`high_physmem`・`VMALLOC_START` の仮想アドレスが完全に一致します。
2. **生レジスタ保存の `kernel_setjmp`**: `arch/um/Makefile` が glibc の `PTR_MANGLE` を使わない `kernel_setjmp` / `kernel_longjmp` に置き換えているため、カーネルスレッドコンテキストをそのまま保存・復帰できます。
3. **使い捨て可能な `[uml-userspace]` スタブ子プロセス**: `freeze_processes()` でユーザタスクが静止すると全レジスタは `physmem` 内の `task->thread.regs` に退避済みであり、スタブ子プロセスは固有メモリを持ちません。リストア時は `mm_list` を走査して `start_userspace()` で新しいスタブを生成し、全有効 PTE に `_PAGE_NEEDSYNC` を立てて `flush_tlb_mm(mm)` を呼ぶだけで復元できます。
4. **再構築可能な `vmalloc` マッピング**: `init_mm` (`swapper_pg_dir`) の `[VMALLOC_START, end_vm)` を走査し、`os_unmap_memory` + `_PAGE_NEEDSYNC` + `um_tlb_sync(&init_mm)` でホスト側 `mmap` をすべて自動復元します。
5. **動的リンクによるホスト `libc.so` の自然分離**: `libc.so.6` や `ld-linux.so.2` は `memblock` 外にあり、起動初期の `__real_malloc` ヒープ `[_end .. uml_reserved)` も `pfn_is_nosave()` で保存対象外とすることで、リストア側プロセスの glibc 内部状態を一切壊しません。

---

## 5. カーネル実装概要（`arch/um` & `fs/hostfs`）

### 5.1 パッチ列（ブランチ [`topic/um-unified`](https://github.com/mhiramat/linux/tree/topic/um-unified)）

1. `PM: hibernate: guard enable_restore_image_protection() with CONFIG_ARCH_HAS_SET_MEMORY`
2. `um: lds: add .data..nosave section and writable data bounds`
3. `um: preserve host OS handles in __nosavedata and add resume helpers`
4. `um: implement ARCH_HIBERNATION_POSSIBLE and mconsole host-file checkpoint`
5. `um: vector: add PM freeze/thaw/restore ops for checkpoint/restore`
6. `hostfs: support checkpoint/restore FD reopen, relocation, and orphan unlink`

### 5.2 メモリ領域と `pfn_is_nosave()` の境界設計

リンカスクリプト（`dyn.lds.S` / `uml.lds.S`）では `.data..nosave`（ページ境界整列の `__nosave_begin`〜`__nosave_end`）を `.data` の**前**に配置し（`*(.data.*)` に吸い込まれるのを防止）、書き込み可能な `.data` の範囲を `__uml_data_start`〜`__uml_data_end` で明示します。

| 仮想アドレス範囲 | 内容 | `pfn_is_nosave()` | 理由 |
| :--- | :--- | :---: | :--- |
| `__binary_start .. __uml_data_start` | `.text`, `.rodata`, `.syscall_stub`, 解放済み initmem | **1（非保存）** | 読み取り専用コード／定数および `PROT_NONE` 領域。 |
| `__nosave_begin .. __nosave_end` | `.data..nosave`（`__nosavedata`） | **1（非保存）** | リストア先 `vmlinuz.um` が新しく生成したホスト OS ハンドルを保持。 |
| `__uml_data_start .. __uml_data_end` | 書き込み可能カーネル `.data`（nosave 除く） | **0（保存）** | `init_task`, `mm_list`, `swapper_pg_dir`, VFS, ネットワークスタック等。 |
| `__uml_data_end .. __bss_start` | `.got` / `.dynamic` および ELF アラインメント空隙 | **1（非保存）** | 動的リンカ GOT/PLT や未マップ空隙へのアクセスを回避。 |
| `__bss_start .. PAGE_ALIGN(__bss_stop)` | カーネル `.bss` | **0（保存）** | カーネル大域変数・静的テーブル。 |
| `_end .. uml_reserved` | 起動初期の glibc `[heap]` + 空隙 | **1（非保存）** | リストア側プロセスの glibc ヒープを保護。 |
| `uml_reserved .. high_physmem` | ゲスト物理メモリ（`physmem_fd`） | **0（保存）** | `kernel/power/snapshot.c` が使用中ページのみ自動抽出。 |
| `VMALLOC_START .. end_vm` | カーネル `vmalloc` VMA | `memblock` 外 | PBE コピー後に `os_unmap_memory` + `_PAGE_NEEDSYNC` + `um_tlb_sync(&init_mm)` で再構築。 |

### 5.3 リストア処理フロー（`arch/um/kernel/hibernate.c`）

```mermaid
flowchart LR
    A["新しい vmlinuz.um 起動 (~30ms)<br/>__nosavedata ホスト FD 初期化"] --> B["late_initcall_sync:<br/>vmstate.img を LZ4 展開し<br/>snapshot_write_next() へロード"]
    B --> C["swsusp_arch_resume():<br/>安全な physmem スタックへ切替し<br/>PBE ページをコピー"]
    C --> D["init_mm vmalloc 再構築<br/>(os_unmap + _PAGE_NEEDSYNC + um_tlb_sync)"]
    D --> E["longjmp() で復元済み<br/>vmap スタックへ復帰"]
    E --> F["syscore_resume() + dpm_resume():<br/>時刻同期・epoll 再登録・vec0 再接続"]
    F --> G["PM_POST_RESTORE 通知:<br/>hostfs パス再配置 & FD 再オープン"]
    G --> H["uml_mm_restore_userspace():<br/>mm_list スタブ再生成 + flush_tlb_mm"]
    H --> I["thaw_processes() +<br/>uml-restore.ok 書き出し"]
```

`arch/um` は `HAVE_ARCH_VMAP_STACK` を有効化しているため、`swsusp_arch_resume()` はまず線形の `get_safe_page()`（`physmem` 内）へ `%rsp` を切り替えた上で全 PBE ページ復元と `init_mm` `vmalloc` 再構築を完了し、その後に `longjmp()` で復元済み `vmap` スタックへ戻ります。また `timekeeping_resume()` によりゲストの壁時計（`CLOCK_REALTIME`）はホスト現在時刻へ自動同期されます。

### 5.4 `fs/hostfs` の C/R 対応（パス再配置・FD 再オープン・`.minc-orphan`）

1. **ルートパス再配置**: リストア起動時の `hostfs=` 引数を `__nosavedata` 変数 `resume_hostfs_root` に保持し、`PM_POST_RESTORE` でマウント済み全 `hostfs` スーパーブロックの `host_root_path` を新しいコンテナディレクトリへ書き換えます。
2. **オープン FD 再オープン**: `PM_HIBERNATION_PREPARE` でダーティページをフラッシュし、`PM_POST_RESTORE`（全ユーザタスク凍結中）に開いている全 inode（`hi->fd != -1`）を新パス（または `orphan_path`）で再オープンします（`hostfs` は位置指定 `pread`/`pwrite` を使うため `f_pos` 同期不要）。
3. **unlink 済みオープンファイルの保持**:
   - 開いたままのファイルに対する `hostfs_unlink()`（または上書き `rename`）を検出すると、即座にホストから消さず `<mount_root>/.minc-orphan/<seq>-<ino>` へ原子的リネームします（別バインドマウント越しで `-EXDEV` の場合は同一ディレクトリ内の `.hostfs_deleted_<seq>_<ino>` へフォールバック）。
   - `dentry_name()` と `inode_name()` が `orphan_full_name()` を優先参照するため、`/proc/self/fd/N` 経由の読み書きや権限チェックも正常に継続します。
   - `hostfs_readdir()` は `.minc-orphan` および `.hostfs_deleted_*` を隠蔽するため、コンテナ側からは見えなくなり `rmdir` も阻害しません。最後の FD が閉じられた `hostfs_evict_inode()` 時に即座に実体ファイルを削除します。
   - `$MINC_TMPDIR/root/.minc-orphan/` は OverlayFS の `storage/.minc-orphan/` に実体化されるため、`cp -a storage/`（名前付きスナップショット）や `rsync`/`tar`（`marten migrate --cold`）で自動的に複製・転送され、`marten commit` では自動除外されます。

---

## 6. MINCS 統合アーキテクチャ（純粋 POSIX `#!/bin/sh`）

### 6.1 チェックポイント格納レイアウト（CRIU との共存）

```text
$MINC_TMPDIR/
├── settings                    # 保存済み MINC_* 設定（MINC_QEMU=1, MINC_ARCH=um 等）
├── vm.meta                     # UML ランタイム情報（vm_mem, vmlinuz_sha256, um_seccomp, um_ncpus）
├── vm.sockdir                  # 短縮ランタイムソケットディレクトリ（/tmp/minc-uml-XXXXXX）
├── pid                         # minc-core スーパバイザ PID
├── log / debug                 # コンテナ標準出力・カーネルデバッグログ（con1 / con0）
├── storage/                    # OverlayFS upperdir（必要時 .minc-orphan/ を含む）
└── checkpoints/
    └── <ckpt_name>/
        ├── meta                # format_version='1', backend='uml', arch='um', host_arch='x86_64',
        │                       # vmlinuz_sha256='...', vm_mem='128M', timestamp='...', leave_running='0|1',
        │                       # has_storage_snapshot='0|1', pre_dumps='0'
        ├── log                 # コンソールログのスナップショット
        ├── storage/            # 独立 upperdir コピー（--leave-running または名前付き時）
        └── uml/
            └── vmstate.img     # カーネルが出力する LZ4 圧縮ハイバネーションイメージ
```

### 6.2 コンポーネント一覧

| ファイル | 役割 |
| :--- | :--- |
| **[libexec/minc-mconsole](../../libexec/minc-mconsole)** | 純粋 POSIX `#!/bin/sh` 製の UML `mconsole` v2 データグラムクライアント（`socat UNIX-SENDTO` + `od` + 8進 `printf`、`python3` / `uml_mconsole` フォールバック付き）。 |
| **[libexec/minc-moult](../../libexec/minc-moult)** | `UNIX_PATH_MAX`（108 バイト）を回避する短縮 `/tmp/minc-uml-XXXXXX`（`umid=vm`）を割り当てて `vm.sockdir` / `vm.meta` を記録。ルートレス `vec0:transport=raw` を固定 MAC `02:55:4d:4c:00:01` で `pasta` の `umlnet0` TAP へ直接接続（外側 TAP の IPv6 を無効化）し、リストア時は `uml_restore=` / `uml_restore_ready=` を付与（`ip=` は省略して競合を防止）。 |
| **[libexec/minc-exec](../../libexec/minc-exec)** | UML 用 `pasta` に `--ns-mac-addr 02:55:4d:4c:00:01 --no-splice -4` を渡してインバウンド `-p` 転送を有効化。ルートレス VM モードでは委譲 Cgroup 作成をスキップし `--mem-limit` を VM RAM に直結。終了トラップで `vm.sockdir` を確実に掃除。 |
| **[libexec/minc-core](../../libexec/minc-core)** | `MINC_UML_RESTORE` 指定時に既存の `run.sh` 上書きをスキップ。 |
| **[libexec/minc-porter](../../libexec/minc-porter)** | `checkpoint`, `restore`, `--export`/`--import`, `--list`, ルートレス SSH `migrate --cold` の `uml` バックエンドを実装。`vmlinuz.um` SHA-256 検証および subuid 安全な `cp_a_safe` / `tar` ヘルパを搭載。 |
| **[libexec/minc-farm](../../libexec/minc-farm)** & **[libexec/minc-appraiser](../../libexec/minc-appraiser)** | CRIU と並列で `checkpoints/*/uml/vmstate.img` を認識し、`inspect` / `inspect --json` に `backend=uml` を出力。`commit` 時に `.minc-orphan` / `.hostfs_deleted_*` を除外。 |
| **[ermine-breeder](../../ermine-breeder)** | `ARCH=um` ビルド時に `CONFIG_SWAP`, `CONFIG_HIBERNATION`, `CONFIG_HIBERNATION_COMP_LZ4`, `CONFIG_UML_CHECKPOINT` を有効化。 |

---

## 7. 実測パフォーマンスと自動テスト

Linux 7.0 ホスト（`x86_64`、非特権ユーザ `uid=1000`、`mem=128M`、`/dev/kvm` なし、CRIU なし）での実測値：

| 操作 | 実測結果 |
| :--- | :--- |
| カーネル単体 停止チェックポイント（UP `ncpus=1` ptrace） | **約 123 ms** / **3.2 MiB**（LZ4） |
| カーネル単体 リストア（UP `ncpus=1`、`hostfs` 再配置含む） | **約 642 ms** |
| カーネル単体 停止チェックポイント（SMP `ncpus=2 seccomp=auto`） | **約 430 ms** / **2.9 MiB**（LZ4） |
| カーネル単体 リストア（SMP `ncpus=2`、`hostfs` 再配置含む） | **約 331 ms** |
| スタンドアロンエクスポートアーカイブ（`--standalone --export`） | **約 4.0 MiB**（`.tar.gz`） |
| ルートレス SSH Cold マイグレーション（`marten migrate --cold`, `stop_and_copy`） | **約 1220 ms** |

ルートレス自動テストスイート：[test.d/04_features/18_uml_checkpoint_restore.sh](../../test.d/04_features/18_uml_checkpoint_restore.sh)

```sh
# POSIX 構文チェック
./runtests.sh test.d/04_features/00_posix_syntax.sh

# ルートレス UML C/R・ポート再バインド・ロールバック・Cold マイグレーション自動テスト
./runtests.sh --rootless test.d/04_features/18_uml_checkpoint_restore.sh
```

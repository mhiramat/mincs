# MINCS コンテナマイグレーション・SSH 設定ガイド

> **ナビゲーション**: [README](../../README.md) | [設計思想・アーキテクチャ](./DESIGN.md) | [フロントエンド CLI](./frontends.md) | [バックエンドモジュール](./backends.md) | [ルートレス UML C/R ガイド](./rootless-um-snapshot.md) | [English Version](../migration.md)

このドキュメントでは、`marten migrate` を用いて稼働中の MINCS コンテナを別ホストへ移行（コールドマイグレーション／ライブマイグレーション）するための事前インストール要件、CRIU の導入・ソースビルド手順、移行先 SSH サーバおよび最小権限 `sudoers` の設定手順を解説します。

---

## 1. 概要：コールド移行とライブ移行

MINCS のマイグレーション機能（`marten migrate` / `libexec/minc-porter`）は、**1 本の多重化 SSH 接続（`ControlMaster`）** 上ですべてのデータ転送と制御を完結させます。CRIU の `page-server` 用に別ポートを開放する必要はなく、ホスト間は **TCP 22 番（SSH）のみ** が疎通していれば動作します。

| モード | オプション | 動作概要 | 用途 |
| :--- | :--- | :--- | :--- |
| **ライブ移行**（Pre-Copy、既定） | `--live` | コンテナを**動かしたまま** `criu pre-dump --track-mem` を反復実行（`--iterations N`、既定 `2`）してメモリイメージを段階転送し、最後に短時間だけ停止してダーティページ差分を送り移行先で再開。`mem_dirty_track` 非対応時や `pre-dump` 失敗時は自動で `--cold` へフォールバック。 | 汎用（既定）。停止時間を最小化しつつ安全に移行。 |
| **コールド移行** | `--cold` | コンテナ稼働中に不足ベースイメージ層と `storage/` を事前同期したあと停止・ダンプし、最終差分と CRIU イメージを転送して移行先で再開。 | `pre-dump` の追加メモリ・一時ディスク消費を避けたい場合。 |

```text
移行元 (Host A)                            移行先 (Host B / SSH)
===============                            =====================
1. probe (arch, CRIU, dirty_track, rsync)  -->  marten _migrate probe
2. 不足ベースイメージ層のみ事前転送         -->  marten _migrate recv-layer
3. 移行先コンテナディレクトリ確保           -->  marten _migrate init
4. storage/ 初回事前同期 (稼働中のまま)     -->  rsync / marten _migrate recv-subdir
5. [--live] 反復 pre-dump (1..N 回)        -->  marten _migrate recv-subdir predump
   --- 最短の停止〜再開ウィンドウ ---
6. 最終 criu dump (元コンテナ停止)
7. 最終 storage/ 差分 + meta + criu/ 転送  -->  marten _migrate recv-subdir
8. post-resume 完了を同期待機              <--  marten _migrate finish (restore)
```

---

## 2. 事前要件とインストール（移行元・移行先の双方）

移行元（Host A）と移行先（Host B）の双方に以下が必要です。

1. **CPU アーキテクチャ一致**: 双方の `uname -m` が一致していること（例：`x86_64` → `x86_64`、`aarch64` → `aarch64`）。
2. **Linux カーネル機能**:
   - `CONFIG_CHECKPOINT_RESTORE=y`（および Namespace / OverlayFS サポート）
   - `--live`（`pre-dump --track-mem`）を使う場合は `CONFIG_MEM_SOFT_DIRTY=y`（`criu check --feature mem_dirty_track` で確認可能）
   - コンテナは FUSE ではなくカーネル OverlayFS かつ `pivot_root` で動作していること（`chroot` フォールバック不可）。
3. **必要な OS パッケージ**（双方）:
   - `util-linux`, `iproute2`, `nftables`（または `iptables`）, `tar`, `jq`, `curl`
   - 移行元：`openssh-client` ／ 移行先：`openssh-server`
   - `rsync`（双方にあれば `storage/` を高速増分転送。無い環境では自動的に `tar` over SSH へフォールバック）
4. **実行権限**: CRIU のダンプ・リストアには **root 権限**（移行元は `sudo`、移行先は `root` または `sudo -n`）が必要です。
5. **対象コンテナの条件**:
   - バックグラウンドモード（`-B` / `--background`）で起動されていること
   - 永続ディレクトリを持つこと（`marten` 管理イメージ `-r <image>` または `-k`/`-t`）
   - 標準のネイティブコンテナであること（`--um` / `--qemu` の**ルートレス・CRIU レス C/R およびマイグレーション**については [ルートレス QEMU C/R & Live Migration ガイド](./rootless-qemu-snapshot.md)（`--live` 対応）または [ルートレス UML C/R ガイド](./rootless-um-snapshot.md)（コールド移行）を参照）

### 2.1 MINCS のシステムインストール

非対話 SSH や `sudo` 配下から `marten` を解決できるよう、**移行元・移行先の双方**で `/usr/local` へシステムインストールします。

```sh
sudo ./install.sh --system
```

確認：

```sh
command -v marten
# -> /usr/local/bin/marten
```

### 2.2 CRIU のインストールまたはソースビルド

#### 方法 A：ディストリビューションパッケージを使う場合

```sh
# Debian
sudo apt update && sudo apt install -y criu

# Fedora / RHEL
sudo dnf install -y criu
```

#### 方法 B：ソースからビルドする場合（Ubuntu 24.04+ 等で `apt` 候補が無い場合）

```sh
# 1. ビルド依存パッケージを導入（Ubuntu / Debian）
sudo apt update && sudo apt install -y \
  build-essential pkg-config git \
  protobuf-c-compiler libprotobuf-c-dev \
  protobuf-compiler libprotobuf-dev python3-protobuf \
  libnl-3-dev libnl-route-3-dev libnet1-dev \
  libcap-dev libbsd-dev libaio-dev uuid-dev \
  libgnutls28-dev libnftables-dev liblz4-dev

# 2. CRIU を取得してビルド
git clone https://github.com/checkpoint-restore/criu.git
make -C criu -j"$(nproc)" criu/criu

# 3. /usr/local/sbin/criu へインストール（任意で --remote-criu / MINC_CRIU_BIN 指定も可）
sudo make -C criu install-criu
```

> **補足**: `sudo` は `secure_path` により環境変数の `PATH` をリセットします。`criu` は `/usr/sbin`、`/usr/local/sbin`、`/usr/bin`、`/usr/local/bin` のいずれかに配置するか（MINCS は `/usr/sbin` と `/sbin` を自動補完します）、`--remote-criu /path/to/criu` で明示指定してください。

#### CRIU カーネル対応チェック

**双方のホスト**で以下を確認します。

```sh
sudo criu check
# "Looks good." かつ終了コード 0 であれば OK

sudo criu check --feature mem_dirty_track
# 終了コード 0     -> --live（反復 pre-dump）対応
# 終了コード非 0   -> --cold のみ対応
```

---

## 3. 移行先 SSH サーバの設定手順

`marten migrate` はパスワードプロンプトによるハングを防ぐため `ssh -o BatchMode=yes` で接続します。したがって **SSH 公開鍵認証** が必須です。

### 3.1 `openssh-server` の導入とファイアウォール設定

移行先ホストで SSH サーバを有効化します：

```sh
sudo apt install -y openssh-server
sudo systemctl enable --now ssh
```

ファイアウォールがある場合は、移行元からの **TCP 22 番のみ** 許可します（CRIU 用の追加ポート開放は不要です）：

```sh
# ufw の例
sudo ufw allow from <移行元IP> to any port 22 proto tcp
```

### 3.2 推奨構成：専用非特権ユーザー＋最小権限 `sudoers`

`root` での直接 SSH ログインを許可せず、専用の非特権ユーザー（例：`minc-migrator`）と最小限の `NOPASSWD` `sudoers` ルールを組み合わせる構成を推奨します。

1. **移行先で専用ユーザーを作成する**:

   ```sh
   sudo useradd -r -m -s /bin/sh minc-migrator
   sudo install -d -m 700 -o minc-migrator -g minc-migrator /home/minc-migrator/.ssh
   ```

2. **SSH 鍵ペアの作成と公開鍵の登録**:

   移行元ホスト（`sudo marten migrate` を実行するユーザー、例：`root`）で専用鍵を作成し、公開鍵を表示します：

   ```sh
   sudo ssh-keygen -t ed25519 -N "" -f /root/.ssh/id_mincs_migrate
   sudo cat /root/.ssh/id_mincs_migrate.pub
   ```

   移行先ホストの `/home/minc-migrator/.ssh/authorized_keys` へ登録します：

   ```sh
   cat << 'EOF' | sudo tee -a /home/minc-migrator/.ssh/authorized_keys
   ssh-ed25519 AAAA... mincs-migrate
   EOF
   sudo chmod 600 /home/minc-migrator/.ssh/authorized_keys
   sudo chown minc-migrator:minc-migrator /home/minc-migrator/.ssh/authorized_keys
   ```

3. **SSH 接続の硬化設定（推奨）**:

   移行先ホストに `/etc/ssh/sshd_config.d/90-mincs-migrate.conf` を作成し、構文検査のうえ `sshd` をリロードします：

   ```sh
   cat << 'EOF' | sudo tee /etc/ssh/sshd_config.d/90-mincs-migrate.conf
   Match User minc-migrator
       PasswordAuthentication no
       KbdInteractiveAuthentication no
       PubkeyAuthentication yes
       AllowTcpForwarding no
       X11Forwarding no
       AllowAgentForwarding no
   EOF
   sudo sshd -t && sudo systemctl reload ssh
   ```

4. **最小権限 `sudoers` の設定**:

   移行先ホストに `/etc/sudoers.d/mincs-migrate` を作成し（`/usr/bin/marten` に配置した場合はパスを合わせてください）、権限を `0440` に設定して `visudo -cf` で構文検証します：

   ```sh
   cat << 'EOF' | sudo tee /etc/sudoers.d/mincs-migrate
   minc-migrator ALL=(root) NOPASSWD: /usr/local/bin/marten, /usr/bin/rsync
   EOF
   sudo chmod 440 /etc/sudoers.d/mincs-migrate
   sudo visudo -cf /etc/sudoers.d/mincs-migrate
   ```

   > **セキュリティ上の工夫**: `marten migrate --remote-sudo` は `--mincs-dir` や `--criu` を環境変数ではなく CLI 引数として `marten _migrate` へ渡すため、`sudo` の標準セキュリティ機能である `env_reset` を緩める必要がありません。また `sudoers` から `/usr/bin/rsync` を外した場合でも、自動的に `marten _migrate recv-subdir` 経由の `tar` 転送へフォールバックします。

### 3.3 簡易構成（ラボ・閉域環境向け）：鍵認証のみ許可した `root` SSH

信頼された閉域環境では、移行先の `/etc/ssh/sshd_config.d/90-mincs-root.conf` で公開鍵認証のみの root ログインを使うこともできます：

```sh
cat << 'EOF' | sudo tee /etc/ssh/sshd_config.d/90-mincs-root.conf
PermitRootLogin prohibit-password
PasswordAuthentication no
EOF
sudo sshd -t && sudo systemctl reload ssh
```

その後 `/root/.ssh/authorized_keys`（`0600`）へ公開鍵を配置します。この場合 `--remote-sudo` は不要です。

### 3.4 初回ホスト鍵の登録

`BatchMode=yes` では初回接続時のホスト鍵確認プロンプトに応答できないため、事前に 1 度だけ接続して `known_hosts` に登録します：

```sh
sudo ssh -i /root/.ssh/id_mincs_migrate minc-migrator@hostB true
```

---

## 4. 実行例と事前診断

### 4.1 事前診断（`--check`）

コンテナを一切止めずに、SSH 接続・`sudo`・CRIU・`mem_dirty_track`・アーキテクチャ・不足レイヤーを確認できます：

```sh
sudo marten migrate --check --remote-sudo -i /root/.ssh/id_mincs_migrate \
  myweb minc-migrator@hostB
```

### 4.2 ライブマイグレーション（既定）

反復 `pre-dump` を使って停止時間を最小化しつつ移行します（`mem_dirty_track` 非対応時は自動で `--cold` へフォールバックし、移行元コンテナは安全のため `CHECKPOINTED` 状態で保持されます）：

```sh
sudo marten migrate --remote-sudo -i /root/.ssh/id_mincs_migrate \
  myweb minc-migrator@hostB
```

### 4.3 オプション指定（反復回数・ロールバック・移行元削除）

`pre-dump` を最大 3 回反復（収束時は自動打ち切り）し、移行先で復元失敗した場合は `--rollback` で元ホストを自動再開、移行完了後は `--remove-source` で元コンテナを削除する例です：

```sh
sudo marten migrate --iterations 3 --pre-dump-mode read \
  --rollback --remove-source \
  --remote-sudo -i /root/.ssh/id_mincs_migrate \
  myweb minc-migrator@hostB
```

### 4.4 コールドマイグレーション（`--cold` で `pre-dump` を省略）

```sh
sudo marten migrate --cold --remote-sudo -i /root/.ssh/id_mincs_migrate \
  myweb minc-migrator@hostB
```

### 4.5 移行先でのコンテナ名・ポート・バインドマウント上書き

```sh
sudo marten migrate --remote-sudo \
  --name myweb-prod \
  -p 18080:80 \
  -b /srv/hostB/data:/var/lib/app \
  myweb minc-migrator@hostB
```

### 4.6 ローカルでの段階的 `pre-dump` 操作

`marten checkpoint --pre-dump` を単体で実行することもできます：

```sh
sudo marten checkpoint --pre-dump myweb
sudo marten checkpoint --pre-dump myweb
sudo marten checkpoint myweb
sudo marten checkpoint --standalone --export myweb.ckpt.tar.gz myweb
```

---

## 5. ネットワーク・バインドマウント・TCP ソケットの注意点

- **待受ソケット (`0.0.0.0` / `::`)**: ワイルドカード待受の TCP/UDP サーバソケットは `--cold` / `--live` ともにそのまま移行・再開できます。移行先では `minc-dens` が `mincbr0` 上の新しい IP（および `-p` の DNAT ルール）を割り当て、`--inherit-fd fd[3]:minc_net` で復元プロセスへ引き継ぎます。※アプリが旧コンテナ固有 IP（例: `192.168.139.2:80`）へ直接 bind している場合は、移行先で別 IP になると復元失敗します。
- **確立済み TCP 接続 (`ESTABLISHED`)**:
  - **オプション未指定（既定）**: 通信中の TCP ソケットが存在する場合、CRIU は安全のためダンプをエラー停止します。
  - **`--tcp-close`（IP が変わる異ホスト移行での推奨）**: 通信中のソケットをクリーンな切断状態（`ECONNRESET` / `EOF`）として復元し、クライアントやコネクションプールが即座に再接続できるようにします。
  - **`--tcp-established`**: Linux カーネルの `TCP_REPAIR` により送受信キューやシーケンス番号を保ったまま復元しますが、標準の `-n dens`（ホスト側 NAT / `mincbr0`）で異ホスト移行すると、外部クライアントは引き続き移行元ホスト宛に通信し（`RST` 返却）、NAT の `conntrack` 状態も引き継げないため通信継続できません。`--tcp-established` が有効に機能するのは以下のケースです：
    1. コンテナ内のループバック通信（`127.0.0.1`：クライアント・サーバ双方が一緒に移動する構成）
    2. 同一ホスト上での一時停止・再開（`marten checkpoint` → `marten restore`）
    3. VLAN / VXLAN / 共有 L2 ブリッジ / BGP Anycast 等と `--net raw,<IF>` で移行前後で同一のルーティング可能 IP を維持できる環境
- **UDP ソケット**: そのまま復元されます。最終停止ウィンドウ中に到着したパケットはロストするため、上位プロトコル（QUIC や DNS リトライ等）の再送により回復します。
- **Unix ドメインソケット (`AF_UNIX`)**: コンテナ内部で完結するソケット（例: `nginx` ↔ `php-fpm`）はそのまま移行できますが、ホスト側デーモンへ接続中のソケット（`-b` で共有したホストソケットや `-X` X11 等）は移行不可です。
- **外部バインドマウント (`-b HOST:CONT`)**: 移行先にも同じホストパスが存在するか、`-b 新ホストパス:CONT` で差し替えてください。

---

## 6. 1 台のマシンでのループバック検証レシピ

実機 1 台だけでも `--remote-mincs-dir` を分けることで `localhost` 宛の実 SSH ライブ移行をテストできます：

```sh
# 1. localhost への SSH 鍵認証を確認
sudo ssh "$(whoami)@localhost" true

# 2. 別ストア (/tmp/mincs-dst) へライブ移行
sudo marten migrate --live --remote-sudo \
  --remote-mincs-dir /tmp/mincs-dst \
  --name counter-b \
  counter "$(whoami)@localhost"

# 3. 移行先ストア側の状態とログ継続を確認
sudo MINCS_DIR=/tmp/mincs-dst marten lc
sudo MINCS_DIR=/tmp/mincs-dst marten logs counter-b
```

---

## 7. トラブルシューティング

| 現象 | 主な原因 | 対処 |
| :--- | :--- | :--- |
| `Permission denied (publickey)` | 鍵未登録または `BatchMode=yes` でパスフレーズ入力不可 | パスフレーズ無しの鍵を `authorized_keys` に登録し、`ssh -o BatchMode=yes user@host true` を確認。 |
| `Host key verification failed` | 移行先のホスト鍵が `known_hosts` に未登録 | 事前に `sudo ssh user@host true` を 1 回実行して鍵を登録。 |
| `sudo: a password is required` | `/etc/sudoers.d/` に `NOPASSWD` 設定が無い | `NOPASSWD: /usr/local/bin/marten, /usr/bin/rsync` を設定し `visudo -cf` で確認。 |
| `CRIU is missing or failed 'criu check'` | `criu` が見つからない、またはカーネル機能不足 | `/usr/local/sbin` 等に配置するか `--remote-criu` を指定し、`criu check` を確認。 |
| `mem_dirty_track unsupported; falling back to --cold` | カーネルで `CONFIG_MEM_SOFT_DIRTY` が無効 | 既定の `--cold` を使うか、カーネルで `CONFIG_MEM_SOFT_DIRTY=y` を有効化。 |
| `CRIU does not support FUSE root filesystems` | ルートレスの `fuse-overlayfs` 上でコンテナを起動した | コンテナの起動・移行を `root`（`sudo minc ...`）で実行。 |

"""Helper functions for building clean, high-clarity technical slides and inline SVGs."""

import html
import re


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def highlight_shell(code: str) -> str:
    """Lightweight static syntax highlighter for POSIX shell & minc --debug logs."""
    lines = code.strip("\n").split("\n")
    out = []
    keywords = (
        "if", "then", "else", "elif", "fi", "for", "in", "do", "done",
        "while", "case", "esac", "export", "unset", "exec", "return", "exit", "set",
    )
    cmds = (
        "minc", "marten", "polecat", "ermine-breeder", "unshare", "mount", "umount",
        "pivot_root", "chroot", "setpriv", "nsenter", "ip", "nft", "iptables",
        "pasta", "slirp4netns", "fuse-overlayfs", "criu", "qemu-system-x86_64",
        "qemu-img", "virtiofsd", "mksquashfs", "mke2fs", "strace", "readelf",
        "curl", "jq", "socat", "ssh", "rsync", "tar", "systemd-run", "chpst",
        "switch_root", "hwclock", "nc", "sudo", "mkdir", "rm", "cp", "cat", "echo", "printf",
    )
    kw_re = re.compile(r"\b(" + "|".join(keywords) + r")\b")
    cmd_re = re.compile(r"(?<![\w/-])(" + "|".join(re.escape(c) for c in cmds) + r")(?=\s|$)")

    for raw in lines:
        s = esc(raw)
        stripped = raw.lstrip()
        if stripped.startswith("#"):
            out.append(f'<span class="tok-com">{s}</span>')
            continue
        if stripped.startswith("+ :"):
            out.append(f'<span class="tok-trc">{s}</span>')
            continue
        if stripped.startswith("UID=") or stripped.startswith("TICK=") or stripped.startswith("REQ=") or stripped.startswith("HTTP/") or stripped.startswith("Migrated ") or stripped.startswith("Checkpointed ") or stripped.startswith("Restored "):
            out.append(f'<span class="tok-out">{s}</span>')
            continue

        # Split trailing comment safely (only # preceded by space)
        comment_part = ""
        m_com = re.search(r"(\s+#.*)$", raw)
        if m_com and not stripped.startswith("+ "):
            code_part = esc(raw[:m_com.start()])
            comment_part = f'<span class="tok-com">{esc(m_com.group(1))}</span>'
        else:
            code_part = s

        # Highlight quoted strings, variables, flags, keywords, commands
        code_part = re.sub(r"(&quot;[^&]*?&quot;|&#x27;[^&]*?&#x27;)", r'<span class="tok-str">\1</span>', code_part)
        code_part = re.sub(r"(\$\{[A-Za-z0-9_:-]+\}|\$[A-Za-z0-9_@*#?$]+)", r'<span class="tok-var">\1</span>', code_part)
        code_part = re.sub(r"(?<= )(--?[a-zA-Z0-9][a-zA-Z0-9_-]*)", r'<span class="tok-flg">\1</span>', code_part)
        code_part = kw_re.sub(r'<span class="tok-kw">\1</span>', code_part)
        code_part = cmd_re.sub(r'<span class="tok-cmd">\1</span>', code_part)
        out.append(code_part + comment_part)
    return "\n".join(out)


def code_block(code: str, title: str = "sh", size: str = "") -> str:
    cls = f"code-block {size}".strip()
    highlighted = highlight_shell(code)
    return (
        f'<div class="code-wrap">'
        f'<div class="code-header"><span>{esc(title)}</span>'
        f'<button class="copy-btn" type="button">Copy</button></div>'
        f'<pre class="{cls}"><code>{highlighted}</code></pre>'
        f'</div>'
    )


def callout(kind: str, label: str, body_html: str) -> str:
    return f'<div class="callout {kind}"><strong class="label">{esc(label)}</strong>{body_html}</div>'


def card(title: str, body_html: str, tone: str = "") -> str:
    cls = f"card {tone}".strip()
    return f'<div class="{cls}"><div class="card-title">{title}</div>{body_html}</div>'


def diagram_box(svg: str, caption: str = "") -> str:
    cap = f'<div class="diagram-cap">{esc(caption)}</div>' if caption else ""
    return f'<div class="diagram-box">{svg}{cap}</div>'


def steps_list(items: list) -> str:
    rows = []
    for i, text in enumerate(items, 1):
        rows.append(
            f'<div class="step-item">'
            f'<div class="step-num">{i}</div>'
            f'<div class="step-text">{text}</div>'
            f'</div>'
        )
    return '<div class="steps-list">' + "".join(rows) + '</div>'


def table_html(headers: list, rows: list, compact: bool = False) -> str:
    cls = "tbl compact" if compact else "tbl"
    ths = "".join(f"<th>{h}</th>" for h in headers)
    trs = []
    for row in rows:
        tds = "".join(f"<td>{c}</td>" for c in row)
        trs.append(f"<tr>{tds}</tr>")
    return f'<table class="{cls}"><thead><tr>{ths}</tr></thead><tbody>{"".join(trs)}</tbody></table>'


# --- Inline SVG Architecture & Technical Diagrams ---

SVG_DEFS = """
<defs>
  <marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
    <path d="M 0 1 L 10 5 L 0 9 z" fill="#4f46e5"/>
  </marker>
  <marker id="arr-teal" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
    <path d="M 0 1 L 10 5 L 0 9 z" fill="#0f766e"/>
  </marker>
  <marker id="arr-slate" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
    <path d="M 0 1 L 10 5 L 0 9 z" fill="#475569"/>
  </marker>
  <marker id="arr-amber" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
    <path d="M 0 1 L 10 5 L 0 9 z" fill="#b45309"/>
  </marker>
</defs>
"""


def svg_cover_architecture() -> str:
    return f'''<svg viewBox="0 0 480 390" xmlns="http://www.w3.org/2000/svg" style="font-family:var(--font-sans);">
{SVG_DEFS}
<rect x="10" y="10" width="460" height="370" rx="14" fill="#ffffff" stroke="#c7d2fe" stroke-width="2"/>
<text x="240" y="38" text-anchor="middle" font-size="13" font-weight="800" fill="#3730a3">MINCS Full-Stack Architecture (POSIX #!/bin/sh)</text>

<!-- Frontends -->
<rect x="26" y="52" width="428" height="66" rx="8" fill="#eef2ff" stroke="#818cf8" stroke-width="1.5"/>
<text x="38" y="70" font-size="11" font-weight="800" fill="#3730a3">FRONTENDS (CLI)</text>
<rect x="38" y="78" width="92" height="30" rx="5" fill="#4f46e5"/><text x="84" y="97" text-anchor="middle" font-size="12" font-weight="700" fill="#fff">minc</text>
<rect x="142" y="78" width="92" height="30" rx="5" fill="#4f46e5"/><text x="188" y="97" text-anchor="middle" font-size="12" font-weight="700" fill="#fff">marten</text>
<rect x="246" y="78" width="92" height="30" rx="5" fill="#4f46e5"/><text x="292" y="97" text-anchor="middle" font-size="12" font-weight="700" fill="#fff">polecat</text>
<rect x="350" y="78" width="92" height="30" rx="5" fill="#4f46e5"/><text x="396" y="97" text-anchor="middle" font-size="11.5" font-weight="700" fill="#fff">ermine-breeder</text>

<!-- Arrows down -->
<line x1="84" y1="118" x2="84" y2="140" stroke="#4f46e5" stroke-width="2" marker-end="url(#arr)"/>
<line x1="188" y1="118" x2="188" y2="140" stroke="#4f46e5" stroke-width="2" marker-end="url(#arr)"/>
<line x1="292" y1="118" x2="292" y2="140" stroke="#4f46e5" stroke-width="2" marker-end="url(#arr)"/>
<line x1="396" y1="118" x2="396" y2="140" stroke="#4f46e5" stroke-width="2" marker-end="url(#arr)"/>

<!-- Backends -->
<rect x="26" y="144" width="428" height="122" rx="8" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.5"/>
<text x="38" y="162" font-size="11" font-weight="800" fill="#334155">BACKENDS (libexec/minc-* : 15 Modules)</text>
<rect x="38" y="170" width="96" height="24" rx="4" fill="#ffffff" stroke="#6366f1"/><text x="86" y="186" text-anchor="middle" font-size="11" font-weight="700" fill="#1e1b4b">minc-exec</text>
<rect x="142" y="170" width="96" height="24" rx="4" fill="#ffffff" stroke="#6366f1"/><text x="190" y="186" text-anchor="middle" font-size="11" font-weight="700" fill="#1e1b4b">minc-core</text>
<rect x="246" y="170" width="96" height="24" rx="4" fill="#ffffff" stroke="#6366f1"/><text x="294" y="186" text-anchor="middle" font-size="11" font-weight="700" fill="#1e1b4b">minc-coat</text>
<rect x="350" y="170" width="92" height="24" rx="4" fill="#ffffff" stroke="#6366f1"/><text x="396" y="186" text-anchor="middle" font-size="11" font-weight="700" fill="#1e1b4b">minc-leash</text>

<rect x="38" y="201" width="96" height="24" rx="4" fill="#f0fdfa" stroke="#0f766e"/><text x="86" y="217" text-anchor="middle" font-size="11" font-weight="700" fill="#0f766e">minc-cage</text>
<rect x="142" y="201" width="96" height="24" rx="4" fill="#f0fdfa" stroke="#0f766e"/><text x="190" y="217" text-anchor="middle" font-size="11" font-weight="700" fill="#0f766e">minc-dens</text>
<rect x="246" y="201" width="96" height="24" rx="4" fill="#f0fdfa" stroke="#0f766e"/><text x="294" y="217" text-anchor="middle" font-size="11" font-weight="700" fill="#0f766e">minc-farm</text>
<rect x="350" y="201" width="92" height="24" rx="4" fill="#f0fdfa" stroke="#0f766e"/><text x="396" y="217" text-anchor="middle" font-size="11" font-weight="700" fill="#0f766e">minc-smuggler</text>

<rect x="38" y="232" width="96" height="24" rx="4" fill="#fffbeb" stroke="#b45309"/><text x="86" y="248" text-anchor="middle" font-size="11" font-weight="700" fill="#92400e">minc-trapper</text>
<rect x="142" y="232" width="96" height="24" rx="4" fill="#fffbeb" stroke="#b45309"/><text x="190" y="248" text-anchor="middle" font-size="11" font-weight="700" fill="#92400e">minc-moult</text>
<rect x="246" y="232" width="96" height="24" rx="4" fill="#fffbeb" stroke="#b45309"/><text x="294" y="248" text-anchor="middle" font-size="11" font-weight="700" fill="#92400e">minc-porter</text>
<rect x="350" y="232" width="92" height="24" rx="4" fill="#fffbeb" stroke="#b45309"/><text x="396" y="248" text-anchor="middle" font-size="10.5" font-weight="700" fill="#92400e">qmp / mconsole</text>

<!-- Arrow down -->
<line x1="240" y1="266" x2="240" y2="290" stroke="#475569" stroke-width="2" marker-end="url(#arr-slate)"/>

<!-- Kernel Primitives -->
<rect x="26" y="294" width="428" height="72" rx="8" fill="#0f172a"/>
<text x="38" y="313" font-size="11" font-weight="800" fill="#93c5fd">LINUX KERNEL &amp; HYPERVISOR PRIMITIVES</text>
<text x="38" y="334" font-size="10.2" fill="#e2e8f0">Namespaces (mnt/pid/uts/ipc/net/user/cg) · OverlayFS · pivot_root · Cgroups v2</text>
<text x="38" y="353" font-size="10.2" fill="#67e8f9">Capabilities (setpriv) · pasta/nft · binfmt_misc · CRIU · QEMU/KVM · UML</text>
</svg>'''


def svg_pipeline_4stage() -> str:
    return f'''<svg viewBox="0 0 1160 220" xmlns="http://www.w3.org/2000/svg" style="font-family:var(--font-sans);">
{SVG_DEFS}
<!-- Stage 1 -->
<rect x="10" y="24" width="250" height="168" rx="10" fill="#eef2ff" stroke="#4f46e5" stroke-width="2"/>
<rect x="10" y="24" width="250" height="32" rx="10" fill="#4f46e5"/>
<text x="135" y="45" text-anchor="middle" font-size="13.5" font-weight="800" fill="#fff">Stage 1: minc (Frontend)</text>
<text x="24" y="76" font-size="12.5" fill="#1e293b">• CLI引数解析 → MINC_* 変数</text>
<text x="24" y="96" font-size="12.5" fill="#1e293b">• 非root自動検出 (ROOTLESS=1)</text>
<text x="24" y="116" font-size="12.5" fill="#1e293b">• $MINC_TMPDIR 作成 / farm連携</text>
<text x="24" y="136" font-size="12.5" fill="#1e293b">• EXIT trap (rm_rf_safe) 登録</text>
<text x="24" y="160" font-size="11.5" font-weight="700" fill="#4338ca">[ホスト名前空間 / 呼び出し側]</text>

<line x1="260" y1="108" x2="298" y2="108" stroke="#4f46e5" stroke-width="2.5" marker-end="url(#arr)"/>
<text x="279" y="97" text-anchor="middle" font-size="10.5" font-weight="700" fill="#4f46e5">env</text>

<!-- Stage 2 -->
<rect x="304" y="24" width="256" height="168" rx="10" fill="#f0fdfa" stroke="#0f766e" stroke-width="2"/>
<rect x="304" y="24" width="256" height="32" rx="10" fill="#0f766e"/>
<text x="432" y="45" text-anchor="middle" font-size="13.5" font-weight="800" fill="#fff">Stage 2: minc-exec</text>
<text x="318" y="76" font-size="12.5" fill="#1e293b">• settings保存 / resolv.conf生成</text>
<text x="318" y="96" font-size="12.5" fill="#1e293b">• netns + minc-dens / pasta</text>
<text x="318" y="116" font-size="12.5" fill="#1e293b">• minc-cage (Cgroups) / taskset</text>
<text x="318" y="136" font-size="12.5" fill="#1e293b">• unshare -iumpf -C で境界突入</text>
<text x="318" y="160" font-size="11.5" font-weight="700" fill="#0f766e">[ホスト側リソース準備 &amp; 突入]</text>

<line x1="580" y1="12" x2="580" y2="206" stroke="#be123c" stroke-width="1.5" stroke-dasharray="5,4"/>
<line x1="560" y1="108" x2="598" y2="108" stroke="#be123c" stroke-width="2.5" marker-end="url(#arr)"/>
<rect x="556" y="79" width="48" height="18" rx="4" fill="#fff1f2" stroke="#fda4af" stroke-width="1"/>
<text x="580" y="92" text-anchor="middle" font-size="10.5" font-weight="800" fill="#be123c">NS境界</text>

<!-- Stage 3 -->
<rect x="604" y="24" width="256" height="168" rx="10" fill="#fffbeb" stroke="#b45309" stroke-width="2"/>
<rect x="604" y="24" width="256" height="32" rx="10" fill="#b45309"/>
<text x="732" y="45" text-anchor="middle" font-size="13.5" font-weight="800" fill="#fff">Stage 3: minc-core (PID 1)</text>
<text x="618" y="76" font-size="12.5" fill="#1e293b">• ホストPID記録 (/proc/self/stat)</text>
<text x="618" y="96" font-size="12.5" fill="#1e293b">• hostname + make-rprivate /</text>
<text x="618" y="116" font-size="12.5" fill="#1e293b">• minc-coat (OverlayFS / bind)</text>
<text x="618" y="136" font-size="12.5" fill="#1e293b">• /dev, /proc保護, /sys, /tmp</text>
<text x="618" y="160" font-size="11.5" font-weight="700" fill="#92400e">[新Namespace内ワールド構築]</text>

<line x1="860" y1="108" x2="898" y2="108" stroke="#4f46e5" stroke-width="2.5" marker-end="url(#arr)"/>
<text x="879" y="97" text-anchor="middle" font-size="10.5" font-weight="700" fill="#4f46e5">exec</text>

<!-- Stage 4 -->
<rect x="904" y="24" width="246" height="168" rx="10" fill="#fff1f2" stroke="#be123c" stroke-width="2"/>
<rect x="904" y="24" width="246" height="32" rx="10" fill="#be123c"/>
<text x="1027" y="45" text-anchor="middle" font-size="13.5" font-weight="800" fill="#fff">Stage 4: minc-leash</text>
<text x="918" y="76" font-size="12.5" fill="#1e293b">• minc-hunt (ftrace PID設定)</text>
<text x="918" y="96" font-size="12.5" fill="#1e293b">• pivot_root . .orig + umount -n -l</text>
<text x="918" y="116" font-size="12.5" fill="#1e293b">• setpriv (Caps/UID削減)</text>
<text x="918" y="136" font-size="12.5" fill="#1e293b">• wash(^MINC_) → exec CMD</text>
<text x="918" y="160" font-size="11.5" font-weight="700" fill="#be123c">[隔離完了・ユーザープロセス化]</text>
</svg>'''


def svg_overlayfs() -> str:
    return f'''<svg viewBox="0 0 540 310" xmlns="http://www.w3.org/2000/svg" style="font-family:var(--font-sans);">
{SVG_DEFS}
<!-- Merged view -->
<rect x="20" y="14" width="500" height="58" rx="8" fill="#4f46e5"/>
<text x="270" y="37" text-anchor="middle" font-size="14" font-weight="800" fill="#fff">Merged View: $MINC_TMPDIR/root (コンテナの /)</text>
<text x="270" y="57" text-anchor="middle" font-size="12" fill="#e0e7ff">読込: upper優先 → lower探索 ／ 書込・変更: Copy-up して upper へ記録</text>

<!-- Arrows -->
<line x1="150" y1="98" x2="150" y2="74" stroke="#0f766e" stroke-width="2.2" marker-end="url(#arr-teal)"/>
<line x1="390" y1="98" x2="390" y2="74" stroke="#4f46e5" stroke-width="2.2" marker-end="url(#arr)"/>

<!-- Upperdir & Workdir -->
<rect x="20" y="102" width="245" height="84" rx="8" fill="#f0fdfa" stroke="#0f766e" stroke-width="2"/>
<text x="34" y="124" font-size="13" font-weight="800" fill="#0f766e">upperdir (Read/Write)</text>
<text x="34" y="144" font-size="12" fill="#1e293b">パス: $TMPDIR/storage</text>
<text x="34" y="162" font-size="11.5" fill="#475569">• 新規ファイル・変更差分を保存</text>
<text x="34" y="178" font-size="11.5" fill="#475569">• 削除は whiteout (char 0/0) 記録</text>

<rect x="280" y="102" width="240" height="84" rx="8" fill="#fffbeb" stroke="#b45309" stroke-width="1.5"/>
<text x="294" y="124" font-size="13" font-weight="800" fill="#92400e">workdir (内部作業用)</text>
<text x="294" y="144" font-size="12" fill="#1e293b">パス: $TMPDIR/work</text>
<text x="294" y="162" font-size="11.5" fill="#475569">• アトミックな copy-up 用空dir</text>
<text x="294" y="178" font-size="11.5" fill="#475569">• upperdir と同一FS上にあること</text>

<!-- Lowerdir stack -->
<rect x="20" y="204" width="500" height="94" rx="8" fill="#f8fafc" stroke="#6366f1" stroke-width="2"/>
<text x="34" y="225" font-size="13" font-weight="800" fill="#3730a3">lowerdir (Read-Only 多層スタック: layerN:...:layer0)</text>
<rect x="34" y="235" width="144" height="48" rx="5" fill="#e0e7ff" stroke="#818cf8"/>
<text x="106" y="255" text-anchor="middle" font-size="11.5" font-weight="700" fill="#1e1b4b">Layer 2 (App)</text>
<text x="106" y="272" text-anchor="middle" font-size="10.5" fill="#4338ca">images/uuid2/root</text>
<rect x="194" y="235" width="144" height="48" rx="5" fill="#e0e7ff" stroke="#818cf8"/>
<text x="266" y="255" text-anchor="middle" font-size="11.5" font-weight="700" fill="#1e1b4b">Layer 1 (Runtime)</text>
<text x="266" y="272" text-anchor="middle" font-size="10.5" fill="#4338ca">images/uuid1/root</text>
<rect x="354" y="235" width="152" height="48" rx="5" fill="#e0e7ff" stroke="#818cf8"/>
<text x="430" y="255" text-anchor="middle" font-size="11.5" font-weight="700" fill="#1e1b4b">Layer 0 (Base OS)</text>
<text x="430" y="272" text-anchor="middle" font-size="10.5" fill="#4338ca">images/uuid0/root (or /)</text>
</svg>'''


def svg_pivot_root() -> str:
    return f'''<svg viewBox="0 0 560 280" xmlns="http://www.w3.org/2000/svg" style="font-family:var(--font-sans);">
{SVG_DEFS}
<!-- Before -->
<rect x="12" y="14" width="160" height="248" rx="8" fill="#f8fafc" stroke="#94a3b8" stroke-width="1.5"/>
<text x="92" y="36" text-anchor="middle" font-size="12.5" font-weight="800" fill="#334155">1. pivot_root 前</text>
<rect x="26" y="50" width="132" height="44" rx="5" fill="#fee2e2" stroke="#dc2626"/>
<text x="92" y="69" text-anchor="middle" font-size="11.5" font-weight="700" fill="#991b1b">/ (ホストのルート)</text>
<text x="92" y="85" text-anchor="middle" font-size="10" fill="#7f1d1d">/etc, /home, /var...</text>
<line x1="92" y1="94" x2="92" y2="122" stroke="#475569" stroke-width="1.5" marker-end="url(#arr-slate)"/>
<rect x="26" y="126" width="132" height="58" rx="5" fill="#e0e7ff" stroke="#4f46e5"/>
<text x="92" y="146" text-anchor="middle" font-size="11.5" font-weight="700" fill="#1e1b4b">$RD (OverlayFS)</text>
<text x="92" y="164" text-anchor="middle" font-size="10.5" fill="#3730a3">/bin, /proc, /dev</text>
<text x="92" y="178" text-anchor="middle" font-size="10" fill="#4338ca">mkdir .orig</text>
<text x="92" y="216" text-anchor="middle" font-size="11" fill="#475569">ホストのルートツリーが</text>
<text x="92" y="232" text-anchor="middle" font-size="11" fill="#475569">まだ同一マウント木に存在</text>

<line x1="176" y1="138" x2="196" y2="138" stroke="#4f46e5" stroke-width="2" marker-end="url(#arr)"/>

<!-- Step 2 -->
<rect x="200" y="14" width="160" height="248" rx="8" fill="#fffbeb" stroke="#d97706" stroke-width="1.5"/>
<text x="280" y="36" text-anchor="middle" font-size="12.5" font-weight="800" fill="#92400e">2. pivot_root . .orig</text>
<rect x="214" y="50" width="132" height="50" rx="5" fill="#e0e7ff" stroke="#4f46e5"/>
<text x="280" y="70" text-anchor="middle" font-size="11.5" font-weight="700" fill="#1e1b4b">/ (新しいルート)</text>
<text x="280" y="88" text-anchor="middle" font-size="10.5" fill="#3730a3">旧 $RD が昇格</text>
<line x1="280" y1="100" x2="280" y2="128" stroke="#b45309" stroke-width="1.5" marker-end="url(#arr-amber)"/>
<rect x="214" y="132" width="132" height="48" rx="5" fill="#fee2e2" stroke="#dc2626" stroke-dasharray="4,3"/>
<text x="280" y="152" text-anchor="middle" font-size="11.5" font-weight="700" fill="#991b1b">/.orig (旧ホスト/)</text>
<text x="280" y="168" text-anchor="middle" font-size="10" fill="#7f1d1d">make-rprivate</text>
<text x="280" y="212" text-anchor="middle" font-size="11" fill="#92400e">新旧のルートが</text>
<text x="280" y="228" text-anchor="middle" font-size="11" fill="#92400e">マウント木上で入れ替わる</text>

<line x1="364" y1="138" x2="384" y2="138" stroke="#0f766e" stroke-width="2" marker-end="url(#arr-teal)"/>

<!-- Step 3 -->
<rect x="388" y="14" width="160" height="248" rx="8" fill="#f0fdfa" stroke="#0f766e" stroke-width="2"/>
<text x="468" y="36" text-anchor="middle" font-size="12.5" font-weight="800" fill="#0f766e">3. umount -n -l /.orig</text>
<rect x="402" y="50" width="132" height="58" rx="5" fill="#0f766e"/>
<text x="468" y="72" text-anchor="middle" font-size="12" font-weight="800" fill="#fff">/ (コンテナ専用)</text>
<text x="468" y="92" text-anchor="middle" font-size="10.5" fill="#ccfbf1">rmdir /.orig 完了</text>
<rect x="402" y="132" width="132" height="48" rx="5" fill="#f1f5f9" stroke="#cbd5e1" stroke-dasharray="3,3"/>
<text x="468" y="154" text-anchor="middle" font-size="11" fill="#94a3b8">旧ホストツリーは</text>
<text x="468" y="170" text-anchor="middle" font-size="11" fill="#94a3b8">名前空間から完全消滅</text>
<text x="468" y="212" text-anchor="middle" font-size="11" font-weight="700" fill="#0f766e">chroot脱出が原理的に</text>
<text x="468" y="228" text-anchor="middle" font-size="11" font-weight="700" fill="#0f766e">不可能になる！</text>
</svg>'''


def svg_rootless_modes() -> str:
    return f'''<svg viewBox="0 0 1120 265" xmlns="http://www.w3.org/2000/svg" style="font-family:var(--font-sans);">
{SVG_DEFS}
<!-- Mode 1: keep-id -->
<rect x="10" y="10" width="535" height="245" rx="10" fill="#f0fdfa" stroke="#0f766e" stroke-width="2"/>
<rect x="10" y="10" width="535" height="34" rx="10" fill="#0f766e"/>
<text x="277" y="32" text-anchor="middle" font-size="14" font-weight="800" fill="#fff">既定: keep-id モード（最小特権・ユーザーUID維持）</text>

<rect x="28" y="60" width="175" height="86" rx="6" fill="#ffffff" stroke="#99f6e4"/>
<text x="115" y="80" text-anchor="middle" font-size="12" font-weight="800" fill="#334155">ホスト側</text>
<text x="115" y="102" text-anchor="middle" font-size="12.5" font-family="var(--font-mono)" fill="#0f766e">UID 1000 : GID 1000</text>
<text x="115" y="124" text-anchor="middle" font-size="11" fill="#64748b">一般ユーザー権限</text>

<line x1="206" y1="103" x2="292" y2="103" stroke="#0f766e" stroke-width="2.2" marker-end="url(#arr-teal)"/>
<text x="249" y="84" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0f766e">--map-current-user</text>
<text x="249" y="98" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0f766e">--keep-caps</text>

<rect x="298" y="60" width="228" height="86" rx="6" fill="#ffffff" stroke="#0f766e" stroke-width="1.5"/>
<text x="412" y="80" text-anchor="middle" font-size="12" font-weight="800" fill="#0f766e">コンテナ内 (UserNS)</text>
<text x="412" y="102" text-anchor="middle" font-size="12.5" font-family="var(--font-mono)" fill="#0f766e">UID 1000 : GID 1000</text>
<text x="412" y="122" text-anchor="middle" font-size="10.5" fill="#be123c">minc-leash: setpriv で</text>
<text x="412" y="136" text-anchor="middle" font-size="10.5" fill="#be123c">ambient/inh-caps 全剥奪</text>

<rect x="28" y="160" width="498" height="80" rx="6" fill="#ffffff" stroke="#cbd5e1"/>
<text x="42" y="180" font-size="12" font-weight="700" fill="#0f172a">メリット &amp; 用途:</text>
<text x="42" y="199" font-size="12" fill="#334155">• -b バインドしたホストファイルと UID が完全一致（所有者ズレなし）</text>
<text x="42" y="217" font-size="12" fill="#334155">• コンテナ内アプリに偽 root 権限すら与えず、最小特権で安全に実行</text>
<text x="42" y="234" font-size="11.5" fill="#64748b">• fuse-overlayfs フォールバック時は squash_to_uid=$UID,squash_to_gid=$GID,nosuid</text>

<!-- Mode 2: virtual root -->
<rect x="575" y="10" width="535" height="245" rx="10" fill="#eef2ff" stroke="#4f46e5" stroke-width="2"/>
<rect x="575" y="10" width="535" height="34" rx="10" fill="#4f46e5"/>
<text x="842" y="32" text-anchor="middle" font-size="14" font-weight="800" fill="#fff">--user 0: 仮想 root モード（パッケージ導入・複数UID対応）</text>

<rect x="593" y="60" width="175" height="86" rx="6" fill="#ffffff" stroke="#c7d2fe"/>
<text x="680" y="80" text-anchor="middle" font-size="12" font-weight="800" fill="#334155">ホスト側</text>
<text x="680" y="100" text-anchor="middle" font-size="12" font-family="var(--font-mono)" fill="#4338ca">UID 1000</text>
<text x="680" y="118" text-anchor="middle" font-size="11" font-family="var(--font-mono)" fill="#6366f1">subuid: 100000..165535</text>
<text x="680" y="135" text-anchor="middle" font-size="10.5" fill="#64748b">(/etc/subuid + newuidmap)</text>

<line x1="771" y1="103" x2="857" y2="103" stroke="#4f46e5" stroke-width="2.2" marker-end="url(#arr)"/>
<text x="814" y="84" text-anchor="middle" font-size="10.5" font-weight="700" fill="#4f46e5">--map-root-user</text>
<text x="814" y="98" text-anchor="middle" font-size="10.5" font-weight="700" fill="#4f46e5">--map-auto</text>

<rect x="863" y="60" width="228" height="86" rx="6" fill="#ffffff" stroke="#4f46e5" stroke-width="1.5"/>
<text x="977" y="80" text-anchor="middle" font-size="12" font-weight="800" fill="#4338ca">コンテナ内 (UserNS)</text>
<text x="977" y="100" text-anchor="middle" font-size="12" font-family="var(--font-mono)" fill="#4338ca">0 → host 1000</text>
<text x="977" y="118" text-anchor="middle" font-size="11" font-family="var(--font-mono)" fill="#6366f1">1..65535 → subuid</text>
<text x="977" y="135" text-anchor="middle" font-size="10.5" fill="#475569">chown / apt / apk が動作</text>

<rect x="593" y="160" width="498" height="80" rx="6" fill="#ffffff" stroke="#cbd5e1"/>
<text x="607" y="180" font-size="12" font-weight="700" fill="#0f172a">メリット &amp; 注意点:</text>
<text x="607" y="199" font-size="12" fill="#334155">• コンテナ内で仮想 root として apt / apk / chown / useradd を実行可能</text>
<text x="607" y="217" font-size="12" fill="#334155">• ホスト上では subuid 所有の通常ファイルに過ぎず、ホスト権限は一切なし</text>
<text x="607" y="234" font-size="11.5" fill="#b45309">• 削除時は subuid 権限が必要 → rm_rf_safe() が unshare --map-auto で安全消去</text>
</svg>'''


def svg_net_compare() -> str:
    return f'''<svg viewBox="0 0 1120 250" xmlns="http://www.w3.org/2000/svg" style="font-family:var(--font-sans);">
{SVG_DEFS}
<!-- Root mode: minc-dens -->
<rect x="10" y="10" width="535" height="230" rx="10" fill="#eef2ff" stroke="#4f46e5" stroke-width="1.8"/>
<text x="277" y="34" text-anchor="middle" font-size="13.5" font-weight="800" fill="#3730a3">特権モード: minc-dens (Bridge + veth + nftables)</text>
<rect x="26" y="50" width="145" height="110" rx="7" fill="#ffffff" stroke="#6366f1"/>
<text x="98" y="72" text-anchor="middle" font-size="12" font-weight="800" fill="#1e1b4b">Host NetNS</text>
<text x="98" y="94" text-anchor="middle" font-size="11" fill="#334155">mincbr0</text>
<text x="98" y="110" text-anchor="middle" font-size="10.5" font-family="var(--font-mono)" fill="#4338ca">192.168.139.1/24</text>
<text x="98" y="130" text-anchor="middle" font-size="10.5" fill="#475569">table ip mincs</text>
<text x="98" y="146" text-anchor="middle" font-size="10.5" fill="#475569">NAT / DNAT (-p)</text>

<line x1="173" y1="105" x2="310" y2="105" stroke="#4f46e5" stroke-width="2.5" marker-end="url(#arr)" marker-start="url(#arr)"/>
<text x="242" y="94" text-anchor="middle" font-size="11" font-weight="700" fill="#4338ca">veth ペア</text>
<text x="242" y="122" text-anchor="middle" font-size="10" fill="#64748b">ip netns exec</text>

<rect x="316" y="50" width="212" height="110" rx="7" fill="#ffffff" stroke="#4f46e5" stroke-width="1.5"/>
<text x="422" y="72" text-anchor="middle" font-size="12" font-weight="800" fill="#3730a3">Container NetNS</text>
<text x="422" y="96" text-anchor="middle" font-size="11.5" font-family="var(--font-mono)" fill="#0f172a">eth0: 192.168.139.X</text>
<text x="422" y="116" text-anchor="middle" font-size="10.5" fill="#475569">flock排他 IPリース</text>
<text x="422" y="134" text-anchor="middle" font-size="10.5" fill="#475569">default gw → .1</text>
<text x="422" y="150" text-anchor="middle" font-size="10.5" fill="#0f766e">コンテナ間L2通信可能</text>

<text x="26" y="190" font-size="11.5" fill="#334155">• 特徴: カーネル内ブリッジによる高速L2転送、複数コンテナ間通信・NAT・DNAT対応</text>
<text x="26" y="210" font-size="11.5" fill="#334155">• 要件: ホスト root 権限（CAP_NET_ADMIN）が必要</text>

<!-- Rootless mode: pasta -->
<rect x="575" y="10" width="535" height="230" rx="10" fill="#f0fdfa" stroke="#0f766e" stroke-width="1.8"/>
<text x="842" y="34" text-anchor="middle" font-size="13.5" font-weight="800" fill="#0f766e">ルートレスモード: unshare -n + 外付け pasta PID アタッチ</text>
<rect x="591" y="50" width="160" height="110" rx="7" fill="#ffffff" stroke="#0f766e"/>
<text x="671" y="72" text-anchor="middle" font-size="12" font-weight="800" fill="#0f766e">Host (非特権)</text>
<text x="671" y="94" text-anchor="middle" font-size="11.5" font-weight="700" fill="#0f172a">pasta プロセス</text>
<text x="671" y="112" text-anchor="middle" font-size="10.5" fill="#475569">通常ソケットで外部通信</text>
<text x="671" y="129" text-anchor="middle" font-size="10.5" fill="#475569">-t H:C / -u H:C 転送</text>
<text x="671" y="147" text-anchor="middle" font-size="10" font-family="var(--font-mono)" fill="#0f766e">pasta --config-net $PID</text>

<line x1="754" y1="105" x2="880" y2="105" stroke="#0f766e" stroke-width="2.5" marker-end="url(#arr-teal)" marker-start="url(#arr-teal)"/>
<text x="817" y="92" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0f766e">TAP + splice</text>
<text x="817" y="122" text-anchor="middle" font-size="10" fill="#475569">外側からPID接続</text>

<rect x="886" y="50" width="208" height="110" rx="7" fill="#ffffff" stroke="#0f766e" stroke-width="1.5"/>
<text x="990" y="72" text-anchor="middle" font-size="12" font-weight="800" fill="#0f766e">Container User+NetNS</text>
<text x="990" y="96" text-anchor="middle" font-size="11" fill="#0f172a">ホストと同じIP/経路を</text>
<text x="990" y="113" text-anchor="middle" font-size="11" fill="#0f172a">tap IF へ自動構成</text>
<text x="990" y="134" text-anchor="middle" font-size="10.5" fill="#475569">CAP_NET_ADMIN 不要</text>
<text x="990" y="150" text-anchor="middle" font-size="10.5" fill="#0f766e">slirp4netns フォールバック</text>

<text x="591" y="190" font-size="11.5" fill="#334155">• 設計の勘所: pasta で unshare を包まず「外から PID に接続」する</text>
<text x="591" y="210" font-size="11.5" fill="#0f766e">• 理由: 二重 UserNS による --map-auto 破綻と AppArmor 競合を根本回避</text>
</svg>'''


def svg_oci_layers() -> str:
    return f'''<svg viewBox="0 0 1120 225" xmlns="http://www.w3.org/2000/svg" style="font-family:var(--font-sans);">
{SVG_DEFS}
<rect x="10" y="22" width="230" height="175" rx="9" fill="#eef2ff" stroke="#4f46e5" stroke-width="1.8"/>
<text x="125" y="45" text-anchor="middle" font-size="13" font-weight="800" fill="#3730a3">1. Registry v2 / OCI</text>
<text x="24" y="72" font-size="11.5" fill="#1e293b">• auth.docker.io → Bearer Token</text>
<text x="24" y="94" font-size="11.5" fill="#1e293b">• OCI Image Index (Multi-Arch)</text>
<text x="24" y="116" font-size="11.5" fill="#1e293b">• linux/$ARCH サブマニフェスト</text>
<text x="24" y="138" font-size="11.5" fill="#1e293b">• config.json + layer tar.gz</text>
<text x="24" y="174" font-size="11" font-weight="700" fill="#4338ca">minc-smuggler (わずか 94 行!)</text>

<line x1="242" y1="110" x2="286" y2="110" stroke="#4f46e5" stroke-width="2.2" marker-end="url(#arr)"/>

<rect x="292" y="22" width="380" height="175" rx="9" fill="#f8fafc" stroke="#0f766e" stroke-width="1.8"/>
<text x="482" y="45" text-anchor="middle" font-size="13" font-weight="800" fill="#0f766e">2. minc-farm 多層ストア ($MINCS_DIR/images/)</text>
<rect x="308" y="60" width="110" height="84" rx="6" fill="#f0fdfa" stroke="#0f766e"/>
<text x="363" y="80" text-anchor="middle" font-size="11.5" font-weight="700" fill="#0f766e">UUID-0</text>
<text x="363" y="98" text-anchor="middle" font-size="10.5" fill="#334155">root/ (Base)</text>
<text x="363" y="115" text-anchor="middle" font-size="10" fill="#64748b">baseid: なし</text>
<text x="363" y="132" text-anchor="middle" font-size="10" fill="#64748b">sha256:...</text>

<line x1="440" y1="102" x2="420" y2="102" stroke="#0f766e" stroke-width="1.8" marker-end="url(#arr-teal)"/>

<rect x="442" y="60" width="104" height="84" rx="6" fill="#f0fdfa" stroke="#0f766e"/>
<text x="494" y="80" text-anchor="middle" font-size="11.5" font-weight="700" fill="#0f766e">UUID-1</text>
<text x="494" y="98" text-anchor="middle" font-size="10.5" fill="#334155">root/ (Diff)</text>
<text x="494" y="115" text-anchor="middle" font-size="10" fill="#0f766e">baseid→0</text>

<line x1="566" y1="102" x2="548" y2="102" stroke="#0f766e" stroke-width="1.8" marker-end="url(#arr-teal)"/>

<rect x="568" y="60" width="90" height="84" rx="6" fill="#e0e7ff" stroke="#4f46e5"/>
<text x="613" y="80" text-anchor="middle" font-size="11.5" font-weight="700" fill="#3730a3">UUID-2</text>
<text x="613" y="98" text-anchor="middle" font-size="10.5" fill="#334155">root/ (Top)</text>
<text x="613" y="115" text-anchor="middle" font-size="10" fill="#4338ca">baseid→1</text>
<text x="613" y="132" text-anchor="middle" font-size="10" font-weight="700" fill="#4f46e5">name: alpine</text>

<text x="308" y="174" font-size="11" fill="#334155">imagestack UUID-2 → "UUID-2/root:UUID-1/root:UUID-0/root"</text>

<line x1="674" y1="110" x2="718" y2="110" stroke="#4f46e5" stroke-width="2.2" marker-end="url(#arr)"/>

<rect x="724" y="22" width="386" height="175" rx="9" fill="#fffbeb" stroke="#b45309" stroke-width="1.8"/>
<text x="917" y="45" text-anchor="middle" font-size="13" font-weight="800" fill="#92400e">3. コンテナ実体 ($MINCS_DIR/containers/UUID/)</text>
<text x="740" y="72" font-size="11.5" fill="#1e293b">• baseid → UUID-2 (OverlayFS lowerdir 合成)</text>
<text x="740" y="94" font-size="11.5" fill="#1e293b">• storage/ (upperdir) ← marten commit で新レイヤ化!</text>
<text x="740" y="116" font-size="11.5" fill="#1e293b">• root/ (merged), work/ (workdir)</text>
<text x="740" y="138" font-size="11.5" fill="#1e293b">• settings, pid, utsname, ipv4, log, checkpoints/</text>
<text x="740" y="174" font-size="11" font-weight="700" fill="#92400e">すべてプレーンファイル → ls / cat で完全透過!</text>
</svg>'''


def svg_polecat_bundle() -> str:
    return f'''<svg viewBox="0 0 1120 215" xmlns="http://www.w3.org/2000/svg" style="font-family:var(--font-sans);">
{SVG_DEFS}
<rect x="10" y="18" width="235" height="176" rx="8" fill="#eef2ff" stroke="#4f46e5" stroke-width="1.8"/>
<text x="127" y="42" text-anchor="middle" font-size="13" font-weight="800" fill="#3730a3">1. 動的トレース (minc-trapper)</text>
<text x="24" y="68" font-size="11.5" fill="#1e293b">• strace -f -e trace=file</text>
<text x="24" y="88" font-size="11.5" fill="#1e293b">• 失敗(-1)を除外し参照ファイル収集</text>
<text x="24" y="108" font-size="11.5" fill="#1e293b">• netstat / /proc/PID/fd 監視</text>
<text x="24" y="128" font-size="11.5" fill="#1e293b">• test_command() でサーバ自動試験</text>
<text x="24" y="156" font-size="11" font-weight="700" fill="#4338ca">→ trapped.ports / trapped.fds</text>

<line x1="247" y1="106" x2="285" y2="106" stroke="#4f46e5" stroke-width="2" marker-end="url(#arr)"/>

<rect x="291" y="18" width="245" height="176" rx="8" fill="#f0fdfa" stroke="#0f766e" stroke-width="1.8"/>
<text x="413" y="42" text-anchor="middle" font-size="13" font-weight="800" fill="#0f766e">2. 推移的依存の完全解決</text>
<text x="305" y="68" font-size="11.5" fill="#1e293b">• readelf -d (ELF NEEDED ライブラリ)</text>
<text x="305" y="88" font-size="11.5" fill="#1e293b">• readelf -l (PT_INTERP 動的ローダ)</text>
<text x="305" y="108" font-size="11.5" fill="#1e293b">• #! シェバング / /usr/bin/env 追跡</text>
<text x="305" y="128" font-size="11.5" fill="#1e293b">• シンボリックリンク解決 &amp; 重複排除</text>
<text x="305" y="156" font-size="11" font-weight="700" fill="#0f766e">• /opt/libexec/ に minc-* 同梱</text>

<line x1="538" y1="106" x2="576" y2="106" stroke="#0f766e" stroke-width="2" marker-end="url(#arr-teal)"/>

<rect x="582" y="18" width="528" height="176" rx="8" fill="#0f172a" stroke="#334155" stroke-width="2"/>
<text x="846" y="42" text-anchor="middle" font-size="13" font-weight="800" fill="#93c5fd">3. 単一自己実行ファイル (polecat-out.sh) の内部構造</text>

<rect x="602" y="58" width="215" height="116" rx="6" fill="#1e293b" stroke="#6366f1"/>
<text x="709" y="79" text-anchor="middle" font-size="12" font-weight="700" fill="#c7d2fe">先頭: POSIX Shell スタブ</text>
<text x="614" y="100" font-size="11" fill="#e2e8f0">• #!/bin/sh + minc互換CLI</text>
<text x="614" y="118" font-size="11" fill="#e2e8f0">• POLECAT_ARCH / PORT情報</text>
<text x="614" y="136" font-size="11" fill="#86efac">• OFFS=$((TOTAL - SIZE))</text>
<text x="614" y="154" font-size="11" fill="#fcd34d">• loop / squashfuse / unsquashfs</text>

<text x="832" y="120" text-anchor="middle" font-size="18" font-weight="800" fill="#94a3b8">+</text>

<rect x="848" y="58" width="242" height="116" rx="6" fill="#1e293b" stroke="#14b8a6"/>
<text x="969" y="79" text-anchor="middle" font-size="12" font-weight="700" fill="#99f6e4">末尾: SquashFS 圧縮イメージ</text>
<text x="860" y="100" font-size="11" fill="#e2e8f0">• 最小アプリ + 共有ライブラリ</text>
<text x="860" y="118" font-size="11" fill="#e2e8f0">• /opt/libexec/minc-exec 等</text>
<text x="860" y="136" font-size="11" fill="#67e8f9">• zstd / gzip 圧縮 (読取専用)</text>
<text x="860" y="154" font-size="11" fill="#cbd5e1">• MINCS未導入ホストでも実行可!</text>
</svg>'''


def svg_ermine_boot() -> str:
    return f'''<svg viewBox="0 0 1120 220" xmlns="http://www.w3.org/2000/svg" style="font-family:var(--font-sans);">
{SVG_DEFS}
<!-- Host side -->
<rect x="10" y="14" width="270" height="190" rx="9" fill="#f8fafc" stroke="#475569" stroke-width="1.8"/>
<text x="145" y="36" text-anchor="middle" font-size="13" font-weight="800" fill="#1e293b">ホスト側 (minc-moult)</text>
<text x="24" y="62" font-size="11.5" fill="#334155">• vmlinuz.&lt;arch&gt; + initramfs</text>
<text x="24" y="82" font-size="11.5" fill="#334155">• $MINC_TMPDIR/run.sh 生成</text>
<text x="24" y="104" font-size="11.5" fill="#0f766e">• virtiofsd / blk(sfs+qcow2) / 9p</text>
<text x="24" y="124" font-size="11.5" fill="#4338ca">• QMP + virtio-serial (agent.sock)</text>
<text x="24" y="144" font-size="11.5" fill="#92400e">• SLIRP user-net / TAP / pasta+vec0</text>
<rect x="24" y="160" width="242" height="32" rx="5" fill="#e0e7ff"/>
<text x="145" y="180" text-anchor="middle" font-size="11.5" font-weight="700" fill="#3730a3">KVM / TCG / UML 起動</text>

<line x1="302" y1="10" x2="302" y2="210" stroke="#be123c" stroke-width="1.5" stroke-dasharray="5,4"/>
<line x1="282" y1="108" x2="322" y2="108" stroke="#be123c" stroke-width="2.5" marker-end="url(#arr)"/>
<rect x="278" y="78" width="48" height="18" rx="4" fill="#fff1f2" stroke="#fda4af" stroke-width="1"/>
<text x="302" y="91" text-anchor="middle" font-size="10.5" font-weight="800" fill="#be123c">VM境界</text>

<!-- Guest VM -->
<rect x="328" y="14" width="782" height="190" rx="9" fill="#eef2ff" stroke="#4f46e5" stroke-width="2"/>
<text x="719" y="36" text-anchor="middle" font-size="13.5" font-weight="800" fill="#1e1b4b">Ermine マイクロ VM ゲスト内部（専用 Linux カーネル + 静的 BusyBox + MINCS）</text>

<rect x="344" y="50" width="170" height="138" rx="7" fill="#ffffff" stroke="#6366f1"/>
<text x="429" y="72" text-anchor="middle" font-size="12" font-weight="800" fill="#3730a3">1. /init ブート</text>
<text x="356" y="94" font-size="11" fill="#334155">• initramfs を tmpfs へ</text>
<text x="356" y="112" font-size="11" fill="#334155">  switch_root(8)</text>
<text x="356" y="132" font-size="11" fill="#0f766e">• (Linux 7.x nullfs 時は</text>
<text x="356" y="148" font-size="11" fill="#0f766e">  直接 pivot_root 対応)</text>
<text x="356" y="172" font-size="10.5" font-weight="700" fill="#4338ca">→ pivot_root(2) 解禁</text>

<line x1="516" y1="118" x2="540" y2="118" stroke="#4f46e5" stroke-width="2" marker-end="url(#arr)"/>

<rect x="544" y="50" width="182" height="138" rx="7" fill="#ffffff" stroke="#0f766e"/>
<text x="635" y="72" text-anchor="middle" font-size="12" font-weight="800" fill="#0f766e">2. mincinit &amp; Agent</text>
<text x="556" y="94" font-size="11" fill="#334155">• /usr/libexec/ermine-agent</text>
<text x="556" y="112" font-size="11" fill="#334155">  を virtio-serial 待機起動</text>
<text x="556" y="134" font-size="11" fill="#0f766e">• ping / sync / hwclock</text>
<text x="556" y="152" font-size="11" fill="#0f766e">  / poweroff に応答</text>
<text x="556" y="172" font-size="10.5" font-weight="700" fill="#0f766e">→ C/R 時刻・同期の要</text>

<line x1="728" y1="118" x2="752" y2="118" stroke="#4f46e5" stroke-width="2" marker-end="url(#arr)"/>

<rect x="756" y="50" width="338" height="138" rx="7" fill="#ffffff" stroke="#b45309"/>
<text x="925" y="72" text-anchor="middle" font-size="12" font-weight="800" fill="#92400e">3. mincshell.sh → ゲスト内 minc</text>
<text x="770" y="94" font-size="11.2" fill="#334155">• minc.fs に従い /mnt をマウント:</text>
<text x="778" y="112" font-size="10.8" fill="#475569">virtiofs / 9p / hostfs または blk (mount_blk: sfs+ext4)</text>
<text x="770" y="134" font-size="11.2" fill="#1e293b">• <tspan font-weight="700">MINC_GUEST_MODE=1</tspan> 高速経路で</text>
<text x="778" y="152" font-size="11" font-family="var(--font-mono)" fill="#4338ca">minc -r /mnt/root -D /mnt/run.sh</text>
<text x="770" y="174" font-size="10.8" font-weight="700" fill="#92400e">→ 同じ MINCS スクリプトでゲスト内隔離を実行！</text>
</svg>'''


def svg_criu_live_flow() -> str:
    return f'''<svg viewBox="0 0 1120 235" xmlns="http://www.w3.org/2000/svg" style="font-family:var(--font-sans);">
{SVG_DEFS}
<rect x="10" y="10" width="320" height="215" rx="9" fill="#eef2ff" stroke="#4f46e5" stroke-width="1.8"/>
<text x="170" y="34" text-anchor="middle" font-size="13" font-weight="800" fill="#3730a3">移行元 Host A (minc-porter)</text>
<text x="26" y="60" font-size="11.5" fill="#1e293b">1. probe: arch / CRIU / dirty_track 確認</text>
<text x="26" y="82" font-size="11.5" fill="#1e293b">2. 不足ベースイメージ層のみ事前転送</text>
<text x="26" y="104" font-size="11.5" fill="#1e293b">3. storage/ 初回同期（無停止）</text>
<text x="26" y="126" font-size="11.5" font-weight="700" fill="#4338ca">4. criu pre-dump --track-mem (1..N)</text>
<rect x="24" y="138" width="292" height="44" rx="5" fill="#fff1f2" stroke="#be123c"/>
<text x="34" y="156" font-size="11.5" font-weight="800" fill="#be123c">5. 最終 criu dump（最短停止ウィンドウ）</text>
<text x="34" y="173" font-size="11" fill="#881337">ダーティ差分 + storage最終差分 + meta</text>
<text x="26" y="206" font-size="11" fill="#475569">6. post-resume (criu-restore.ok) 同期待機</text>

<!-- SSH Multiplexed Channel -->
<rect x="380" y="38" width="360" height="162" rx="10" fill="#0f172a"/>
<text x="560" y="64" text-anchor="middle" font-size="13" font-weight="800" fill="#67e8f9">単一多重化 SSH (ControlMaster)</text>
<text x="560" y="84" text-anchor="middle" font-size="11.5" fill="#cbd5e1">TCP 22 番ポートのみ開放で完結</text>
<line x1="334" y1="88" x2="376" y2="88" stroke="#4f46e5" stroke-width="2.2" marker-end="url(#arr)"/>
<line x1="744" y1="88" x2="784" y2="88" stroke="#4f46e5" stroke-width="2.2" marker-end="url(#arr)"/>
<rect x="400" y="100" width="320" height="26" rx="4" fill="#1e293b"/><text x="560" y="117" text-anchor="middle" font-size="11" fill="#86efac">rsync (or tar) : layers + storage/</text>
<rect x="400" y="132" width="320" height="26" rx="4" fill="#1e293b"/><text x="560" y="149" text-anchor="middle" font-size="11" fill="#fcd34d">pre-1/ .. pre-N/ + criu/ ページ差分</text>
<rect x="400" y="164" width="320" height="24" rx="4" fill="#1e293b"/><text x="560" y="180" text-anchor="middle" font-size="11" fill="#93c5fd">marten _migrate RPC (CLI引数渡し)</text>

<rect x="790" y="10" width="320" height="215" rx="9" fill="#f0fdfa" stroke="#0f766e" stroke-width="1.8"/>
<text x="950" y="34" text-anchor="middle" font-size="13" font-weight="800" fill="#0f766e">移行先 Host B (marten _migrate)</text>
<text x="806" y="60" font-size="11.5" fill="#1e293b">• recv-layer / init / recv-subdir</text>
<text x="806" y="84" font-size="11.5" fill="#1e293b">• minc-exec が新 NetNS・IP・DNAT 準備</text>
<text x="806" y="108" font-size="11.5" fill="#1e293b">• unshare -m で ext-mounts を再構築</text>
<text x="806" y="132" font-size="11.5" font-weight="700" fill="#0f766e">• criu restore --inherit-fd minc_net</text>
<text x="806" y="156" font-size="11.5" fill="#1e293b">• --action-script で post-resume 検知</text>
<rect x="804" y="172" width="292" height="36" rx="5" fill="#0f766e"/>
<text x="950" y="195" text-anchor="middle" font-size="12" font-weight="800" fill="#fff">移行先コンテナ再開完了！</text>
</svg>'''


def svg_qemu_fs_modes() -> str:
    return f'''<svg viewBox="0 0 1120 245" xmlns="http://www.w3.org/2000/svg" style="font-family:var(--font-sans);">
{SVG_DEFS}
<!-- virtiofs -->
<rect x="10" y="10" width="530" height="225" rx="10" fill="#f8fafc" stroke="#4f46e5" stroke-width="1.8"/>
<rect x="10" y="10" width="530" height="32" rx="10" fill="#4f46e5"/>
<text x="275" y="31" text-anchor="middle" font-size="13.5" font-weight="800" fill="#fff">方式 1: virtiofs モード (MINC_QEMU_FS=auto|virtiofs)</text>

<rect x="28" y="56" width="150" height="84" rx="6" fill="#eef2ff" stroke="#818cf8"/>
<text x="103" y="76" text-anchor="middle" font-size="11.5" font-weight="700" fill="#3730a3">ホスト側 OverlayFS</text>
<text x="103" y="96" text-anchor="middle" font-size="10.5" fill="#334155">lower: images</text>
<text x="103" y="112" text-anchor="middle" font-size="10.5" fill="#334155">upper: storage/</text>
<text x="103" y="128" text-anchor="middle" font-size="10.5" fill="#0f766e">-b バインド対応</text>

<line x1="180" y1="98" x2="210" y2="98" stroke="#4f46e5" stroke-width="2" marker-end="url(#arr)"/>

<rect x="214" y="56" width="146" height="84" rx="6" fill="#ffffff" stroke="#6366f1"/>
<text x="287" y="76" text-anchor="middle" font-size="11.5" font-weight="700" fill="#1e1b4b">virtiofsd</text>
<text x="287" y="96" text-anchor="middle" font-size="10" font-family="var(--font-mono)" fill="#4338ca">--sandbox=none</text>
<text x="287" y="112" text-anchor="middle" font-size="10" font-family="var(--font-mono)" fill="#4338ca">--migration-mode</text>
<text x="287" y="126" text-anchor="middle" font-size="10" font-family="var(--font-mono)" fill="#4338ca">=find-paths</text>

<line x1="362" y1="98" x2="390" y2="98" stroke="#4f46e5" stroke-width="2" marker-end="url(#arr)"/>

<rect x="394" y="56" width="130" height="84" rx="6" fill="#eef2ff" stroke="#4f46e5"/>
<text x="459" y="76" text-anchor="middle" font-size="11.5" font-weight="700" fill="#3730a3">ゲスト Ermine</text>
<text x="459" y="98" text-anchor="middle" font-size="10.5" fill="#334155">mount -t virtiofs</text>
<text x="459" y="116" text-anchor="middle" font-size="10.5" fill="#334155">minc -r /mnt/root</text>

<text x="28" y="168" font-size="11.5" fill="#0f766e">◎ 変換不要・-b ホストバインド・marten commit と高い互換性</text>
<text x="28" y="190" font-size="11.5" fill="#be123c">△ find-paths はパス名再オープン → unlinked オープン FD で -EIO</text>
<text x="28" y="212" font-size="11.5" fill="#b45309">△ 移行はコールドのみ（QEMU &gt;= 10.0, virtiofsd &gt;= 1.13 必要）</text>

<!-- blk -->
<rect x="570" y="10" width="540" height="225" rx="10" fill="#f0fdfa" stroke="#0f766e" stroke-width="2"/>
<rect x="570" y="10" width="540" height="32" rx="10" fill="#0f766e"/>
<text x="840" y="31" text-anchor="middle" font-size="13.5" font-weight="800" fill="#fff">方式 2: blk モード (MINC_QEMU_FS=blk) ★完全C/R &amp; ライブ移行</text>

<rect x="588" y="54" width="212" height="40" rx="5" fill="#ffffff" stroke="#0f766e"/>
<text x="694" y="72" text-anchor="middle" font-size="11" font-weight="700" fill="#0f766e">読取専用層: layer.sfs (SquashFS)</text>
<text x="694" y="87" text-anchor="middle" font-size="10" fill="#475569">非特権 mksquashfs → /dev/vdb.. (ro)</text>

<rect x="588" y="102" width="212" height="42" rx="5" fill="#fffbeb" stroke="#b45309"/>
<text x="694" y="120" text-anchor="middle" font-size="11" font-weight="700" fill="#92400e">書込層: storage.qcow2 (ext4)</text>
<text x="694" y="136" text-anchor="middle" font-size="10" fill="#475569">mke2fs -d + qcow2 → /dev/vda (rw0)</text>

<line x1="802" y1="74" x2="848" y2="90" stroke="#0f766e" stroke-width="2" marker-end="url(#arr-teal)"/>
<line x1="802" y1="122" x2="848" y2="106" stroke="#b45309" stroke-width="2" marker-end="url(#arr-amber)"/>

<rect x="854" y="54" width="240" height="90" rx="6" fill="#ffffff" stroke="#0f766e" stroke-width="1.8"/>
<text x="974" y="74" text-anchor="middle" font-size="11.5" font-weight="800" fill="#0f766e">ゲスト内 OverlayFS (mount_blk)</text>
<text x="974" y="94" text-anchor="middle" font-size="10.5" fill="#1e293b">lowerdir=/mnt/lowers/* (SquashFS)</text>
<text x="974" y="111" text-anchor="middle" font-size="10.5" fill="#1e293b">upperdir=/mnt/rw/upper (ext4)</text>
<text x="974" y="130" text-anchor="middle" font-size="10.5" font-weight="700" fill="#0f766e">完全なローカル POSIX FS セマンティクス</text>

<text x="588" y="168" font-size="11.5" font-weight="700" fill="#0f766e">◎ unlinked オープン FD 完全保持（ext4 inode そのまま凍結）</text>
<text x="588" y="190" font-size="11.5" font-weight="700" fill="#0f766e">◎ blockdev-snapshot-sync による瞬時 CoW スナップショット＆並列クローン</text>
<text x="588" y="212" font-size="11.5" font-weight="700" fill="#3730a3">◎ NBD drive-mirror + KVM Pre-Copy でルートレスライブ移行（停止 ~10ms）</text>
</svg>'''


def svg_qemu_live_migration() -> str:
    return f'''<svg viewBox="0 0 1120 260" xmlns="http://www.w3.org/2000/svg" style="font-family:var(--font-sans);">
{SVG_DEFS}
<!-- Source Box -->
<rect x="10" y="10" width="320" height="240" rx="9" fill="#eef2ff" stroke="#4f46e5" stroke-width="2"/>
<text x="170" y="34" text-anchor="middle" font-size="13" font-weight="800" fill="#3730a3">移行元 QEMU (稼働中・非特権)</text>
<rect x="26" y="48" width="288" height="44" rx="5" fill="#ffffff" stroke="#818cf8"/>
<text x="170" y="66" text-anchor="middle" font-size="11.5" font-weight="700" fill="#1e1b4b">rw0 (storage.qcow2)</text>
<text x="170" y="83" text-anchor="middle" font-size="10.5" fill="#475569">QMP drive-mirror (sync=full) 稼働中書込も同期</text>

<rect x="26" y="102" width="288" height="52" rx="5" fill="#ffffff" stroke="#818cf8"/>
<text x="170" y="121" text-anchor="middle" font-size="11.5" font-weight="700" fill="#1e1b4b">ゲスト RAM (KVM ダーティページ追跡)</text>
<text x="170" y="139" text-anchor="middle" font-size="10.5" fill="#475569">QMP migrate-live (downtime-limit=50ms)</text>

<rect x="26" y="164" width="288" height="72" rx="5" fill="#fff1f2" stroke="#be123c"/>
<text x="170" y="183" text-anchor="middle" font-size="11.5" font-weight="800" fill="#be123c">切替ウィンドウ: 約 10 ms!</text>
<text x="170" y="201" text-anchor="middle" font-size="10.5" fill="#881337">最終ダーティページ＋vCPU状態転送後に停止</text>
<text x="170" y="218" text-anchor="middle" font-size="10.5" fill="#0f766e">※途中失敗時は移行元を無停止のまま安全維持</text>

<!-- Center SSH Tunnel -->
<rect x="372" y="26" width="376" height="206" rx="10" fill="#0f172a"/>
<text x="560" y="52" text-anchor="middle" font-size="13" font-weight="800" fill="#67e8f9">単一 SSH 接続 (ControlMaster + ssh -L)</text>
<text x="560" y="72" text-anchor="middle" font-size="11" fill="#94a3b8">sudo 不要・CRIU 不要・TCP 22 番のみ</text>

<rect x="392" y="88" width="336" height="56" rx="6" fill="#1e293b" stroke="#f59e0b"/>
<text x="560" y="108" text-anchor="middle" font-size="11.5" font-weight="700" fill="#fcd34d">Tunnel 1: -L fwd-nbd : dst/nbd.sock</text>
<text x="560" y="128" text-anchor="middle" font-size="10.5" fill="#e2e8f0">NBD ライブブロックミラー (rw0 → dst rw0-node)</text>

<rect x="392" y="156" width="336" height="56" rx="6" fill="#1e293b" stroke="#38bdf8"/>
<text x="560" y="176" text-anchor="middle" font-size="11.5" font-weight="700" fill="#7dd3fc">Tunnel 2: -L fwd-mig : dst/mig.sock</text>
<text x="560" y="196" text-anchor="middle" font-size="10.5" fill="#e2e8f0">KVM Pre-Copy RAM + デバイス状態ストリーム</text>

<line x1="332" y1="115" x2="388" y2="115" stroke="#f59e0b" stroke-width="2.2" marker-end="url(#arr-amber)"/>
<line x1="730" y1="115" x2="784" y2="115" stroke="#f59e0b" stroke-width="2.2" marker-end="url(#arr-amber)"/>
<line x1="332" y1="182" x2="388" y2="182" stroke="#4f46e5" stroke-width="2.2" marker-end="url(#arr)"/>
<line x1="730" y1="182" x2="784" y2="182" stroke="#4f46e5" stroke-width="2.2" marker-end="url(#arr)"/>

<!-- Dest Box -->
<rect x="790" y="10" width="320" height="240" rx="9" fill="#f0fdfa" stroke="#0f766e" stroke-width="2"/>
<text x="950" y="34" text-anchor="middle" font-size="13" font-weight="800" fill="#0f766e">移行先 QEMU (非特権・待機起動)</text>
<rect x="806" y="48" width="288" height="44" rx="5" fill="#ffffff" stroke="#0f766e"/>
<text x="950" y="66" text-anchor="middle" font-size="11.5" font-weight="700" fill="#0f766e">nbd-server-start + block-export-add</text>
<text x="950" y="83" text-anchor="middle" font-size="10.5" fill="#475569">空スパース qcow2 へリアルタイム受信</text>

<rect x="806" y="102" width="288" height="52" rx="5" fill="#ffffff" stroke="#0f766e"/>
<text x="950" y="121" text-anchor="middle" font-size="11.5" font-weight="700" fill="#0f766e">-incoming unix:mig.sock</text>
<text x="950" y="139" text-anchor="middle" font-size="10.5" fill="#475569">Pre-Copy RAM 受信 &amp; SLIRP 新ポート (-p)</text>

<rect x="806" y="164" width="288" height="72" rx="5" fill="#0f766e"/>
<text x="950" y="185" text-anchor="middle" font-size="12" font-weight="800" fill="#fff">qemu-live-finish</text>
<text x="950" y="204" text-anchor="middle" font-size="10.5" fill="#ccfbf1">NBD停止 → QMP cont → ermine-agent hwclock</text>
<text x="950" y="222" text-anchor="middle" font-size="10.5" font-weight="700" fill="#fef08a">unlinked FD・ポート再バインド付きで即再開!</text>
</svg>'''


def svg_uml_hibernate() -> str:
    return f'''<svg viewBox="0 0 1120 240" xmlns="http://www.w3.org/2000/svg" style="font-family:var(--font-sans);">
{SVG_DEFS}
<!-- Memory Map -->
<rect x="10" y="12" width="490" height="216" rx="9" fill="#f8fafc" stroke="#475569" stroke-width="1.6"/>
<text x="255" y="34" text-anchor="middle" font-size="13" font-weight="800" fill="#1e293b">vmlinuz.um 仮想アドレス空間と pfn_is_nosave()</text>

<rect x="26" y="46" width="458" height="24" rx="4" fill="#e2e8f0"/><text x="36" y="62" font-size="11" fill="#475569">.text / .rodata / .syscall_stub — 非保存 (同一ELFバイナリで保証)</text>
<rect x="26" y="74" width="458" height="26" rx="4" fill="#fff1f2" stroke="#be123c"/><text x="36" y="91" font-size="11" font-weight="700" fill="#be123c">.data..nosave (__nosavedata) — 非保存 ★新プロセスのホストFD保持</text>
<rect x="26" y="104" width="458" height="26" rx="4" fill="#e0e7ff" stroke="#4f46e5"/><text x="36" y="121" font-size="11" font-weight="700" fill="#3730a3">.data / .bss — 保存 (init_task, mm_list, VFS, NetStack)</text>
<rect x="26" y="134" width="458" height="24" rx="4" fill="#fef3c7"/><text x="36" y="150" font-size="11" fill="#92400e">_end .. uml_reserved (glibc heap) — 非保存 (復元側libcを破壊しない)</text>
<rect x="26" y="162" width="458" height="28" rx="4" fill="#0f766e"/><text x="36" y="180" font-size="11.5" font-weight="700" fill="#fff">uml_reserved .. high_physmem (ゲストRAM) — 使用中ページのみLZ4保存</text>
<rect x="26" y="194" width="458" height="24" rx="4" fill="#f0fdfa" stroke="#0f766e"/><text x="36" y="210" font-size="11" fill="#0f766e">VMALLOC_START .. end_vm — 復元後に um_tlb_sync(&amp;init_mm) で再構築</text>

<!-- Restore Flow -->
<rect x="520" y="12" width="590" height="216" rx="9" fill="#eef2ff" stroke="#4f46e5" stroke-width="1.8"/>
<text x="815" y="34" text-anchor="middle" font-size="13" font-weight="800" fill="#3730a3">UML 自己ハイバネーション復元シーケンス (hibernate.c)</text>

<rect x="536" y="48" width="170" height="52" rx="6" fill="#ffffff" stroke="#6366f1"/>
<text x="621" y="68" text-anchor="middle" font-size="11" font-weight="700" fill="#1e1b4b">1. 新 vmlinuz.um 起動</text>
<text x="621" y="86" text-anchor="middle" font-size="10" fill="#475569">ASLR無効 + LZ4展開ロード</text>

<line x1="708" y1="74" x2="730" y2="74" stroke="#4f46e5" stroke-width="1.8" marker-end="url(#arr)"/>

<rect x="734" y="48" width="172" height="52" rx="6" fill="#ffffff" stroke="#6366f1"/>
<text x="820" y="68" text-anchor="middle" font-size="11" font-weight="700" fill="#1e1b4b">2. swsusp_arch_resume</text>
<text x="820" y="86" text-anchor="middle" font-size="10" fill="#475569">安全スタックでPBEコピー</text>

<line x1="908" y1="74" x2="930" y2="74" stroke="#4f46e5" stroke-width="1.8" marker-end="url(#arr)"/>

<rect x="934" y="48" width="160" height="52" rx="6" fill="#ffffff" stroke="#6366f1"/>
<text x="1014" y="68" text-anchor="middle" font-size="11" font-weight="700" fill="#1e1b4b">3. vmalloc再構築</text>
<text x="1014" y="86" text-anchor="middle" font-size="10" fill="#475569">kernel_longjmp で復帰</text>

<path d="M 1014 102 L 1014 126 L 621 126 L 621 142" fill="none" stroke="#0f766e" stroke-width="1.8" marker-end="url(#arr-teal)"/>

<rect x="536" y="146" width="170" height="64" rx="6" fill="#f0fdfa" stroke="#0f766e"/>
<text x="621" y="166" text-anchor="middle" font-size="11" font-weight="700" fill="#0f766e">4. syscore / dpm</text>
<text x="621" y="183" text-anchor="middle" font-size="10" fill="#334155">時刻同期・epoll再登録</text>
<text x="621" y="198" text-anchor="middle" font-size="10" fill="#334155">vec0 再接続</text>

<line x1="708" y1="178" x2="730" y2="178" stroke="#0f766e" stroke-width="1.8" marker-end="url(#arr-teal)"/>

<rect x="734" y="146" width="172" height="64" rx="6" fill="#f0fdfa" stroke="#0f766e"/>
<text x="820" y="166" text-anchor="middle" font-size="11" font-weight="700" fill="#0f766e">5. hostfs 再配置</text>
<text x="820" y="183" text-anchor="middle" font-size="10" fill="#334155">新パスへFD再オープン</text>
<text x="820" y="198" text-anchor="middle" font-size="10" fill="#334155">.minc-orphan 復元</text>

<line x1="908" y1="178" x2="930" y2="178" stroke="#0f766e" stroke-width="1.8" marker-end="url(#arr-teal)"/>

<rect x="934" y="146" width="160" height="64" rx="6" fill="#0f766e"/>
<text x="1014" y="166" text-anchor="middle" font-size="11.5" font-weight="800" fill="#fff">6. スタブ再生成</text>
<text x="1014" y="184" text-anchor="middle" font-size="10" fill="#ccfbf1">flush_tlb_mm + thaw</text>
<text x="1014" y="200" text-anchor="middle" font-size="10" font-weight="700" fill="#fef08a">uml-restore.ok (~642ms)</text>
</svg>'''

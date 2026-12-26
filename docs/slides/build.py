#!/usr/bin/env python3
"""Build self-contained HTML lecture slides for MINCS (Japanese, ~100 slides)."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from diagrams import esc
from slides_data import load_all_slides


TITLE = "MINCS 完全解説講義 — POSIXシェルで読み解くLinuxコンテナとルートレスC/Rの設計"
AUTHOR = "Masami Hiramatsu / MINCS Project"
TOTAL_CHAPTERS = 12


def render_cover(slide: dict, page_num: int, total: int) -> str:
    tags = "".join(f'<span class="cover-tag">{esc(t)}</span>' for t in slide.get("tags", []))
    return f'''<section class="slide slide-cover" data-kind="cover" data-chapter="{esc(slide['chapter'])}" data-title="{esc(slide['title'])}">
  <div class="cover-top">
    <div class="cover-badge">MINCS TECHNICAL LECTURE SERIES</div>
    <div class="cover-meta-right">Pure POSIX #!/bin/sh · 12 Chapters · {total} Slides</div>
  </div>
  <div class="cover-main">
    <div>
      <h1 class="cover-title">{slide['headline_html']}</h1>
      <p class="cover-subtitle">{esc(slide['subtitle'])}</p>
      <div class="cover-tags">{tags}</div>
    </div>
    <div>{slide['hero_svg']}</div>
  </div>
  <div class="cover-footer">
    <div class="cover-author">
      {esc(AUTHOR)}
      <small>Minimum Container Shellscripts — 学習・教材向け講義スライド（ソースコード準拠）</small>
    </div>
    <div class="cover-stats">
      <div class="cover-stat"><strong>~12k</strong><span>LOC (POSIX sh)</span></div>
      <div class="cover-stat"><strong>4 + 15</strong><span>CLI + libexec</span></div>
      <div class="cover-stat"><strong>3</strong><span>C/R Backends</span></div>
      <div class="cover-stat"><strong>{total}</strong><span>Slides</span></div>
    </div>
  </div>
</section>'''


def render_section(slide: dict, page_num: int, total: int) -> str:
    ch_num = slide["ch_num"]
    dots = []
    for i in range(1, TOTAL_CHAPTERS + 1):
        cls = "section-dot"
        if i < ch_num:
            cls += " done"
        elif i == ch_num:
            cls += " current"
        dots.append(f'<span class="{cls}"></span>')
    goals_li = "".join(f"<li>{g}</li>" for g in slide["goals"])
    return f'''<section class="slide slide-section" data-kind="section" data-chapter="{esc(slide['chapter'])}" data-title="{esc(slide['title'])}">
  <div class="section-top">
    <div class="section-kicker">CHAPTER {ch_num:02d} / {TOTAL_CHAPTERS:02d}</div>
    <div class="section-progress-dots">{"".join(dots)}</div>
  </div>
  <div class="section-body">
    <div class="section-num">{ch_num:02d}</div>
    <div>
      <h2 class="section-title">{esc(slide['title'])}</h2>
      <p class="section-en">{esc(slide.get('en_title', ''))}</p>
      <div class="section-goals">
        <div class="section-goals-label">この章の学習目標 / Learning Objectives</div>
        <ul>{goals_li}</ul>
      </div>
    </div>
  </div>
  <div class="section-footer">
    <span>MINCS 完全解説講義 — {esc(AUTHOR)}</span>
    <span>Slide {page_num} / {total}</span>
  </div>
</section>'''


def render_content(slide: dict, page_num: int, total: int) -> str:
    tag = f'<span class="slide-subtitle-tag">{esc(slide["tag"])}</span>' if slide.get("tag") else ""
    return f'''<section class="slide slide-content" data-kind="content" data-chapter="{esc(slide['chapter'])}" data-title="{esc(slide['title'])}">
  <header class="slide-header">
    <div class="slide-header-left">
      <span class="slide-ch-pill">{esc(slide['chapter'])}</span>
      <h2 class="slide-title">{esc(slide['title'])}</h2>
    </div>
    {tag}
  </header>
  <div class="slide-body">
    {slide['body_html']}
  </div>
  <footer class="slide-footer">
    <span>MINCS 技術解説講義 — {esc(AUTHOR)}</span>
    <span>{esc(slide['chapter'])}</span>
    <span class="page-num">{page_num} / {total}</span>
  </footer>
</section>'''


def build() -> Path:
    slides = load_all_slides()
    total = len(slides)
    rendered = []
    for idx, slide in enumerate(slides, 1):
        kind = slide.get("kind", "content")
        if kind == "cover":
            rendered.append(render_cover(slide, idx, total))
        elif kind == "section":
            rendered.append(render_section(slide, idx, total))
        else:
            rendered.append(render_content(slide, idx, total))

    template = (ROOT / "template.html").read_text(encoding="utf-8")
    out_html = (
        template
        .replace("{{TITLE}}", esc(TITLE))
        .replace("{{TOTAL_SLIDES}}", str(total))
        .replace("{{SLIDES_HTML}}", "\n".join(rendered))
    )
    out_path = ROOT / "mincs-lecture-ja.html"
    out_path.write_text(out_html, encoding="utf-8")
    print(f"Built {out_path} ({total} slides, {len(out_html):,} bytes)")
    return out_path


if __name__ == "__main__":
    build()

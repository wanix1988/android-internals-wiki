#!/usr/bin/env python3
"""Build the weekly Android Internals EPUB snapshot."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


SUMMARY_LINK = re.compile(r"\[[^\]]+\]\(([^)#]+\.md)(?:#[^)]+)?\)")
MARKDOWN_IMAGE = re.compile(r"(!\[[^\]]*\]\()([^)\s]+)(\))")
HTML_IMAGE = re.compile(r"(<img\b[^>]*\bsrc=[\"'])([^\"']+)([\"'])", re.IGNORECASE)


def summary_files(summary: Path) -> list[Path]:
    paths: list[Path] = []
    seen: set[Path] = set()
    for line in summary.read_text(encoding="utf-8").splitlines():
        match = SUMMARY_LINK.search(line)
        if not match:
            continue
        path = (summary.parent / match.group(1)).resolve()
        if path.name == "support.md":
            continue
        if path.is_file() and path not in seen:
            seen.add(path)
            paths.append(path)
    if not paths:
        raise RuntimeError("src/SUMMARY.md does not contain any Markdown chapters")
    return paths


def filtered_copy(repo_root: Path, staging_root: Path) -> list[Path]:
    source = repo_root / "src"
    staged_src = staging_root / "src"
    shutil.copytree(source, staged_src)
    subprocess.run(
        [
            sys.executable,
            str(repo_root / "tools" / "filter_frontmatter.py"),
            str(staged_src),
            "--force-python",
        ],
        check=True,
    )

    for path in staged_src.rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        text = normalize_resource_paths(text, path, staged_src)
        path.write_text(text, encoding="utf-8")

    staged_summary = staged_src / "SUMMARY.md"
    return summary_files(staged_summary)


def normalize_resource_paths(text: str, markdown_file: Path, staged_src: Path) -> str:
    def resolve_markdown(match: re.Match[str]) -> str:
        prefix, resource, suffix = match.groups()
        if "://" in resource or resource.startswith(("data:", "/")):
            return match.group(0)
        resolved = (markdown_file.parent / resource).resolve()
        if resolved.is_file():
            return f"{prefix}{resolved}{suffix}"
        if (staged_src / resource.lstrip("/")).is_file():
            return f"{prefix}{(staged_src / resource.lstrip('/')).resolve()}{suffix}"
        return match.group(0)

    def resolve_html(match: re.Match[str]) -> str:
        prefix, resource, suffix = match.groups()
        if "://" in resource or resource.startswith(("data:", "/")):
            return match.group(0)
        resolved = (markdown_file.parent / resource).resolve()
        if resolved.is_file():
            return f"{prefix}{resolved}{suffix}"
        return match.group(0)

    text = MARKDOWN_IMAGE.sub(resolve_markdown, text)
    return HTML_IMAGE.sub(resolve_html, text)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--date", required=True)
    args = parser.parse_args()

    repo_root = args.repo.resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    pandoc = shutil.which("pandoc")
    if pandoc is None:
        raise RuntimeError("pandoc is required; install it with: apt-get install -y pandoc")

    staging = Path(tempfile.mkdtemp(prefix="aiw-epub-"))
    try:
        chapters = filtered_copy(repo_root, staging)
        staged_src = staging / "src"

        copyright_page = staging / "00-copyright.md"
        copyright_page.write_text(
            "\n".join(
                [
                    "# 版权与使用说明",
                    "",
                    "《Android 技术内幕：系统机制、性能优化与工具实战》",
                    "",
                    "作者：高建武（Gracker）",
                    "",
                    f"快照版本：`{args.tag}`",
                    f"构建日期：`{args.date}`",
                    "",
                    "正文和电子书可以公开阅读。社区使用按 CC BY-NC-SA 4.0：",
                    "非商业转载和改编须署名，并保留相同许可。",
                    "",
                    "出版、上架销售、收费培训或把正文打进付费产品，需要版权人的书面授权。",
                    "",
                    "本书引用的 AOSP 源码遵循 Apache License 2.0；引用他人内容均已标注原始出处。",
                    "",
                ]
            ),
            encoding="utf-8",
        )

        support = staged_src / "preface" / "support.md"
        support_front = staging / "01-support-front.md"
        support_back = staging / "zz-support-back.md"
        if support.is_file():
            support_text = support.read_text(encoding="utf-8")
            support_front.write_text(support_text, encoding="utf-8")
            support_back.write_text(support_text, encoding="utf-8")

        inputs: list[Path] = [copyright_page]
        if support_front.is_file():
            inputs.append(support_front)
        inputs.extend(chapters)
        if support_back.is_file():
            inputs.append(support_back)

        epub_name = f"android-internals-wiki-{args.tag}.epub"
        epub_path = output / epub_name
        command = [
            pandoc,
            "--from=markdown+yaml_metadata_block",
            "--to=epub3",
            "--standalone",
            "--toc",
            "--toc-depth=2",
            "--split-level=1",
            "--metadata",
            "title=Android 技术内幕：系统机制、性能优化与工具实战",
            "--metadata",
            "author=高建武（Gracker）",
            "--metadata",
            "language=zh-CN",
            "--metadata",
            f'date={args.date}',
            f"--resource-path={staged_src}",
            "--output",
            str(epub_path),
            *[str(path) for path in inputs],
        ]
        subprocess.run(command, check=True)

        release_notes = output / "RELEASE_NOTES.md"
        release_notes.write_text(
            "\n".join(
                [
                    "# Android 技术内幕 EPUB",
                    "",
                    f"- 构建日期：{args.date}",
                    f"- 基础版本：{args.tag}",
                    "- 内容快照：当前 `master` 分支",
                    "- 文件：`" + epub_name + "`",
                    "",
                    "本 EPUB 按 CC BY-NC-SA 4.0 提供，仅供个人学习、研究和非商业使用。",
                    "",
                ]
            ),
            encoding="utf-8",
        )

        print(epub_path)
        print(release_notes)
        return 0
    finally:
        shutil.rmtree(staging)


if __name__ == "__main__":
    raise SystemExit(main())

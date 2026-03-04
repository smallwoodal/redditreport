from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from core.models import Comment


def create_output_dir(base_dir: str | Path = "outputs") -> Path:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = Path(base_dir) / timestamp
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def write_comments_jsonl(path: str | Path, comments: list[Comment]) -> None:
    path = Path(path)
    with path.open("w", encoding="utf-8") as f:
        for comment in comments:
            f.write(json.dumps(comment.to_dict(), ensure_ascii=True) + "\n")


def write_analysis_json(path: str | Path, analysis: dict[str, Any]) -> None:
    path = Path(path)
    with path.open("w", encoding="utf-8") as f:
        json.dump(analysis, f, indent=2, ensure_ascii=True)


def write_report_files(path_md: str | Path, path_html: str | Path, markdown: str, html: str) -> None:
    Path(path_md).write_text(markdown, encoding="utf-8")
    Path(path_html).write_text(html, encoding="utf-8")

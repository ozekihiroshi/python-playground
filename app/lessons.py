from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re

MATERIALS_ROOT = Path(__file__).resolve().parent.parent / "materials"

CHAPTER_MAP: dict[str, tuple[int, str, str]] = {
    "scratchpad": (0, "第0章 準備・フリー実験", "Chapter 0: Setup & Scratchpad"),
    "00_start_here.ipynb": (0, "第0章 準備・フリー実験", "Chapter 0: Setup & Scratchpad"),
    "01_programs_values_output.ipynb": (1, "第1章 プログラムと基本処理", "Chapter 1: Foundations"),
    "02_variables_types_calculations.ipynb": (1, "第1章 プログラムと基本処理", "Chapter 1: Foundations"),
    "03_basic_scalar_types.ipynb": (1, "第1章 プログラムと基本処理", "Chapter 1: Foundations"),
    "04_strings_input_formatting.ipynb": (1, "第1章 プログラムと基本処理", "Chapter 1: Foundations"),
    "03_conditions_boundaries.ipynb": (1, "第1章 プログラムと基本処理", "Chapter 1: Foundations"),
    "04_loops_accumulators.ipynb": (1, "第1章 プログラムと基本処理", "Chapter 1: Foundations"),
    "P1_weekly_support_report.ipynb": (1, "第1章 プログラムと基本処理", "Chapter 1: Foundations"),
    "P1_weekly_support_report_dual_path.ipynb": (1, "第1章 プログラムと基本処理", "Chapter 1: Foundations"),
    "05_lists_dictionaries_records.ipynb": (2, "第2章 コレクション・関数・CSV", "Chapter 2: Structures, Functions & CSV"),
    "06_functions_errors_testing.ipynb": (2, "第2章 コレクション・関数・CSV", "Chapter 2: Structures, Functions & CSV"),
    "07_files_csv.ipynb": (2, "第2章 コレクション・関数・CSV", "Chapter 2: Structures, Functions & CSV"),
    "P2_csv_library_manager.ipynb": (2, "第2章 コレクション・関数・CSV", "Chapter 2: Structures, Functions & CSV"),
    "P2_monthly_centre_report.ipynb": (2, "第2章 コレクション・関数・CSV", "Chapter 2: Structures, Functions & CSV"),
    "07_tables_csv_pandas.ipynb": (3, "第3章 表データと pandas", "Chapter 3: Tabular Data & pandas"),
    "08_filtering_boolean_logic.ipynb": (3, "第3章 表データと pandas", "Chapter 3: Tabular Data & pandas"),
    "09_cleaning_audit_trail.ipynb": (3, "第3章 表データと pandas", "Chapter 3: Tabular Data & pandas"),
    "10_grouping_statistics.ipynb": (3, "第3章 表データと pandas", "Chapter 3: Tabular Data & pandas"),
    "P3_learning_centres_analysis.ipynb": (3, "第3章 表データと pandas", "Chapter 3: Tabular Data & pandas"),
    "P3A_school_meal_delivery_review.ipynb": (3, "第3章 表データと pandas", "Chapter 3: Tabular Data & pandas"),
    "P3B_bus_service_review.ipynb": (3, "第3章 表データと pandas", "Chapter 3: Tabular Data & pandas"),
    "P3C_water_point_review.ipynb": (3, "第3章 表データと pandas", "Chapter 3: Tabular Data & pandas"),
    "13_objects_classes.ipynb": (4, "第4章 オブジェクトとクラス", "Chapter 4: Objects & Classes"),
    "14_object_state_validation.ipynb": (4, "第4章 オブジェクトとクラス", "Chapter 4: Objects & Classes"),
    "15_composition_responsibility.ipynb": (4, "第4章 オブジェクトとクラス", "Chapter 4: Objects & Classes"),
    "16_object_persistence_testing.ipynb": (4, "第4章 オブジェクトとクラス", "Chapter 4: Objects & Classes"),
    "P4_equipment_lending.ipynb": (4, "第4章 オブジェクトとクラス", "Chapter 4: Objects & Classes"),
    "11_visualisation_evidence.ipynb": (5, "第5章 可視化と根拠", "Chapter 5: Visualisation & Evidence"),
    "17_question_to_chart.ipynb": (5, "第5章 可視化と根拠", "Chapter 5: Visualisation & Evidence"),
    "18_honest_comparisons.ipynb": (5, "第5章 可視化と根拠", "Chapter 5: Visualisation & Evidence"),
    "19_evidence_statements.ipynb": (5, "第5章 可視化と根拠", "Chapter 5: Visualisation & Evidence"),
    "P5_clinic_wait_evidence.ipynb": (5, "第5章 可視化と根拠", "Chapter 5: Visualisation & Evidence"),
    "20_inspect_before_loading.ipynb": (6, "第6章 大規模データと再現性", "Chapter 6: Scaling & Reproducibility"),
    "12_scaling_chunks_validation.ipynb": (6, "第6章 大規模データと再現性", "Chapter 6: Scaling & Reproducibility"),
    "21_chunked_aggregation.ipynb": (6, "第6章 大規模データと再現性", "Chapter 6: Scaling & Reproducibility"),
    "22_reconcile_reproduce.ipynb": (6, "第6章 大規模データと再現性", "Chapter 6: Scaling & Reproducibility"),
    "P6_clinic_stock_scaleup.ipynb": (6, "第6章 大規模データと再現性", "Chapter 6: Scaling & Reproducibility"),
}

ORDER_INDEX = {name: i for i, name in enumerate(CHAPTER_MAP.keys())}

MAX_CELLS = 120
MAX_CELL_BYTES = 64 * 1024
MAX_TOTAL_BYTES = 400 * 1024


@dataclass(frozen=True)
class LessonMeta:
    id: str
    lang: str
    filename: str
    chapter_num: int
    chapter_label: str
    title: str
    code_cell_count: int


def _extract_heading(cells: list[dict], fallback: str) -> str:
    for cell in cells:
        if cell.get("type") == "markdown":
            for line in str(cell.get("source", "")).splitlines():
                m = re.match(r"^#\s+(.+)$", line.strip())
                if m:
                    return m.group(1).strip()
    return fallback


def _parse_ipynb(path: Path) -> list[dict[str, str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    cells: list[dict[str, str]] = []
    for idx, raw in enumerate(data.get("cells", [])):
        ctype = raw.get("cell_type")
        if ctype not in ("markdown", "code"):
            continue
        src_val = raw.get("source", "")
        source = "".join(src_val) if isinstance(src_val, list) else str(src_val)
        cid = str(raw.get("id") or f"cell-{idx + 1}")
        cells.append({"id": cid, "type": ctype, "source": source})
    return cells


def _scratchpad_cells(lang: str) -> list[dict[str, str]]:
    if lang == "ja":
        return [
            {
                "id": "md-1",
                "type": "markdown",
                "source": (
                    "# フリー実験（Python 3.12 Playground）\n\n"
                    "アカウント不要で Python・`pandas`・`matplotlib` をそのまま試せます。\n"
                    "`Ctrl + Enter`（または `Shift + Enter`）でセルを実行できます。"
                ),
            },
            {
                "id": "code-1",
                "type": "code",
                "source": (
                    "import pandas as pd\n"
                    "import matplotlib.pyplot as plt\n\n"
                    "df = pd.read_csv('data/learning_centres_sample.csv')\n"
                    "print('行数:', len(df))\n"
                    "df.head()"
                ),
            },
        ]
    return [
        {
            "id": "md-1",
            "type": "markdown",
            "source": (
                "# Scratchpad (Python 3.12 Playground)\n\n"
                "Try Python, `pandas`, and `matplotlib` right in your browser — no account needed.\n"
                "Press `Ctrl + Enter` (or `Shift + Enter`) to run a cell."
            ),
        },
        {
            "id": "code-1",
            "type": "code",
            "source": (
                "import pandas as pd\n"
                "import matplotlib.pyplot as plt\n\n"
                "df = pd.read_csv('data/learning_centres_sample.csv')\n"
                "print('Rows:', len(df))\n"
                "df.head()"
            ),
        },
    ]


def load_catalog() -> tuple[list[LessonMeta], dict[str, list[dict[str, str]]]]:
    metas: list[LessonMeta] = []
    lesson_cells: dict[str, list[dict[str, str]]] = {}

    for lang in ("ja", "en"):
        # Scratchpad
        sp_id = f"{lang}/scratchpad"
        sp_cells = _scratchpad_cells(lang)
        ch_num, ch_ja, ch_en = CHAPTER_MAP["scratchpad"]
        metas.append(
            LessonMeta(
                id=sp_id,
                lang=lang,
                filename="scratchpad",
                chapter_num=ch_num,
                chapter_label=ch_ja if lang == "ja" else ch_en,
                title="フリー実験（Scratchpad）" if lang == "ja" else "Free Scratchpad",
                code_cell_count=1,
            )
        )
        lesson_cells[sp_id] = sp_cells

        folder = MATERIALS_ROOT / "ja" if lang == "ja" else MATERIALS_ROOT
        if not folder.exists():
            continue

        nb_files = sorted(
            (p for p in folder.glob("*.ipynb") if p.is_file()),
            key=lambda p: (ORDER_INDEX.get(p.name, 999), p.name),
        )
        for nb_path in nb_files:
            lid = f"{lang}/{nb_path.name}"
            cells = _parse_ipynb(nb_path)
            ch_num, ch_ja, ch_en = CHAPTER_MAP.get(
                nb_path.name,
                (9, "その他", "Other"),
            )
            title = _extract_heading(cells, nb_path.stem)
            code_cnt = sum(1 for c in cells if c["type"] == "code")
            metas.append(
                LessonMeta(
                    id=lid,
                    lang=lang,
                    filename=nb_path.name,
                    chapter_num=ch_num,
                    chapter_label=ch_ja if lang == "ja" else ch_en,
                    title=title,
                    code_cell_count=code_cnt,
                )
            )
            lesson_cells[lid] = cells

    return metas, lesson_cells


def validate_cells(raw_cells: list[dict]) -> list[dict[str, str]]:
    if not isinstance(raw_cells, list) or len(raw_cells) == 0:
        raise ValueError("セルが空です。")
    if len(raw_cells) > MAX_CELLS:
        raise ValueError(f"セル数は最大 {MAX_CELLS} 個までです。")
    cleaned: list[dict[str, str]] = []
    total_bytes = 0
    for idx, c in enumerate(raw_cells):
        if not isinstance(c, dict):
            raise ValueError("セル形式が不正です。")
        ctype = str(c.get("type", "code"))
        if ctype not in ("markdown", "code"):
            raise ValueError(f"不正なセル種別です: {ctype}")
        cid = str(c.get("id") or f"cell-{idx + 1}")[:64]
        src = str(c.get("source", ""))
        size = len(src.encode("utf-8"))
        if size > MAX_CELL_BYTES:
            raise ValueError("1セルのサイズ上限（64 KB）を超えています。")
        total_bytes += size
        if total_bytes > MAX_TOTAL_BYTES:
            raise ValueError("ノートブック全体のサイズ上限（400 KB）を超えています。")
        cleaned.append({"id": cid, "type": ctype, "source": src})
    return cleaned


def build_ipynb_bytes(cells: list[dict[str, str]]) -> bytes:
    nb_cells = []
    for c in cells:
        lines = c["source"].splitlines(keepends=True)
        entry: dict = {
            "cell_type": c["type"],
            "id": c["id"],
            "metadata": {},
            "source": lines,
        }
        if c["type"] == "code":
            entry["execution_count"] = None
            entry["outputs"] = []
        nb_cells.append(entry)
    doc = {
        "cells": nb_cells,
        "metadata": {
            "kernelspec": {
                "display_name": "Python 3",
                "language": "python",
                "name": "python3",
            },
            "language_info": {"name": "python", "version": "3.12"},
        },
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    return json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8")

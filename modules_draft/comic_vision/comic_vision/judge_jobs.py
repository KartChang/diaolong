"""把固定特徵清單拆成小份判讀工作，並合併各份答案。

第六輪盲考時，一位判讀者一次回答兩包共 301 題，約 7 分鐘就答完，明顯沒有逐題細看。
這裡把清單依格子順序切成每份 1–3 格的小工作，並限制每份題數不超過上限（預設 40 題）。
每份工作是獨立資料夾，只放這幾格需要的成品圖、放大圖、比較圖、並排比對圖和設定圖。
各份答案交回後，用 merge_judge_answers 合併，並檢查有沒有漏答或重複。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


def _copy(src: str | Path, dst_dir: Path) -> str:
    src = Path(src)
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / src.name
    if src.exists() and not dst.exists():
        shutil.copy2(src, dst)
    return dst.name


def split_judge_jobs(checklist_dir, out_dir, max_panels: int = 3, max_questions: int = 40) -> Dict[str, Any]:
    checklist_dir = Path(checklist_dir)
    out_dir = Path(out_dir)
    data = json.loads((checklist_dir / "trait_checklist.json").read_text("utf-8"))
    by_panel: Dict[str, List[Dict[str, Any]]] = {}
    for q in data["questions"]:
        by_panel.setdefault(q["panel"], []).append(q)
    jobs_by_panel = {j["panel"]: j for j in data["jobs"]}
    order = [j["panel"] for j in data["jobs"]]

    groups: List[List[str]] = []
    current: List[str] = []
    count = 0
    for panel in order:
        n = len(by_panel.get(panel, []))
        if current and (len(current) >= max_panels or count + n > max_questions):
            groups.append(current)
            current, count = [], 0
        current.append(panel)
        count += n
    if current:
        groups.append(current)

    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = dict(source=str(checklist_dir), max_panels=max_panels, max_questions=max_questions,
                    total_questions=len(data["questions"]), jobs=[])
    for gi, panels in enumerate(groups, 1):
        job_id = f"job-{gi:02d}"
        jd = out_dir / job_id
        if jd.exists():
            shutil.rmtree(jd)
        jd.mkdir(parents=True)
        qs = [q for p in panels for q in by_panel.get(p, [])]
        images: List[str] = []
        for p in panels:
            j = jobs_by_panel[p]
            images.append("panels/" + _copy(j["panel_image"], jd / "panels"))
            for z in j["zoom_crops"]:
                images.append("crops/" + _copy(z["image"], jd / "crops"))
            images.append("crops/" + _copy(j["adjacent_strip"], jd / "crops"))
            images.append("crops/" + _copy(j["mirror_pair"], jd / "crops"))
            for c in j.get("compare_images", []):
                images.append("crops/" + _copy(c, jd / "crops"))
        for m in data.get("model_sheets", []):
            images.append("model-sheet/" + _copy(m, jd / "model-sheet"))
        local_qs = []
        for q in qs:
            q2 = dict(q)
            if q2.get("compare_image"):
                q2["compare_image"] = "crops/" + Path(q2["compare_image"]).name
            local_qs.append(q2)
        (jd / "questions.json").write_text(json.dumps(dict(
            job_id=job_id, panels=panels, question_count=len(local_qs), questions=local_qs),
            ensure_ascii=False, indent=1), "utf-8")
        lines = [f"# 固定特徵判讀工作 {job_id}", "",
                 f"這一份只負責 {'、'.join(panels)}，共 {len(local_qs)} 題。請逐題看圖作答，不要跳題。", "",
                 "每一題先看該格原圖 panels/，再看 crops/ 裡同一格的放大圖、相鄰格比較條和鏡像對照圖。",
                 "題目後面如果寫了並排比對圖，請打開那張圖，把成品和右邊的設定圖逐處比較後再回答。",
                 "答案只能是題目列出的選項。角色沒有出現回答「不適用」；部位被遮住或看不清楚回答「看不到」。",
                 "穿戴物的題目只看那一件東西本身在不在；武器完整性的題目要沿著整件武器從頭看到尾。",
                 "左右以角色自己的左右為準。", "",
                 "請把答案寫成 answers.json，格式為 {\"answers\": [{\"question_id\": ..., \"answer\": ..., \"reason\": ...}]}，每一題都要有答案和一句依據。", ""]
        for subject, rows in data.get("subjects", {}).items():
            lines.append(f"## 固定特徵：{subject}")
            lines += [f"- {t}" for t in rows]
            lines.append("")
        if data.get("items"):
            lines.append("## 要確認有沒有出現的穿戴物與攜帶物")
            lines += [f"- {it['subject']}：{it['item']}" for it in data["items"]]
            lines.append("")
        cur = None
        for q in local_qs:
            if q["panel"] != cur:
                cur = q["panel"]
                lines += ["", f"## {cur}", ""]
            line = f"- {q['question_id']}：{q['question']}（{'／'.join(q['answer_choices'])}）"
            if q.get("compare_image"):
                line += f"　並排比對圖：{q['compare_image']}"
            lines.append(line)
        (jd / "questions.md").write_text("\n".join(lines) + "\n", "utf-8")
        (jd / "README.md").write_text("\n".join(lines[:12]) + "\n", "utf-8")
        manifest["jobs"].append(dict(job_id=job_id, panels=panels, questions=len(local_qs),
                                     dir=str(jd), images=len(set(images)),
                                     over_limit=len(local_qs) > max_questions))
    manifest["job_count"] = len(manifest["jobs"])
    manifest["max_job_questions"] = max((j["questions"] for j in manifest["jobs"]), default=0)
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
    return manifest


def _load_answers(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text("utf-8"))
    if isinstance(data, list):
        return data
    for key in ("answers", "results"):
        if isinstance(data.get(key), list):
            return data[key]
    return []


def merge_judge_answers(jobs_dir, answer_paths: Optional[Iterable] = None, out_path=None) -> Dict[str, Any]:
    """合併各份工作的答案。answer_paths 未指定時，讀取每份工作資料夾裡的 answers.json。"""
    jobs_dir = Path(jobs_dir)
    manifest = json.loads((jobs_dir / "manifest.json").read_text("utf-8"))
    if answer_paths is None:
        answer_paths = [jobs_dir / j["job_id"] / "answers.json" for j in manifest["jobs"]]
    expected: Dict[str, Dict[str, Any]] = {}
    for j in manifest["jobs"]:
        qd = json.loads((jobs_dir / j["job_id"] / "questions.json").read_text("utf-8"))
        for q in qd["questions"]:
            expected[q["question_id"]] = q
    merged: Dict[str, Dict[str, Any]] = {}
    duplicates: List[str] = []
    unknown: List[str] = []
    invalid: List[Dict[str, Any]] = []
    missing_files: List[str] = []
    for ap in answer_paths:
        ap = Path(ap)
        if not ap.exists():
            missing_files.append(str(ap))
            continue
        for a in _load_answers(ap):
            qid = a.get("question_id")
            if qid not in expected:
                unknown.append(str(qid))
                continue
            if qid in merged:
                duplicates.append(qid)
                continue
            if a.get("answer") not in expected[qid]["answer_choices"]:
                invalid.append(dict(question_id=qid, answer=a.get("answer")))
            merged[qid] = dict(a, job_file=str(ap))
    unanswered = [qid for qid in expected if qid not in merged]
    flagged = [a for a in merged.values() if a.get("answer") in {"不符合", "疑似水平翻轉"}]
    result = dict(
        total_questions=len(expected),
        answered=len(merged),
        complete=not unanswered and not missing_files,
        unanswered=unanswered,
        duplicates=duplicates,
        unknown_question_ids=unknown,
        invalid_answers=invalid,
        missing_answer_files=missing_files,
        flagged=flagged,
        answers=[merged[qid] for qid in expected if qid in merged],
    )
    if out_path:
        Path(out_path).write_text(json.dumps(result, ensure_ascii=False, indent=1), "utf-8")
    return result

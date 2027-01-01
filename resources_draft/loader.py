# -*- coding: utf-8 -*-
"""載入並使用繁體中文小說文字錯誤資源；只產生複查候選，不改寫原文。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

RESOURCE_LISTS = {
    "measure_words": ("nouns", "known_wrong"),
    "synonym_dup": ("pairs", "fixed_patterns"),
    "connective_misuse": ("patterns",),
    "reference_ambiguity": ("patterns",),
    "common_typos": ("typos", "simplified", "conversion_errors", "de_particles"),
}
CONFIDENCES = {"high", "medium", "low"}
LEVEL = {"low": 0, "medium": 1, "high": 2}


class ResourceError(ValueError):
    """資源缺漏或格式不正確。"""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ResourceError(message)


def _regex(pattern: Any, where: str) -> None:
    _require(isinstance(pattern, str) and bool(pattern), f"{where}: regex 必須是非空字串")
    try:
        compiled = re.compile(pattern)
    except re.error as exc:
        raise ResourceError(f"{where}: 無效的 regex：{exc}") from exc
    _require(compiled.search("") is None, f"{where}: regex 不可匹配空字串")


def validate_resource(name: str, data: Any) -> None:
    _require(name in RESOURCE_LISTS, f"未知資源：{name}")
    _require(isinstance(data, dict), f"{name}: 最外層必須是物件")
    _require(data.get("schema_version") == "1.0", f"{name}: 不支援的 schema_version")
    sources = data.get("sources")
    _require(isinstance(sources, dict) and bool(sources), f"{name}: 缺少 sources")
    for key, url in sources.items():
        _require(isinstance(url, str) and url.startswith(("https://", "http://")),
                 f"{name}: 無效來源 {key}")
    refs = data.get("list_sources")
    _require(isinstance(refs, dict), f"{name}: 缺少 list_sources")
    for field in RESOURCE_LISTS[name]:
        value = data.get(field)
        expected = dict if field == "nouns" else list
        _require(isinstance(value, expected) and bool(value), f"{name}.{field}: 缺漏或格式錯誤")
        cited = refs.get(field)
        _require(isinstance(cited, list) and bool(cited) and all(c in sources for c in cited),
                 f"{name}.{field}: 缺少有效來源")

    for field in RESOURCE_LISTS[name]:
        if field == "nouns":
            continue
        ids = set()
        for i, entry in enumerate(data[field]):
            where = f"{name}.{field}[{i}]"
            _require(isinstance(entry, dict), f"{where}: 必須是物件")
            _require(entry.get("confidence") in CONFIDENCES, f"{where}: confidence 無效")
            if "id" in entry:
                _require(entry["id"] not in ids, f"{where}: id 重複")
                ids.add(entry["id"])
            if field in ("patterns", "fixed_patterns", "de_particles"):
                _regex(entry.get("regex"), where)
                for ex in entry.get("exclude_regex", []):
                    _regex(ex, where)
            required = {
                ("measure_words", "known_wrong"): ("noun", "classifier", "suggestions"),
                ("synonym_dup", "pairs"): ("a", "b", "max_gap", "suggestion"),
                ("connective_misuse", "patterns"): ("message", "examples"),
                ("reference_ambiguity", "patterns"): ("terms", "strategy", "question", "exclude_words"),
                ("common_typos", "typos"): ("wrong", "correct"),
                ("common_typos", "simplified"): ("wrong", "correct"),
                ("common_typos", "conversion_errors"): ("wrong", "correct"),
                ("common_typos", "de_particles"): ("suggestion",),
                ("synonym_dup", "fixed_patterns"): ("suggestion",),
            }[(name, field)]
            for key in required:
                _require(key in entry and entry[key] not in ("", None), f"{where}: 缺少 {key}")

    if name == "measure_words":
        for noun, entry in data["nouns"].items():
            _require(isinstance(noun, str) and bool(noun) and isinstance(entry, dict),
                     "measure_words.nouns: 名詞格式錯誤")
            cs = entry.get("classifiers")
            _require(isinstance(cs, list) and bool(cs) and
                     all(isinstance(c, str) and c for c in cs),
                     f"measure_words.{noun}: classifiers 格式錯誤")
            _require(isinstance(entry.get("category"), str), f"measure_words.{noun}: 缺少 category")
        for field in ("generic_classifiers", "modifiers"):
            _require(isinstance(data.get(field), list) and
                     all(isinstance(x, str) and x for x in data[field]),
                     f"measure_words: {field} 格式錯誤")
    elif name == "synonym_dup":
        for e in data["pairs"]:
            _require(isinstance(e["a"], str) and isinstance(e["b"], str) and
                     e["a"] != e["b"], "synonym_dup: 詞對格式錯誤")
            _require(isinstance(e["max_gap"], int) and e["max_gap"] >= 0,
                     "synonym_dup: max_gap 格式錯誤")
    elif name == "reference_ambiguity":
        allowed = {"multiple_or_missing", "paired", "group", "person", "object",
                   "multiple_events", "bare_demonstrative", "reflexive", "time"}
        for e in data["patterns"]:
            _require(e["strategy"] in allowed, f"reference_ambiguity: 未知策略 {e['strategy']}")
        lex = data.get("person_lexicon")
        _require(isinstance(lex, dict) and all(isinstance(lex.get(k), list)
                 for k in ("male", "female", "neutral")), "reference_ambiguity: 缺少人名詞庫")
        _require(isinstance(data.get("context_window_sentences"), int) and
                 data["context_window_sentences"] >= 0, "reference_ambiguity: 上下文範圍錯誤")
        _require(isinstance(data.get("plural_markers"), list), "reference_ambiguity: 缺少 plural_markers")


class Resources:
    def __init__(self, data: dict[str, dict]):
        for name in RESOURCE_LISTS:
            validate_resource(name, data.get(name))
        self.data = data
        mw = data["measure_words"]
        self.nouns = mw["nouns"]
        self.wrong_pairs = {(e["noun"], e["classifier"]): e for e in mw["known_wrong"]}
        classifiers = set(mw["generic_classifiers"]) | {"個"}
        for e in self.nouns.values():
            classifiers.update(e["classifiers"])
        for e in mw["known_wrong"]:
            classifiers.add(e["classifier"])
        self.classifiers = classifiers
        cl = self._alt(classifiers)
        nouns = self._alt(self.nouns)
        mods = self._alt(mw["modifiers"])
        # 數量詞或指示詞 + 量詞 + 可選修飾語 + 名詞。
        self.measure_re = re.compile(
            rf"(?:[0-9０-９]+|[一二兩兩三四五六七八九十百千萬幾每各半數這那哪每]+)"
            rf"(?P<cl>{cl})"
            rf"(?P<mod>{mods})?"
            rf"(?P<noun>{nouns})"
        )
        self.compiled = {
            (name, field): [(e, re.compile(e["regex"])) for e in data[name][field]]
            for name, field in (
                ("synonym_dup", "fixed_patterns"),
                ("connective_misuse", "patterns"),
                ("reference_ambiguity", "patterns"),
                ("common_typos", "de_particles"),
            )
        }
        self.literal: dict[str, dict] = {}
        typo = data["common_typos"]
        for kind in ("typos", "conversion_errors", "simplified"):
            for e in typo[kind]:
                self.literal.setdefault(e["wrong"], dict(e, kind=kind))
        self.literal_re = re.compile(self._alt(self.literal))

        dup = data["synonym_dup"]["pairs"]
        self.dup_index: dict[str, list[dict]] = {}
        for e in dup:
            for term in (e["a"], e["b"]):
                self.dup_index.setdefault(term, []).append(e)
        ref = data["reference_ambiguity"]
        self.base_people: dict[str, str] = {}
        for gender, ws in ref["person_lexicon"].items():
            for w in ws:
                self.base_people[w] = gender

    @staticmethod
    def _alt(items) -> str:
        return "|".join(re.escape(x) for x in sorted(set(items), key=lambda s: (-len(s), s)))

    def counts(self) -> dict[str, int]:
        return {
            f"{name}.{field}": len(self.data[name][field])
            for name, fields in RESOURCE_LISTS.items()
            for field in fields
        }

    def classifiers_for(self, noun: str) -> list[str]:
        return list(self.nouns.get(noun, {}).get("classifiers", []))

    def scan(
        self,
        text: str,
        *,
        strict_classifiers: bool = False,
        include_references: bool = True,
        names: dict[str, str] | None = None,
        min_confidence: str = "low",
    ) -> list[dict]:
        """傳回依原文位置排序的候選。names 格式：{"阿明": "male"}。"""
        if not isinstance(text, str):
            raise TypeError("text 必須是 str")
        if min_confidence not in LEVEL:
            raise ValueError("min_confidence 必須是 high、medium 或 low")
        names = dict(names or {})
        people = dict(self.base_people)
        people.update(names)
        sentences = split_sentences(text)
        findings: list[dict] = []

        def add(start, end, category, rule, message, confidence, suggestion=None, **extra):
            if LEVEL[confidence] < LEVEL[min_confidence]:
                return
            item = {
                "start": start, "end": end, "text": text[start:end],
                "category": category, "rule": rule, "message": message,
                "confidence": confidence, "suggestion": suggestion,
                "finding_type": "ai_context_check" if category == "reference_ambiguity" else "error_candidate",
            }
            item.update(extra)
            findings.append(item)

        for si, (offset, sentence) in enumerate(sentences):
            for m in self.literal_re.finditer(sentence):
                e = self.literal[m.group(0)]
                if _excluded_word(sentence, m.start(), m.end(), e.get("exclude_words", [])):
                    continue
                add(offset+m.start(), offset+m.end(), e["kind"], e["wrong"],
                    "疑似錯字或簡繁誤用", e["confidence"], e["correct"])

            for m in self.measure_re.finditer(sentence):
                noun, cl = m.group("noun"), m.group("cl")
                accepted = self.nouns[noun]["classifiers"]
                wrong = self.wrong_pairs.get((noun, cl))
                if wrong:
                    add(offset+m.start(), offset+m.end(), "measure_words",
                        f"{cl}+{noun}", "已知的不當量詞搭配", wrong["confidence"],
                        "、".join(f"{c}{noun}" for c in wrong["suggestions"]))
                elif strict_classifiers and cl not in accepted and cl != "個":
                    if cl not in self.data["measure_words"]["generic_classifiers"]:
                        add(offset+m.start(), offset+m.end(), "measure_words",
                            f"unlisted:{cl}+{noun}", "此量詞未列入，需確認詞義",
                            "low", "、".join(accepted[:3]))

            occurrences: dict[str, list[tuple[int, int]]] = {}
            for start in range(len(sentence)):
                for term in self._dup_terms_at(sentence, start):
                    occurrences.setdefault(term, []).append((start, start+len(term)))
            for pair in {id(p): p for term in occurrences for p in self.dup_index[term]}.values():
                best = None
                for a in occurrences.get(pair["a"], []):
                    for b in occurrences.get(pair["b"], []):
                        if a[1] <= b[0]:
                            gap = b[0]-a[1]
                        elif b[1] <= a[0]:
                            gap = a[0]-b[1]
                        else:
                            continue
                        if gap <= pair["max_gap"]:
                            left, right = min(a[0], b[0]), max(a[1], b[1])
                            between = sentence[min(a[1], b[1]):max(a[0], b[0])]
                            if re.search(r"[；;]", between):
                                continue
                            # 明確的否定、對比或先後關係，降低誤報。
                            if re.search(r"不是|而是|並非|並沒有|然後才|接著又|之後再", sentence[left:right]):
                                continue
                            if best is None or gap < best[0]:
                                best = (gap, left, right)
                if best:
                    add(offset+best[1], offset+best[2], "synonym_dup", pair["id"],
                        f"「{pair['a']}」與「{pair['b']}」可能重複",
                        pair["confidence"], pair["suggestion"])

            for name, field in (
                ("synonym_dup", "fixed_patterns"),
                ("connective_misuse", "patterns"),
                ("common_typos", "de_particles"),
            ):
                for e, pattern in self.compiled[(name, field)]:
                    if any(re.search(ex, sentence) for ex in e.get("exclude_regex", [])):
                        continue
                    for m in pattern.finditer(sentence):
                        add(offset+m.start(), offset+m.end(),
                            name if field != "de_particles" else "de_particles",
                            e["id"], e.get("message", e.get("suggestion", "")),
                            e["confidence"], e.get("suggestion"))

            if include_references:
                ref = self.data["reference_ambiguity"]
                window = ref["context_window_sentences"]
                previous = "".join(s for _, s in sentences[max(0, si-window):si])
                occupied: list[tuple[int, int]] = []
                hits = []
                for e, pattern in self.compiled[("reference_ambiguity", "patterns")]:
                    for m in pattern.finditer(sentence):
                        hits.append((m.start(), -(m.end()-m.start()), m.end(), e))
                # 同一起點只取最長指代詞。
                for start, _, end, e in sorted(hits, key=lambda h: (h[0], h[1])):
                    if any(start < b and end > a for a, b in occupied):
                        continue
                    occupied.append((start, end))
                    if _excluded_word(sentence, start, end, e["exclude_words"]):
                        continue
                    context = previous + sentence[:start]
                    reason, candidates = self._reference_reason(
                        e, sentence, start, end, context, previous, people)
                    if reason:
                        add(offset+start, offset+end, "reference_ambiguity", e["id"],
                            reason, "low", e["question"], candidates=candidates)

        findings.sort(key=lambda f: (f["start"], f["end"], f["category"], f["rule"]))
        return findings

    def _dup_terms_at(self, sentence: str, start: int):
        if not hasattr(self, "_dup_by_first"):
            self._dup_by_first = {}
            for term in self.dup_index:
                self._dup_by_first.setdefault(term[0], []).append(term)
        return [t for t in self._dup_by_first.get(sentence[start], []) if sentence.startswith(t, start)]

    def _entity_matches(self, context: str, categories: list[str] | None) -> list[str]:
        found = []
        # 從長到短取詞，避免「木桌」和「桌」重複計算。
        occupied = [False] * len(context)
        candidates = getattr(self, "_noun_index", None)
        if candidates is None:
            candidates = {}
            for n in self.nouns:
                candidates.setdefault(n[0], []).append(n)
            for nlist in candidates.values():
                nlist.sort(key=lambda s: (-len(s), s))
            self._noun_index = candidates
        for i, ch in enumerate(context):
            if occupied[i]:
                continue
            for n in candidates.get(ch, []):
                if context.startswith(n, i):
                    cat = self.nouns[n]["category"]
                    if categories is None or cat in categories:
                        if n not in found:
                            found.append(n)
                    for j in range(i, i+len(n)):
                        occupied[j] = True
                    break
        return found

    @staticmethod
    def _people(context: str, people: dict[str, str]) -> dict[str, str]:
        pattern = re.compile(Resources._alt(people))
        found = {}
        for m in pattern.finditer(context):
            w = m.group(0)
            if w == "人" and m.start() > 0 and context[m.start()-1] in "大他別個眾男女某每":
                continue
            found[w] = people[w]
        return found

    def _reference_reason(self, e, sentence, start, end, context, previous, people):
        strategy = e["strategy"]
        term = sentence[start:end]
        ref = self.data["reference_ambiguity"]

        if strategy == "person":
            persons = self._people(context, people)
            gender = e.get("gender")
            if not persons:
                return "前文缺少可辨識的人物", []
            compatible = [p for p, g in persons.items()
                          if gender is None or g in (gender, "unknown", "neutral")]
            if len(compatible) >= 2:
                return "前文有多個可能的人物", compatible
            if gender and not compatible:
                return "代名詞與前文人物的性別可能不一致", list(persons)
            return None, []

        if strategy in ("paired", "group"):
            persons = self._people(context, people)
            entities = self._entity_matches(context, None)
            candidates = list(dict.fromkeys(list(persons) + entities))
            plural = any(m in context for m in ref["plural_markers"])
            if strategy == "paired":
                if len(candidates) != 2:
                    return "前文無法確定恰好兩個對應對象", candidates
                return None, []
            if not plural and len(candidates) < 2:
                return "前文缺少可辨識的集合", candidates
            if len(candidates) >= 3:
                return "前文有多個可能的集合或成員", candidates
            return None, []

        if strategy == "reflexive":
            persons = self._people(sentence[:start], people)
            if len(persons) >= 2:
                return "同一句中有多個可能對應反身詞的人物", list(persons)
            return None, []

        if strategy == "multiple_events":
            clauses = [c for c in re.split(r"[，,。！？；;]", context) if len(c.strip()) >= 3]
            if len(clauses) == 0:
                return "前文缺少可對應的事件", []
            if len(clauses) >= 2:
                return "前文有多個分句，事件指涉需確認", clauses[-4:]
            return None, []

        if strategy == "time":
            times = re.findall(r"清晨|早晨|早上|上午|中午|下午|黃昏|傍晚|晚上|深夜|半夜|凌晨|昨天|今天|明天|三天前|三年前", context)
            unique = list(dict.fromkeys(times))
            if len(unique) >= 2:
                return "前文出現多個時間點", unique
            return None, []

        if strategy == "bare_demonstrative":
            rest = sentence[end:]
            # 「這個木箱」後面已直接指出名詞，不重複提示。
            if rest and not re.match(r"[很也是就又都還才比較不有沒在能會要可，,。！？、\s]|[」』”]", rest):
                return None, []

        categories = e.get("candidate_categories")
        if strategy == "object":
            categories = ["動物"] if term == "牠" else ["物品", "武器", "食物", "光源"]
        candidates = self._entity_matches(context, categories)
        if not candidates:
            return "前文缺少可辨識的先行對象", []
        if len(candidates) >= 2:
            return "前文有多個可能的先行對象", candidates
        return None, []


def _excluded_word(text: str, start: int, end: int, exclusions: list[str]) -> bool:
    for word in exclusions:
        pos = text.find(word)
        while pos != -1:
            if pos <= start and end <= pos + len(word):
                return True
            pos = text.find(word, pos+1)
    return False


def split_sentences(text: str) -> list[tuple[int, int] ] | list[tuple[int, str]]:
    """依句末標點及換行切句；回傳 (原文起點, 句子)。"""
    result = []
    start = 0
    for m in re.finditer(r"[。！？!?；;\n]+", text):
        end = m.end()
        if text[start:end].strip():
            result.append((start, text[start:end]))
        start = end
    if start < len(text) and text[start:].strip():
        result.append((start, text[start:]))
    return result


def load_resources(directory: str | Path | None = None) -> Resources:
    root = Path(directory) if directory is not None else Path(__file__).resolve().parent
    data = {}
    for name in RESOURCE_LISTS:
        path = root / f"{name}.json"
        try:
            with path.open("r", encoding="utf-8") as f:
                data[name] = json.load(f)
        except FileNotFoundError as exc:
            raise ResourceError(f"找不到資源檔：{path}") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ResourceError(f"無法讀取資源檔：{path}：{exc}") from exc
    return Resources(data)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="載入繁體中文文字錯誤資源，或掃描本機 UTF-8 文字檔")
    parser.add_argument("text_file", nargs="?")
    parser.add_argument("--strict-classifiers", action="store_true")
    args = parser.parse_args()
    resources = load_resources()
    if args.text_file:
        result = resources.scan(Path(args.text_file).read_text(encoding="utf-8"),
                                strict_classifiers=args.strict_classifiers)
    else:
        result = resources.counts()
    print(json.dumps(result, ensure_ascii=False, indent=2))

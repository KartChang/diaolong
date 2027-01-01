"""共用輸入檢查。行序代表稿本順序，sid 只是這一版的引用位置。"""
import json
import hashlib
from pathlib import Path


def check(ok, what):
    if not ok:
        raise ValueError(what)


def token(x):
    return isinstance(x, str) and x.strip() == x and bool(x)


def read(path):
    with Path(path).open(encoding='utf-8-sig') as f:
        rows = []
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except ValueError as e:
                raise ValueError(f'{path} 第 {n} 行無效') from e
            check(isinstance(item, dict), f'{path} 第 {n} 行需要 JSON 物件')
            rows.append(item)
        return rows


def digest(data):
    s = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(s.encode('utf-8')).hexdigest()


def prepare(rows):
    items, uids, sids, chapters = [], set(), set(), set()
    prev = None
    for record in rows:
        d = dict(record)
        sid = d.get('sid')
        check(token(sid) and sid not in sids, 'sid 不合法或重複')
        uid = d.setdefault('uid',sid)
        check(token(uid) and uid not in uids, 'uid 不合法或重複')
        ch = d.setdefault('chapter', sid.split('.S',1)[0] if '.S' in sid else 'doc')
        check(token(ch), 'chapter 必須是字串')
        if ch != prev:
            check(ch not in chapters, '同一章的位置必須連續')
            chapters.add(ch)
        check(isinstance(d.get('text'),str) and d['text'].strip(), '缺少原文')
        sids.add(sid)
        uids.add(uid)
        items.append(d)
        prev = ch
    check(items, '空稿本')
    return items

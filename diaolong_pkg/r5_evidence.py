"""雕龍第五輪 · 原文索引與證據防護。只使用標準庫，不呼叫模型、不替人發布警報。"""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def valid(s):
    return isinstance(s, str) and bool(s.strip()) and s == s.strip()


def read_jsonl(path):
    with Path(path).open(encoding='utf-8-sig') as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError as err:
                raise ValueError(f'{path} 第 {n} 行 JSON 錯誤') from err
            require(isinstance(row, dict), f'{path} 第 {n} 行需為物件')
            yield row


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(',', ':')).encode('utf-8')).hexdigest()


# 由實際的關係檢查器或人工確認提供，禁止直接由模型的 C 轉成全 True。
PROOF_KEYS=('same_referent','same_attribute','time_overlap','same_context','exclusive','constraints_active')


def confirmed(proof):
    return isinstance(proof,dict) and all(proof.get(k) is True for k in PROOF_KEYS)


class Book:
    """一個實例只放一部書的一份稿本。行序必須與原稿一致，sid 只作識別。"""
    def __init__(self, rows):
        self.rows = []
        self.pos = {}
        self.paras = []
        self.para_no = {}
        keys, closed = set(), set()
        prev_scene = prev_key = None
        self.use_offsets = None
        for idx, source in enumerate(rows):
            r = dict(source)
            for field in ('sid','scene','para'):
                require(valid(r.get(field)), f'第 {idx+1} 句缺少 {field}')
            require(isinstance(r.get('text'), str) and r['text'].strip(), '缺原句')
            sid = r['sid']
            require(sid not in self.pos, f'重複 sid {sid}')
            r.setdefault('entities', [])
            require(isinstance(r['entities'],list) and all(valid(x) for x in r['entities']), 'entities 需為字串陣列')
            has_offsets = ('start' in r or 'end' in r)
            if self.use_offsets is None:
                self.use_offsets = has_offsets
            require(self.use_offsets == has_offsets, '字元位置需要每句都有，或全都不提供')
            if has_offsets:
                require(type(r.get('start')) is int and type(r.get('end')) is int
                        and 0 <= r['start'] < r['end'], '位置須為全稿半開區間 [start,end)')
                require(not self.rows or self.rows[-1]['start'] <= r['start'], '原文位置必須遞增')
            key = (r['scene'],r['para'])
            if prev_scene != r['scene']:
                if prev_scene is not None:
                    closed.add(prev_scene)
                require(r['scene'] not in closed,'scene ID 不可跨段重用，請使用場景實例 ID')
            if key != prev_key:
                require(key not in keys,'同一場景內的段落需連續')
                keys.add(key)
                self.paras.append([])
            self.para_no[sid] = len(self.paras)-1
            self.paras[-1].append(sid)
            self.pos[sid] = idx
            self.rows.append(r)
            prev_scene,prev_key = r['scene'], key
        require(self.rows, '原稿空白')
        self.version = digest(self.rows)

    def __getitem__(self, sid):
        require(sid in self.pos, f'找不到原句 {sid}')
        return self.rows[self.pos[sid]]

    def local(self, sid, prev=2):
        """當段與同場景前幾段。刻意不含候選與後句，完稿的反查由另一條檢索提供。"""
        r = self[sid]
        p = self.para_no[sid]
        return [x for i in range(max(0,p-prev),p+1) for x in self.paras[i]
                if self[x]['scene']==r['scene'] and self.pos[x] < self.pos[sid]]

    def exclude(self, sid, x, mode):
        require(mode in ('live','final'), '模式須為 live 或 final')
        target = self[sid]
        if x not in self.pos:
            return 'unknown_id'
        if x == sid:
            return 'self'
        old = self[x]
        if self.use_offsets and old['start'] < target['end'] and target['start'] < old['end']:
            return 'overlap'
        if mode == 'live' and self.pos[x] >= self.pos[sid]:
            return 'future'
        return None

    def plan(self, sid, slot, blocks, *, mode='live', k=5, allowed_sids=None, allowed_slots=None, focus='', source='external'):
        """由候選與檢索 ID 建立輸入。不要把未檢查的區塊文字直接放回提示。"""
        require(valid(sid) and sid in self.pos,'候選 sid 無效')
        require(mode in ('live','final') and type(k) is int and k>0, '模式或 k 無效')
        require(valid(slot) and isinstance(focus,str) and valid(source), 'slot、focus 或 source 無效')
        require(isinstance(blocks,list), 'ranked 須為二維陣列')
        if allowed_sids is not None:
            require(sid in allowed_sids, '模型選擇了本次候選清單以外的 sid')
        if allowed_slots is not None:
            require(slot in allowed_slots, '模型選擇了本次關係清單以外的 slot')
        # 檢索時可含原句，所有進入提示的內容只由通過驗證的 ID 回填。
        used, ranked, removed, raw = set(), [], [], []
        for ix,block in enumerate(blocks):
            require(isinstance(block,list) and all(valid(v) for v in block),'每個區塊都要是原句 ID 清單')
            raw.append(list(block))
            clean = []
            for x in block:
                reason = self.exclude(sid,x,mode) or ('duplicate' if x in used else None)
                if reason:
                    removed.append({'rank':ix+1,'sid':x,'reason':reason})
                else:
                    used.add(x)
                    clean.append(x)
            if clean:
                ranked.append(clean)
        selected = [x for b in ranked[:k] for x in b]
        ref = {'sid':sid,'slot':slot,'focus':focus,'source':source,'mode':mode,
               'id':digest([sid,slot,focus]),'snapshot':self.version,
               'raw_ranked':raw,'ranked':ranked,'removed':removed,'selected':selected,
               'self_evidence':any(t['reason'] in ('self','overlap') for t in removed)}
        ref['payload'] = self.render(ref, selected) if selected else None
        return ref

    def render(self, plan, ids):
        """產生一包候選與原文，分包後再驗證一次。沒有足夠證據，呼叫端應跳過。"""
        require(plan['snapshot']==self.version, '原稿版本不符')
        sid,mode = plan['sid'],plan['mode']
        require(ids and len(ids)==len(set(ids)), '需非空且不重複的原句 ID')
        require(set(ids) <= set(plan['selected']), '不得加入未選入的證據')
        require(not any(self.exclude(sid,x,mode) for x in ids), '證據含自證、重疊、未來或無效句')
        return {'candidate':{'sid':sid,'text':self[sid]['text']},
                'evidence':[{'sid':x,'text':self[x]['text']} for x in ids]}

    def seal(self, plan, seen, cited, *, intact, pred, action, input_tag=None, proof=None):
        """回填分詞後實際可見的完整證據與真正被引用的 ID。可交給 r4.py trace。"""
        require(plan['snapshot']==self.version, '原稿版本不符')
        require(isinstance(seen,list) and isinstance(cited,list)
                and all(valid(x) for x in seen+cited),'seen 和 cited 需為 ID 陣列')
        require(type(intact) is bool and pred in ('C','S','U',None),'intact 或 pred 無效')
        require(action in ('alert','review','quiet','skipped'),'action 無效')
        if seen:
            self.render(plan,seen)
        require(set(cited)<=set(seen), '引用超出實際可見證據')
        if pred is not None or action in ('review','alert'):
            require(intact and seen, '候選不完整或沒有有效外部證據')
        if action in ('review','alert'):
            require(cited,'顯示前須有可回查的引用')
        if action=='alert':
            require(pred=='C' and confirmed(proof), '明確警報須附矛盾判定及已核對的互斥條件')
        res={k:v for k,v in plan.items() if k!='payload'}
        res.update(seen=list(seen),cited=list(cited),intact=intact,pred=pred,action=action)
        if proof is not None:
            res['proof']=proof
        if input_tag is not None:
            require(valid(input_tag), '無效 input_tag')
            res['input_tag']=input_tag
        return res


def fold_plans(book, proposals, mode='live', k=5, allowed_sids=None, allowed_slots=None):
    """同一候選、關係、焦點可由不同來源提出。合併來源，保留每個來源的原始排序。"""
    keyed=defaultdict(dict)
    for x in proposals:
        sid=x['sid']
        slot=x['slot']
        focus=x.get('focus','')
        source=x.get('source','external')
        require(valid(sid) and valid(slot) and valid(source) and isinstance(focus,str),'無效提名')
        key=(sid,slot,focus)
        keyed[key].setdefault(source,[]).extend(x.get('ranked',[]))
    for sid,slot,focus in sorted(keyed,key=lambda a:(book.pos.get(a[0],len(book.rows)),a)):
        by_source=keyed[sid,slot,focus]
        keys=sorted(by_source)
        # 各路輪流一個區塊，保留各路原順序。相同 sid 的原文只傳一次。
        blocks=[by_source[s][i] for i in range(max(map(len,by_source.values())))
                for s in keys if i<len(by_source[s])]
        merged=book.plan(sid,slot,blocks,mode=mode,k=k,allowed_sids=allowed_sids,allowed_slots=allowed_slots,focus=focus,source='merged')
        merged['by_source']=by_source
        yield merged

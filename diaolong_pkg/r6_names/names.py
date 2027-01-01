"""人名寫法複查原型。字形相近不證明是同一人物。索引只提出問題。"""
from collections import defaultdict
from dataclasses import dataclass
import argparse
import json
import re
import sys
from .records import check, token, read, prepare, digest

# 只處理有明顯語境的人名。已有人物抽取器時，建議直接傳入 names 欄位。
SURNAMES = set('苟趙钱錢孙孫李周吳吴鄭郑王馮冯陳陈褚衛卫蔣蒋沈韓韩楊杨朱秦尤許许何呂吕施張张孔曹嚴严華华金魏陶姜戚謝谢鄒邹喻柏水竇窦章雲云蘇苏潘葛奚范彭郎魯鲁韋韦昌馬马苗鳳凤花方俞任袁柳酆鮑鲍史唐費费廉岑薛雷賀贺倪湯汤滕殷羅罗畢毕郝鄔邬安常樂乐于時时傅皮卞齊齐康伍余元顧顾孟平黃黄和穆蕭萧尹姚邵汪祁毛禹狄米貝贝明臧計计伏成戴談谈宋茅龐庞熊紀纪舒屈項项祝董梁杜阮藍蓝閔闵席季麻強强賈贾路江童顏颜郭梅盛林刁鍾钟鐘徐邱駱骆高夏蔡田樊胡凌霍虞萬万柯盧卢莫房裘繆缪丁鄧邓洪石崔龔龚程邢裴陸陆榮荣翁荀羊封芮儲储靳段富巫烏乌焦巴牧谷車车侯寧宁白向古劉刘蘭兰武楚葉叶司郁卓風风喬乔席池溫温景宮宫易龍龙連连許曲南歐欧嚴延簡简言時墨申聞闻')
COMPOUNDS = ('歐陽','欧阳','司馬','司马','諸葛','诸葛','上官','夏侯','慕容','公孫','公孙','司徒','令狐','皇甫','南宮','南宫','東方','东方')
HAN = re.compile(r'[\u3400-\u9fff]{2,4}')
# 只使用短名稱的左右語境。自動路徑沒有姓名以外的身分資訊。
SPEAKER = re.compile(r'(?:^|[，。！？；、\s「」『』：]|只見|且說|却說|卻說|名喚|名叫|喚作|名為|名为|司徒|尚書|太守|將軍|将军|丞相|校尉)([\u3400-\u9fff]{2,4}?)(?=諫曰|對曰|对曰|問曰|问曰|歎曰|叹曰|低聲道|低声道|說道|说道|笑道|答道|問道|问道|喝道|喊道|回道|叫道|點頭|点头|搖頭|摇头|作揖|起身|轉身|转身|拱手|(?:曰|道|說|说|問|问)[：:，「『“])')
ALIAS = re.compile(r'(?:又名|又叫|化名|別名|别名|字曰|改名為|改名为|乳名|小名|別號|别号)[「『“]?([\u3400-\u9fff]{2,4})(?=$|[」』”。、，；\s])')


def surname(name):
    return next((x for x in COMPOUNDS if name.startswith(x) and len(name)>len(x)),name[0])


@dataclass(frozen=True)
class Mention:
    uid: str
    name: str
    person: str = ''
    kind: str = 'mention'


def extract(row):
    uid, text = row['uid'], row['text']
    seen=set()
    if 'names' in row:
        check(isinstance(row['names'], list),'names 請提供陣列或省略')
        for x in row['names']:
            check(isinstance(x,dict),'人名需要 name、可選的 person 與 kind')
            nm, pid, kind=x.get('name'),x.get('person',''),x.get('kind','mention')
            check(token(nm) and HAN.fullmatch(nm) and nm in text,'name 須為原句中的 2 至 4 個漢字')
            check(pid=='' or token(pid),'person 無效')
            check(kind in ('primary','mention','alias'),'kind 無效')
            check(nm not in seen,'同一句相同寫法請只給一次')
            seen.add(nm)
            yield Mention(uid,nm,pid,kind)
        return
    for pattern,kind in [(ALIAS,'alias'),(SPEAKER,'mention')]:
        for m in pattern.finditer(text):
            nm=m.group(1)
            for title in ('司徒', '尚書', '太守', '將軍', '将军', '丞相', '校尉'):
                if nm.startswith(title) and len(nm) - len(title) >= 2:
                    nm = nm[len(title):]
                    break
            if nm in seen or (nm[0] not in SURNAMES and surname(nm)==nm[0]):
                continue
            if len(nm)-len(surname(nm)) not in (1,2):
                continue
            seen.add(nm)
            yield Mention(uid,nm,'',kind)


def bucket(name):
    return surname(name),len(name)


def keys(name):
    for j in range(len(surname(name)),len(name)):
        yield name[:j]+'?'+name[j+1:]


class Support:
    """只保存判定所需的計數、最早兩筆標準名及最近三個不同原句。"""
    def __init__(self):
        self.count=0
        self.primary=[]
        self.last=[]

    def add(self,m):
        self.count+=1
        self.last=(self.last+[m.uid])[-3:]
        if m.kind=='primary' and len(self.primary)<2:
            self.primary.append(m.uid)

    def refs(self,uid,own_count):
        anchors=[v for v in self.primary if v!=uid]
        if anchors:
            return anchors[:1]
        refs=[v for v in self.last if v!=uid]
        if len(refs)>=2 and self.count-int(uid in self.last)>own_count:
            return refs[-2:]
        return []


def resolve(mentions,mode):
    """同姓、同長度才比較。已知兩人、別名及多個候選都不合併。"""
    by_name=defaultdict(Support)
    by_person=defaultdict(Support)
    people=defaultdict(set)
    kinds=defaultdict(set)
    masks=defaultdict(set)
    flags=set()
    answer=[]
    def add(m):
        if m.name not in by_name:
            for key in keys(m.name):
                masks[key].add(m.name)
        by_name[m.name].add(m)
        kinds[m.name].add(m.kind)
        if m.person:
            people[m.name].add(m.person)
            by_person[m.name,m.person].add(m)
    def consider(m):
        if m.kind!='mention' or kinds.get(m.name,set())-{'mention'}:
            return
        own=by_name[m.name].count if m.name in by_name else 0
        own+=int(mode=='live')
        if own>1 and not m.person:
            return
        if len(people.get(m.name,set()) | ({m.person} if m.person else set()))>1:
            return
        nearby=set()
        for k in keys(m.name):
            nearby.update(masks.get(k,()))
        candidates=[]
        for name in sorted(nearby-{m.name}):
            if 'alias' in kinds[name]:
                continue
            ids=people.get(name,())
            if len(ids)>1 or (ids and m.person and m.person not in ids):
                continue
            linked=bool(m.person and m.person in ids)
            if len(m.name)-len(surname(m.name))<2 and not linked:
                continue
            hist=by_person[name,m.person] if linked else by_name[name]
            refs=hist.refs(m.uid,own)
            if refs:
                candidates.append((linked,name,refs))
        certain=[v for v in candidates if v[0]]
        pool=certain or candidates
        if len(pool)!=1:
            return
        linked,name,refs=pool[0]
        fingerprint=(m.name,name,m.person,linked)
        if fingerprint in flags:
            return
        flags.add(fingerprint)
        answer.append((m.uid,m.name,name,tuple(refs),linked))
    if mode=='final':
        for m in mentions:
            add(m)
        for m in mentions:
            consider(m)
    else:
        # 同一句所有名字都只能看前句。
        from itertools import groupby
        for _,group in groupby(mentions,key=lambda z:z.uid):
            batch=list(group)
            for m in batch:
                consider(m)
            for m in batch:
                add(m)
    return answer


class NameIndex:
    """單一作品的記憶體索引。更新時接受完整稿本，變動章重新抽取，受影響的姓名群重判。"""
    def __init__(self):
        self.parts={}
        self.cache={}

    def update(self,rows,mode='final',weak_review=False):
        check(mode in ('live','final'),'mode 只能是 live 或 final')
        rows=prepare(rows)
        chunks=defaultdict(list)
        sid_map={}
        order={}
        for i,row in enumerate(rows):
            chunks[row['chapter']].append(row)
            sid_map[row['uid']]=row['sid']
            order[row['uid']]=i
        parts={}
        recomputed=[]
        groups=defaultdict(list)
        for ch,chunk in chunks.items():
            sig=digest([(s['uid'],s['text'],'names' in s,s.get('names')) for s in chunk])
            if ch in self.parts and self.parts[ch][0]==sig:
                parts[ch]=self.parts[ch]
            else:
                vals=tuple(m for r in chunk for m in extract(r))
                parts[ch]=(sig,vals)
                recomputed.append(ch)
            for m in parts[ch][1]:
                groups[bucket(m.name)].append(m)
        cache={}
        touched=0
        out=[]
        for key,values in groups.items():
            signature=(mode,tuple(values))
            if key in self.cache and self.cache[key][0]==signature:
                cache[key]=self.cache[key]
            else:
                cache[key]=(signature,resolve(values,mode))
                touched+=1
            for uid,name,reference,refs,linked in cache[key][1]:
                ids=[sid_map[t] for t in refs]
                check(uid not in refs and (mode!='live' or all(order[x]<order[uid] for x in refs)),
                      '自證或邊寫越界')
                # 統一保留 U。相似姓名不能直接判定為筆誤。
                out.append(dict(sid=sid_map[uid],uid=uid,slot='person_name',focus=name,
                    compared_with=reference,linked=linked,pred='U',
                    action='review' if linked or weak_review else 'quiet',
                    selected=ids,seen=ids,cited=ids,intact=True,
                    source='name_index',ranked=[[x] for x in ids]))
        out.sort(key=lambda r:(order[r['uid']],r['focus'],r['compared_with']))
        stats=dict(chapters=len(chunks),extracted=recomputed,deleted=sorted(self.parts.keys()-parts.keys()),
                   groups=len(groups),recomputed_groups=touched,
                   retired_groups=len(self.cache.keys()-cache.keys()),proposed=len(out),
                   reviews=sum(x['action']=='review' for x in out))
        self.parts,self.cache=parts,cache
        return out,stats


def find(rows,mode='final',weak_review=False):
    return NameIndex().update(rows,mode,weak_review)[0]


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('inputs',nargs='+',help='同一本書各次稿本，依修改順序排列')
    ap.add_argument('--mode',choices=['live','final'],default='final')
    ap.add_argument('--weak-review',action='store_true',help='僅作對照，顯示身分未確認的近似姓名')
    ap.add_argument('--verify',action='store_true',help='每次更新與完整重建逐筆比對')
    ap.add_argument('--proposals',action='store_true',help='只回傳最後稿本的第五輪提名 JSONL')
    args=ap.parse_args()
    idx=NameIndex()
    results=[]
    for path in args.inputs:
        rows=read(path)
        findings,stats=idx.update(rows,args.mode,args.weak_review)
        if args.verify:
            check(findings==find(rows,args.mode,args.weak_review),'增量結果與重建不一致')
        results.append(dict(file=path,mode=args.mode,verified=args.verify,stats=stats,findings=findings))
    if args.proposals:
        for row in findings:
            if row['action']!='review':
                continue
            print(json.dumps({v:row[v] for v in ('sid','slot','source','focus','ranked')},ensure_ascii=False))
    else:
        print(json.dumps(results,ensure_ascii=False,indent=2))


if __name__=='__main__':
    try:
        main()
    except (ValueError,TypeError,KeyError,OSError) as err:
        sys.exit('人名檢查失敗 — '+str(err))

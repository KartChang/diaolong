"""中文事件關係提名的起步實作。只提供可檢查候選，尚未判定矛盾或複查。"""
from collections import defaultdict, deque
from pathlib import Path
import argparse
import json
import re
import sys
from .r5_evidence import Book, fold_plans, read_jsonl, require


# 這些詞只表示可能有關。允許、禁止、能力與違反條件的判定留給後續。
SIGNALS={
    'secret': r'保密|守[口密]|不敢.{0,9}(?:知道|透露)|不可.{0,9}(?:知道|告訴|泄露|洩露)|不能.{0,8}(?:知道|提起)|不得.{0,8}(?:提起|外傳|說出)|切勿|瞞著|隱瞞|秘密',
    'access': r'心聲|心声|讀心|读心|心中暗想|心底想|暗自想|心裡的話|聽見.{0,8}念頭|偷聽|竊聽|密信|私語|口令|暗號',
    'speech': r'告訴|告诉|轉述|转述|透露|說給|說出|回道|說道|答道|解釋道|脫口|开口|開口|低聲說|道[，：]|說[，：]|说[，：]',
    'dark': r'微光|影影綽綽|昏暗|黯淡|微弱|星光|漆黑|黑暗|夜色|夜裡|夜里|夜間|無光|熄燈|逆光|背光|燈滅|無月|朦朧',
    'barrier': r'縫隙|缝隙|門縫|门缝|窗縫|板縫|狹縫|縫裡|縫中|孔洞|隔著|遮住|擋住|阻隔|背對|蒙.{0,3}眼',
    'visual': r'看清|看出|看見|看见|看得|瞧見|瞧清|見到|望見|辨清|辨出|認出|認清|映入眼|盯著|目光.{0,4}落|窺見|望去|凝視',
    'cover': r'裹(?:進|入|在|著|住|好|緊|得)|藏在|包住|包覆|塞(?:進|入|在|回)|藏(?:進|入)|掖(?:進|入|在)|納入|揣(?:進|入|在)|罩住|收進|攏進|護在|折入',
    'anatomy': r'腿|腳|肢|爪|尾|掌|耳|翼|手指|手背|手臂|皮毛|毛髮|羽毛|一撮毛',
    'contact': r'勾|鉤|钩|刮|擦傷|劃|划破|扯|牽住|纏住|割|刺[入中穿到]|咬住|蹭|掛住|夾住|絆住|卡住|剮|撕',
    'size': r'(?:[一二兩三四五六七八九十百半幾零〇0-9.]+(?:公分|厘米|米|寸|尺|丈)|[尺寸丈]許|尺把|及膝|沒膝|齊腰|齊胸|及腰|腳踝|膝蓋|小腿高)',
    'medium': r'霧|雾|煙|烟|蘆葦|草叢|灌木|草木|樹叢|矮牆|土牆|積雪|雪堆|水面|石牆|草海',
    'hide': r'遮蔽|遮掩|掩映|看不見|看不清|隱身|隱去|看不到|藏身|隱沒|藏住|躲進|藏進|掩住|遮住|擋住|隱匿|隱藏|消失在|掩去|沒入|掩藏',
}
RX={k:re.compile(v) for k,v in SIGNALS.items()}
NAME=re.compile(r'(?:取名|起名|定名|命名|稱作|叫作|名為|喚作|就叫)(?:為|叫|作|它|牠|做|是|了|吧|名)?[ ：，、]*[「『“《"]([^」』”》"\n]{2,14})[」』”》"]')
DESCR=re.compile(r'痕|斑|紋|線|痣|標記|符號|形狀|圖案|字樣|暗號|稱呼|叫作|稱為|代號|印記|記號|小名|稱作')

def features(text):
    tags={f for f,rx in RX.items() if rx.search(text)}
    if {'size','medium'}<=tags:
        tags.add('height')
    if {'hide','medium'}<=tags:
        tags.add('conceal')
    return tags


def scout(book, mode='live'):
    """傳回可見原文中的線索。跨場景需共用實體 ID，首次命名反查採字面索引。"""
    require(mode in ('live','final'),'mode 只接受 live、final')
    tagged={}
    # 只記錄已掃過的資料。完稿模式另外對明示命名與高度說明做反查。
    by_entity=defaultdict(lambda:deque(maxlen=4))
    recent=defaultdict(lambda:deque(maxlen=4))
    defs=defaultdict(list)
    later_heights=defaultdict(list)
    if mode=='final':
        for row in book.rows:
            for name in NAME.findall(row['text']):
                defs[name[:2]].append((name,row['sid']))
            if 'height' in features(row['text']):
                for ent in set(row['entities']):
                    later_heights[ent].append(row['sid'])
    last_scene=None
    for r in book.rows:
        if r['scene']!=last_scene:
            last_scene=r['scene']
            recent.clear()
        sid,txt=r['sid'],r['text']
        ents=sorted(set(r['entities']))
        tags=features(txt)
        tagged[sid]=tags
        local=book.local(sid,2)
        def anchor(tag, long=False):
            # 優先使用有共同實體的相關事件。缺少實體時，只在局部查詢。
            ids=set(x for e in ents for x in by_entity[e,tag])
            ids.update(x for x in local if tag in tagged[x])
            if long:
                ids.update(x for x in recent[tag] if book.para_no[sid]-book.para_no[x]<=6)
            return sorted(ids,key=lambda x:(not bool(set(ents)&set(book[x]['entities'])),-book.pos[x]))[:3]
        def emit(slot,ids,focus=''):
            blocks=[[i] for i in dict.fromkeys(ids+list(reversed(local))) if i!=sid]
            return {'sid':sid,'source':'event_index','slot':slot,'focus':focus,'ranked':blocks}
        if 'speech' in tags:
            access=anchor('access',True)
            secret=anchor('secret',True)
            if access or ('access' in tags and secret):
                yield emit('information_source',access[:1]+secret[:1]+access[1:]+secret[1:])
        if 'visual' in tags:
            dark=anchor('dark')
            barrier=anchor('barrier')
            if (dark or barrier) and (dark or 'dark' in tags) and (barrier or 'barrier' in tags):
                yield emit('visual_access',barrier[:1]+dark[:1]+barrier[1:]+dark[1:])
        if {'anatomy','contact'}<=tags:
            cover=anchor('cover',True)
            if cover:
                yield emit('coverage_contact',cover)
        if 'conceal' in tags or ('hide' in tags and (anchor('medium') or 'medium' in tags)):
            height=anchor('height',True)
            if mode=='final' and ents:
                # 依原文順序找一筆後來補述的尺度。能否溯及先前，留給時間判定。
                from bisect import bisect_right
                for ent in ents:
                    arr=later_heights[ent]
                    j=bisect_right(arr,book.pos[sid],key=book.pos.__getitem__)
                    if j<len(arr):
                        height.append(arr[j])
            if height:
                yield emit('concealment_scale',height)
        if mode=='final' and defs:
            prefixes=dict.fromkeys(txt[j:j+2] for j in range(len(txt)-1))
            named=defaultdict(list)
            for prefix in prefixes:
                for name,origin in defs.get(prefix,()):
                    if name in txt and book.pos[origin]>book.pos[sid]:
                        named[name].append(origin)
            for name,origins in named.items():
                prior=anchor('description',True)
                yield emit('naming_order',origins[:1]+prior,focus=name)
        if DESCR.search(txt):
            tags.add('description')
        for tag in tags:
            recent[tag].append(sid)
            for ent in ents:
                by_entity[ent,tag].append(sid)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('sentences')
    ap.add_argument('--mode',choices=['live','final'],default='live')
    ap.add_argument('--extra',help='其他提名，UTF-8 JSONL。只接收 ID，不採用生成引文。')
    ap.add_argument('--only-extra',action='store_true')
    ap.add_argument('-k',type=int,default=5)
    ap.add_argument('--include-text',action='store_true',help='本機調試才輸出原文。預設只寫 ID 與診斷資料。')
    args=ap.parse_args()
    book=Book(read_jsonl(args.sentences))
    require(args.extra or not args.only_extra,'--only-extra 需指定 --extra')
    require(args.k>0,'k 必須大於 0')
    rows=[] if args.only_extra else list(scout(book,args.mode))
    if args.extra:
        rows.extend(read_jsonl(args.extra))
    for plan in fold_plans(book,rows,args.mode,args.k):
        if not args.include_text:
            plan.pop('payload')
            plan.pop('focus',None)
        print(json.dumps(plan,ensure_ascii=False))


if __name__=='__main__':
    try:
        main()
    except (ValueError,KeyError,TypeError,OSError) as e:
        sys.exit('輸入錯誤 — '+str(e))

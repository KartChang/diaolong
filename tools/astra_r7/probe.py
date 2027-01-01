"""在雕龍專案根目錄執行。以同一批合成句子比較安裝中的原版或修補版。"""
from pathlib import Path
import json
import sys
sys.path.insert(0,str(Path.cwd()))
from diaolong_pkg.fact_retrieval import retrieve
from diaolong_pkg.fact_sheet import build_fact_sheet


def row(ch,n,text):
    return {'chapter':ch,'sid':f'C{ch:02d}.S{n:02d}','text':text}


def story(*texts):
    return [row(c,1,text) for c,text in enumerate(texts,1)]


def show(prefix):
    return [x['sid'] for x in prefix['entries']]


def compare():
    rows={}
    for label,first,left,right in [
            ('quantity','交給碼頭的同一只木盒內，一共存放了12枚銅錢。','12','21'),
            ('side','值班員在門口親自確認靠牆的那只木盒仍然放在左側抽屜裡。','左','右'),
            ('negation','他當晚親口向守門人保證自己已經把那只木盒轉交給掌櫃保管。','已經','沒有')]:
        s=story(first,first.replace(left,right),'木盒。')
        sheet=retrieve(s,3)
        rows[label]=dict(selected=show(sheet),chars=sheet['stats']['chars'])
    s=story('石墨原本不打算離開。','那張紙上只寫著石墨。','石墨把筆放下。','石墨從門邊走了過去。')
    rows['v3_prefix_same']=retrieve(s,2)==retrieve(s[:2],2)
    s=story('石墨說：「不能出門。」','今日的事與石墨有關。','石墨把筆放下。','石墨從門邊走了過去。')
    rows['v2_prefix_same']=build_fact_sheet(s,2)==build_fact_sheet(s[:2],2)
    rows['order']=show(retrieve([row(1,99,'掌櫃打開木盒。'),row(1,100,'她把木盒交給門房。'),row(2,1,'木盒。')],2))
    s=[row(1,1,'小周說：「別問。'),row(1,2,'鎖匙和木盒都在西邊。」'),row(2,1,'他打開木盒。')]
    rows['speech']=show(retrieve(s,2))
    rows['speech_40_chars']=show(retrieve(s,2,global_cap=40))
    # 穿插狀態變動。每實體 2 句仍有可能錯過中間的狀態變化。
    s=story('木盒已封。','木盒開封受檢。','木盒已封。','木盒。')
    rows['repeat_uncapped']=show(retrieve(s,4))
    rows['repeat_per_entity_2']=show(retrieve(s,4,per_entity=2))
    return rows


if __name__=='__main__':
    print(json.dumps(compare(),ensure_ascii=False,indent=2))

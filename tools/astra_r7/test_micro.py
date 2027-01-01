"""離線測試。答案為模擬資料，不作判讀能力評估。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from micro import read, audit, build, summarize, covered

D=Path(__file__).parent/'demo'


def samples():
    return read(D/'cases.jsonl')


def mock(key):
    out={}
    for k in key:
        ok = k['expected']!='quiet' and covered(k['sufficient'],k['visible'])
        out[k['id']]=dict(id=k['id'],label=k['expected'] if ok else 'quiet',
                          refs=k['sufficient'][0] if ok else [],why='測試佔位，不是模型結果')
    return list(out.values())


class Tests(unittest.TestCase):
    def test_no_leaks(self):
        jobs,key=build(samples(),D,'both')
        self.assertEqual(len(jobs),10)
        self.assertEqual(len(key),16)
        for r in jobs:
            self.assertEqual(set(r),{'id','prompt'})
            self.assertTrue(all(x not in r['prompt'] for x in ['ledger_', 'wrist_', 'expected', 'sufficient', 'oracle_ids']))
        self.assertEqual(sum(k['indistinguishable'] for k in key),4)

    def test_audit_missing_receipt_is_unknown(self):
        rows=samples()[::2]
        for r in rows:
            r.pop('pair')
            r.pop('oracle_ids')
            r.pop('actual_ids')
        result=audit(rows,D)
        self.assertEqual(result['by_group']['hard']['actual_complete']['unknown'],1)
        self.assertEqual(result['by_group']['hard']['sheet_complete']['no'],1)
        self.assertEqual(result['by_group']['review']['sheet_complete']['yes'],1)

    def test_receipt_does_not_assume_candidate_or_other_lines(self):
        rows=samples()
        for receipt in (['C01.S03','C02.S04'],['C01.S03','C02.S03']):
            rows[2]['actual_ids']=receipt
            self.assertFalse(audit(rows,D)['cases'][2]['actual_complete'])

    def test_alternative_paths(self):
        self.assertTrue(covered([['x','y'],['a']],['a']))
        self.assertFalse(covered([['x','y'],['a']],['x']))

    def test_same_requests_reusable_across_stages(self):
        d=samples()
        jobs,_=build(d,D,'both')
        j1,_=build(d,D,'reader')
        j2,_=build(d,D,'short')
        self.assertEqual({r['id'] for r in jobs},{r['id'] for r in j1+j2})

    def test_paired_and_controls(self):
        _,key=build(samples(),D,'both')
        r=summarize(key,mock(key))
        self.assertEqual(r['by_arm']['E0']['pairs_both_aligned'],2)
        self.assertEqual(r['by_arm']['S1']['pairs_both_aligned'],1)
        self.assertEqual(r['by_arm']['S0']['indistinguishable'],2)

    def test_quiet_only_does_not_pass_pairs(self):
        _,key=build(samples(),D)
        out=summarize(key,[dict(r,label='quiet',refs=[]) for r in mock(key)])
        self.assertTrue(all(v['pairs_both_aligned']==0 for v in out['by_arm'].values()))

    def test_unseen_citation(self):
        _,key=build(samples(),D)
        answers=mock(key)
        answers[0]['refs']=['x']
        self.assertRaises(ValueError,summarize,key,answers)

    def test_reject_incomplete_responses(self):
        _,key=build(samples(),D)
        self.assertRaises(ValueError,summarize,key,mock(key)[:-1])

    def test_unmatched_negative(self):
        self.assertRaises(ValueError,build,samples()[:-1],D)

    def test_cannot_call_same_text_two_answers_in_oracle(self):
        d=samples()
        d[1]['rows']=d[0]['rows']
        self.assertRaises(ValueError,build,d,D)

    def test_missing_gold(self):
        d=samples()
        d[0]['oracle_ids']=['C01.S08']
        self.assertRaises(ValueError,build,d,D)

    def test_live_future(self):
        d=samples()
        for r in d:
            r['mode']='live'
            r['rows'].append(dict(chapter=9,sid='C09.S01',text='隱藏以後的情節'))
            chapter=r['rows'][-2]['chapter']
            r['rows'].insert(-1,dict(chapter=chapter,sid='late',text='隱藏同章後句'))
        jobs,_=build(d,D,'both')
        self.assertFalse(any('隱藏' in j['prompt'] for j in jobs))
        d[0]['sheet_ids'].append('C09.S01')
        self.assertRaises(ValueError,build,d,D)

    def test_pinned_sheet_quotes(self):
        d=samples()
        with TemporaryDirectory() as root:
            base=Path(root)
            entry=dict(target_chapter=3,entries=[dict(sid='C01.S08',quote=d[0]['rows'][0]['text'])])
            d[0].pop('sheet_ids')
            d[0]['sheet']='v3.json'
            p=base/d[0]['sheet']
            p.write_text(json.dumps(entry),encoding='utf-8')
            build(d,base)
            entry['entries'][0]['quote']='不相同'
            p.write_text(json.dumps(entry),encoding='utf-8')
            self.assertRaises(ValueError,build,d,base)

    def test_short_not_in_sheet(self):
        d=samples()
        d[0]['short_ids']=['C02.S91']
        self.assertRaises(ValueError,build,d,D,'short')

    def test_not_visible_is_not_a_hit(self):
        _,key=build(samples(),D)
        report=summarize(key,[dict(a,refs=[]) for a in mock(key)])
        self.assertEqual(report['by_arm']['E0']['aligned_hard'],0)


if __name__=='__main__':
    unittest.main()

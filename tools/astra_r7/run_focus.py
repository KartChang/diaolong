"""只執行指定的三個測試檔中不帶參數的普通 test 函式。於雕龍專案根目錄執行。"""
from pathlib import Path
import sys
import runpy
import traceback
root = Path.cwd()
sys.path.insert(0,str(root))
passed=failed=0
for f in ('test_fact_retrieval.py','test_fact_sheet.py','test_r7_fact_integrity.py'):
    tests=runpy.run_path(str(root/'tests'/f))
    for k,fn in tests.items():
        if k.startswith('test_') and callable(fn):
            try:
                fn()
                print('PASS',f,k)
                passed+=1
            except Exception:
                print('FAIL',f,k)
                failed+=1
                traceback.print_exc()
print('passed',passed,'failed',failed)
if failed or not passed:
    sys.exit(1)

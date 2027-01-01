"""Run a C/S/U probe file on an encoder NLI checkpoint (e.g. Erlangshen).

Usage: run_nli_probe.py MODEL_DIR OUT.jsonl [CASES.jsonl]
Premise = evidence paragraphs joined in list order; hypothesis = candidate.
Labels come from the checkpoint id2label (contradiction->C, entailment->S, neutral->U).
Ids are written to the output only and never enter the model input.
"""
import json, sys, time
from pathlib import Path
import torch
from transformers import BertTokenizerFast, AutoModelForSequenceClassification

model_dir, out = sys.argv[1], Path(sys.argv[2])
CASES = Path(sys.argv[3]) if len(sys.argv) > 3 else Path('cases.jsonl')
tok = BertTokenizerFast.from_pretrained(model_dir)
mdl = AutoModelForSequenceClassification.from_pretrained(model_dir).eval()
id2label = {int(k): v for k, v in mdl.config.id2label.items()}
MAP = {'CONTRADICTION': 'C', 'ENTAILMENT': 'S', 'NEUTRAL': 'U'}
print('id2label', id2label, file=sys.stderr)
with out.open('x', encoding='utf-8') as f:
    for line in CASES.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        c = json.loads(line)
        premise = ' '.join(c['evidence'])
        t0 = time.perf_counter()
        inp = tok(premise, c['candidate'], truncation=True, max_length=256, return_tensors='pt')
        with torch.no_grad():
            logits = mdl(**inp).logits[0]
        probs = torch.softmax(logits, -1).tolist()
        idx = int(torch.argmax(logits).item())
        pred = MAP[id2label[idx].upper()]
        scores = {MAP[id2label[i].upper()]: round(probs[i], 4) for i in range(len(probs))}
        f.write(json.dumps({'id': c['id'], 'pred': pred, 'seconds': round(time.perf_counter()-t0, 4), 'scores': scores}, ensure_ascii=False) + '\n')

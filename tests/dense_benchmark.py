"""Real-model before/after measurement with fictional dense text only.

Run with temporary HOME/CODEX_HOME. The approved model is opened read-only.
A fresh process is used per policy so native allocator peaks are comparable.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import random
import resource
import subprocess
import sys
import time
import statistics

parser=argparse.ArgumentParser();parser.add_argument('--model-dir',required=True)
parser.add_argument('--policy',choices=('before','after'));parser.add_argument('--output',default='.validation/dense-results.json')
parser.add_argument('--threads',type=int)
parser.add_argument('--repeat',type=int,default=3)
args=parser.parse_args()
if not args.policy:
    records=[]
    import numpy as np
    for run in range(args.repeat):
        for policy in ('before','after'):
            result=subprocess.run([sys.executable,__file__,'--model-dir',args.model_dir,'--policy',policy],
                                  env=os.environ.copy(),capture_output=True,text=True,timeout=300)
            assert result.returncode==0,result.stderr
            record=json.loads(result.stdout);record['run']=run+1
            records.append(record);print(json.dumps(record),flush=True)
        before,after=[np.load(Path('.validation')/('dense-'+policy+'.npz')) for policy in ('before','after')]
        for key in ('query_vectors','vectors'):
            np.testing.assert_allclose(before[key],after[key],atol=2e-6,rtol=2e-6)
        assert np.array_equal(before['ranking'],after['ranking']),'Search order changed'
        before.close();after.close()
    seconds={policy:statistics.median(x['seconds'] for x in records if x['policy']==policy) for policy in ('before','after')}
    stats={'measurements':records,'same_order':True,'same_vectors':True,
           'median_seconds':seconds,'slowdown':seconds['after']/seconds['before']-1,
           'under_memory_target':max(x['peak_rss_bytes'] for x in records if x['policy']=='after')<1_200_000_000}
    Path(args.output).write_text(json.dumps(stats,indent=2));print(json.dumps(stats),flush=True)
    assert stats['under_memory_target'] and stats['slowdown']<=.10,stats
    raise SystemExit(0)

from find_that_chat.core import Encoder
import numpy as np
class FixedEight(Encoder):
    """Frozen reference policy from the preceding implementation, for this test only."""
    def iter_encode(self,texts,kind='passage',checkpoint=None):
        self.load()
        for start in range(0,len(texts),8):
            if checkpoint:checkpoint()
            enc=[self.truncated.encode(kind+': '+t) for t in texts[start:start+8]]
            n=max(len(e.ids) for e in enc)
            ids=np.array([e.ids+[0]*(n-len(e.ids)) for e in enc],dtype=np.int64)
            mask=np.array([[1]*len(e.ids)+[0]*(n-len(e.ids)) for e in enc],dtype=np.int64)
            out=self.model.run(['embedding'],{'input_ids':ids,'attention_mask':mask})[0]
            yield start,np.asarray(out/np.maximum(np.linalg.norm(out,axis=1,keepdims=True),1e-12),dtype=np.float32)

encoder=(FixedEight if args.policy=='before' else Encoder)(args.model_dir)
if args.threads or args.policy=='before':
    import onnxruntime as ort
    ort.disable_telemetry_events();options=ort.SessionOptions()
    options.intra_op_num_threads=args.threads or min(4,os.cpu_count() or 2);options.inter_op_num_threads=1
    encoder.model=ort.InferenceSession(str(Path(args.model_dir)/encoder.model_file),options,providers=['CPUExecutionProvider'])
rng=random.Random(42)
# All passages reach the 512-token truncation boundary. The snippets are made up.
texts=[f'Fictional case {i}. '+ ' '.join(f'{rng.getrandbits(40):010x}' for _ in range(1000)) for i in range(64)]
queries=['browser session expires','repair the purple sprocket','search previous decision','database connection fails']
encoder.load()
start=time.perf_counter();vectors=encoder.encode(texts);seconds=time.perf_counter()-start
q=encoder.encode(queries,'query');ranking=np.argsort(-(q@vectors.T),axis=1,kind='stable')
np.savez(Path('.validation')/('dense-'+args.policy+'.npz'),vectors=vectors,query_vectors=q,ranking=ranking)
peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
if sys.platform!='darwin':peak*=1024
print(json.dumps(dict(policy=args.policy,texts=len(texts),seconds=seconds,ms_per_text=seconds/len(texts)*1000,
                     peak_rss_bytes=peak,token_lengths=[len(encoder.truncated.encode('passage: '+t).ids) for t in texts[:2]])))

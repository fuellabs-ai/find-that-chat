"""Auto coverage/hysteresis and token-budget regressions; invented chats only."""
import contextlib
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from find_that_chat import api,core
from find_that_chat import main
from find_that_chat import _readiness
from find_that_chat._search import KeywordChunks
from test_v020 import invented


class FakeEncoder(KeywordChunks):
    def encode(self,texts,kind='passage'):
        import numpy as np
        return np.tile(np.eye(1,512,dtype=np.float32),(len(texts),1))
    def iter_encode(self,texts,kind='passage',checkpoint=None):
        for offset in range(0,len(texts),8):
            if checkpoint:checkpoint()
            yield offset,self.encode(texts[offset:offset+8],kind)


class Auto(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.home=Path(self.temp.name).resolve();self.root=self.home/'.find-that-chat'
        self.stack=contextlib.ExitStack()
        self.stack.enter_context(patch.dict(os.environ,HOME=str(self.home),CODEX_HOME=str(self.home/'.codex')))
        self.stack.enter_context(patch.object(api,'ROOT',self.root))
        self.stack.enter_context(patch.object(api,'cached_model',return_value=True))
        self.encoder=FakeEncoder();self.stack.enter_context(patch.object(api,'_get_encoder',return_value=self.encoder))
        self.paths=[invented(self.home,n=i+1) for i in range(100)]
        core.index(KeywordChunks(),list(core.discover()),self.root/'keyword',embed=False,budget_root=self.root)
    def tearDown(self):self.stack.close();self.temp.cleanup()
    def seed(self,count):
        return core.index(self.encoder,[('claude',p) for p in self.paths[:count]],self.root,budget_root=self.root)

    def test_zero_and_partial_readiness_return_all_word_hits(self):
        result=api.search('sprocket',limit=200,refresh=False)
        self.assertEqual(result.mode,'words');self.assertEqual(len(result),100)
        self.assertIn('Search by meaning is 0% ready.',result.note)
        with self.paths[12].open('a') as stream:
            stream.write(json.dumps({'type':'user','message':{'content':'sprocket regular words '*500}})+'\n')
        self.seed(13)
        db=core.connect(self.root)
        with db:db.execute('UPDATE pieces SET vector=NULL WHERE id IN (SELECT piece FROM refs WHERE file=? LIMIT 1)',(str(self.paths[12]),))
        db.close()
        result=api.search('sprocket',limit=200,refresh=False)
        self.assertEqual(result.mode,'words');self.assertEqual(len(result),100)
        self.assertIn('Search by meaning is 12% ready.',result.note)
        self.assertEqual(api.search('sprocket',by='meaning',limit=200,refresh=False).mode,'meaning')
        self.assertFalse((self.root/'auto-ready.json').exists())

    def test_empty_selection_does_not_prequalify_a_future_first_scan(self):
        self.seed(0)
        self.assertEqual(_readiness.state(self.root,[],commit=True)['mode'],'words')
        self.assertFalse((self.root/'auto-ready.json').exists())
        self.assertEqual(api.search('sprocket',refresh=False).mode,'words')

    def test_exactly_95_and_above_activate(self):
        self.seed(94);self.assertEqual(api.search('sprocket',refresh=False).mode,'words')
        self.seed(95);self.assertEqual(api.search('sprocket',refresh=False).mode,'meaning')
        self.seed(96);self.assertEqual(api.search('sprocket',refresh=False).mode,'meaning')

    def test_fast_auto_persists_95_percent_qualification_for_next_process(self):
        self.seed(95);self.assertFalse((self.root/'auto-ready.json').exists())
        self.assertEqual(api.search('sprocket').mode,'meaning')
        self.assertTrue((self.root/'auto-ready.json').exists())
        _readiness._OBSERVED.clear()
        for i in range(100,120):invented(self.home,n=i+1)
        self.assertEqual(api.search('sprocket',refresh=False).mode,'meaning')

    def test_saved_meaning_keeps_30_day_selection_without_reembedding(self):
        self.seed(100)
        # Retained vectors are not rewritten when a source expires or leaves.
        before=(self.root/'index.sqlite3').read_bytes()
        self.paths[0].unlink()
        os.utime(self.paths[1],(time.time()-40*86400,)*2)
        result=api.search('sprocket',by='meaning',limit=200,refresh=False)
        self.assertEqual(len(result),98)
        self.assertEqual((self.root/'index.sqlite3').read_bytes(),before)
        (self.root/'include-older').touch(mode=0o600)
        self.assertEqual(len(api.search('sprocket',by='meaning',limit=200,refresh=False)),99)

    def test_capacity_uses_overlap_with_word_coverage(self):
        core.index(KeywordChunks(),[('claude',p) for p in self.paths[:20]],self.root/'keyword',embed=False,budget_root=self.root)
        self.seed(18)
        db=core.connect(self.root)
        row=json.loads(db.execute('SELECT value FROM scan_status').fetchone()[0]);row['reason']='capacity'
        with db:db.execute('UPDATE scan_status SET value=?',(json.dumps(row),))
        db.close()
        self.assertEqual(api.search('sprocket',refresh=False).mode,'words')
        self.seed(19)
        db=core.connect(self.root);row=json.loads(db.execute('SELECT value FROM scan_status').fetchone()[0]);row['reason']='capacity'
        with db:db.execute('UPDATE scan_status SET value=?',(json.dumps(row),))
        db.close()
        self.assertEqual(api.search('sprocket',refresh=False).mode,'meaning')

    def test_capacity_equal_counts_different_chats_do_not_activate(self):
        core.index(KeywordChunks(),[('claude',p) for p in self.paths[:20]],self.root/'keyword',embed=False,budget_root=self.root)
        core.index(self.encoder,[('claude',p) for p in self.paths[20:40]],self.root,budget_root=self.root)
        db=core.connect(self.root);row=json.loads(db.execute('SELECT value FROM scan_status').fetchone()[0]);row['reason']='capacity'
        with db:db.execute('UPDATE scan_status SET value=?',(json.dumps(row),))
        db.close()
        result=api.search('sprocket',refresh=False)
        self.assertEqual(result.mode,'words');self.assertIn('0% ready',result.note)

    def test_transition_is_durable_and_new_chats_do_not_flip_mode(self):
        self.seed(95)
        _readiness.state(self.root,api._sources(),commit=True)
        self.assertTrue((self.root/'auto-ready.json').exists())
        _readiness._OBSERVED.clear()
        for i in range(100,120):invented(self.home,n=i+1)
        for _ in range(3):self.assertEqual(api.search('sprocket',refresh=False).mode,'meaning')
        # An index reset is a new first scan, even with the same selected history.
        (self.root/'auto-ready.json').unlink()
        _readiness._OBSERVED.clear()
        self.assertEqual(api.search('sprocket',refresh=False).mode,'words')

    def test_older_selection_has_its_own_transition(self):
        self.seed(100);_readiness.state(self.root,api._sources(),commit=True)
        for i in range(100,200):invented(self.home,n=i+1,old=True)
        self.assertEqual(api.search('sprocket',refresh=False).mode,'meaning')
        (self.root/'include-older').touch(mode=0o600)
        result=api.search('sprocket',refresh=False)
        self.assertEqual(result.mode,'words');self.assertIn('50% ready',result.note)

    def test_cached_page_does_not_start_scan_and_respects_explicit_cancel(self):
        with patch.object(main,'ROOT',self.root),patch.object(main,'cached_model',return_value=True):
            runtime={'state':'starting'};controller=main.Indexer(runtime)
            self.assertFalse(controller.enabled);self.assertEqual(runtime['mode'],'keyword')
            self.assertTrue(runtime['model_saved'])
            self.assertFalse(runtime['meaning_available'])
            controller.run(once=True,serve_only=True)
            self.assertIsNone(controller.model_thread)
            core.atomic(self.root/'search-mode.json',{'meaning':False,'selection':'keyword'})
            self.assertFalse(main.Indexer({}).enabled)

    def test_each_auto_call_refreshes_words_without_starting_meaning(self):
        original=api.index;calls=[]
        class Slow(FakeEncoder):
            def iter_encode(self,*args,**kwargs):
                for start,vectors in super().iter_encode(*args,**kwargs):
                    time.sleep(.003);yield start,vectors
        def run(*args,**kwargs):calls.append((args[2],kwargs.get('time_budget')));return original(*args,**kwargs)
        with patch.object(api,'_get_encoder',return_value=Slow()),patch.object(api,'SEARCH_SECONDS',.03),patch.object(api,'index',side_effect=run):
            first=api.search('sprocket');first_count=_readiness.state(self.root,api._sources())['covered']
            invented(self.home,n=101,text='new unicorn')
            second=api.search('unicorn');second_count=_readiness.state(self.root,api._sources())['covered']
        self.assertEqual(first.mode,'words');self.assertEqual(second.mode,'words');self.assertTrue(second)
        self.assertEqual(second_count,first_count)
        self.assertEqual([x[0] for x in calls],[self.root/'keyword',self.root/'keyword'])
        self.assertTrue(all(seconds==.03 for _,seconds in calls))


class TokenBudget(unittest.TestCase):
    def test_padded_token_limit_order_and_short_batches(self):
        import numpy as np
        class Encoding:
            def __init__(self,n,identity):self.ids=[identity]+[1]*(n-1)
        lengths=[512,512,512,400,200,128,16,16,16,16,16,16,16,16]
        class Tokenizer:
            def encode(self,text):
                i=int(text.split(': ')[1]);return Encoding(lengths[i],i+1)
        observed=[]
        class Model:
            def run(self,names,data):
                shape=data['input_ids'].shape;observed.append(shape)
                self_test.assertLessEqual(shape[0]*shape[1],1024)
                self_test.assertLessEqual(shape[0],2 if shape[1]==512 else 8)
                out=np.zeros((shape[0],512),dtype=np.float32)
                for i,identity in enumerate(data['input_ids'][:,0]):out[i,int(identity)]=1
                return [out]
        import threading
        encoder=core.Encoder.__new__(core.Encoder);encoder.truncated=Tokenizer();encoder.model=Model();encoder.lock=threading.Lock()
        self_test=self
        result=encoder.encode([str(i) for i in range(len(lengths))])
        self.assertEqual(np.argmax(result,axis=1).tolist(),list(range(1,len(lengths)+1)))
        self.assertTrue(any(n>2 for n,_ in observed),observed)
        np.testing.assert_array_equal(np.linalg.norm(result,axis=1),np.ones(len(lengths)))

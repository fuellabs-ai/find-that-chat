"""Surface the indexer's existing aggregate JSON events, never source text."""
import json,time
class ProgressWriter:
    def __init__(self,stream,state):self.stream,self.state,self.buffer=stream,state,''
    def write(self,value):
        self.stream.write(value);self.buffer+=value
        while '\n' in self.buffer:
            line,self.buffer=self.buffer.split('\n',1)
            try:event=json.loads(line)
            except (ValueError,TypeError):continue
            update(self.state,event)
        return len(value)
    def flush(self):self.stream.flush()

def update(state,event):
    if event.get('note'):state.update(label=event['note'])
    if 'files_found' in event:
        state.update(chat_count=event['files_found'],files_to_read=event.get('files_to_read',0),files_completed=0)
    if 'files_read' in event and 'of' in event:
        state['files_completed']=event['files_read']
    if 'elapsed_seconds' in event and state.get('files_completed'):
        rate=state['files_completed']/max(event['elapsed_seconds'],.001)
        state.update(files_per_second=rate,eta_seconds=round(max(0,state.get('files_to_read',0)-state['files_completed'])/rate))
    if 'preflight_files_read' in event and 'of' in event:
        n,t=event['preflight_files_read'],event['of'];state.update(label=f'Checking files: {n:,} of {t:,}',done=n,total=t)
    elif 'files_read' in event and 'of' in event:
        n,t=event['files_read'],event['of'];state.update(label=f'Reading files: {n:,} of {t:,}',done=n,total=t)
    elif 'pieces_embedded' in event and 'of' in event:
        n,t=event['pieces_embedded'],event['of'];state.update(label=f'Embedding pieces: {n:,} of {t:,}',done=n,total=t)
    elif 'pieces_to_embed' in event:
        n=event['pieces_to_embed'];state.update(label=f'Embedding {n:,} pieces…',done=0,total=n)
    elif 'estimated_index_bytes' in event:
        size=event['estimated_index_bytes'];state.update(label=f'Estimated index: {size/1_000_000:.1f} MB of 500 MB limit. Reading changed files…',done=0,total=event.get('files_to_read',0))

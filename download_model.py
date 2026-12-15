import os
os.environ.update(HF_HUB_DISABLE_TELEMETRY='1',DO_NOT_TRACK='1')
from huggingface_hub import snapshot_download
snapshot_download('harims95/hobbylm-embed-140m',revision='ea708cee107818fa0c1871eebd26d82a1e3fb1aa',allow_patterns=['*.json','*.py','*.safetensors','*.model','*.txt'],local_files_only=os.environ.get('FIND_CHAT_MODEL_OFFLINE')=='1')
print('Pinned embedding model is cached. Chats have not been read.')

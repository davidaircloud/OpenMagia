"""Executed inside the optional managed speech environment."""
import json
import sys
from faster_whisper import WhisperModel
model = WhisperModel('base',device='cpu',compute_type='int8',download_root=sys.argv[3])
segments, info = model.transcribe(sys.argv[1],word_timestamps=True,beam_size=5,vad_filter=True)
words=[]
for segment in segments:
    for word in segment.words or []:
        if word.end > word.start:
            words.append({'word':word.word.strip(),'start':word.start,'end':word.end,'probability':word.probability})
with open(sys.argv[2],'w') as f:
    json.dump({'language':info.language,'words':words,'method':'Whisper word timestamps','review_required':True},f)

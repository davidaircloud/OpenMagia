"""Portable generation provenance and soundtrack/lyric context, without credentials."""
import copy
import difflib
import re
import unicodedata
import yue_prompts


def metadata(media, project=None):
    saved=copy.deepcopy(media.get('generation') or {})
    scene=next((s for s in (project or {}).get('scenes',[]) if s.get('id')==media.get('scene_id')),None)
    if scene:
        for key,value in {'prompt':scene.get('prompt',''),'params':scene.get('params') or {},'type':scene.get('generation_type','video'),'prompt_skill_id':scene.get('prompt_skill_id'),'style_profile':scene.get('style_profile') or {},'music_context':scene.get('music_context') or {},'original_prompt':scene.get('original_prompt') or scene.get('prompt',''),'production':scene.get('production') or {},'reference_media_ids':scene.get('reference_media_ids') or [],'source_media_id':scene.get('source_media_id')}.items():saved.setdefault(key,copy.deepcopy(value))
    params=saved.get('params') or {}
    saved.setdefault('lyrics',params.get('lyrics',''))
    return saved


def preserve(project):
    changed=False
    for media in project.get('media',[]):
        if not isinstance(media,dict):continue
        if media.get('source')!='generated' and not media.get('scene_id'):continue
        value=metadata(media,project)
        if value!=media.get('generation'):
            media['generation']=value;changed=True
    return changed


def lyrics(media,project=None):
    value=metadata(media,project)
    return str(value.get('performed_lyrics') or value.get('lyrics') or (value.get('params') or {}).get('lyrics') or '')


def has_lyrics(media,project=None):
    return bool(yue_prompts.lyric_lines(yue_prompts.normalize_lyrics(lyrics(media,project))))

def music_suggestion(project,items):
    by_id={m['id']:m for m in project.get('media',[])}
    picture=[item for item in items if item['kind']=='video']
    if not picture:return {'reply':'Choose a video clip or the whole edit to suggest its soundtrack.','suggestions':[],'mode':'guided'}
    sources=[]
    for item in picture:
        m=by_id[item['media_id']];g=metadata(m,project)
        if not any(s['media_id']==m['id'] for s in sources):sources.append({'media_id':m['id'],'name':m['name'],'prompt':str(g.get('prompt') or '')[:1200],'style':g.get('style_profile') or m.get('style_profile') or {}})
    text=' '.join(s['prompt'] for s in sources).casefold()
    mood='restrained piano and warm ambient textures'
    if re.search(r'fast|chase|action|energetic|sport',text):mood='driving percussion and rhythmic electronic textures'
    elif re.search(r'cold|snow|winter|icy',text):mood='sparse piano and cool atmospheric textures'
    elif re.search(r'tense|horror|dark|suspense',text):mood='low atmospheric drones and restrained, tense percussion'
    span=max(c['start']+c['duration'] for c in picture)-min(c['start'] for c in picture)
    prompt='Instrumental film underscore with '+mood+'. Leave space for dialogue; use a gentle opening and a resolved ending.'
    if text:prompt+=' Visual direction: '+'; '.join(s['prompt'] for s in sources if s['prompt'])[:1800]
    brief={'prompt':prompt,'instrumental':True,'lyrics':'[Instrumental]','source_media_ids':[s['media_id'] for s in sources],'sources':sources,'target_seconds':round(span,2)}
    return {'reply':f'I suggest {mood} for this {span:g}-second selection. '+('This uses the saved generation direction, rather than guessing from the filename.' if text else 'These sources have no saved generation brief; describe the mood to refine it.')+' The music draft is editable before generation. Music models may produce a longer song; trim it to the edit.','music_brief':brief,'suggestions':[{'label':'Use song lyrics as captions','message':'Use the saved song lyrics as captions.'}],'mode':'guided'}


def align_lyrics(text,transcript):
    """Keep authored words only where recognized audio provides real anchors."""
    clean=yue_prompts.normalize_lyrics(text)
    authored=' '.join(yue_prompts.lyric_lines(clean)).split()
    words=transcript.get('words') or []
    norm=lambda x:''.join(c for c in unicodedata.normalize('NFKC',x).casefold() if c.isalnum())
    matcher=difflib.SequenceMatcher(None,[norm(w) for w in authored],[norm(w['word']) for w in words],autojunk=False)
    mapped={a+i:b+i for a,b,size in matcher.get_matching_blocks() for i in range(size)}
    if not authored or len(mapped)/len(authored)<.65:raise ValueError('The recording does not match enough saved lyrics. Transcribe and review the song before applying lyric captions.')
    aligned=[{**words[mapped[i]],'word':word} for i,word in enumerate(authored) if i in mapped]
    return {**transcript,'words':aligned,'method':'Saved lyrics aligned to recognized audio words','review_required':True,'lyric_coverage':round(len(mapped)/len(authored),3),'unaligned_lyrics':[word for i,word in enumerate(authored) if i not in mapped]}

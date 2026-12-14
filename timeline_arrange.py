"""Reviewed gap closing without trimming sources or changing continuous music."""
import copy
import re
import captions
import editor_service
import speed_map

def propose(app,project,body):
    import magia_chat
    if body.get('revision') and body['revision']!=editor_service.revision(project):raise ValueError('The timeline changed. Inspect it before arranging clips.')
    tracks=project.get('tracks',[]);ids=body.get('track_ids')
    if not ids:
        picture=[t for t in tracks if t['kind']=='video' and t.get('clips')]
        target=next((t for t in picture if t['id']=='V1'),picture[-1] if picture else next((t for t in tracks if t.get('clips')),None))
        ids=[target['id']] if target else []
    if not isinstance(ids,list) or set(ids)-{t['id'] for t in tracks}:raise ValueError('Choose existing timeline tracks')
    candidate=copy.deepcopy(project);lookup=captions.lookup(candidate);summary=[];changed=[]
    for track in candidate['tracks']:
        if track['id'] not in ids:continue
        cursor=0.;count=0;removed=0.
        for clip in sorted(track['clips'],key=lambda c:c['start']):
            old=clip['start'];start=min(old,cursor);linked=lookup.get(clip.get('audioClipId'))
            if linked and linked[0]['id'] not in ids:start=max(start,old-linked[1]['start'])
            clip['start']=start;cursor=max(cursor,start+speed_map.duration(clip))
            if old-start>1e-6:
                count+=1;removed+=old-start;changed.append(clip['id'])
                linked=lookup.get(clip.get('audioClipId'))
                if linked and linked[0]['id'] not in ids:linked[1]['start']=max(0,linked[1]['start']-(old-start))
        if count:summary.append({'clip':track.get('name') or track['id'],'changes':['Close empty spaces and move '+str(count)+' clips','Keep source trims, speed and clip order; move linked audio with its picture','Other tracks and independent captions keep their timeline positions']})
    if not changed:return {'reply':'There are no gaps to close on the chosen track.','mode':'guided','suggestions':[]}
    return {'reply':'Review the gap closing. Continuous music and other tracks stay in place.','mode':'guided','suggestions':[], 'proposal':magia_chat.store_candidate(project,candidate,summary,'Close timeline gaps',body.get('direction',''),scope='timeline',clip_ids=changed)}

def place_media(app,project,body):
    import magia_chat,uuid
    if body.get('revision') and body['revision']!=editor_service.revision(project):raise ValueError('The timeline changed. Inspect it before placing media.')
    ids=body.get('media_ids')
    if not isinstance(ids,list) or not 1<=len(ids)<=200 or any(not isinstance(i,str) for i in ids):raise ValueError('Choose 1–200 ordered media IDs')
    media={item['id']:item for item in project.get('media',[])}
    if any(i not in media or media[i].get('kind') not in ('video','image','audio') or media[i].get('status','ready')!='ready' for i in ids):raise ValueError('Choose ready video, image or audio items from Media')
    kinds={'audio' if media[i]['kind']=='audio' else 'video' for i in ids}
    if len(kinds)!=1:raise ValueError('Place picture and audio sequences on separate tracks')
    kind=next(iter(kinds));track=next((track for track in project['tracks'] if track['id']==body.get('track_id')),None) if body.get('track_id') else next((track for track in project['tracks'] if track['id']==('V1' if kind=='video' else 'A1')),None)
    if body.get('track_id') and track is None:raise ValueError('Choose an existing timeline track')
    if track is None:track=next((track for track in project['tracks'] if track['kind']==kind),None)
    if not track or track['kind']!=kind:raise ValueError('Choose a compatible existing timeline track')
    cursor=float(body.get('start',max((c['start']+speed_map.duration(c) for c in track['clips']),default=0)))
    still=float(body.get('still_duration',3))
    if not .05<=still<=3600:raise ValueError('Choose a still-image duration between .05 and 3600 seconds')
    operations=[];summary=[]
    for identifier in ids:
        item=media[identifier];duration=still if item['kind']=='image' else float(item.get('duration') or 0)
        if duration<.05:raise ValueError('The selected media has no usable duration')
        operations.append({'op':'add','track_id':track['id'],'media_id':identifier,'fields':{'start':cursor,'in':0,'out':duration}})
        summary.append({'clip':item.get('name',identifier),'changes':[f'Add from Media at {cursor:.2f}s · {duration:.2f}s on '+track.get('name',track['id'])]});cursor+=duration
    candidate=editor_service.propose(project,{'revision':editor_service.revision(project),'request_id':uuid.uuid4().hex,'operations':operations})
    return {'reply':'Review the Media items in sequence before adding them to the timeline.','mode':'guided','suggestions':[],'proposal':magia_chat.store_candidate(project,candidate,summary,'Add media sequence',body.get('direction',''),scope='timeline')}

def chat(app,project,message,body):
    placement=re.search(r'\b(add|put|place|insert|append)\b',message,re.I) and re.search(r'\b(media|library|videos?|images?)\b',message,re.I) and re.search(r'timeline|sequence|one after|in order',message,re.I)
    if placement:
        choices=[item for item in project.get('media',[]) if item.get('status','ready')=='ready' and item.get('kind') in ('video','image')]
        named=[item for item in choices if item.get('name') and item['name'].casefold() in message.casefold()]
        if named:choices=sorted(named,key=lambda item:message.casefold().index(item['name'].casefold()))
        elif re.search(r'videos?',message,re.I) and not re.search(r'images?',message,re.I):choices=[item for item in choices if item['kind']=='video']
        elif re.search(r'images?',message,re.I) and not re.search(r'videos?',message,re.I):choices=[item for item in choices if item['kind']=='image']
        if not choices:return {'reply':'There are no matching ready items in Media. Import or finish generating the videos first.','mode':'guided','suggestions':[]}
        return place_media(app,project,{'media_ids':[item['id'] for item in choices],'direction':message})
    if body.get('workspace')=='storyboard':return None
    if not re.search(r'(?:organi[sz]e|rearrange|compact).*(?:clips?|timeline)|(?:close|remove|delete).*(?:gaps?|empty (?:spaces?|sections?))',message,re.I):return None
    if re.search(r'^(?:how|what|why|can you explain)\b',message,re.I):return {'reply':'Close gaps moves clips together on the main picture track without trimming them. Linked audio moves with its picture, while continuous music and other tracks keep their positions. I show the changes before applying them.','mode':'guided','suggestions':[{'label':'Close timeline gaps','message':'Organize the clips and remove empty spaces.'}]}
    return propose(app,project,{'direction':message})

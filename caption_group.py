"""Render-time clip transforms for attached text; saved typography stays local."""
import math
import speed_map


def motion(clip,time):
    duration=max(.05,speed_map.duration(clip));p=max(0,min(1,(time-clip['start'])/duration))
    def sample(keyframes):
        keyframes=keyframes or {}
        if keyframes.get('enabled',True) is False:return None
        points=keyframes.get('points') or []
        if not points and keyframes.get('start') and keyframes.get('end'):
            points=[{**keyframes[edge],'at':at,'zoom':float(keyframes[edge].get('zoom',clip.get('zoom',1)))/max(.1,clip.get('zoom',1))} for edge,at in [('start',0),('end',1)]]
        if not points:return None
        points=sorted(points,key=lambda point:point.get('at',0));a=b=points[0]
        if p>=points[-1].get('at',1):a=b=points[-1]
        else:
            for left,right in zip(points,points[1:]):
                if left.get('at',0)<=p<=right.get('at',1):a,b=left,right;break
        q=0 if a is b else max(0,min(1,(p-a.get('at',0))/max(.0001,b.get('at',1)-a.get('at',0))))
        ease=q*q*(3-2*q)
        return {key:float(a.get(key,default))+(float(b.get(key,default))-float(a.get(key,default)))*ease for key,default in [('zoom',1),('x',.5),('y',.5)]}
    result=sample(clip.get('keyframes'))
    if result is None:
        kind=(clip.get('motion') or {}).get('type','none')
        result={'zoom':1,'x':.5,'y':.5}
        if kind=='push-in':result['zoom']=1+.4*p
        elif kind=='pull-out':result['zoom']=1.4-.4*p
        elif kind.startswith('pan-'):
            result['zoom']=1.3
            if kind=='pan-left':result['x']=.6-.2*p
            elif kind=='pan-right':result['x']=.4+.2*p
            elif kind=='pan-up':result['y']=.6-.2*p
            elif kind=='pan-down':result['y']=.4+.2*p
    result['zoom']*=clip.get('zoom',1)
    for layer in clip.get('transformLayers') or []:
        item=sample(layer.get('keyframes'))
        if item:
            result['zoom']*=item['zoom'];result['x']+=item['x']-.5;result['y']+=item['y']-.5
    result['zoom']=max(.1,result['zoom']);result['x']=max(0,min(1,result['x']));result['y']=max(0,min(1,result['y']))
    result['dx']=(clip.get('position') or {}).get('x',0);result['dy']=(clip.get('position') or {}).get('y',0)
    return result


def filters(clip,canvas,time):
    import nle
    # Source camera color-space conversion belongs to the footage, not generated text.
    color=clip.get('color') or {};result=nle._grade_vf(clip)
    if color.get('enabled',True) and color.get('lut'):result.append(nle._lut_filter(color['lut']))
    return result


def post_filters(clip,canvas,time):
    import nle
    result=nle._blur_vf(clip)
    if result:result=[item+':alpha_radius='+str(max(1,min(40,int(round((clip.get('blur') or {}).get('amount',0))))))+':alpha_power=1' for item in result]
    condition=nle._mask_condition(clip,canvas)
    transition=clip.get('transition') or {}
    items=transition.get('items',transition.get('stack',[transition])) if isinstance(transition,dict) else transition
    opacity=1.;duration=speed_map.duration(clip);elapsed=time-clip['start']
    # Match the active effect on each edge; older stacked effects are bypassed.
    for edge in ('start','end'):
        effect=next((item for item in reversed(items) if item.get('enabled',True) and item.get('edge','start')==edge and item.get('type')!='cut' and item.get('dur',0)>0),None)
        if not effect:continue
        progress=max(0,min(1,(duration-elapsed if edge=='end' else elapsed)/min(duration,effect['dur'])))
        kind=effect['type'];mask=None
        if kind in ('fade','dissolve'):opacity*=progress
        elif kind=='wipe':mask=f'lte(X,{canvas["width"]*progress})'
        elif kind=='circle':mask=f'lte(hypot(X-{canvas["width"]/2},Y-{canvas["height"]/2}),{math.hypot(canvas["width"],canvas["height"])*progress/2})'
        elif kind=='slide':
            shift=canvas['width']*(1-progress)*(1 if edge=='start' else -1)
            result.append(f"geq=r='r(X-({shift}),Y)':g='g(X-({shift}),Y)':b='b(X-({shift}),Y)':a='if(between(X-({shift}),0,W-1),alpha(X-({shift}),Y),0)'")
        if mask:condition=f'({condition})*({mask})' if condition else mask
    if condition or opacity<1:
        alpha=f'alpha(X,Y)*({condition or 1})*{opacity:.8f}'
        result.append(f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='{alpha}'")
    return result

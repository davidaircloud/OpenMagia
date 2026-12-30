"""Reviewable editorial copy from saved context, never a claimed transcript."""
import json
import re


def parse_copy(text):
    decoder=json.JSONDecoder();found={}
    for match in re.finditer(r'\{',text):
        try:value,_=decoder.raw_decode(text[match.start():])
        except json.JSONDecodeError:continue
        if isinstance(value,dict) and any(k in value for k in ('style','captions')):found=value
    return found

def valid_caption(value):
    return (isinstance(value,str) and 0<len(value.strip())<=180 and len(value.split())<=16
            and not re.search(r'JSON|```|[{}]|"captions"\s*:|return only|\.\.\.',value,re.I))

def scene_content(value):
    """Keep generation wrappers out of editorial text and model context."""
    text=str(value).strip()
    wrappers=(
        r'Moving video in the scene and project visual style, preserving any cartoon or illustrative treatment described\.',
        r'Planning sketches are composition references only\.',
        r'Photorealistic live-action moving video\.',
        r'Use any sketch reference only for composition; render real materials and lighting\.',
        r'Animated pencil-and-ink sketch film\.',
        r'Keep the hand-drawn monochrome treatment throughout\.',
        r'One finished frame in the visual style described in the scene\.',
    )
    for wrapper in wrappers:text=re.sub(wrapper,'',text,flags=re.I).strip()
    return text


def suggest(app,briefs):
    # A concise fallback uses creative intent, not formatting instructions.
    def fallback(value):
        text=re.sub(r'^(?:plan|create|make|generate)\s+(?:a\s+)?(?:\d+[- ]second\s+)?(?:social\s+)?(?:story|video|film)\s*(?:about\s+)?','',value.strip(),flags=re.I)
        text=re.split(r'\s+(?:with captions|with music|and ambient music)\b',text,flags=re.I)[0]
        words=text.split();return (' '.join(words[:10]).rstrip(' ,;:.')+'.') if words else 'Your story starts here.'
    briefs=[scene_content(b) for b in briefs]
    result=[fallback(str(b)) for b in briefs]
    available=getattr(app,'magia_model_available',getattr(app,'formatter_available',lambda:False))
    if not available():return result
    prompt=('Draft short, natural on-screen captions for the supplied scene briefs. These are editorial titles, not spoken dialogue. '
            'Return only JSON {"captions":["..."]}, exactly one caption per brief, at most 10 words each. '
            'Do not repeat camera, model, generation or planning instructions. Preserve the subject; invent no factual claims. Briefs: '+json.dumps(briefs,ensure_ascii=False))
    cmd=[app.FORMATTER_BIN,'-m',app.FORMATTER_MODEL,'-p',prompt,'-n','700','--temp','0.4','--no-display-prompt','--log-disable','--single-turn','--simple-io']
    try:
        runner=getattr(app,'run_magia_model',app.run_formatter_command);run=runner(cmd,timeout=60);items=parse_copy(run.stdout).get('captions')
        if run.returncode==0 and isinstance(items,list) and len(items)==len(briefs) and all(valid_caption(s) and scene_content(s)==s.strip() for s in items):result=[s.strip() for s in items]
    except (ValueError,OSError,TimeoutError,__import__('subprocess').TimeoutExpired):pass
    return result


def visible_style(style,requested):
    """A model may name a color but leave its effect switched off. Turn on what was asked for."""
    style=dict(style)
    for color,amount,value in (('background','background_opacity',.8),('glow_color','glow',12)):
        if color in style and not style.get(amount) and requested.get(amount)!=0:style[amount]=requested.get(amount) or value
    return style


def appearance(app,message,fallback):
    import captions
    available=getattr(app,'magia_model_available',getattr(app,'formatter_available',lambda:False))
    if not available():return fallback
    prompt=('Translate only requested caption appearance changes into JSON {"style":{}}. Return an empty style for text-writing or timing requests. '
            'Omit unrequested defaults. Allowed keys and example types: '+json.dumps(captions.DEFAULT_STYLE)+'. Numeric bounds: '+json.dumps(captions.RANGES)+'. '
            'size,x,y,width are percentages of the project canvas; stroke/shadow/glow are pixels. Colors must be #RRGGBB. Fonts are installed family/face names, never file paths. Request: '+message)
    cmd=[app.FORMATTER_BIN,'-m',app.FORMATTER_MODEL,'-p',prompt,'-n','450','--temp','0.1','--no-display-prompt','--log-disable','--single-turn','--simple-io']
    try:
        runner=getattr(app,'run_magia_model',app.run_formatter_command);run=runner(cmd,timeout=60);style=parse_copy(run.stdout).get('style')
        if run.returncode==0 and isinstance(style,dict):captions.validate_style(style);return visible_style(style,fallback) or fallback
    except (ValueError,OSError,TimeoutError,__import__('subprocess').TimeoutExpired):pass
    return fallback

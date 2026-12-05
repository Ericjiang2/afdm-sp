import sys,re,urllib.request,html
def get(u):
    try: return urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0'}),timeout=40).read().decode('utf-8','replace')
    except Exception: return ''
pat=re.compile(r'(error floor|performance (gap|loss|degradation)|degrad|fails? to|cannot|is limited by|bottleneck|at the cost of|future work|beyond the scope|remains (open|challenging)|not considered|we assume (perfect|ideal|that)|perfect (CSI|channel|synchron)|drawback|limitation)',re.I)
for aid in sys.argv[1:]:
    h=get(f'https://arxiv.org/html/{aid}')
    t=re.search(r'<title>([^<]*)</title>',h); print('####',aid,(html.unescape(t.group(1))[:110] if t else '(no html)'))
    if not h: continue
    h=re.sub(r'<(script|style|math)[^>]*>.*?</\1>',' ',h,flags=re.S); txt=re.sub(r'\s+',' ',html.unescape(re.sub(r'<[^>]+>',' ',h)))
    body=txt[int(len(txt)*0.12):]                       # skip abstract / contents
    n=0
    for s in re.split(r'(?<=[.!?])\s+(?=[A-Z])',body):
        if 60<len(s)<420 and pat.search(s) and not re.search(r'\[ ?\d+',s[:8]):
            print(' -',s[:260]); n+=1
            if n>=5: break

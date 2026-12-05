# usage: grab.py <arxiv_id> [extra_regex]  -> title, abstract, and sentences about limits / assumptions / simulation settings
import sys,re,urllib.request,html
aid=sys.argv[1]; extra=sys.argv[2] if len(sys.argv)>2 else None
def get(u):
    try:
        req=urllib.request.Request(u,headers={'User-Agent':'Mozilla/5.0'}); return urllib.request.urlopen(req,timeout=40).read().decode('utf-8','replace')
    except Exception as e: return ''
a=get(f'https://arxiv.org/abs/{aid}')
t=re.search(r'<meta name="citation_title" content="([^"]*)"',a); ab=re.search(r'<meta name="citation_abstract" content="([^"]*)"',a,re.S)
print('TITLE:',html.unescape(t.group(1)) if t else '?'); print('ABS:',html.unescape(ab.group(1)).replace('\n',' ')[:1500] if ab else '?')
h=get(f'https://arxiv.org/html/{aid}')
if not h: print('(no html version)'); sys.exit()
h=re.sub(r'<(script|style|math)[^>]*>.*?</\1>',' ',h,flags=re.S); txt=html.unescape(re.sub(r'<[^>]+>',' ',h)); txt=re.sub(r'\s+',' ',txt)
sents=re.split(r'(?<=[.!?])\s+(?=[A-Z])',txt)
pat=re.compile(r'(limitation|future work|left for|beyond the scope|we assume|is assumed|assuming|perfect(ly)? (known|CSI|channel)|genie|oracle|upper bound|lower bound|error floor|floor|gap|km/h|carrier frequency|subcarrier spacing|number of paths|N\s?=\s?\d|LDPC|uncoded|code rate|overhead)',re.I)
if extra: pat=re.compile(pat.pattern+'|'+extra,re.I)
seen=0
for s in sents:
    if 40<len(s)<600 and pat.search(s):
        print('-',s[:330]); seen+=1
        if seen>=int(sys.argv[3]) if len(sys.argv)>3 else seen>=22: break
print('(html chars',len(txt),')')

W,H=1300,1090
ink='#1f2328';quiet='#57606a';edge='#8c959f';acc='#2f6fd0';accf='#e7f1fb';grn='#1a7f37';grnf='#e6f4ea';org='#bc4c00';orgf='#fbefe6'
o=[]
def box(cx,cy,w,h,name,lines=(),kind=None,fs=14,nx=None):
    f,s,sw={'acc':(accf,acc,2),'grn':(grnf,grn,1.5),'org':(orgf,org,1.5)}.get(kind,('#fff',edge,1.25))
    o.append(f"<rect x='{cx-w/2}' y='{cy-h/2}' width='{w}' height='{h}' rx='8' fill='{f}' stroke='{s}' stroke-width='{sw}'/>")
    n=len(lines); y0=cy-(n*16)/2+(5 if n==0 else 1)
    o.append(f"<text x='{nx or cx}' y='{y0}' text-anchor='middle' font-weight='600' font-size='{fs}' fill='{ink}'>{name}</text>")
    for i,l in enumerate(lines):
        o.append(f"<text x='{cx}' y='{y0+18+16*i}' text-anchor='middle' font-size='12' fill='{quiet}'>{l}</text>")

pur='#8250df'
def pill(rx,ty,text,col=None):
    col=col or pur; w=len(text)*6.6+16
    o.append(f"<rect x='{rx-w}' y='{ty-10}' width='{w}' height='20' rx='10' fill='{col}'/>")
    o.append(f"<text x='{rx-w/2}' y='{ty+4}' text-anchor='middle' font-size='11' font-weight='700' fill='#fff'>{text}</text>")
def cont(x,y,w,h,title,sub='',tx=None):
    tx=tx or x+16
    o.append(f"<rect x='{x}' y='{y}' width='{w}' height='{h}' rx='12' fill='#f6f8fa' stroke='{edge}' stroke-dasharray='6 4'/>")
    o.append(f"<text x='{tx}' y='{y+22}' font-size='14' font-weight='600' fill='{ink}'>{title}</text>")
    if sub: o.append(f"<text x='{tx}' y='{y+40}' font-size='12' fill='{quiet}'>{sub}</text>")
def ar(d,lab=None,lx=0,ly=0,anchor='start'):
    o.append(f"<path d='{d}' fill='none' stroke='{edge}' stroke-width='1.5' marker-end='url(#a)'/>")
    if lab: t(lx,ly,lab,anchor)
def t(x,y,s,anchor='start',size=12,col=None,w=400):
    o.append(f"<text x='{x}' y='{y}' font-size='{size}' font-weight='{w}' fill='{col or quiet}' text-anchor='{anchor}'>{s}</text>")
t(30,38,'EditoralFlow today: an AI review desk whose fact-checker checks its own proof','start',20,ink,600)
t(30,60,'State of main after Phase 4. Blue = the fact-check core, green = measurement, orange = shared foundation.','start',13); pill(1010,56,'LLM'); t(1018,60,'= LLM call','start',13); pill(1180,56,'small model','#6e7781'); t(1188,60,'= reranker','start',13)
# 1 frontend
t(30,96,'1  WHAT YOU SEE (Next.js frontend)','start',12,ink,600)
box(330,135,560,52,'Review page',['paste a draft → scores, issues, highlighted claims with quotes, “Needs review” badges'])
box(960,135,560,52,'Evaluation page (local dev only)',['start exam runs → live progress, scores, wrong answers, cost'],'grn')
# 2 api
t(30,196,'2  API (FastAPI)','start',12,ink,600)
box(200,228,220,40,'POST /review')
box(470,228,220,40,'POST /fact-check')
box(960,228,220,40,'Eval API',[],'grn')
ar('M200 161V208'); ar('M470 161V208'); ar('M960 161V208')
# 3 review graph
cont(40,270,720,180,'3  Review graph (LangGraph): helpers run in parallel','',430)
box(140,370,150,48,'Prepare draft',['tidy the text'])
box(390,325,190,40,'Grammar agent',[],None,13,365); pill(480,325,'LLM')
box(390,372,190,40,'Style agent',[],None,13,365); pill(480,372,'LLM')
box(390,419,190,40,'Fact-check',['(graph 4 below)'],'acc',13)
box(650,370,170,52,'Merge results',['+ tokens, time, cost'])
ar('M140 248V346')
for y in (325,372,419): ar(f'M215 370H250V{y}H295')
for y in (325,372,419): ar(f'M485 {y}H525V370H565')
# 4 eval harness
cont(800,270,460,180,'5  Exam harness (Phases 2 to 4)','')
for i,l in enumerate(['6 exams: search, checker (normal + oracle), claim extraction,','end to end, grammar, claim loop (confidence, retries)','→ scorecards (JSON + readable), compared to a saved baseline','→ ablation tables: which part helps, at what cost','CI on every PR to main: search exam on 50 fixed claims']):
    t(820,318+i*22,l,'start',12.5,ink if i in (0,1) else quiet)
ar('M960 248V270')
# 5 fact-check graph
cont(40,466,1220,354,'4  Fact-check graph: the core','',330)
ar('M470 248V258H780V458H160V511')
t(790,300,'',)
o.append("<path d='M390 439V458' fill='none' stroke='#8c959f' stroke-width='1.5'/>")
box(160,535,190,44,'Extract claims',['fast model, atomic facts'],'acc'); pill(250,500,'LLM · fast')
box(1135,535,190,44,'Collect results',['back to Merge / API'],'acc')
o.append(f"<rect x='60' y='575' width='1180' height='230' rx='10' fill='none' stroke='{acc}' stroke-dasharray='4 4'/>")
t(260,592,'Check one claim  (one copy per claim, all in parallel)','start',12.5,ink,600)
ry=660
box(150,ry,160,70,'Retrieve',['word search + reranker','top 5 papers'],'acc'); pill(262,612,'small model','#6e7781')
box(340,ry,170,70,'Assemble context',['best sentences','within a size budget'],'acc'); pill(420,612,'small model','#6e7781')
box(525,ry,160,70,'Verify',['strong model: label,','citations, confidence'],'acc'); pill(600,612,'LLM · strong')
box(710,ry,170,70,'Self-check',['fast model: do the quotes','prove the verdict?'],'acc'); pill(790,612,'LLM · fast')
dx=880
o.append(f"<polygon points='{dx-68},{ry} {dx},{ry-44} {dx+68},{ry} {dx},{ry+44}' fill='{accf}' stroke='{acc}' stroke-width='2'/>")
t(dx,ry+4,'Proof holds?','middle',13,ink,600)
box(1135,ry,190,76,'Final gate',['low confidence or failed','proof → can’t tell +','Needs review'],'acc')
box(525,768,290,48,'Rewrite query',['2 new searches, merged with RRF'],'acc'); pill(665,731,'LLM · fast')
ar('M160 557V625'); ar('M230 660H255'); ar('M425 660H445'); ar('M605 660H625'); ar('M795 660H812'); ar(f'M{dx+68} 660H1038')
t(993,638,'yes, or','middle'); t(993,652,'retry used','middle')
ar(f'M{dx} {ry+44}V768H670'); t(dx+10,740,'no, 1 retry left')
ar('M380 768H150V695'); t(160,745,'search again')
ar('M1135 622V557')
# 6 foundation
t(30,858,'6  SHARED FOUNDATION','start',12,ink,600)
box(185,925,310,90,'LLM layer',['default: local Ollama qwen3 8B fast / 14B strong','or Claude Haiku fast / Sonnet strong','structured JSON answers, retries, cost tracking'],'org')
box(510,925,300,90,'SciFact library',['5,183 scientific paper abstracts','BM25 word index in memory','numbered sentences → exact quotes'],'org')
box(830,925,300,90,'Local models on CPU',['MiniLM reranker (papers and sentences)','bge-small + Qdrant: optional','meaning / hybrid search modes'],'org')
box(1130,925,260,90,'LangSmith (opt-in)',['traces every step with','full inputs and outputs','for debugging'],'org')
t(30,1000,'How to read it: you paste a draft (1) → the API (2) runs the review graph (3) → grammar, style and the fact-checker (4) work in parallel →','start',12.5)
t(30,1020,'each claim is searched, read, self-checked and possibly retried once → results are merged and shown with quotes and flags.','start',12.5)
t(30,1046,'Still open: the paid dev-100 measurement of the Phase 4 loop, so the confidence threshold and new baseline are not set yet.','start',12.5,org,600)
svg=f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W} {H}' width='{W}' height='{H}' font-family='-apple-system,Segoe UI,Helvetica,Arial,sans-serif'><defs><marker id='a' viewBox='0 0 10 10' refX='9' refY='5' markerWidth='7' markerHeight='7' orient='auto-start-reverse'><path d='M0 0L10 5L0 10z' fill='{edge}'/></marker></defs><rect width='100%' height='100%' fill='#fff'/>"+''.join(o)+"</svg>"
open('sys.html','w').write(f"<html><body style='margin:0'>{svg}</body></html>")

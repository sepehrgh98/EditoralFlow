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

W,H=1300,920
t(30,38,'Phase 5: a review becomes a saved job that pauses for the editor, and only the editor finishes it','start',20,ink,600)
t(30,66,'Blue = new or changed in Phase 5. Every step of the graph is saved to Postgres.','start',13)
pill(1010,62,'LLM'); t(1018,66,'= LLM call','start',13); pill(1180,62,'human','#bc4c00'); t(1188,66,'= the editor','start',13)
t(30,108,'1  THE JOB: what the writer and the editor see','start',12,ink,600)
box(110,150,150,40,'Queued',[],None,13)
box(290,150,150,40,'Running',[],None,13)
box(500,150,210,40,'Waiting for editor',[],'acc',13)
box(760,150,150,40,'Approved',[],None,13)
box(760,208,150,40,'Rejected',[],None,13)
box(500,225,150,36,'Revising',[],'acc',13)
ar('M185 150H213'); ar('M365 150H393'); ar('M605 150H683'); t(644,142,'approve','middle')
ar('M605 150H650V208H683'); t(644,222,'reject','middle')
ar('M500 170V205'); t(508,192,'send back')
ar('M425 225H290V172')
t(880,146,'Any state can end in Failed if a step','start',12.5); t(880,164,'keeps failing after its retries.','start',12.5)
cont(30,270,1240,430,'2  The editorial graph (LangGraph, checkpointed in Postgres, one run per review ID)','')
cy=430
box(120,cy,150,52,'Prepare draft',['version N'])
def helper(y,name,sub,kind=None):
    box(360,y,200,52 if sub else 44,name,[sub] if sub else [],kind,13,335)
    pill(455,y-12 if sub else y,'LLM')
helper(360,'Grammar','')
helper(430,'Style guide','house rules, cites rule IDs','acc')
helper(500,'Fact-check','Phase 4 claim loop')
for y in (360,430,500): ar(f'M195 430H228V{y}H258')
for y in (360,430,500): ar(f'M462 {y}H492V430H520')
box(620,cy,190,64,'Editor-in-chief',['summary + to-do list','for the editor'],'acc',14,600); pill(710,cy-20,'LLM')
ar('M715 430H750')
dx=850
o.append(f"<polygon points='{dx-95},{cy} {dx},{cy-58} {dx+95},{cy} {dx},{cy+58}' fill='{orgf}' stroke='{org}' stroke-width='2'/>")
t(dx,cy-4,'PAUSE','middle',13,ink,700); t(dx,cy+13,'editor decides','middle',12,ink)
pill(890,358,'human','#bc4c00')
box(1130,370,190,44,'Approved',['final version saved'],None,13)
box(1130,460,190,44,'Rejected',['reason saved'],None,13)
ar(f'M{dx+95} 430H995V370H1033'); t(990,362,'approve','end')
ar('M995 430V460H1033'); t(990,478,'reject','end')
box(560,610,320,64,'Revise',['rewrite only the flagged sentences','with the editor’s notes → version N+1'],'acc',14,520); pill(712,590,'LLM')
ar(f'M{dx} {cy+58}V610H722'); t(dx+8,560,'send back + notes')
ar('M398 610H120V458'); t(130,560,'review again')
t(130,577,'(max 3 rounds)')
t(980,540,'The editor’s decision:','start',12.5,ink,600)
for i,l in enumerate(['• approve, optionally overriding any','  verdict with a reason','• send back with notes','• reject with a reason']):
    t(980,560+i*18,l,'start',12.5)
t(56,680,'Each step retries on its own (RetryPolicy). If a helper still fails, the review continues and that section shows "failed" instead of the whole review failing.','start',12.5)
t(30,740,'3  WHY IT SURVIVES A CRASH','start',12,ink,600)
for i,l in enumerate(['Every step writes the graph state to Postgres (LangGraph checkpointer), keyed by the review ID.','At the PAUSE the run simply stops. Nothing waits in memory, so it can wait for days.','On restart, the worker finds jobs still marked Running and continues them from their last saved step.','The editor’s decision resumes the same run (Command(resume=decision)), not a new one.']):
    t(30,768+i*22,'•  '+l,'start',13,ink if i==0 else quiet)
t(30,870,'The writer’s draft is never changed silently: the AI only rewrites on “send back”, every version is kept, every decision is logged.','start',13,org,600)

svg=f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W} {H}' width='{W}' height='{H}' font-family='-apple-system,Segoe UI,Helvetica,Arial,sans-serif'><defs><marker id='a' viewBox='0 0 10 10' refX='9' refY='5' markerWidth='7' markerHeight='7' orient='auto-start-reverse'><path d='M0 0L10 5L0 10z' fill='{edge}'/></marker></defs><rect width='100%' height='100%' fill='#fff'/>"+''.join(o)+"</svg>"
open('p5.html','w').write(f"<html><body style='margin:0'>{svg}</body></html>")

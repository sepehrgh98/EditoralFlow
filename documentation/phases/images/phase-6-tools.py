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


W,H=1300,800
t(30,38,'Phase 6: one set of tools, used by outside AI apps (MCP) and by our own editor’s assistant','start',20,ink,600)
t(30,64,'Blue = new in Phase 6. The AI can read, search, check and suggest. Only the human editor can approve, override or reject.','start',13)
pill(1010,90,'LLM'); t(1018,94,'= LLM call','start',13); pill(1180,90,'human','#bc4c00'); t(1188,94,'= the editor','start',13)
box(220,150,300,64,'Outside AI apps',['Claude Desktop, Claude Code, Cursor,','any MCP client'])
box(1080,150,300,64,'Editor in the browser',['saved review page','+ assistant chat panel'])
pill(1220,118,'human','#bc4c00')
box(220,290,300,96,'MCP server',['official MCP Python SDK','/mcp over HTTP, plus stdio','read-only unless write is switched on'],'acc')
box(1080,290,300,96,'Editor’s assistant',['tool-using agent: the LLM picks tools','max 5 tool calls per question','answers must cite real sentences'],'acc')
pill(1220,232,'LLM · strong')
ar('M220 182V240'); ar('M1080 182V240')
# tools box
o.append(f"<rect x='450' y='200' width='400' height='230' rx='10' fill='{accf}' stroke='{acc}' stroke-width='2'/>")
t(650,228,'One tools layer','middle',15,ink,600)
t(650,246,'Python functions with Pydantic inputs and outputs','middle',12)
t(470,276,'Read','start',12.5,ink,600)
for i,l in enumerate(['search_sources · find papers for a query','get_paper · numbered sentences of a paper','check_claims · fact-check a text (Phase 4 loop)','get_review / list_reviews · saved review results','lookup_style_rule · house style rules']):
    t(470,298+i*20,l,'start',12.5)
t(470,410,'Write (off by default):','start',12.5,ink,600); t(625,410,'create_review','start',12.5)
ar('M370 290H448'); ar('M930 290H852')
t(409,280,'calls','middle'); t(891,280,'calls','middle')
# barrier
box(1080,470,300,70,'Approve / Override / Reject',['buttons for the human editor only:','no tool exists for them'],'org')
ar('M1230 150H1262V470H1232')
# existing
cont(30,560,1240,150,'Existing EditoralFlow (Phases 1 to 5), unchanged','')
box(200,640,260,56,'Fact-check graph',['claim loop with self-check'])
box(500,640,260,56,'Search + paper library',['BM25 + reranker, 5,183 papers'])
box(800,640,260,56,'Saved reviews',['Postgres jobs, versions, decisions'])
box(1100,640,240,56,'House style guide',['numbered rules'])
ar('M650 432V545')
ar('M1080 507V545')
t(30,745,'Same tools, two users: outside AI apps reach them through MCP; our assistant calls them directly. Both get the same answers with the same exact quotes.','start',13)
t(30,770,'Everything returned by a tool is treated as data, never as instructions (drafts and papers could contain prompt injection).','start',13,org,600)

svg=f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {W} {H}' width='{W}' height='{H}' font-family='-apple-system,Segoe UI,Helvetica,Arial,sans-serif'><defs><marker id='a' viewBox='0 0 10 10' refX='9' refY='5' markerWidth='7' markerHeight='7' orient='auto-start-reverse'><path d='M0 0L10 5L0 10z' fill='{edge}'/></marker></defs><rect width='100%' height='100%' fill='#fff'/>"+''.join(o)+"</svg>"
open('p6.html','w').write(f"<html><body style='margin:0'>{svg}</body></html>")

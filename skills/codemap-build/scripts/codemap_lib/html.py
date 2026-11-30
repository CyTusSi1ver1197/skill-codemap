"""Offline graph.html viewer (F4-S01). Self-contained: inline CSS and JS, no network.

Note: this module is named html; inside the package it shadows nothing we use.
"""
import json
import re

from . import safe_io

_CTRL = re.compile("[\x00-\x1f\x7f-\x9f  ]")


def _s(v, cap=200):
    """Sanitise a graph-derived string: no control chars, capped, no URL scheme."""
    if v is None:
        return ""
    return _CTRL.sub(" ", str(v)).replace("://", ":/ /")[:cap]


def build_data(graph, node_limit):
    nodes = sorted(graph.get("nodes") or [], key=lambda n: str(n.get("id")))
    index = {n["id"]: i for i, n in enumerate(nodes)}
    edges, deg = [], [0] * len(nodes)
    for e in sorted(graph.get("edges") or [],
                    key=lambda e: (str(e.get("src")), str(e.get("dst")), str(e.get("type")))):
        a, b = index.get(e.get("src")), index.get(e.get("dst"))
        if a is None or b is None:
            continue
        deg[a] += 1
        deg[b] += 1
        edges.append([a, b, _s(e.get("type"), 40), _s(e.get("confidence"), 20)])
    out_nodes = []
    for i, n in enumerate(nodes):
        c = n.get("community")
        out_nodes.append([
            _s(n.get("id")), _s(n.get("kind"), 40), _s(n.get("name")), _s(n.get("file")),
            n.get("line_start") if isinstance(n.get("line_start"), int) else None,
            n.get("line_end") if isinstance(n.get("line_end"), int) else None,
            _s(n.get("service")), _s(n.get("layer")),
            c if isinstance(c, int) else -1, deg[i], _s(n.get("summary"))])
    comms = []
    for c in sorted(graph.get("communities") or [], key=lambda c: c.get("id", 0)):
        comms.append([c.get("id"), _s(c.get("label")), c.get("size") if isinstance(c.get("size"), int) else 0,
                      _s(c.get("service")), _s(c.get("layer")),
                      [_s(h) for h in (c.get("hubs") or [])[:10]], _s(c.get("summary"))])
    return {"nodes": out_nodes, "edges": edges, "communities": comms,
            "nodeLimit": node_limit, "allEnabled": len(out_nodes) <= node_limit}


def write_html(root, graph, node_limit=5000):
    data = json.dumps(build_data(graph, node_limit), ensure_ascii=False, separators=(",", ":"))
    data = data.replace("</", "<\\/").replace("<!--", "<\\!--")
    safe_io.write_text(root, "graph.html", TEMPLATE.replace("__DATA__", data))
    return "graph.html"


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Codemap graph</title>
<style>
html,body{margin:0;height:100%;font:13px system-ui,sans-serif;background:#fafafa;color:#222}
#app{display:flex;height:100%}
#left{width:250px;padding:8px;overflow:auto;border-right:1px solid #ccc;box-sizing:border-box}
#right{width:300px;padding:8px;overflow:auto;border-left:1px solid #ccc;box-sizing:border-box}
#main{flex:1;position:relative;min-width:0}
canvas{width:100%;height:100%;display:block}
#note{position:absolute;left:8px;top:8px;background:#ffffffcc;padding:2px 6px;border-radius:4px}
h4{margin:10px 0 4px}label{display:block}
#search{width:100%;box-sizing:border-box}
#results div,#nbrs div{cursor:pointer;padding:1px 0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#results div:hover,#nbrs div:hover{background:#e8e8e8}
.sw{display:inline-block;width:10px;height:10px;margin-right:4px}
button{margin:2px 2px 2px 0}
@media (prefers-color-scheme:dark){html,body{background:#1e1e1e;color:#ddd}#left,#right{border-color:#444}#note{background:#1e1e1ecc}#results div:hover,#nbrs div:hover{background:#333}}
</style></head><body>
<div id="app">
<div id="left">
<div><button id="back">Back</button><button id="all">All</button></div>
<input id="search" type="search" placeholder="Search name or file">
<div id="results"></div>
<h4>Service</h4><div id="f-service"></div>
<h4>Layer</h4><div id="f-layer"></div>
<h4>Edge type</h4><div id="f-type"></div>
<h4>Confidence</h4><div id="f-conf"></div>
<h4>Legend</h4><div id="legend"></div>
</div>
<div id="main"><canvas id="cv"></canvas><div id="note"></div></div>
<div id="right"><div id="panel">Click a node.</div></div>
</div>
<script type="application/json" id="codemap-data">__DATA__</script>
<script>
(function(){
'use strict';
var D=JSON.parse(document.getElementById('codemap-data').textContent);
var N=D.nodes,E=D.edges,C=D.communities;
// node: 0 id,1 kind,2 name,3 file,4 start,5 end,6 service,7 layer,8 community,9 degree,10 summary
var LAYERS=['Domain','Application','Infrastructure','Api','Web'];
var COLORS=['#4e79a7','#f28e2b','#59a14f','#e15759','#b07aa1'],GREY='#999999';
function layerColor(l){var i=LAYERS.indexOf(l);return i<0?GREY:COLORS[i];}
function layerIdx(l){var i=LAYERS.indexOf(l);return i<0?LAYERS.length:i;}
function $(id){return document.getElementById(id);}
function clear(el){while(el.firstChild){el.removeChild(el.firstChild);}}
function mk(tag,text,parent){var e=document.createElement(tag);if(text!==undefined&&text!==null){e.textContent=text;}if(parent){parent.appendChild(e);}return e;}
function mulberry32(a){return function(){a|=0;a=a+0x6D2B79F5|0;var t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296;};}

var commById={};C.forEach(function(c){commById[c[0]]=c;});
var outE=N.map(function(){return[];}),inE=N.map(function(){return[];});
E.forEach(function(e,i){outE[e[0]].push(i);inE[e[1]].push(i);});

// ---- filters
var filt={service:{},layer:{},type:{},conf:{}};
function uniq(arr){var o={};arr.forEach(function(x){o[x]=1;});return Object.keys(o).sort();}
function buildFilter(boxId,key,values,defOff){
  var box=$(boxId);values.forEach(function(v){
    filt[key][v]=!(defOff&&defOff.indexOf(v)>=0);
    var l=mk('label',null,box),cb=mk('input',null,l);cb.type='checkbox';cb.checked=filt[key][v];
    cb.addEventListener('change',function(){filt[key][v]=cb.checked;rebuild();});
    mk('span',' '+(v||'(none)'),l);
  });
}
buildFilter('f-service','service',uniq(N.map(function(n){return n[6];})));
buildFilter('f-layer','layer',uniq(N.map(function(n){return n[7];})));
buildFilter('f-type','type',uniq(E.map(function(e){return e[2];})));
buildFilter('f-conf','conf',uniq(E.map(function(e){return e[3];})),['AMBIGUOUS']);
(function(){var lg=$('legend');LAYERS.concat(['other']).forEach(function(l,i){var d=mk('div',null,lg),s=mk('span',null,d);s.className='sw';s.style.background=i<LAYERS.length?COLORS[i]:GREY;mk('span',l,d);});})();
function nodeOk(n){return filt.service[n[6]]!==false&&filt.layer[n[7]]!==false;}
function edgeOk(e){return filt.type[e[2]]!==false&&filt.conf[e[3]]!==false;}

// ---- state
var st={view:'overview',comm:-1,sel:-1,hover:-1};
var V=[],G=[],tf={k:1,x:0,y:0},iter=0,adj=[];
var cv=$('cv'),ctx=cv.getContext('2d'),dpr=window.devicePixelRatio||1,W=1,H=1;

function addEdge(map,a,b,w){var k=a+'>'+b;if(map[k]){map[k].w+=w;}else{map[k]={a:a,b:b,w:w};}}

function rebuild(){
  var note='';V=[];G=[];var map={},em={};
  if(st.view==='overview'){
    C.forEach(function(c){
      if((c[3]&&filt.service[c[3]]===false)||(c[4]&&filt.layer[c[4]]===false)){return;}
      em[c[0]]=V.length;V.push({id:c[0],kind:'c',label:c[1],r:6+Math.sqrt(c[2])*3,col:layerColor(c[4]),fade:false,layer:c[4]});
    });
    E.forEach(function(e){
      if(!edgeOk(e)){return;}
      var a=N[e[0]][8],b=N[e[1]][8];
      if(a===b||em[a]===undefined||em[b]===undefined){return;}
      addEdge(map,Math.min(em[a],em[b]),Math.max(em[a],em[b]),1);
    });
    note='Overview: '+V.length+' communities. Click one to drill down.';
  }else{
    var cand=[],inC={};
    N.forEach(function(n,i){if((st.view==='all'||n[8]===st.comm)&&nodeOk(n)){cand.push(i);inC[i]=1;}});
    var extra=[];
    if(st.view==='comm'){
      var seen={};
      cand.forEach(function(i){outE[i].concat(inE[i]).forEach(function(ei){
        var e=E[ei];if(!edgeOk(e)){return;}var o=e[0]===i?e[1]:e[0];
        if(!inC[o]&&!seen[o]&&nodeOk(N[o])){seen[o]=1;extra.push(o);}
      });});
    }
    var byDeg=function(a,b){return N[b][9]-N[a][9]||a-b;};
    var all=cand.map(function(i){return{i:i,f:false};}).concat(extra.map(function(i){return{i:i,f:true};}));
    all.sort(function(a,b){return byDeg(a.i,b.i);});
    var total=all.length;
    if(st.view==='comm'&&all.length>800){all=all.slice(0,800);note='Showing top 800 of '+total+' nodes by degree. ';}
    all.forEach(function(o){em[o.i]=V.length;var n=N[o.i];V.push({id:o.i,kind:'n',label:n[2],r:3+Math.min(6,Math.sqrt(n[9])),col:layerColor(n[7]),fade:o.f,layer:n[7]});});
    E.forEach(function(e){
      if(!edgeOk(e)){return;}var a=em[e[0]],b=em[e[1]];
      if(a===undefined||b===undefined){return;}
      addEdge(map,a,b,1);
    });
    note+=(st.view==='all'?'All nodes: ':'Community '+st.comm+': ')+V.length+' shown. Faded = outside neighbours.';
  }
  G=Object.keys(map).sort().map(function(k){return map[k];});
  adj=V.map(function(){return{};});G.forEach(function(g){adj[g.a][g.b]=1;adj[g.b][g.a]=1;});
  $('note').textContent=note;$('back').disabled=st.view==='overview';
  $('all').disabled=!D.allEnabled||st.view==='all';
  initLayout();
}

// ---- layout (seeded, <=300 iterations, chunked by requestAnimationFrame)
function initLayout(){
  var rnd=mulberry32(1);iter=0;
  V.forEach(function(v){
    var ring=layerIdx(v.layer)+1,a=rnd()*Math.PI*2,rad=ring*60+rnd()*20;
    v.x=Math.cos(a)*rad;v.y=Math.sin(a)*rad;v.vx=0;v.vy=0;
  });
  tick();
}
function step(){
  var cell=80,grid={},n=V.length,i,j;
  for(i=0;i<n;i++){var v=V[i],k=Math.floor(v.x/cell)*100003+Math.floor(v.y/cell);(grid[k]=grid[k]||[]).push(i);}
  for(i=0;i<n;i++){
    var a=V[i],cx=Math.floor(a.x/cell),cy=Math.floor(a.y/cell);
    for(var dx=-1;dx<=1;dx++){for(var dy=-1;dy<=1;dy++){
      var b=grid[(cx+dx)*100003+cy+dy];if(!b){continue;}
      for(var q=0;q<b.length;q++){
        j=b[q];if(j<=i){continue;}
        var o=V[j],ex=a.x-o.x,ey=a.y-o.y,d2=ex*ex+ey*ey+0.01;
        if(d2>cell*cell*4){continue;}
        var f=600/d2,d=Math.sqrt(d2);ex=ex/d*f;ey=ey/d*f;
        a.vx+=ex;a.vy+=ey;o.vx-=ex;o.vy-=ey;
      }
    }}
  }
  G.forEach(function(g){
    var a=V[g.a],b=V[g.b],ex=b.x-a.x,ey=b.y-a.y,d=Math.sqrt(ex*ex+ey*ey)+0.01,L=(a.kind==='c'?110:45),f=(d-L)*0.02;
    ex=ex/d*f;ey=ey/d*f;a.vx+=ex;a.vy+=ey;b.vx-=ex;b.vy-=ey;
  });
  for(i=0;i<n;i++){var p=V[i];p.vx-=p.x*0.01;p.vy-=p.y*0.01;p.vx*=0.8;p.vy*=0.8;
    var m=Math.sqrt(p.vx*p.vx+p.vy*p.vy);if(m>20){p.vx*=20/m;p.vy*=20/m;}p.x+=p.vx;p.y+=p.vy;}
}
var gen=0;
function tick(){
  var my=++gen;
  (function chunk(){
    if(my!==gen){return;}
    for(var s=0;s<10&&iter<300;s++){step();iter++;}
    if(iter<=10||iter>=300){fit();}
    draw();
    if(iter<300){requestAnimationFrame(chunk);}
  })();
}
function fit(){
  if(!V.length){return;}
  var x0=1e9,y0=1e9,x1=-1e9,y1=-1e9;
  V.forEach(function(v){x0=Math.min(x0,v.x-v.r);y0=Math.min(y0,v.y-v.r);x1=Math.max(x1,v.x+v.r);y1=Math.max(y1,v.y+v.r);});
  var k=Math.min(W/(x1-x0+40),H/(y1-y0+40));if(!isFinite(k)||k<=0){k=1;}
  tf.k=Math.min(k,3);tf.x=W/2-(x0+x1)/2*tf.k;tf.y=H/2-(y0+y1)/2*tf.k;
}

// ---- render
function draw(){
  ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,W,H);
  ctx.setTransform(dpr*tf.k,0,0,dpr*tf.k,dpr*tf.x,dpr*tf.y);
  var focus=st.hover>=0?st.hover:st.sel>=0?st.vIdx(st.sel):-1;
  G.forEach(function(g){
    var a=V[g.a],b=V[g.b],hot=focus>=0&&(g.a===focus||g.b===focus);
    ctx.globalAlpha=hot?0.9:(a.fade||b.fade?0.1:0.3);ctx.strokeStyle=hot?'#d62728':'#888888';
    ctx.lineWidth=(hot?1.5:Math.min(4,0.5+Math.log(1+g.w)))/tf.k;
    ctx.beginPath();ctx.moveTo(a.x,a.y);ctx.lineTo(b.x,b.y);ctx.stroke();
  });
  V.forEach(function(v,i){
    var hot=focus===i||(focus>=0&&adj[focus][i]);
    ctx.globalAlpha=v.fade&&!hot?0.25:(focus>=0&&!hot?0.35:1);ctx.fillStyle=v.col;
    ctx.beginPath();ctx.arc(v.x,v.y,v.r,0,Math.PI*2);ctx.fill();
    if(v.kind==='n'&&st.sel===v.id){ctx.strokeStyle='#000000';ctx.lineWidth=2/tf.k;ctx.stroke();}
    if(v.kind==='c'||hot||tf.k>2){
      ctx.globalAlpha=1;ctx.fillStyle=getComputedStyle(document.body).color;ctx.font=(11/tf.k)+'px sans-serif';
      ctx.fillText(v.label.slice(0,40),v.x+v.r+2/tf.k,v.y+3/tf.k);
    }
  });
  ctx.globalAlpha=1;
}
st.vIdx=function(id){for(var i=0;i<V.length;i++){if(V[i].kind==='n'&&V[i].id===id){return i;}}return -1;};
function resize(){
  var r=cv.parentNode.getBoundingClientRect();W=Math.max(1,r.width);H=Math.max(1,r.height);
  cv.width=Math.round(W*dpr);cv.height=Math.round(H*dpr);fit();draw();
}
window.addEventListener('resize',resize);

// ---- interaction
function toWorld(ev){var r=cv.getBoundingClientRect();return{x:(ev.clientX-r.left-tf.x)/tf.k,y:(ev.clientY-r.top-tf.y)/tf.k};}
function hit(ev){
  var p=toWorld(ev),best=-1,bd=1e18;
  V.forEach(function(v,i){var dx=v.x-p.x,dy=v.y-p.y,d=dx*dx+dy*dy,r=Math.max(v.r,6/tf.k);if(d<r*r&&d<bd){bd=d;best=i;}});
  return best;
}
var drag=null,moved=false;
cv.addEventListener('mousedown',function(ev){drag={x:ev.clientX,y:ev.clientY,tx:tf.x,ty:tf.y};moved=false;});
window.addEventListener('mouseup',function(){drag=null;});
cv.addEventListener('mousemove',function(ev){
  if(drag){var dx=ev.clientX-drag.x,dy=ev.clientY-drag.y;if(Math.abs(dx)+Math.abs(dy)>3){moved=true;}tf.x=drag.tx+dx;tf.y=drag.ty+dy;draw();return;}
  var h=hit(ev);if(h!==st.hover){st.hover=h;draw();}
});
cv.addEventListener('wheel',function(ev){
  ev.preventDefault();var r=cv.getBoundingClientRect(),mx=ev.clientX-r.left,my=ev.clientY-r.top;
  var f=ev.deltaY<0?1.15:1/1.15,k=Math.max(0.05,Math.min(40,tf.k*f));
  tf.x=mx-(mx-tf.x)*k/tf.k;tf.y=my-(my-tf.y)*k/tf.k;tf.k=k;draw();
},{passive:false});
cv.addEventListener('click',function(ev){
  if(moved){return;}var h=hit(ev);if(h<0){return;}var v=V[h];
  if(v.kind==='c'){openCommunity(v.id);}else{select(v.id);}
});
function openCommunity(id){st.view='comm';st.comm=id;st.sel=-1;st.hover=-1;rebuild();showComm(id);}
$('back').addEventListener('click',function(){st.view='overview';st.comm=-1;st.sel=-1;st.hover=-1;$('panel').textContent='Click a node.';rebuild();});
$('all').addEventListener('click',function(){if(!D.allEnabled){return;}st.view='all';st.sel=-1;st.hover=-1;rebuild();});

// ---- search
$('search').addEventListener('input',function(){
  var q=$('search').value.trim().toLowerCase(),box=$('results');clear(box);if(!q){return;}
  var c=0;
  for(var i=0;i<N.length&&c<50;i++){
    var n=N[i];if(n[2].toLowerCase().indexOf(q)<0&&n[3].toLowerCase().indexOf(q)<0){continue;}
    c++;(function(idx){var d=mk('div',N[idx][2]+'  '+N[idx][3],box);d.title=N[idx][0];d.addEventListener('click',function(){gotoNode(idx);});})(i);
  }
  if(!c){mk('div','No matches',box);}
});
function gotoNode(idx){
  var cm=N[idx][8];
  if(st.view==='all'){st.sel=idx;}else if(cm>=0){st.view='comm';st.comm=cm;st.sel=idx;rebuild();}
  select(idx);
  var vi=st.vIdx(idx);if(vi>=0){var v=V[vi];tf.k=Math.max(tf.k,1.5);tf.x=W/2-v.x*tf.k;tf.y=H/2-v.y*tf.k;draw();}
}

// ---- side panel (createElement + textContent only)
function row(p,k,v){var d=mk('div',null,p);mk('b',k+': ',d);mk('span',v,d);}
function showComm(id){
  var c=commById[id],p=$('panel');clear(p);if(!c){return;}
  mk('h4',c[1],p);row(p,'Size',String(c[2]));row(p,'Service',c[3]);row(p,'Layer',c[4]);row(p,'Summary',c[6]);
  mk('h4','Hubs',p);c[5].forEach(function(h){mk('div',h,p);});
}
function edgeList(p,title,list,useDst){
  mk('h4',title+' ('+list.length+')',p);var box=mk('div',null,p);box.id='nbrs';
  list.slice(0,20).forEach(function(ei){
    var e=E[ei],o=useDst?e[1]:e[0],d=mk('div',e[2]+' '+(e[3]==='EXTRACTED'?'':'['+e[3]+'] ')+N[o][2],box);d.title=N[o][0];
    d.addEventListener('click',function(){gotoNode(o);});
  });
  if(list.length>20){mk('div','... '+(list.length-20)+' more',p);}
}
function select(idx){
  st.sel=idx;var n=N[idx],p=$('panel');clear(p);
  mk('h4',n[2],p);row(p,'Kind',n[1]);
  var loc=n[3]?n[3]+(n[4]!==null?':'+n[4]+(n[5]!==null?'-'+n[5]:''):''):'';
  var d=mk('div',null,p);mk('b','Location: ',d);mk('span',loc,d);
  if(loc&&navigator.clipboard){var b=mk('button','Copy',d);b.addEventListener('click',function(){navigator.clipboard.writeText(loc);});}
  row(p,'Service',n[6]);row(p,'Layer',n[7]);row(p,'Degree',String(n[9]));row(p,'Summary',n[10]);
  edgeList(p,'Outgoing',outE[idx],true);edgeList(p,'Incoming',inE[idx],false);
  draw();
}

resize();rebuild();
})();
</script>
</body></html>
"""

'use strict';
// Bounded, read-only projection of owned records. Interaction changes the view only.
(()=>{
  // Deterministic lookup over the exact visible, authorized graph; this is a source trace, not model reasoning.
  function lookup(data, input, resident=''){
    const normalize=v=>String(v||'').toLowerCase().replace(/[\s，。！？、,.!?]/g,'');
    const query=normalize(input), nodes=data?.nodes||[], links=data?.edges||[], byId=new Map(nodes.map(n=>[n.id,n]));
    if(!query||query.length>300)return {steps:[],node_ids:[],edge_ids:[],matches:[]};
    const ranked=[];
    for(const n of nodes.filter(n=>n.type==='scene'&&n.enabled!==false&&(!resident||n.resident===resident))){
      const phrases=links.filter(e=>e.source===n.id||e.target===n.id).map(e=>byId.get(e.source===n.id?e.target:e.source)).filter(n=>n?.type==='phrase');
      const terms=[n.spec?.name,n.spec?.trigger,...phrases.map(p=>p.label)].filter(v=>normalize(v).length>=2);
      const hit=terms.filter(v=>query.includes(normalize(v)));
      if(hit.length)ranked.push({node:n,hit,score:Math.max(...hit.map(v=>normalize(v).length))});
    }
    ranked.sort((a,b)=>b.score-a.score||a.node.id.localeCompare(b.node.id));
    const matches=ranked.filter(v=>v.score===ranked[0]?.score).slice(0,3), steps=[], ids=new Set(), edgeIds=new Set();
    const add=(label,ns,es=[])=>{ns.forEach(n=>ids.add(n.id));es.forEach(e=>edgeIds.add(e.id));steps.push({label,node_ids:ns.map(n=>n.id),edge_ids:es.map(e=>e.id)});};
    if(!matches.length){add('未找到已启用场景的名称或表达匹配；没有补造检索路径。',[]);return {steps,node_ids:[],edge_ids:[],matches:[]};}
    for(const match of matches){
      const n=match.node, ownership=links.filter(e=>e.target===n.id&&byId.get(e.source)?.type==='user');
      if(ownership.length)add('起点：'+ownership.map(e=>byId.get(e.source).label).join('、'),ownership.map(e=>byId.get(e.source)));
      add('命中「'+n.label+'」；实际匹配：'+match.hit.join('、')+'（长度得分 '+match.score+'）',[n],ownership);
      for(const [types,label,max] of [[['phrase'],'关联表达',2],[['rule'],'已保存规律（状态以详情为准）',3],[['episode'],'来源经历（最多3条）',3],[['goal','constraint'],'目标与约束',5]]){
        const found=links.filter(e=>(e.source===n.id&&types.includes(byId.get(e.target)?.type))||(e.target===n.id&&types.includes(byId.get(e.source)?.type))).slice(0,max);
        if(found.length)add(label,found.map(e=>byId.get(e.source===n.id?e.target:e.source)),found);
      }
    }
    add(matches.length>1?'存在并列场景，需选择后才能制定计划；此处没有执行动作。':'检索完成；以上为保存关联的查询顺序，尚未授权或执行设备。',[]);
    return {steps,node_ids:[...ids],edge_ids:[...edgeIds],matches:matches.map(m=>m.node.id)};
  }
  window.memoryGraphLookup=lookup;
  const NS='http://www.w3.org/2000/svg';
  const styles={user:['住户','#4970c8'],scene:['场景','#299582'],episode:['经历','#b5852c'],rule:['规律','#8870c5'],relationship:['关系','#c76f9a'],agreement:['共同约定','#c76f9a'],goal:['目标','#5a82c7'],constraint:['约束','#4a9da9'],phrase:['表达','#7a91c7']};
  const ns=(tag,attrs={},text)=>{const n=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,String(v));if(text!==undefined)n.textContent=text;return n;};
  let trace=null, traceStep=-1, traceTimer=null, traceEpoch=0, traceGraph=null;
  let svg=null,graph=null,task=null,mode='layer',expanded=false,filter='all',search='',limit=40,selected='',signature='',canvasHeight=680;
  let visible=[],edges=[],positions=new Map(),elements=new Map(),lines=[],viewport=null,pan={x:0,y:0,k:1},drag=null,suppressClick=false;
  const style=n=>styles[n.type]||['记录','#7a91c7'];
  const allNodes=()=>graph?.nodes||[],allEdges=()=>graph?.edges||[];
  function keys(){const r=new Set((task?.retrieval||[]).filter(x=>x.use!=='EXCLUDED').map(x=>x.source_id));if(task?.memory?.id)r.add(task.memory.id);return r;}
  function matches(n){return(filter==='all'||n.type===filter||(filter==='relationship'&&n.type==='agreement')||(filter==='goal'&&['constraint','phrase'].includes(n.type)))&&(!search||(n.label+' '+(n.detail||'')).toLocaleLowerCase().includes(search));}
  function projection(){
    const nodes=allNodes(),byId=new Map(nodes.map(n=>[n.id,n])),active=keys(),candidates=nodes.filter(matches);
    candidates.sort((a,b)=>Number(active.has(b.source_id)||active.has(b.memory_id))-Number(active.has(a.source_id)||active.has(a.memory_id)));
    const buckets=new Map();
    for(const n of candidates){if(!buckets.has(n.type))buckets.set(n.type,[]);buckets.get(n.type).push(n);}
    for(const[type,items]of buckets){const owners=new Map();for(const n of items){const owner=n.resident||'shared';if(!owners.has(owner))owners.set(owner,[]);owners.get(owner).push(n);}const balanced=[];while([...owners.values()].some(v=>v.length))for(const list of owners.values())if(list.length)balanced.push(list.shift());buckets.set(type,balanced);}
    const ordered=[],schedule=['user','scene','episode','rule','relationship','agreement','goal','constraint','phrase','scene','episode'];
    for(const type of buckets.keys())if(!schedule.includes(type))schedule.push(type);
    while(ordered.length<candidates.length){for(const type of schedule){const bucket=buckets.get(type);if(bucket?.length)ordered.push(bucket.shift());}if(![...buckets.values()].some(v=>v.length))break;}
    const pinned=trace?.node_ids||[];const ids=new Set([...pinned,...ordered.map(n=>n.id)].slice(0,Math.max(limit,pinned.length)));
    if(filter==='all'&&!search)for(const e of allEdges())if(ids.has(e.target)&&!ids.has(e.source)&&byId.has(e.source)&&ids.size<limit)ids.add(e.source);
    if(selected&&byId.has(selected)&&!ids.has(selected)&&matches(byId.get(selected))){if(ids.size>=limit)ids.delete([...ids].at(-1));ids.add(selected);}
    visible=[...ids].map(id=>byId.get(id)).filter(Boolean);edges=allEdges().filter(e=>ids.has(e.source)&&ids.has(e.target));
  }
  function category(n){return n.type==='user'?0:['scene','phrase'].includes(n.type)?1:['goal','constraint'].includes(n.type)?2:['rule','relationship','agreement'].includes(n.type)?3:4;}
  function arrange(){
    if(filter!=='all'||search){
      const columns=Math.min(4,Math.max(1,Math.ceil(Math.sqrt(visible.length)))),rows=Math.ceil(visible.length/columns);
      visible.forEach((n,i)=>{if(!positions.has(n.id))positions.set(n.id,{x:35+(i%columns)*1080/columns,y:20+(Math.floor(i/columns)+.5)*(canvasHeight-60)/Math.max(1,rows)});});return;
    }
    const groups=Array.from({length:5},()=>[]);for(const n of visible)groups[category(n)].push(n);
    if(mode==='layer'){
      const layers=Array.from({length:6},()=>[]);
      for(const n of visible)layers[n.type==='user'?0:['scene','phrase'].includes(n.type)?1:['goal','constraint'].includes(n.type)?2:n.type==='rule'?3:['relationship','agreement'].includes(n.type)?4:5].push(n);
      layers.forEach((g,col)=>g.forEach((n,i)=>{const columns=g.length>14?2:1,rows=Math.ceil(g.length/columns);if(!positions.has(n.id))positions.set(n.id,{x:28+col*180+(columns===2?(i%2)*85:0),y:18+(Math.floor(i/columns)+.5)*(canvasHeight-55)/Math.max(1,rows)});}));
    }
    else{
      const centers=[[95,330],[300,330],[510,145],[510,515],[845,330]];
      groups.forEach((g,col)=>g.forEach((n,i)=>{
        if(positions.has(n.id))return;
        if(col===4){const cols=g.length>12?3:2,rows=Math.ceil(g.length/cols);positions.set(n.id,{x:730+(i%cols)*120,y:(70+(Math.floor(i/cols)+.5)*530/rows)*canvasHeight/680});}
        else{const a=i*2.399963,r=Math.sqrt((i+.6)/Math.max(1,g.length));positions.set(n.id,{x:centers[col][0]+(g.length===1?0:Math.cos(a)*r*105),y:(centers[col][1]+(g.length===1?0:Math.sin(a)*r*120))*canvasHeight/680});}
      }));
    }
  }
  function path(a,b){return'M'+a.x+','+a.y+' C'+((a.x+b.x)/2)+','+a.y+' '+((a.x+b.x)/2)+','+b.y+' '+b.x+','+b.y;}
  function geometry(){for(const[id,n]of elements){const p=positions.get(id);n.setAttribute('transform','translate('+p.x+' '+p.y+')');}for(const[e,n]of lines)n.setAttribute('d',path(positions.get(e.source),positions.get(e.target)));}
  function applyPan(){if(viewport)viewport.setAttribute('transform','translate('+pan.x+' '+pan.y+') scale('+pan.k+')');}
  function point(event){const p=svg.createSVGPoint();p.x=event.clientX;p.y=event.clientY;return p.matrixTransform(svg.getScreenCTM().inverse());}
  function zoom(factor,center={x:540,y:canvasHeight/2}){const k=Math.max(.3,Math.min(4,pan.k*factor));pan.x=center.x-(center.x-pan.x)*k/pan.k;pan.y=center.y-(center.y-pan.y)*k/pan.k;pan.k=k;applyPan();}
  function resetView(){pan={x:0,y:0,k:1};applyPan();}
  function focus(){
    const near=new Set([selected]);for(const e of edges)if(e.source===selected||e.target===selected){near.add(e.source);near.add(e.target);}const active=keys();
    const litNodes=new Set((trace?.steps||[]).slice(0,traceStep+1).flatMap(s=>s.node_ids)),litEdges=new Set((trace?.steps||[]).slice(0,traceStep+1).flatMap(s=>s.edge_ids));
    for(const[id,n]of elements){n.classList.toggle('trace-lit',litNodes.has(id));n.classList.toggle('trace-muted',!!trace&&!litNodes.has(id));const d=visible.find(x=>x.id===id);n.classList.toggle('selected',id===selected);n.classList.toggle('dimmed',!!selected&&!near.has(id));n.classList.toggle('retrieved',active.has(d.source_id)||active.has(d.memory_id));}
    for(const[e,n]of lines){n.classList.toggle('trace-edge',litEdges.has(e.id));n.classList.toggle('trace-muted',!!trace&&!litEdges.has(e.id));n.classList.toggle('focused',!!selected&&(e.source===selected||e.target===selected));n.classList.toggle('dimmed',!!selected&&e.source!==selected&&e.target!==selected);}
  }
  function detail(id){
    const record=allNodes().find(n=>n.id===id);if(!record)return;selected=id;
    document.getElementById('network-selected-type').textContent=style(record)[0]+(record.version?' · 第 '+record.version+' 版':'');
    document.getElementById('network-selected-title').textContent=record.label;
    const content=document.getElementById('network-detail');content.replaceChildren();
    if(record.type==='episode'){
      const source=record.provenance,labels={USER_MESSAGE:'来自对话',SIMULATED_DIALOGUE:'来自模拟对话（虚构）',DERIVED_REQUEST:'来自已确认对话的派生请求',DEVICE_PANEL:'来自设备面板'};
      const add=(tag,text)=>{const n=document.createElement(tag);n.textContent=text;content.append(n);};
      const date=value=>new Date(value*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false})+'（北京时间）';
      add('strong',labels[source?.kind]||'历史任务记录 · 原始来源未留存');
      if(source?.simulated_at)add('p','模拟情境时间：'+date(source.simulated_at));
      if(source?.captured_at)add('p','实际采集时间：'+date(source.captured_at));
      else if(record.recorded_at)add('p','记录更新时间：'+date(record.recorded_at)+'；不代表原始对话时间');
      if(source?.text)add('blockquote',source.text);
      else add('p','原记录未保存对话原文，不补写历史对话。');
      if(source?.simulation_run_id)add('p','模拟批次：'+source.simulation_run_id);
      if(source?.origin_task_id)add('p','承接来源任务：'+source.origin_task_id);
    }
    const text=record.detail||(record.spec?'已保存场景：'+sceneSummary(record.spec):'当前数据来源可见的'+style(record)[0]+'，关联如下。');
    for(const t of text.split('；')){const p=document.createElement('p');p.textContent=t.startsWith('设备：')?'设备：'+(window.cockpit?.deviceLabel(t.slice(3))||t.slice(3)):t;content.append(p);}
    const target=document.getElementById('network-neighbors');target.replaceChildren();const links=allEdges().filter(e=>e.source===id||e.target===id);
    const h=document.createElement('h3');h.textContent='直接关联 · '+links.length;target.append(h);
    for(const e of links.slice(0,12)){
      const n=allNodes().find(n=>n.id===(e.source===id?e.target:e.source));if(!n)continue;
      const b=document.createElement('button');b.textContent=n.label;b.addEventListener('click',()=>{selected=n.id;search='';filter='all';document.getElementById('network-search').value='';document.querySelectorAll('[data-network-filter]').forEach(x=>x.setAttribute('aria-pressed',String(x.dataset.networkFilter==='all')));signature='';draw();detail(n.id);});target.append(b);
    }
    if(links.length>12){const p=document.createElement('p');p.textContent='先显示前12条关联，可通过筛选和搜索继续查看。';target.append(p);}focus();
  }
  function clearDetail(){selected='';document.getElementById('network-selected-type').textContent='来源查看器';document.getElementById('network-selected-title').textContent='点一个节点，看看依据。';document.getElementById('network-detail').textContent='颜色区分记录类型。选择节点后，只突出与它直接相关的连线。';document.getElementById('network-neighbors').replaceChildren();}
  function draw(){
    if(!svg)return;const box=svg.getBoundingClientRect();if(box.width<1||box.height<1)return;
    const height=Math.max(300,Math.min(1100,Math.round(1080*box.height/box.width)));
    if(height!==canvasHeight){canvasHeight=height;positions.clear();}
    const key=JSON.stringify([graph,task?.request_id,task?.status,filter,search,limit,mode,expanded,canvasHeight]);if(key===signature){focus();return;}signature=key;
    projection();arrange();svg.replaceChildren();svg.setAttribute('viewBox','0 0 1080 '+canvasHeight);svg.append(ns('rect',{x:0,y:0,width:1080,height:canvasHeight,class:'network-background'}));
    viewport=ns('g',{class:'network-viewport'});svg.append(viewport);elements=new Map();lines=[];
    for(const e of edges){const target=visible.find(n=>n.id===e.target),line=ns('path',{class:'interactive-memory-edge',fill:'none',stroke:style(target||{})[1],'stroke-width':1.5,'stroke-opacity':.35});line.append(ns('title',{},e.relation));viewport.append(line);lines.push([e,line]);}
    for(const n of visible){
      const dense=mode==='layer'&&category(n)===4&&visible.filter(x=>category(x)===4).length>10;
      const[label,color]=style(n),g=ns('g',{class:'interactive-memory-node','data-node':n.id,tabindex:0,role:'button','aria-label':label+'：'+n.label});
      const layered=mode==='layer',short=layered?10:14;
      g.append(ns('circle',{r:23,fill:color,'fill-opacity':.10,class:'node-halo'}),ns('circle',{r:n.type==='user'?13:10,fill:color,'fill-opacity':.92,stroke:color,'stroke-width':1.5}),ns('text',{x:layered?19:0,y:layered?3:dense?29:34,'text-anchor':layered?'start':'middle',class:'interactive-node-label'},n.label.length>short?n.label.slice(0,short-1)+'…':n.label),ns('text',{x:layered?19:0,y:layered?20:49,'text-anchor':layered?'start':'middle',class:'interactive-node-type'},dense?'':label),ns('title',{},n.label+' · '+label));
      g.addEventListener('click',()=>{if(!suppressClick)detail(n.id);});g.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();detail(n.id);}if(['ArrowUp','ArrowDown','ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();const p=positions.get(n.id);p.x+=e.key==='ArrowRight'?15:e.key==='ArrowLeft'?-15:0;p.y+=e.key==='ArrowDown'?15:e.key==='ArrowUp'?-15:0;geometry();}});
      viewport.append(g);elements.set(n.id,g);
    }
    if(!visible.length)svg.append(ns('text',{x:540,y:340,'text-anchor':'middle',class:'network-empty'},search?'没有匹配的记录，试试其他关键词。':'当前筛选下没有记录。'));
    geometry();applyPan();focus();document.getElementById('network-scale').textContent='显示 '+visible.length+' / '+allNodes().length+' 个节点 · '+edges.length+' 条关联 · 点击查看来源';
    for(const button of document.querySelectorAll('[data-network-filter]')){const type=button.dataset.networkFilter,count=allNodes().filter(n=>type==='all'||n.type===type||(type==='relationship'&&n.type==='agreement')||(type==='goal'&&['constraint','phrase'].includes(n.type))).length;let badge=button.querySelector('.filter-count');if(!badge){badge=document.createElement('span');badge.className='filter-count';button.append(badge);}badge.textContent=' '+count;}
    if(selected&&allNodes().some(n=>n.id===selected))detail(selected);
  }
  function mount(element){
    if(svg===element)return;svg=element;signature='';
    svg.addEventListener('wheel',e=>{e.preventDefault();zoom(e.deltaY<0?1.12:1/1.12,point(e));},{passive:false});
    svg.addEventListener('pointerdown',e=>{if(e.button!==0)return;const id=e.target.closest('[data-node]')?.dataset.node,p=point(e);drag={id,start:p,previous:p,moved:false};svg.setPointerCapture(e.pointerId);svg.classList.add('dragging');e.preventDefault();});
    svg.addEventListener('pointermove',e=>{if(!drag)return;const p=point(e),dx=p.x-drag.previous.x,dy=p.y-drag.previous.y;drag.moved||=Math.hypot(p.x-drag.start.x,p.y-drag.start.y)>3;if(drag.id){const n=positions.get(drag.id);if(n){n.x+=dx/pan.k;n.y+=dy/pan.k;geometry();}}else{pan.x+=dx;pan.y+=dy;applyPan();}drag.previous=p;});
    function end(e){if(!drag)return;const old=drag;drag=null;svg.classList.remove('dragging');if(svg.hasPointerCapture(e.pointerId))svg.releasePointerCapture(e.pointerId);suppressClick=old.moved;setTimeout(()=>{suppressClick=false;},0);if(!old.moved&&old.id)detail(old.id);}
    svg.addEventListener('pointerup',end);svg.addEventListener('pointercancel',end);svg.addEventListener('keydown',e=>{if(e.key==='Escape'){clearDetail();focus();}if(e.target===svg&&(e.key==='+'||e.key==='=')){e.preventDefault();zoom(1.25);}if(e.target===svg&&e.key==='-'){e.preventDefault();zoom(.8);}});
    new ResizeObserver(()=>draw()).observe(svg);
  }
  function render(o={}){if('graph'in o){graph=o.graph;const value=JSON.stringify(graph);if(value!==traceGraph){stopTrace();traceGraph=value;const residents=[...new Set(allNodes().filter(n=>n.type==='scene').map(n=>n.resident).filter(Boolean))];const select=document.getElementById('retrieval-resident');select.replaceChildren();for(const resident of residents){const option=document.createElement('option');option.value=resident;option.textContent=resident;select.append(option);}select.hidden=!residents.length;}}if('task'in o)task=o.task;if(o.mode&&mode!==o.mode){mode=o.mode;positions.clear();}expanded=!!o.expanded;draw();return counts();}
  function reset(){stopTrace();traceGraph=null;graph=task=null;selected='';signature='';positions.clear();clearDetail();resetView();visible=[];edges=[];if(svg)svg.replaceChildren();}
  function counts(){return{real_nodes:allNodes().length,real_edges:allEdges().length,displayed_nodes:visible.length,displayed_edges:edges.length,active:keys().size,particles:0,guides:0,zoom:pan.k};}
  function stopTrace(){traceEpoch++;clearTimeout(traceTimer);trace=null;traceStep=-1;const out=document.getElementById('retrieval-steps');if(out)out.replaceChildren();signature='';focus();}
  document.getElementById('retrieval-clear').addEventListener('click',()=>{stopTrace();draw();});
  document.getElementById('retrieval-form').addEventListener('submit',event=>{
    event.preventDefault();stopTrace();if(!graph)return;
    trace=lookup(graph,document.getElementById('retrieval-input').value,document.getElementById('retrieval-resident').value);
    filter='all';search='';selected='';document.getElementById('network-search').value='';
    document.querySelectorAll('[data-network-filter]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.networkFilter==='all')));
    positions.clear();signature='';draw();resetView();const epoch=traceEpoch;
    function advance(){if(epoch!==traceEpoch||!trace)return;traceStep++;const step=trace.steps[traceStep];if(!step)return;const item=document.createElement('li');item.textContent=step.label;document.getElementById('retrieval-steps').append(item);focus();if(traceStep<trace.steps.length-1)traceTimer=setTimeout(advance,900);}
    advance();
  });
  window.addEventListener('pagehide',stopTrace);
  window.homeNetwork={mount,render,counts,zoom,resetView,reset,setMode(v){mode=v;positions.clear();signature='';draw();},setFilter(v){filter=v;positions.clear();signature='';clearDetail();draw();},setSearch(v){search=v.trim().toLocaleLowerCase();positions.clear();signature='';clearDetail();draw();},setLimit(v){limit=Math.max(10,Math.min(1000,v));positions.clear();signature='';draw();}};
})();

'use strict';
// A presentation of the authorized household snapshot, never an execution path.
(()=>{
  const NS='http://www.w3.org/2000/svg';
  const node=(tag,attrs={},text)=>{const n=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,String(v));if(text!==undefined)n.textContent=text;return n;};
  const layout={
    study:[36,38,244,232],bedroom:[290,38,278,232],guest:[578,38,218,232],bath:[806,38,238,232],
    living:[36,280,502,290],entry:[548,280,166,134],laundry:[724,280,320,134],
    kitchen:[548,424,496,318],garage:[36,580,308,162],balcony:[354,580,184,162]
  };
  const slots={
    living:[[.51,.37],[.24,.75],[.12,.12],[.84,.12],[.90,.40],[.74,.74],[.09,.40],[.91,.78]],
    study:[[.51,.43],[.80,.12],[.18,.43]],
    bedroom:[[.18,.43],[.18,.12],[.82,.12],[.52,.76]],
    guest:[[.51,.43],[.81,.12]],
    bath:[[.50,.45]],
    entry:[[.25,.38],[.73,.38],[.50,.80]],
    laundry:[[.33,.35],[.67,.35]],
    kitchen:[[.50,.38],[.09,.12],[.72,.12],[.91,.72]],
    garage:[[.77,.36]],
    balcony:[[.50,.30],[.82,.22]]
  };
  let renderKey='';
  const paths={
    light:'M-7-6a7 7 0 1 1 14 0c0 4-4 5-4 9h-6c0-4-4-5-4-9M-3 7h6M-2 10h4',
    ac:'M-12-7h24v12h-24zM-8-2h16M-7 9v3M0 8v5M7 9v3',
    tv:'M-12-9h24v16h-24zM-5 11h10M0 7v4',
    speaker:'M-7-12h14v24h-14zM0-8v1M4 5a4 4 0 1 1-8 0a4 4 0 1 1 8 0',
    curtain:'M-12-11h24M-10-9v21l10-7 10 7v-21M0-9v14',
    blind:'M-11-10h22M-11-5h22M-11 0h22M-11 5h22M-11 10h22M11-10v22',
    washer:'M-11-12h22v24h-22zM-11-6h22M7-9h1M7 3a7 7 0 1 1-14 0a7 7 0 1 1 14 0M-5 3q5 6 10 0',
    fridge:'M-8-13h16v26h-16zM-8-3h16M-4-8v2M-4 2v5',
    oven:'M-12-10h24v21h-24zM-12-5h24M-7-1h14v8h-14zM-8-8h2M0-8h2',
    hob:'M-12-10h24v20h-24zM-4-4a3 3 0 1 1-6 0a3 3 0 1 1 6 0M9 4a4 4 0 1 1-8 0a4 4 0 1 1 8 0',
    vacuum:'M12 0a12 12 0 1 1-24 0a12 12 0 1 1 24 0M-5-7h10M-2 2h4',
    fan:'M0 0C-14-14 7-19 3-4M0 0C19-5 17 17 4 3M0 0C-5 19-20 1-4-1M2 0a2 2 0 1 1-4 0a2 2 0 1 1 4 0',
    sensor:'M9 0a9 9 0 1 1-18 0a9 9 0 1 1 18 0M-4 0h8M0-4v8',
    lock:'M-7-2v-5a7 7 0 0 1 14 0v5M-10-2h20v14h-20zM0 3v4',
    camera:'M-12-6h17v14h-17zM5-3l8-5v18l-8-5M-8-10h7',
    socket:'M9 0a9 9 0 1 1-18 0a9 9 0 1 1 18 0M-3-3v4M3-3v4M-3 5h6',
    desk:'M-13-4h26M-10-4v16M10-4v16M-5-12h10v8h-10z',
    door:'M-12 11v-22h24v22M-9-7h18M-9-2h18M-9 3h18M-9 8h18',
    charger:'M-9-11h14v23h-14zM-5-7h6v6h-6zM5-3h5l3 4v8h-4v-6M-3 3l-2 4h4l-2 4',
    kettle:'M-7-6h14l3 15h-20zM-5-9h10M7-3h7v7l-5 2M-8-3l-5-3v8l4 3',
    purifier:'M-7-12h14v24h-14zM-3-7h6M-3-2h6M-3 3h6M-2 8h4',
    water:'M0-13C-3-6-10-1-10 4a10 10 0 0 0 20 0C10-1 3-6 0-13M-5 5q0 4 4 4',
    alarm:'M0-12l13 23h-26zM0-4v7M0 7v1',
    rack:'M-12-9h24M-9-9v5l-4 7h26l-4-7v-5M-7 3v8M0 3v8M7 3v8',
    toilet:'M-9-12h18v8h-18zM-10-1h20v5q0 7-10 7t-10-7z',
    mirror:'M-10-13h20v26h-20zM-5-6l8-4M-5 1l10-5'
  };
  const aliases={dryer:'washer',dishwasher:'washer',freezer:'fridge',microwave:'oven',rice:'kettle',coffee:'kettle',heater:'purifier',hood:'ac',vent:'ac',bathfan:'fan',dehumidifier:'purifier',humidifier:'water',leak:'water',irrigation:'water',towel:'rack'};
  function icon(kind){return paths[kind]||paths[aliases[kind]]||paths.sensor;}
  function rect(g,x,y,w,h,cls,rx=3){g.append(node('rect',{x,y,width:w,height:h,rx,class:cls}));}
  function furniture(g,id,b){
    const[x,y,w,h]=b;
    const item=(rx,ry,rw,rh,cls='map-furniture',r=4)=>rect(g,x+rx*w,y+ry*h,rw*w,rh*h,cls,r);
    if(id==='living'){
      item(.21,.29,.37,.45,'map-rug',12);item(.25,.32,.12,.35);item(.25,.32,.29,.10);item(.42,.45,.11,.16,'map-table',8);item(.91,.26,.025,.32);item(.02,.10,.34,.015,'map-window');
    }else if(id==='bedroom'||id==='guest'){
      item(.29,.34,.38,.45);item(.31,.36,.34,.11,'map-pillow');item(.31,.50,.34,.26,'map-cover');item(.74,.34,.15,.41);item(.03,.10,.31,.015,'map-window');
    }else if(id==='study'){
      item(.12,.27,.50,.17);item(.30,.46,.16,.15,'map-chair',8);item(.84,.28,.09,.46);item(.04,.10,.32,.015,'map-window');
    }else if(id==='kitchen'){
      item(.04,.17,.92,.14);item(.82,.30,.14,.49);item(.36,.43,.31,.17,'map-table',10);item(.36,.63,.10,.06,'map-chair');item(.57,.63,.10,.06,'map-chair');
    }else if(id==='bath'){item(.06,.25,.20,.55);item(.68,.25,.25,.27);item(.43,.56,.16,.23,'map-pillow',12);
    }else if(id==='garage'){item(.39,.32,.22,.54,'map-car',10);item(.43,.35,.14,.13,'map-car-glass');
    }else if(id==='balcony'){item(.05,.48,.15,.22,'map-plant',12);item(.79,.48,.15,.22,'map-plant',12);item(.05,.15,.90,.012,'map-window');
    }else if(id==='laundry'){item(.20,.42,.22,.30);item(.47,.42,.22,.30);
    }else if(id==='entry'){item(.07,.64,.85,.12);}
  }
  function render(canvas,home,selected,onSelect,options={}){
    const ratio=canvas.clientHeight?canvas.clientWidth/canvas.clientHeight:1080/784;
    const stretch=Math.max(1,Math.min(1.9,ratio/(1080/784)));
    const worldWidth=1080*stretch;
    const nextKey=JSON.stringify([home,selected,!!options.stale,Math.round(worldWidth)]);
    if(nextKey===renderKey&&canvas.childElementCount)return;
    renderKey=nextKey;
    const focused=document.activeElement?.closest?.('.map-device')?.dataset.device;
    canvas.replaceChildren();canvas.setAttribute('viewBox','0 0 '+worldWidth+' 784');
    const defs=node('defs');
    const grain=node('pattern',{id:'map-floor-grid',width:24,height:24,patternUnits:'userSpaceOnUse'});grain.append(node('path',{d:'M24 0H0V24',fill:'none',stroke:'#7598a4','stroke-opacity':'.07','stroke-width':'.7'}));
    const glow=node('radialGradient',{id:'map-light-glow'});glow.append(node('stop',{offset:'0%','stop-color':'#ffe5a1','stop-opacity':'.66'}),node('stop',{offset:'65%','stop-color':'#f7d380','stop-opacity':'.18'}),node('stop',{offset:'100%','stop-color':'#f7d380','stop-opacity':'0'}));
    defs.append(grain,glow);canvas.append(defs);
    rect(canvas,28*stretch,42,1024*stretch,713,'map-foundation',8);rect(canvas,28*stretch,30,1024*stretch,713,'map-foundation-top',8);
    const spaces=home?.spaces||[],devices=home?.devices||[];
    for(const space of spaces){
      const base=layout[space.id];if(!base)continue;const b=[base[0]*stretch,base[1],base[2]*stretch,base[3]];const[x,y,w,h]=b,own=devices.filter(d=>d.room_id===space.id),lights=own.filter(d=>d.kind==='light'&&d.online&&d.power==='ON'&&Number(d.settings?.brightness??100)>0),running=own.filter(d=>d.online&&d.power==='ON');
      const room=node('g',{'data-space':space.id,class:'map-room'+(lights.length?' illuminated':'')});
      rect(room,x,y+7,w,h,'map-wall-side');rect(room,x,y,w,h,'map-floor');rect(room,x,y,w,h,'map-grain');
      // Openings and wall caps join all spaces into a single top-down house.
      room.append(node('path',{d:`M${x+8} ${y+1}H${x+w-8}M${x+1} ${y+8}V${y+h-8}M${x+w-1} ${y+8}V${y+h-8}M${x+8} ${y+h-1}H${x+w*.45}M${x+w*.65} ${y+h-1}H${x+w-8}`,class:'map-wall-cap'}));
      room.append(node('path',{d:`M${x+w*.45} ${y+h-1}v-24q22 0 22 24`,class:'map-door'}));
      furniture(room,space.id,b);
      if(lights.length)room.append(node('ellipse',{cx:x+w*.5,cy:y+h*.55,rx:w*.58,ry:h*.65,fill:'url(#map-light-glow)',class:'map-room-light'}));
      room.append(node('text',{x:x+14,y:y+25,class:'map-room-name'},space.name),node('text',{x:x+w-13,y:y+24,'text-anchor':'end',class:'map-room-count'},running.length+' / '+own.length+' 开启'));
      for(let i=0;i<own.length;i++){
        const device=own[i],pos=slots[space.id]?.[i]||[.15+(i%4)*.23,.2+Math.floor(i/4)*.3],cx=x+pos[0]*w,cy=y+44+pos[1]*(h-65),online=device.online===true,on=online&&device.power==='ON';
        const group=node('g',{transform:`translate(${cx} ${cy})`,class:'map-device'+(on?' is-on':' is-off')+(!online?' is-offline':'')+(device.kind==='light'?' is-light':'')+(device.protected?' is-protected':'')+(device.device_id===selected?' is-selected':''),tabindex:0,role:'button','aria-label':space.name+' '+device.label+'，'+(!online?'离线':on?'已开启':'已关闭'),'aria-pressed':String(device.device_id===selected),'data-device':device.device_id,'data-power':device.power,'data-online':String(online),'data-kind':device.kind});
        group.append(node('title',{},space.name+' · '+device.label+' · '+(!online?'离线':on?'开启':'关闭')));
        if(on&&device.kind==='light'&&Number(device.settings?.brightness??100)>0)group.append(node('circle',{r:48,fill:'url(#map-light-glow)',class:'map-lamp-halo'}));
        group.append(node('rect',{x:-20,y:-20,width:40,height:40,rx:12,class:'map-device-hit'}),node('path',{d:icon(device.kind),class:'map-appliance-icon'}),node('circle',{cx:15,cy:-14,r:3.6,class:'map-status-dot'}),node('text',{y:32,'text-anchor':'middle',class:'map-device-label'},device.label));
        if(on&&!device.protected&&device.kind!=='light')group.append(node('path',{d:'M-16 18h9m3 0h5m3 0h12',class:'map-running-mark'}));
        const select=()=>onSelect(device.device_id);
        group.addEventListener('click',select);group.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();select();}});room.append(group);
      }
      canvas.append(room);
    }
    canvas.append(node('text',{x:38*stretch,y:774,class:'map-compass'},'N ↑  /  全屋俯视'),node('text',{x:1040*stretch,y:774,'text-anchor':'end',class:'map-compass'},options.stale?'连接中断 · 上次状态':'虚拟家庭 · 状态来自服务端'));
    canvas.classList.toggle('map-stale',!!options.stale);
    if(focused){const next=[...canvas.querySelectorAll('.map-device')].find(n=>n.dataset.device===focused);if(next)next.focus({preventScroll:true});}
  }
  window.homeFloorplan={render};
})();

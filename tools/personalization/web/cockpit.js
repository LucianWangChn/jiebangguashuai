'use strict';
(()=>{
  const svgNS='http://www.w3.org/2000/svg';
  document.querySelector('.simulation-label').textContent=['127.0.0.1','localhost'].includes(location.hostname)?'本机虚拟家庭':'云端虚拟家庭';
  if(!['127.0.0.1','localhost'].includes(location.hostname)){
    fetch(APP_BASE+'evidence/simulation-report.json',{cache:'no-store'}).then(r=>r.ok?r.json():null).then(report=>{
      if(!report||report.source!=='SIMULATED'||!Number.isInteger(report.groups)||!Number.isInteger(report.counts?.episodes))return;
      const summary=$('dataset-summary'),link=element('a','','查看采集记录 ↗');link.href=APP_BASE+'evidence/simulation-report.json';link.target='_blank';link.rel='noopener';
      summary.append(document.createTextNode(report.groups.toLocaleString()+' 组模拟生活 · '+report.counts.episodes.toLocaleString()+' 条模拟经历'),link);summary.hidden=false;
    }).catch(()=>{});
  }
  let home=null,graph=null,lastTask=null,refreshing=false,queuedRefresh=false,currentTab='memory',poll=null,developmentReady=false;
  const ns=(name,attrs={},text)=>{const node=document.createElementNS(svgNS,name);for(const [key,value]of Object.entries(attrs))node.setAttribute(key,String(value));if(text!==undefined)node.textContent=text;return node;};
  let inspectedDevice='',inspectionSignature='',connectionStale=false;
  function choose(device){state.device=device;inspectedDevice=device;inspectionSignature='';drawHome();}
  function drawInspector(){
    const panel=$('map-inspector'),device=home?.devices?.find(d=>d.device_id===inspectedDevice);
    panel.hidden=!device;if(!device)return;
    const signature=JSON.stringify([device,home.capabilities,connectionStale]);
    if(signature===inspectionSignature)return;
    inspectionSignature=signature;
    $('map-device-content').replaceChildren(deviceCard(device));
    $('map-inspector-title').textContent=device.room_name+' · '+device.label;
    $('map-device-freshness').textContent=connectionStale?'连接中断：显示上次状态，暂不可操作':'服务端回读 · '+(device.source||'SIMULATED')+' · 版本 '+device.seq;
    if(connectionStale)$('map-device-content').querySelectorAll('button,input,select').forEach(n=>n.disabled=true);
    if(home.rooms.some(r=>r.device_id===device.device_id)&&home.capabilities.some(c=>c.id==='brightness')){
      const row=element('div','device-control'),input=element('input');input.type='range';input.min=0;input.max=100;input.value=device.settings?.brightness??50;input.setAttribute('aria-label','目标灯光亮度');
      const output=element('output','',input.value+'%'),button=element('button','','生成亮度计划');button.disabled=connectionStale||!device.online;
      input.addEventListener('input',()=>output.textContent=input.value+'%');
      button.addEventListener('click',()=>{state.device=device.device_id;fill(device.room_name+'灯亮度调到'+input.value+'%');});
      row.append(element('label','','亮度'),input,output,button);$('map-device-content').append(row);
    }
  }
  function drawHome(){
    const canvas=$('home-plan');$('brightness-controls').hidden=true;
    if(!home){canvas.replaceChildren();$('home-unavailable').hidden=false;$('home-unavailable').textContent=state.identity?.mode==='virtual_home'?'正在读取当前住户的家庭状态…':'当前是记忆预览，尚未启用虚拟家庭。';for(const id of ['room-count','space-count','device-count','lights-count','capability-count'])$(id).textContent='—';document.querySelectorAll('[data-home-command]').forEach(b=>b.disabled=true);$('map-inspector').hidden=true;drawAppliances();return;}
    $('home-unavailable').hidden=true;
    if(!state.device)state.device=home.rooms[0]?.device_id||home.devices[0]?.device_id||'';
    if(window.homeFloorplan&&(!$('home-page').hidden||$('home-map-dialog').open))window.homeFloorplan.render(canvas,home,state.device,choose,{stale:connectionStale});
    const current=home.rooms.find(r=>r.device_id===state.device);
    document.querySelector('.room-controls').hidden=!current;
    if(current){$('selected-room').textContent=current.name;$('selected-device').textContent=current.label;$('selected-state').textContent=current.online?(current.power==='ON'?'已开启':'已关闭')+' · 亮度 '+current.brightness+'%':'离线';}
    if(current&&home.capabilities.some(c=>c.id==='brightness')){$('brightness-controls').hidden=false;if(document.activeElement!==$('brightness-value'))$('brightness-value').value=current.brightness;$('plan-brightness').disabled=connectionStale||!current.online;}
    $('room-count').textContent=home.spaces.length;$('space-count').textContent=home.devices.filter(d=>d.online&&d.power==='ON').length;$('device-count').textContent=home.devices.length;$('lights-count').textContent=home.devices.filter(r=>r.kind==='light'&&r.online&&r.power==='ON').length;$('capability-count').textContent=home.capabilities.length;
    $('home-update').textContent=connectionStale?'连接中断 · 上次状态':'已回读 · '+new Date().toLocaleTimeString('zh-CN',{hour12:false});
    drawAppliances();drawScenes();drawInspector();
    document.querySelectorAll('[data-home-command]').forEach(b=>b.disabled=connectionStale||!current||!current.online);
  }
  function drawNetwork(){
    if($('insights-page').hidden||currentTab!=='memory')return;
    if(!window.homeNetwork)return;
    window.homeNetwork.mount($('live-network'));
    const simulated=$('network-source').value==='simulated';
    window.homeNetwork.render({graph,task:simulated?null:lastTask,mode:networkMode,expanded:networkExpanded});
    $('network-count').textContent=(graph?.nodes?.length||0)+' 个可见记录 · '+(graph?.edges?.length||0)+' 条关联';
    $('network-caption').textContent=simulated?(graph?.dataset?.label||'正在读取示例家庭生活记忆'):lastTask?'本次任务 · '+(statuses[lastTask.status]||lastTask.status):'从场景到经历，每条关联都有来源。';
    $('network-source-note').textContent=simulated?'模拟日期与实际采集时间分别标注 · 不改变你的习惯':'当前住户记录 · 不代表模型内部权重';
  }
  const fieldLabels={brightness:'亮度',color_temperature:'色温',temperature:'温度',mode:'模式',fan:'风速',position:'开合度',height:'高度',angle:'角度',level:'档位',volume:'音量',speed:'转速',weight:'重量',phase:'阶段'};
  let applianceSpace='',networkMode='layer',networkExpanded=false;
  function fieldLabel(key){return fieldLabels[key]||key;}
  function showHomeView(value){$('plan-view').hidden=value!=='plan';$('appliance-view').hidden=value!=='appliance';$('view-plan').setAttribute('aria-selected',String(value==='plan'));$('view-appliances').setAttribute('aria-selected',String(value==='appliance'));}
  async function planAppliance(device,change,label){
    if(!state.identity||connectionStale)return;
    const generation=state.generation;
    try{
      const task=await api('/api/v1/home/plans','POST',{request_id:crypto.randomUUID(),session_id:state.session,label,actions:[{device_id:device.device_id,change}]});
      if(generation!==state.generation)return;taskCard(task);await loadNextTask(task,generation);await refreshMemories();
    }catch(error){toast(error.message);}
  }
  function planButton(device,change,label){
    const button=element('button','','生成计划');button.disabled=!device.online;
    button.addEventListener('click',()=>planAppliance(device,typeof change==='function'?change():change,typeof label==='function'?label():label));
    return button;
  }
  function powerControls(device){
    const row=element('div','device-power');
    row.append(element('span','state-chip'+(device.online?'':' offline'),!device.online?'离线':device.power==='ON'?'已开启':'已关闭'));
    for(const [text,value] of [['开启','ON'],['关闭','OFF']]){
      const button=element('button',device.power===value?'current':'',text);
      button.disabled=!device.online||device.power===value;
      button.addEventListener('click',()=>planAppliance(device,{power:value},device.label+(value==='ON'?'开启':'关闭')));
      row.append(button);
    }
    return row;
  }
  function settingsControl(device,key,spec){
    const row=element('div','device-control'),current=device.settings?.[key];
    row.append(element('label','',fieldLabel(key)));
    if(spec.type==='enum'){
      const select=element('select');
      for(const option of spec.options){const item=element('option','',option);item.value=option;select.append(item);}
      select.value=current===undefined?spec.options[0]:current;
      row.append(select,planButton(device,()=>({settings:{[key]:select.value}}),()=>device.label+' '+fieldLabel(key)+'设为'+select.value));
    }else{
      const input=element('input');input.type='range';input.min=spec.min;input.max=spec.max;input.step=1;input.value=current===undefined?spec.min:current;input.setAttribute('aria-label',device.label+' '+fieldLabel(key));
      const output=element('output','',String(input.value));
      input.addEventListener('input',()=>{output.textContent=input.value;});
      row.append(input,output,planButton(device,()=>({settings:{[key]:Number(input.value)}}),()=>device.label+' '+fieldLabel(key)+'设为'+input.value));
    }
    return row;
  }
  function deviceCard(device){
    const card=element('div','device-card'+(device.online?'':' offline')+(device.protected?' protected':''));
    const head=element('div','device-head');
    head.append(element('span','device-icon',device.icon||'◌'),element('b','',device.label),element('small','',device.room_name+' · '+device.category));
    if(device.protected)head.append(element('span','device-tag','受保护'));
    card.append(head,powerControls(device),element('div','device-meta','序号 '+device.seq+' · 额定 '+device.watts+'W（估算）'+(device.noisy?' · 高噪声':'')));
    const keys=Object.keys(device.fields||{});
    if(!keys.length){card.append(element('p','device-hint','该设备只有开关状态。'));return card;}
    const legacy=home?.rooms?.some(r=>r.device_id===device.device_id);
    if(legacy)card.append(element('p','device-hint','亮度由已接入能力调节，此处只读显示 '+(device.settings?.brightness??'—')+'%；请用对话或亮度计划单独授权。'));
    for(const key of keys){if(legacy&&key==='brightness')continue;card.append(settingsControl(device,key,device.fields[key]));}
    return card;
  }
  function drawAppliances(){
    const chips=$('space-chips'),list=$('device-list');chips.replaceChildren();list.replaceChildren();
    if(!home){chips.append(element('p','device-hint','当前为记忆预览，尚未启用虚拟家庭。'));$('appliance-summary').textContent='未启用';$('appliance-update').textContent='—';return;}
    const spaces=home.spaces||[],devices=home.devices||[];
    if(!spaces.length){chips.append(element('p','device-hint','当前住户还没有可查看的空间。'));$('appliance-summary').textContent='0 个空间';$('appliance-update').textContent='—';return;}
    if(!spaces.some(space=>space.id===applianceSpace))applianceSpace=spaces[0].id;
    for(const space of spaces){
      const own=devices.filter(d=>d.room_id===space.id);
      const button=element('button','space-chip'+(space.id===applianceSpace?' current':''),space.name);
      button.setAttribute('role','tab');button.setAttribute('aria-selected',String(space.id===applianceSpace));
      button.append(element('small','',own.length+' 设备 · '+own.filter(d=>d.power==='ON').length+' 开'));
      button.addEventListener('click',()=>{applianceSpace=space.id;drawAppliances();});
      chips.append(button);
    }
    const selected=devices.filter(d=>d.room_id===applianceSpace),space=spaces.find(s=>s.id===applianceSpace);
    for(const device of selected)list.append(deviceCard(device));
    // Merely rendering a room list must not change the current conversation target.
    $('appliance-summary').textContent=spaces.length+' 空间 · '+devices.length+' 台已入册 · '+devices.filter(d=>d.power==='ON').length+' 台开启（含受保护常开）';
    $('appliance-update').textContent=space.name+' · '+selected.length+' 台可查看';
  }
  function drawScenes(){
    const row=$('scene-row');row.replaceChildren();row.append(element('span','scene-label','跨设备场景'));
    for(const name of ['回家模式','离家模式','睡眠模式','影院模式','清洁模式']){
      const button=element('button','',name.replace('模式',''));button.title=name+'：先生成跨设备计划，再单独授权';
      button.addEventListener('click',()=>fill(name+'，帮我准备一下。'));row.append(button);
    }
    row.append(element('small','','会先生成计划，再由你单独授权；受保护的冷藏与安防设备不参与。'));
  }
  function tab(value){currentTab=value;$('memory-view').hidden=value!=='memory';$('development-view').hidden=value!=='development';$('tab-memory').setAttribute('aria-selected',String(value==='memory'));$('tab-development').setAttribute('aria-selected',String(value==='development'));drawNetwork();if(!$('insights-page').hidden)refresh();}
  function renderJobs(jobs){
    if(window.developmentDemo){window.developmentDemo.renderJobs(jobs);return;}
    const target=$('development-jobs');target.replaceChildren();if(!jobs.length){target.append(element('p','subtle','尚未调用码道，不展示模拟开发日志。'));return;}
    const labels={BLOCKED:'等待认证',RUNNING:'真实开发中',FAILED:'开发停止',UNKNOWN:'结果待核实',READY_FOR_ACTIVATION:'验收通过 · 待确认',ACTIVATED:'已接入'};
    for(const job of jobs){const card=element('div','dev-job');card.append(element('b','',job.label),element('span','dev-status',labels[job.status]||job.status),element('p','',job.detail));
      for(const event of job.events||[])card.append(element('div','dev-event',new Date(event.at*1000).toLocaleTimeString('zh-CN',{hour12:false})+' · '+event.summary));
      if(job.status==='BLOCKED'&&job.code==='CODEARTS_AUTH_REQUIRED'){const help=element('details');help.append(element('summary','','配置码道授权'));help.append(element('p','','在项目目录运行以下命令，按提示隐藏输入 AK/SK。不要在聊天中发送密钥。'),element('pre','','pwsh -NoProfile -File ./demo/configure_codearts.ps1'));card.append(help);}
      if(job.source_code){const detail=element('details');detail.append(element('summary','','查看真实候选源码与验收'));detail.append(element('pre','',job.source_code),element('p','','独立验收 '+job.tests.test_count+' 项 · SHA-256 '+job.source_sha256.slice(0,16)));card.append(detail);}
      if(job.status==='READY_FOR_ACTIVATION'){const button=element('button','primary','确认接入新能力');button.addEventListener('click',async()=>{button.disabled=true;try{await api('/api/v1/development/jobs/'+job.id+'/activation','POST',{approved:true});await refresh();toast('能力已接入，请重新提出需求并单独授权。');}catch(error){toast(error.message);}finally{button.disabled=false;}});card.append(button);}
      if(job.status==='ACTIVATED'){const button=element('button','','试试：亮度调到 60%');button.addEventListener('click',()=>fill('灯亮度调到60%'));card.append(button);}target.append(card);
    }
  }
  async function refresh(){
    if(!state.identity)return;if(refreshing){queuedRefresh=true;return;}refreshing=true;const generation=state.generation,sourceChoice=$('network-source').value;
    try{
      const insights=!$('insights-page').hidden,memory=insights&&currentTab==='memory',development=insights&&currentTab==='development'&&state.identity.mode==='virtual_home';
      const data=await Promise.all([
        memory?api('/api/v1/memory-graph?source='+sourceChoice).catch(error=>({error:error.message})):Promise.resolve(graph),
        memory&&sourceChoice==='current'?api('/api/v1/experiences'):Promise.resolve(null),
        state.identity.mode==='virtual_home'?api('/api/v1/home'):Promise.resolve(null),
        development?api('/api/v1/development/jobs'):Promise.resolve(null),
        development?api('/api/v1/development/readiness').catch(error=>({can_start:false,detail:error.message,checks:{}})):Promise.resolve(null)
      ]);
      if(generation!==state.generation)return;
      if(sourceChoice!==$('network-source').value){queuedRefresh=true;return;}
      graph=data[0]?.error?null:data[0];
      if(data[1])$('episode-count').textContent=data[1].episode_count??data[1].episodes.length;
      home=data[2]||null;connectionStale=false;drawHome();drawNetwork();
      if(data[0]?.error)$('network-caption').textContent=data[0].error;
      if(data[3])renderJobs(data[3].jobs);
      if(data[4]){
        developmentReady=data[4].can_start===true;
        const checks=data[4].checks,labels={CONFIGURED:'已配置',MISSING:'缺少',AVAILABLE:'已安装',MATCH:'通过',MISMATCH:'不匹配',UNKNOWN:'未核验'};
        $('development-readiness').textContent=data[4].detail+' '+Object.entries({credentials:'专用授权',runtime:'运行程序',version:'运行版本'}).map(([key,label])=>label+'：'+(labels[checks[key]]||'未核验')).join(' · ');
        $('start-development').textContent=developmentReady?'开始码道开发 ↗':'开发环境待配置';
      }
      $('home-mode').textContent=home?'虚拟家庭在线 · 软件状态持久化':'记忆预览 · 设备未连接';$('start-development').disabled=!home||!developmentReady;
    }
    catch(error){if(generation===state.generation){connectionStale=true;drawHome();$('home-update').textContent='连接中断 · 上次状态';$('home-mode').textContent='连接中断 · 等待恢复';}}
    finally{refreshing=false;if(queuedRefresh){queuedRefresh=false;refresh();}}
  }
  function navigate(page,{push=true}={}){
    const insights=page==='insights';
    $('home-page').hidden=insights;$('insights-page').hidden=!insights;
    document.querySelectorAll('[data-page]').forEach(link=>{if(link.dataset.page===page)link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');});
    document.title=insights?'记忆与能力 · 星居 AI':'我的家 · 星居 AI';
    if(push)history.pushState({page},'',APP_BASE+(insights?'insights':''));
    if(insights){drawNetwork();refresh();}else drawHome();
  }
  document.querySelectorAll('[data-page]').forEach(link=>link.addEventListener('click',event=>{if(event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;event.preventDefault();navigate(link.dataset.page);}));
  window.addEventListener('popstate',()=>navigate(location.pathname.endsWith('/insights')||location.pathname.endsWith('/insights.html')?'insights':'home',{push:false}));
  document.querySelectorAll('[data-network-filter]').forEach(button=>button.addEventListener('click',()=>{
    document.querySelectorAll('[data-network-filter]').forEach(b=>b.setAttribute('aria-pressed',String(b===button)));
    window.homeNetwork?.setFilter(button.dataset.networkFilter);
  }));
  $('network-search').addEventListener('input',()=>window.homeNetwork?.setSearch($('network-search').value));
  $('network-source').addEventListener('change',()=>{graph=null;window.homeNetwork?.reset();drawNetwork();refresh();});
  $('network-limit').addEventListener('change',()=>window.homeNetwork?.setLimit(Number($('network-limit').value)));
  $('network-zoom-in').addEventListener('click',()=>window.homeNetwork?.zoom(1.25));
  $('network-zoom-out').addEventListener('click',()=>window.homeNetwork?.zoom(.8));
  $('network-reset').addEventListener('click',()=>window.homeNetwork?.resetView());
  function task(value){lastTask=value;drawNetwork();refresh();}
  $('close-map-inspector').addEventListener('click',()=>{inspectedDevice='';inspectionSignature='';$('map-inspector').hidden=true;});
  const mapDialog=$('home-map-dialog');
  function restoreMap(){document.querySelector('.home-views').after($('plan-view'));$('expand-home').focus();}
  $('expand-home').addEventListener('click',()=>{$('map-modal-body').append($('plan-view'));mapDialog.showModal();});
  $('close-home-map').addEventListener('click',()=>mapDialog.close());mapDialog.addEventListener('close',restoreMap);
  $('view-plan').addEventListener('click',()=>showHomeView('plan'));$('view-appliances').addEventListener('click',()=>showHomeView('appliance'));
  $('network-mode-brain').addEventListener('click',()=>{networkMode='brain';$('network-mode-brain').setAttribute('aria-pressed','true');$('network-mode-layer').setAttribute('aria-pressed','false');if(window.homeNetwork)window.homeNetwork.setMode('brain');drawNetwork();});
  $('network-mode-layer').addEventListener('click',()=>{networkMode='layer';$('network-mode-layer').setAttribute('aria-pressed','true');$('network-mode-brain').setAttribute('aria-pressed','false');if(window.homeNetwork)window.homeNetwork.setMode('layer');drawNetwork();});
  $('network-expand').addEventListener('click',()=>{networkExpanded=!networkExpanded;$('network-expand').textContent=networkExpanded?'退出专注 ↙':'专注查看 ↗';$('network-expand').setAttribute('aria-pressed',String(networkExpanded));$('insights-page').classList.toggle('network-focused',networkExpanded);drawNetwork();});
  $('tab-memory').addEventListener('click',()=>tab('memory'));$('tab-development').addEventListener('click',()=>tab('development'));
  $('manage-memory').addEventListener('click',()=>$('manage-dialog').showModal());$('close-manage').addEventListener('click',()=>$('manage-dialog').close());
  document.querySelectorAll('[data-home-command]').forEach(button=>button.addEventListener('click',()=>{const current=home?.rooms.find(r=>r.device_id===state.device);if(current)fill(current.name+button.dataset.homeCommand);}));
  $('plan-brightness').addEventListener('click',()=>{const current=home?.rooms.find(r=>r.device_id===state.device),value=$('brightness-value').valueAsNumber;if(!current||!Number.isInteger(value)||value<0||value>100){toast('亮度请输入0至100的整数。');return;}fill(current.name+'灯亮度调到'+value+'%');});

  $('view-evidence').addEventListener('click',()=>{$('manage-dialog').showModal();document.querySelector('.trace-panel').scrollIntoView({block:'start'});});
  window.cockpit={refresh,task,routinePrompt(spec){return '记住，每次我'+spec.trigger+'就'+spec.actions.map(a=>{const d=home?.devices.find(d=>d.device_id===a.device_id);const name=d?d.room_name+d.label:a.device_id;return name+this.routineAction(a.change);}).join('，');},routineAction(change){return [(change.power==='ON'?'打开':change.power==='OFF'?'关闭':''),...Object.entries(change.settings||{}).map(([k,v])=>k==='temperature'?'温度调到'+v+'摄氏度':k==='mode'?'模式调成'+v:k==='volume'?'音量调到'+v:k==='position'?'开合度调到'+v:k+'调到'+v)].filter(Boolean).join('并');},deviceLabel(id){return home?.rooms.find(r=>r.device_id===id)?.label||home?.devices?.find(d=>d.device_id===id)?.label||id;},connected(){home=graph=lastTask=null;developmentReady=false;$('network-source').value='simulated';$('start-development').disabled=true;$('start-development').textContent='正在检查开发环境';$('development-readiness').textContent='尚未检查本实例的码道运行程序与专用授权。';state.device='';applianceSpace='';window.homeNetwork?.reset();inspectedDevice='';inspectionSignature='';connectionStale=false;$('live-network').replaceChildren();$('network-count').textContent='正在读取当前住户记忆';$('network-scale').textContent='装饰粒子 0（仅视觉）· 真实节点 0 · 关联 0';$('network-detail').textContent='只展示当前住户可见来源。';$('episode-count').textContent='0';$('network-caption').textContent='正在读取当前住户记忆';$('selected-room').textContent='选择一个房间';$('selected-device').textContent='等待读取设备';$('selected-state').textContent='—';drawHome();$('manage-dialog').close();$('development-jobs').replaceChildren();refresh();},resetTask(){lastTask=null;drawNetwork();}};
  navigate(location.pathname.endsWith('/insights')||location.pathname.endsWith('/insights.html')?'insights':'home',{push:false});
  window.addEventListener('pagehide',()=>clearInterval(poll));
})();

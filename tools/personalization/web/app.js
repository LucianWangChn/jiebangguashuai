'use strict';
const APP_BASE = new URL('.', window.location.href).pathname;
const $ = id => document.getElementById(id);
const state = {token:'', identity:null, accounts:[], session:crypto.randomUUID(), generation:0, busy:false, shownChildren:new Set(), device:''};
const startLabels = {ON:'保持开灯',OFF:'保持关灯',AUTO:'灯光自动控制'};
const endLabels = {AUTO:'结束后恢复自动',ASK:'结束后先询问',UNCHANGED:'结束后保持当前模式'};
const statuses = {PENDING_CONFIRMATION:'等待确认记忆',PENDING_AUTHORIZATION:'等待动作授权',SUCCESS:'已完成',NEEDS_INPUT:'等待补充 / 仅预览',DENIED:'已取消',UNKNOWN:'结果待核实',FAILED:'未完成',RUNNING:'正在处理',EXECUTING:'正在执行'};
function element(tag, className, text){const e=document.createElement(tag);if(className)e.className=className;if(text!==undefined)e.textContent=text;return e;}
function sceneSummary(spec){
  if(spec.type!=='household')return startLabels[spec.start]+'，'+endLabels[spec.end]+'；回复'+(spec.reply_style==='brief'?'简短':'正常')+'。';
  const fields={temperature:'温度',volume:'音量',brightness:'亮度',mode:'模式',position:'开合度',height:'高度',fan:'风速'};
  return spec.actions.map(action=>{const name=window.cockpit?.deviceLabel(action.device_id)||action.device_id,change=action.change;return name+'：'+[change.power==='ON'?'开启':change.power==='OFF'?'关闭':'',...Object.entries(change.settings||{}).map(([key,value])=>(fields[key]||key)+' '+value+(key==='temperature'?'℃':key==='volume'||key==='brightness'||key==='position'?'%':''))].filter(Boolean).join('，');}).join('；');
}
function sceneEditText(spec){return spec.type==='household'?(window.cockpit?.routinePrompt(spec)||'记住，每次我'+spec.trigger+'就…'):'以后'+spec.name+'时'+startLabels[spec.start]+'，'+endLabels[spec.end]+'，回答'+(spec.reply_style==='brief'?'简短':'正常')+'。';}
function toast(text){$('toast').textContent=text;$('toast').hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>{$('toast').hidden=true;},4500);}
async function api(path, method='GET', body){const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),35000);try{const response=await fetch(APP_BASE+path.replace(/^\//,''),{method,signal:controller.signal,cache:'no-store',headers:{'Authorization':'Bearer '+state.token,'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});const data=await response.json();if(!response.ok)throw new Error(data.message||'请求未完成');return data;}finally{clearTimeout(timer);}}
function bubble(role,text){const welcome=$('messages').querySelector('.welcome');if(welcome)welcome.remove();const card=element('div','bubble '+role);card.append(element('div','speaker',role==='user'?'你':'小星 · XIAOXING'));card.append(element('div','text',text));$('messages').append(card);$('messages').scrollTop=$('messages').scrollHeight;return card;}
function showWelcome(identity){const card=element('div','welcome');const title=element('h2','','把习惯告诉我，');title.append(document.createElement('br'),document.createTextNode('把选择留给你。'));card.append(element('div','orbit','✳'),title,element('p','',identity.label+'，你好。你可以教我、纠正我，也可以让我忘记。每个计划，都能看到它采用了什么依据。'),element('span','welcome-tag','从「记住，阅读时……」开始'));$('messages').append(card);}
function renderTrace(task){$('trace').replaceChildren();const labels={identity:'身份已确认',planning:'计划已解析',memory:'采用的记忆',exception:'本次例外',snapshot:'当前设备状态',readback:'执行回读',understanding:'核对对话理解',conditions:'本会话临时条件',retrieval:'检索与条件核对',correction:'问题与修正',feedback:'显式反馈',tool:'实际工具调用',task:'任务状态'};for(const item of (task.events||task.trace||[])){const row=element('div','trace-row');row.append(element('b','',labels[item.stage]||item.stage),element('span','',item.summary||item.detail));$('trace').append(row);}if(!(task.trace||[]).length)$('trace').append(element('p','subtle','本次没有设备执行记录。'));}
function taskCard(task){
  for(const button of $('messages').querySelectorAll('.clarification-options button,.continuation-option'))button.disabled=true;
  const card=bubble('assistant',task.detail),generation=state.generation;
  const status=task.clarification?.kind==='policy'?'候选已冻结 · 等待核对':task.kind==='dialogue'&&task.status==='PENDING_CONFIRMATION'?'等待核对理解':task.outcome==='PreviewOnly'?'计划预览 · 未执行':(statuses[task.status]||task.status);
  card.insertBefore(element('span','task-state',status),card.querySelector('.text'));
  if(task.device_id&&['action','virtual_action','appliance_action'].includes(task.kind))card.append(element('div','plan-step','目标设备：'+(window.cockpit?window.cockpit.deviceLabel(task.device_id):task.device_id)));
  for(const quote of task.dialogue?.quotes||[])card.append(element('blockquote','source-quote','你的原话：'+quote));
  for(const step of task.plan||[])card.append(element('div','plan-step','↳ '+step.text));
  if(task.status==='NEEDS_INPUT'&&task.clarification?.options?.length){
    const choices=element('div','task-actions clarification-options');
    for(const option of task.clarification.options){
      const button=element('button','',option.label);button.type='button';
      button.addEventListener('click',async()=>{
        if(state.busy||generation!==state.generation)return;
        state.busy=true;$('send').disabled=true;
        for(const item of choices.querySelectorAll('button'))item.disabled=true;
        const requestId=crypto.randomUUID();bubble('user',option.label);
        try{const result=await api('/api/v1/requests','POST',{request_id:requestId,session_id:state.session,device_id:state.device||'',text:option.label,clarification:{request_id:task.request_id,option_id:option.id}});if(generation!==state.generation)return;choices.remove();taskCard(result);await loadNextTask(result,generation);await refreshMemories();}
        catch(error){if(generation!==state.generation)return;toast(error.message);recoveryButton(card,requestId,generation);}
        finally{if(generation===state.generation){state.busy=false;$('send').disabled=false;}}
      });
      choices.append(button);
    }
    card.append(choices);
  }
  if(task.continuation?.state==='PAUSED'){
    const button=element('button','continuation-option','继续刚才的安排');button.type='button';
    button.addEventListener('click',async()=>{
      if(state.busy||generation!==state.generation)return;
      state.busy=true;button.disabled=true;$('send').disabled=true;
      const requestId=crypto.randomUUID();bubble('user','继续刚才的安排');
      try{const result=await api('/api/v1/requests','POST',{request_id:requestId,session_id:state.session,device_id:state.device||'',text:'继续刚才的安排',resume_from:task.request_id});if(generation!==state.generation)return;taskCard(result);await loadNextTask(result,generation);await refreshMemories();}
      catch(error){if(generation!==state.generation)return;toast(error.message);recoveryButton(card,requestId,generation);}
      finally{if(generation===state.generation){state.busy=false;$('send').disabled=false;}}
    });
    card.append(button);
  }
  if(task.candidate)card.append(element('div','plan-step','新习惯：'+task.candidate.name+' · '+sceneSummary(task.candidate)));
  if(task.status==='PENDING_CONFIRMATION'||task.status==='PENDING_AUTHORIZATION'){
    const actions=element('div','task-actions');
    const dialogueLabels={condition:'确认本次条件',feedback:'确认保存反馈',rule:'确认保存规则',correction:'确认修正需求'};
    const label=task.kind==='dialogue'?(dialogueLabels[task.dialogue?.analysis?.operation]||'确认理解'):['action','virtual_action','appliance_action'].includes(task.kind)?'授权本次计划':task.kind==='forget'?'确认删除':'确认保存';
    const confirm=element('button','primary',label),reject=element('button','','取消');
    for(const [button,approved] of [[confirm,true],[reject,false]])button.addEventListener('click',async()=>{
      confirm.disabled=reject.disabled=true;
      try{const result=await api('/api/v1/authorizations','POST',{request_id:task.request_id,approved});if(generation!==state.generation)return;actions.remove();taskCard(result);await loadNextTask(result,generation);await refreshMemories();}
      catch(error){if(generation!==state.generation)return;toast(error.name==='AbortError'?'确认结果尚不确定，请查询原任务。':error.message);recoveryButton(card,task.request_id,generation);}
    });
    actions.append(confirm,reject);card.append(actions);
  }
  if(task.next_task_id){const next=element('button','','查看后续计划');next.addEventListener('click',async()=>{try{const child=await api('/api/v1/tasks?request_id='+encodeURIComponent(task.next_task_id));if(generation===state.generation)taskCard(child);}catch(error){if(generation===state.generation)toast(error.message);}});card.append(next);}
  if(window.experienceUI)window.experienceUI.attach(card,task);
  if(task.kind==='capability_gap'){const btn=element('button','gap-button','查看码道开发');btn.addEventListener('click',()=>{document.querySelector('[data-page=insights]').click();$('tab-development').click();});card.append(btn);}
  if(window.cockpit)window.cockpit.task(task);
  renderTrace(task);if(window.personalizationGraph)window.personalizationGraph.highlight(task);$('messages').scrollTop=$('messages').scrollHeight;return card;
}
async function loadNextTask(task,generation){
  if(!task.next_task_id||state.shownChildren.has(task.next_task_id))return;
  const child=await api('/api/v1/tasks?request_id='+encodeURIComponent(task.next_task_id));
  if(generation!==state.generation)return;state.shownChildren.add(task.next_task_id);taskCard(child);
}
function recoveryButton(card,requestId,generation){const button=element('button','', '查询原任务');button.addEventListener('click',async()=>{try{const task=await api('/api/v1/tasks?request_id='+encodeURIComponent(requestId));if(generation!==state.generation)return;taskCard(task);await loadNextTask(task,generation);await refreshMemories();button.remove();}catch(error){if(generation===state.generation)toast(error.message);}});card.append(button);}
async function refreshMemories(){if(window.cockpit)window.cockpit.refresh();const generation=state.generation;if(window.experienceUI)await window.experienceUI.refresh();const data=await api('/api/v1/memories');if(generation!==state.generation)return;$('memories').replaceChildren();$('memory-count').textContent=data.memories.length;if(!data.memories.length){$('memories').append(element('div','empty','这里还没有场景。先通过对话教小星一个。'));return;}for(const memory of data.memories){const spec=memory.spec,card=element('div','memory-card'+(memory.enabled?'':' disabled'));const title=element('div','memory-title',spec.name);title.append(element('small','', 'v'+memory.version+(memory.enabled?'':' · 已停用')));card.append(title,element('div','memory-description',sceneSummary(spec)),element('div','memory-meta','用户确认 · '+new Date(memory.updated_at*1000).toLocaleString('zh-CN')));const actions=element('div','memory-buttons');const apply=element('button','', '使用');apply.disabled=!memory.enabled;apply.addEventListener('click',()=>fill(spec.type==='household'?'我'+spec.trigger+'了':'进入'+spec.name+'状态，帮我准备一下。'));const edit=element('button','', '纠正');edit.addEventListener('click',()=>fill(sceneEditText(spec)));const toggle=element('button','',memory.enabled?'停用':'启用');toggle.addEventListener('click',async()=>{toggle.disabled=true;try{await api('/api/v1/memories/'+memory.id,'PATCH',{enabled:!memory.enabled,expected_version:memory.version});if(generation===state.generation)await refreshMemories();}catch(error){if(generation===state.generation)toast(error.message);}finally{toggle.disabled=false;}});const remove=element('button','danger','忘记');remove.addEventListener('click',async()=>{if(!confirm('删除「'+spec.name+'」？后续计划将不再使用这条记忆。'))return;try{await api('/api/v1/memories/'+memory.id,'DELETE');if(generation===state.generation){await refreshMemories();toast('已删除这条场景记忆。');}}catch(error){if(generation===state.generation)toast(error.message);}});actions.append(apply,edit,toggle,remove);card.append(actions);$('memories').append(card);}}
function fill(text){if($('manage-dialog')?.open)$('manage-dialog').close();$('message').value=text;$('message').focus();}
function newSession(){if(window.cockpit)window.cockpit.resetTask();state.shownChildren.clear();$('current-resting').value='unknown';if(window.personalizationGraph)window.personalizationGraph.reset();state.session=crypto.randomUUID();state.generation++;state.busy=false;$('send').disabled=!state.identity;$('messages').replaceChildren();$('trace').replaceChildren(element('p','subtle','新对话已开始，已确认的长期场景仍然保留。'));$('session-label').textContent='新会话';bubble('assistant','新对话开始了。我会读取当前账号确认过的场景。');}
async function connect(token){state.generation++;state.shownChildren.clear();if(window.experienceUI)window.experienceUI.reset();if(window.personalizationGraph)window.personalizationGraph.reset();if(window.developmentDemo)window.developmentDemo.reset();state.token=token;state.identity=null;state.busy=false;$('send').disabled=true;$('memories').replaceChildren();$('memory-count').textContent='0';$('trace').replaceChildren();$('messages').replaceChildren();const generation=state.generation;try{const identity=await api('/api/v1/me');if(generation!==state.generation)return;state.identity=identity;if(window.cockpit)window.cockpit.connected();if(window.experienceUI)window.experienceUI.connected();state.session=crypto.randomUUID();$('planner-badge').textContent=identity.planner==='agentarts'?'AgentArts 规划':'本地规则模式';$('device-badge').textContent=identity.mode==='virtual_home'?'虚拟家庭':identity.mode==='preview'?'设备未连接':'设备状态需实时查询';$('understanding-badge').textContent=identity.understanding==='maas'?(identity.understanding_model||'MaaS')+' · 对话理解':identity.understanding==='agentarts'?'AgentArts 对话理解':'本地受限理解';$('identity-note').textContent=identity.label+' · 场景按账号隔离';$('mode-note').textContent=identity.mode==='virtual_home'?'虚拟家庭：软件状态可执行、可回读；演示住户与实体设备分开。':identity.mode==='preview'?'本机体验：场景保存真实生效；仅生成计划，不控制实体设备。':'动作经 Product Agent 授权与回读；当前不代表设备在线。';if(identity.understanding==='maas')$('mode-note').textContent+=' 当前输入和本账号场景由华为云 MaaS 处理。';$('token').value='';$('send').disabled=false;showWelcome(identity);await refreshMemories();}catch(error){if(generation===state.generation){state.token='';toast(error.message);}}}
$('composer').addEventListener('submit',async event=>{event.preventDefault();const text=$('message').value.trim();if(!text||!state.identity||state.busy)return;const generation=state.generation,requestId=crypto.randomUUID();state.busy=true;$('send').disabled=true;$('composer-note').textContent='请求已发送，正在等待解析结果…';$('message').value='';bubble('user',text);try{const task=await api('/api/v1/requests','POST',{request_id:requestId,session_id:state.session,device_id:state.device||'',text,conditions:window.experienceUI?window.experienceUI.conditions():{}});if(generation!==state.generation)return;taskCard(task);await loadNextTask(task,generation);await refreshMemories();}catch(error){if(generation!==state.generation)return;const card=bubble('assistant',error.name==='AbortError'?'请求结果暂时不确定。请查询原任务，不要重复提交。':error.message);recoveryButton(card,requestId,generation);}finally{if(generation===state.generation){state.busy=false;$('current-resting').value='unknown';$('send').disabled=false;$('composer-note').textContent='保存记忆前会请你确认';}}});
$('message').addEventListener('keydown',event=>{if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();$('composer').requestSubmit();}});
$('new-session').addEventListener('click',()=>{if(state.identity)newSession();});
$('login').addEventListener('submit',event=>{event.preventDefault();connect($('token').value.trim());});
$('account').addEventListener('change',()=>{const account=state.accounts.find(a=>a.id===$('account').value);if(account)connect(account.token);});
document.querySelectorAll('[data-example]').forEach(button=>button.addEventListener('click',()=>fill(button.dataset.example)));
(async()=>{$('send').disabled=true;try{const health=await fetch(APP_BASE+'health',{cache:'no-store'}).then(r=>r.json());$('planner-badge').textContent=health.planner==='agentarts'?'AgentArts 规划':'本地规则模式';if(health.mode==='preview'||health.mode==='virtual_home'){const response=await fetch(APP_BASE+'api/v1/preview-accounts',{cache:'no-store'});if(!response.ok)throw new Error('体验身份暂时不可用');const data=await response.json();state.accounts=data.accounts;$('account').hidden=false;$('login').hidden=true;for(const account of state.accounts){const option=element('option','',account.label);option.value=account.id;$('account').append(option);}await connect(state.accounts[0].token);}}catch(error){toast(error.message);}})();

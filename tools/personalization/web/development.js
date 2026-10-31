'use strict';
(()=>{
  let jobs=[], selected='', generation=0, poll=null, snapshot=null, file='', signature='', pending=null, requestSequence=0, verificationSignature='', cleared=false, replayTimer=null, replayCount=null, animationFrames=[], animationIndex=0, animationPaused=false;
  const statusLabels={RUNNING:'真实开发进行中',CHECKING:'检查环境',FAILED:'开发失败 · 现场保留',BLOCKED:'启动受阻',UNKNOWN:'过程已中断 · 不自动重跑',READY_FOR_ACTIVATION:'独立验收通过 · 待确认接入',ACTIVATED:'已接入虚拟家庭'};
  const defaults={energy_scheduler:'为这个家开发用电调度能力：协调洗衣机、洗碗机和热水器，遵守总功率上限与住户安静时段，优先安排紧急设备，在可行时选择低价时段。无法安排时明确延后，不能漏掉设备。',brightness:'开发0–100%的虚拟灯光亮度调节，保留原来的开关和控制模式。'};
  function framesFor(value){
    const frames=[{stage:0,count:0,lines:0,cases:0,caption:'需求进入本次任务工作区'}];
    const records=(value.records||[]).filter(r=>r.kind!=='host');
    const code=(value.files||[]).find(f=>f.candidate)?.content||'';
    let generated=false;
    records.forEach((r,i)=>{
      if(r.kind==='tool'&&/write|edit/i.test(r.label||''))generated=true;
      frames.push({stage:generated?2:1,count:i+1,lines:generated?3:0,cases:0,caption:r.kind==='user'?'展示当时提交的真实任务':r.label||'码道公开回复'});
    });
    // Files are original saved bytes. The reveal pace is presentation time, never a claimed generation timestamp.
    const total=code.split('\n').length;
    if(code)for(let lines=12;lines<total+12;lines+=12)frames.push({stage:2,count:records.length,lines:Math.min(lines,total),cases:0,caption:'展开已保存源码 · '+Math.min(lines,total)+' / '+total+' 行（展示节奏）'});
    const tests=value.verification?.cases||[];
    if(value.verification){frames.push({stage:3,count:records.length,lines:total,cases:0,caption:'宿主独立编译与契约检查记录'});for(let n=8;n<tests.length+8;n+=8)frames.push({stage:3,count:records.length,lines:total,cases:Math.min(n,tests.length),caption:'展示实际测试记录 · '+Math.min(n,tests.length)+' / '+tests.length});}
    frames.push({stage:4,count:records.length,lines:total,cases:tests.length,caption:value.verification?(value.verification.passed?'原会话独立验收通过；接入仍需确认':'原会话验证失败；保留现场，未接入'):'原会话最终状态；缺失的编译或逐项日志不会补造'});
    return frames;
  }
  function presentation(value){
    if(replayCount===null)return value;
    const frame=animationFrames[animationIndex];if(!frame)return value;
    return {...value,records:value.records.filter(r=>r.kind!=='host').slice(0,frame.count),files:frame.stage<2?value.files.filter(f=>!f.candidate&&f.path==='request.txt'):value.files.map(f=>f.candidate?{...f,content:f.content.split('\n').slice(0,frame.lines).join('\n')}:f),verification:frame.stage<3?null:value.verification?{...value.verification,steps:frame.cases<value.verification.cases.length?value.verification.steps.slice(0,2):value.verification.steps,cases:value.verification.cases.slice(0,frame.cases)}:null,legacy_acceptance:frame.stage<4?null:value.legacy_acceptance};
  }
  function drawAnimation(value){
    const replay=replayCount!==null,frame=replay?animationFrames[animationIndex]:null;
    $('development-view').classList.toggle('animation-playing',replay);
    const running=['RUNNING','CHECKING'].includes(value?.status);
    let stage=frame?.stage??(!value?-1:value.verification||value.legacy_acceptance?4:value.files?.some(f=>f.candidate)?2:value.records?.some(r=>r.kind!=='host')?1:0);
    if(!replay&&running&&value.process?.phase?.includes('VERIF'))stage=3;
    $('development-animation-mode').textContent=replay?(animationPaused?'Ⅱ 历史演示已暂停':'▶ '+(value.source==='CODEARTS_LIVE'?'真实记录':'软件夹具')+'动画 · 非实时开发'):running?'● 实时过程 · 跟随服务器记录':value?'历史结果 · 可点击动画演示':'等待需求';
    $('development-animation-counter').textContent=replay?(animationIndex+1)+' / '+animationFrames.length+' 镜头':Math.max(0,stage+1)+' / 5 阶段';
    $('development-animation-caption').textContent=frame?.caption||(running?'等待真实输出时只显示活动动画；阶段不会按计时器虚假完成。':'点击“演示真实开发过程”，逐步观看真实记录；不消耗新模型额度。');
    $('development-pipeline').style.setProperty('--dev-stage',Math.max(0,stage));
    $('development-pipeline').classList.toggle('is-moving',(running||replay)&&!animationPaused);
    document.querySelectorAll('[data-dev-stage]').forEach((n,i)=>{n.classList.toggle('stage-done',i<stage);n.classList.toggle('stage-active',i===stage);n.classList.toggle('stage-failed',i===stage&&stage===4&&['FAILED','BLOCKED','UNKNOWN'].includes(value?.status));});
    $('pause-development-animation').disabled=!replay;
    $('pause-development-animation').textContent=animationPaused?'继续动画':'暂停动画';
  }
  function scheduleFrame(){clearTimeout(replayTimer);if(animationPaused||replayCount===null)return;replayTimer=setTimeout(()=>{if(!snapshot||!visible()){stopAnimation();return;}if(animationIndex<animationFrames.length-1){const previous=animationFrames[animationIndex].stage;animationIndex++;if(previous<2&&animationFrames[animationIndex].stage>=2)file=snapshot.files.find(f=>f.candidate)?.path||file;signature='';draw();scheduleFrame();}else{stopAnimation();draw();}},1100/Number($('development-animation-speed').value||1));}
  function stopAnimation(){clearTimeout(replayTimer);replayCount=null;animationPaused=false;animationFrames=[];animationIndex=0;}
  function visible(){return !$('development-view').hidden&&!$('insights-page').hidden;}
  function clear(){clearTimeout(poll);poll=null;}
  function editor(){
    const files=(snapshot?presentation(snapshot).files:[])||[], selectedFile=files.find(f=>f.path===file)||files.find(f=>f.candidate)||files[0];
    file=selectedFile?.path||'';
    $('development-files').replaceChildren();
    for(const f of files){const b=element('button',f.path===file?'selected':'',f.path);b.addEventListener('click',()=>{file=f.path;editor();});$('development-files').append(b);}
    $('development-code-meta').textContent=selectedFile?selectedFile.path+' · '+selectedFile.bytes+' B · SHA '+(selectedFile.sha256?.slice(0,12)||'不完整'):'工作区尚无可读文件';
    $('development-file-state').textContent=selectedFile?.candidate?(selectedFile.accepted?'与验收源码一致':'候选 · 未确认接入'):'只读 · 脱敏视图';
    if(replayCount!==null&&selectedFile?.candidate)$('development-file-state').textContent='历史源码展开 · SHA对应完整原文件';
    const content=selectedFile?.content||'候选尚未生成。';if($('development-candidate-code').textContent!==content)$('development-candidate-code').textContent=content;
  }
  function draw(){
    if(!snapshot)return;
    const value=presentation(snapshot), job=jobs.find(j=>j.id===selected), terminal=$('development-terminal');
    if(job&&job.status!==value.status){
      job.status=value.status;
      const option=Array.from($('development-session').options).find(o=>o.value===selected);
      if(option)option.textContent=job.label+' · '+(job.source==='CODEARTS_LIVE'?(statusLabels[value.status]||value.status):'仅本机验收')+' · '+new Date(job.created_at*1000).toLocaleString('zh-CN');
    }
    const nearBottom=terminal.scrollHeight-terminal.scrollTop-terminal.clientHeight<80;
    drawAnimation(value);const rows=value.records, next=JSON.stringify(rows);
    if(next!==signature){$('development-terminal').classList.remove('output-arrived');void $('development-terminal').offsetWidth;$('development-terminal').classList.add('output-arrived');
      const oldScroll=terminal.scrollTop;signature=next;terminal.replaceChildren();
      for(const row of rows){
        const block=element('article','terminal-record terminal-'+row.kind);
        const heading=element('header','');heading.append(element('b','',row.kind==='user'?'❯ 你 → 码道':row.kind==='host'?'宿主 · '+(row.status||'监督记录'):row.label),element('span','',row.status||''));
        block.append(heading,element('pre','',row.text||'（此工具未返回公开文本）'));terminal.append(block);
      }
      if(!rows.length)terminal.append(element('p','terminal-empty',replayCount!==null?'动画开始：任务进入工作区，下一阶段展示原始公开输出。':value.status==='RUNNING'?'真实进程正在运行，等待第一条公开输出…':'此记录没有保存可展示的 CLI 输出，不补写历史日志。'));
      if(value.truncated)terminal.append(element('p','terminal-empty','记录过长，当前仅显示最近200项或前8MB；此视图不作为完整会话验收。'));
      terminal.scrollTop=$('development-follow').checked&&nearBottom?terminal.scrollHeight:oldScroll;
    }
    $('development-process').textContent=(value.source!=='CODEARTS_LIVE'?'软件验收夹具':value.status==='RUNNING'?(value.process?.phase||'正在启动真实进程'):(statusLabels[value.status]||value.status))+(value.process?.cli_exit_code!=null?' · CLI退出 '+value.process.cli_exit_code:'');
    if(replayCount!==null)$('development-process').textContent=animationFrames[animationIndex].caption;
    $('development-command').textContent=value.command;
    $('development-verify-command').textContent=value.verification_command||'本会话尚无独立验证命令记录';
    $('development-demo-summary').textContent=(value.source!=='CODEARTS_LIVE'?'本机验收夹具 · 非码道真实调用':replayCount!==null?'▶ 历史回放 · 非实时调用':value.status==='RUNNING'?'● 实时现场':'◷ 历史真实记录 · 只读')+(value.source==='CODEARTS_LIVE'&&replayCount===null?' · '+(statusLabels[value.status]||value.status):'')+(value.session_id?' · '+value.session_id:'');
    $('development-boundary').textContent=value.boundary+' 页面展示真实 headless CLI 公开输出；不是远程桌面或模型内部思维链。';
    editor();
    const host=$('development-host-events');host.replaceChildren();
    for(const r of value.records.filter(r=>r.kind==='host'))host.append(element('p','host-event',r.text));
    const tests=$('development-test-result');
    const verification=value.verification, nextVerification=JSON.stringify([verification,value.legacy_acceptance]);
    const verificationChanged=nextVerification!==verificationSignature;verificationSignature=nextVerification;
    if(verificationChanged)tests.replaceChildren();
    $('development-verification-state').textContent=verification?(verification.current_bytes_match?(verification.passed?'✓ 验证通过':'✕ 验证失败'):'⚠ 源码已变化，报告不可作为当前验收'):value.legacy_acceptance?'历史验收 · 无逐项终端记录':'尚未完成独立验证';
    if(replayCount!==null&&animationFrames[animationIndex].stage===3)$('development-verification-state').textContent='原验证报告逐项展开中';
    if(verification&&verificationChanged){
      for(const step of verification.steps)tests.append(element('p',step.passed?'test-pass':'test-fail',(step.passed?'✓ ':'✕ ')+step.name+' — '+step.detail));
      tests.append(element('p','',verification.cases.filter(c=>c.passed).length+'/'+verification.cases.length+' 项已记录结果；点击查看输入和实际输出。'));
      for(const c of verification.cases){const detail=element('details','verification-case');detail.append(element('summary',c.passed?'test-pass':'test-fail',(c.passed?'✓ ':'✕ ')+c.name),element('p','',c.detail||'实际候选通过受限解释器运行，结果经独立断言核对。'),element('pre','','输入\n'+c.input+'\n\n实际输出\n'+c.output));tests.append(detail);}
    }else if(!verification&&value.legacy_acceptance&&verificationChanged){tests.append(element('p','',value.legacy_acceptance.test_count+' 项历史验收记录。此旧会话没有保存编译及逐项输出，不生成虚假的终端补录。'));}
    $('development-result').textContent=replayCount!==null?animationFrames[animationIndex].caption:value.detail;
    const actions=$('development-demo-actions');actions.replaceChildren();
    if(value.status==='READY_FOR_ACTIVATION'&&replayCount===null){
      const b=element('button','primary','确认接入已验收能力');b.disabled=!!verification&&!verification.current_bytes_match;
      b.addEventListener('click',async()=>{const id=selected,epoch=generation,owner=state.generation;b.disabled=true;try{await api('/api/v1/development/jobs/'+id+'/activation','POST',{approved:true});if(epoch===generation&&owner===state.generation)await window.cockpit.refresh();}catch(e){if(epoch===generation)toast(e.message);}});actions.append(b);
    }
    if(value.status==='ACTIVATED'&&(job?.capability||'brightness')==='brightness'){
      const b=element('button','','试用亮度能力');b.addEventListener('click',()=>{document.querySelector('nav [data-page=home]').click();fill('书房灯亮度调到60%');});actions.append(b);
    }
  }
  async function load(){
    clear();if(!selected||!state.identity||!visible())return;
    const id=selected,epoch=generation,owner=state.generation,sequence=++requestSequence;
    try{
      const value=await api('/api/v1/development/jobs/'+id+'/workbench');
      if(epoch!==generation||owner!==state.generation||id!==selected||sequence!==requestSequence)return;
      snapshot=value;draw();
      if(['RUNNING','CHECKING'].includes(value.status)&&visible())poll=setTimeout(load,1200);
    }catch(e){if(epoch===generation&&owner===state.generation){$('development-demo-summary').textContent='现场读取失败：'+e.message+'；不会自动重启开发。';if(visible())poll=setTimeout(load,5000);}}
  }
  function renderJobs(values){
    jobs=values;const target=$('development-session');
    if(!jobs.some(j=>j.id===selected))selected=cleared?'':(jobs.find(j=>['RUNNING','CHECKING'].includes(j.status)))?.id||'';
    if(pending?.submitted&&jobs.some(j=>j.id===pending.submitted)){selected=pending.submitted;pending=null;generation++;signature='';file='';}
    target.replaceChildren();const empty=element('option','','新工作台 · 选择历史会话可查看');empty.value='';target.append(empty);
    for(const j of jobs){const option=element('option','',j.label+' · '+(j.source==='CODEARTS_LIVE'?(statusLabels[j.status]||j.status):'仅本机验收')+' · '+new Date(j.created_at*1000).toLocaleString('zh-CN'));option.value=j.id;target.append(option);}target.value=selected;
    if(!jobs.length){target.append(element('option','','暂无真实会话'));$('development-demo-summary').textContent='提交上方需求后启动真实码道，当前没有开发记录。';}
    $('development-jobs').textContent=jobs.length+' 条当前住户记录';
    if(selected&&replayCount===null)load();else if(!snapshot)$('development-demo-summary').textContent='工作台已就绪；点击开始开发，或选择历史会话。';
  }
  $('development-session').addEventListener('change',()=>{generation++;clear();stopAnimation();cleared=false;selected=$('development-session').value;file='';signature='';verificationSignature='';snapshot=null;if(!selected){$('clear-workbench').click();return;}load();});
  $('development-capability').addEventListener('change',()=>{$('development-brief').value=defaults[$('development-capability').value];});
  $('refresh-workbench').addEventListener('click',()=>load());
  $('expand-workbench').addEventListener('click',()=>{const expanded=$('development-view').classList.toggle('workbench-expanded');$('expand-workbench').textContent=expanded?'收起工作台 ⤡':'展开工作台 ⤢';});
  document.addEventListener('keydown',e=>{if(e.key==='Escape'){$('development-view').classList.remove('workbench-expanded');$('expand-workbench').textContent='展开工作台 ⤢';}});
  $('start-development').addEventListener('click',()=>{
    if(!state.identity||$('start-development').disabled)return;
    pending={capability:$('development-capability').value,brief:$('development-brief').value.trim(),owner:state.generation,request_id:crypto.randomUUID()};$('development-confirm').showModal();
  });
  $('cancel-development').addEventListener('click',()=>{pending=null;$('development-confirm').close();});
  $('confirm-development').addEventListener('click',async()=>{
    if(!pending||pending.owner!==state.generation)return;
    const request=pending,owner=state.generation;reset();cleared=false;selected=request.request_id;pending={submitted:request.request_id};$('development-brief').value=request.brief;snapshot={job_id:selected,status:'CHECKING',source:'CODEARTS_LIVE',records:[{kind:'user',label:'需求',status:'正在提交',text:request.brief}],files:[],command:'等待服务器确认真实进程启动',detail:'正在提交需求；收到服务器启动记录后显示实际进程状态。',boundary:'当前为请求提交阶段，尚不代表CLI已启动。'};draw();$('development-view').classList.add('workbench-expanded');$('expand-workbench').textContent='收起工作台 ⤡';$('development-confirm').close();$('start-development').disabled=true;
    try{const created=await api('/api/v1/development/jobs','POST',{request_id:request.request_id,capability:request.capability,brief:request.brief,approved:true});if(owner===state.generation){jobs=[created,...jobs.filter(j=>j.id!==created.id)];selected=created.id;await load();await window.cockpit.refresh();}}
    catch(e){if(owner===state.generation){toast(e.message);pending=null;await window.cockpit.refresh();}}
  });
  function reset(){generation++;clear();stopAnimation();drawAnimation(null);jobs=[];selected='';snapshot=null;file='';signature='';verificationSignature='';pending=null;$('development-confirm').close();$('development-terminal').replaceChildren(element('p','terminal-empty','等待当前住户的真实开发会话。'));$('development-files').replaceChildren();$('development-host-events').replaceChildren();$('development-test-result').replaceChildren();$('development-demo-actions').replaceChildren();$('development-session').replaceChildren();$('development-jobs').replaceChildren();$('development-candidate-code').textContent='候选尚未生成。';$('development-code-meta').textContent='尚未选择文件';$('development-file-state').textContent='只读';$('development-result').textContent='';$('development-verification-state').textContent='尚未执行';$('development-demo-summary').textContent='正在读取当前住户记录';$('development-process').textContent='尚未启动';$('development-command').textContent='等待启动 codearts run';$('development-brief').value=defaults[$('development-capability').value];}
  $('clear-workbench').addEventListener('click',()=>{const saved=jobs;reset();cleared=true;renderJobs(saved);$('development-demo-summary').textContent='当前展示已清空，服务器任务、历史和已接入能力保留。';});
  $('replay-workbench').addEventListener('click',async()=>{
    if(!snapshot){const job=jobs.find(j=>j.source==='CODEARTS_LIVE'&&['READY_FOR_ACTIVATION','ACTIVATED'].includes(j.status))||jobs.find(j=>!['RUNNING','CHECKING'].includes(j.status));if(!job){toast('还没有可回放的开发记录，请先选择或完成一次开发。');return;}selected=job.id;$('development-session').value=selected;await load();}
    if(!snapshot||['RUNNING','CHECKING'].includes(snapshot.status))return;
    clear();stopAnimation();animationFrames=framesFor(snapshot);animationIndex=0;replayCount=0;signature='';file='';
    $('development-view').classList.add('workbench-expanded');$('expand-workbench').textContent='收起工作台 ⤡';draw();scheduleFrame();
  });
  $('pause-development-animation').addEventListener('click',()=>{if(replayCount===null)return;animationPaused=!animationPaused;draw();scheduleFrame();});
  $('development-animation-speed').addEventListener('change',()=>scheduleFrame());
  window.addEventListener('pagehide',()=>{clear();stopAnimation();});
  window.developmentDemo={renderJobs,reset,framesFor};
})();

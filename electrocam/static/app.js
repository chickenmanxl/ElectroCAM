import {setupLimits,threadChoices} from './limits.js'
import {createMonitor} from './monitor.js'
import {setupLibrary} from './library.js'
import {readImportOptions,showReport,setDialect,setupPost} from './workflow.js'
import {viewer,feedColor} from './viewer.js'
const $=id=>document.getElementById(id)
const icons={
  tune:'M3 6h5m4 0h9M3 12h11m4 0h3M3 18h3m4 0h11M8 4h4v4H8ZM14 10h4v4h-4ZM6 16h4v4H6Z',
  folder:'M3 6a1 1 0 0 1 1-1h6l2 3h9v11H3Z',
  reset:'M3 11a9 9 0 1 1 2 7M3 4v7h7',
  download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
  upload:'M12 15V3M7 8l5-5 5 5M4 16v5h16v-5',
  chevron:'m6 9 6 6 6-6',play:'M6 4v16l13-8Z',pause:'M8 5v14m8-14v14',
  help:'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 3q-1 0-1 2m0 3v.1',
  cube:'m3 7 9-5 9 5v10l-9 5-9-5Zm0 0 9 5 9-5m-9 5v10',
  tool:'M5 5a7 3 0 1 1 14 0 7 3 0 1 1-14 0v9q7 5 14 0V5M9 16v5q3 2 6 0v-5',
  mask:'m2 10 10-6 10 6-10 6ZM2 15l10 6 10-6',
  sleeve:'M5 6a7 3 0 1 1 14 0 7 3 0 1 1-14 0v12q7 5 14 0V6',
  fit:'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5',plus:'M4 12h16M12 4v16',minus:'M4 12h16',
  grid:'M3 3h18v18H3ZM3 9h18M3 15h18M9 3v18m6-18v18',
  path:'M6 5h10a4 4 0 0 1 0 8H8a3 3 0 0 0 0 6h9m-3-3 3 3-3 3M6 5a2 2 0 1 0-4 0 2 2 0 1 0 4 0',
  eye:'M2 12q10-15 20 0-10 15-20 0M16 12a4 4 0 1 0-8 0 4 4 0 1 0 8 0',
  hide:'M3 3l18 18M2 12q10-15 20 0-10 15-20 0',close:'M5 5l14 14M5 19 19 5',stop:'M5 5h14v14H5Z'
}
function icon(k,size=17){
  return `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="${['play','stop'].includes(k)?'currentColor':'none'}" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${icons[k]}"/></svg>`
}
document.querySelectorAll('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon))
const view=viewer(), files={}, fields={}, monitor=createMonitor(save)
let lastDraw=0, replaySettings=null
let defaults, job, rows=[], result, current=0, timer, controller, speed=1, token, library
const roles=[
  ['stock','Workpiece','cube','#94bddf','Example · 12 × 8 × 2 mm'],
  ['tool','Active cathode','tool','#ffab65','Example · Ø2 × 4 mm cylinder'],
  ['mask','Fixed mask','mask','#b79aff','Optional · Add model'],
  ['sleeve','Tool insulation','sleeve','#60d9bf','Optional · Add model']
]
function models(){
  $('models').replaceChildren()
  $('legacyChoice').hidden=!!files.tool||$('exampleTool').value!=='stepped'
  roles[1][4]=$('exampleTool').value==='stepped'?'Legacy · Stepped tool':'Example · Ø2 × 4 mm cylinder'
  for(const [role,title,symbol,color,fallback] of roles){
    const optional=role==='mask'||role==='sleeve',empty=optional&&!files[role]
    const div=document.createElement('div')
    div.className='model'+(empty?' empty':'')
    div.innerHTML=`<button class="file" title="Import ${title}"><i style="color:${color}">${icon(symbol,21)}</i><span>${title}<small></small></span></button>
      <input type="file" hidden accept=".step,.stp,.stl,.obj,.3mf">
      <button title="Toggle ${title}" class="toggle">${icon(empty?'plus':'eye')}</button>`
    div.querySelector('small').textContent=files[role]?.name||fallback
    const input=div.querySelector('input')
    div.querySelector('.file').onclick=()=>input.click()
    input.onchange=()=>{
      if(input.files.length){
        files[role]=input.files[0]
        if(role==='tool'){$('tipDiameter').value='';setDialect()}
        models();dirty()
      }
    }
    const toggle=div.querySelector('.toggle')
    let visible=true
    view.show(role,true)
    toggle.onclick=()=>{
      if(empty)return input.click()
      visible=!visible;view.show(role,visible);toggle.innerHTML=icon(visible?'eye':'hide')
    }
    if(files[role]){
      const clear=document.createElement('button')
      clear.title=optional?'Remove':'Restore example model';clear.innerHTML=icon('close')
      clear.onclick=()=>{
        delete files[role]
        if(role==='tool'){$('tipDiameter').value=$('exampleTool').value==='stepped'?'1.9':'2';setDialect()}
        models();dirty()
      }
      div.append(clear)
    }
    $('models').append(div)
  }
}
function inputs(panel,labels){
  for(const [key,name] of Object.entries(labels)){
    const el=document.createElement('label')
    el.textContent=name
    const input=document.createElement('input')
    input.type='number';input.step='any';input.required=true
    fields[key]=input
    el.append(input);$(panel).append(el)
  }
}
inputs('start',{x:'X',y:'Y',z:'Z'})
inputs('grid',{pitch:'Voxel pitch',target:'Target gap',minimum:'Minimum gap'})
inputs('padding',{margin:'Window margin [mm]'})
inputs('wet',{conductivity:'Conductivity [S/m]',voltage:'Voltage [V]',radius:'Jet radius from axis [mm]',thickness:'Film depth [mm]'})
inputs('resistance',{anode_r:'Anode [µΩ·m²]',cathode_r:'Cathode [µΩ·m²]',film_r:'Passive film [µΩ·m²]',threshold:'Threshold [A/cm²]'})
inputs('material',{mass:'Molar mass [g/mol]',density:'Density [g/cm³]',charge:'Valence',efficiency:'Efficiency [0–1]'})
inputs('motion',{max_feed:'Feed cap [mm/min]',rapid:'Rapid [mm/min]'})
function region(){
  const local=$('scope').value==='window'
  $('padding').hidden=!local
  $('regionHelp').textContent=local
    ? 'Only nearby material dissolves. The outer faces block current. Compare larger margins, especially for a bath.'
    : 'Up to '+defaults.limits.cells.toLocaleString()+' cells. Use a moving window for larger parts or smaller pitch.'
}
$('scope').onchange=region
function preset(id,options,initial=''){
  const select=$(id)
  select.replaceChildren(new Option('Custom',''))
  for(const label of Object.keys(options))select.add(new Option(label,label))
  select.value=initial
  select.onchange=()=>{
    for(const [key,value] of Object.entries(options[select.value]||{}))fields[key].value=value
    dirty()
  }
  for(const key of Object.keys(Object.values(options)[0])){
    fields[key].oninput=()=>{select.value=''}
  }
}
function domain(){
  fields.radius.parentElement.hidden=$('domain').value!=='jet'
  fields.thickness.parentElement.hidden=$('domain').value==='bath'
  $('spreadControl').hidden=$('wetExtent').hidden=$('domain').value!=='jet'
  const radius=+fields.radius.value
  const spread=$('filmSpread').value===''?radius:+$('filmSpread').value
  $('wetExtent').textContent='Measured from the tool axis. Outer film radius '+Number((radius+spread).toFixed(4))+
    ' mm. Depth controls thickness above the stock. Zero spread stops at the jet edge.'
}
$('domain').onchange=domain
fields.radius.addEventListener('input',domain)
$('filmSpread').oninput=domain
$('exampleTool').onchange=()=>{$('tipDiameter').value='2';setDialect();models()}
function tab(id){
  document.querySelectorAll('[data-tab]').forEach(el=>{
    el.classList.toggle('selected',el.dataset.tab===id)
    $(el.dataset.tab).hidden=el.dataset.tab!==id
  })
  document.querySelector('.panels').scrollTop=0
}
document.querySelectorAll('[data-tab]').forEach(el=>el.onclick=()=>tab(el.dataset.tab))
function settings(){
  const obj={...readImportOptions(),domain:$('domain').value,scope:$('scope').value,start:[]}
  for(const [key,el] of Object.entries(fields)){
    if(el.closest('[hidden]') && el.closest('[hidden]')!==el.closest('section'))continue
    if(!el.checkValidity()){
      tab(el.closest('section').id);el.reportValidity()
      throw Error('Enter a number for '+el.parentElement.textContent)
    }
    if(['x','y','z'].includes(key))obj.start.push(+el.value)
    else obj[key]=+el.value
  }
  if(+$('threads').value)obj.threads=+$('threads').value
  for(const [key,id] of [['segment_length','segmentLength'],['film_spread','filmSpread']]){
    const input=$(id)
    if(id==='filmSpread'&&obj.domain!=='jet')continue
    if(!input.checkValidity()){
      tab(input.closest('section').id);input.reportValidity()
      throw Error('Check '+input.parentElement.textContent.trim())
    }
    if(input.value!=='')obj[key]=input.valueAsNumber
  }
  if(!files.tool)obj.example_tool=$('exampleTool').value
  return obj
}
function status(text,color='var(--teal)'){
  $('status').textContent=text;$('status').style.setProperty('--dot',color)
}
function dirty(){
  monitor.clear()
  pause()
  result=null;rows=[];current=0;job=null;token=null;replaySettings=null
  $('pilotKey').hidden=$('edgeKey').hidden=$('report').hidden=true
  $('cost').hidden=$('scopeStatus').hidden=true
  $('menu').hidden=$('output').hidden=$('message').hidden=true
  $('export').disabled=$('play').disabled=$('slider').disabled=true
  $('slider').value=0;$('slider').max=0
  $('project').textContent=library?.name()||files.stock?.name||'Custom job'
  status('Inputs changed · Preview out of date','#ffc56f')
  $('frameLabel').textContent='Awaiting preview'
  for(const k of ['gap','amps','time','volume','values','coords','stats'])$(k).textContent='—'
  $('chart').width=$('chart').width
}
document.querySelector('.panels').addEventListener('input',()=>{
  $('switching').value='dry'
  dirty()
})
$('dialect').onchange=setDialect
function resetFeedback(){
  $('autoZ').checked=$('variableOvercut').checked=false
  $('zGoal').value='floor'
  $('wallDepth').value=$('initialZLift').value=''
  $('correctionLimit').value='0.25'
}
function resetSource(dialect){
  resetFeedback()
  $('edgeSide').value='off'
  $('tipDiameter').value=files.tool?'':$('exampleTool').value==='stepped'?'1.9':'2'
  $('measurement').value=''
  $('calibration').value='side_overcut'
  $('dialect').value=dialect;setDialect()
  $('powerZ').value=$('retractZ').value=''
  $('powerDwell').checked=false;$('dwellUnit').value='s'
  $('switching').value='dry'
}
$('millExample').onclick=()=>loadExample('milling')
$('edgeExample').onclick=()=>loadExample('edge')
$('fieldExample').onclick=()=>loadExample('field')
async function loadExample(type){
  if(!confirm('Replace the current program with this sample? The assembly and process settings will stay as they are.'))return
  try{
    const response=await fetch(type+'-example.nc')
    if(!response.ok)throw Error('Could not load sample program')
    const example=await response.text()
    if(controller)return
    library.reset();library.clearReadings();resetSource('mill');$('code').value=example;dirty()
    if(type!=='milling'){
      $('edgeSide').value='inside'
      $('calibration').value='slot_width'
      $('measurement').value='2.2'
      if(type==='field'){
        $('edgeSide').value='wall_right'
        $('variableOvercut').checked=$('autoZ').checked=true
        $('wallDepth').value='0.15'
      }
      setDialect()
    }
    $('project').textContent=type[0].toUpperCase()+type.slice(1)+' example'
  }catch(error){fail(error)}
}
$('openCode').onclick=()=>$('codeFile').click()
$('codeFile').onchange=async e=>{
  const file=e.target.files[0]
  if(!file)return
  const program=await file.text()
  if(controller)return
  $('switching').value='dry'
  resetFeedback();$('edgeSide').value='off';setDialect()
  $('retractZ').value=''
  $('powerDwell').checked=false
  $('code').value=program;dirty();$('project').textContent=library.name()||file.name;e.target.value=''
}
async function reset(startup=false){
  library.reset();library.clearReadings()
  for(const k in files)delete files[k]
  $('exampleTool').value='cylinder'
  $('segmentLength').value='1'
  $('filmSpread').value=''
  models()
  resetSource("mill")
  const s=defaults.settings
  for(const k in fields)fields[k].value=s[k]??s.start['xyz'.indexOf(k)]
  $('threads').value='0'
  $('scope').value=s.scope;region()
  preset('metal',defaults.materials,'Iron · Fe(II)')
  preset('solution',defaults.electrolytes)
  $('domain').value=s.domain;domain();$('code').value=defaults.code
  if(startup){
    try{await library.startup()}
    catch(error){console.error(error);$('projects').title='Host storage unavailable. Open to retry.'}
    // The built-in sample is a tool-center program with its own heights.
    $('dialect').value='mill';$('edgeSide').value='off';$('autoZ').checked=false
    $('powerZ').value='';$('powerDwell').checked=false
    region();domain();setDialect()
  }
  $('project').textContent='Serpentine pass';tab('assembly');await execute('preview')
}
$('reset').onclick=()=>{if(confirm('Replace current inputs and results with the example?'))reset()}
$('help').onclick=()=>$('guide').showModal()
$('closeGuide').onclick=()=>$('guide').close()
function clock(sec){
  const n=Math.floor(sec)
  return [Math.floor(n/60),n%60].map(x=>String(x).padStart(2,'0')).join(':')
}
function display(index){
  current=index
  const r=rows[index-1],pos=r?.end||job.start
  const path=rows.length?rows.map(r=>[r.end,r.feed,r.mode,r.powered]):job.path
  const max=path.reduce((value,p)=>Math.max(value,p[1]),.0001)
  let surfaceIndex=index
  while(surfaceIndex&&!rows[surfaceIndex-1].mesh)surfaceIndex--
  const keyframe=rows[surfaceIndex-1]||job
  const final=!!result&&index===rows.length
  if(!controller||$('monitor').hidden||!index||final){
    view.frame(pos,keyframe.mesh,path,max,final?null:keyframe.window)
  }
  const notes=[]
  if(final){
    if(result.simplified)notes.push('Simplified display · STL at full pitch')
    else if(job.window)notes.push('Full workpiece')
  }else if(job.window&&!$('voxelToggle').classList.contains('active')){
    notes.push('Original stock · Select the cube to see local removal')
  }else{
    if(job.window)notes.push('Moving window')
    if(index){
      notes.push(surfaceIndex?'Stock at segment '+surfaceIndex:'Initial stock')
      if(keyframe.simplified)notes.push('Simplified')
      if(index>surfaceIndex)notes.push((r.removed-(keyframe.removed||0)).toFixed(4)+' mm³ removed since')
    }
  }
  $('scopeStatus').hidden=!notes.length
  $('scopeStatus').textContent=notes.join(' · ')
  $('gap').textContent=(r?.minimum??job.gap).toFixed(3)
  $('gap').style.color=(r?.minimum??job.gap)<+fields.minimum.value?'#ff9377':''
  $('amps').textContent=r?r.amps.toFixed(2):'—'
  $('volume').textContent=r?r.removed.toFixed(3):'0.000'
  $('time').textContent=clock(r?.elapsed||0)
  $('coords').textContent=pos.map((x,i)=>'XYZ'[i]+' '+x.toFixed(3)).join('  ')+' mm'
  $('slider').max=rows.length;$('slider').value=index
  $('frameLabel').textContent=rows.length?`Segment ${index} / ${rows.length}`:'Toolpath preview'
  $('values').textContent=r?`L${r.line} · ${r.powered?'ON':'OFF'} · ${r.mode==='G4'?'Dwell':(r.mode==='G0'?job.rapid:r.feed).toFixed(3)+' mm/min'} · ${r.gap.toFixed(3)} mm`:
    rows.length?'Start':path.length+' motion blocks'
  $('stats').textContent=job.shape.join(' × ')+' cells'
  $('legendTitle').textContent=rows.length?'Simulated feed':'Programmed feed'
  $('ticks').innerHTML=[0,.25,.5,.75,1].map(t=>'<span>'+Number((t*max).toPrecision(3))+'</span>').join('')
  const c=$('chart'),ctx=c.getContext('2d')
  c.width=c.clientWidth*2;c.height=60
  const width=c.width/path.length
  path.forEach((p,i)=>{
    const t=p[1]/max,h=5+50*t
    ctx.fillStyle=feedColor(t);ctx.globalAlpha=rows.length&&i>=index ? .28 : .82
    ctx.fillRect(width*i,60-h,Math.max(1,width-2),h)
  })
}
function accept(data,replay){
  if(data.kind==='cached'){token=data.token;return}
  if(data.kind==='error')throw Error(data.message)
  monitor.update(data)
  if(data.kind==='queued')status('Waiting for worker…')
  if(data.kind==='starting')status('Starting worker…')
  if(data.kind==='setup')status('Voxelizing…')
  if(data.kind==='model'&&!data.pilot)status('Building preview…')
  if(data.kind==='planning'){
    status('Measuring dissolution · 1/2 · '+Math.floor(100*data.progress)+'%')
  }else if(data.kind==='preview'){
    job=data;view.load(job);display(0);showReport(job)
    const count=shape=>shape.reduce((n,x)=>n*x,1).toLocaleString()
    $('cost').hidden=false
    $('cost').textContent=count(job.shape)+' solve grid cells'+
      (job.window?' · '+count(job.export_shape)+' at export':'')
    if(job.spacing)$('cost').textContent+=' · '+Number(job.spacing.toFixed(4))+' mm segment target'
    if(data.gap<+fields.minimum.value){
      throw Error('Initial gap is below the minimum. Check the tool start, pitch and coordinate frames.')
    }
    status(data.program.feedback?.stage==='corrected'?'Checking revised path · 2/2':'Geometry loaded…')
  }else if(data.kind==='step'){
    rows.push(data)
    if(replay)return
    if(data.mesh||performance.now()-lastDraw>120){
      display(rows.length);lastDraw=performance.now()
    }
    status((job.program.feedback?'Checking revised path · 2/2 · ':'Simulating · ')+Math.floor(data.progress*100)+'%')
  }else if(data.kind==='rebuild'){
    status('Rebuilding full workpiece…')
  }else if(data.kind==='done'){
    result=data;rows.at(-1).mesh=data.mesh;display(rows.length)
    $('result').value=data.code;$('output').hidden=false;$('export').disabled=false
    showReport(job,result)
    status('Finalizing results…')
  }
}
function fail(err){
  const cancelled=err.name==='AbortError'
  status(cancelled?'Cancelled':'Check job',cancelled?'#ffc56f':'#ff9377')
  $('message').hidden=false
  const match=err.message.match(/^Line (\d+):/)
  if(match&&!cancelled){
    tab('program')
    const source=$('code'),lines=source.value.split('\n'),i=+match[1]-1
    const offset=lines.slice(0,i).reduce((a,b)=>a+b.length+1,0)
    requestAnimationFrame(()=>{
      source.focus()
      source.setSelectionRange(offset,offset+(lines[i]?.length||0))
      source.scrollTop=Math.max(0,(i-3)*parseFloat(getComputedStyle(source).lineHeight))
    })
  }
  monitor.fail(cancelled,err.message)
  $('message').textContent=cancelled?'Simulation cancelled. Export is disabled.':err.message
}
async function consume(response,task,replay){
  const reader=response.body.pipeThrough(new TextDecoderStream()).getReader()
  let parts=[],received=false,truncated=false
  while(true){
    const {value,done}=await reader.read()
    if(done)break
    // Assemble each record once, even when the STL spans thousands of reads.
    const lines=value.split('\n')
    for(let i=0;i<lines.length-1;i++){
      parts.push(lines[i])
      let row
      try{row=JSON.parse(parts.join(''))}catch{
        // A resource cutoff can interrupt a mesh record just before its error row.
        if(truncated)throw Error('Invalid simulation stream')
        truncated=true;parts=[];continue
      }
      if(truncated&&row.kind!=='error')throw Error('Invalid simulation stream')
      accept(row,replay);parts=[];received=true
    }
    parts.push(lines.at(-1))
  }
  if(truncated||!received||parts.join('').trim()||!job||(task==='run'&&!result))throw Error('Simulation stream ended early')
}

async function restore(item,name){
  region();domain();setDialect();models()
  if(item)library.clearReadings()
  dirty()
  if(name)$('project').textContent=name
  if(item?.run){
    try{
      const cfg=settings()
      // Old results predate the explicit built-in tool choice.
      if(!('example_tool' in item.settings))delete cfg.example_tool
      if(JSON.stringify(cfg)!==JSON.stringify(item.settings)){
        throw Error('The saved inputs have changed. Run again to refresh the results.')
      }
      await execute('run',item)
    }catch(error){fail(error)}
  }else await execute('preview')
}

async function execute(task,replay=null){
  if(controller)return
  const name=$('project').textContent
  dirty();$('project').textContent=name
  monitor.begin(task,!!replay,defaults.limits)
  controller=new AbortController()
  const lock=[...document.querySelectorAll('.panels input,.panels select,.panels button,.panels textarea,#reset,#preview,#projects')]
  $('run').innerHTML=icon('stop')+'Cancel'
  status(replay?'Loading saved run…':'Voxelizing…')
  try{
    const cfg=settings()
    lock.forEach(el=>el.disabled=true)
    let response
    if(replay){
      response=await fetch('api/library/'+replay.id+'/result?revision='+replay.revision,
                           {headers:{'X-ElectroCAM':'1'},signal:controller.signal})
    }else{
      const form=new FormData()
      form.append('settings',JSON.stringify(cfg));form.append('code',$('code').value)
      for(const [k,v] of Object.entries(files))form.append(k,v)
      response=await fetch('api/'+task,{method:'POST',headers:{'X-ElectroCAM':'1','X-ElectroCAM-Cache':'1','X-ElectroCAM-Monitor':'1'},
                                       body:form,signal:controller.signal})
    }
    if(!response.ok)throw Error((await response.json()).detail||response.statusText)
    await consume(response,task,replay)
    monitor.complete()
    const report=result?.feedback
    if(report?.residual_mm>0)status('Through cut incomplete · metal remains','#ffc56f')
    else if(report?.unmeasured)status('Simulation complete · check Z measurements','#ffc56f')
    else status(replay?'Saved simulation':task==='run'?'Simulation complete':'Preview ready')
    if(replay){token=replay.run;replaySettings=replay.settings}
  }catch(err){
    controller.abort()
    result=null;token=null;$('export').disabled=true;$('output').hidden=true
    if(job&&rows.length)display(rows.length)
    fail(err)
  }
  finally{
    controller=null;lock.forEach(el=>el.disabled=false)
    $('play').disabled=$('slider').disabled=!rows.length
    $('run').innerHTML=icon('play')+'Run simulation'
  }
}
function switchView(showStatus){
  $('monitor').hidden=!showStatus
  if(showStatus)monitor.scroll()
  for(const [id,selected] of [['showStatus',showStatus],['show3d',!showStatus]]){
    $(id).classList.toggle('selected',selected)
    $(id).setAttribute('aria-pressed',String(selected))
  }
  if(!showStatus&&job)display(controller?rows.length:current)
}
$('showStatus').onclick=()=>switchView(true)
$('show3d').onclick=()=>switchView(false)
$('voxelToggle').addEventListener('click',()=>{if(job?.window)display(current)})
$('run').onclick=()=>controller?controller.abort():execute('run')
$('preview').onclick=()=>execute('preview')
function pause(){clearInterval(timer);timer=null;$('play').innerHTML=icon('play')}
function play(){
  if(timer)return pause()
  if(current>=rows.length)display(0)
  $('play').innerHTML=icon('pause')
  timer=setInterval(()=>{
    display(current+1)
    if(current>=rows.length)pause()
  },100/speed)
}
$('play').onclick=play
$('slider').oninput=e=>{pause();display(+e.target.value)}
$('speed').onclick=()=>{speed=speed===4 ? .5 : speed*2;$('speed').textContent=speed+'×';if(timer){pause();play()}}
$('export').onclick=()=>$('menu').hidden=!$('menu').hidden
document.addEventListener('click',e=>{if(!e.target.closest('.dropdown'))$('menu').hidden=true})
function save(content,ext,name='ElectroCAM'){
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([content]));a.download=name+'.'+ext
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);$('menu').hidden=true
}
$('nc').onclick=()=>save(result.code,'nc')
$('stl').onclick=()=>{
  const chunks=[]
  for(let i=0;i<result.stl.length;i+=1048576){
    const raw=atob(result.stl.slice(i,i+1048576))
    const bytes=new Uint8Array(raw.length)
    for(let j=0;j<raw.length;j++)bytes[j]=raw.charCodeAt(j)
    chunks.push(bytes)
  }
  save(new Blob(chunks),'stl')
}
$('csv').onclick=()=>{
  const header='source_line,mode,ecm_powered,x_mm,y_mm,z_mm,feed_mm_min,time_s,gap_bound_mm,minimum_mm,current_A,peak_A_cm2,removed_mm3,active_cells,relative_residual,field_solves,delta_x_mm,delta_y_mm,z_lift_mm'
  save([header,...rows.map(r=>[r.line,r.mode,Number(r.powered),...r.end,r.mode==='G0'?job.rapid:r.feed,r.elapsed,r.gap,r.minimum,r.amps,r.peak,r.removed,r.active,r.residual,r.solves,...(r.adjustment||[0,0,0])].join(','))].join('\n'),'csv')
}
setupPost(()=>({job,rows,result}),save)
library=setupLibrary({fields,files,settings,restore,save,pause,state:()=>({rows,result,token,replaySettings})})
try{
  defaults=await (await fetch('api/defaults')).json()
  threadChoices(defaults.limits)
  setupLimits(limits=>{
    defaults.limits=limits
    threadChoices(limits)
    region()
  })
  await reset(true)
}catch(err){fail(err)}

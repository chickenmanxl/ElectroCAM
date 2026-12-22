import {fit,measurements} from './calibration.mjs'

const $=id=>document.getElementById(id)
const typeName={project:'project',settings:'settings profile',calibration:'calibration'}
const help={
  project:'Save the models, source G-code, process and Klipper settings. Loaded projects always start in motion-only mode.',
  settings:'Reuse the current assembly, process, import and Klipper settings. Models and source G-code stay with each project.',
  calibration:'Measure a single-pass slot with the current process. Add total mass loss only for a matching completed coupon simulation. Save once, then apply to another job.'
}

async function request(path='',options={}){
  const response=await fetch('api/library'+path,{...options,headers:{'X-ElectroCAM':'1'}})
  if(!response.ok){
    const data=await response.json().catch(()=>({}))
    throw Error(data.detail||'Host storage unavailable ('+response.status+').')
  }
  return response.json()
}

function message(text,warn=false){
  $('libraryStatus').classList.toggle('warn',warn)
  $('libraryStatus').textContent=text
}

function fileFromData([name,data]){
  const bytes=Uint8Array.from(atob(data),c=>c.charCodeAt(0))
  return new File([bytes],name)
}

export function setupLibrary({fields,files,state,settings,restore,save,pause}){
  const controls={...fields}
  for(const el of document.querySelectorAll('.panels select,.panels input[id],#post input[id]')){
    if(el.type!=='file')controls[el.id]=el
  }
  for(const id of ['offset','lower','upper']){
    $(id).querySelectorAll('input').forEach((el,i)=>{controls[id+i]=el})
  }
  // Calibration selects material, electrical, wetting and motion parameters.
  // Keep the destination job's path side, start, grid, limits and controller.
  const processKeys=Object.keys(controls).filter(k=>controls[k].closest('#process'))
  const calibratedKeys=[...processKeys,'minimum','target','tipDiameter','calibration','measurement']
  let applied='',kind='project',items=[],busy=false
  const active={project:null,settings:null}

  function badge(label){
    applied=label
    $('appliedCalibration').hidden=!label
    $('appliedCalibration').textContent='Calibration · '+label
  }
  document.querySelector('.panels').addEventListener('input',e=>{
    if(calibratedKeys.some(key=>controls[key]===e.target))badge('')
  })
  function snapshot(keys=Object.keys(controls)){
    const values={}
    for(const k of keys){
      const el=controls[k]
      values[k]=el.type==='checkbox'?el.checked:el.value
    }
    if(applied)values.appliedCalibration=applied
    return values
  }
  function apply(values,calibrationName){
    const keys=calibrationName?calibratedKeys:Object.keys(controls)
    if(!('filmSpread' in values))$('filmSpread').value=''
    if(!calibrationName){
      if(!('zGoal' in values))$('zGoal').value='floor'
      if(!('initialZLift' in values))$('initialZLift').value=''
      const n=Number(values.threads||0)
      $('threads').value='0'
      if(Number.isInteger(n)&&n>0&&n<=64&&!$('threads').querySelector('[value="'+n+'"]')){
        $('threads').add(new Option('Up to '+n+' · host capped',String(n)))
      }
    }
    for(const key of keys){
      if(!Object.hasOwn(values,key))continue
      const el=controls[key]
      if(el.type==='checkbox')el.checked=values[key]===true
      else el.value=values[key]
    }
    badge(calibrationName||values.appliedCalibration||'')
    $('switching').value='dry'
  }
  function compute(){
    const {rows,result}=state()
    const baseline=result?{predicted:rows.at(-1).removed*fields.density.valueAsNumber,
                           efficiency:fields.efficiency.valueAsNumber}:null
    if($('couponMass').validity.badInput)throw Error('Enter a valid mass in mg.')
    return fit($('couponTip').value,$('couponWidths').value,$('couponMass').value,baseline)
  }
  function describe(c){
    return [c.widths.length+' readings · active Ø '+c.tip+' mm',
            'Mean slot '+c.width.toFixed(4)+' mm · radial overcut '+c.overcut.toFixed(4)+' mm',
            c.measured?'Mass loss '+c.measured+' mg · fitted efficiency '+c.efficiency.toFixed(4):'',
            c.notes||''].filter(Boolean).join('\n')
  }
  function calculate(){
    const label=$('fitSummary')
    try{
      label.textContent=describe(compute())
      label.classList.remove('warn')
    }catch(error){
      label.textContent=error.message
      label.classList.add('warn')
    }
  }
  function action(label,fn){
    const btn=document.createElement('button')
    btn.textContent=label
    btn.onclick=()=>attempt(fn)
    return btn
  }
  async function attempt(fn){
    if(busy)return
    busy=true
    $('libraryBody').inert=true
    $('libraryNav').inert=true
    $('closeLibrary').disabled=true
    message('Working…')
    try{await fn()}catch(error){message(error.message,true)}
    finally{
      busy=false
      $('libraryBody').inert=false
      $('libraryNav').inert=false
      $('closeLibrary').disabled=false
    }
  }
  function render(){
    const selected=items.filter(r=>r.kind===kind)
    $('records').replaceChildren()
    if(!selected.length)$('records').textContent='No saved items yet.'
    for(const row of selected){
      const block=document.createElement('div'),title=document.createElement('strong')
      const meta=document.createElement('small'),actions=document.createElement('div')
      block.className='savedItem';actions.className='fileActions'
      title.textContent=row.name
      meta.textContent=new Date(row.updated*1000).toLocaleString()+
        (row.completed?' · With results':'')+(row.startup?' · Startup':'')
      actions.append(action(kind==='project'?'Open':'Apply',()=>openItem(row)))
      if(kind==='calibration'){
        actions.append(action('Readings',async()=>{
          const item=await request('/'+row.id)
          const c=item.calibration
          meta.textContent=describe(c)+'\nWidths [mm] '+c.widths.join(', ')+
            '\n'+[item.controls.metal||'Custom material', item.controls.solution||'Custom electrolyte',
                    item.controls.conductivity+' S/m',item.controls.voltage+' V'].join(' · ')
          message('')
        }))
      }
      actions.append(action('Delete',async()=>{
        if(!confirm('Delete “'+row.name+'” from this host?'))return message('')
        await request('/'+row.id+'?revision='+row.revision,{method:'DELETE'})
        if(active[kind]?.id===row.id)active[kind]=null
        items=items.filter(x=>x.id!==row.id)
        select(kind);message('Deleted '+row.name)
      }))
      block.append(title,meta,actions);$('records').append(block)
    }
  }
  function select(type){
    kind=type
    const current=active[kind]
    for(const button of document.querySelectorAll('[data-kind]')){
      button.classList.toggle('selected',button.dataset.kind===kind)
    }
    $('nameLabel').textContent=kind==='project'?'Project name':kind==='settings'?'Settings name':'Calibration name'
    $('recordName').value=current?.name||''
    $('saveHelp').textContent=help[kind]
    $('defaultOption').hidden=kind!=='settings'
    $('startup').checked=!!current?.startup
    $('resultOption').hidden=kind!=='project'||!state().token
    $('includeResult').checked=!!state().token
    $('couponOptions').hidden=kind!=='calibration'
    $('savedTitle').textContent='Saved '+typeName[kind]+'s'
    $('saveRecord').textContent=current?'Update':'Save '+typeName[kind]
    $('saveCopy').hidden=!current
    if(kind==='calibration'){
      if(!$('couponTip').value)$('couponTip').value=$('tipDiameter').value
      calculate()
    }
    render();message('')
  }
  async function openItem(row){
    if(!confirm(kind==='project'?'Open “'+row.name+'” and replace the current workspace?':
        'Apply “'+row.name+'”? This replaces '+(kind==='settings'?'job and Klipper settings':'process, gap and tip settings')+' and clears simulation results.')){
      return message('')
    }
    const item=await request('/'+row.id)
    if(kind==='project'){
      const loaded=Object.entries(item.files).map(([role,file])=>[role,fileFromData(file)])
      for(const role of Object.keys(files))delete files[role]
      for(const [role,file] of loaded)files[role]=file
      $('code').value=item.code
      active.project={name:item.name,id:item.id,revision:item.revision}
      active.settings=null
    }
    if(kind==='settings')active.settings=item
    if(kind==='project'&&!('exampleTool' in item.controls)){
      $('exampleTool').value='stepped'
      $('segmentLength').value=''
    }
    apply(item.controls,kind==='calibration'?item.name:null)
    $('library').close()
    await restore(kind==='project'?item:null,active.project?.name)
  }
  async function persist(copy){
    const current=copy?null:active[kind]
    const data={kind,name:$('recordName').value.trim(),controls:snapshot()}
    if(!data.name)throw Error('Enter a name first.')
    if(current){
      if(!confirm('Replace “'+current.name+'” with the current '+typeName[kind]+'?'))return message('')
      data.id=current.id;data.revision=current.revision
    }
    const body=new FormData()
    if(kind==='project'){
      data.code=$('code').value
      if($('includeResult').checked&&state().token){
        data.settings=state().replaySettings||settings()
        data.run=state().token
      }
      for(const [role,file] of Object.entries(files))body.append(role,file)
    }else if(kind==='settings'){
      data.startup=$('startup').checked
    }else{
      const c=compute()
      c.notes=$('couponNotes').value.trim()
      data.calibration=c
      data.controls={...snapshot(calibratedKeys),tipDiameter:String(c.tip),
                     calibration:'slot_width',measurement:String(c.width)}
      if(c.efficiency)data.controls.efficiency=String(c.efficiency)
    }
    body.append('record',JSON.stringify(data))
    const stored=await request('',{method:'POST',body})
    if(kind!=='calibration')active[kind]=stored
    if(kind==='project')$('project').textContent=stored.name
    if(kind==='calibration')$('recordName').value=''
    items=await request()
    select(kind)
    message('Saved “'+stored.name+'” on this host.'+(kind==='calibration'?' Choose Apply to use it.':''))
  }
  function show(type){
    pause()
    $('library').showModal()
    attempt(async()=>{items=await request();select(type)})
  }
  $('projects').onclick=()=>show('project')
  $('openCalibrations').onclick=()=>show('calibration')
  $('library').oncancel=e=>{if(busy)e.preventDefault()}
  $('closeLibrary').onclick=()=>$('library').close()
  for(const btn of document.querySelectorAll('[data-kind]'))btn.onclick=()=>select(btn.dataset.kind)
  $('saveRecord').onclick=()=>attempt(()=>persist(false))
  $('saveCopy').onclick=()=>attempt(()=>persist(true))
  $('couponOptions').oninput=calculate
  $('importReadings').onclick=()=>$('couponFile').click()
  $('couponFile').onchange=()=>attempt(async()=>{
    const file=$('couponFile').files[0]
    $('couponFile').value=''
    if(!file)return message('')
    if(file.size>100000)throw Error('Use a measurement file under 100 kB.')
    $('couponWidths').value='';$('couponMass').value='';calculate()
    const data=measurements(await file.text())
    if(data.diameter)$('couponTip').value=data.diameter
    $('couponWidths').value=data.widths.join(', ')
    $('couponMass').value=data.mass||''
    calculate();message('Loaded '+data.widths.length+' readings. Verify the fit before saving.')
  })
  $('csvTemplate').onclick=()=>save('tip_diameter_mm,slot_width_mm,mass_loss_mg\n','csv','ElectroCAM-calibration')
  return {
    async startup(){
      const found=(await request()).find(r=>r.startup)
      if(!found)return
      const item=await request('/'+found.id)
      active.settings=item;apply(item.controls)
    },
    reset(){
      active.project=active.settings=null
      badge('')
    },
    name:()=>active.project?.name,
    clearReadings(){
      for(const id of ['couponTip','couponWidths','couponMass','couponNotes'])$(id).value=''
    }
  }
}

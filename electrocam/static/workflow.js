import {preflight, klipper} from './klipper.mjs'

const $=id=>document.getElementById(id)
const axes=['X','Y','Z']

function edgeSettings(){
  const edge_side=$('edgeSide').value
  if(edge_side==='off')return {}
  const tip_diameter=$('tipDiameter').valueAsNumber
  const value=$('measurement').valueAsNumber
  const key=$('calibration').value
  if(!(tip_diameter>0))throw Error('Enter a positive diameter for a centered round tip.')
  if(!(value>=0))throw Error('Enter the measured width or radial overcut.')
  if(key==='slot_width'&&value<tip_diameter)throw Error('Slot width must be at least the tip diameter.')
  return {edge_side,tip_diameter,[key]:value}
}

function describeOffset(overcut,distance){
  return 'Overcut '+Number(overcut.toFixed(6))+' mm/side · XY offset '+Number(distance.toFixed(6))+' mm'
}

function updateEdge(){
  const off=$('edgeSide').value==='off'
  $('edgeOptions').hidden=off
  if(off)return
  $('measurementLabel').textContent=$('calibration').value==='slot_width'?'Slot width [mm]':'Overcut per side [mm]'
  try{
    const cfg=edgeSettings()
    const radius=cfg.tip_diameter/2
    const overcut=cfg.side_overcut??(cfg.slot_width/2-radius)
    $('edgeSummary').textContent=describeOffset(overcut,radius+overcut)
  }catch(error){
    $('edgeSummary').textContent=error.message
  }
}

$('millOptions').addEventListener('input',event=>{
  if(event.target.id==='calibration')$('measurement').value=''
  updateEdge()
})

export function readImportOptions(){
  const dialect=$('dialect').value
  if(dialect==='native')return {dialect}
  for(const id of ['powerZ','retractZ']){
    if(!$(id).checkValidity())throw Error('Enter a valid height in millimeters.')
  }
  return {dialect,...edgeSettings(),power_z:$('powerZ').value===''?null:+$('powerZ').value,
          retract_z:$('retractZ').value===''?null:+$('retractZ').value,
          dwell_ms:$('dwellUnit').value==='ms',power_dwell:$('powerDwell').checked}
}

export function showReport(job){
  const p=job.program
  const text=[
    p.units.join(' / ')+' · '+(p.wcs?'G'+p.wcs:'work frame')+(p.tool!==null?' · T'+p.tool:''),
    p.powered+' powered · '+p.travel+' unpowered blocks',
    p.explicit?'Power follows spindle commands':'No spindle commands · implicit power on feeds'
  ]
  const c=p.compensation
  $('edgeKey').hidden=!c
  if(c){
    text.push(c.contours+' contour(s) · '+c.side,describeOffset(c.overcut,c.distance))
    if(c.added_approach)text.push('Added XY rapid at tool start Z. Verify clearance.')
  }
  if(p.ignored.length)text.push('Source words removed: '+p.ignored.join(', '))
  if(p.retracts.length)text.push('Replaced retracts on lines '+p.retracts.join(', '))
  if(!p.powered)text.push('No dissolution requested. Check power state and height.')
  $('report').classList.toggle('warn',!!p.retracts.length||!p.powered)
  $('report').textContent=text.join('\n')
  $('report').hidden=false
}

export function setDialect(){
  const mill=$('dialect').value==='mill'
  updateEdge()
  $('millOptions').hidden=!mill
  $('strictHelp').hidden=mill
}

function vector(id){
  return Array.from($(id).querySelectorAll('input'),input=>input.valueAsNumber)
}

function profile(){
  return {mode:$('switching').value,offset:vector('offset'),
          limits:$('checkLimits').checked?[vector('lower'),vector('upper')]:null,
          on:$('onMacro').value,off:$('offMacro').value,pin:$('pin').value,
          pump:$('pump').value,prime:$('prime').valueAsNumber,flush:$('flush').valueAsNumber}
}

export function setupPost(state,save){
  for(const [id,prefix] of [['offset',''],['lower','Min '],['upper','Max ']]){
    for(const axis of axes){
      const label=document.createElement('label'),input=document.createElement('input')
      label.textContent=prefix+axis
      input.type='number';input.step='any';input.required=true
      if(id==='offset')input.value=0
      label.append(input);$(id).append(label)
    }
  }
  function refresh(){
    const {job,rows,result}=state()
    const cfg=profile()
    $('macros').hidden=cfg.mode!=='macros'
    $('pumpConfig').hidden=cfg.mode!=='dual'
    $('pinConfig').hidden=cfg.mode!=='pin'&&cfg.mode!=='dual'
    $('limits').hidden=!cfg.limits
    $('postWarning').textContent=cfg.mode==='dry'
      ? 'Physically isolate ECM power. This file only moves the tool. It cannot switch off an already active output.'
      : 'This file switches power. Verify the configured commands, fail-safe shutdown, start position and dry run first. A cancelled job may never reach the final off command.'
    $('downloadPost').disabled=true
    $('klipperPreview').hidden=true
    $('postSummary').classList.remove('warn')
    if(!job){
      $('postSummary').textContent='Update preview to check the mapped coordinates.'
      return
    }
    try{
      const {power,pump,start,bounds}=preflight(job,cfg)
      const text=['Start   '+start,'Min     '+bounds[0],'Max     '+bounds[1],
                  cfg.limits?'Within configured limits':'Travel limits unchecked',
                  power?'On: '+power[1]+'\nOff: '+power[0]:'Motion only']
      if(pump)text.push('Pump: '+pump[1]+' → '+pump[0],
                        'Prime '+cfg.prime+' s · Flush '+cfg.flush+' s (extra time)')
      if(!result)text.push('Complete a simulation to download.')
      $('postSummary').textContent=text.join('\n')
      if(!result)return
      $('klipperPreview').value=klipper(job,rows,cfg)
      $('klipperPreview').hidden=false
      $('downloadPost').textContent=power?'Download powered .gcode':'Download motion-only .gcode'
      $('downloadPost').disabled=false
    }catch(error){
      $('postSummary').classList.add('warn')
      $('postSummary').textContent=error.message
    }
  }
  function open(){
    $('menu').hidden=true
    refresh()
    $('post').showModal()
  }
  $('post').addEventListener('input',refresh)
  $('openPost').onclick=$('postSetup').onclick=open
  $('closePost').onclick=()=>$('post').close()
  $('downloadPost').onclick=()=>{
    refresh()
    if($('downloadPost').disabled)return
    const suffix=$('switching').value==='dry'?'motion-only':'powered'
    save($('klipperPreview').value,'gcode','ElectroCAM-'+suffix)
  }
}

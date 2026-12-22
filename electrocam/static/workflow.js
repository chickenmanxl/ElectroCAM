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
  if($('variableOvercut').checked&&key==='side_overcut'&&$('measurement').value===''&&
     !$('measurement').validity.badInput)return {edge_side,tip_diameter,side_overcut:0}
  if(!(value>=0))throw Error('Enter the measured width or radial overcut.')
  if(key==='slot_width'&&value<tip_diameter)throw Error('Slot width must be at least the tip diameter.')
  return {edge_side,tip_diameter,[key]:value}
}

function describeOffset(overcut,distance){
  return 'Overcut '+Number(overcut.toFixed(6))+' mm/side · XY offset '+Number(distance.toFixed(6))+' mm'
}

function sideLabel(side){
  return {
    wall_left:'Wall left · tool right (−Y on +X moves)',
    wall_right:'Wall right · tool left (+Y on +X moves)',
    left:'Legacy tool left · wall right. Reselect the wall side to change it.',
    right:'Legacy tool right · wall left. Reselect the wall side to change it.',
    inside:'Tool inside',outside:'Tool outside'
  }[side]
}

function updateEdge(){
  const off=$('edgeSide').value==='off'
  const variable=!off&&$('variableOvercut').checked
  $('wallOptions').hidden=!variable
  const through=$('autoZ').checked&&$('zGoal').value==='through'
  $('goalHelp').textContent=through
    ? 'Trial tip Z = posted Z + lift. Auto-Z lowers the tip where metal remains. Check the revised result for bridges.'
    : 'Trial tip Z = posted floor Z + lift. Increase lift for a shallower trial. The target gap still controls feed.'
  $('wallDepth').placeholder=through?'Through opening':'Half local cut depth'
  $('floorHelp').hidden=!$('autoZ').checked
  $('feedbackOptions').hidden=!variable&&!$('autoZ').checked
  $('edgeOptions').hidden=off
  if(off)return
  $('measurement').placeholder=variable&&$('calibration').value==='side_overcut'?'Start at 0 if blank':''
  $('measurementLabel').textContent=$('calibration').value==='slot_width'?'Slot width [mm]':'Overcut per side [mm]'
  try{
    const cfg=edgeSettings()
    const radius=cfg.tip_diameter/2
    const overcut=cfg.side_overcut??(cfg.slot_width/2-radius)
    $('edgeSummary').textContent=sideLabel(cfg.edge_side)+' · '+(variable?'Initial · ':'')+describeOffset(overcut,radius+overcut)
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
  const variable_overcut=$('edgeSide').value!=='off'&&$('variableOvercut').checked
  const auto_z=$('autoZ').checked
  const feedback={variable_overcut,auto_z}
  if(variable_overcut||auto_z){
    if(auto_z){
      if($('zGoal').value==='through')feedback.through_cut=true
      const lift=$('initialZLift')
      if(!lift.checkValidity()||(lift.value!==''&&!(lift.valueAsNumber>0)))
        throw Error('Enter a positive initial Z lift or leave it blank for the target gap.')
      if(lift.value!=='')feedback.initial_z_lift=lift.valueAsNumber
    }
    feedback.correction_limit=$('correctionLimit').valueAsNumber
    if(!(feedback.correction_limit>0&&feedback.correction_limit<=100))
      throw Error('Enter a positive correction limit up to 100 mm.')
    if(variable_overcut){
      const depth=$('wallDepth')
      if(!depth.checkValidity()||(depth.value!==''&&!(depth.valueAsNumber>0)))
        throw Error('Enter a positive wall depth or leave it blank for half depth.')
      if(depth.value!=='')feedback.wall_depth=depth.valueAsNumber
    }
  }
  return {dialect,...edgeSettings(),...feedback,power_z:$('powerZ').value===''?null:+$('powerZ').value,
          retract_z:$('retractZ').value===''?null:+$('retractZ').value,
          dwell_ms:$('dwellUnit').value==='ms',power_dwell:$('powerDwell').checked}
}

export function showReport(job,result=null){
  const p=job.program
  const text=[
    p.units.join(' / ')+' · '+(p.wcs?'G'+p.wcs:'work frame')+(p.tool!==null?' · T'+p.tool:''),
    p.powered+' powered · '+p.travel+' unpowered blocks',
    p.explicit?'Power follows spindle commands':'No spindle commands · implicit power on feeds'
  ]
  const c=p.compensation, f=p.feedback
  $('pilotKey').hidden=!job.pilot_path.length
  $('edgeKey').hidden=!c
  if(c){
    text.push(c.contours+' contour(s) · '+sideLabel(c.side),(f?.xy?'Initial · ':'')+describeOffset(c.overcut,c.distance))
    let previous=job.start
    for(const [end,,mode,powered] of job.path){
      if(powered&&mode==='G1'&&Math.hypot(end[0]-previous[0],end[1]-previous[1])>1e-8){
        const xy=p=>'X'+Number(p[0].toFixed(5))+' Y'+Number(p[1].toFixed(5))
        text.push('First wall point · '+xy(job.edges[0][0]),'Tool center at entry · '+xy(previous))
        break
      }
      previous=end
    }
    if(c.added_approach)text.push('Added XY rapid at tool start Z. Verify clearance.')
  }
  if(f){
    const range=a=>a.map(x=>Number(x.toFixed(4))).join(' to ')+' mm'
    if(f.through)text.push('Automatic Z · Through cut')
    if(f.z&&f.lift!=null)text.push('Starting Z lift '+f.lift+' mm')
    if(f.stage==='pilot'){
      text.push('Initial path · run to solve corrections')
    }else{
      text.push('Revised path · '+f.stations+' samples')
      if(f.xy)text.push('Side overcut '+range(f.side_overcut))
      if(f.z)text.push('Z lift '+range(f.z_lift))
      if(f.clipped)text.push(f.clipped+' corrections reached a limit')
      if(f.shallow)text.push(f.shallow+' initial samples shallower than the wall measurement depth')
      if(f.missing)text.push(f.missing+' wall samples kept the initial offset')
      for(const [label,stats] of [['Initial',f],['Revised',result?.feedback]]){
        if(!stats)continue
        if(stats.outside)text.push(label+' · '+stats.outside+' off-stock centers')
        if(stats.unmeasured)text.push(label+' · '+stats.unmeasured+' stations without a Z measurement')
        if(stats.checked)text.push(label+' · '+stats.open+'/'+stats.checked+' through at checked stations · max remaining '+stats.residual_mm.toFixed(5)+' mm')
      }
      if(f.unmeasured)text.push('Kept the initial lift where Z could not be measured.')
      if(result?.feedback?.residual_mm>0)text.push('Metal remains. Review the through cut before export.')
      if(result?.floor_error!=null&&f.initial_error==null)text.push('Max revised floor error '+result.floor_error.toFixed(4)+' mm')
      if(result?.floor_error!=null&&f.initial_error!=null){
        text.push('Max floor error · initial '+f.initial_error.toFixed(4)+' mm · revised '+result.floor_error.toFixed(4)+' mm')
        if(result.floor_error>f.initial_error)text.push('Floor error increased. Review before export.')
      }
    }
  }
  if(p.ignored.length)text.push('Source words removed: '+p.ignored.join(', '))
  if(p.retracts.length)text.push('Replaced retracts on lines '+p.retracts.join(', '))
  if(!p.powered)text.push('No dissolution requested. Check power state and height.')
  $('report').classList.toggle('warn',!!p.retracts.length||!p.powered||!!f?.clipped||!!f?.missing||!!f?.shallow||
    !!f?.unmeasured||!!result?.feedback?.unmeasured||result?.feedback?.residual_mm>0||result?.floor_error>f?.initial_error)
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

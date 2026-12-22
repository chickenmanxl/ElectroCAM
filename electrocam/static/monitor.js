const $=id=>document.getElementById(id)
const put=(id,value)=>$(id).textContent=value
const fmt=n=>n.toLocaleString('en-US',{maximumFractionDigits:3})
const time=n=>Math.floor(n/60)+':'+String(Math.floor(n%60)).padStart(2,'0')
const memory=n=>fmt(Math.round(n/1048576))+' MiB'
const cells=shape=>shape.reduce((a,b)=>a*b,1)

function table(id,rows){
  const list=$(id)
  list.replaceChildren()
  for(const [title,value,warn] of rows){
    const label=document.createElement('dt'),reading=document.createElement('dd')
    label.textContent=title
    reading.textContent=value
    if(warn)reading.className='warn'
    list.append(label,reading)
  }
}
function budget(title,n,max){
  return [title,fmt(n)+' / '+fmt(max),n>=.9*max]
}

export function createMonitor(save){
  let task,replay,limits,wall,peak,pass,segment,solves,line,field,length,percent,lastRefresh
  const log=$('events'),history=[]
  let follow=true,scrollFrame,resourceStamp=0,rapid=0,previousSolves=0,previousRetries=0,previousVolume=0
  function track(value){
    follow=value
    $('followLog').setAttribute('aria-pressed',String(value))
    $('followLog').textContent=value?'Following':'Follow latest'
  }
  function scroll(){
    if(!follow||scrollFrame||$('monitor').hidden)return
    scrollFrame=requestAnimationFrame(()=>{
      scrollFrame=null
      if(follow)log.scrollTop=log.scrollHeight
    })
  }
  log.onwheel=e=>{if(e.deltaY<0)track(false)}
  log.onkeydown=e=>{if(['Home','PageUp','ArrowUp'].includes(e.key))track(false)}
  log.onscroll=()=>{
    if(!scrollFrame&&log.clientHeight&&log.scrollHeight-log.clientHeight-log.scrollTop>8)track(false)
  }
  $('followLog').onclick=()=>{track(!follow);scroll()}
  $('expandLog').onclick=()=>{
    const expanded=$('monitor').classList.toggle('expanded')
    $('expandLog').textContent=expanded?'Restore':'Expand'
    $('expandLog').setAttribute('aria-pressed',String(expanded))
    $('monitor').scrollTop=0
    if(follow)log.scrollTop=log.scrollHeight
  }
  function event(text,warn=false){
    const el=document.createElement('li'),stamp=document.createElement('time'),message=document.createElement('span')
    stamp.textContent=wall==null?'—':time(wall)+'.'+String(Math.floor(wall*1000)%1000).padStart(3,'0')
    message.textContent=text
    if(warn)el.className='warn'
    el.append(stamp,message)
    history.push(stamp.textContent+'  '+text)
    log.append(el)
    if(log.children.length>1000)log.firstChild.remove()
    scroll()
    $('logDownload').disabled=false
  }
  $('logDownload').onclick=()=>{
    const lines=['ElectroCAM · '+$('project').textContent,$('phase').textContent,$('pathInfo').textContent,
      'Worker time '+$('wall').textContent+' · CPU '+$('cpu').textContent+' · peak RAM '+$('peakRam').textContent,'']
    save(lines.concat(history).join('\n'),'txt','ElectroCAM-log')
  }
  const fixed=(n,digits=3)=>n==null?'—':n.toFixed(digits)
  function measurements(f){
    if(f?.outside)event(fmt(f.outside)+' off-stock centers · probing the tool side')
    if(f?.unmeasured)event(fmt(f.unmeasured)+' stations without Z measurements',true)
    if(f?.checked)event('Through cut · '+fmt(f.open)+'/'+fmt(f.checked)+' checked stations open · max remaining '+
      fixed(f.residual_mm,5)+' mm',f.residual_mm>0)
  }
  function configuration(d){
    if(!d.domain)return
    rapid=d.rapid
    for(const [key,source] of Object.entries(d.source||{})){
      const size=d.bounds[key][1].map((v,i)=>fmt(v-d.bounds[key][0][i]))
      event(key+' · '+source+' · '+size.join(' × ')+' mm · '+fmt(d.triangles[key])+' triangles')
    }
    event((d.window?'Moving window · '+fmt(d.margin)+' mm margin':'Full assembly')+
      ' · pitch '+fmt(d.pitch)+' mm · '+d.shape.join(' × ')+' = '+fmt(cells(d.shape))+
      ' cells · export '+fmt(cells(d.export_shape))+' cells')
    event('Wetting · '+d.domain+(d.domain==='jet'?' · jet radius '+fmt(d.radius)+' mm · film radius '+
      fmt(d.film_radius)+' mm':'')+(d.domain==='bath'?'':' · film depth '+fmt(d.thickness)+' mm')+
      ' · '+fmt(d.voltage)+' V · '+fmt(d.conductivity)+' S/m')
    if(d.domain==='jet'&&d.window){
      if(d.shape.slice(0,2).some(n=>n*d.pitch/2<d.film_radius))
        event('Window may clip the jet or surface film. Compare with a larger margin.',true)
    }
    event('Gap · minimum '+fmt(d.minimum_gap)+' mm · target '+fmt(d.target_gap)+' mm · feed cap '+
      fmt(d.max_feed)+' mm/min · requested threads '+(d.requested_threads||'Auto'))
    if(d.initial_z_lift!=null)event('Automatic Z · initial lift '+fmt(d.initial_z_lift)+' mm above posted Z')
    event('Path · '+fmt(d.blocks)+' blocks · '+fmt(d.length)+' mm · segment target '+
      (d.spacing?fmt(d.spacing)+' mm':'pitch-based')+
      (d.spacing>d.requested+1e-8?' (raised from '+fmt(d.requested)+' mm to fit the segment cap)':''))
  }
  function segmentEvent(d){
    const f=d.field,added=solves-previousSolves,retries=(d.retries||0)-previousRetries
    previousSolves=solves;previousRetries=d.retries||0
    let msg='Pass '+(pass||1)+' · line '+line+' · segment '+fmt(segment)+' · '+fixed(percent*100,1)+'%'
    if(d.end){
      msg+=' · '+d.mode+' · power '+(d.powered?'ON':'OFF')+' · '+d.end.map((x,i)=>'XYZ'[i]+fixed(x)).join(' ')
      if(d.length!=null)msg+=' · '+fixed(d.length)+' mm'
      if(d.mode!=='G4')msg+=' · '+fixed(d.mode==='G0'?rapid:d.feed)+' mm/min'
      if(d.mode==='G1'&&d.programmed!=null&&d.programmed!==d.feed)msg+=' (programmed '+fixed(d.programmed)+')'
      msg+='\nMotion '+fixed(d.seconds)+' s · elapsed '+fixed(d.elapsed)+' s · swept gap '+fixed(d.gap,5)+
        ' mm · minimum '+fixed(d.minimum,5)+' mm'
      msg+='\nRemoved '+fixed(d.removed-previousVolume,6)+' mm³ this segment · '+fixed(d.removed,6)+' mm³ total'
      previousVolume=d.removed
      if(d.mesh)msg+=' · stock updated'+(d.simplified?' (simplified)':'')
      if(d.frame_skipped)msg+=' · surface too complex for preview, retaining previous stock view'
      if(d.powered)msg+='\nMean '+fixed(d.amps,5)+' A · peak '+fixed(d.peak,4)+' A/cm² · max residual '+
        d.residual.toExponential(2)+' · '+fmt(d.active)+' active cells'
      if(d.adjustment)msg+='\nCorrection [mm] · '+d.adjustment.map((v,i)=>'XYZ'[i]+' '+fixed(v,5)).join(' · ')
    }
    msg+='\n'+fmt(solves)+' solves (+'+added+')'
    if(d.samples!=null)msg+=' · '+d.samples+' motion samples · '+retries+' feed retries · '+fmt(d.hits)+
      ' field cache hits · '+fmt(d.reused)+' unchanged windows · '+fmt(d.queries)+' gap queries'
    if(d.powered&&f?.threads)msg+='\nLast field · '+f.threads+' threads · '+f.iterations+' CG iterations'+
      (f.duration==null?'':' · '+fixed(f.duration*1000,1)+' ms · '+fmt(f.dissolving)+' dissolving cells')
    if(d.powered&&f?.jet)msg+=' · jet center X'+fixed(f.jet[0])+' Y'+fixed(f.jet[1])+' mm'
    if(d.timing)msg+='\nPass time [s] · '+Object.entries(d.timing).map(([k,v])=>k+' '+fixed(v)).join(' · ')
    event(msg)
  }
  function phase(name){
    put('phase',(replay?'Recorded · ':'')+name)
    event(name)
  }
  function progress(value){
    percent=Math.min(1,Math.max(0,value))
    $('progress').value=percent
    put('percent',Math.floor(percent*100)+'%')
  }
  function clear(){
    wall=field=line=null
    peak=pass=segment=solves=length=percent=lastRefresh=0
    replay=false
    log.replaceChildren()
    history.length=0;track(true)
    previousSolves=previousRetries=previousVolume=rapid=resourceStamp=0
    $('logDownload').disabled=true
    put('phase','Waiting for a job')
    for(const id of ['solverStats','modelStats','pathInfo','engine','pitch','percent'])put(id,'')
    for(const id of ['cpu','ram','peakRam','wall'])put(id,'—')
    $('progress').value=0
  }
  function begin(type,saved,config){
    task=type;replay=saved;limits=config
    phase(saved?'Loading saved results':'Submitting '+(type==='run'?'simulation':'preview'))
  }
  function model(data){
    const grid=cells(data.shape),total=cells(data.export_shape)
    const size=data.bounds.stock[1].map((v,i)=>fmt(v-data.bounds.stock[0][i]))
    const triangles=Object.values(data.triangles||{}).reduce((a,b)=>a+b,0)
    length=data.length||0
    put('pitch',data.pitch?fmt(data.pitch)+' mm pitch':'')
    table('modelStats',[
      ['Stock [mm]',size.join(' × ')],
      ['Input triangles',triangles?fmt(triangles):'—'],
      ['Grid [XYZ]',data.shape.join(' × ')],
      budget('Grid cells',grid,limits.cells),
      data.window?budget('Export cells',total,limits.export):['Export cells',fmt(total)],
      ['Path length',length?fmt(length)+' mm':'—']
    ])
  }
  function refresh(){
    put('wall',wall==null?'—':time(wall))
    put('engine',limits.engine+' · '+limits.threads+' max')
    put('pathInfo',[
      task==='run'?'Pass '+(pass?pass+' of 2':'1 of 1'):'Geometry preview',
      line?'Source line '+line:'',
      length&&task==='run'?fmt(percent*length)+' / '+fmt(length)+' mm':'',
      'Time limit '+time(limits.timeout),
      limits.memory?'RAM cutoff '+fmt(limits.memory)+' MiB':''
    ].filter(Boolean).join('  ·  '))
    table('solverStats',[
      budget('Segments',segment,limits.segments),
      budget('Field solves',solves,limits.solves),
      ['Last field threads',field?.threads||'—'],
      ['Active cells',field?.cells?fmt(field.cells):'—'],
      ['CG iterations',field?.iterations??'—'],
      ['Relative residual',field?.residual?.toExponential(2)??'—']
    ])
    lastRefresh=performance.now()
  }
  function update(d){
    if(d.wall!=null)wall=d.wall
    switch(d.kind){
      case 'queued': phase('Queued behind another job');return
      case 'starting': phase('Starting worker');return
      case 'setup':
        limits=d.limits
        event(limits.engine+' · up to '+limits.threads+' threads · '+fmt(limits.cells)+' grid cells · '+
          fmt(limits.export)+' export cells · '+fmt(limits.segments)+' segments · '+fmt(limits.solves)+
          ' solves/pass · timeout '+fmt(limits.timeout)+' s'+(limits.memory?' · cutoff '+fmt(limits.memory)+' MiB':''))
        phase('Importing models and voxelizing')
        break
      case 'usage':
        if(!resourceStamp||wall-resourceStamp>=5){
          resourceStamp=wall
          event((d.activity||'Worker')+' · CPU '+fixed(d.cpu,1)+'% · RAM '+memory(d.rss)+
            (d.line?' · line '+d.line+' · '+fmt(d.solves)+' solves · '+fmt(d.samples||0)+' motion samples':''))
        }
        peak=Math.max(peak,d.rss)
        put('cpu',Math.round(d.cpu)+'%')
        put('ram',memory(d.rss))
        put('peakRam',memory(peak))
        line=d.line;solves=d.solves??solves;field=d.field??field
        break
      case 'model':
        configuration(d)
        model(d)
        pass=d.pilot?1:0
        phase(d.pilot?'Measuring dissolution':'Building preview')
        progress(0)
        break
      case 'preview':
        if(task==='preview'||pass===1)configuration(d)
        rapid=d.rapid
        previousSolves=previousRetries=previousVolume=0
        model(d)
        if(d.program.feedback?.stage==='corrected'){
          const f=d.program.feedback
          measurements(f)
          event('Pilot complete · '+fmt(f.stations)+' stations · '+f.clipped+' clipped · '+f.missing+' missing'+
            (f.initial_error==null?'':' · floor error '+fixed(f.initial_error,5)+' mm'))
        }
        pass=d.program.feedback?.stage==='corrected'?2:0
        segment=solves=0
        field=line=null
        event(fmt(cells(d.shape))+' cells · '+fmt(d.path.length)+' motion blocks')
        if(task==='run'){
          phase(pass?'Checking corrected path':'Simulating toolpath')
          progress(0)
        }
        break
      case 'planning':
      case 'step':
        pass=d.kind==='planning'?1:pass
        segment=d.segment??segment+1;line=d.line;solves=d.solves??solves;field=d.field
        progress(d.progress)
        segmentEvent(d)
        if(performance.now()-lastRefresh<120)return
        break
      case 'rebuild':phase('Rebuilding full workpiece');break
      case 'done':
        measurements(d.feedback)
        phase(replay?'Restoring exports':'Finalizing exports')
        if(d.triangles)event('STL · '+fmt(d.triangles)+' triangles'+(d.simplified?' · simplified preview':'')+
          (d.floor_error==null?'':' · final floor error '+fixed(d.floor_error,5)+' mm'))
        break
      default:return
    }
    refresh()
  }
  function complete(){
    phase(task==='run'?'Run finished':'Geometry ready')
    if(task==='run')progress(1)
    else put('percent','')
    refresh()
    if(wall!=null)event('Worker '+wall.toFixed(2)+' s · peak sampled RAM '+memory(peak))
    else if(replay){put('engine','');event('No resource samples in this saved run.')}
  }
  function fail(cancelled,message){
    put('phase',cancelled?'Job cancelled':'Job stopped')
    event(cancelled?'Cancelled by user':message,true)
    if(limits)refresh()
    if($('monitor').classList.contains('expanded'))$('expandLog').click()
    $('monitor').scrollTop=0
    put('pathInfo',cancelled?'Export disabled':message)
  }
  return {begin,clear,update,complete,fail,scroll}
}

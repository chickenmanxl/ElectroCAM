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
  let task,replay,limits,wall,peak,pass,segment,solves,line,field,milestone,length,percent,lastRefresh
  const log=$('events')
  function event(text,warn=false){
    const el=document.createElement('li'),stamp=document.createElement('time')
    stamp.textContent=wall==null?'—':time(wall)
    if(warn)el.className='warn'
    el.append(stamp,text)
    log.prepend(el)
    if(warn)log.scrollTop=0
    if(log.children.length>200)log.lastChild.remove()
    $('logDownload').disabled=false
  }
  $('logDownload').onclick=()=>{
    const stats=['phase','pathInfo','wall','cpu','ram','peakRam','engine','solverStats','modelStats']
    const lines=stats.map(id=>id+'  '+$(id).innerText)
    for(const row of [...log.children].reverse())lines.push(row.firstChild.textContent+'  '+row.lastChild.textContent)
    save(lines.join('\n'),'txt','ElectroCAM-log')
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
    peak=pass=segment=solves=milestone=length=percent=lastRefresh=0
    replay=false
    log.replaceChildren()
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
        phase('Importing models and voxelizing')
        break
      case 'usage':
        peak=Math.max(peak,d.rss)
        put('cpu',Math.round(d.cpu)+'%')
        put('ram',memory(d.rss))
        put('peakRam',memory(peak))
        line=d.line;solves=d.solves??solves;field=d.field??field
        break
      case 'model':
        model(d)
        pass=d.pilot?1:0
        phase(d.pilot?'Measuring dissolution':'Building preview')
        progress(0)
        break
      case 'preview':
        model(d)
        pass=d.program.feedback?.stage==='corrected'?2:0
        segment=solves=milestone=0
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
        if(segment===1||percent>=milestone+.1-1e-9||segment%100===0){
          event('Line '+line+' · segment '+fmt(segment)+' · '+fmt(solves)+' solves'+
            (d.removed==null?'':' · '+fmt(d.removed)+' mm³ removed · gap ≥ '+fmt(d.minimum)+' mm'))
          milestone=percent
        }
        if(performance.now()-lastRefresh<120)return
        break
      case 'rebuild':phase('Rebuilding full workpiece');break
      case 'done':phase(replay?'Restoring exports':'Finalizing exports');break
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
    $('monitor').scrollTop=0
    put('pathInfo',cancelled?'Export disabled':message)
  }
  return {begin,clear,update,complete,fail}
}

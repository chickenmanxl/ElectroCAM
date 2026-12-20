const $=id=>document.getElementById(id)
const number=n=>n.toLocaleString('en-US')

export function threadChoices({threads,engine}){
  const menu=$('threads'),requested=+menu.value
  menu.replaceChildren(new Option('Auto · up to '+threads,'0'))
  for(let i=1;i<=threads;i++)menu.add(new Option('Up to '+i,String(i)))
  // Preserve the saved job input even when the host limit has decreased.
  if(requested>threads)menu.add(new Option('Up to '+requested+' · host capped',String(requested)))
  menu.value=String(requested)
  $('threadHelp').textContent=engine+' · Small fields use fewer threads. See Status for actual usage.'
}

export function setupLimits(apply){
  const dialog=$('hostDialog'),form=$('hostForm'),fields=form.elements
  let info,busy=false
  function message(text,warn=false){
    $('hostMessage').textContent=text
    $('hostMessage').classList.toggle('warn',warn)
  }
  function lock(value){
    busy=value
    $('hostFields').disabled=$('hostRestore').disabled=$('hostSave').disabled=value||!info
  }
  function summary(){
    const value=key=>Number(fields.namedItem(key).value)
    const seconds=value('timeout')
    const duration=[Math.floor(seconds/3600),Math.floor(seconds/60)%60,seconds%60]
      .map(n=>String(n).padStart(2,'0')).join(':')
    $('capacitySummary').textContent=number(value('cells'))+' solve cells · '+number(value('export'))+
      ' export cells · '+duration+' per job'
  }
  function fill(values){
    for(const [key,max] of Object.entries(info.maximum)){
      const input=fields.namedItem(key)
      input.min=key==='memory'?0:1
      input.max=max
      input.title='Maximum '+number(max)
      input.value=values[key]||''
    }
    summary()
  }
  async function request(edit){
    const options={headers:{'X-ElectroCAM':'1'}}
    if(edit){
      options.method='PUT'
      options.headers['Content-Type']='application/json'
      options.body=JSON.stringify(edit)
    }
    const response=await fetch('api/limits',options)
    const data=await response.json()
    if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'Check the limits and try again.')
    return data
  }
  function render(data){
    info=data
    apply(data.limits)
    const memory=data.container==null?'No container cap detected':number(data.container)+' MiB container limit'
    $('hostSpecs').textContent=[data.limits.engine,number(data.cpus)+' logical CPUs available',
      number(data.ram)+' MiB system RAM',memory].join('  ·  ')
    $('threadNote').textContent=data.limits.engine==='OpenMP'
      ? 'Up to '+data.maximum.threads+' threads here. Auto in Assembly uses this setting and scales down for small fields.'
      : 'The SciPy solver uses one thread. Enable OpenMP on the host for parallel solves.'
    fill(data.limits)
  }
  $('hostSettings').disabled=false
  $('hostSettings').onclick=async()=>{
    if(busy)return
    info=null;lock(true);message('Loading settings…')
    $('hostSpecs').textContent=''
    dialog.showModal()
    try{
      render(await request())
      message('')
    }catch(err){message(err.message,true)}
    finally{lock(false)}
  }
  $('hostClose').onclick=()=>dialog.close()
  $('hostRestore').onclick=()=>{
    fill(info.defaults)
    message('Installation defaults loaded. Save limits to apply them.')
  }
  form.oninput=()=>{message('');summary()}
  form.onsubmit=async event=>{
    event.preventDefault()
    if(busy||!info)return
    const limits={}
    for(const key of Object.keys(info.maximum))limits[key]=Number(fields.namedItem(key).value)
    lock(true);message('Saving…')
    try{
      render(await request({revision:info.revision,limits}))
      message('Saved on this host. New jobs will use these limits.')
    }catch(err){message(err.message,true)}
    finally{lock(false)}
  }
}

// Compile only the accepted simulation steps. Never interpolate raw CAM text.
function decimal(x, precision=9){
  if(!Number.isFinite(x) || Math.abs(x)>1e9)throw Error('Invalid coordinate, time or feed')
  return x.toFixed(precision).replace(/\.?0+$/,'').replace(/^-0$/,'0')
}

export function xyz(point,offset){
  if(point.length!==3 || offset.length!==3)throw Error('Expected XYZ coordinates')
  return point.map((value,i)=>'XYZ'[i]+decimal(value+offset[i])).join(' ')
}

function digital(name){
  if(!/^[A-Za-z_][A-Za-z0-9_]{0,63}$/.test(name))
    throw Error('Enter a configured Klipper output_pin name.')
  return [0,1].map(v=>'SET_PIN PIN='+name+' VALUE='+v)
}

function commands(profile){
  if(profile.mode==='dry')return null
  if(profile.mode==='macros'){
    const names=[profile.off,profile.on].map(x=>x.trim().toUpperCase())
    if(names[0]===names[1] || names.some(x=>!/^[A-Z_][A-Z_]+[0-9]*$/.test(x)||x.length>64))
      throw Error('Enter two distinct Klipper macro names, without arguments.')
    return names
  }
  if(profile.mode==='pin'||profile.mode==='dual')return digital(profile.pin.trim())
  throw Error('Select a Klipper output mode.')
}

export function preflight(job,profile){
  const power=commands(profile)
  let pump=null
  if(profile.mode==='dual'){
    pump=digital(profile.pump.trim())
    if(pump[0].toLowerCase()===power[0].toLowerCase())
      throw Error('ECM power and pump require separate outputs.')
    for(const seconds of [profile.prime,profile.flush]){
      if(!Number.isFinite(seconds)||seconds<.001||seconds>3600)
        throw Error('Enter prime and flush times from 0.001 to 3600 seconds.')
    }
  }
  const {offset}=profile
  const start=xyz(job.start,offset)
  const bounds=job.program.bounds.map(p=>xyz(p,offset))
  if(profile.limits){
    for(let i=0;i<3;i++){
      const low=profile.limits[0][i],high=profile.limits[1][i]
      if(!Number.isFinite(low)||!Number.isFinite(high)||low>=high)
        throw Error('Enter a valid minimum and maximum for each axis.')
      if(job.program.bounds[0][i]+offset[i]<low-1e-9 ||
         job.program.bounds[1][i]+offset[i]>high+1e-9)
        throw Error('Mapped '+'XYZ'[i]+' path or start exceeds the configured travel limits.')
    }
  }
  if(power&&!job.program.powered)throw Error('No powered motion or dwell. Check spindle state and power height.')
  return {power,pump,start,bounds}
}

export function klipper(job,rows,profile){
  const {power,pump,start}=preflight(job,profile)
  if(!rows.length)throw Error('Run a complete simulation before export.')
  const lines=[
    '; ElectroCAM | Klipper | '+(power?'ECM POWER COMMANDS ENABLED':'MOTION ONLY - ISOLATE ECM POWER'),
    '; Absolute mm, F in mm/min. Verify origin, limits, 100% speed override and start.',
    '; Required initial G-code position: '+start,
    'M400'
  ]
  if(power)lines.push(power[0])
  lines.push('G90')
  if(pump)lines.push(pump[1],'G4 P'+decimal(profile.prime*1000,6),'M400')
  let enabled=false
  for(const r of rows){
    if(typeof r.powered!=='boolean' || (r.mode==='G0'&&r.powered))
      throw Error('Invalid segment power state.')
    if(r.powered!==enabled){
      enabled=r.powered
      if(power)lines.push('M400',power[Number(enabled)],'G90')
      else lines.push('; Simulated ECM '+(enabled?'ON':'OFF'))
    }
    if(r.mode==='G4'){
      if(!(r.seconds>0))throw Error('Invalid dwell.')
      lines.push('G4 P'+decimal(r.seconds*1000,6))
    }else if(r.mode==='G1'||r.mode==='G0'){
      const feed=r.mode==='G0'?job.rapid:r.feed
      if(!(feed>0)||+decimal(feed,6)<=0)throw Error('Invalid segment feed.')
      lines.push('G1 '+xyz(r.end,profile.offset)+' F'+decimal(feed,6))
    }else throw Error('Unsupported segment type.')
  }
  lines.push('M400')
  if(power)lines.push(power[0])
  if(pump)lines.push('G4 P'+decimal(profile.flush*1000,6),'M400',pump[0])
  lines.push('; End of ElectroCAM job')
  return lines.join('\n')+'\n'
}

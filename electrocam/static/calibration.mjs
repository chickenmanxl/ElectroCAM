// Physical readings are entered once. Never treat a predicted width as measured.
const decimal=/^(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i
function positive(value,label){
  const s=String(value).trim()
  if(!decimal.test(s)||!Number.isFinite(+s)||+s<=0)throw Error('Enter a positive '+label+'.')
  return +s
}

export function measurements(text){
  const lines=text.trim().split(/\r?\n/).map(line=>line.trim()).filter(Boolean)
  if(!lines.length)throw Error('Enter at least one measured width.')
  const first=lines[0].split(',').map(s=>s.trim().toLowerCase())
  if(first.includes('slot_width_mm')){
    if(lines.length<2)throw Error('The CSV has no measurements.')
    const rows=lines.slice(1).map(line=>line.split(',').map(s=>s.trim()))
    const column=name=>rows.map(row=>row[first.indexOf(name)])
    const unique=name=>{
      if(!first.includes(name))return ''
      const values=new Set(column(name).filter(Boolean).map(v=>positive(v,name)))
      if(values.size!==1)throw Error('Use one '+name+' per calibration.')
      return [...values][0]
    }
    return {widths:column('slot_width_mm').map(v=>positive(v,'slot width')),
            diameter:unique('tip_diameter_mm'),mass:unique('mass_loss_mg')}
  }
  return {widths:text.trim().split(/[,;\s]+/).map(v=>positive(v,'slot width'))}
}

export function fit(diameter,raw,mass,baseline){
  const tip=positive(diameter,'active tip diameter')
  const {widths}=measurements(raw)
  if(widths.length>1000||tip>10000||widths.some(w=>w<tip||w>30000))
    throw Error('Use up to 1,000 widths. Each must be at least the active diameter and at most 30,000 mm.')
  const width=widths.reduce((sum,x)=>sum+x,0)/widths.length
  const overcut=(width-tip)/2
  const result={tip,widths,width,overcut}
  if(mass!==''){
    const measured=positive(mass,'total mass loss in mg')
    if(!(baseline?.predicted>0))throw Error('For a mass fit, simulate the matching coupon first.')
    const efficiency=baseline.efficiency*measured/baseline.predicted
    if(!(efficiency>0&&efficiency<=1))throw Error('Fitted efficiency is outside (0, 1]. Verify mass units, run and material.')
    Object.assign(result,{measured,efficiency,baseline})
  }
  return result
}

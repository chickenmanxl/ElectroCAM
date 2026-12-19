import assert from 'node:assert/strict'
import test from 'node:test'
import {klipper,preflight} from '../electrocam/static/klipper.mjs'

const job={start:[-3,0,5],rapid:800,program:{powered:2,bounds:[[-3,0,.5],[1,0,5]]}}
const rows=[
  {mode:'G0',powered:false,end:[-3,0,1]},
  {mode:'G1',powered:true,end:[1,0,.5],feed:.125},
  {mode:'G4',powered:true,seconds:.25},
  {mode:'G0',powered:false,end:[1,0,5]},
]
const dry={mode:'dry',offset:[10,20,30]}
const powered={...dry,mode:'macros',on:'ECM_ON',off:'ECM_OFF'}
const commands=profile=>klipper(job,rows,profile).trim().split('\n').filter(s=>!s.startsWith(';'))
test('absolute travel and feed are explicit, source dwell becomes milliseconds',()=>{
  assert.deepEqual(commands(dry),['M400','G90','G1 X7 Y20 Z31 F800','G1 X11 Y20 Z30.5 F0.125',
                                   'G4 P250','G1 X11 Y20 Z35 F800','M400'])
  assert.equal(preflight(job,dry).start,'X7 Y20 Z35')
})
test('power turns off before travel and finishes off without toggling between active segments',()=>{
  assert.deepEqual(commands(powered),['M400','ECM_OFF','G90','G1 X7 Y20 Z31 F800',
    'M400','ECM_ON','G90','G1 X11 Y20 Z30.5 F0.125','G4 P250',
    'M400','ECM_OFF','G90','G1 X11 Y20 Z35 F800','M400','ECM_OFF'])
  const pin=klipper(job,rows.slice(0,2),{...dry,mode:'pin',pin:'ecm_enable'})
  assert.match(pin,/M400\nSET_PIN PIN=ecm_enable VALUE=1\nG90\nG1/)
  assert.match(pin,/M400\nSET_PIN PIN=ecm_enable VALUE=0\n; End/)
})
test('axis bounds include the required start and the entire mapped path',()=>{
  assert.throws(()=>commands({...dry,limits:[[8,0,0],[30,30,40]]}),/Mapped X/)
  assert.throws(()=>commands({...dry,limits:[[0,0,0],[30,30,34]]}),/Mapped Z/)
  assert.throws(()=>commands({...dry,offset:[0,NaN,0]}))
  assert.throws(()=>klipper(job,[{...rows[0],powered:true}],powered))
})
test('reject command injection and invalid switching profiles',()=>{
  for(const on of ['ECM_ON\nG28','ON EXTRA','M3','ECM_OFF','ON0_OFF',''])
    assert.throws(()=>commands({...powered,on}))
  assert.throws(()=>commands({...dry,mode:'pin',pin:'foo VALUE=1'}))
  assert.throws(()=>preflight({...job,program:{...job.program,powered:0}},powered))
})

const dual={...dry,mode:'dual',pin:'ecm_enable',pump:'ecm_pump',prime:1.25,flush:.875}
test('prime once, maintain pump over rapids, flush after last cut with power off',()=>{
  const text=klipper(job,[...rows,rows[1]],dual)
  assert.match(text,/M400\nSET_PIN PIN=ecm_enable VALUE=0\nG90\nSET_PIN PIN=ecm_pump VALUE=1\nG4 P1250\nM400\nG1/)
  assert.equal(text.match(/PIN=ecm_pump/g).length,2)
  assert.equal(text.match(/PIN=ecm_enable VALUE=1/g).length,2)
  assert.match(text,/G4 P250\nM400\nSET_PIN PIN=ecm_enable VALUE=0\nG90\nG1 X11 Y20 Z35 F800\nM400\nSET_PIN PIN=ecm_enable VALUE=1/)
  assert.match(text,/M400\nSET_PIN PIN=ecm_enable VALUE=0\nG4 P875\nM400\nSET_PIN PIN=ecm_pump VALUE=0\n; End/)
  assert.doesNotMatch(klipper(job,rows,{...dual,mode:'dry'}),/SET_PIN/)
})
test('reject duplicate outputs, injected arguments and invalid pump delays',()=>{
  for(const pump of ['ECM_ENABLE','pump VALUE=1','pump\nM400',''])
    assert.throws(()=>commands({...dual,pump}))
  for(const key of ['prime','flush'])
    for(const value of [0,-1,NaN,Infinity,3601,undefined])
      assert.throws(()=>commands({...dual,[key]:value}))
})

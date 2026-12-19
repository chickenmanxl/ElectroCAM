import assert from 'node:assert/strict'
import test from 'node:test'
import {fit,measurements} from '../electrocam/static/calibration.mjs'

test('fit a single slot or repeated measurements',()=>{
  const c=fit('1.9','2.18, 2.22\n2.2','')
  assert.equal(c.widths.length,3)
  assert.ok(Math.abs(c.overcut-.15)<1e-12)
  assert.equal(fit(2,'2','').overcut,0)
  assert.equal(c.efficiency,undefined)
})
test('fit optional coupon mass against matching simulation',()=>{
  const c=fit(2,'2.4','75',{predicted:100,efficiency:.8})
  assert.equal(c.efficiency,.6)
  assert.throws(()=>fit(2,'2.4','10',null))
  assert.throws(()=>fit(2,'2.4','200',{predicted:100,efficiency:.8}))
})
test('parse SI readings and reject malformed or mixed coupons',()=>{
  assert.deepEqual(measurements('\ufeffslot_width_mm,tip_diameter_mm,mass_loss_mg\r\n2.4,2,3.2\r\n2.5,2,'),
                   {widths:[2.4,2.5],diameter:2,mass:3.2})
  for(const text of ['','-1','2in','NaN','Infinity','slot_width_mm\nxx',
                    'tip_diameter_mm,slot_width_mm\n1,2\n1.5,2.2'])assert.throws(()=>measurements(text))
  assert.throws(()=>fit(2,'1.8',''))
})

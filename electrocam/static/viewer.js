const $ = id => document.getElementById(id)
const add = (a,b) => a.map((n,i)=>n+b[i])
const sub = (a,b) => a.map((n,i)=>n-b[i])
const dot = (a,b) => a.reduce((s,n,i)=>s+n*b[i],0)
const cross = (a,b) => [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]
const unit = a => {const m=Math.hypot(...a)||1;return a.map(n=>n/m)}
const decode = s => Uint8Array.from(atob(s), c=>c.charCodeAt(0)).buffer
const colors = {stock:[.48,.62,.74],tool:[.96,.55,.24],mask:[.6,.44,.94],sleeve:[.22,.83,.69]}
const ramp = [[80,148,255],[50,227,221],[139,238,149],[255,225,107],[255,143,80]]
export function feedColor(t){
  let x = Math.min(3.999,Math.max(0,4*t)), i=Math.floor(x)
  return 'rgb('+ramp[i].map((a,k)=>Math.round(a+(ramp[i+1][k]-a)*(x-i))).join(',')+')'
}

function renderer(canvas){
  const gl = canvas.getContext('webgl2',{antialias:true,alpha:true})
  if(!gl) return painter(canvas)
  const program=gl.createProgram()
  function shader(type,source){
    const s=gl.createShader(type)
    gl.shaderSource(s,'#version 300 es\n'+source)
    gl.compileShader(s)
    if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s))
    gl.attachShader(program,s)
  }
  shader(gl.VERTEX_SHADER,`
    layout(location=0) in vec3 vertex;
    layout(location=1) in vec3 normal;
    uniform vec3 right, up, view, offset, scale;
    uniform vec2 pan;
    out vec3 vNormal;
    out vec3 vPos;
    void main(){
      vec3 p=vertex+offset;
      vNormal=normal;
      vPos=p;
      gl_Position=vec4(vec3(dot(p,right),dot(p,up),-dot(p,view))*scale+vec3(pan,0.),1.);
    }`)
  shader(gl.FRAGMENT_SHADER,`
    precision highp float;
    in vec3 vNormal;
    in vec3 vPos;
    uniform vec3 color,view;
    out vec4 result;
    void main(){
      vec3 flatN=normalize(cross(dFdx(vPos),dFdy(vPos)));
      vec3 n=normalize(vNormal);
      if(dot(n,view)<0.) n=-n;
      if(dot(n,flatN)<.87) n=flatN;
      vec3 light=normalize(vec3(-.35,-.42,1.));
      float d=max(0.,dot(n,light));
      float edge=pow(1.-abs(dot(n,view)),4.);
      float shine=pow(max(0.,dot(n,normalize(light+view))),26.);
      float sky=max(n.z,0.);
      vec3 base=color*(.46+.5*d+.14*sky)+vec3(.13,.18,.21)*edge+vec3(.28)*shine;
      result=vec4(base,1.);
    }`)
  gl.linkProgram(program)
  if(!gl.getProgramParameter(program,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program))
  gl.useProgram(program)
  gl.enable(gl.DEPTH_TEST)
  const buffers=[gl.createBuffer(),gl.createBuffer(),gl.createBuffer()]
  const loc=k=>gl.getUniformLocation(program,k)
  return (parts,cam)=>{
    gl.viewport(0,0,canvas.width,canvas.height)
    gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT)
    for(const k of ['right','up','view','scale'])gl.uniform3fv(loc(k),cam[k])
    gl.uniform2fv(loc('pan'),cam.pan)
    for(const {mesh:m,role,offset} of parts){
      gl.uniform3fv(loc('offset'),sub(offset,cam.center))
      gl.uniform3fv(loc('color'),colors[role])
      for(const [k,array] of [m.v,m.normals].entries()){
        gl.bindBuffer(gl.ARRAY_BUFFER,buffers[k])
        gl.bufferData(gl.ARRAY_BUFFER,array,gl.DYNAMIC_DRAW)
        gl.enableVertexAttribArray(k)
        gl.vertexAttribPointer(k,3,gl.FLOAT,false,0,0)
      }
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,buffers[2])
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,m.idx,gl.DYNAMIC_DRAW)
      gl.drawElements(gl.TRIANGLES,m.idx.length,gl.UNSIGNED_INT,0)
    }
  }
}

// Compatibility mode for machines where WebGL is disabled.
function painter(canvas){
  const ctx=canvas.getContext('2d')
  return (parts,cam)=>{
    ctx.clearRect(0,0,canvas.width,canvas.height)
    let tris=[]
    for(const {mesh:m,role,offset} of parts){
      const points=[]
      for(let i=0;i<m.v.length;i+=3)points.push(cam.project(add(offset,m.v.slice(i,i+3))))
      for(let i=0;i<m.idx.length;i+=3){
        const a=points[m.idx[i]],b=points[m.idx[i+1]],c=points[m.idx[i+2]]
        const n=unit(cross(sub(b,a),sub(c,a)))
        const k=.48+.62*Math.abs(dot(n,[-.35,-.6,.7]))
        tris.push([a[2]+b[2]+c[2],a,b,c,'rgb('+colors[role].map(t=>Math.round(t*k*255)).join(',')+')'])
      }
    }
    for(const [,a,b,c,col] of tris.sort((a,b)=>a[0]-b[0])){
      ctx.beginPath();ctx.moveTo(a[0],a[1]);ctx.lineTo(b[0],b[1]);ctx.lineTo(c[0],c[1]);ctx.closePath()
      ctx.fillStyle=ctx.strokeStyle=col;ctx.fill();ctx.stroke()
    }
  }
}

const meshes=new WeakMap()
function unpack(data){
  if(meshes.has(data))return meshes.get(data)
  const v=new Float32Array(decode(data[0])),idx=new Uint32Array(decode(data[1]))
  const normals=new Float32Array(v.length)
  for(let i=0;i<idx.length;i+=3){
    const a=idx[i]*3,b=idx[i+1]*3,c=idx[i+2]*3
    const x=v[b]-v[a],y=v[b+1]-v[a+1],z=v[b+2]-v[a+2]
    const u=v[c]-v[a],w=v[c+1]-v[a+1],t=v[c+2]-v[a+2]
    for(const j of [a,b,c]){
      normals[j]+=y*t-z*w;normals[j+1]+=z*u-x*t;normals[j+2]+=x*w-y*u
    }
  }
  const m={v,idx,normals}
  meshes.set(data,m)
  return m
}

export function viewer(){
  const floor=$('floor'), canvas=$('scene'), overlay=$('overlay')
  const fg=overlay.getContext('2d'),bg=floor.getContext('2d'), render=renderer(canvas)
  const zero=[0,0,0], hidden=new Set()
  let yaw,tilt,zoom,dx,dy,job,pos,stock,path,maxFeed,worldCenter,worldSize,box,queued=false
  function fit(){
    yaw=.55; tilt=.62; zoom=1; dx=0; dy=0
    update()
  }
  function update(){
    if(!queued) requestAnimationFrame(()=>{queued=false;draw()})
    queued=true
  }
  function draw(){
    if(!job)return
    const d=Math.min(devicePixelRatio,2),w=overlay.clientWidth,h=overlay.clientHeight
    if(!w||!h)return
    for(const c of [floor,canvas,overlay]){
      if(c.width!==Math.round(w*d)||c.height!==Math.round(h*d)){
        c.width=Math.round(w*d);c.height=Math.round(h*d)
      }
    }
    for(const ctx of [fg,bg]){ctx.setTransform(d,0,0,d,0,0);ctx.clearRect(0,0,w,h)}
    const voxels=$('voxelToggle').classList.contains('active')
    const focus=box&&voxels
    const size=focus?sub(box[1],box[0]):worldSize
    const center=focus?add(box[0],box[1]).map(x=>x/2):worldCenter
    const right=[Math.cos(yaw),Math.sin(yaw),0]
    const view=[Math.sin(yaw)*Math.cos(tilt),-Math.cos(yaw)*Math.cos(tilt),Math.sin(tilt)]
    const up=cross(view,right)
    const span=axis=>axis.reduce((sum,n,i)=>sum+Math.abs(n)*size[i],0)
    const s=zoom*Math.min(.78*w/span(right),.81*h/span(up))
    const project=p=>{
      const a=sub(p,center)
      return [w/2+dx+s*dot(a,right),h/2+dy-s*dot(a,up),s*dot(a,view)]
    }
    const cam={right,up,view,center,scale:[2*s/w,2*s/h,.7/Math.hypot(...size)],pan:[2*dx/w,-2*dy/h],
               project:p=>project(p).map(x=>x*d)}
    const z=focus?box[0][2]:job.bounds.stock[0][2]
    if($('gridToggle').classList.contains('active')){
      const step=10**Math.round(Math.log10(40/s))
      const range=Math.min(180,Math.ceil(Math.hypot(w+Math.abs(dx),h+Math.abs(dy))/s/step)*2)
      const x=Math.round(center[0]/step)*step,y=Math.round(center[1]/step)*step
      for(let i=-range;i<=range;i++){
        bg.beginPath()
        for(const k of [-1,1]){
          const a=k===1?[x+i*step,y-range*step,z]:[x-range*step,y+i*step,z]
          const b=k===1?[x+i*step,y+range*step,z]:[x+range*step,y+i*step,z]
          bg.moveTo(...project(a));bg.lineTo(...project(b))
        }
        bg.strokeStyle=i%5?'#879eb616':'#879eb62b';bg.stroke()
      }
    }
    const [lo,hi]=job.bounds.stock
    bg.beginPath()
    for(const [x,y] of [[lo[0],lo[1]],[hi[0],lo[1]],[hi[0],hi[1]],[lo[0],hi[1]]])bg.lineTo(...project([x,y,z]))
    bg.closePath();bg.shadowBlur=25*d;bg.shadowOffsetY=10*d;bg.shadowColor='#000b';bg.fillStyle='#0a1016';if(!focus&&!hidden.has('stock'))bg.fill()
    bg.shadowColor='transparent'
    const parts=[]
    for(const [role,data] of Object.entries(voxels&&(!job.window||box) ? job.voxels : job.meshes)){
      if(!hidden.has(role))parts.push({mesh:unpack(role==='stock'&&stock&&(!box||focus)?stock:data),role,
                                     offset:['tool','sleeve'].includes(role)?pos:zero})
    }
    render(parts,cam)
    if(box&&!focus){
      fg.strokeStyle='#68edd5';fg.lineWidth=1.5;fg.setLineDash([4,3])
      fg.beginPath()
      for(let i=0;i<8;i++){
        const corner=[0,1,2].map(k=>box[(i>>k)&1][k])
        for(let k=0;k<3;k++)if(!(i&(1<<k))){
          const end=corner.slice();end[k]=box[1][k]
          fg.moveTo(...project(corner));fg.lineTo(...project(end))
        }
      }
      fg.stroke();fg.setLineDash([])
    }
    if($('pathToggle').classList.contains('active')){
      fg.lineCap='round'
      if(job.pilot_path.length){
        fg.strokeStyle='#ffca77';fg.lineWidth=1.7;fg.setLineDash([3,4])
        fg.beginPath();fg.moveTo(...project(job.pilot_path[0]))
        for(let i=1;i<job.pilot_path.length;i++)fg.lineTo(...project(job.pilot_path[i]))
        fg.stroke()
      }
      fg.strokeStyle='#ffaae1';fg.lineWidth=2;fg.setLineDash([7,4])
      for(const edge of job.edges){
        fg.beginPath();fg.moveTo(...project(edge[0]))
        for(let i=1;i<edge.length;i++)fg.lineTo(...project(edge[i]))
        fg.stroke()
      }
      for(const outline of [true,false]){
        let a=project(job.start)
        for(const [p,feed,mode,powered] of path){
          const b=project(p)
          fg.setLineDash(mode==='G0'?[5,5]:powered===false?[2,4]:[])
          fg.strokeStyle=outline?'#121d2988':mode==='G0'?'#eff5ff':powered===false?'#a6b6c6':feedColor(feed/maxFeed)
          fg.lineWidth=outline?6:3.5
          fg.beginPath();fg.moveTo(...a);fg.lineTo(...b);fg.stroke()
          a=b
        }
      }
      fg.setLineDash([]);fg.beginPath();fg.arc(...project(pos).slice(0,2),5,0,Math.PI*2)
      fg.fillStyle='#162733';fg.fill();fg.lineWidth=2;fg.strokeStyle='white';fg.stroke()
    }
    fg.font='bold 11px monospace';fg.textAlign='center';fg.lineWidth=2
    for(let i=0;i<3;i++){
      fg.fillStyle=fg.strokeStyle=['#ff8988','#6ce4b0','#79baff'][i]
      fg.beginPath();fg.moveTo(55,h-51);fg.lineTo(55+31*right[i],h-51-31*up[i]);fg.stroke()
      fg.fillText('XYZ'[i],55+43*right[i],h-47-43*up[i])
    }
  }
  function load(data){
    box=data.window
    $('voxelToggle').classList.toggle('active',!!box)
    $('voxelToggle').setAttribute('aria-pressed',!!box)
    job=data; pos=data.start; stock=null; path=data.path
    maxFeed=Math.max(.0001,...path.map(p=>p[1]))
    const limits=[[],[],[]]
    for(const [role,bounds] of Object.entries(data.bounds)){
      const moving=['tool','sleeve'].includes(role)
      for(const delta of moving?[pos,...path.map(p=>p[0])]:[zero]){
        for(const point of bounds)point.forEach((n,i)=>limits[i].push(n+delta[i]))
      }
    }
    for(const edge of [...job.edges,job.pilot_path]){
      for(const point of edge)point.forEach((n,i)=>limits[i].push(n))
    }
    worldSize=limits.map(a=>Math.max(...a)-Math.min(...a))
    worldCenter=limits.map(a=>(Math.max(...a)+Math.min(...a))/2)
    fit()
  }
  overlay.onpointerdown=e=>{overlay.setPointerCapture(e.pointerId)}
  overlay.onpointermove=e=>{
    if(!overlay.hasPointerCapture(e.pointerId))return
    if(e.shiftKey||e.buttons!==1){dx+=e.movementX;dy+=e.movementY}
    else {yaw-=e.movementX*.009;tilt=Math.max(-1.57,Math.min(1.57,tilt+e.movementY*.009))}
    update()
  }
  const magnify=f=>{zoom=Math.max(.08,Math.min(50,zoom*f));update()}
  overlay.onwheel=e=>{e.preventDefault();magnify(Math.exp(-.001*e.deltaY))}
  overlay.oncontextmenu=e=>e.preventDefault()
  $('plus').onclick=()=>magnify(1.2);$('minus').onclick=()=>magnify(1/1.2)
  $('fit').onclick=fit
  $('top').onclick=()=>{fit();yaw=0;tilt=Math.PI/2}
  $('front').onclick=()=>{fit();yaw=tilt=0}
  for(const id of ['gridToggle','pathToggle','voxelToggle'])$(id).onclick=()=>{
    const active=$(id).classList.toggle('active')
    $(id).setAttribute('aria-pressed',active)
    update()
  }
  new ResizeObserver(update).observe(overlay)
  return {load,show(role,visible){if(visible)hidden.delete(role);else hidden.add(role);update()},
          frame(point,surface,segments,high,bounds){box=bounds;pos=point;stock=surface;path=segments;maxFeed=high;update()}}
}

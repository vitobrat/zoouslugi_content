const operations=new Set(['timeline','check','snapshot','render','edit','inspect','copy']);

export function timestamps(value){
  if(!Array.isArray(value)||!value.length||value.length>48||value.some(t=>typeof t!=='number'||!Number.isFinite(t)||t<0||t>300))throw Error('Invalid bounded timestamps');
  return [...new Set(value)].join(',');
}

export function validateRequest(request){
  if(request.version!==1||!operations.has(request.operation))throw Error('Unsupported native operation');
  const params=request.parameters??{};
  if(request.operation==='snapshot'||request.operation==='check'&&params.times)timestamps(params.times);
  if(request.operation==='render'&&request.format!=='video'){
    if(!Array.isArray(request.slots)||!request.slots.length||request.slots.some(s=>!/^(post|[0-9]{2})[.]png$/.test(s.name)))throw Error('Invalid host output slots');
    timestamps(request.slots.map(slot=>slot.time));
  }
  return request;
}

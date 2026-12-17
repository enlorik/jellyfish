export function createDiscordClient({token,fetcher=fetch,sleep=ms=>new Promise(r=>setTimeout(r,ms)),now=Date.now,gap=100}){
 let next=0,tail=Promise.resolve();
 async function request(path,body,method){
  for(let attempt=0;attempt<3;attempt++){
   const wait=next-now();if(wait>30000){const e=Error('Discord read cooldown');e.retryAt=next;throw e;}if(wait>0)await sleep(wait);
   const r=await fetcher('https://discord.com/api/v10'+path,{method,headers:{Authorization:'Bot '+token,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(20000),redirect:'error'});
   next=now()+gap;
   if(r.headers.get('x-ratelimit-remaining')==='0')next=Math.max(next,now()+Number(r.headers.get('x-ratelimit-reset-after')||0)*1000+200);
   if(r.status===429){
    let data={};try{data=await r.json();}catch{}
    next=Math.max(next,now()+Math.max(1,Number(data.retry_after)||1)*1000+200);
    if(method==='GET'&&attempt<2)continue;
    const e=Error('Discord HTTP 429');e.retryAt=next;throw e;
   }
   if(!r.ok)throw Error('Discord HTTP '+r.status);
   return r.status===204?{}:await r.json();
  }
 }
 return (path,body,method='GET')=>{
  const pending=tail.catch(()=>{}).then(()=>request(path,body,method));tail=pending;return pending;
 };
}

import fs from 'node:fs';
import {createRequire} from 'node:module';
const require_ = createRequire(import.meta.url);
let registerButtons=()=>{};
// Resolve the Discord plugin's runtime API at runtime so the plugin loader's
// static import scan does not need to resolve the plugin's hashed internals.
try{
 const homeDir=process.env.HOME||'/home/lumine';
 const candidates=[
  process.env.OPENCLAW_DISCORD_RUNTIME_API,
  ...fs.globSync(homeDir+'/.openclaw/npm/projects/openclaw-discord-*/node_modules/@openclaw/discord/dist/runtime-api.js'),
  ...fs.globSync('/usr/local/lib/node_modules/@openclaw/discord/dist/runtime-api.js'),
 ].filter(Boolean);
 let bound=false;
 for(const specifier of candidates){
  try{
   const m=require_(specifier);
   if(typeof m.registerBuiltDiscordComponentMessage==='function'){registerButtons=p=>m.registerBuiltDiscordComponentMessage(p);bound=true;break;}
  }catch{}
 }
 if(!bound)console.log('[health-logger] registerButtons unavailable: Discord runtime API not found');
}catch(e){console.log('[health-logger] registerButtons unavailable:',e?.message||e);}
const file='/home/lumine/.openclaw/character-book-asmoday-20261215.json';
const logFile='/home/lumine/.openclaw/character-book-asmoday-events.jsonl';
const colors=0xCDA6C9;
async function discord(path,body,method='GET'){
 const response=await fetch('https://discord.com/api/v10'+path,{method,headers:{Authorization:'Bot '+process.env.DISCORD_BOT_TOKEN,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});
 if(!response.ok)throw new Error('Discord request failed '+response.status);
 return response.status===204?{}:await response.json();
}
function galleries(message){return message.components.flatMap(c=>(c.components||[]).filter(x=>x.type===12).flatMap(x=>x.items));}
export async function renderPage(config,index,read=discord){
 const [pictures,motion,story]=await Promise.all(config.sources.map(s=>read('/channels/'+s.channel+'/messages/'+s.message)));
 const photos=galleries(pictures),clips=galleries(motion);
 const storyText=story.components[0].components.find(c=>c.type===10).content;
 const gallery=(items)=>({type:12,items:items.map(x=>({media:{url:x.media.url},description:x.description||'Asmoday'}))});
 const sourceLine=message=>message.components[0].components.filter(c=>c.type===10).map(c=>c.content).find(t=>t.startsWith('-#'));
 const pages=[
  [{type:10,content:'**✦ Asmoday · visual diary**'},gallery([clips[0],photos[1],photos[0]]),{type:10,content:'-# Rumour: [renders](<https://www.reddit.com/r/Genshin_Impact_Leaks/comments/1yklokr/asmoday_3d_renders_via_uncle_zukeroon_hoyotoon/>) ✧ [turntable](<https://www.reddit.com/r/Genshin_Impact_Leaks/comments/1ykchr3/74_asmoday_microwave_render_via_dim/>)'}],
  [{type:10,content:storyText}],
  [{type:10,content:'**✦ Asmoday · gallery**'},gallery(photos),{type:10,content:sourceLine(pictures)}],
  [{type:10,content:'**✦ Asmoday · in motion**'},gallery(clips),{type:10,content:sourceLine(motion)}]
 ];
 if(!Number.isInteger(index)||index<0||index>=pages.length)throw new Error('Invalid character page');
 const button=(label,action,disabled=false)=>({type:2,style:2,label,custom_id:'occomp:cid='+config.componentIds[action],disabled});
 const controls={type:1,components:[button('‹',String((index+3)%4)),button((index+1)+'/4',String(index),true),button('›',String((index+1)%4))]};
 return [{type:17,accent_color:colors,components:[...pages[index],controls]}];
}
export function registerCharacterBook(api){
 if(fs.existsSync(file)){
  const c=JSON.parse(fs.readFileSync(file,'utf8'));
  if(c.message){
   const ids=Object.values(c.componentIds);
   const entries=Object.entries(c.componentIds).map(([action,id])=>({id,kind:'button',label:action,callbackData:'jellybook:asmoday:'+action,reusable:true,allowedUsers:[c.owner],accountId:'default',consumptionGroupId:'jellybook-asmoday-20261215',consumptionGroupEntryIds:ids}));
   registerButtons({buildResult:{entries,modals:[]},messageId:c.message,ttlMs:30*24*3600*1000});
  }
 }
 api.registerInteractiveHandler({channel:'discord',namespace:'jellybook',handler:async ctx=>{
  if(!fs.existsSync(file))return {handled:true};
  const c=JSON.parse(fs.readFileSync(file,'utf8'));
  if(ctx.senderId!==c.owner||ctx.guildId!==c.guild||ctx.interaction.messageId!==c.message)return {handled:true};
  const parts=ctx.interaction.payload.split(':');
  if(parts[0]!=='asmoday')return {handled:true};
  try{
   if(parts[1]==='discuss'){
    let thread;
    try{thread=await discord('/channels/'+c.message);}catch{}
    if(!thread)thread=await discord('/channels/'+c.channel+'/messages/'+c.message+'/threads',{name:'Asmoday',auto_archive_duration:1440},'POST');
    await ctx.respond.followUp({text:'Your optional discussion: <#'+thread.id+'>',ephemeral:true});
   }else{
    const index=Number(parts[1]);
    const components=await renderPage(c,index);
    await discord('/channels/'+c.channel+'/messages/'+c.message,{components,allowed_mentions:{parse:[]}},'PATCH');
    fs.appendFileSync(logFile,JSON.stringify({time:Date.now(),event:'page_changed',index,message:c.message})+'\n');
   }
  }catch(error){
   fs.appendFileSync(logFile,JSON.stringify({time:Date.now(),event:'error',reason:error.message})+'\n');
   await ctx.respond.followUp({text:'This page could not load just now. Your original galleries are still available.',ephemeral:true});
  }
  return {handled:true};
 }});
 fs.writeFileSync('/home/lumine/.openclaw/character-book-registration.json',JSON.stringify({registeredAt:Date.now(),pid:process.pid,namespace:'jellybook'}));
}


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
import {bookId,hash,buildPages,renderPage,publicationDue,refreshDeferred,LAYOUT_VERSION,legacyCharacterSources,legacySourceOwnership,presentedBook,canonicalComponents as canonical} from './lore-book-layout.mjs';
import {createDiscordClient} from './lore-book-transport.mjs';
import {renderPage as renderLegacyPage} from './character-book-legacy.js';
const base='/home/lumine/.openclaw/character-book-addon';
const stateFile=base+'/books-state.json',settingsFile=base+'/books-settings.json';
const legacyFile='/home/lumine/.openclaw/character-book-asmoday-20261215.json';
const queues=new Map();let syncing=false,botId,legacyRegisteredAt=0;
const messageCache=new Map();
const state=fs.existsSync(stateFile)?JSON.parse(fs.readFileSync(stateFile,'utf8')):{books:{}};
const write=()=>{fs.writeFileSync(stateFile+'.tmp',JSON.stringify(state),{mode:0o600});fs.renameSync(stateFile+'.tmp',stateFile);};
function log(event,extra={}){fs.appendFileSync(base+'/books-events.jsonl',JSON.stringify({time:Date.now(),event,...extra})+'\n');}
function serial(id,task){const pending=(queues.get(id)||Promise.resolve()).catch(()=>{}).then(task);queues.set(id,pending);return pending.finally(()=>{if(queues.get(id)===pending)queues.delete(id);});}
const discord=createDiscordClient({token:process.env.DISCORD_BOT_TOKEN});
async function relay(path,body){
 const url=new URL(process.env.JELLYFISH_RELAY_ORIGIN);
 if(url.protocol!=='https:'||url.username||url.password||url.pathname!=='/'||url.search||url.hash)throw Error('Invalid relay origin');
 const r=await fetch(url.origin+'/internal/lore-books/'+path,{method:'POST',headers:{Authorization:'Bearer '+process.env.JELLYFISH_IMAGE_REVIEW_TOKEN,'Content-Type':'application/json'},body:JSON.stringify(body),redirect:'error',signal:AbortSignal.timeout(20000)});
 if(!r.ok)throw Error('Relay HTTP '+r.status);return await r.json();
}
async function read(ref){
 if(!botId)botId=(await discord('/users/@me')).id;
 const key=ref.channel+'/'+ref.message,cached=messageCache.get(key);
 if(cached&&cached.until>Date.now())return cached.message;
 let chosen=ref,m;
 try{m=await discord('/channels/'+ref.channel+'/messages/'+ref.message);}
 catch(error){
  if(error.message==='Discord HTTP 404'&&ref.fallback){
   chosen=ref.fallback;
   try{m=await discord('/channels/'+chosen.channel+'/messages/'+chosen.message);}
   catch(archiveError){archiveError.source={channel:ref.channel,message:ref.message,fallback:chosen};throw archiveError;}
  }
  else{error.source={channel:ref.channel,message:ref.message};throw error;}
 }
 if(m.author?.id!==botId||m.channel_id!==chosen.channel||m.id!==chosen.message||m.message_snapshots?.length)throw Error('Unverified public source');
 messageCache.set(key,{message:m,until:Date.now()+15*60000});return m;
}
function register(book){
 const id=bookId(book.key),entries=['prev','talk','next'].map(action=>({id:'jellybook2_'+id+'_'+action,kind:'button',label:action,callbackData:'jellybook:v2:'+id+':'+action,reusable:true,allowedUsers:[book.owner],accountId:'default',consumptionGroupId:'jellybook2_'+id,consumptionGroupEntryIds:['prev','talk','next'].map(a=>'jellybook2_'+id+'_'+a)}));
 registerButtons({buildResult:{entries,modals:[]},messageId:book.message,ttlMs:30*24*3600*1000});
}
function registerLegacy(){
 if(!fs.existsSync(legacyFile))return;
 const c=JSON.parse(fs.readFileSync(legacyFile,'utf8'));if(!c.message)return;
 const ids=Object.values(c.componentIds),entries=Object.entries(c.componentIds).map(([action,id])=>({id,kind:'button',label:action,callbackData:'jellybook:asmoday:'+action,reusable:true,allowedUsers:[c.owner],accountId:'default',consumptionGroupId:'jellybook-asmoday-20261215',consumptionGroupEntryIds:ids}));
 registerButtons({buildResult:{entries,modals:[]},messageId:c.message,ttlMs:30*24*3600*1000});
 legacyRegisteredAt=Date.now();
}
async function publish(entry,index,resolvedBook){
 if(!botId)botId=(await discord('/users/@me')).id;
 const book=entry.book,path='/channels/'+book.channel+'/messages/'+book.message;
 if(book.key!=='legacy:asmoday'){
  const currentBook=resolvedBook||await relay('resolve',{key:book.key,message:book.message});
  if(currentBook.revision!==book.revision)throw Error('Book grouping changed; preserve root until refresh');
 }
 const before=await discord(path);
 if(before.author?.id!==botId||before.channel_id!==book.channel)throw Error('Unverified book root');
 const current=hash(canonical(before.components));
 if(!entry.originalComponents){entry.originalComponents=before.components;write();}
 if(entry.pendingHash){
  if(current===entry.pendingHash){entry.lastHash=current;entry.index=entry.pendingIndex;delete entry.pendingHash;delete entry.pendingIndex;write();}
  else if(current!==entry.lastHash)throw Error('Uncertain book edit; preserve current root');
 }
 if(entry.lastHash&&current!==entry.lastHash){
  // The earlier fallback chat handler could render an approved page without
  // updating the book hash. Accept only the exact current source-bound page;
  // arbitrary external edits still remain protected.
  const expected=await renderPage(book,entry.pages,entry.index,read);
  if(current!==hash(canonical(expected)))throw Error('Book edited elsewhere; preserve current root');
  entry.lastHash=current;write();log('verified_page_reconciled',{id:bookId(book.key),index:entry.index});
 }
 const components=await renderPage(book,entry.pages,index,read);
 entry.lastHash=current;entry.pendingHash=hash(canonical(components));entry.pendingIndex=index;write();
 const after=await discord(path,{components,allowed_mentions:{parse:[]}},'PATCH');
 if(after.id!==book.message||after.channel_id!==book.channel||after.author?.id!==botId)throw Error('Book edit returned an unverified root');
 // Discord supplies component ids; compare a canonical public presentation.
 if(canonical(after.components)!==canonical(components))throw Error('Book readback mismatch');
 entry.lastHash=hash(canonical(after.components));entry.index=index;entry.publishedRevision=book.revision;entry.layoutVersion=LAYOUT_VERSION;entry.refreshedAt=Date.now();
 if(book.ownership)entry.publishedOwnership=book.ownership;
 if(entry.nextViewRevision)entry.viewRevision=entry.nextViewRevision;
 delete entry.nextViewRevision;delete entry.pendingHash;delete entry.pendingIndex;write();
}
function viewBook(book){return presentedBook(book,Object.values(state.books).map(e=>e.publishedOwnership).filter(Boolean));}
function viewRevision(book){return book.key.endsWith(':npcs')?hash(viewBook(book).sources.map(r=>r.channel+'/'+r.message)):undefined;}
async function hydrate(book){
 const view=viewBook(book);return buildPages(view,await sourceMessages(view));
}
async function sourceMessages(book){
 const messages=new Map();
 for(const ref of book.sources){
  try{messages.set(ref.channel+'/'+ref.message,await read(ref));}
  catch(error){if(error.message==='Discord HTTP 404')messages.set(ref.channel+'/'+ref.message,{unavailable:true});else throw error;}
  // The shared Discord transport already serialises requests and obeys cooldowns.
  // Cached sources need no additional per-message delay during cover refreshes.
 }
 return messages;
}
export async function syncBooks(){
 if(syncing||!fs.existsSync(settingsFile))return;syncing=true;
 try{
  const settings=JSON.parse(fs.readFileSync(settingsFile,'utf8'));if(!settings.enabled)return;
  botId=(await discord('/users/@me')).id;
  const catalogue=await relay('catalogue',{});let changed=0;
  if(settings.auto&&fs.existsSync(legacyFile)){
   try{
   const c=JSON.parse(fs.readFileSync(legacyFile,'utf8'));
   const book={key:'legacy:asmoday',title:'Asmoday',subjects:['Asmoday'],channel:c.channel,message:c.message,thread:c.message,guild:c.guild,owner:c.owner,
    sources:c.sources.map((s,i)=>({...s,kind:['image','video','lore'][i],...(i<2?{cover:{subject:'Asmoday',kind:i===0?'splash':'turntable'}}:{}),source_key:'asmoday-approved-'+i,status:'RUMOR',narrative:i===2}))};
   const anchors=Array.from((await sourceMessages(book)).values());
   const npcs=catalogue.books.filter(b=>b.key.endsWith(':npcs'));
   book.sources=legacyCharacterSources(book.sources,anchors,npcs,'Asmoday');
   book.ownership=legacySourceOwnership(book.sources,anchors,npcs,'Asmoday',book.key);
   book.revision=hash(book);catalogue.books.unshift(book);
   }catch(error){log('legacy_sync_deferred',{reason:error.message});}
  }
  for(const book of catalogue.books){
   if(!book.owner||book.guild!==settings.guild||![settings.channel,...(settings.channels||[])].includes(book.channel))continue;
   if(!settings.auto&&!(settings.keys||[]).includes(book.key))continue;
   const id=bookId(book.key);const previous=state.books[id];
   if(previous?.book.message!==undefined&&previous.book.message!==book.message)throw Error('Book root identity changed');
   register(book);
   if(refreshDeferred(previous,state.failures?.[id],book))continue;
   const nextViewRevision=viewRevision(book);
   if(!publicationDue(previous,book)&&previous?.viewRevision===nextViewRevision)continue;
   if(changed>=6)continue;
   try{
    // Cover selection is part of the source inventory; rebuild it on layout
    // changes as well as ordinary source/periodic refreshes, outside the click lock.
    const pages=await hydrate(book);
    await serial(id,async()=>{
    if(book.key!=='legacy:asmoday')await relay('activate',{key:book.key,message:book.message,revision:book.revision});
    const entry={...state.books[id],book,pages,index:0,nextViewRevision};state.books[id]=entry;write();
    await publish(entry,0);log('book_updated',{id,message:book.message,pages:pages.length,revision:book.revision});
   });changed++;if(state.failures)delete state.failures[id];}
   catch(error){state.failures||={};state.failures[id]={revision:book.revision,retryAt:Date.now()+10*60000,reason:error.message};write();log('book_deferred',{id,reason:error.message});}
  }
  state.lastSync=Date.now();write();
 }catch(error){log('sync_deferred',{reason:error.message});}
 finally{syncing=false;}
}
export function registerCharacterBook(api){
 // The host can clear handler registrations between plugin discovery and live
 // activation. Always register the callback for the current host API; guard only
 // background timers, otherwise clicks fall through to the chat agent.
 const guard=Symbol.for('jellyfish.loreBooks.registered');
 registerLegacy();for(const e of Object.values(state.books))register(e.book);
 api.registerInteractiveHandler({channel:'discord',namespace:'jellybook',handler:async ctx=>{
  const parts=ctx.interaction.payload.split(':');
  try{
   if(parts[0]==='asmoday'){
    const c=JSON.parse(fs.readFileSync(legacyFile,'utf8'));
    if(ctx.senderId!==c.owner||ctx.guildId!==c.guild||ctx.interaction.messageId!==c.message)return {handled:true};
    await ctx.respond.acknowledge();
    const upgraded=state.books[bookId('legacy:asmoday')];
    if(upgraded){
     const kind={0:'cover',1:'lore',2:'gallery',3:'video'}[parts[1]];
     const index=upgraded.pages.findIndex(p=>p.kind===kind);
     if(index>=0)await serial(bookId('legacy:asmoday'),()=>publish(upgraded,index));
     return {handled:true};
    }
    const components=await renderLegacyPage(c,Number(parts[1]),path=>discord(path));
    await discord('/channels/'+c.channel+'/messages/'+c.message,{components,allowed_mentions:{parse:[]}},'PATCH');return {handled:true};
   }
   if(parts[0]!=='v2')return {handled:true};
   const entry=state.books[parts[1]];if(!entry)return {handled:true};
   const book=entry.book;
   if(ctx.senderId!==book.owner||ctx.guildId!==book.guild||ctx.interaction.messageId!==book.message)return {handled:true};
   await ctx.respond.acknowledge();
   if(parts[2]==='talk'){
    const thread=await discord('/channels/'+book.thread);
    if(thread.parent_id!==book.channel||thread.thread_metadata?.locked)throw Error('Discussion unavailable');
    if(thread.thread_metadata?.archived)await discord('/channels/'+thread.id,{archived:false},'PATCH');
    await ctx.respond.followUp({text:'[♡ '+book.title+' · our discussion](https://discord.com/channels/'+book.guild+'/'+thread.id+')',ephemeral:true});
   }else if(['prev','next'].includes(parts[2])){
    await serial(parts[1],async()=>{
     let current;
     if(book.key!=='legacy:asmoday'){
      current=await relay('resolve',{key:book.key,message:book.message});
      if(current.revision!==entry.book.revision){entry.pages=await hydrate(current);entry.book=current;entry.index=0;await publish(entry,0);return;}
     }
     const index=(entry.index+(parts[2]==='next'?1:-1)+entry.pages.length)%entry.pages.length;
     const started=Date.now();await publish(entry,index,current);log('page_changed',{id:parts[1],index,durationMs:Date.now()-started});
    });
   }
  }catch(error){log('interaction_deferred',{reason:error.message});await ctx.respond.followUp({text:'This page could not refresh just now. Your original cards and discussion are still safe.',ephemeral:true});}
  return {handled:true};
 }});
 const registered=globalThis[Symbol.for('openclaw.pluginInteractiveState')]?.interactiveHandlers?.get('discord:jellybook');
 fs.writeFileSync(base+'/books-registration.json',JSON.stringify({time:Date.now(),pid:process.pid,books:Object.keys(state.books).length,nativeHandlerRegistered:!!registered}));
 if(globalThis[guard])return;globalThis[guard]=true;
 const timer=setInterval(()=>{if(Date.now()-legacyRegisteredAt>6*3600*1000)registerLegacy();void syncBooks();},30000);timer.unref();
 setTimeout(()=>void syncBooks(),10000).unref();
}

export async function verifyBooks(){
 botId=(await discord('/users/@me')).id;const proof=[];
 for(const [id,entry] of Object.entries(state.books)){
  const root=await discord('/channels/'+entry.book.channel+'/messages/'+entry.book.message);
  proof.push({id,title:entry.book.title,message:entry.book.message,pages:entry.pages.length,
   owner_verified:root.author?.id===botId,presentation_matches:hash(canonical(root.components))===entry.lastHash,
   controls:root.components?.at(-1)?.components?.at(-1)?.components?.map(c=>c.label),pending:!!entry.pendingHash});
  await new Promise(r=>setTimeout(r,250));
 }
 return proof;
}

// Explicit operator repair only, never automatic: retain the bot-authored
// fallback presentation before restoring the approved, source-bound page.
export async function repairVerifiedBook(id){
 const entry=state.books[id];if(!entry)throw Error('Unknown managed book');
 if(!botId)botId=(await discord('/users/@me')).id;
 const book=entry.book,root=await discord('/channels/'+book.channel+'/messages/'+book.message);
 if(root.id!==book.message||root.author?.id!==botId||root.channel_id!==book.channel||!JSON.stringify(root.components).includes('jellybook2_'+id+'_'))throw Error('Unverified managed root; preserve it');
 const backup=base+'/fallback-root-'+id+'-'+Date.now()+'.json';
 fs.writeFileSync(backup,JSON.stringify({message:root.id,components:root.components}),{mode:0o600});
 entry.lastHash=hash(canonical(root.components));delete entry.pendingHash;delete entry.pendingIndex;write();
 await publish(entry,Math.min(entry.index,entry.pages.length-1));
 log('owner_requested_root_repaired',{id,message:book.message});
 return {id,message:book.message,backupSaved:true,repaired:true};
}

export async function previewBooks(keys=[]){
 botId=(await discord('/users/@me')).id;const catalogue=await relay('catalogue',{}),proof=[];
 for(const book of catalogue.books){
  if(keys.length&&!keys.includes(book.key))continue;
  try{
   const view=viewBook(book),messages=await sourceMessages(view);
   const pages=buildPages(view,messages);const layouts=[];
   for(let index=0;index<pages.length;index++){
    const components=await renderPage(book,pages,index,async ref=>messages.get(ref.channel+'/'+ref.message));
    let count=0,text=0,media=0;
    const walk=v=>{if(Array.isArray(v)){v.forEach(walk);return;}if(!v||typeof v!=='object')return;if(v.type){count++;if(v.type===10)text+=v.content.length;if(v.type===12)media+=v.items.length;}if(v.components)walk(v.components);};walk(components);
    if(count>40||text>4000||media>10)throw Error('Native page capacity exceeded');
    layouts.push({kind:pages[index].kind,components:count,text,media,padding:components[0].components.filter(c=>c.type===14).length});
   }
   proof.push({key:book.key,title:book.title,message:book.message,sources:book.sources.length,pages:pages.length,unavailable:[...messages.values()].filter(m=>m.unavailable).length,layouts,valid:true});
  }catch(error){proof.push({key:book.key,title:book.title,valid:false,reason:error.message,source:error.source});}
  fs.writeFileSync(base+'/preview-progress.json',JSON.stringify({time:Date.now(),checked:proof.length,total:keys.length||catalogue.books.length,results:proof.map(p=>({title:p.title,valid:p.valid,reason:p.reason}))}));
 }
 return proof;
}

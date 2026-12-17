import {createHash} from 'node:crypto';
export const bookId=key=>createHash('sha256').update(key).digest('hex').slice(0,20);
export const hash=value=>createHash('sha256').update(JSON.stringify(value)).digest('hex');
export const LAYOUT_VERSION='lore-meta-book-subject-cover-v6';
function coveredPosts(messages){
 const covered=new Set();
 for(const message of messages){
  for(const match of JSON.stringify(message).matchAll(/(?:reddit\.com\/[^\s"<>]*?comments\/|redd\.it\/)([a-z0-9]+)/gi))covered.add('reddit:'+match[1].toLowerCase());
 }
 return covered;
}
export function legacyCharacterSources(anchors,messages,books,name){
 const covered=coveredPosts(messages);
 const seen=new Set(anchors.map(r=>r.channel+'/'+r.message)),result=[...anchors];
 for(const book of books){
  for(const ref of book.sources||[]){
   const words=String(ref.title||'').toLowerCase().split(/[^a-z0-9]+/);
   const id=ref.channel+'/'+ref.message;
   if(!words.includes(name.toLowerCase())||seen.has(id)||covered.has(ref.source_key))continue;
   seen.add(id);result.push(ref);
  }
 }
 return result;
}
export function legacySourceOwnership(sources,messages,books,name,owner){
 const covered=coveredPosts(messages),refs=new Set(sources.map(r=>r.channel+'/'+r.message));
 for(const book of books)for(const ref of book.sources||[]){
  const named=String(ref.title||'').toLowerCase().split(/[^a-z0-9]+/).includes(name.toLowerCase());
  // A post can contain several NPCs: never hide an unnamed sibling asset just
  // because its post URL appears in the dedicated character's gallery.
  if(named&&covered.has(ref.source_key))refs.add(ref.channel+'/'+ref.message);
 }
 return {owner,refs:[...refs].sort()};
}
export function presentedBook(book,ownerships=[]){
 if(!book.key.endsWith(':npcs'))return book;
 const owned=new Set(ownerships.filter(o=>o?.owner&&o.owner!==book.key).flatMap(o=>o.refs||[]));
 const sources=book.sources.filter(r=>!owned.has(r.channel+'/'+r.message));
 return {...book,sources,empty:sources.length===0};
}
export const publicationDue=(entry,book,now=Date.now())=>entry?.layoutVersion!==LAYOUT_VERSION||entry?.publishedRevision!==book.revision||entry?.pages?.[0]?.kind==='intro'||!!entry?.pendingHash||now-(entry?.refreshedAt||0)>6*3600*1000;
export const refreshDeferred=(entry,failure,book,now=Date.now())=>failure?.revision===book.revision&&failure.retryAt>now&&!/^Relay HTTP 5\d\d$/.test(failure.reason)&&!(failure.reason==='Relay HTTP 409'&&!entry?.pendingHash&&entry?.layoutVersion!==LAYOUT_VERSION);
export function canonicalComponents(value){
 const keys=new Set(['type','content','accent_color','components','items','media','url','description','style','label','custom_id','disabled','divider','spacing']);
 function clean(v){
  if(Array.isArray(v))return v.map(clean);
  if(!v||typeof v!=='object')return v;
  return Object.fromEntries(Object.entries(v).filter(([k,x])=>keys.has(k)&&x!==''&&!(k==='disabled'&&x===false)).sort(([a],[b])=>a.localeCompare(b)).map(([k,x])=>{
   if(k==='url'&&typeof x==='string'){
    const u=new URL(x);if(['cdn.discordapp.com','media.discordapp.net'].includes(u.hostname)&&u.pathname.startsWith('/attachments/')){for(const name of ['ex','is','hm'])u.searchParams.delete(name);x=u.href;}
   }
   return [k,clean(x)];
  }));
 }
 return JSON.stringify(clean(value));
}
const safeTitle=s=>String(s).replace(/[\r\n*_`<>@]/g,'').slice(0,100);
function safeMedia(url){
 const u=new URL(url);
 if(u.protocol!=='https:'||!['cdn.discordapp.com','media.discordapp.net'].includes(u.hostname)||!u.pathname.startsWith('/attachments/'))throw Error('Unapproved source media');
 return u.href;
}
export function extract(message){
 const texts=[],media=[],sizes=[];
 function walk(node){
  if(Array.isArray(node)){node.forEach(walk);return;}
  if(!node||typeof node!=='object')return;
  if(node.type===10&&typeof node.content==='string')texts.push(node.content);
  if(node.type===12)for(const item of node.items||[]){media.push({media:{url:safeMedia(item.media.url)},description:String(item.description||'').slice(0,200)});sizes.push({width:item.media.width,height:item.media.height});}
  if(node.components)walk(node.components);
 }
 walk(message.components||[]);
 if(!texts.length){if(message.content)texts.push(message.content);for(const e of message.embeds||[])texts.push([e.title,e.description,e.footer?.text].filter(Boolean).join('\n'));}
 if(!media.length)for(const a of message.attachments||[])if(/^(image|video)\//.test(a.content_type||'')){media.push({media:{url:safeMedia(a.url)},description:safeTitle(a.filename||'View')});sizes.push({width:a.width,height:a.height});}
 const raw=texts.join('\n\n');
 const footers=raw.split('\n').filter(l=>l.trim().startsWith('-#'));
 return {text:raw.split('\n').filter(l=>!l.trim().startsWith('-#')).join('\n').trim(),footer:footers.join(' ✧ ').replace(/-#\s*/g,''),media,sizes};
}
function details(raw,ref,url){
 const clean=s=>s.replace(/(?:\s*[·✧]\s*){2,}/g,' ✧ ').replace(/^[·✧\s]+|[·✧\s]+$/g,'').trim();
 raw=clean(raw.replace(/\bSilent\s+(?:video|loop)\.?/gi,'').replace(/\[Watch video\]/gi,'[Video]'));
 if(/\[[^\]]+\]\(/.test(raw)&&raw.length<=600)return raw;
 const status=ref.status==='RUMOR'?'RUMOUR':ref.status;
 const linked=url?'['+status+']('+url+')':status;
 const states=new Set((raw.match(/\b(?:RUMOU?R|BETA|OFFICIAL|CONFIRMED|NOTE)\b/gi)||[]).map(s=>s.toUpperCase().replace('RUMOR','RUMOUR')));
 if(states.size>1)return raw+(url?' ✧ [Source]('+url+')':'');
 return [linked,clean(raw.replace(/\b(?:RUMOU?R|BETA|OFFICIAL|CONFIRMED|NOTE)\b/gi,''))].filter(Boolean).join(' ✧ ');
}
export function splitText(text,limit=900){
 const chunks=[];let current='';
 for(const p of text.split(/\n\s*\n/)){
  if(p.length>limit){if(current)chunks.push(current);current='';let rest=p;while(rest.length>limit){let cut=rest.lastIndexOf(' ',limit);if(cut<limit/2)cut=limit;chunks.push(rest.slice(0,cut));rest=rest.slice(cut).trimStart();}current=rest;}
  else if(current.length+p.length+2>limit){chunks.push(current);current=p;}
  else current+=(current?'\n\n':'')+p;
 }
 if(current)chunks.push(current);
 return chunks;
}
export function buildPages(book,messages){
 if(book.empty)return [{kind:'empty',text:'These updates were regrouped. Your discussion is still available.',refs:[],footer:''}];
 const groups=new Map(),lore=[],seen=new Set(),unavailable=[],heroes=[];
 for(const ref of book.sources){
  const message=messages.get(ref.channel+'/'+ref.message);
  if(message?.unavailable){unavailable.push(ref);continue;}
  if(!message)throw Error('Source was not loaded');
  if(message.channel_id&&message.id){const actual=message.channel_id+'/'+message.id;if(seen.has(actual))continue;seen.add(actual);}
  const view=extract(message);
  const post=/^reddit:([a-z0-9]+)$/.exec(ref.source_key);
  const publicURL=post?'https://www.reddit.com/comments/'+post[1]+'/':message.id&&message.channel_id&&book.guild?'https://discord.com/channels/'+book.guild+'/'+message.channel_id+'/'+message.id:ref.public_url;
  view.footer=details(view.footer,ref,publicURL);
  if(book.subjects?.includes(ref.cover?.subject)&&view.media.length){
   const animated=view.media.findIndex(i=>/\.(?:avif|gif)(?:\?|$)|\/genshin-loop\.webp(?:\?|$)/i.test(i.media.url));
   const offset=animated>=0?animated:0;
   heroes.push({kind:'cover',offset,count:1,loop:animated>=0,sizes:[view.sizes[offset]],refs:[{...ref,count:view.media.length}],footer:view.footer,coverKind:ref.cover.kind});
  }
  if(ref.cover_only)continue;
  if(!view.media.length){
   for(const text of splitText(view.text))if(text)lore.push({kind:'lore',text,footer:view.footer,refs:[ref]});
   continue;
  }
  if(ref.narrative)for(const text of splitText(view.text))if(text)lore.push({kind:'lore',text,footer:view.footer,refs:[ref]});
  const key=[ref.source_key,ref.status,ref.kind].join('|');
  if(!groups.has(key))groups.set(key,{kind:ref.kind==='video'?'video':'gallery',refs:[],sizes:[],loop:false,count:0,footer:view.footer,text:view.text});
  const g=groups.get(key);
  const loopIndex=ref.kind==='video'?view.media.findIndex(i=>/\.(?:avif|gif)(?:\?|$)|\/genshin-loop\.webp(?:\?|$)/i.test(i.media.url)):-1;
  if(loopIndex>=0&&g.loopIndex===undefined)g.loopIndex=g.count+loopIndex;
  g.refs.push({...ref,count:view.media.length});g.sizes.push(...view.sizes);g.count+=view.media.length;
 }
 const media=[];
 for(const group of groups.values())for(let offset=0;offset<group.count;offset+=10)media.push({...group,offset,loop:group.loopIndex>=offset&&group.loopIndex<offset+10,count:Math.min(10,group.count-offset),sizes:group.sizes.slice(offset,offset+10)});
 const words=p=>p.refs.map(r=>r.title||'').join(' ');
 const aesthetic=p=>/entrance|turntable|model.*(?:spin|rotat|circl)|stair|idle|wish animation/i.test(words(p));
 const splash=p=>/splash(?: art)?|illustration/i.test(words(p));
 // Recognise existing GIF/AVIF and our verified libwebp_anim pipeline filename.
 // Other WebP pictures are not assumed animated; MP4 playback is client-dependent.
 // One cover item keeps the opening compact without cropping source media.
 const rank=p=>p.loop?({turntable:0,entrance:1,splash:2,model:3}[p.coverKind]??9):20+({splash:0,entrance:2,turntable:3,model:4}[p.coverKind]??9);
 const subjectCover=heroes.sort((a,b)=>rank(a)-rank(b))[0];
 const cover=book.subjects?.length?subjectCover:media.find(p=>p.loop&&aesthetic(p))||media.find(p=>p.loop)||media.find(splash)||media.find(p=>p.kind==='video'&&aesthetic(p))||media[0];
 const coverOffset=cover?.loop?cover.loopIndex:cover?.offset||0;
 const first=subjectCover?[subjectCover]:cover?[{...cover,kind:'cover',offset:coverOffset,count:1,sizes:cover.sizes.slice(coverOffset-cover.offset,coverOffset-cover.offset+1)}]:[];
 // No verified portrait is not an empty book. Open on actual notes rather than
 // an empty title; keep media and every remaining text page available behind it.
 if(!cover&&book.subjects?.length){
  if(lore.length)first.push(lore.shift());
  else if(media.length&&media[0].text){
   const summary=media[0].text.split('\n').filter(l=>!/^\s*(?:\[(?:Source|Original source|Watch video|Video)\]\(|Silent (?:video|loop)\.?$|(?:RUMOU?R|BETA|OFFICIAL|CONFIRMED)\s*$)/i.test(l)).join('\n').trim();
   first.push({kind:'lore',text:splitText(summary)[0],refs:media[0].refs,footer:media[0].footer});
  }
 }
 const pages=[...first,...media.filter(p=>p.kind==='gallery'),...media.filter(p=>p.kind==='video'),...lore];
 if(!pages.length)throw Error('No readable public pages');
 if(unavailable.length){
  const lines=unavailable.map(ref=>{
   const title=String(ref.title||'Earlier source').replace(/[\[\]<>@\r\n]/g,'');
   const post=/^reddit:([a-z0-9]+)$/.exec(ref.source_key);
   return '• '+(post?'['+title+'](https://www.reddit.com/comments/'+post[1]+'/)' :title)+' · '+ref.status;
  });
  const batches=[];let batch='';for(const line of lines){if(batch.length+line.length>800){batches.push(batch);batch='';}batch+=(batch?'\n':'')+line;}if(batch)batches.push(batch);
  for(const text of batches)pages.push({kind:'archive',text:'**✦ '+safeTitle(book.title)+' · earlier sources**\n\nThese earlier Discord cards could not be opened.\n\n'+text,refs:[],footer:'Earlier source references'});
 }
 return pages;
}
export async function renderPage(book,pages,index,read,options={}){
 if(!Number.isInteger(index)||index<0||index>=pages.length)throw Error('Invalid book page');
 const page=pages[index],body=[];
 if(page.kind==='lore'||page.kind==='archive'){
  const [first,...rest]=page.text.split('\n');
  const title=first.replace(/\*\*/g,'').replace(/^#+\s*/,'').replace(/^[✦✧⋆☆★\s]+/,'');
  const text=first.length<=110&&/^(?:\*\*|#|✦)/.test(first)?'**✦ '+title+'**\n'+rest.join('\n'):'**✦ '+safeTitle(book.title)+(book.key.startsWith('meta:')?' · notes':' · lore')+'**\n\n'+page.text;
  body.push({type:10,content:text.trimEnd()});
 }
 else if(page.kind==='intro')body.push({type:10,content:'**✦ '+safeTitle(book.title)+'**'});
 else if(page.kind==='empty')body.push({type:10,content:'**✦ '+safeTitle(book.title)+'**\n\n'+page.text});
 else{
  const selected=[];let skip=page.offset;
  for(const ref of page.refs){
   if(skip>=ref.count){skip-=ref.count;continue;}
   const items=extract(await read(ref)).media;
   if(items.length!==ref.count)throw Error('Source gallery changed; refresh catalogue before editing');
   selected.push(...items.slice(skip,skip+page.count-selected.length));skip=0;
   if(selected.length===page.count)break;
  }
  if(selected.length!==page.count)throw Error('Source gallery changed; refresh catalogue before editing');
  const label=page.kind==='cover'?'':page.kind==='video'?' · in motion':' · gallery';
  body.push({type:10,content:'**✦ '+safeTitle(book.title)+label+'**'},{type:12,items:selected});
 }
 const footer=[`${index+1}/${pages.length}`,page.footer||page.refs[0]?.status].filter(Boolean).join(' ✧ ');
 body.push({type:10,content:'-# '+footer});
 const id=bookId(book.key);
 const button=(label,action)=>({type:2,style:2,label,custom_id:'occomp:cid=jellybook2_'+id+'_'+action});
 const chat=book.guild&&book.thread?{type:2,style:5,label:'♡',url:'https://discord.com/channels/'+book.guild+'/'+book.thread}:button('♡','talk');
 body.push({type:1,components:page.kind==='empty'?[chat]:[button('‹','prev'),chat,button('›','next')]});
 return [{type:17,accent_color:0xCDA6C9,components:body}];
}

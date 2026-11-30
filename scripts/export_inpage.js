// export_inpage.js - export all X bookmarks (with self-reply chains and media URLs).
//
// HOW TO RUN (built-in browser pane or your own Chrome, logged in to X):
//   1. Load https://x.com/home  (a fresh page load, NOT the bookmarks page, so the
//      bookmark list is fetched after this script starts listening).
//   2. Run this whole script in the page (DevTools console, or Claude's javascript tool).
//   3. Watch progress:  __hindsight.status   (about 10-20 s per bookmark that has a thread)
//      To stop early and keep what's done:  window.__HINDSIGHT_STOP = true
//   4. When status starts with "done", click the pink COPY BOOKMARK EXPORT button
//      (top left), then save the clipboard:
//        [IO.File]::WriteAllText("<repo>\export\raw_all.json", (Get-Clipboard -Raw), (New-Object Text.UTF8Encoding $false))
//   5. py finalise.py
//
// Progress is kept in the page's IndexedDB ("hindsight"), so if the page reloads you can run
// it again and finished bookmarks are skipped. Clear it with: indexedDB.deleteDatabase('hindsight')
//
// Written against X's late-2026 data format (details.full_text, note_tweet,
// media_entities2, reply_to_results, details.created_at_ms). If X changes it again,
// only the helper functions under "field helpers" should need updating.

// Translations: for tweets X marks as non-English, X's own English translation (the text you see
// after "Show translation", from grok_translated_post_with_availability) is saved as text_en with
// lang_src. Non-English bookmarks are always opened so every tweet in their thread gets one.

window.__hindsight = {tweets:{}, trans:{}, order:[], done:{}, status:'starting', err:null, rl:false, listDone:false};
// `void`: run in the background. Without it, a tool that runs this script (the app does, via Playwright)
// waits for the whole export to finish, so it can't show progress or pass on a Stop in between.
void (async function(){
 const S=window.__hindsight;
 // ---- persistent store (survives a reload) ----
 const idb = await new Promise((res,rej)=>{const r=indexedDB.open('hindsight',1); r.onupgradeneeded=()=>r.result.createObjectStore('kv'); r.onsuccess=()=>res(r.result); r.onerror=()=>rej(r.error);});
 const put=(k,v)=>new Promise(res=>{const tx=idb.transaction('kv','readwrite'); tx.objectStore('kv').put(v,k); tx.oncomplete=res; tx.onerror=res;});
 const get=k=>new Promise(res=>{const q=idb.transaction('kv').objectStore('kv').get(k); q.onsuccess=()=>res(q.result); q.onerror=()=>res(undefined);});

 // ---- capture X's own GraphQL responses ----
 const keep=t=>{ const o=S.tweets[t.rest_id]; if(!o || Object.keys(t).length>Object.keys(o).length) S.tweets[t.rest_id]=t;
   // X sends several copies of a tweet; only some carry the translation, so collect it from any copy
   const g=t.grok_translated_post_with_availability?.data;
   if(g?.translation && !S.trans[t.rest_id]) S.trans[t.rest_id]={text:g.translation, from:g.source_language||t.legacy?.lang||''}; };
 const walk=o=>{ if(Array.isArray(o)){o.forEach(walk);return;} if(o&&typeof o==='object'){ if(o.__typename==='Tweet'&&o.rest_id&&o.details) keep(o); for(const v of Object.values(o)) walk(v);} };
 const handle=(url,txt,status)=>{ const name=url.split('?')[0].split('/').pop(); if(!/^(BookmarkTimeline|Bookmarks|TweetDetail)$/.test(name)) return;
   if(status===429){ S.rl=true; return; }
   let j; try{ j=JSON.parse(txt);}catch(e){return;} walk(j);
   if(name!=='TweetDetail'){ const ins=j?.data?.bookmark_timeline_v2?.timeline?.instructions||[];
     for(const e of ins.flatMap(i=>i.entries||[])){ let r=e.content?.content?.tweet_results?.result; if(!r) continue; if(r.tweet) r=r.tweet; if(r.rest_id && !S.order.includes(r.rest_id)) S.order.push(r.rest_id); } } };
 const of=window.fetch; window.fetch=async function(...a){ const r=await of.apply(this,a); try{ const u=typeof a[0]==='string'?a[0]:a[0].url; if(u.includes('/graphql/')) r.clone().text().then(t=>handle(u,t,r.status)); }catch(e){} return r; };
 const oo=XMLHttpRequest.prototype.open, os=XMLHttpRequest.prototype.send;
 XMLHttpRequest.prototype.open=function(m,u,...x){ this.__u3=String(u); return oo.call(this,m,u,...x); };
 XMLHttpRequest.prototype.send=function(...a){ this.addEventListener('load',()=>{ try{ if(this.__u3.includes('/graphql/')) handle(this.__u3,(this.responseType===''||this.responseType==='text')?this.responseText:JSON.stringify(this.response),this.status); }catch(e){} }); return os.apply(this,a); };

 // ---- navigation (in-app, so the listener above stays installed) ----
 // stop early (set by the app's Stop sync button): waits end at once, and the run finishes with what it has
 const STOP=()=>!!window.__HINDSIGHT_STOP;
 const sleep=async ms=>{ const end=Date.now()+ms; while(Date.now()<end && !STOP()) await new Promise(r=>setTimeout(r,Math.min(500,end-Date.now()))); };
 const go=p=>{ history.pushState({},'',p); window.dispatchEvent(new PopStateEvent('popstate',{state:{}})); };

 // ---- field helpers (X-format specific) ----
 const uidOf=t=>t?.core?.user_results?.result?.rest_id;
 const handleOf=t=>t?.core?.user_results?.result?.core?.screen_name||'unknown';
 const parentId=t=>t?.reply_to_results?.rest_id;
 const text=t=>{ let s=t.note_tweet?.note_tweet_results?.result?.text || t.details?.full_text || '';
   for(const u of (t.url_entities||[])) if(u.url) s=s.split(u.url).join(u.expanded_url||u.url);
   for(const m of (t.media_entities2||[])) if(m.url) s=s.split(m.url).join('');
   return s.replace(/\s*https:\/\/t\.co\/\w+\s*$/,'').trim(); };
 const media=t=>(t.media_entities2||[]).map(m=>{ const o={type:m.type, image:m.media_url_https};
   const vs=(m.video_info?.variants||[]).filter(v=>v.content_type==='video/mp4'); if(vs.length) o.video=vs.sort((a,b)=>(b.bitrate||0)-(a.bitrate||0))[0].url; return o; });
 const quoted=t=>{ for(const [k,v] of Object.entries(t)) if(/quot/i.test(k) && v && typeof v==='object'){ let r=v.result||v; if(r?.tweet) r=r.tweet; if(r?.__typename==='Tweet'&&r.details) return S.tweets[r.rest_id]||r; } return null; };

 // ---- chain = the author's own reply chain containing the bookmarked tweet ----
 const chainFor=bid=>{ const b=S.tweets[bid]; const uid=uidOf(b); let top=b;
   while(parentId(top) && S.tweets[parentId(top)] && uidOf(S.tweets[parentId(top)])===uid) top=S.tweets[parentId(top)];
   const chain=[top]; let cur=top.rest_id; const all=Object.values(S.tweets);
   while(true){ const kids=all.filter(t=>uidOf(t)===uid && parentId(t)===cur).sort((a,c)=>a.rest_id.length-c.rest_id.length||(a.rest_id<c.rest_id?-1:1)); if(!kids.length) break; chain.push(kids[0]); cur=kids[0].rest_id; }
   return chain; };
 const NOT_FOREIGN=/^(en|und|zxx|qme|qam|qht|qct|art)$/;          // English or "no language"
 const foreign=t=>!window.__HINDSIGHT_NO_TRANSLATE && !!(t?.legacy?.lang && !NOT_FOREIGN.test(t.legacy.lang));
 const tw=t=>{ const o={id:t.rest_id, url:`https://x.com/${handleOf(t)}/status/${t.rest_id}`, created:t.details?.created_at_ms?new Date(t.details.created_at_ms).toISOString():'', text:text(t), media:media(t)};
   const tr=S.trans[t.rest_id];
   if(tr && foreign(t) && tr.text.trim()!==o.text.trim()){ o.text_en=tr.text; o.lang_src=tr.from||t.legacy.lang; }
   return o; };
 const build=bid=>{ const b=S.tweets[bid]; const q=quoted(b); const tws=chainFor(bid).map(tw);
   const item={url:`https://x.com/${handleOf(b)}/status/${bid}`, id:bid, author:'@'+handleOf(b), author_name:b.core?.user_results?.result?.core?.name||'', created:tw(b).created, thread_length:tws.length, tweets:tws};
   if(q) item.quoted=tw(q); return item; };

 // ---- copy button (clipboard needs a real click) ----
 const addCopyButton=()=>{ document.getElementById('hindsight-copy')?.remove();
   const json=JSON.stringify(S.order.filter(id=>S.done[id]).map(id=>S.done[id]));
   const b=document.createElement('button'); b.id='hindsight-copy'; b.textContent='COPY BOOKMARK EXPORT';
   Object.assign(b.style,{position:'fixed',top:'10px',left:'10px',zIndex:2147483647,padding:'20px 30px',fontSize:'18px',background:'#e0245e',color:'#fff',border:'none',borderRadius:'8px'});
   b.onclick=async()=>{ try{ await navigator.clipboard.writeText(json); b.textContent='COPIED '+json.length+' chars'; }
     catch(e){ const ta=document.createElement('textarea'); ta.value=json; document.body.appendChild(ta); ta.select(); const ok=document.execCommand('copy'); ta.remove(); b.textContent=(ok?'COPIED (fallback) ':'COPY FAILED ')+json.length; } };
   document.body.appendChild(b); };

 // ---- run ----
 try{
   S.done = (await get('done_v2')) || {};
   const savedOrder = await get('order');
   S.status='loading bookmark list'; go('/i/bookmarks'); await sleep(5000);
   const LIMIT = window.__HINDSIGHT_LIMIT || Infinity;          // optional: newest N bookmarks only (set by the app)
   // Modes (set by the app): 'new' = only bookmarks not in window.__HINDSIGHT_KNOWN (listing stops after
   // STOP_AFTER already-saved bookmarks in a row); 'full' = the complete current list, nothing added
   // from earlier runs (the app uses it to drop un-bookmarked items). Unset = manual run (resumable).
   const MODE = window.__HINDSIGHT_MODE || '';
   const KNOWN = new Set(window.__HINDSIGHT_KNOWN || []);
   const STOP_AFTER = 5;
   const knownRun = ()=>{ let n=0; for(let k=S.order.length-1; k>=0 && KNOWN.has(S.order[k]); k--) n++; return n; };
   const fresh = ()=>S.order.filter(id=>!KNOWN.has(id));
   let idle=0; while(idle<8 && (MODE==='new' ? fresh().length : S.order.length)<LIMIT){
     if(STOP()){ S.stopped=true; break; }
     if(MODE==='new' && knownRun()>=STOP_AFTER) break;
     const n=S.order.length; window.scrollBy(0,5000); await sleep(2500);
     if(S.rl){ S.status='rate-limited while listing, waiting 15 min'; S.rl=false; await sleep(900000); }
     idle = S.order.length===n ? idle+1 : 0;
     S.status = MODE==='new' ? `loading bookmark list: ${fresh().length} new` : `loading bookmark list: ${S.order.length}`; }
   if(savedOrder && LIMIT===Infinity && !MODE) for(const id of savedOrder) if(!S.order.includes(id)) S.order.push(id);
   if(LIMIT===Infinity && MODE!=='new') await put('order', S.order);
   S.listDone=true;
   const ids=(MODE==='new' ? fresh() : S.order).slice(0, LIMIT); let i=0, opened=0, reached=0;
   for(const bid of ids){
     if(STOP()){ S.stopped=true; break; }
     i++; reached=i;
     if(S.done[bid]) continue;
     const b=S.tweets[bid]; if(!b) continue;
     // open the tweet page for possible threads, and for non-English posts (to get every translation)
     if((b.counts?.reply_count||0)>0 || parentId(b) || (foreign(b) && !S.trans[bid])){
       for(let attempt=0; attempt<3; attempt++){
         opened++; S.status=`chains: ${i}/${ids.length} (opened ${opened})`;
         go(`/${handleOf(b)}/status/${bid}`); await sleep(4000);
         let last=-1; for(let k=0;k<6;k++){ const n=Object.keys(S.tweets).length; if(n===last) break; last=n; window.scrollBy(0,4000); await sleep(2500); }
         if(!S.rl || STOP()) break;
         S.status=`rate-limited at ${i}/${ids.length}, waiting 15 min`; S.rl=false; await sleep(900000);
       } }
     // stopped while its thread page was loading: the thread may be incomplete, so leave this one for next time
     if(STOP()){ S.stopped=true; reached=i-1; break; }
     S.done[bid]=build(bid);                     // finished bookmarks are kept even if a stop comes next
     if(i%10===0) await put('done_v2', S.done);
   }
   await put('done_v2', S.done);
   // stopped early: keep exactly the bookmarks reached so far (each one complete)
   const items=(S.stopped ? ids.slice(0, reached) : ids).filter(id=>S.done[id]).map(id=>S.done[id]);
   S.listed = S.order.length;
   S.status=`done${S.stopped ? ' (stopped early)' : ''}: ${items.length} ${MODE==='new'?'new ':''}bookmarks, ${items.filter(x=>x.thread_length>1).length} chains, ${items.reduce((s,x)=>s+x.tweets.reduce((a,t)=>a+t.media.length,0)+(x.quoted?x.quoted.media.length:0),0)} media, ${items.reduce((s,x)=>s+x.tweets.filter(t=>t.text_en).length,0)} translated tweets`;
   S.json = JSON.stringify(items);   // read directly by the app's "Sync from X" (no clipboard needed)
   addCopyButton();
 }catch(e){ S.err=String(e.stack||e); S.status='error'; }
})();

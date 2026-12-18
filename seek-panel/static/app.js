/* 鲨鱼求片站前端 */
(function(){
"use strict";
const SEEK_ROOT=window.__SEEK_ROOT__||document;
const SEEK_HOST=window.__SEEK_HOST__||null;
const SEEK_EMBED=!!window.__SEEK_EMBED__;
const THEME_TARGET=SEEK_HOST||document.documentElement;
const $=s=>SEEK_ROOT.querySelector(s), $$=s=>Array.from(SEEK_ROOT.querySelectorAll(s));
const API=SEEK_EMBED?"/seek":(location.pathname.indexOf("/seek")===0?"/seek":"");
const GENRES={movie:[[28,"动作"],[12,"冒险"],[16,"动画"],[35,"喜剧"],[80,"犯罪"],[99,"纪录片"],[18,"剧情"],[10751,"家庭"],[14,"奇幻"],[36,"历史"],[27,"恐怖"],[10402,"音乐"],[9648,"悬疑"],[10749,"爱情"],[878,"科幻"],[53,"惊悚"],[10752,"战争"],[37,"西部"]],tv:[[10759,"动作冒险"],[16,"动漫"],[35,"喜剧"],[80,"犯罪"],[99,"纪录片"],[18,"剧情"],[10751,"家庭"],[10762,"儿童"],[9648,"悬疑"],[10763,"新闻"],[10764,"真人秀"],[10765,"科幻奇幻"],[10766,"肥皂剧"],[10767,"脱口秀"],[10768,"战争政治"]]};
const ANIME_TERMS={"热血动漫":"热血动漫","治愈动漫":"治愈动漫","校园动漫":"校园动漫","奇幻动漫":"奇幻动漫","战斗动漫":"战斗动漫","日常动漫":"日常动漫","悬疑动漫":"悬疑动漫","科幻动漫":"科幻动漫","恋爱动漫":"恋爱动漫","古风动漫":"古风动漫","搞笑动漫":"搞笑动漫"};
let state={user:localStorage.getItem("seek_user")||"",portalSso:false,stype:"multi",page:1,totalPages:1,query:"",mineStatus:"",category:"trending",filters:{media_type:"",source:"tmdb",sort:"",genre:[],anime_theme:"",year:"",language:"",country:"",library:""},site:{qualities:["1080p"]},emby:{enabled:false}};

function toast(msg,type){const t=$("#toast");t.textContent=msg;t.className="toast show"+(type?" "+type:"");clearTimeout(t._h);t._h=setTimeout(()=>t.classList.remove("show"),2600);}
function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));}
function imgUrl(p,size){if(!p)return "";return API+"/api/img/"+p.replace(/^\//,"")+"?s="+(size||"w500");}
function yearOf(it){const d=it.release_date||it.first_air_date||"";return d?d.slice(0,4):"";}
function kindLabel(it){if(it.media_type==="tv"||it.first_air_date)return "剧集";if(it.media_type==="movie"||it.release_date)return "电影";return state.stype==="tv"?"剧集":state.stype==="movie"?"电影":"影视";}
function titleOf(it){return it.name||it.title||"未知";}

async function api(path,opt){const r=await fetch(API+path,opt);const t=await r.text();let j;try{j=JSON.parse(t);}catch(e){throw new Error("服务器返回异常");}if(!r.ok)throw new Error(j.error||("HTTP "+r.status));return j;}

/* ---- 初始化 ---- */
function applyTheme(theme){
  const dark=theme==="dark";
  THEME_TARGET.dataset.theme=dark?"dark":"light";
  localStorage.setItem("seek_theme",dark?"dark":"light");
  const b=$("#themeToggle"),icon=$("#themeIcon");
  if(b){b.setAttribute("aria-label",dark?"切换亮色主题":"切换暗色主题");b.title=dark?"切换亮色主题":"切换暗色主题";}
  if(icon)icon.textContent=dark?"☀":"☾";
}
let embyStatusPromise = Promise.resolve();
async function init(){
  applyTheme(localStorage.getItem("seek_theme")||(SEEK_EMBED?"dark":"light"));
  bindUI();tickClock();
  state.user = state.user || localStorage.getItem("seek_user") || "访客";
  $("#userName").textContent = state.user;
  loadNotice();
  loadLatest();
  checkLogin();
  embyStatusPromise = api("/api/emby/status").then(e=>{state.emby=e;}).catch(()=>{});
  api("/api/site").then(s=>{state.site=s;if(s.name){$("#logoText").textContent=s.name;$("#footSite").textContent=s.name;if(!SEEK_EMBED)document.title=s.name;}}).catch(()=>{});
  api("/api/health").then(h=>{const dot=$("#mpDot");if(!dot)return;if(h.mp_enabled){dot.className="mp-dot "+(h.mp_ok?"on":"err");dot.title="MoviePilot: "+(h.mp_info||"");$("#mpStatus").textContent=h.mp_ok?" · MP已连接":" · MP异常";}else{dot.className="mp-dot off";dot.title="MoviePilot 未配置";$("#mpStatus").textContent="";}}).catch(()=>{});
}
async function fetchGridPage(makeUrl, uiPage, filterFn=()=>true){
  const pageSize=24, perApi=20;
  const pageNo=Math.max(1, Number(uiPage)||1);
  const start=(pageNo-1)*pageSize;
  let apiPage=Math.floor(start/perApi)+1;
  let skip=start%perApi;
  const collected=[]; let tmdbPages=1, totalResults=0;
  for(let tries=0; tries<6 && collected.length<pageSize; tries++){
    const d=await api(makeUrl(apiPage));
    tmdbPages=Number(d.total_pages)||1;
    totalResults=Math.max(totalResults, Number(d.total_results)||0);
    let items=Array.isArray(d.results)?d.results:[];
    if(skip>0){items=items.slice(skip);skip=0;}
    collected.push(...items.filter(filterFn));
    if(apiPage>=tmdbPages)break;
    apiPage++;
  }
  const pagesByResults=totalResults>0?Math.ceil(totalResults/pageSize):Math.ceil(tmdbPages*perApi/pageSize);
  return {results:collected.slice(0,pageSize),total_pages:Math.max(1,pagesByResults),total_results:totalResults};
}
function syncMediaControls(value){
  const topType=value==="movie"?"movie":value===""?"multi":"tv";
  SEEK_ROOT.querySelectorAll(".st").forEach(b=>b.classList.toggle("active",b.dataset.type===topType));
  const group=SEEK_ROOT.querySelector('.filter-options[data-filter="media_type"]');
  group?.querySelectorAll(".filter-option").forEach(b=>b.classList.toggle("active",b.dataset.value===value));
}
function genrePool(){const m=state.filters.media_type;if(m==="documentary")return [[99,"人文纪录"],[99,"历史纪录"],[99,"自然纪录"],[99,"动物纪录"],[99,"科技纪录"],[99,"美食纪录"],[99,"地理纪录"],[99,"人物纪实"]];if(m==="variety")return [[10764,"真人秀"],[10767,"访谈/脱口秀"],[10764,"晚会/选秀"],[10759,"户外竞技"]];if(m==="anime")return [[16,"热血动漫"],[16,"治愈动漫"],[16,"校园动漫"],[16,"奇幻动漫"],[16,"战斗动漫"],[16,"日常动漫"],[16,"悬疑动漫"],[16,"科幻动漫"],[16,"恋爱动漫"],[16,"古风动漫"],[16,"搞笑动漫"]];return m==="movie"?GENRES.movie:GENRES.tv;}
function renderGenreOptions(){const box=$("#genreOptions");if(!box)return;const selected=new Set(state.filters.genre);box.innerHTML='<button class="filter-option '+(!selected.size?'active':'')+'" data-value="">全部</button>'+genrePool().map(([id,name],i)=>{const value=String(id);return `<button class="filter-option ${selected.has(value)?"active":""}" data-value="${value}">${name}</button>`}).join("");}
function syncCategorySelection(cat){
  const map={"trending":{"type":""},"cn-movies":{"type":"movie","lang":"zh"},"western-movies":{"type":"movie","countries":"US|GB|CA|AU"},"cn-dramas":{"type":"tv","lang":"zh","countries":"CN|TW|HK"},"kr-dramas":{"type":"tv","lang":"ko","countries":"KR"},"jp-dramas":{"type":"tv","lang":"ja","countries":"JP"},"anime":{"type":"anime","genre":"16"},"documentaries":{"type":"documentary","genre":"99"},"variety":{"type":"variety","genre":"10764"}};
  state.category=cat||"trending";
  SEEK_ROOT.querySelectorAll(".category-tab").forEach(b=>b.classList.toggle("active",b.dataset.category===state.category));
  const x=map[state.category]||map.trending;
  state.filters.media_type=x.type;
  state.filters.genre=x.genre?[x.genre]:[];
  state.filters.anime_theme="";
  if(x?.lang)state.filters.language=x.lang;
  state.filters.country=x.countries||"";
  syncMediaControls(state.filters.media_type);
  renderGenreOptions();
  SEEK_ROOT.querySelectorAll('.filter-options[data-filter="language"] .filter-option').forEach(b=>b.classList.toggle("active",b.dataset.value===(state.filters.language||"")));
  updateFilterSummary();
}
async function loadCategory(category){
  renderGenreOptions();
  if(state.query)return;
  state.category=category||"trending";
  const source=state.filters.source;
  if(source==="douban"){setStatus($("#searchStatus"),"豆瓣榜单接口尚未配置，请先使用 TMDB 探索","info");return;}
  setStatus($("#searchStatus"),"正在加载分类海报…","loading");
  try{
    const f=state.filters;
    let d=await fetchGridPage(page=>{let p=new URLSearchParams({category:state.category,page});const m=f.media_type;if(m==="movie"||m==="tv")p.set("media_type",m);if(m==="anime")p.set("media_type","anime");if(m==="documentary")p.set("media_type","documentary");if(m==="variety")p.set("media_type","variety");if(f.genre.length&&m!=="anime")p.set("genre",f.genre.join(","));if(f.year)p.set("year",f.year);if(f.language)p.set("language",f.language);if(f.country)p.set("country",f.country);if(f.sort)p.set("sort",f.sort);return "/api/category?"+p.toString();}, state.page);
    if(f.media_type==="anime"&&f.genre.length){const term=ANIME_TERMS[f.anime_theme]||"动漫";try{const search=await fetchGridPage(page=>"/api/search?q="+encodeURIComponent(term)+"&type=tv&page="+page, state.page);d={...d,results:search.results,total_pages:search.total_pages};}catch(e){}}
    let list=(d.results||[]).slice(0,24);
    state.totalPages=d.total_pages||1;
    if(!list.length){setStatus($("#searchStatus"),"这个分类暂无海报","info");return;}
    $("#emptySearch").classList.add("hidden");
    if(f.library==="yes"||f.library==="no"){
      const embyMap=await markEmby(list);
      if(f.library==="yes")list=list.filter(it=>embyMap[((it.media_type==="movie"||it.release_date)?"movie":"tv")+":"+it.id]);
      else list=list.filter(it=>!embyMap[((it.media_type==="movie"||it.release_date)?"movie":"tv")+":"+it.id]);
      if(!list.length){$("#searchResults").innerHTML="";setStatus($("#searchStatus"),"当前筛选下没有匹配资源","info");return;}
      renderSearch(list,embyMap);
    }else{
      renderSearch(list,{});
      markEmby(list).then(matches=>updateEmbyBadges(list,matches)).catch(()=>{});
    }
    const label=SEEK_ROOT.querySelector(`.category-tab[data-category="${state.category}"]`)?.textContent||"分类推荐";
    setStatus($("#searchStatus"),"为你推荐 · "+label+" · TMDB","info");
    $("#searchPaging").style.display=state.totalPages>1?"flex":"none";
    if(state.totalPages>1){$("#pageInfo").textContent=state.page+" / "+state.totalPages;$("#prevPage").disabled=state.page<=1;$("#nextPage").disabled=state.page>=state.totalPages;}
  }catch(e){setStatus($("#searchStatus"),"分类加载失败："+e.message,"error");}
}
function updateFilterSummary(){let f=state.filters,parts=[];const m=SEEK_ROOT.querySelector(`.filter-option[data-filter="media_type"].active`);parts.push(m?.textContent.trim()||"全部");if(f.genre.length)parts.push(`题材 ${f.genre.length}项`);if(f.year)parts.push(f.year);if(f.library==="yes")parts.push("有资源");if(f.library==="no")parts.push("无资源");const fs=$("#filterSummary");if(fs)fs.textContent=parts.join(" · ")||"热门 · 全部";}
async function loadLatest(){return loadCategory("trending");}
async function markEmby(list){
  if(!list.length)return {};
  try{await embyStatusPromise;}catch(e){}
  if(!state.emby.enabled)return {};
  try{return (await api("/api/emby/match",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({items:list.map(it=>({id:it.id,type:(it.media_type==="movie"||it.release_date)?"movie":"tv"}))})})).items||{};}catch(e){return {};}
}
function tickClock(){const f=()=>{const d=new Date();const el=$("#footTime");if(el)el.textContent=d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0")+" "+String(d.getHours()).padStart(2,"0")+":"+String(d.getMinutes()).padStart(2,"0");};f();setInterval(f,30000);}
async function loadNotice(){try{const a=await api("/api/announcements");if(a&&a.length&&a[0].content)$("#noticeText").textContent=a[0].content;}catch(e){$("#noticeText").textContent="欢迎使用求片站，搜索后点击卡片即可求片。";}}

/* ---- 登录 ---- */
async function checkLogin(){
  try{const d=await api("/api/auth/me");if(d.authenticated){state.user=d.user;state.portalSso=!!d.sso;state.emby.userId=d.userId||d.user;localStorage.setItem("seek_user",state.user);const lm=$("#loginModal");if(lm)lm.classList.add("hidden");$("#userName").textContent=state.user;loadMine();return;}}catch(e){}
  state.user=localStorage.getItem("seek_user")||"访客";$("#userName").textContent=state.user;
}
function bindUI(){
  $("#themeToggle").onclick=()=>applyTheme(THEME_TARGET.dataset.theme==="dark"?"light":"dark");
  $("#userName").onclick=()=>{toast(state.portalSso?"当前使用主项目管理员登录":"当前身份："+state.user);};
  $$(".tab").forEach(t=>t.onclick=()=>{$$(".tab").forEach(x=>x.classList.remove("active"));t.classList.add("active");const v=t.dataset.view;$("#view-search").classList.toggle("hidden",v!=="search");$("#view-mine").classList.toggle("hidden",v!=="mine");if(v==="mine")loadMine();});
  $$(".st").forEach(b=>b.onclick=()=>{const type=b.dataset.type;state.stype=type;state.page=1;state.query="";$("#searchInput").value="";const cat=type==="movie"?"western-movies":type==="tv"?"cn-dramas":"trending";syncCategorySelection(cat);state.filters.media_type=type==="multi"?"":type;syncMediaControls(state.filters.media_type);loadCategory(cat);});
  $$(".category-tab").forEach(b=>b.onclick=()=>{state.page=1;state.query="";$("#searchInput").value="";syncCategorySelection(b.dataset.category);loadCategory(b.dataset.category);});
  const initialCat=state.category;syncCategorySelection(initialCat);
  const cr=$("#categoryReset");if(cr)cr.onclick=()=>{state.page=1;state.query="";$("#searchInput").value="";state.filters={media_type:"",source:"tmdb",sort:"",genre:[],anime_theme:"",year:"",language:"",country:"",library:""};syncCategorySelection("trending");renderGenreOptions();updateFilterSummary();loadCategory("trending");};
  $("#searchBtn").onclick=()=>{state.query=$("#searchInput").value.trim();state.page=1;doSearch();};
  $("#searchInput").addEventListener("keydown",e=>{if(e.key==="Enter"){state.query=e.target.value.trim();state.page=1;doSearch();}});
  $("#prevPage").onclick=()=>{if(state.page>1){state.page--;state.query?doSearch():loadCategory(state.category);}};
  $("#nextPage").onclick=()=>{if(state.page<state.totalPages){state.page++;state.query?doSearch():loadCategory(state.category);}};
  $("#noticeClose").onclick=()=>$("#noticeBar").style.display="none";
  $$(".chip").forEach(c=>c.onclick=()=>{$$(".chip").forEach(x=>x.classList.remove("active"));c.classList.add("active");state.mineStatus=c.dataset.status;loadMine();});
  $("#refreshMine").onclick=loadMine;
  SEEK_ROOT.addEventListener("click",e=>{if(e.target.closest("[data-close]"))$("#modal").classList.add("hidden");});
  SEEK_ROOT.addEventListener("error",e=>{const t=e.target;if(!t||t.tagName!=="IMG")return;if(t.closest(".detail-backdrop")){t.remove();return;}const p=t.parentNode;if(p&&p.classList&&p.classList.contains("card-poster"))p.innerHTML='<div class="card-poster-placeholder">🎬</div>';},true);
  document.addEventListener("keydown",e=>{if(e.key==="Escape")$("#modal").classList.add("hidden");});
}
/* ---- 搜索 ---- */
function setStatus(el,msg,cls){if(!msg){el.style.display="none";return;}el.style.display="flex";el.className="status "+(cls||"loading");el.textContent=msg;}
async function doSearch(){
  if(!state.query){toast("请输入关键词","error");return;}
  $("#emptySearch").classList.add("hidden");
  setStatus($("#searchStatus"),"搜索中…","loading");
  $("#searchResults").innerHTML="";$("#searchPaging").style.display="none";
  try{
    const d=await fetchGridPage(page=>"/api/search?q="+encodeURIComponent(state.query)+"&type="+state.stype+"&page="+page,x=>x.media_type!=="person", state.page);
    const list=(d.results||[]).filter(x=>x.media_type!=="person");
    state.totalPages=d.total_pages||1;
    if(!list.length){setStatus($("#searchStatus"),"没有找到相关结果，换个关键词试试","error");return;}
    setStatus($("#searchStatus"),"");
    renderSearch(list,{});
    markEmby(list).then(matches=>updateEmbyBadges(list,matches)).catch(()=>{});
    if(state.totalPages>1){$("#searchPaging").style.display="flex";$("#pageInfo").textContent=state.page+" / "+state.totalPages;$("#prevPage").disabled=state.page<=1;$("#nextPage").disabled=state.page>=state.totalPages;}
  }catch(e){setStatus($("#searchStatus"),"搜索失败："+e.message,"error");}
}
function renderSearch(list,matches={}){
  const g=$("#searchResults");
  g.innerHTML=list.map((it,i)=>{
    const t=esc(titleOf(it)),y=yearOf(it),k=kindLabel(it);
    const kind=(it.media_type==="movie"||it.release_date)?"movie":"tv";
    const info=matches[`${kind}:${it.id}`];
    const poster=it.poster_path?`<img loading="lazy" src="${imgUrl(it.poster_path,"w342")}" alt="${t}">`:`<div class="card-poster-placeholder">🎬</div>`;
    const flag=info?`<span class="emby-ribbon">✓ Emby 已有${kind==="tv"&&info.episodes?` · ${info.episodes}集`:""}</span>`:"";
    return `<div class="card ${info?"in-library":""}" data-idx="${i}"><div class="card-poster">${poster}${flag}</div><div class="card-info"><div class="card-title">${t}</div><div class="card-meta">${k}${y?" · "+y:""}</div><button class="card-btn ${info?"ghost":""}" data-req="${i}">${info?"查看 / 求缺集":"点播"}</button></div></div>`;
  }).join("");
  g._data=list;
  g.querySelectorAll(".card").forEach(c=>c.onclick=e=>{
    if(e.target.closest("[data-req]")){e.stopPropagation();openDetail(g._data[+c.dataset.idx]);return;}
    openDetail(g._data[+c.dataset.idx]);
  });
}
function updateEmbyBadges(list,matches){
  const g=$("#searchResults");if(!g||!g._data)return;
  list.forEach((it,i)=>{const kind=(it.media_type==="movie"||it.release_date)?"movie":"tv",info=matches[`${kind}:${it.id}`];if(!info)return;const card=g.querySelector(`.card[data-idx="${i}"]`);if(!card)return;card.classList.add("in-library");const poster=card.querySelector(".card-poster");if(poster&&!poster.querySelector(".emby-ribbon")){poster.insertAdjacentHTML("beforeend",`<span class="emby-ribbon">✓ Emby 已有${kind==="tv"&&info.episodes?` · ${info.episodes}集`:""}</span>`);}const button=card.querySelector("[data-req]");if(button){button.classList.add("ghost");button.textContent="查看 / 求缺集";}});
}

/* ---- 详情 + 求片 ---- */
async function openDetail(it){
  const kind=(it.media_type==="tv"||it.first_air_date||(!it.media_type&&state.stype==="tv"))?"tv":"movie";
  const id=it.id;
  $("#modalContent").innerHTML=`<div style="padding:40px;text-align:center">加载详情…</div>`;
  $("#modal").classList.remove("hidden");
  let d=it;
  try{d=await api(`/api/detail?type=${kind}&id=${id}`);}catch(e){/* 用搜索结果兜底 */}
  const t=esc(titleOf(d)),ov=esc(d.overview||"暂无简介"),y=(d.release_date||d.first_air_date||"").slice(0,4);
  const k=kind==="tv"?"剧集":"电影";
  const genres=((d.genres||[]).map(g=>g.name).join(" / "))||"";
  const score=d.vote_average?`⭐ ${Number(d.vote_average).toFixed(1)} (${d.vote_count||0}人)`:"暂无评分";
  const bd=d.backdrop_path?imgUrl(d.backdrop_path,"w780"):(d.poster_path?imgUrl(d.poster_path,"w780"):"");
  const poster=d.poster_path?imgUrl(d.poster_path,"w500"):"";
  const quals=(state.site.qualities||["1080p"]).map(q=>`<option>${esc(q)}</option>`).join("");
  $("#modalContent").innerHTML=`
    <div class="detail-backdrop">${bd?`<img src="${bd}">`:""}<div class="detail-mask"></div>
      <button class="detail-close" data-close>×</button>
      <div class="detail-title"><h2>${t}</h2><div class="meta">${k}${y?" · "+y:""} · ${score}</div></div>
    </div>
    <div class="detail-body">
      <div class="detail-meta-row"><span>🏷️ ${esc(genres||"未知类型")}</span><span>🆔 <a class="tmdb-link" href="https://www.themoviedb.org/${kind}/${d.id}" target="_blank" rel="noopener">TMDB ${d.id} ↗</a></span><span id="embyFlag">📦 Emby: 检查中…</span></div>
      <div class="detail-overview">${ov}</div>
      <div class="detail-actions">
        <select class="quality-select" id="qSel">${quals}</select>
        <button class="btn-primary" id="reqBtn">📥 提交求片</button>
      </div>
      <textarea class="note-input" id="noteInp" rows="2" placeholder="备注（可选，如指定季、集数）"></textarea>
      <div class="hint" style="margin-top:8px">求片人：${esc(state.user||"未登录")} · 提交后自动通知管理员</div>
    </div>`;
  // Emby 检查
  checkEmby(kind,d.id);
  $("#reqBtn").onclick=()=>submitReq(kind,d);
}
async function checkEmby(kind,id){
  const el=$("#embyFlag");if(!el)return;
  if(!state.emby.enabled){el.textContent="📦 Emby: 未配置";return;}
  try{
    const r=await api(`/api/emby/check?type=${kind}&id=${id}`);
    if(r.in_library){
      if(kind==="movie"){el.textContent="✅ Emby已入库";el.style.color="#080";}
      else{const seasons=r.detail||{};const rows=Object.entries(seasons).sort((a,b)=>Number(a[0])-Number(b[0]));el.textContent=rows.length?"✅ 已入库 · "+rows.map(([sn,v])=>`S${String(sn).padStart(2,"0")} ${v.episodes||0}集`).join(" / "):"✅ Emby已入库";el.style.color="#16845b";}
    }else{el.textContent="❌ Emby未入库，可求片";el.style.color="#c60";}
  }catch(e){el.textContent="📦 Emby: 检查失败";}
}
async function submitReq(kind,d){
  if(!state.user)state.user="访客";
  const btn=$("#reqBtn");btn.disabled=true;btn.textContent="提交中…";
  const body={tmdb_id:d.id,media_type:kind,title:titleOf(d),year:(d.release_date||d.first_air_date||"").slice(0,4),poster_path:d.poster_path||"",backdrop_path:d.backdrop_path||"",overview:(d.overview||"").slice(0,800),genres:d.genres||[],original_title:d.original_title||d.original_name||"",request_by:state.user,request_user_id:(state.emby&&state.emby.userId)||state.user,category:kind==="movie"?"电影":"剧集",quality:($("#qSel")||{}).value||"1080p",note:(($("#noteInp")||{}).value||"").slice(0,200)};
  try{
    const r=await api("/api/requests",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    toast("求片已提交 #"+r.id,"success");
    $("#modal").classList.add("hidden");loadMine();
  }catch(e){toast(e.message,"error");btn.disabled=false;btn.textContent="📥 提交求片";}
}

/* ---- 我的求片 ---- */
const STMAP={pending:["⏳ 待处理","#888"],requested:["📥 已下发","#06c"],done:["✅ 已入库","#080"],failed:["❌ 失败","#c33"],rejected:["🚫 已拒绝","#999"]};
async function loadMine(){
  if(!state.user)return;
  setStatus($("#mineStatus"),"加载中…","loading");$("#mineList").innerHTML="";
  try{
    const q="/api/requests?user="+encodeURIComponent(state.user)+(state.mineStatus?"&status="+state.mineStatus:"")+"&limit=200";
    const list=await api(q);
    const st=await api("/api/requests/stats").catch(()=>null);
    if(st)$("#mineStats").textContent=`共 ${st.total} 条`;
    if(!list.length){setStatus($("#mineStatus"),"暂无求片记录，去搜索提交第一条吧","info");return;}
    setStatus($("#mineStatus"),"");
    $("#mineList").innerHTML=list.map(r=>{
      const s=STMAP[r.status]||[r.status,"#666"];
      const poster=r.poster_path?`<img loading="lazy" src="${imgUrl(r.poster_path,"w342")}">`:`<div class="card-poster-placeholder">🎬</div>`;
      return `<div class="card"><div class="card-poster">${poster}<span class="card-status" style="background:${s[1]}">${s[0]}</span></div><div class="card-info"><div class="card-title">#${r.id} ${esc(r.title)}</div><div class="card-meta"><span>${r.media_type==="tv"?"剧集":"电影"}${r.year?" · "+esc(r.year):""}</span><span>${esc(r.quality||"")}</span></div></div></div>`;
    }).join("");
  }catch(e){setStatus($("#mineStatus"),"加载失败："+e.message,"error");}
}

if(SEEK_EMBED)init();else document.addEventListener("DOMContentLoaded",init);
})();

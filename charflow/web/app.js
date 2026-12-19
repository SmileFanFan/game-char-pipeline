"use strict";
const $ = s => document.querySelector(s);
const all = s => [...document.querySelectorAll(s)];
const view = $("#view"), modal = $("#modal");
const kinds = {real:"写实立绘", q:"Q版战斗立绘", head:"头像"};
const short = {real:"写实", q:"Q版", head:"头像"};
const keys = Object.keys(kinds);
const clone = x => JSON.parse(JSON.stringify(x));
const esc = s => String(s ?? "").replaceAll("&","&amp;").replaceAll("<","&lt;")
  .replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#39;");
const btn = (act,label,id="",cls="",attrs="") =>
  `<button type="button" data-act="${act}" data-id="${esc(id)}" class="${cls}" ${attrs}>${esc(label)}</button>`;
const options = (rows,val) => rows.map(r=>{
  const [k,v] = Array.isArray(r) ? r : [r,r];
  return `<option value="${esc(k)}" ${k===val?"selected":""}>${esc(v)}</option>`;
}).join("");
const file = (path,t="") => "/files/"+path.split("/").map(encodeURIComponent).join("/")+(t?"?v="+t:"");
const img = (v,cls="sample") => v ? `<img class="${cls}" alt="${esc(v.name)}" src="${file(v.thumb,v.mtime)}">` : "";
const tag = (s,cls="") => `<span class="tag ${cls}">${esc(s)}</span>`;
const row = body => `<div class="row wrap">${body}</div>`;
const seg = (act,values,current) => `<div class="segments">${Object.entries(values).map(
  ([k,v])=>btn(act,v,k,k===String(current)?"on":"")).join("")}</div>`;
let S, cid, page="chars", kind="real", filter="all", styleDraft, poseDraft, gallery, requestNo=0;
let pollTimer, previewTimer, toastTimer, refreshNo=0, busy=false, submitting=false;
const drafts=new Map(), panels=new Map(), folds=new Map(), touched=new Set(), fresh=new Set();
const person = (id=cid) => S.chars.find(c=>c.id===id);
const current = () => drafts.get(cid) || person();
const versions = () => person()?.versions || [];
const version = name => versions().find(v=>v.name===name);
const visible = () => versions().filter(v=>filter==="all"||filter===v.kind);
const active = j => ["queued","running"].includes(j.status);
const buttonState = ok => ok ? "" : "disabled";
function toast(s){
  const el=$("#toast");
  el.textContent=s; el.hidden=false; clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>el.hidden=true,3600);
}
async function api(route,body){
  let r;
  try {
    r=await fetch("/api/"+route,body===undefined?{}:{
      method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
  } catch {throw Error("连接失败，请检查本地服务是否仍在运行")}
  const data=await r.json();
  if(!r.ok)throw Error(data.error||"请求失败");
  return data;
}
function theme(dark){
  document.documentElement.classList.toggle("dark",dark);
  $("#theme").textContent=dark?"☀":"☾";
  localStorage.setItem("charflow.theme",dark?"dark":"light");
}
theme(localStorage.getItem("charflow.theme")==="dark");
function dirty(){
  all("nav button").forEach(b=>{
    b.classList.toggle("on",page===b.dataset.id);
    b.classList.toggle("dot",b.dataset.id==="chars"?!!drafts.size:touched.has(b.dataset.id));
  });
  for(const b of all('[data-act="savePage"],[data-act="discard"]')){
    b.disabled=!touched.has(page);
    b.classList.toggle("primary",!b.disabled&&b.dataset.act==="savePage");
  }
  if($("#saveChar")){
    $("#saveChar").className=drafts.has(cid)?"primary":"";
    $("#pending").hidden=!drafts.has(cid);
  }
}
function roster(){
  const query=$("#search").value.trim().toLowerCase();
  const list=S.chars.filter(c=>[c.name,c.id,c.origin].join(" ").toLowerCase().includes(query));
  $("#total").textContent=list.length+" 位";
  $("#roster").innerHTML=list.map(c=>{
    const picked=k=>c.versions.find(v=>v.name===c.picks[k]);
    const face=picked("head")||picked("q")||picked("real");
    const hue=[...(c.palette||c.name||c.id)].reduce((n,t)=>(n*31+t.charCodeAt(0))%360,0);
    const icon=img(face,"avatar")||`<span class="avatar" style="background:hsl(${hue} 35% 83%);color:#30281e">${esc((c.name||c.id)[0])}</span>`;
    return `<button data-act="char" data-id="${esc(c.id)}" class="person ${c.id===cid?"on":""}">
      ${icon}<span class="text"><b class="name">${esc(c.name||c.id)}</b>
      <small>${drafts.has(c.id)?'<em>未保存</em> ':''}${esc(c.origin||c.id)}</small></span>
      <span class="dots">${keys.map(k=>`<i class="${picked(k)?"done":""}" title="${kinds[k]}"></i>`).join("")}</span></button>`;
  }).join("")||'<small>暂无匹配角色</small>';
}
function progress(){
  const c=current(), picks=person().picks, checks=S.checks[cid]||[];
  const count=versions().filter(v=>v.kind==="real").length;
  const steps=[["角色设定",checks.length?checks.length+" 个问题":"检查通过",!checks.length,"settings"],
    ["写实立绘",count+" 个版本",count>0,"real"],
    ...keys.map((k,i)=>[["选定写实","Q 版定稿","头像定稿"][i],picks[k]||"待"+(i?"定稿":"选定"),!!picks[k],i?k:"versions",version(picks[k])])];
  const next=steps.findIndex(x=>!x[2]);
  return `<div class="between"><div class="row"><h2>${esc(c.name||cid)}</h2><span class="origin">${esc(c.origin)}</span>
    ${[c.faction,c.weapon_type,c.role].filter(Boolean).map(x=>tag(x)).join("")}</div>
    <div class="row"><small id="pending" class="red" hidden>● 未保存</small>${btn("saveChar","保存设定","","",'id="saveChar"')}</div></div>
    <div class="flow">${steps.map(([label,sub,done,to,v],i)=>`<button data-act="step" data-id="${to}"
    class="step ${done?"done":next===i?"next":""}">${img(v,"")||`<span class="circle">${done?"✓":i+1}</span>`}
    <span><strong>${label}</strong><small>${esc(sub)}</small></span></button>`).join("")}</div>`;
}
function control(value,attrs,type="input",opts=[],rows=2){
  if(type==="select")return `<select ${attrs}>${options(opts,value)}</select>`;
  if(type==="text")return `<textarea ${attrs} rows="${Number(rows)}">${esc(value)}</textarea>`;
  if(type==="check")return `<input type="checkbox" ${attrs} ${value?"checked":""}>`;
  return `<input ${attrs} value="${esc(value)}">`;
}
function label(title,html){return `<label><span>${title}</span>${html}</label>`}
function posesFor(k){
  return S.poses.filter(p=>p.kind===k&&(p.gender==="通用"||p.gender===current().gender));
}
function charFields(){
  const c=current();
  const fields=S.style.fields.map(f=>`<label style="grid-column:span ${Number(f.width)||1}">
    <span>${esc(f.label)}${f.required?'<em> *</em>':""}<small>${esc(f.hint)}</small></span>
    ${control(c[f.key],`data-char="${esc(f.key)}"`,f.type,["",...(f.options||[])],f.rows)}</label>`);
  for(const k of ["real","q"]){
    const key="pose_"+k+"_id";
    fields.push(`<label style="grid-column:span 2"><span>${short[k]}绑定动作</span>
      ${control(c[key],`data-char="${key}"`,"select",[["","使用专属动作"],...posesFor(k).map(p=>[p.id,p.name])])}</label>`);
  }
  return fields.join("");
}
function resize(el){el.style.height="auto";el.style.height=el.scrollHeight+3+"px"}
function defaultBase(k){
  const selected=person().picks[k];
  return version(selected)?.kind===k?selected:versions().find(v=>v.kind===k)?.name||"";
}
function panel(k=kind){
  const key=cid+"/"+k;
  if(!panels.has(key))panels.set(key,{mode:"new",model_id:S.style[k].default_model,pose_id:"",extra:"",edit:"",count:1});
  const p=panels.get(key);
  if(p.mode==="edit"&&version(p.base)?.kind!==k)p.base=defaultBase(k);
  if(!S.style.models.some(m=>m.id===p.model_id))p.model_id=S.style[k].default_model;
  return p;
}
function sourceFor(p){
  const picks=person().picks;
  if(p.mode==="edit")return p.base;
  return p.source||(kind==="head"&&picks.q)||picks.real||"";
}
function sourceBox(p){
  const edit=p.mode==="edit", source=sourceFor(p);
  if(!edit&&kind==="real")return "";
  const list=versions().filter(v=>edit?v.kind===kind:v.kind==="real"||(kind==="head"&&v.kind==="q"));
  const opts=list.map(v=>[v.name,short[v.kind]+" v"+v.n+(person().picks[v.kind]===v.name?" · "+(v.kind==="real"?"已选定":"定稿"):"")]);
  const key=edit?"base":"source";
  const jump=edit?btn("mode","先生成一版","new","link"):btn("step","去写实立绘","real","link");
  return `<div id="sourceBox"><div class="row">${img(version(source))}
    <div class="grow">${label(edit?"调整底图":"参考图",control(source,`data-gen="${key}"`,"select",
      edit&&opts.length?opts:[["",edit?"暂无可用底图":"请选择参考版本"],...opts]))}</div></div>
    ${version(source)?"":`<div class="hint">${edit?"请先选择同类型的底图":"请先选定写实立绘，或直接指定参考版本。"} ${jump}</div>`}</div>`;
}
function disabled(){
  const p=panel();
  return submitting || !p.model_id || (p.mode==="edit" ? !version(p.base)||!p.edit.trim() :
    kind!=="real"&&!version(sourceFor(p)));
}
function composer(){
  const p=panel(),edit=p.mode==="edit",picks=person().picks;
  const next=keys.find(k=>!picks[k]);
  const poses=posesFor(kind);
  const action=kind==="head"||edit?"":`<div><div class="between"><b>动作</b>${btn("poseJump","在动作库编辑 ↗","","link")}</div>
    ${control(p.pose_id,'data-gen="pose_id"',"select",[["","沿用角色设定"],...poses.map(o=>[o.id,o.name])])}
    <div class="desc" id="poseText"></div></div>`;
  return `<div class="tabs">${keys.map(k=>btn("kind",kinds[k],k,(kind===k?"on ":"")+(next===k?"dot":""))).join("")}</div>
    <div class="compose"><div class="controls">
    ${seg("mode",{new:"重新生成",edit:"基于已有图调整"},p.mode)}
    ${sourceBox(p)}${action}
    <div class="models">${S.style.models.map(m=>`<button data-act="model" data-id="${esc(m.id)}" class="model ${m.id===p.model_id?"on":""}">
      ${tag(m.provider==="mock"?"演示":"接口",m.provider==="mock"?"amber":"")} ${esc(m.label||m.id)}<small>${esc(m.note)}</small></button>`).join("")}</div>
    ${edit?label("修改说明",control(p.edit,'data-gen="edit" placeholder="只写要改的地方，其余沿用原图"',"text")):
      label("补充要求",control(p.extra,'data-gen="extra" placeholder="可选，仅用于这次生成"',"text"))}
    <div class="row">${edit?"":seg("count",{1:1,2:2,3:3,4:4},p.count)}
    ${btn("generate",edit?"生成调整版":"生成"+kinds[kind]+" ×"+p.count,"","grow submit primary",'id="submit" '+buttonState(!disabled()))}</div>
    </div><div class="prompt"><div class="between"><div class="row"><h3>最终提示词</h3><span id="manual"></span></div>
    <div class="row">${btn("auto","恢复自动拼接","","link")}${btn("copy","复制")}</div></div>
    <textarea id="prompt" aria-label="最终提示词" spellcheck="false">${esc(p.override??p.auto)}</textarea>
    <small id="promptNote">${esc(S.style[kind].ratio)} · ${edit?"仅发送底图和修改要求":"可直接修改提示词，本次生成生效"}</small>
    </div></div>`;
}
function markPrompt(){
  $("#manual").innerHTML=panel().override!=null?tag("手改","amber"):tag("自动拼接","green");
}
function preview(){
  clearTimeout(previewTimer);
  const serial=++requestNo;
  if(!$("#prompt"))return;
  markPrompt();
  const p=panel();
  previewTimer=setTimeout(async()=>{
    try{
      const data=await api("prompt",{cid,char:clean(),kind,mode:p.mode,base:p.base,edit:p.edit,pose_id:p.pose_id,extra:p.extra});
      if(serial!==requestNo||!$("#prompt"))return;
      p.auto=data.prompt;
      if(p.override==null)$("#prompt").value=data.prompt;
      if($("#poseText"))$("#poseText").textContent=data.pose?.text||"未选择动作";
      if(p.mode==="new") {
        S.checks[cid]=data.checks;
        $("#issues").textContent=data.checks.join(" · ");
        $("#issues").hidden=!data.checks.length;
        $("#hero").innerHTML=progress();
        dirty();
      }
    }catch(e){if(serial===requestNo&&$("#promptNote"))$("#promptNote").textContent=e.message}
  },210);
}
function clean(){
  const {versions,picks,...c}=current();
  return c;
}
function jobHtml(j,compact=false){
  const status={queued:"排队中",running:"生成中",ok:"已完成",fail:"失败",cancelled:"已取消"};
  return `<div class="job"><div class="row">${active(j)?'<i class="spinner"></i>':""}<b>${esc(person(j.cid)?.name||j.cid)} · ${esc(j.version)}</b>${status[j.status]}</div>
    <small>第 ${j.attempt} / ${j.max_attempts} 次尝试 · <span data-start="${j.started||j.created}" data-end="${j.ended||""}"></span> 秒</small>
    ${j.error?`<em>${esc(j.error)}</em>`:""}
    ${row((j.status==="queued"?btn("cancel","取消排队",j.id):"")+(j.status==="fail"?btn("retry","重试",j.id,"primary"):"")+
      (!active(j)?btn("clear","关闭",j.id):"")+(compact?btn("char","查看角色",j.cid,"link"):""))}</div>`;
}
function tick(){
  all("[data-start]").forEach(el=>el.textContent=Math.max(0,Math.floor((+el.dataset.end||Date.now()/1000)-el.dataset.start)));
}
function queue(){
  $("#count").textContent=S.jobs.filter(active).length;
  $("#queue").innerHTML=`<div class="between"><h3>生成队列</h3>${btn("clear","清除已结束","","link")}</div>`+
    (S.jobs.map(j=>jobHtml(j,true)).join("")||'<div class="empty">暂无任务</div>');
  tick();
}
function versionHtml(v){
  const k=v.kind, name=v.name, chosen=person().picks[k]===name, real=k==="real", edit=v.mode==="edit";
  const title=real?"选定":k==="head"?"设为头像定稿":"设为定稿";
  const badges=[v.mock&&"MOCK",v.alpha&&"透明底",v.prompt_edited&&"手改",edit&&"调整版"].filter(Boolean);
  const actions=btn("pick",chosen?(real?"取消选定":"取消定稿"):title,name,chosen?"":real?"primary":"jade")+
    btn("edit","调整",name)+(k==="head"?"":btn("derive",real?"生成Q版 →":"做头像 →",name,"link"));
  return `<div class="version ${fresh.delete(cid+"/"+name)?"fresh":""}">
    <button data-act="show" data-id="${name}" class="pic checker"><img loading="lazy" src="${file(v.thumb,v.mtime)}" alt="${name}">
    ${chosen?`<span class="ribbon ${k}">${real?"已选定":"定稿"}</span>`:""}
    <span class="badges">${badges.map(x=>`<span class="badge">${x}</span>`).join("")}</span></button>
    <div class="vbody"><div class="between vt"><strong>${short[k]} v${v.n}</strong>${tag(S.style.models.find(m=>m.id===v.model_id)?.label||v.model||"未记录")}</div>
    <small>${esc(v.created)} · ${esc(v.seconds??"—")} 秒 · ${esc(v.size||[v.width,v.height].join("×"))}</small>
    ${[v.pose_name&&"动作 · "+v.pose_name,v.source&&"参考 · "+v.source,v.extra&&"补充 · "+v.extra,
      edit&&"基于 "+v.base+" 调整："+v.edit].filter(Boolean).map(x=>`<span class="vnote" title="${esc(x)}">${esc(x)}</span>`).join("")}
    <div class="actions">${actions}</div><div class="actions">
    ${btn("expand","提示词",name)}${btn("restore","载入此版设定",name,"",buttonState(v.char_snapshot))}
    ${btn("matte","抠图",name)}<a class="btn" download href="${file(v.file)}">下载</a>${btn("trash","删除",name,"link")}</div>
    <pre hidden>${esc(v.prompt_sent||v.prompt)}</pre></div></div>`;
}
function renderVersions(){
  if(!$("#versions"))return;
  const filters={all:"全部"};
  for(const k of keys)filters[k]=short[k]+" "+versions().filter(v=>v.kind===k).length;
  $("#versions").innerHTML=`<div class="between"><h3>版本</h3>${seg("filter",filters,filter)}</div>
    <div class="grid" id="cards">${visible().map(versionHtml).join("")}</div>`;
  taskCards();
}
function taskCards(){
  if(!$("#cards"))return;
  all("#cards .job,#cards .empty").forEach(el=>el.remove());
  const jobs=S.jobs.filter(j=>j.cid===cid&&(active(j)||j.status==="fail")&&(filter==="all"||j.kind===filter));
  $("#cards").insertAdjacentHTML("afterbegin",jobs.map(j=>jobHtml(j)).join("")||(!visible().length?'<div class="empty">生成后，版本将显示在这里</div>':""));
  tick();
}
function renderChar(){
  roster();
  if(!person()){
    view.innerHTML=`<section class="empty"><h2>从第一张角色卡开始</h2>${btn("new","＋ 新建角色","","primary")}</section>`;
    return;
  }
  const checks=S.checks[cid];
  view.innerHTML=`<section class="hero" id="hero">${progress()}</section>
    <section class="settings"><details id="settings" ${(folds.get(cid)??!!checks.length)?"open":""}>
    <summary><h3>角色设定</h3>展开或收起 · ${S.style.fields.length} 个字段</summary>
    <div class="form"><div id="issues" class="hint" ${checks.length?"":"hidden"}>${esc(checks.join(" · "))}</div>
    <div class="fields">${charFields()}</div></div></details></section>
    <section class="generate" id="gen">${composer()}</section>
    <div class="stack" id="versions"></div>`;
  $("#settings").ontoggle=e=>{
    folds.set(cid,e.target.open);
    if(e.target.open)all(".fields textarea").forEach(resize);
  };
  renderVersions(); preview();
}
function render(){
  ++requestNo;
  $("aside").hidden=page!=="chars";
  if(page==="chars")renderChar();
  if(page==="poses")renderPoses();
  if(page==="style")renderStyle();
  dirty();
}
function updateGen(){
  $("#gen").innerHTML=composer();
  preview();
}
function scrollToPanel(selector){
  $(selector).scrollIntoView({behavior:matchMedia("(prefers-reduced-motion: reduce)").matches?"instant":"smooth",block:"start"});
}
function go(k,scroll=true){
  kind=k;
  updateGen();
  if(scroll)scrollToPanel("#gen");
}
async function refresh(full=true){
  const seq=++refreshNo;
  const data=await api("state");
  if(seq!==refreshNo)return;
  if(S)for(const c of data.chars){
    const old=person(c.id)?.versions||[];
    for(const v of c.versions)if(!old.some(x=>x.name===v.name))fresh.add(c.id+"/"+v.name);
  }
  S=data;
  if(S.jobs.some(active))schedulePoll();
  if(page!=="poses"&&!touched.has("poses"))poseDraft=null;
  if(page!=="style"&&!touched.has("style"))styleDraft=null;
  if(!person()){cid=S.chars[0]?.id;full=true}
  $("#project").textContent=S.project.name||"未命名项目";
  $("#mock").hidden=!S.mock;
  $("#mock").title=S.mock_reason;
  queue();
  if(full)render();
  else if(page==="chars"&&person()){
    roster(); $("#hero").innerHTML=progress(); dirty();renderVersions();
    if(!$("#gen").contains(document.activeElement))updateGen();
    else $("#submit").disabled=disabled();
  }
}
function schedulePoll(){
  clearTimeout(pollTimer);
  pollTimer=setTimeout(poll,S?.jobs.some(active)?1500:5000);
}
async function poll(){
  try{
    if(!busy&&S){
      const data=await api("jobs");
      if(!busy&&data.sig!==S.sig)await refresh(false);
      else if(!busy){S.jobs=data.jobs;queue();taskCards()}
    }
  } catch(e){toast(e.message)}
  schedulePoll();
}

const pf={kind:"",gender:"",weapon:"",query:""};
const users=p=>S.chars.filter(c=>c["pose_"+p.kind+"_id"]===p.id);
function upload(id,src){
  return `<label class="upload">${src?`<img src="${esc(src)}" alt="点击更换参考图">`:"上传参考图"}
    <input type="file" accept="image/png,image/jpeg,image/webp" data-upload="${id}"></label>`;
}
function markEditor(){
  const posesChanged=page==="poses"&&JSON.stringify(poseDraft)!==JSON.stringify(S.poses);
  const styleChanged=page==="style"&&(
    JSON.stringify(weapons)!==JSON.stringify(Object.entries(S.style.weapon_types||{}))||
    JSON.stringify(styleDraft)!==JSON.stringify({...S.style,project:S.style.project||{}}));
  if(posesChanged||styleChanged)touched.add(page);
  else touched.delete(page);
  dirty();
}
function editorHead(title,add=""){
  return `<div class="between"><h2>${title}</h2>${row(add+btn("discard","放弃修改")+btn("savePage","保存"+title))}</div>`;
}
function renderPoses(){
  poseDraft??=clone(S.poses);
  const weapons=[...new Set(poseDraft.map(p=>p.weapon).filter(Boolean))];
  view.innerHTML=editorHead("动作库",btn("addPose","＋ 新增动作"))+
    `<section class="row filter">${["kind","gender","weapon"].map((k,i)=>control(pf[k],`data-filter="${k}"`,"select",
      [[ "",["全部类型","全部性别","全部武器"][i]],...[[["real","写实"],["q","Q版"]],["女","男","通用"],weapons][i]])).join("")}
    ${control(pf.query,'data-filter="query" placeholder="搜索动作名、文字或标识"')}<b id="poseCount"></b></section>
    <div class="poses"></div>`;
  poseCards();
}
function poseCards(){
  let n=0;
  $(".poses").innerHTML=poseDraft.map((p,i)=>{
    if(["kind","gender","weapon"].some(k=>pf[k]&&pf[k]!==p[k])||
      ![p.name,p.id,p.text].join(" ").toLowerCase().includes(pf.query.toLowerCase()))return "";
    n++;
    const used=users(p);
    const input=(key,type,opts,attr="")=>control(p[key],`data-pose="${i}" data-key="${key}" ${attr}`,type,opts,5);
    return `<section class="pose" id="pose-${i}">
      ${upload(i,p.upload?.data||(p.reference?file(p.reference):""))}
      <div class="stack">${row(input("name","input",[],'placeholder="动作名"')+input("id","input",[],used.length?"readonly":'placeholder="动作标识"'))}
      <div class="row">${input("kind","select",[["real","写实"],["q","Q版"]])}${input("gender","select",["女","男","通用"])}
      ${input("weapon","input",[],'placeholder="武器"')}</div>${input("text","text",[],'placeholder="动作文字"')}</div>
      <div class="wide between"><div class="actions">${used.map(c=>btn("char","使用中："+(c.name||c.id),c.id,"jade")).join("")||"<small>尚未绑定</small>"}</div>
      <div class="actions">${btn("delPose","删除",i,"",used.length?'disabled title="请先解除角色绑定"':"")}
      ${btn("regenerate","用新动作重新生成",i,"",buttonState(used.length))}</div></div></section>`;
  }).join("");
  $("#poseCount").textContent=n+" / "+poseDraft.length+" 个动作";
}
let weapons;
function styleValue(path){
  const [group,index,key]=path.split(".");
  return key?styleDraft[group][index][key]:styleDraft[group]?.[index];
}
function editStyle(path,type="input",opts=[],rows=3){
  let value=styleValue(path);
  if(path.endsWith(".options"))value=(value||[]).join("、");
  if(/\.(sizes|extra)$/.test(path)&&typeof value!=="string")value=JSON.stringify(value||{});
  return control(value,`data-style="${path}"`,type,opts,rows);
}
function modelCard(m,i){
  const f=(key,title,type,opts)=>label(title,editStyle("models."+i+"."+key,type,opts));
  return `<section class="stack"><div class="between"><h3>模型 ${i+1}</h3>${btn("delModel","删除",i,"link")}</div>
    <div class="config">${f("id","模型标识")}${f("label","显示名称")}${f("provider","服务类型","select",["mock","openai"])}
    ${f("model","接口模型名")}${f("quality","画质")}${f("note","说明")}</div>
    <details><summary>接口与尺寸参数</summary><div class="config">
    ${f("base_url_env","地址环境变量名")}${f("api_key_env","密钥环境变量名")}${f("transparent_param","支持透明参数","check")}
    ${f("sizes","画幅尺寸映射（JSON）","text")}${f("extra","额外参数（JSON）","text")}</div></details></section>`;
}
function styleCard(k){
  const sec=styleDraft[k],keys=["id",...styleDraft.fields.map(f=>f.key),"style","rules","pose","attack","weapon_name","head_hint","edit"];
  const f=(key,title,type,opts,rows)=>label(title,editStyle(k+"."+key,type,opts,rows));
  const images=[...new Set([...S.style_files,sec.style_ref].filter(Boolean))];
  return `<section class="stack"><h3>${kinds[k]}</h3><div class="config">
    ${f("ratio","画幅")}${f("default_model","默认模型","select",styleDraft.models.map(m=>[m.id,m.label||m.id]))}${f("transparent","透明底","check")}</div>
    <div class="style-sample">
      ${sec.style_ref?`<button class="sample-frame checker" data-act="sample" data-id="${k}" title="查看大图">
        <img src="${file(sec.style_ref)}" alt="${kinds[k]}画风样张"></button>`:'<div class="sample-frame vacant">未使用样张</div>'}
      <div class="stack">${f("style_ref","画风样张","select",[["","不用样张"],...images])}
        <div class="row">${upload(k)}<small>${sec.style_ref?"点击左侧样张查看大图":"仅使用文字描述画风"}</small></div></div>
    </div>
    <div class="config">${f("style","画风","text",[],5)}${f("rules","通用规则","text",[],5)}${f("ref_instruction","样张说明","text",[],5)}
    ${f("template","模板","text",[],8)}${f("template_with_style_ref","有样张时的模板","text",[],8)}${f("edit_template","调整模板","text",[],8)}</div>
    <small>可用占位符 · 点击复制</small><div class="actions">${[...new Set(keys)].map(x=>btn("token","{"+x+"}","{"+x+"}")).join("")}</div>
    ${btn("preview","用当前角色预览",k,"",buttonState(cid))}<pre hidden id="preview-${k}"></pre></section>`;
}
function renderStyle(){
  if(!styleDraft){
    styleDraft=clone(S.style);
    styleDraft.project??={};
    weapons=Object.entries(styleDraft.weapon_types||{});
  }
  view.innerHTML=editorHead("全局风格")+`<p>所有角色的提示词 = 这里的模板 + 角色设定 + 动作库；保存后下一次生成生效</p>
    ${keys.map(styleCard).join("")}
    ${label("项目名称",editStyle("project.name"))}
    <div class="between"><h3>模型列表</h3>${btn("addModel","＋ 新增模型")}</div>${styleDraft.models.map(modelCard).join("")}
    <section class="stack"><div class="between"><h3>武器类型与攻击方式</h3>${btn("addWeapon","＋ 新增武器")}</div>
    ${weapons.map(([key,val],i)=>`<div class="row"><div>${control(key,`data-weapon="${i}" data-key="0" placeholder="类型"`)}</div>
      ${control(val,`data-weapon="${i}" data-key="1" placeholder="攻击方式"`)}${btn("delWeapon","删除",i)}</div>`).join("")}</section>
    <section class="stack"><div class="between"><h3>角色设定字段</h3>${btn("addField","＋ 新增字段")}</div>
    <div class="table"><table><thead><tr>${["字段键","名称","类型","选项（顿号分隔）","提示","跨列","必填","顺序"].map(x=>"<th>"+x+"</th>").join("")}</tr></thead>
    <tbody>${styleDraft.fields.map((f,i)=>`<tr>${["key","label","type","options","hint","width","required"].map((key,j)=>
      `<td>${editStyle("fields."+i+"."+key,j===2||j===5?"select":j===6?"check":"input",j===2?[["input","单行"],["text","多行"],["select","下拉"]]:[1,2,3,4])}</td>`).join("")}
      <td><div class="row">${btn("up","↑",i,"",buttonState(i))}${btn("down","↓",i,"",buttonState(i<styleDraft.fields.length-1))}${btn("delField","删除",i,"link")}</div></td></tr>`).join("")}</tbody></table></div></section>
    ${editorHead("全局风格")}`;
}
function preparedStyle(){
  const st=clone(styleDraft);
  st.weapon_types=Object.fromEntries(weapons);
  if(Object.keys(st.weapon_types).length!==weapons.length||weapons.some(([k])=>!k.trim()))throw Error("请检查武器名称是否为空或重复");
  for(const m of st.models)for(const k of ["sizes","extra"])if(typeof m[k]==="string"){
    try{m[k]=JSON.parse(m[k]||"{}")}catch{throw Error("请检查尺寸映射和额外参数的 JSON 格式")}
  }
  return st;
}
function changeList(act,i){
  const st=styleDraft, fields=st?.fields;
  switch(act){
    case "addPose":
      Object.keys(pf).forEach(k=>pf[k]="");
      poseDraft.unshift({id:"pose_"+Date.now(),kind:"real",name:"",gender:"通用",text:""}); break;
    case "delPose":poseDraft.splice(i,1);break;
    case "addField":fields.push({key:"",label:"",type:"input",width:1});break;
    case "delField":fields.splice(i,1);break;
    case "up":fields.splice(i-1,0,fields.splice(i,1)[0]);break;
    case "down":fields.splice(i+1,0,fields.splice(i,1)[0]);break;
    case "addModel":st.models.push({id:"",provider:"mock",label:""});break;
    case "delModel":st.models.splice(i,1);break;
    case "addWeapon":weapons.push(["",""]);break;
    case "delWeapon":weapons.splice(i,1);break;
    default:return;
  }
  markEditor();render();
}
function showDialog(body,cls=""){
  modal.className=cls;modal.innerHTML=body;
  if(!modal.open)modal.showModal();
}
function showImage(v){
  gallery=v;
  showDialog(`<div>${btn("close","×","","close")}${btn("prev","‹")}
    <img class="checker" src="${file(v.file,v.mtime)}" alt="${v.name}">${btn("next","›")}</div>
    <p>${esc(current().name||cid)} · ${kinds[v.kind]} · ${v.name}　${esc(v.pose_name)}</p>`,"lightbox");
}
function moveImage(step){
  const list=visible();
  if(list.length)showImage(list[(list.findIndex(x=>x.name===gallery.name)+step+list.length)%list.length]);
}
function openNew(){
  showDialog(`<form class="stack" id="newChar"><h3>新建角色</h3>
    ${label("角色标识（字母、数字、短横线或下划线）",'<input name="id" maxlength="64" required autofocus>')}
    ${label("角色名",'<input name="name" required>')}${label("原型",'<input name="origin">')}
    ${cid?'<label><input type="checkbox" name="copy"> 以当前角色为模板复制</label>':""}
    <div class="between">${btn("close","取消")}<button class="primary">创建角色</button></div></form>`);
}
async function savePage(){
  if(page==="poses")await api("poses/save",{poses:poseDraft});
  else await api("style/save",{style:preparedStyle()});
  resetEditor();
  await refresh();toast("已保存");
}
function resetEditor(){
  if(page==="poses")poseDraft=null;
  else styleDraft=null;
  touched.delete(page);
}
async function regenerate(i){
  const p=poseDraft[i],used=users(p),k=p.kind;
  if(k==="q"&&used.some(c=>!c.picks.real))throw Error("请先为所有使用中的角色选定写实立绘");
  if(!confirm("保存动作库，并为 "+used.length+" 位角色各生成一版？"+(S.mock?"":"可能产生接口费用。")))return;
  await savePage();
  for(const c of used)await api("generate",{cid:c.id,kind:k,pose_id:p.id,count:1});
  await refresh();toast("动作任务已提交");
}
async function generate(){
  if(disabled())return;
  const p=panel(),copy=clean();
  submitting=true;$("#submit").disabled=true;
  try{
    const data=await api("generate",{cid,kind,char:copy,mode:p.mode,model_id:p.model_id,
      count:p.mode==="edit"?1:p.count,pose_id:p.pose_id,source:p.source,edit:p.edit,base:p.base,extra:p.extra,prompt:p.override});
    S.jobs=data.jobs;
    if(JSON.stringify(copy)===JSON.stringify(clean()))drafts.delete(cid);
    filter="all";
    submitting=false;
    await refresh();toast("已保存设定并提交生成");
    $("#versions").scrollIntoView({behavior:"smooth"});
  }finally{submitting=false;if($("#submit"))$("#submit").disabled=disabled()}
}
function selectChar(id){
  page="chars";cid=id;kind="real";filter="all";
  $("#queue").hidden=true;render();window.scrollTo(0,0);
}
function restore(v){
  if(!confirm("将此版快照载入草稿，替换当前草稿？检查后再保存。"))return;
  drafts.set(cid,{...v.char_snapshot,id:cid});
  kind=v.kind;
  Object.assign(panel(),{mode:v.mode||"new",pose_id:v.pose_id||"",extra:v.extra||"",base:v.base,edit:v.edit||"",
    model_id:v.model_id,source:v.source,override:v.prompt_edited?v.prompt:null});
  folds.set(cid,true);render();$("#settings").scrollIntoView();toast("已载入此版设定，请检查后保存");
}
async function copyText(text){
  try{await navigator.clipboard.writeText(text);toast("已复制")}
  catch{throw Error("无法访问剪贴板，请手动复制")}
}
async function act(a,id,b){
  const v=version(id);
  switch(a){
    case "page":page=id;render();window.scrollTo(0,0);break;
    case "theme":theme(!document.documentElement.classList.contains("dark"));break;
    case "queue":$("#queue").hidden=!$("#queue").hidden;break;
    case "char":selectChar(id);break;
    case "new":openNew();break;
    case "close":modal.close();break;
    case "saveChar":{
      b.textContent="正在保存…"; b.disabled=true;
      $("#submit").disabled=true;
      const copy=clean();
      try{
        await api("char/save",{char:copy});
        if(JSON.stringify(copy)===JSON.stringify(clean()))drafts.delete(cid);
        await refresh();toast("角色设定已保存");
      }finally{b.disabled=false;b.textContent="保存设定";$("#submit").disabled=disabled()}
      break;
    }
    case "step":
      if(id==="settings"){$("#settings").open=true;scrollToPanel("#settings")}
      else if(id==="versions"){filter="real";renderVersions();scrollToPanel("#versions")}
      else go(id);
      break;
    case "kind":go(id,false);break;
    case "filter":filter=id;renderVersions();break;
    case "mode":
      if(panel().mode!==id){
        const p=panel();
        if(id==="edit")p.base=defaultBase(kind);
        Object.assign(p,{mode:id,override:null,auto:""});
      }
      updateGen();break;
    case "model":panel().model_id=id;updateGen();break;
    case "count":panel().count=+id;updateGen();break;
    case "auto":panel().override=null;updateGen();break;
    case "copy":await copyText($("#prompt").value);break;
    case "token":await copyText(id);break;
    case "generate":await generate();break;
    case "sample":
      showDialog(`<div>${btn("close","×","","close")}<img class="checker" src="${file(styleDraft[id].style_ref)}" alt="画风样张"></div>
        <p>${kinds[id]} · 画风样张</p>`,"lightbox sample-view");
      break;
    case "show":showImage(v);break;
    case "prev":moveImage(-1);break;
    case "next":moveImage(1);break;
    case "pick":
      await api("pick",{cid,kind:v.kind,name:person().picks[v.kind]===id?"":id});await refresh();toast("定稿状态已更新");break;
    case "edit":
      Object.assign(panel(v.kind),{mode:"edit",base:id,edit:"",override:null,auto:""});
      go(v.kind);
      $('[data-gen="edit"]').focus({preventScroll:true});
      break;
    case "derive":{
      if(v.kind==="real"&&person().picks.real!==id){
        await api("pick",{cid,kind:"real",name:id});
        await refresh(false);
      }
      const target=v.kind==="real"?"q":"head";
      Object.assign(panel(target),{mode:"new",source:id,override:null});go(target);break;
    }
    case "expand":{
      const pre=b.closest(".vbody").querySelector("pre");pre.hidden=!pre.hidden;break;
    }
    case "trash":
      if(confirm("将 "+id+" 移入回收站？该版的选定或定稿也会取消。")){
        await api("trash",{cid,name:id});
        panels.forEach((p,key)=>{if(key.startsWith(cid+"/")){if(p.source===id)p.source=null;if(p.base===id)p.base=null}});
        await refresh();toast("已移入回收站");
      }break;
    case "restore":restore(v);break;
    case "matte":{
      toast("正在抠图…");
      const result=await api("matte",{cid,name:id}),url=file(result.file);
      showDialog(`<div class="stack"><div class="between"><h3>抠图预览 · ${id}</h3>${btn("close","关闭")}</div>
        <div class="config">${["","#1b1e24","#f4f1ea"].map(color=>`<img class="${color?"":"checker"}" style="background-color:${color}" src="${url}" alt="抠图预览">`).join("")}</div>
        <a class="btn primary" download href="${url}">下载透明图</a></div>`,"matte");$("#toast").hidden=true;break;
    }
    case "cancel":case "retry":case "clear":
      S.jobs=(await api("jobs/"+a,{id})).jobs;queue();taskCards();schedulePoll();break;
    case "poseJump":{
      const pid=panel().pose_id||current()["pose_"+kind+"_id"];
      Object.assign(pf,{kind,gender:"",weapon:"",query:pid||""});
      page="poses";render();window.scrollTo(0,0);break;
    }
    case "regenerate":await regenerate(+id);break;
    case "discard":resetEditor();render();toast("已放弃修改");break;
    case "savePage":await savePage();break;
    case "preview":{
      const data=await api("prompt",{char:clean(),style:preparedStyle(),kind:id});
      const el=$("#preview-"+id);el.hidden=false;el.textContent=data.prompt;break;
    }
    default:changeList(a,+id);
  }
}
function input(el){
  const d=el.dataset,value=el.type==="checkbox"?el.checked:el.value;
  if(el.id==="search"){roster();return}
  if(el.id==="prompt"){panel().override=value;markPrompt();return}
  if(d.char){
    const c=clean();c[d.char]=value;drafts.set(cid,c);
    if(el.tagName==="TEXTAREA")resize(el);
    if(d.char==="gender"){
      for(const k of ["real","q"]){
        const key="pose_"+k+"_id",list=posesFor(k);
        if(!list.some(p=>p.id===c[key]))c[key]="";
        if(!list.some(p=>p.id===panel(k).pose_id))panel(k).pose_id="";
        const box=$(`[data-char="${key}"]`);
        box.innerHTML=options([["","使用专属动作"],...list.map(p=>[p.id,p.name])],c[key]);
      }
      updateGen();
    }
    roster();dirty();preview();return;
  }
  if(d.gen){
    panel()[d.gen]=value;
    if(["source","base"].includes(d.gen))updateGen();
    else{$("#submit").disabled=disabled();preview()}
    return;
  }
  if(d.filter){pf[d.filter]=value;poseCards();return}
  if(d.pose!=null)poseDraft[d.pose][d.key]=value;
  else if(d.weapon!=null)weapons[d.weapon][d.key]=value;
  else if(d.style){
    const [group,index,key]=d.style.split(".");
    if(key)styleDraft[group][index][key]=key==="width"?Number(value):key==="options"?value.split(/[、,，]/).map(x=>x.trim()).filter(Boolean):value;
    else styleDraft[group][index]=value;
    if(index==="style_ref")renderStyle();
  }else return;
  markEditor();
}
async function uploadFile(el){
  const f=el.files[0],index=el.dataset.upload;
  if(!f)return;
  if(f.size>8*1024*1024)throw Error("每张图片不能超过 8 MB");
  const data=await new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onload=()=>resolve(reader.result);reader.onerror=()=>reject(Error("图片读取失败"));reader.readAsDataURL(f);
  });
  if(page==="poses")poseDraft[index].upload={name:f.name,data};
  else{
    const result=await api("style/upload",{name:f.name,data});
    styleDraft[index].style_ref=result.file;S.style_files.push(result.file);
  }
  markEditor();render();toast("图片已载入，保存后生效");
}
async function handle(fn){
  if(busy){toast('上一步正在处理，请稍候');return}
  busy=true;
  try{await fn()}catch(e){
    if(modal.open&&$("#newChar")){
      let hint=$("#newChar em");
      if(!hint){hint=document.createElement("em");$("#newChar").append(hint)}
      hint.textContent=e.message;
    }else toast(e.message);
  }finally{busy=false}
}
document.addEventListener("click",e=>{
  const b=e.target.closest("[data-act]");
  if(!e.target.closest(".tools"))$("#queue").hidden=true;
  if(b)handle(()=>act(b.dataset.act,b.dataset.id||"",b));
});
document.addEventListener("input",e=>input(e.target));
document.addEventListener("change",e=>{
  if(e.target.dataset.upload!=null)handle(()=>uploadFile(e.target));
  if(/^models\.\d+\.(id|label)$/.test(e.target.dataset.style||"")){
    for(const k of keys){
      const box=$(`[data-style="${k}.default_model"]`);
      box.innerHTML=options(styleDraft.models.map(m=>[m.id,m.label||m.id]),styleDraft[k].default_model);
    }
  }
});
modal.addEventListener("submit",e=>{
  e.preventDefault();
  const f=new FormData(e.target);
  handle(async()=>{
    const data=await api("char/new",{id:f.get("id").trim(),name:f.get("name"),origin:f.get("origin"),copy_from:f.has("copy")?cid:null});
    modal.close();cid=data.char.id;kind="real";filter="all";await refresh();window.scrollTo(0,0);toast("角色已创建");
  });
});
document.addEventListener("keydown",e=>{
  if(e.key==="Escape")$("#queue").hidden=true;
  if(modal.open&&modal.classList.contains("lightbox")&&!modal.classList.contains("sample-view")&&["ArrowLeft","ArrowRight"].includes(e.key))
    moveImage(e.key==="ArrowLeft"?-1:1);
});
window.addEventListener("beforeunload",e=>{
  if(drafts.size||touched.size){e.preventDefault();e.returnValue=""}
});
setInterval(tick,1000);
refresh().then(poll).catch(e=>view.textContent=e.message);


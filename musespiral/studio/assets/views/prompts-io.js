function dupIds(items){
var known={};(PM.items||[]).forEach(function(r){known[r.id]=1;});
var out=[];(items||[]).forEach(function(r){var id=r&&r.id;if(id&&known[id]&&out.indexOf(id)<0)out.push(id);});
return out;
}
function pmExport(){
return getJSON('/api/prompts/export').then(function(d){
var data=d.data||{items:[]},stamp=String(data.exported_at||'').replace(/[:T]/g,'-').slice(0,15)||'now';
var a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
a.download='musespiral-prompts-'+stamp+'.json';document.body.appendChild(a);a.click();a.remove();
setTimeout(function(){URL.revokeObjectURL(a.href);},1000);toast('已导出 '+(data.items||[]).length+' 条',OK);
}).catch(function(e){toast('导出失败：'+e.message,ER);});
}
function pmImportOpen(){
var st=$('pm-imp-state'),f=$('pm-imp-file');if(st)st.textContent='';if(f)f.value='';openDlg('pm-imp-dlg','#pm-imp-file');
}
async function pmImportGo(){
var f=$('pm-imp-file'),st=$('pm-imp-state'),btn=$('pm-imp-go'),say=function(t){if(st)st.textContent=t;};
if(!f||!f.files||!f.files.length)return say('先选一个导出文件。');
var text;try{text=await f.files[0].text();}catch(e){return say('文件读不出来。');}
var data;try{data=JSON.parse(text);}catch(e){return say('这个文件不是合法 JSON。');}
var items=data&&data.items;if(!Array.isArray(items)&&Array.isArray(data))items=data;
if(!Array.isArray(items))return say('文件里没有 items 列表（请选导出的那份 JSON）。');
if(!await askConfirm({title:'导入 '+items.length+' 条',message:'同名 id 默认跳过，不覆盖库里已有的。',confirmText:'导入'}))return;
var rename=false;
if(dupIds(items).length){rename=!!(await askConfirm({title:'有 '+dupIds(items).length+' 条同名',message:'改名后也导入？取消=跳过它们。',confirmText:'改名导入'}));}
btn.disabled=true;
try{
var d=await postJSON('/api/action/prompt_import',{confirm:true,items:items,on_conflict:rename?'rename':'skip'});
btn.disabled=false;
if(d&&d.ok===false)return say(d.error||'导入失败');
closeDlg('pm-imp-dlg');
toast('已导入 '+(d.imported||0)+' 条'+(d.skipped?'，跳过 '+d.skipped:'')+'（同名跳过的那几条可再导一次并选改名）',OK);ld();
}catch(e){btn.disabled=false;say('导入失败：'+e.message);}
}
async function pmSeed(){
if(!await askConfirm({title:'载入起步模板',message:'放入 6 条起步模板（占位内容）；库里已有同名的不会重复、也不会覆盖。',confirmText:'载入'}))return;
try{var d=await postJSON('/api/action/prompt_seed',{confirm:true});
if(d&&d.ok===false)return toast(d.error||'载入失败',WN);
toast('已载入 '+(d.added||[]).length+' 条起步模板',OK);ld();
}catch(e){toast('载入失败：'+e.message,ER);}
}
function pmIoBind(){
on2('pm-imp-cancel',function(){closeDlg('pm-imp-dlg');});
on2('pm-imp-go',pmImportGo);
var dlg=$('pm-imp-dlg');if(dlg)dlg.addEventListener('mousedown',function(e){if(e.target===this)closeDlg('pm-imp-dlg');});
}
pmIoBind();

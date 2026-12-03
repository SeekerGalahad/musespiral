/*! A2.2 交互式封面裁切框（独立懒加载组件，零外部依赖）。
 * 暴露 window.CoverCropper：{ specOf, defaultCrop, clampCrop, mountInline, open }。
 * 协议：归一化 crop = { x, y, w, h }（均在 [0,1]，w/h >= 0.05，x+w <= 1，y+h <= 1）。
 * 架构五问：Q1 坐标由实例独占持有；Q2 onload 带 gen 令牌防陈旧回填；Q3 不触碰正文撤销栈；
 * Q4 提交由后端原子写回；Q5 pointerdown 走 setPointerCapture，确认按钮提交期 disabled。
 */
(function(){
'use strict';
var CC=window.CoverCropper=window.CoverCropper||{};
var SPECS={
mp:{w:900,h:383,label:'公众号 900×383（2.35:1）'},
xhs:{w:1242,h:1656,label:'小红书 1242×1656（3:4）'},
channels:{w:1080,h:1080,label:'视频号 1080×1080（1:1）'},
douyin:{w:1080,h:1440,label:'抖音 1080×1440（3:4）'},
juejin:{w:1600,h:900,label:'掘金 1600×900（16:9）'},
bilibili:{w:1600,h:1000,label:'B站专栏 1600×1000（16:10）'}
};
var MIN_NORM=0.05;

function specOf(platform){
var p=platform||'mp';
var s=SPECS[p]||SPECS.mp;
return {w:s.w,h:s.h,r:s.w/s.h,label:s.label,platform:p};
}

function round4(v){return Math.round(v*10000)/10000;}

function defaultCrop(srcW,srcH,targetRatio){
if(!(srcW>0&&srcH>0&&targetRatio>0))return {x:0,y:0,w:1,h:1};
var srcR=srcW/srcH,w,h;
if(srcR>targetRatio){
h=1;w=(srcH*targetRatio)/srcW;
}else{
w=1;h=(srcW/targetRatio)/srcH;
}
w=Math.max(MIN_NORM,Math.min(1,w));
h=Math.max(MIN_NORM,Math.min(1,h));
return {x:round4((1-w)/2),y:round4((1-h)/2),w:round4(w),h:round4(h)};
}

function clampCrop(crop,srcW,srcH,targetRatio){
if(!(srcW>0&&srcH>0&&targetRatio>0))return {x:0,y:0,w:1,h:1};
var maxDef=defaultCrop(srcW,srcH,targetRatio);
var srcR=srcW/srcH;
var w=Number(crop&&crop.w);
var h=Number(crop&&crop.h);
if(!(w>0))w=maxDef.w;
if(!(h>0))h=maxDef.h;
// 锁定目标宽高比：以 w 为基准推 h，再按 [MIN_NORM, 1] 与最大内接盒夹紧
h=(w*srcR)/targetRatio;
var minW=Math.max(MIN_NORM,(MIN_NORM*targetRatio)/srcR);
var maxW=maxDef.w;
if(w<minW){w=minW;h=(w*srcR)/targetRatio;}
if(w>maxW){w=maxW;h=(w*srcR)/targetRatio;}
if(h>1){h=1;w=(h*targetRatio)/srcR;}
if(h<MIN_NORM){h=MIN_NORM;w=(h*targetRatio)/srcR;}
w=Math.min(1,Math.max(MIN_NORM,w));
h=Math.min(1,Math.max(MIN_NORM,h));
var x=Number(crop&&crop.x);
var y=Number(crop&&crop.y);
if(!isFinite(x))x=(1-w)/2;
if(!isFinite(y))y=(1-h)/2;
x=Math.max(0,Math.min(1-w,x));
y=Math.max(0,Math.min(1-h,y));
return {x:round4(x),y:round4(y),w:round4(w),h:round4(h)};
}

function createCore(host,opts){
var o=opts||{};
var sp=specOf(o.platform);
var st={gen:0,natW:0,natH:0,crop:null,drag:null,destroyed:false,sp:sp};
host.innerHTML=
'<div class="cc-stage-wrap">'+
'<div class="cc-stage">'+
'<img class="cc-img" alt="封面裁切源图">'+
'<div class="cc-box" tabindex="0" role="slider" aria-label="封面裁切框（方向键微调，+/- 缩放，0 复位）" hidden>'+
'<div class="cc-grid" aria-hidden="true"></div>'+
'<i class="cc-hd cc-hd-nw" data-cchd="nw"></i>'+
'<i class="cc-hd cc-hd-ne" data-cchd="ne"></i>'+
'<i class="cc-hd cc-hd-sw" data-cchd="sw"></i>'+
'<i class="cc-hd cc-hd-se" data-cchd="se"></i>'+
'</div>'+
'</div>'+
'</div>'+
'<div class="cc-info"><span class="cc-px">加载图片中…</span><span class="cc-warn" hidden></span></div>';

var stage=host.querySelector('.cc-stage');
var img=host.querySelector('.cc-img');
var box=host.querySelector('.cc-box');
var pxEl=host.querySelector('.cc-px');
var warnEl=host.querySelector('.cc-warn');

function paint(){
if(!st.crop||!(st.natW>0&&st.natH>0))return;
var c=st.crop;
box.hidden=false;
box.style.left=(c.x*100)+'%';
box.style.top=(c.y*100)+'%';
box.style.width=(c.w*100)+'%';
box.style.height=(c.h*100)+'%';
var cw=Math.round(c.w*st.natW),ch=Math.round(c.h*st.natH);
pxEl.textContent='源区域 '+cw+'×'+ch+' → 输出 '+st.sp.w+'×'+st.sp.h;
box.setAttribute('aria-valuetext',cw+'×'+ch+' 位于 '+Math.round(c.x*100)+'%, '+Math.round(c.y*100)+'%');
var low=cw<st.sp.w*0.8||ch<st.sp.h*0.8;
warnEl.hidden=!low;
if(low)warnEl.textContent='⚠ 源裁切区小于目标分辨率 80%，放大可能略模糊';
if(typeof o.onChange==='function')o.onChange(getCrop());
}

function getCrop(){
return st.crop?{x:st.crop.x,y:st.crop.y,w:st.crop.w,h:st.crop.h}:null;
}

function reset(){
if(!(st.natW>0&&st.natH>0))return;
st.crop=defaultCrop(st.natW,st.natH,st.sp.r);
paint();
}

function loadImage(url,initCrop){
var g=++st.gen;
st.natW=0;st.natH=0;st.crop=null;box.hidden=true;
pxEl.textContent='加载图片中…';warnEl.hidden=true;
img.onload=function(){
if(st.destroyed||g!==st.gen)return;
st.natW=img.naturalWidth||img.width||1;
st.natH=img.naturalHeight||img.height||1;
st.crop=initCrop?clampCrop(initCrop,st.natW,st.natH,st.sp.r):defaultCrop(st.natW,st.natH,st.sp.r);
paint();
};
img.onerror=function(){
if(st.destroyed||g!==st.gen)return;
pxEl.textContent='图片加载失败';
};
img.src=url||'';
}

function onPointerDown(e){
if(!st.crop)return;
var hd=e.target.closest('[data-cchd]');
var mode=hd?hd.getAttribute('data-cchd'):'move';
var rect=stage.getBoundingClientRect();
if(!(rect.width>0&&rect.height>0))return;
st.drag={
mode:mode,sx:e.clientX,sy:e.clientY,
rw:rect.width,rh:rect.height,
start:getCrop()
};
if(box.setPointerCapture)try{box.setPointerCapture(e.pointerId);}catch(_e){}
box.focus({preventScroll:true});
e.preventDefault();
}

function onPointerMove(e){
if(!st.drag||!st.crop)return;
var d=st.drag,s=d.start;
var dx=(e.clientX-d.sx)/d.rw;
var dy=(e.clientY-d.sy)/d.rh;
var srcR=st.natW/st.natH,r=st.sp.r;
if(d.mode==='move'){
st.crop=clampCrop({x:s.x+dx,y:s.y+dy,w:s.w,h:s.h},st.natW,st.natH,r);
paint();
return;
}
// 四角等比缩放：固定对角锚点，按宽度变化量驱动并夹紧
var nw=s.w,nh=s.h,nx=s.x,ny=s.y;
var signX=(d.mode==='ne'||d.mode==='se')?1:-1;
var signY=(d.mode==='sw'||d.mode==='se')?1:-1;
var dw=dx*signX;
var dwFromY=(dy*signY*r)/srcR;
var deltaW=Math.abs(dx)>=Math.abs(dy)?dw:dwFromY;
nw=s.w+deltaW;
var maxDef=defaultCrop(st.natW,st.natH,r);
var minW=Math.max(MIN_NORM,(MIN_NORM*r)/srcR);
var maxWByX=signX>0?(1-s.x):(s.x+s.w);
var maxHByY=signY>0?(1-s.y):(s.y+s.h);
var maxWByY=(maxHByY*r)/srcR;
var maxW=Math.min(maxDef.w,maxWByX,maxWByY);
nw=Math.max(minW,Math.min(maxW,nw));
nh=(nw*srcR)/r;
nx=signX>0?s.x:(s.x+s.w-nw);
ny=signY>0?s.y:(s.y+s.h-nh);
st.crop=clampCrop({x:nx,y:ny,w:nw,h:nh},st.natW,st.natH,r);
paint();
}

function onPointerUp(){st.drag=null;}

function onKeyDown(e){
if(!st.crop)return;
var k=e.key,step=e.shiftKey?0.05:0.01,c=st.crop,r=st.sp.r;
if(k==='ArrowLeft'){e.preventDefault();st.crop=clampCrop({x:c.x-step,y:c.y,w:c.w,h:c.h},st.natW,st.natH,r);paint();}
else if(k==='ArrowRight'){e.preventDefault();st.crop=clampCrop({x:c.x+step,y:c.y,w:c.w,h:c.h},st.natW,st.natH,r);paint();}
else if(k==='ArrowUp'){e.preventDefault();st.crop=clampCrop({x:c.x,y:c.y-step,w:c.w,h:c.h},st.natW,st.natH,r);paint();}
else if(k==='ArrowDown'){e.preventDefault();st.crop=clampCrop({x:c.x,y:c.y+step,w:c.w,h:c.h},st.natW,st.natH,r);paint();}
else if(k==='+'||k==='='){
e.preventDefault();
var w2=c.w*1.05,h2=(w2*(st.natW/st.natH))/r;
var cx=c.x+c.w/2,cy=c.y+c.h/2;
st.crop=clampCrop({x:cx-w2/2,y:cy-h2/2,w:w2,h:h2},st.natW,st.natH,r);paint();
}else if(k==='-'||k==='_'){
e.preventDefault();
var w3=c.w*0.95,h3=(w3*(st.natW/st.natH))/r;
var cx2=c.x+c.w/2,cy2=c.y+c.h/2;
st.crop=clampCrop({x:cx2-w3/2,y:cy2-h3/2,w:w3,h:h3},st.natW,st.natH,r);paint();
}else if(k==='0'){e.preventDefault();reset();}
}

box.addEventListener('pointerdown',onPointerDown);
box.addEventListener('pointermove',onPointerMove);
box.addEventListener('pointerup',onPointerUp);
box.addEventListener('pointercancel',onPointerUp);
box.addEventListener('keydown',onKeyDown);

loadImage(o.imageUrl,o.initialCrop);

return {
getCrop:getCrop,
reset:reset,
setPlatform:function(p){
st.sp=specOf(p);
if(st.natW>0&&st.natH>0){st.crop=defaultCrop(st.natW,st.natH,st.sp.r);paint();}
},
setImage:function(url,initCrop){loadImage(url,initCrop);},
focus:function(){if(!box.hidden)box.focus({preventScroll:true});},
destroy:function(){
st.destroyed=true;st.gen++;
box.removeEventListener('pointerdown',onPointerDown);
box.removeEventListener('pointermove',onPointerMove);
box.removeEventListener('pointerup',onPointerUp);
box.removeEventListener('pointercancel',onPointerUp);
box.removeEventListener('keydown',onKeyDown);
}
};
}

CC.specOf=specOf;
CC.defaultCrop=defaultCrop;
CC.clampCrop=clampCrop;

CC.mountInline=function(container,opts){
if(!container)throw new Error('CoverCropper.mountInline: 缺少容器');
container.classList.add('cc-inline');
return createCore(container,opts);
};

CC.open=function(opts){
var o=opts||{};
var sp=specOf(o.platform);
var prevFocus=document.activeElement;
var overlay=document.createElement('div');
overlay.className='cc-overlay';
overlay.setAttribute('role','dialog');
overlay.setAttribute('aria-modal','true');
overlay.setAttribute('aria-label','调整封面裁切');
overlay.innerHTML=
'<div class="cc-modal">'+
'<div class="cc-head"><h3>调整封面裁切 · '+String(sp.label)+'</h3><button class="btn btn-ghost btn-icon" type="button" data-cc="cancel" aria-label="关闭">✕</button></div>'+
'<div class="cc-body" data-cc="core"></div>'+
'<div class="cc-foot">'+
'<span class="cc-kbd">拖拽/四角缩放 · 方向键 1%（Shift 5%）· +/- 缩放 · 0 复位</span>'+
'<div class="cc-acts"><button class="btn" type="button" data-cc="reset">复位居中</button><button class="btn btn-secondary" type="button" data-cc="cancel">取消</button><button class="btn btn-primary" type="button" data-cc="ok">确认裁切</button></div>'+
'</div>'+
'</div>';
document.body.appendChild(overlay);
var core=createCore(overlay.querySelector('[data-cc="core"]'),{
imageUrl:o.imageUrl,
platform:o.platform,
initialCrop:o.initialCrop,
onChange:o.onChange
});
var okBtn=overlay.querySelector('[data-cc="ok"]');
var closed=false,submitting=false;

function cleanup(){
if(closed)return;
closed=true;
document.removeEventListener('keydown',onDocKey);
core.destroy();
overlay.remove();
if(prevFocus&&prevFocus.focus&&document.contains(prevFocus))prevFocus.focus({preventScroll:true});
}

function cancel(){
if(submitting)return;
cleanup();
if(typeof o.onCancel==='function')o.onCancel();
}

async function confirm(){
if(submitting)return;
var crop=core.getCrop();
if(!crop)return;
submitting=true;
okBtn.disabled=true;
try{
if(typeof o.onConfirm==='function')await o.onConfirm(crop);
cleanup();
}catch(_err){
submitting=false;
okBtn.disabled=false;
}
}

function onDocKey(e){
if(e.isComposing||e.keyCode===229)return;
if(e.key==='Escape'){e.preventDefault();cancel();}
else if(e.key==='Enter'){e.preventDefault();confirm();}
}
document.addEventListener('keydown',onDocKey);
overlay.addEventListener('click',function(e){
if(e.target===overlay)return cancel();
var b=e.target.closest('[data-cc]');
if(!b)return;
var act=b.getAttribute('data-cc');
if(act==='cancel')cancel();
else if(act==='reset')core.reset();
else if(act==='ok')confirm();
});
return {close:cancel,getCrop:core.getCrop,reset:core.reset};
};
})();

"use strict";
window.DC30Stats=(()=>{
 const {el,$,num}=DC30View;
 function box(tag,cls,text){const n=el(tag,text);n.className=cls;return n;}
 function cards(items){$("metrics").replaceChildren(...items.map(([label,value,note,sign],i)=>{
   const card=box("div","metric"+(i===0?" primary":""));card.append(box("span","key",label),
    box("strong",num(sign)&&sign!==0?(sign>0?"up":"down"):"",value),box("small","",note));return card;}));}
 function meter(value,cls=""){const t=box("span","meter "+cls);t.setAttribute("aria-hidden","true");
   const i=el("i");i.style.width=Math.min(100,Math.max(0,value*100))+"%";t.append(i);return t;}
 const signed=x=>num(x)?(x>0?"+":"")+DC30View.fixed(x):"待核实";
 return {cards,meter,box,signed};
})();

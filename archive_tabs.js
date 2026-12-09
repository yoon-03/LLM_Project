// Lucian UX/UI Prompt #039 | MIT License (c) 2026 Seokwoooo | https://lucianlabs.dev/uxui-prompt/#039
export default function mountArchiveTabs({parentElement,data,setTriggerValue}) {
 const root=parentElement.querySelector('.u039');
 const tabs=Array.from(root.querySelectorAll('.u039-tab'));
 const pill=root.querySelector('.u039-pill');
 if(data.labels)tabs.forEach((tab,i)=>tab.textContent=data.labels[i]);
 root.querySelector('[role=tablist]').setAttribute('aria-label',data.label||'분류');
 const events=new AbortController();
 let selected=tabs.findIndex(tab=>tab.textContent===data.selected);
 if(selected<0)selected=0;
 function place(){const tab=tabs[selected];root.style.setProperty('--x',tab.offsetLeft+'px');root.style.setProperty('--w',tab.offsetWidth+'px');}
 function select(index,notify){selected=index;tabs.forEach((tab,i)=>{tab.setAttribute('aria-selected',String(i===index));tab.tabIndex=i===index?0:-1;});place();if(notify)setTriggerValue('selection',tabs[index].textContent);}
 tabs.forEach((tab,index)=>{
  tab.addEventListener('click',()=>select(index,true),{signal:events.signal});
  tab.addEventListener('keydown',event=>{if(event.key==='ArrowLeft'||event.key==='ArrowRight'){event.preventDefault();const next=(index+(event.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length;tabs[next].focus();select(next,true);}},{signal:events.signal});
 });
 const resize=new ResizeObserver(place);resize.observe(root);select(selected,false);
 return ()=>{events.abort();resize.disconnect();};
}

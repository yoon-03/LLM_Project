// Lucian UX/UI Prompt #086 | MIT License (c) 2026 Seokwoooo | https://lucianlabs.dev/uxui-prompt/#086
export default function mountReply({parentElement,data}) {
  const root=parentElement.querySelector('.u086');
  const body=root.querySelector('.u086-body');
  const reduced=matchMedia('(prefers-reduced-motion: reduce)').matches;
  let timers=[], caret=null;
  function clear(){timers.forEach(clearTimeout);timers=[];}
  function later(fn,ms){timers.push(setTimeout(()=>{if(root.isConnected)fn();},ms));}
  function finish(){caret?.remove();}
  function start(){
    clear(); body.replaceChildren();
    caret=document.createElement('span');caret.className='u086-caret';caret.setAttribute('aria-hidden','true');
    const tokens=[];
    String(data.reply||'').split('\n').forEach(line=>{
      const heading=/^#{1,6}\s/.test(line);
      const element=document.createElement(heading?'h3':'p');
      const text=line.replace(/^#{1,6}\s/,'').replace(/^[-*]\s/,'• ');
      tokens.push({element});
      text.split(/(\*\*.*?\*\*|\s+)/).filter(Boolean).forEach(word=>tokens.push({word}));
    });
    let index=0,element=null;
    function tick(){
      let count=reduced?tokens.length:1+Math.round(Math.random());
      while(count-->0&&index<tokens.length){
        const token=tokens[index++];
        if(token.element){element=token.element;body.appendChild(element);}
        else if(/^\s+$/.test(token.word)){element.appendChild(document.createTextNode(token.word));}
        else {const word=document.createElement('span');word.className='u086-w';
          if(/^\*\*.*\*\*$/.test(token.word)){const bold=document.createElement('b');bold.textContent=token.word.slice(2,-2);word.appendChild(bold);}
          else word.textContent=token.word;
          element.appendChild(word);
        }
      }
      element?.appendChild(caret);
      if(index<tokens.length)later(tick,45+Math.random()*60);
      else later(finish,reduced?0:600);
    }
    tick();
  }
  start();
  return ()=>{clear();};
}

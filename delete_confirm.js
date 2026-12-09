// Lucian UX/UI Prompt #436 | MIT License (c) 2026 Seokwoooo | https://lucianlabs.dev/uxui-prompt/#436

export default function mountDelete({parentElement, data, setTriggerValue}) {
  var root = parentElement.querySelector(".u436");
  var q = function (s) { return root.querySelector(s); };
  var d = q('.u436-d'), ic = q('.u436-ic'), no = q('.u436-no'), ok = q('.u436-ok'), live = q('.u436-live');
  var rm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var uid = 'u436' + Math.random().toString(36).slice(2, 7);
  d.querySelector('h3').id = uid + 't'; d.querySelector('p').id = uid + 'p';
  d.setAttribute('aria-labelledby', uid + 't'); d.setAttribute('aria-describedby', uid + 'p');
  // 휴지통: 뚜껑(왼쪽 경첩으로 열림), 몸통, 들어갈 문서. 문서는 몸통 입구 아래로는 잘려 보이지 않습니다
  ic.innerHTML = '<svg viewBox="0 0 32 32"><defs><clipPath id="' + uid + 'c"><rect x="-10" y="-30" width="52" height="40.5"/></clipPath></defs>' +
    '<g clip-path="url(#' + uid + 'c)"><g class="doc"><path d="M12.5 -1.5h5l3 3v8h-8z"/><path d="M14.5 3.5h3.5M14.5 6h3.5" stroke-width="1.2"/></g></g>' +
    '<g class="lid"><path d="M5.5 9.5h21"/><path d="M12.5 9V7a1.5 1.5 0 0 1 1.5-1.5h4A1.5 1.5 0 0 1 19.5 7v2"/></g>' +
    '<g class="bd"><path d="M8 10.5l1.3 14.6a2.4 2.4 0 0 0 2.4 2.2h8.6a2.4 2.4 0 0 0 2.4-2.2L24 10.5"/><path d="M13.5 15v7.5M18.5 15v7.5"/></g></svg>';
  d.querySelector('h3').textContent = '채팅을 삭제할까요?';
  d.querySelector('p').textContent = '‘' + data.title + '’의 첨부 자료, 대화와 풀이 기록이 함께 삭제됩니다.';
  no.focus({preventScroll:true});
  var busy = false, kb = false, timers = [];
  function later(fn, ms) { timers.push(setTimeout(function () { if (root.isConnected) fn(); }, ms)); }
  function lock(v) { [ok, no].forEach(function (b) { if (v) b.setAttribute('aria-disabled', 'true'); else b.removeAttribute('aria-disabled'); }); }
  var outcome = 'cancel';
  function closeThenReturn() {
    root.classList.add('is-gone');
    later(function () { setTriggerValue('action', outcome); }, rm ? 0 : 320);
  }
  function cancel(fromKey) {
    if (busy) return;
    busy = true; kb = !!fromKey || d.contains(document.activeElement);
    lock(true);
    closeThenReturn();
  }
  no.addEventListener('click', function (e) { cancel(e.detail === 0); });
  ok.addEventListener('click', function (e) {
    if (busy) return;
    busy = true; kb = e.detail === 0 || d.contains(document.activeElement);
    lock(true);
    outcome = 'delete';
    root.classList.add('is-del');
    d.setAttribute('aria-busy', 'true');
    ok.innerHTML = '<span class="u436-spinner" aria-hidden="true"></span><span>삭제 중…</span>';
    live.textContent = '채팅을 삭제하고 있어요.';
    setTriggerValue('action', 'delete');
  });
  root.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !busy && !root.classList.contains('is-gone')) { e.preventDefault(); e.stopPropagation(); cancel(true); return; }
    // 창 안에서만 Tab이 돕니다
    if (e.key === 'Tab' && d.contains(document.activeElement)) {
      var a = document.activeElement;
      if (e.shiftKey && a === no) { e.preventDefault(); ok.focus({ preventScroll: true }); }
      else if (!e.shiftKey && a === ok) { e.preventDefault(); no.focus({ preventScroll: true }); }
    }
  });

  return () => timers.forEach(clearTimeout);
}

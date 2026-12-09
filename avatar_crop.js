export default function mountAvatarCrop({ parentElement, data, setTriggerValue }) {
  const root = parentElement.querySelector(".u069");
  const crop = root.querySelector(".u069-crop");
  const image = root.querySelector(".u069-img");
  const avatar = root.querySelector(".u069-me");
  const zoom = root.querySelector(".u069-z");
  const rotation = root.querySelector(".u069-rot");
  const pick = root.querySelector(".ghost");
  const save = root.querySelector(".main");
  const name = root.querySelector(".u069-name input");
  const file = root.querySelector(".u069-file");
  const error = root.querySelector(".u069-error");
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const events = new AbortController();
  const on = (element, event, listener, options = {}) =>
    element.addEventListener(event, listener, { ...options, signal: events.signal });

  let x = 0;
  let y = 0;
  let scale = 1;
  let degrees = 0;
  let drag = null;
  let objectUrl;
  let pendingImage;
  let wheelTimer;
  let ready = false;
  let newFile = false;
  let saving = false;

  name.value = data.name;
  if (data.avatar) {
    const before = new Image();
    before.alt = "";
    before.src = data.avatar;
    avatar.append(before);
  }

  function paint() {
    const limit = (280 * scale - 240) / 2;
    x = Math.max(-limit, Math.min(limit, x));
    y = Math.max(-limit, Math.min(limit, y));
    image.style.transform =
      `translate(${x / 2.8}%, ${y / 2.8}%) rotate(${degrees}deg) scale(${scale})`;
    zoom.value = Math.round(scale * 100);
    zoom.style.setProperty("--f", `${(scale - 1) * 50}%`);
    zoom.setAttribute("aria-valuetext", `${zoom.value}%`);
  }

  function load(source, selected = false) {
    const candidate = new Image();
    pendingImage = candidate;
    crop.classList.add("busy");
    error.hidden = true;
    candidate.onload = () => {
      if (!root.isConnected || pendingImage !== candidate) return;
      image.src = source;
      x = y = degrees = 0;
      scale = 1;
      ready = true;
      newFile = selected;
      crop.classList.remove('empty');
      crop.classList.remove("busy");
      pick.textContent = "다른 사진";
      paint();
      if (!reducedMotion) {
        image.animate([{ opacity: 0 }, { opacity: 1 }], {
          duration: 450, easing: "cubic-bezier(.34,1.4,.64,1)"
        });
      }
    };
    candidate.onerror = () => {
      if (pendingImage !== candidate) return;
      crop.classList.remove("busy");
      error.textContent = "사진을 읽을 수 없어요. 다른 이미지를 선택해 주세요.";
      error.hidden = false;
    };
    candidate.src = source;
  }

  on(pick, "click", () => file.click());
  on(file, "change", () => {
    const selected = file.files[0];
    file.value = "";
    if (!selected) return;
    if (selected.size > 5 * 1024 * 1024) {
      error.textContent = "5MB 이하의 사진을 선택해 주세요.";
      error.hidden = false;
      return;
    }
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = URL.createObjectURL(selected);
    load(objectUrl, true);
  });
  on(crop, "pointerdown", event => {
    if (!ready || event.button !== 0) return;
    drag = { id: event.pointerId, sx: event.clientX, sy: event.clientY, x, y };
    crop.setPointerCapture(event.pointerId);
    crop.classList.add("drag");
  });
  on(crop, "pointermove", event => {
    if (!drag || drag.id !== event.pointerId) return;
    const factor = 280 / crop.getBoundingClientRect().width;
    x = drag.x + (event.clientX - drag.sx) * factor;
    y = drag.y + (event.clientY - drag.sy) * factor;
    paint();
  });
  for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) {
    on(crop, event, () => {
      drag = null;
      crop.classList.remove("drag");
    });
  }
  on(crop, "wheel", event => {
    if (!ready) return;
    event.preventDefault();
    crop.classList.add("now");
    scale = Math.max(1, Math.min(3, scale * (event.deltaY < 0 ? 1.06 : .94)));
    paint();
    clearTimeout(wheelTimer);
    wheelTimer = setTimeout(() => crop.classList.remove("now"), 120);
  }, { passive: false });
  on(crop, "keydown", event => {
    if (!ready) return;
    const step = event.shiftKey ? 20 : 6;
    switch (event.key) {
      case "ArrowLeft": x -= step; break;
      case "ArrowRight": x += step; break;
      case "ArrowUp": y -= step; break;
      case "ArrowDown": y += step; break;
      case "+":
      case "=": scale = Math.min(3, scale + .1); break;
      case "-": scale = Math.max(1, scale - .1); break;
      default: return;
    }
    event.preventDefault();
    paint();
  });
  on(zoom, "input", () => {
    crop.classList.add("now");
    scale = Number(zoom.value) / 100;
    paint();
  });
  on(zoom, "change", () => crop.classList.remove("now"));
  on(rotation, "click", () => { degrees += 90; paint(); });

  function renderCrop() {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 144;
    const context = canvas.getContext("2d");
    const side = Math.min(image.naturalWidth, image.naturalHeight);
    context.scale(144 / 240, 144 / 240);
    context.translate(120 + x, 120 + y);
    context.rotate(degrees * Math.PI / 180);
    context.scale(scale, scale);
    context.drawImage(image,
      (image.naturalWidth - side) / 2, (image.naturalHeight - side) / 2, side, side,
      -140, -140, 280, 280
    );
    return canvas.toDataURL("image/png");
  }

  on(save, "click", () => {
    if (saving || crop.classList.contains("busy")) return;
    saving = true;
    save.disabled = true;
    const changed = newFile || x !== 0 || y !== 0 || scale !== 1 || degrees % 360 !== 0;
    const cropped = changed && ready && image.complete && image.naturalWidth ? renderCrop() : null;
    const apply = () => setTriggerValue("saved", { name: name.value, avatar: cropped });
    if (!cropped || reducedMotion) return apply();
    const circle = new Image();
    circle.className = "u069-fly";
    circle.alt = "";
    circle.src = cropped;
    const frame = root.getBoundingClientRect();
    const target = avatar.getBoundingClientRect();
    const area = crop.getBoundingClientRect();
    const size = area.width * 240 / 280;
    const startX = area.left - frame.left + (area.width - size) / 2;
    const startY = area.top - frame.top + (area.height - size) / 2;
    circle.style.cssText = `left:0;top:0;width:${size}px;height:${size}px;transform-origin:0 0`;
    root.append(circle);
    circle.animate([
      { transform: `translate(${startX}px,${startY}px)` },
      {
        transform: `translate(${target.left - frame.left}px,${target.top - frame.top}px) scale(${target.width / size})`
      }
    ], { duration: 650, easing: "cubic-bezier(.6,0,.2,1)", fill: "forwards" }).onfinish = apply;
  });

  if (data.avatar) {
    load(data.avatar);
  } else {
    pick.textContent = "사진 선택";
    crop.classList.add("empty");
    image.removeAttribute("src");
    crop.querySelector(".u069-up").textContent = "편집할 사진을 선택하세요";

  }

  return () => {
    events.abort();
    clearTimeout(wheelTimer);
    pendingImage = null;
    if (objectUrl) URL.revokeObjectURL(objectUrl);
  };
}

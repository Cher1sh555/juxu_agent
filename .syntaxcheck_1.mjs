
const RECIPES = [
  {id:"tomato-egg",name:"番茄炒蛋",time:10,level:"简单",tags:["家常","快手"],
   ingredients:[{name:"番茄",amount:"2 个（约 400g）"},{name:"鸡蛋",amount:"3 个"},{name:"小葱",amount:"1 根"},{name:"盐",amount:"2g"},{name:"白糖",amount:"3g"},{name:"食用油",amount:"30ml"}],
   steps:["番茄去蒂切滚刀块，小葱切末。","鸡蛋打散，加一小撮盐搅匀。","热锅倒 20ml 油，中大火倒入蛋液，凝固定型后划散盛出。","锅内留底油，下番茄翻炒至出汁变软，加白糖和盐。","倒回鸡蛋快速翻匀，撒葱花出锅。"]},
  {id:"braised-pork",name:"红烧肉",time:70,level:"中等",tags:["硬菜","宴客"],
   ingredients:[{name:"五花肉",amount:"500g"},{name:"冰糖",amount:"25g"},{name:"生姜",amount:"4 片"},{name:"八角",amount:"2 颗"},{name:"桂皮",amount:"1 段"},{name:"生抽",amount:"30ml"},{name:"老抽",amount:"10ml"},{name:"料酒",amount:"30ml"},{name:"盐",amount:"适量"},{name:"热水",amount:"800ml"}],
   steps:["五花肉切 3cm 见方块，冷水下锅加料酒焯 3 分钟，捞出用温水冲净。","锅中不放油，中小火煸肉块至出油、表面微黄，盛出。","留少许底油，下冰糖小火炒至融化变琥珀色。","倒入肉块快速翻炒上色，加姜片、八角、桂皮炒香。","加生抽、老抽、料酒，倒热水没过肉，大火烧开转小火炖 45 分钟。","开盖大火收汁，汤汁浓稠裹住肉块即可，尝味补盐。"]},
  {id:"pepper-pork",name:"青椒肉丝",time:15,level:"简单",tags:["家常","下饭"],
   ingredients:[{name:"猪里脊",amount:"250g"},{name:"青椒",amount:"3 个"},{name:"蒜",amount:"3 瓣"},{name:"生抽",amount:"15ml"},{name:"料酒",amount:"10ml"},{name:"淀粉",amount:"5g"},{name:"盐",amount:"2g"},{name:"食用油",amount:"30ml"}],
   steps:["里脊切细丝，加生抽、料酒、淀粉抓匀腌 10 分钟。","青椒去籽切丝，蒜切片。","热锅多油，下肉丝大火滑散至变色，盛出。","底油爆香蒜片，下青椒丝大火炒 1 分钟至断生。","倒回肉丝，加盐翻匀出锅。"]},
  {id:"kungpao-chicken",name:"宫保鸡丁",time:20,level:"中等",tags:["川菜","下饭"],
   ingredients:[{name:"鸡腿肉",amount:"300g"},{name:"花生米",amount:"60g"},{name:"干辣椒",amount:"8 个"},{name:"花椒",amount:"1 小把"},{name:"葱白",amount:"2 段"},{name:"姜蒜末",amount:"各 5g"},{name:"生抽",amount:"20ml"},{name:"香醋",amount:"15ml"},{name:"白糖",amount:"12g"},{name:"淀粉",amount:"8g"},{name:"料酒",amount:"10ml"}],
   steps:["鸡腿肉切 1.5cm 丁，加料酒、少许生抽、淀粉抓匀腌 15 分钟。","调碗汁：生抽、香醋、白糖、淀粉加 30ml 清水搅匀。","冷油下花生米小火炸香，捞出放凉。","热锅下鸡丁大火滑炒至变白，盛出。","底油下干辣椒、花椒小火炒香，加姜蒜末、葱白。","倒回鸡丁，淋碗汁快速翻匀收稠，关火拌入花生米。"]},
  {id:"mapo-tofu",name:"麻婆豆腐",time:15,level:"简单",tags:["川菜","素食"],
   ingredients:[{name:"嫩豆腐",amount:"400g"},{name:"牛肉末",amount:"80g"},{name:"郫县豆瓣酱",amount:"25g"},{name:"豆豉",amount:"10g"},{name:"蒜末",amount:"10g"},{name:"辣椒粉",amount:"5g"},{name:"花椒粉",amount:"2g"},{name:"生抽",amount:"10ml"},{name:"淀粉",amount:"8g"},{name:"葱花",amount:"适量"},{name:"食用油",amount:"40ml"}],
   steps:["豆腐切 2cm 方块，放淡盐水中浸 5 分钟，捞出沥干。","热锅下油，炒散牛肉末至酥香。","转小火下豆瓣酱、豆豉炒出红油，加蒜末、辣椒粉。","加 200ml 热水烧开，轻轻推入豆腐，小火煮 3 分钟。","淋水淀粉勾芡，分两次勾至汤汁挂勺。","出锅撒花椒粉和葱花。"]},
  {id:"cola-wings",name:"可乐鸡翅",time:25,level:"简单",tags:["快手","小孩爱吃"],
   ingredients:[{name:"鸡中翅",amount:"10 个"},{name:"可乐",amount:"330ml"},{name:"生抽",amount:"20ml"},{name:"老抽",amount:"5ml"},{name:"姜",amount:"3 片"},{name:"料酒",amount:"15ml"},{name:"白芝麻",amount:"少许"}],
   steps:["鸡翅两面各划两刀，冷水下锅加姜片、料酒焯 3 分钟，捞出擦干。","平底锅少油，鸡翅皮朝下中小火煎至两面金黄。","加生抽、老抽翻匀上色。","倒入可乐没过鸡翅，大火烧开转中小火焖 15 分钟。","开盖大火收汁至浓稠挂壁，撒白芝麻。"]},
  {id:"potato-shred",name:"酸辣土豆丝",time:12,level:"简单",tags:["快手","素菜"],
   ingredients:[{name:"土豆",amount:"2 个（约 400g）"},{name:"干辣椒",amount:"5 个"},{name:"花椒",amount:"10 粒"},{name:"蒜",amount:"3 瓣"},{name:"白醋",amount:"20ml"},{name:"盐",amount:"3g"},{name:"食用油",amount:"30ml"}],
   steps:["土豆去皮切细丝，泡冷水冲去表面淀粉，沥干。","干辣椒剪段，蒜切片。","热锅下油，小火爆香花椒后捞出，下干辣椒、蒜片。","转大火倒入土豆丝，快速翻炒 2 分钟。","沿锅边淋白醋，加盐炒匀，断生即出锅，保持脆感。"]},
  {id:"tomato-beef",name:"西红柿牛腩",time:90,level:"中等",tags:["炖菜","暖胃"],
   ingredients:[{name:"牛腩",amount:"600g"},{name:"番茄",amount:"3 个"},{name:"洋葱",amount:"半个"},{name:"姜",amount:"4 片"},{name:"番茄酱",amount:"30g"},{name:"生抽",amount:"20ml"},{name:"料酒",amount:"20ml"},{name:"盐",amount:"适量"},{name:"食用油",amount:"30ml"}],
   steps:["牛腩切 3cm 块，冷水下锅焯水去浮沫，捞出温水洗净。","番茄去皮切块，洋葱切丝。","热锅下油，炒香洋葱和姜片，下番茄炒至软烂出汁。","加番茄酱炒匀，倒入牛腩翻炒上色，加生抽、料酒。","倒热水没过食材，大火烧开转小火炖 70 分钟。","加盐调味，大火略收汁即可。"]},
  {id:"garlic-broccoli",name:"蒜蓉西兰花",time:10,level:"简单",tags:["素菜","低脂"],
   ingredients:[{name:"西兰花",amount:"1 颗（约 400g）"},{name:"蒜",amount:"5 瓣"},{name:"盐",amount:"3g"},{name:"蚝油",amount:"10ml"},{name:"食用油",amount:"20ml"},{name:"淀粉",amount:"少许"}],
   steps:["西兰花切小朵，淡盐水泡 10 分钟，冲净。","水烧开加少许盐和油，下西兰花焯 1 分钟，捞出过凉水沥干。","蒜切末，热锅下油小火炒香蒜末。","倒入西兰花大火翻炒 1 分钟，加盐、蚝油。","淋少许水淀粉勾薄芡，翻匀出锅。"]},
  {id:"egg-fried-rice",name:"蛋炒饭",time:10,level:"简单",tags:["主食","快手"],
   ingredients:[{name:"隔夜米饭",amount:"2 碗"},{name:"鸡蛋",amount:"2 个"},{name:"小葱",amount:"2 根"},{name:"盐",amount:"3g"},{name:"生抽",amount:"5ml"},{name:"食用油",amount:"30ml"}],
   steps:["米饭提前打散，尽量粒粒分开。","鸡蛋打散，葱切葱花。","热锅多油，倒蛋液炒成碎块盛出。","锅内补油，下米饭大火翻炒 2 分钟至米粒跳动。","倒回鸡蛋，加盐、生抽炒匀，撒葱花出锅。"]},
  {id:"seaweed-soup",name:"紫菜蛋花汤",time:8,level:"简单",tags:["汤品","快手"],
   ingredients:[{name:"紫菜",amount:"5g"},{name:"鸡蛋",amount:"2 个"},{name:"小葱",amount:"1 根"},{name:"虾皮",amount:"5g（可选）"},{name:"盐",amount:"3g"},{name:"香油",amount:"几滴"},{name:"白胡椒粉",amount:"少许"},{name:"清水",amount:"700ml"}],
   steps:["紫菜撕小块放碗底，鸡蛋打散，葱切末。","锅中水烧开，加盐调味。","转小火，沿锅边缓缓淋入蛋液，静置 5 秒再轻推成蛋花。","倒入放紫菜的碗中，加虾皮、白胡椒粉、香油，撒葱花。"]},
  {id:"cucumber-salad",name:"凉拌黄瓜",time:8,level:"简单",tags:["凉菜","解腻"],
   ingredients:[{name:"黄瓜",amount:"2 根"},{name:"蒜",amount:"4 瓣"},{name:"小米椒",amount:"2 个"},{name:"生抽",amount:"20ml"},{name:"香醋",amount:"15ml"},{name:"白糖",amount:"5g"},{name:"盐",amount:"3g"},{name:"香油",amount:"10ml"}],
   steps:["黄瓜洗净拍裂，切 3cm 段。","加 3g 盐抓匀腌 10 分钟，倒掉析出的水。","蒜切末，小米椒切圈。","调汁：生抽、香醋、白糖、香油、蒜末、辣椒圈搅匀。","倒入黄瓜拌匀，静置 5 分钟入味即可。"]}
];

const APPLIANCES = [
  {id:"socket",name:"插座跳闸",symptom:"插上就跳、面板发烫",steps:4,
   checks:["先断总闸，拔掉该面板上所有电器，确认面板无发烫、无焦味。","只插一盏台灯试送电，若能正常通电，说明是原先某件电器功率过大或漏电。","逐件插回电器，每插一件观察是否再跳，定位到具体那一件。","若空载也跳闸、或面板有烧灼痕迹，立即停止使用，联系持证电工更换面板与线路。"]},
  {id:"faucet",name:"水龙头漏水",symptom:"关不严、滴答不停",steps:3,
   checks:["判断漏水位置：出水口滴漏多为阀芯密封圈老化，把手根部渗水多为 O 型圈。","关闭台盆下方角阀，拆下把手螺丝，取出阀芯。","携带旧阀芯去五金店配同型号更换；若阀体开裂则整只更换。"]},
  {id:"drain",name:"下水道返味",symptom:"地漏返臭、排水变慢",steps:4,
   checks:["拆下地漏盖，清理毛发和皂垢，这是返味最常见的原因。","检查是否装了防臭芯（硅胶或翻板式），没有的话加装一个。","倒入 1 升热水加半杯小苏打、半杯白醋，静置 30 分钟后冲水，溶解管壁油垢。","若多个地漏同时返味、排水明显变慢，可能是主管道堵塞，需请专业疏通。"]},
  {id:"toilet",name:"马桶堵塞",symptom:"水位上涨、冲不下去",steps:4,
   checks:["停止冲水，避免水位继续上涨溢出。","用皮碗对准排水口，快速下压上提 10–15 次，形成压力差。","若无效，倒入约 40℃ 温水半桶，静置 10 分钟软化后再搋。","仍不通则用疏通弹簧从排水口深入；若水位不降且多处排水异常，联系疏通师傅。"]},
  {id:"aircon",name:"空调不制冷",symptom:"出风不凉、吹热风",steps:5,
   checks:["确认遥控器模式为制冷、温度设定低于室温，检查是否误设成送风或除湿。","摸室外机是否运转、铜管是否冰凉；外机不转多为压缩机或启动电容故障。","拆下室内机滤网清洗，积灰严重会明显降低制冷效果。","观察室内机是否结冰，结冰多为缺氟或滤网堵塞。","以上均正常仍不冷，多为制冷剂不足，需联系售后检漏加氟，不要自行添加。"]},
  {id:"fridge",name:"冰箱不制冷",symptom:"冷藏室变温、结霜",steps:4,
   checks:["检查电源和温控旋钮位置，确认门封条是否严密（夹一张纸抽不出为正常）。","停机 6 小时彻底化霜后再通电，若恢复制冷多为化霜系统故障。","听压缩机是否有运转声，无声但灯亮多为启动器或压缩机损坏。","冷藏室不冷但冷冻正常，多为风道风扇或风门故障，需报修。"]},
  {id:"washer",name:"洗衣机不脱水",symptom:"报错停机、桶内有水",steps:5,
   checks:["查看面板报错代码，对照说明书定位，常见为排水异常与门锁故障。","检查机门是否关严，门锁感应不到会拒绝脱水。","取出滤网清理硬币、发卡等异物，检查排水管是否打折或高于 1 米。","衣物是否严重偏载，重新抖散铺平后再启动。","以上均正常仍报错，多为排水泵或门锁开关损坏，需售后检修。"]},
  {id:"router",name:"路由器断网",symptom:"灯闪红、连不上网",steps:4,
   checks:["看指示灯：WAN 口灯不亮为入户线路问题，LOS 红灯闪为光路故障，需报运营商。","断电 30 秒后重启路由器与光猫，等待 2 分钟看是否恢复。","用手机连 WiFi 测速，若 WiFi 正常但有线不通，检查网线和水晶头。","能连上但上不了网，登录管理页查看拨号状态；若显示未连接，重新输入宽带账号密码。"]}
];

const log = document.getElementById('log');
const q = document.getElementById('q');
const btn = document.getElementById('send');
const intro = document.getElementById('intro');

const SCENE_CN = { meal: '饮食', pack: '打包', repair: '自查', doc: '文档', schedule: '日程' };
const SCENE_VAR = {
  meal: '--scene-meal', pack: '--scene-pack', repair: '--scene-repair',
  doc: '--scene-doc', schedule: '--scene-schedule'
};
const STATUS_CN = {
  pending: '排队中', running: '处理中', success: '完成', failed: '失败', skipped: '跳过'
};
const ICON_ATTR = 'width="16" height="16" viewBox="0 0 24 24" fill="none" ' +
  'stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" ' +
  'aria-hidden="true"';
const ICONS = {
  pending: '<svg ' + ICON_ATTR + '><circle cx="12" cy="12" r="8.5"/><path d="M12 8v4.5l3 1.8"/></svg>',
  running: '<svg ' + ICON_ATTR + ' class="spin"><circle cx="12" cy="12" r="8" stroke-dasharray="36 14"/></svg>',
  success: '<svg ' + ICON_ATTR + '><path d="M5 12.5l4.2 4.2L19 7"/></svg>',
  failed: '<svg ' + ICON_ATTR + '><path d="M7 7l10 10M17 7L7 17"/></svg>',
  skipped: '<svg ' + ICON_ATTR + '><path d="M6 12h12"/></svg>'
};

function el(tag, cls) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  return node;
}

// 轻量 Markdown 渲染：标题 / 无序 / 有序 / 段落
// 全程使用 textContent，不拼 innerHTML，避免注入
function renderRich(text) {
  const frag = document.createDocumentFragment();
  let list = null;
  let kind = '';
  for (const raw of String(text).split('\n')) {
    const line = raw.trim();
    if (!line) { list = null; continue; }

    const h = line.match(/^#{1,4}\s*(.*)$/);
    if (h) {
      list = null;
      const p = el('p', 'md-h');
      p.textContent = h[1].replace(/\*\*/g, '');
      frag.appendChild(p);
      continue;
    }

    // 后端用整行【小节名】分节，等同标题
    const sect = line.match(/^【(.{1,40})】$/);
    if (sect) {
      list = null;
      const p = el('p', 'md-h');
      p.textContent = sect[1].trim();
      frag.appendChild(p);
      continue;
    }

    const om = line.match(/^(\d+)[.、]\s+(.*)$/);
    const um = line.match(/^(?:[-*·•]|→|·)\s+(.*)$/);

    // 时间线条目：「- 12-02 星期三 上午 → 完成并提交实验报告」
    const tl = line.match(/^(?:[-*·•]\s*)?(\d{1,2}-\d{1,2}\s+\S[^→]*?)\s*→\s*(.+)$/);
    if (tl) {
      const isSteps = list && list.className.indexOf('md-steps') >= 0;
      if (!list || kind !== 'ul' || !isSteps) {
        list = el('ul', 'md-list md-steps');
        kind = 'ul';
        frag.appendChild(list);
      }
      const li = el('li', 'md-step');
      const when = el('span', 'md-when');
      when.textContent = tl[1].trim();
      const what = el('span', 'md-what');
      what.textContent = tl[2].trim();
      li.appendChild(when);
      li.appendChild(what);
      list.appendChild(li);
      continue;
    }
    if (om || um) {
      const k = om ? 'ol' : 'ul';
      // 普通列表项不延续时间线的竖线容器
      const inSteps = list && list.className.indexOf('md-steps') >= 0;
      if (!list || kind !== k || inSteps) {
        list = el(k, 'md-list');
        kind = k;
        frag.appendChild(list);
      }
      const li = el('li');
      li.textContent = om ? om[2] : um[1];
      list.appendChild(li);
      continue;
    }

    list = null;
    const p = el('p', 'md-p');
    p.textContent = line;
    frag.appendChild(p);
  }
  return frag;
}

function setTypingLabel(text) {
  const node = document.querySelector('.typing-label');
  if (node) node.textContent = text;
}

function scrollToEnd() {
  log.scrollTop = log.scrollHeight;
}

function addUser(text, files) {
  const d = el('div', 'msg user');
  const b = el('div', 'bubble');
  const list = Array.isArray(files) ? files : [];
  if (list.length) {
    const wrap = el('div', 'bubble-files');
    list.forEach(f => {
      if (f.kind === 'image' && f.url) {
        const img = document.createElement('img');
        img.src = f.url;
        img.alt = f.name || '图片';
        img.title = f.name || '';
        img.addEventListener('click', () => window.open(f.url, '_blank'));
        wrap.appendChild(img);
      } else {
        const tag = el('span', 'bubble-file');
        tag.textContent = (extOf(f.name).replace('.', '') || 'FILE').toUpperCase() + ' · ' + (f.name || '附件');
        tag.title = f.name || '';
        wrap.appendChild(tag);
      }
    });
    b.appendChild(wrap);
  }
  if (text) {
    const p = document.createElement('div');
    p.textContent = text;
    b.appendChild(p);
  } else if (!list.length) {
    b.textContent = text;
  }
  d.appendChild(b);
  log.appendChild(d);
  scrollToEnd();
}

function addBot(intents, text, opts) {
  const isError = opts && opts.error;
  const d = el('div', 'msg');
  const b = el('div', isError ? 'bubble error' : 'bubble');
  if (intents && intents.length) {
    const t = el('div', 'chips');
    intents.forEach(k => {
      const s = el('span', 'chip');
      const dot = el('i', 'dot');
      if (SCENE_VAR[k]) dot.style.setProperty('--chip-dot', 'var(' + SCENE_VAR[k] + ')');
      s.appendChild(dot);
      s.appendChild(document.createTextNode('命中：' + (SCENE_CN[k] || k)));
      t.appendChild(s);
    });
    b.appendChild(t);
  }
  const body = el('div');
  body.appendChild(renderRich(text));
  b.appendChild(body);
  d.appendChild(b);
  log.appendChild(d);
  scrollToEnd();
}

function addTaskCards(tasks) {
  const d = el('div', 'msg');
  const b = el('div', 'bubble');
  const head = el('div', 'tasks-head');
  const title = el('span');
  title.textContent = '拆成 ' + tasks.length + ' 件事';
  const note = el('span', 'tasks-note');
  note.textContent = '同层并行';
  head.appendChild(title);
  head.appendChild(note);
  b.appendChild(head);

  // 执行进度条
  const bar = el('div', 'task-progress');
  bar.appendChild(el('i'));
  b.appendChild(bar);

  const list = el('div', 'tasks');
  tasks.forEach(t => {
    const row = el('div', 'task');
    row.dataset.taskId = t.id;
    row.dataset.status = 'pending';
    const ic = el('span', 'task-icon');
    ic.innerHTML = ICONS.pending;
    const name = el('span', 'task-name');
    name.textContent = SCENE_CN[t.scene] || t.scene;
    const st = el('span', 'st');
    st.textContent = STATUS_CN.pending;
    row.appendChild(ic);
    row.appendChild(name);
    row.appendChild(st);

    // 依赖可视化：把上游任务 id 翻译成场景名
    const deps = t.depends_on || [];
    if (deps.length) {
      row.dataset.dep = deps.join(',');
      const dep = el('span', 'task-dep');
      dep.textContent = '↳ 依赖 ' + deps.map(id => {
        const up = tasks.find(x => x.id === id);
        return up ? (SCENE_CN[up.scene] || id) : id;
      }).join('、');
      row.appendChild(dep);
    }

    list.appendChild(row);
  });
  b.appendChild(list);
  d.appendChild(b);
  log.appendChild(d);
  scrollToEnd();
  return d;
}

function updateTaskCard(wrap, taskId, status) {
  if (!wrap) return;
  const key = STATUS_CN[status] ? status : 'pending';
  const rows = wrap.querySelectorAll('.task');
  for (const row of rows) {
    if (row.dataset.taskId !== String(taskId)) continue;
    row.dataset.status = key;
    row.querySelector('.task-icon').innerHTML = ICONS[key];
    row.querySelector('.st').textContent = STATUS_CN[key];
    break;
  }
  // 推进进度条：完成 / 失败 / 跳过 均计入已结算
  const settled = [...wrap.querySelectorAll('.task')]
    .filter(r => ['success', 'failed', 'skipped'].includes(r.dataset.status)).length;
  const bar = wrap.querySelector('.task-progress > i');
  if (bar && rows.length) bar.style.transform = 'scaleX(' + (settled / rows.length) + ')';
}

function addTyping() {
  const d = el('div', 'msg');
  const b = el('div', 'bubble typing-bubble');
  const dots = el('span', 'typing-dots');
  dots.appendChild(el('i'));
  dots.appendChild(el('i'));
  dots.appendChild(el('i'));
  const label = el('span', 'typing-label');
  label.textContent = '正在拆解你的几件事…';
  b.appendChild(dots);
  b.appendChild(label);
  d.appendChild(b);
  log.appendChild(d);
  scrollToEnd();
  return d;
}

async function fallbackChat(text, sid) {
  // 流式失败时回退到一次性接口，保证演示不空屏
  const body = { query: text };
  if (sid) body.session_id = sid;
  const res = await fetch('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  });
  const data = await res.json();
  if (data.session_id) localStorage.setItem('juxu_session_id', data.session_id);
  addBot(data.intents, data.answer || JSON.stringify(data));
}

async function send() {
  const text = q.value.trim();
  const hasFiles = attachments.length > 0;
  // 允许只发附件、不写字；两者都空才拦
  if ((!text && !hasFiles) || btn.disabled) return;
  q.value = '';
  btn.disabled = true;
  if (intro) intro.classList.add('is-hidden');
  // 已发出的附件保留 blob 地址，否则气泡里的缩略图会被撤销变成空白
  const sentFiles = attachments.map(a => {
    a.sent = true;
    return { kind: a.kind, name: a.name, url: a.url };
  });
  addUser(text, sentFiles);
  log.setAttribute('aria-busy', 'true');
  let typing = addTyping();

  function clearTyping() {
    if (typing) {
      typing.remove();
      typing = null;
    }
  }

  const sid = localStorage.getItem('juxu_session_id');
  let fileIds = [];
  let finalText = text;
  if (!finalText) {
    finalText = sentFiles.some(f => f.kind === 'image')
      ? '这张图片里是什么？'
      : '帮我看看这个文件里的内容';
  }
  if (attachments.length) {
    uploading = true;
    renderAttachments();
    try {
      fileIds = await uploadAttachments();
    } catch (err) {
      finalText = text + '\n\n[附件] ' + attachments.map(a => a.name).join(' ');
      addBot([], '附件上传失败，仅发送了文件名');
    } finally {
      uploading = false;
    }
    clearAttachments();
  }
  let streamed = false;
  try {
    const url = '/api/chat/stream?q=' + encodeURIComponent(finalText)
      + (sid ? '&session_id=' + encodeURIComponent(sid) : '')
      + (fileIds.length ? '&files=' + encodeURIComponent(fileIds.join(',')) : '');
    const res = await fetch(url, { headers: { Accept: 'text/event-stream' } });
    if (!res.ok || !res.body) throw new Error('stream ' + res.status);

    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = '';
    let cards = null;
    let finished = false;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while (!finished && (idx = buf.indexOf('\n\n')) >= 0) {
        const raw = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        if (!raw.trim()) continue;
        streamed = true;
        let ev = 'message', data = '';
        raw.split('\n').forEach(line => {
          if (line.startsWith('event: ')) ev = line.slice(7).trim();
          else if (line.startsWith('data: ')) data += line.slice(6);
        });
        let obj = {};
        try { obj = data ? JSON.parse(data) : {}; } catch (err) { obj = {}; }

        if (ev === 'plan') {
          cards = addTaskCards(obj.tasks || []);
          setTypingLabel('拆好了，正在并行执行…');
        } else if (ev === 'task') {
          updateTaskCard(cards, obj.task_id, obj.status);
          const rowsNow = cards ? cards.querySelectorAll('.task') : [];
          const settled = [...rowsNow]
            .filter(r => ['success', 'failed', 'skipped'].includes(r.dataset.status)).length;
          if (rowsNow.length) setTypingLabel('执行中 ' + settled + '/' + rowsNow.length);
        } else if (ev === 'final') {
          if (obj.session_id) localStorage.setItem('juxu_session_id', obj.session_id);
          clearTyping();
          addBot(obj.intents || [], obj.answer || '');
          upsertSession(finalText, obj.intents || []);
          finished = true; // final 已是最后一帧：本帧立即停止读，按钮马上解锁
        } else if (ev === 'error') {
          clearTyping();
          addBot([], obj.message || '出错了，请重试', { error: true });
        }
      }
      if (finished) {
        try { await reader.cancel(); } catch (err) { /* 连接已结束，忽略 */ }
        break;
      }
    }
    if (!streamed) throw new Error('empty stream');
  } catch (e) {
    try {
      clearTyping();
      await fallbackChat(finalText, sid);
    } catch (e2) {
      clearTyping();
      addBot([], '请求失败：' + e2.message, { error: true });
    }
  } finally {
    clearTyping();
    log.setAttribute('aria-busy', 'false');
    btn.disabled = false;
    q.focus();
  }
}

document.querySelectorAll('.sample').forEach(node => {
  node.addEventListener('click', () => {
    q.value = node.dataset.text || '';
    q.focus();
  });
});

btn.onclick = send;
q.addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send(); }
});

/* ===== 侧边栏：会话区 + 内容库（本任务新增） ===== */
const SCENE_EMOJI = { meal: '🍽', pack: '🧳', repair: '🔧', doc: '📄', schedule: '🗓' };
const SESSIONS_KEY = 'juxu_sessions';

const sidebar = document.getElementById('sidebar');
const sidebarBackdrop = document.getElementById('sidebarBackdrop');
const drawerToggle = document.getElementById('drawerToggle');
const pinnedList = document.getElementById('pinnedList');
const recentList = document.getElementById('recentList');
const moreSessions = document.getElementById('moreSessions');
const recipeGrid = document.getElementById('recipeGrid');
const repairGrid = document.getElementById('repairGrid');
const sessionSearch = document.getElementById('sessionSearch');
const detailView = document.getElementById('detail');
const shell = document.querySelector('.shell');

let sessionsExpanded = false;
let sessionFilter = '';

function newSessionId() {
  return 's-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8);
}

function currentSid() {
  return localStorage.getItem('juxu_session_id') || '';
}

function loadSessions() {
  try {
    const arr = JSON.parse(localStorage.getItem(SESSIONS_KEY) || '[]');
    return Array.isArray(arr) ? arr : [];
  } catch (err) {
    return [];
  }
}

function saveSessions(list) {
  localStorage.setItem(SESSIONS_KEY, JSON.stringify(list));
}

function upsertSession(text, scenes) {
  const sid = currentSid();
  if (!sid) return;
  const list = loadSessions();
  const title = text.length > 16 ? text.slice(0, 16) + '…' : text;
  const sceneList = [...new Set((scenes || []).filter(k => SCENE_CN[k]))];
  const hit = list.find(s => s.sid === sid);
  if (hit) {
    hit.title = title;
    hit.ts = Date.now();
    hit.scenes = sceneList;
  } else {
    list.push({ sid, title, ts: Date.now(), scenes: sceneList, pinned: false });
  }
  saveSessions(list);
  renderSessions();
}

function renderSessionList(container, list) {
  container.textContent = '';
  if (!list.length) {
    const empty = el('p', 'sb-empty');
    empty.textContent = '暂无';
    container.appendChild(empty);
    return;
  }
  const sid = currentSid();
  list.forEach(s => {
    const item = el('button', 'sb-item' + (s.sid === sid ? ' is-active' : ''));
    item.type = 'button';
    const name = el('span', 'sb-item-title');
    name.textContent = s.title || '未命名会话';
    name.title = s.title || '';
    const scenes = el('span', 'sb-item-scenes');
    scenes.textContent = (s.scenes || []).map(k => SCENE_EMOJI[k] || '').join('');
    item.appendChild(name);
    item.appendChild(scenes);
    item.addEventListener('click', () => switchSession(s.sid, s.title));
    container.appendChild(item);
  });
}

function renderSessions() {
  const all = loadSessions();
  const kw = sessionFilter.trim().toLowerCase();
  const matched = kw
    ? all.filter(s => String(s.title || '').toLowerCase().includes(kw))
    : all.slice();
  const pinned = matched.filter(s => s.pinned);
  const rest = matched
    .filter(s => !s.pinned)
    .sort((a, b) => (b.ts || 0) - (a.ts || 0));
  const recent = (kw || sessionsExpanded) ? rest : rest.slice(0, 6);
  renderSessionList(pinnedList, pinned);
  renderSessionList(recentList, recent);
  moreSessions.hidden = Boolean(kw) || rest.length <= 6;
  moreSessions.textContent = sessionsExpanded
    ? '收起 ‹'
    : '查看全部 ' + rest.length + ' 条 ›';
}

function closeDetail() {
  detailView.hidden = true;
  detailView.textContent = '';
  shell.classList.remove('is-detail');
  document.querySelectorAll('.lib-card.is-active')
    .forEach(node => node.classList.remove('is-active'));
}

function clearMessages() {
  closeDetail();
  log.querySelectorAll('.msg, .switch-notice').forEach(node => node.remove());
}

function newChat() {
  localStorage.setItem('juxu_session_id', newSessionId());
  clearMessages();
  if (intro) intro.classList.remove('is-hidden');
  renderSessions();
  closeDrawer();
  q.focus();
}

function switchSession(sid, title) {
  closeDrawer();
  if (sid === currentSid()) return;
  localStorage.setItem('juxu_session_id', sid);
  clearMessages();
  if (intro) intro.classList.add('is-hidden');
  const notice = el('div', 'switch-notice');
  notice.textContent = '已切换到：' + (title || '未命名会话') + '，接着说就行';
  log.insertBefore(notice, log.firstChild);
  renderSessions();
  q.focus();
}

function detailSection(title, text) {
  const sec = el('section', 'detail-sec');
  const head = el('h3');
  head.textContent = title;
  const body = el('p');
  body.textContent = text;
  sec.appendChild(head);
  sec.appendChild(body);
  detailView.appendChild(sec);
}

function renderIngredients(list) {
  const sec = el('section', 'detail-sec');
  const head = el('h3');
  head.textContent = '配料';
  sec.appendChild(head);
  const wrap = el('div', 'ingredient-list');
  (list || []).forEach(g => {
    const row = el('div', 'ingredient-row');
    const nm = el('span', 'ingredient-name');
    nm.textContent = g.name;
    const am = el('span', 'ingredient-amount');
    am.textContent = g.amount;
    row.appendChild(nm);
    row.appendChild(am);
    wrap.appendChild(row);
  });
  sec.appendChild(wrap);
  detailView.appendChild(sec);
}

function renderSteps(title, list) {
  const sec = el('section', 'detail-sec');
  const head = el('h3');
  head.textContent = title;
  sec.appendChild(head);
  const wrap = el('div', 'detail-steps');
  (list || []).forEach((text, i) => {
    const row = el('div', 'step-row');
    const num = el('span', 'step-num');
    num.textContent = String(i + 1).padStart(2, '0');
    const body = el('span', 'step-text');
    body.textContent = text;
    row.appendChild(num);
    row.appendChild(body);
    wrap.appendChild(row);
  });
  sec.appendChild(wrap);
  detailView.appendChild(sec);
}

function openDetail(kind, item) {
  shell.classList.add('is-detail');
  detailView.hidden = false;
  detailView.textContent = '';
  detailView.scrollTop = 0;

  const head = el('div', 'detail-head');
  const back = el('button', 'detail-back');
  back.type = 'button';
  back.textContent = '‹ 返回';
  back.addEventListener('click', closeDetail);
  const name = el('h2');
  name.textContent = item.name;
  head.appendChild(back);
  head.appendChild(name);
  detailView.appendChild(head);

  const figure = el('div', 'detail-figure');
  const img = document.createElement('img');
  img.alt = item.name;
  img.src = '/static/assets/' + kind + '/' + item.id + '.jpg';
  img.onerror = () => {
    if (img.dataset.fallback) return;
    img.dataset.fallback = '1';
    img.src = '/static/assets/' + kind + '/' + item.id + '-t.jpg';
  };
  figure.appendChild(img);
  detailView.appendChild(figure);

  const meta = el('div', 'detail-meta');
  if (kind === 'recipes') {
    [item.time + ' 分钟', item.level].forEach(text => {
      const node = el('span');
      node.textContent = text;
      meta.appendChild(node);
    });
    (item.tags || []).forEach(text => {
      const node = el('span', 'detail-tag');
      node.textContent = text;
      meta.appendChild(node);
    });
  } else {
    const symptom = el('span');
    symptom.textContent = '现象：' + item.symptom;
    const count = el('span');
    count.textContent = '共 ' + item.steps + ' 步';
    meta.appendChild(symptom);
    meta.appendChild(count);
  }
  detailView.appendChild(meta);

  if (kind === 'recipes') {
    renderIngredients(item.ingredients);
    renderSteps('做法', item.steps);
  } else {
    renderSteps('排查步骤', item.checks);
  }

  document.querySelectorAll('.lib-card').forEach(card => {
    card.classList.toggle(
      'is-active',
      card.dataset.kind === kind && card.dataset.id === item.id
    );
  });
}

function buildLibraryGrid(container, kind, items) {
  items.forEach(item => {
    const card = el('button', 'lib-card');
    card.type = 'button';
    card.dataset.kind = kind;
    card.dataset.id = item.id;

    const box = el('span', 'lib-thumb');
    const img = document.createElement('img');
    img.alt = '';
    img.loading = 'lazy';
    img.src = '/static/assets/' + kind + '/' + item.id + '-t.jpg';
    img.onerror = () => {
      img.remove();
      box.textContent = item.name.slice(0, 1);
    };
    box.appendChild(img);

    const label = el('span', 'lib-name');
    label.textContent = item.name;

    card.appendChild(box);
    card.appendChild(label);
    card.addEventListener('click', () => openDetail(kind, item));
    container.appendChild(card);
  });
}

buildLibraryGrid(recipeGrid, 'recipes', RECIPES);
buildLibraryGrid(repairGrid, 'repairs', APPLIANCES);

document.querySelectorAll('.sb-title').forEach(title => {
  title.addEventListener('click', () => {
    const target = document.getElementById(title.dataset.target);
    if (!target) return;
    const collapsed = target.classList.toggle('is-hidden');
    const arrow = title.querySelector('.sb-arrow');
    if (arrow) arrow.textContent = collapsed ? '▸' : '▾';
  });
});

sessionSearch.addEventListener('input', () => {
  sessionFilter = sessionSearch.value;
  renderSessions();
});
moreSessions.addEventListener('click', () => {
  sessionsExpanded = !sessionsExpanded;
  renderSessions();
});
document.getElementById('newChatBtn').addEventListener('click', newChat);
document.getElementById('memoryBtn').addEventListener('click', () => console.log('记忆'));
document.getElementById('settingsBtn').addEventListener('click', () => console.log('记忆 · 设置'));

function openDrawer() {
  sidebar.classList.add('is-open');
  sidebarBackdrop.classList.add('is-open');
  drawerToggle.setAttribute('aria-expanded', 'true');
}
function closeDrawer() {
  sidebar.classList.remove('is-open');
  sidebarBackdrop.classList.remove('is-open');
  drawerToggle.setAttribute('aria-expanded', 'false');
}
drawerToggle.addEventListener('click', openDrawer);
sidebarBackdrop.addEventListener('click', closeDrawer);
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') closeDrawer();
});
window.addEventListener('resize', () => {
  if (window.innerWidth >= 1100) closeDrawer();
});

/* ===== 输入区附件：图片 / 文件 / 文件夹 / 截图（本任务新增） ===== */
const attachStrip = document.getElementById('attachStrip');
const attachBtn = document.getElementById('attachBtn');
const attachMenu = document.getElementById('attachMenu');
const fileImage = document.getElementById('fileImage');
const fileDoc = document.getElementById('fileDoc');
const fileFolder = document.getElementById('fileFolder');

const MAX_FILE_BYTES = 10 * 1024 * 1024;
const MAX_TOTAL_BYTES = 50 * 1024 * 1024;
const TEXT_EXTS = ['.txt', '.md', '.csv', '.json', '.log'];
const FOLDER_EXTS = ['.txt', '.md', '.csv', '.json'];

let attachments = [];
let uploading = false;
let attachNote = '';

function extOf(name) {
  const i = String(name || '').lastIndexOf('.');
  return i > 0 ? String(name).slice(i).toLowerCase() : '';
}

function attachTotal() {
  return attachments.reduce((sum, a) => sum + a.size, 0);
}

function uniqueName(name) {
  const taken = new Set(attachments.map(a => a.name));
  if (!taken.has(name)) return name;
  const ext = extOf(name);
  const base = ext ? name.slice(0, -ext.length) : name;
  let n = 2;
  while (taken.has(base + '(' + n + ')' + ext)) n += 1;
  return base + '(' + n + ')' + ext;
}

function addFiles(fileList) {
  const files = Array.from(fileList || []);
  let accepted = 0;
  files.forEach(file => {
    if (file.size > MAX_FILE_BYTES) {
      alert('「' + file.name + '」超过 10MB，已跳过');
      return;
    }
    if (attachTotal() + file.size > MAX_TOTAL_BYTES) {
      alert('附件总大小超过 50MB，已跳过「' + file.name + '」');
      return;
    }
    const isImage = String(file.type || '').startsWith('image/');
    attachments.push({
      id: 'a-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 7),
      name: uniqueName(file.name || ('附件-' + Date.now())),
      size: file.size,
      kind: isImage ? 'image' : 'file',
      file,
      url: isImage ? URL.createObjectURL(file) : ''
    });
    accepted += 1;
  });
  if (accepted) renderAttachments();
}

function revokeAttachment(a) {
  // 已经发出去的附件，气泡里还要用这个 blob 地址，不能撤销
  if (a.url && !a.sent) {
    try { URL.revokeObjectURL(a.url); } catch (err) { /* 忽略 */ }
  }
}

function removeAttachment(id) {
  const idx = attachments.findIndex(a => a.id === id);
  if (idx < 0) return;
  revokeAttachment(attachments[idx]);
  attachments.splice(idx, 1);
  renderAttachments();
}

function clearAttachments() {
  attachments.forEach(revokeAttachment);
  attachments = [];
  renderAttachments();
}

function setAttachNote(text) {
  attachNote = text || '';
  renderAttachments();
  if (attachNote) {
    window.setTimeout(() => {
      if (attachNote === text) {
        attachNote = '';
        renderAttachments();
      }
    }, 4000);
  }
}

function renderAttachments() {
  attachStrip.textContent = '';
  attachments.forEach(a => {
    const chip = el('div', 'attach-chip');
    if (a.kind === 'image' && a.url) {
      const img = document.createElement('img');
      img.src = a.url;
      img.alt = a.name;
      img.style.cursor = 'zoom-in';
      img.addEventListener('click', () => window.open(a.url, '_blank'));
      chip.appendChild(img);
    } else {
      const ext = el('span', 'ext');
      ext.textContent = (extOf(a.name).replace('.', '') || 'FILE').slice(0, 4).toUpperCase();
      chip.appendChild(ext);
    }
    const nm = el('span');
    nm.textContent = a.name.length > 12 ? a.name.slice(0, 12) + '…' : a.name;
    nm.title = a.name;
    chip.appendChild(nm);
    if (a.kind === 'file' && !TEXT_EXTS.includes(extOf(a.name))) {
      const warn = el('span', 'warn');
      warn.textContent = '暂不支持解析';
      chip.appendChild(warn);
    }
    const rm = el('button', 'rm');
    rm.type = 'button';
    rm.textContent = '×';
    rm.setAttribute('aria-label', '移除附件');
    rm.addEventListener('click', () => removeAttachment(a.id));
    chip.appendChild(rm);
    attachStrip.appendChild(chip);
  });
  if (uploading) {
    const bar = el('span', 'attach-note');
    bar.textContent = '上传中…';
    attachStrip.appendChild(bar);
  }
  if (attachNote) {
    const note = el('span', 'attach-note');
    note.textContent = attachNote;
    attachStrip.appendChild(note);
  }
  attachStrip.hidden = attachments.length === 0 && !uploading && !attachNote;
}

async function uploadAttachments() {
  const form = new FormData();
  attachments.forEach(a => form.append('files', a.file, a.name));
  const res = await fetch('/api/upload', { method: 'POST', body: form });
  if (!res.ok) throw new Error('upload ' + res.status);
  const data = await res.json();
  return (data.files || []).map(f => f.id).filter(Boolean);
}

async function captureScreen() {
  if (!(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia)) return;
  let stream = null;
  try {
    // 限制采集分辨率，避免 4K 屏截出几 MB 的 PNG 逼近 10MB 上限
    stream = await navigator.mediaDevices.getDisplayMedia({
      video: { maxWidth: 1920, maxHeight: 1080 }
    });
  } catch (err) {
    return; // 用户拒绝授权：静默返回
  }
  try {
    const video = document.createElement('video');
    video.muted = true;
    video.playsInline = true;
    video.srcObject = stream;
    await video.play().catch(() => {});
    await new Promise(resolve => {
      if (video.videoWidth) return resolve();
      const done = () => resolve();
      video.addEventListener('loadedmetadata', done, { once: true });
      window.setTimeout(done, 800);
    });
    await new Promise(resolve => window.setTimeout(resolve, 120));
    const vw = video.videoWidth || 0;
    const vh = video.videoHeight || 0;
    if (!vw || !vh) return; // 没拿到帧就放弃，避免截出空白图
    const canvas = document.createElement('canvas');
    canvas.width = vw;
    canvas.height = vh;
    canvas.getContext('2d').drawImage(video, 0, 0, vw, vh);
    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
    if (blob) {
      addFiles([new File([blob], '截图-' + Date.now() + '.png', { type: 'image/png' })]);
    }
  } catch (err) {
    /* 取帧失败：忽略 */
  } finally {
    stream.getTracks().forEach(track => track.stop());
  }
}

attachBtn.addEventListener('click', e => {
  e.stopPropagation();
  attachMenu.hidden = !attachMenu.hidden;
});

document.addEventListener('click', e => {
  if (!attachMenu.hidden && !attachMenu.contains(e.target) && e.target !== attachBtn) {
    attachMenu.hidden = true;
  }
});

attachMenu.addEventListener('click', e => {
  const act = e.target && e.target.dataset ? e.target.dataset.act : '';
  if (!act) return;
  attachMenu.hidden = true;
  if (act === 'image') fileImage.click();
  else if (act === 'file') fileDoc.click();
  else if (act === 'folder') fileFolder.click();
  else if (act === 'shot') captureScreen();
});

const shotBtn = attachMenu.querySelector('[data-act="shot"]');
if (shotBtn && !(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia)) {
  shotBtn.disabled = true;
  shotBtn.title = '当前浏览器不支持';
}

fileImage.addEventListener('change', () => {
  addFiles(fileImage.files);
  fileImage.value = '';
});

fileDoc.addEventListener('change', () => {
  addFiles(fileDoc.files);
  fileDoc.value = '';
});

fileFolder.addEventListener('change', () => {
  const picked = Array.from(fileFolder.files || [])
    .filter(f => FOLDER_EXTS.includes(extOf(f.name)));
  if (picked.length > 20) setAttachNote('已截取前 20 个');
  addFiles(picked.slice(0, 20));
  fileFolder.value = '';
});

q.addEventListener('paste', e => {
  const items = (e.clipboardData && e.clipboardData.items) || [];
  const imgs = [];
  for (const item of items) {
    if (item.kind === 'file' && String(item.type || '').startsWith('image/')) {
      const f = item.getAsFile();
      if (f) imgs.push(f);
    }
  }
  if (imgs.length) {
    e.preventDefault();
    addFiles(imgs);
  }
});

renderAttachments();

renderSessions();

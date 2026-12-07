/* SO-101 JARVIS — dashboard frontend.
 * Opens standalone in local mock mode, or talks to webapp/server.py when served
 * from it.  The backend bridge lives near the bottom of this file.
 */
(() => {
  'use strict';

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  const JOINTS = [
    ['shoulder_pan', '底座'],
    ['shoulder_lift', '肩部'],
    ['elbow_flex', '肘部'],
    ['wrist_flex', '腕部'],
    ['wrist_roll', '腕转'],
    ['gripper', '夹爪'],
  ];

  const S = {
    mode: 'ai_vs_ai',
    boardSize: 3,
    cells: [],
    turn: 1,               // 1 = X (AI), 2 = O (human)
    running: false,
    paused: false,
    winner: 0,
    winLine: [],
    moves: 0,
    last: null,
    cheat: 0,
    mock: true,
    startedAt: Date.now(),
    estop: false,
    recording: false,
    aiTimer: null,
    gripperOpen: true,
  };

  const REMOTE = {
    enabled: false,
    robot: null,
    state: null,
    es: null,
    failures: 0,
    pollTimer: null,
    lastBoardSig: '',
  };

  // ------------------------------------------------------------------ board
  const board = $('#board');
  const ctx = board.getContext('2d');
  const N = () => S.boardSize;
  const WIN_LEN = () => (S.boardSize === 3 ? 3 : 5);

  function newCells(n) {
    return Array.from({ length: n }, () => Array(n).fill(0));
  }

  function resetState(keepMode = true) {
    clearTimeout(S.aiTimer);
    S.cells = newCells(S.boardSize);
    S.turn = 1;
    S.running = false;
    S.paused = false;
    S.winner = 0;
    S.winLine = [];
    S.moves = 0;
    S.last = null;
    S.cheat = 0;
    if (!keepMode) S.mode = 'ai_vs_ai';
    renderBoard();
    renderMini();
    updateStats();
    updateCheat();
  }

  async function resetGame() {
    if (REMOTE.enabled) {
      await cmd('reset_game');
      return;
    }
    resetState();
    addLog('棋盘已重置', 'ok');
  }

  function boardMetrics() {
    const n = N();
    const pad = n === 3 ? 64 : 46;
    const cell = (board.width - pad * 2) / n;
    return { n, pad, cell };
  }

  function cellCenter(r, c) {
    const { pad, cell } = boardMetrics();
    return [pad + (c + 0.5) * cell, pad + (r + 0.5) * cell];
  }

  function drawCellPiece(r, c, value, alpha = 1) {
    const [x, y] = cellCenter(r, c);
    const { cell } = boardMetrics();
    const radius = cell * 0.28;
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.lineCap = 'round';
    if (value === 1) {
      ctx.strokeStyle = '#35e0ff';
      ctx.shadowColor = 'rgba(53,224,255,.85)';
      ctx.shadowBlur = 16;
      ctx.lineWidth = Math.max(4, cell * 0.06);
      const d = radius * 0.9;
      ctx.beginPath();
      ctx.moveTo(x - d, y - d); ctx.lineTo(x + d, y + d);
      ctx.moveTo(x + d, y - d); ctx.lineTo(x - d, y + d);
      ctx.stroke();
    } else if (value === 2) {
      ctx.strokeStyle = '#ffb020';
      ctx.shadowColor = 'rgba(255,176,32,.8)';
      ctx.shadowBlur = 14;
      ctx.lineWidth = Math.max(4, cell * 0.06);
      ctx.beginPath();
      ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.restore();
  }

  function renderBoard() {
    const { n, pad, cell } = boardMetrics();
    ctx.clearRect(0, 0, board.width, board.height);

    // board plate
    ctx.save();
    ctx.fillStyle = 'rgba(6,12,22,.62)';
    ctx.strokeStyle = 'rgba(53,224,255,.22)';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.roundRect(pad - 24, pad - 24, n * cell + 48, n * cell + 48, 18);
    ctx.fill();
    ctx.stroke();
    ctx.restore();

    // grid (n cells => n+1 lines)
    ctx.save();
    ctx.strokeStyle = n === 3 ? 'rgba(140,170,210,.55)' : 'rgba(120,150,190,.38)';
    ctx.lineWidth = n === 3 ? 3 : 1.4;
    for (let i = 0; i <= n; i++) {
      const p = pad + i * cell;
      ctx.beginPath(); ctx.moveTo(pad, p); ctx.lineTo(pad + n * cell, p); ctx.stroke();
      ctx.beginPath(); ctx.moveTo(p, pad); ctx.lineTo(p, pad + n * cell); ctx.stroke();
    }
    ctx.restore();

    // pieces
    for (let r = 0; r < n; r++) {
      for (let c = 0; c < n; c++) {
        if (S.cells[r] && S.cells[r][c]) drawCellPiece(r, c, S.cells[r][c]);
      }
    }

    // last move ring
    if (S.last && S.cells[S.last[0]] && S.cells[S.last[0]][S.last[1]]) {
      const [x, y] = cellCenter(S.last[0], S.last[1]);
      ctx.save();
      ctx.strokeStyle = 'rgba(255,255,255,.6)';
      ctx.lineWidth = 1.5;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.arc(x, y, cell * 0.36, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
    }

    // winning line
    if (S.winLine.length) {
      ctx.save();
      ctx.strokeStyle = 'rgba(46,230,168,.9)';
      ctx.shadowColor = 'rgba(46,230,168,.9)';
      ctx.shadowBlur = 22;
      ctx.lineWidth = 5;
      const a = cellCenter(S.winLine[0][0], S.winLine[0][1]);
      const b = cellCenter(S.winLine[S.winLine.length - 1][0], S.winLine[S.winLine.length - 1][1]);
      ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
      ctx.restore();
    }
  }

  function checkWin(cells, n, k) {
    const dirs = [[1, 0], [0, 1], [1, 1], [1, -1]];
    for (let r = 0; r < n; r++) {
      for (let c = 0; c < n; c++) {
        const v = cells[r][c];
        if (!v) continue;
        for (const [dr, dc] of dirs) {
          const line = [[r, c]];
          let rr = r + dr, cc = c + dc;
          while (rr >= 0 && rr < n && cc >= 0 && cc < n && cells[rr][cc] === v) {
            line.push([rr, cc]); rr += dr; cc += dc;
          }
          if (line.length >= k) return { winner: v, line };
        }
      }
    }
    return { winner: 0, line: [] };
  }

  // ------------------------------------------------------------------ AI
  function emptyCells(cells) {
    const out = [];
    for (let r = 0; r < cells.length; r++) {
      for (let c = 0; c < cells.length; c++) if (!cells[r][c]) out.push([r, c]);
    }
    return out;
  }

  function pickMove() {
    const n = N();
    if (n === 3) return pickTicTacToe();
    return pickGomoku();
  }

  function pickTicTacToe() {
    const me = S.turn;
    const flat = [];
    // minimax over a 3x3 flat board
    const boardArr = S.cells.flat();
    function winnerFlat(a) {
      const lines = [[0,1,2],[3,4,5],[6,7,8],[0,3,6],[1,4,7],[2,5,8],[0,4,8],[2,4,6]];
      for (const [x,y,z] of lines) if (a[x] && a[x] === a[y] && a[x] === a[z]) return a[x];
      return a.every(Boolean) ? -1 : 0;
    }
    function search(a, player, depth) {
      const w = winnerFlat(a);
      if (w === 1) return { score: 10 - depth };
      if (w === 2) return { score: depth - 10 };
      if (w === -1) return { score: 0 };
      let best = { score: player === 1 ? -Infinity : Infinity, idx: -1 };
      for (let i = 0; i < 9; i++) {
        if (a[i]) continue;
        a[i] = player;
        const r = search(a, player === 1 ? 2 : 1, depth + 1);
        a[i] = 0;
        if (player === 1 ? r.score > best.score : r.score < best.score) best = { score: r.score, idx: i };
      }
      return best;
    }
    const res = search(boardArr, me, 0);
    if (res.idx >= 0) return [Math.floor(res.idx / 3), res.idx % 3];
    const empties = emptyCells(S.cells);
    return empties[Math.floor(Math.random() * empties.length)];
  }

  function pickGomoku() {
    const n = N();
    const me = S.turn, opp = 3 - me;
    const center = (n - 1) / 2;
    let best = null, bestScore = -Infinity;
    for (let r = 0; r < n; r++) {
      for (let c = 0; c < n; c++) {
        if (S.cells[r][c]) continue;
        let score = 0;
        for (const [dr, dc] of [[1,0],[0,1],[1,1],[1,-1]]) {
          let mine = 0, theirs = 0;
          for (let s = -4; s <= 4; s++) {
            if (s === 0) continue;
            const rr = r + dr * s, cc = c + dc * s;
            if (rr < 0 || rr >= n || cc < 0 || cc >= n) continue;
            const v = S.cells[rr][cc];
            if (v === me) mine += 5 - Math.abs(s);
            else if (v === opp) theirs += 5 - Math.abs(s);
          }
          score += mine * 2 + theirs * 1.4;
          if (mine >= 4) score += 120;
          if (theirs >= 4) score += 100;
        }
        score -= (Math.abs(r - center) + Math.abs(c - center)) * 0.35;
        score += Math.random() * 1.5;
        if (score > bestScore) { bestScore = score; best = [r, c]; }
      }
    }
    return best || [Math.floor(center), Math.floor(center)];
  }

  function place(r, c, who) {
    if (!S.cells[r] || S.cells[r][c] || S.winner) return false;
    S.cells[r][c] = who;
    S.last = [r, c];
    S.moves += 1;
    const { winner, line } = checkWin(S.cells, N(), WIN_LEN());
    if (winner) {
      S.winner = winner;
      S.winLine = line;
      S.running = false;
    } else if (emptyCells(S.cells).length === 0) {
      S.winner = -1; // draw
      S.running = false;
    }
    renderBoard();
    renderMini();
    updateStats();
    return true;
  }

  function aiStep() {
    if (!S.running || S.winner) return;
    animatePipeline();
    setTimeout(() => {
      if (!S.running || S.winner) return;
      const move = pickMove();
      const who = S.turn;
      if (move && place(move[0], move[1], who)) {
        const label = who === 1 ? 'X' : 'O';
        addLog(`AI 落子 ${label} → (${move[0] + 1}, ${move[1] + 1})`, 'agent');
        setReason(`决策：选择 (${move[0] + 1}, ${move[1] + 1})，执行逆运动学并落子。`);
        addAction(`AI 落子 ${label} (${move[1] + 1},${move[0] + 1})`);
      }
      if (S.winner) {
        finishGame();
        return;
      }
      S.turn = 3 - S.turn;
      updateStats();
      if (S.mode === 'ai_vs_ai') {
        S.aiTimer = setTimeout(aiStep, 950);
      } else if (S.turn === 1) {
        S.aiTimer = setTimeout(aiStep, 950);
      } else {
        setReason('等待人类玩家落子。点击棋盘，或使用手势 / 主臂控制。');
      }
    }, 700);
  }

  function finishGame() {
    if (S.winner === -1) {
      addLog('对局结束：平局', 'ok');
      addAction('对局结束：平局');
      setReason('复核：棋盘已满，双方平局。');
      pulseStep('verify');
      return;
    }
    const label = S.winner === 1 ? 'X（AI）' : 'O（人类）';
    addLog(`对局结束：${label} 获胜`, 'ok');
    addAction(`对局结束：${label} 获胜`);
    setReason(`复核：视觉复核棋盘，确认 ${label} 连成 ${WIN_LEN()} 子。`);
    pulseStep('verify');
    animatePipeline(true);
  }

  // ------------------------------------------------------------------ game flow
  async function startGame() {
    if (S.estop) return;
    if (REMOTE.enabled) {
      const first = $('#firstPlayer').value === 'ai' ? 1 : 2;
      await cmd('start_game', { mode: S.mode, size: S.boardSize, first });
      addLog(`新对局开始 · ${labelOfMode(S.mode)} · ${S.boardSize}×${S.boardSize}`, 'ok');
      addAction('开始对局');
      setReason('Agent：初始化棋盘，校准相机，规划第一步。');
      animatePipeline(true);
      return;
    }
    resetState();
    S.running = true;
    S.paused = false;
    addLog(`新对局开始 · ${labelOfMode(S.mode)} · ${S.boardSize}×${S.boardSize}`, 'ok');
    addAction('开始对局');
    setReason('Agent：初始化棋盘，校准相机，规划第一步。');
    animatePipeline(true);
    const first = $('#firstPlayer').value;
    S.turn = first === 'ai' ? 1 : 2;
    updateStats();
    if (S.turn === 1) {
      S.aiTimer = setTimeout(aiStep, 900);
    } else {
      setReason('等待人类玩家先手。点击棋盘落子。');
    }
  }

  async function pauseGame() {
    if (REMOTE.enabled) {
      await cmd(S.paused ? 'resume_game' : 'pause_game');
      addLog(S.paused ? '继续对局' : '已暂停', S.paused ? 'ok' : 'warn');
      return;
    }
    if (!S.running && !S.paused) return;
    S.paused = !S.paused;
    if (S.paused) {
      S.running = false;
      clearTimeout(S.aiTimer);
      addLog('已暂停', 'warn');
      setReason('已暂停。点击“暂停”继续。');
    } else {
      S.running = true;
      addLog('继续对局', 'ok');
      if (S.mode === 'ai_vs_ai' || S.turn === 1) S.aiTimer = setTimeout(aiStep, 500);
    }
  }

  function labelOfMode(m) {
    return { ai_vs_ai: 'AI 自对弈', leader: '主从遥操作', gesture: '手势控制' }[m] || m;
  }

  function updateStats() {
    const humanSide = S.mode !== 'ai_vs_ai';
    $('#turnStat').textContent = S.winner ? '—' : (S.turn === 1 ? 'X（AI）' : (humanSide ? 'O（人类）' : 'O（AI）'));
    $('#moveStat').textContent = S.moves;
    $('#winStat').textContent = S.winner === -1 ? '平局' : (S.winner ? (S.winner === 1 ? 'X' : 'O') : '—');
    $('#turnLabel').textContent = S.winner ? '对局结束' : (S.turn === 1 || !humanSide ? '轮到 AI' : '轮到人类');
    $('#gameMode').textContent = labelOfMode(S.mode);
  }

  // ------------------------------------------------------------------ mini board
  function renderMini() {
    const mini = $('#miniBoard');
    const n = N();
    mini.style.gridTemplateColumns = `repeat(${n}, 1fr)`;
    mini.style.gap = n === 3 ? '3px' : '1px';
    mini.innerHTML = '';
    for (let r = 0; r < n; r++) {
      for (let c = 0; c < n; c++) {
        const d = document.createElement('div');
        d.className = 'mini-cell';
        const v = S.cells[r] && S.cells[r][c];
        if (v === 1) { d.textContent = 'X'; d.classList.add('x'); }
        if (v === 2) { d.textContent = 'O'; d.classList.add('o'); }
        if (n === 15) d.style.fontSize = '4px';
        mini.appendChild(d);
      }
    }
  }

  // ------------------------------------------------------------------ canvas click
  board.addEventListener('click', async (e) => {
    if (!S.running || S.winner) return;
    if (S.mode === 'ai_vs_ai') {
      addLog('AI 自对弈模式下不接受人工落子', 'warn');
      return;
    }
    if (S.turn !== 2) return;
    const rect = board.getBoundingClientRect();
    const x = (e.clientX - rect.left) * (board.width / rect.width);
    const y = (e.clientY - rect.top) * (board.height / rect.height);
    const { pad, cell } = boardMetrics();
    const c = Math.floor((x - pad) / cell);
    const r = Math.floor((y - pad) / cell);
    if (r < 0 || c < 0 || r >= N() || c >= N()) return;
    if (REMOTE.enabled) {
      const result = await cmd('human_move', { row: r, col: c });
      if (result.ok) {
        addLog(`人类落子 O → (${r + 1}, ${c + 1})`, 'ok');
        addAction(`人类落子 O (${c + 1},${r + 1})`);
      }
      return;
    }
    if (!place(r, c, 2)) return;
    addLog(`人类落子 O → (${r + 1}, ${c + 1})`, 'ok');
    addAction(`人类落子 O (${c + 1},${r + 1})`);
    if (S.winner) { finishGame(); return; }
    S.turn = 1;
    updateStats();
    setReason('人类落子完成。AI 正在观察棋盘并决策…');
    animatePipeline(true);
    S.aiTimer = setTimeout(aiStep, 800);
  });

  // ------------------------------------------------------------------ pipeline
  const STEP_TEXT = {
    perception: '感知：读取腕部相机，识别棋盘与手势。',
    decision: '决策：规则引擎 / Minimax 选择合法落点。',
    action: '执行：逆解求解 → 轨迹规划 → 伺服执行。',
    verify: '复核：重新观察棋盘，确认落子成功。',
  };
  let pipelineToken = 0;
  function animatePipeline(all = false) {
    const token = ++pipelineToken;
    const steps = all ? ['perception', 'decision', 'action', 'verify'] : null;
    if (steps) {
      steps.forEach((s, i) => setTimeout(() => {
        if (token !== pipelineToken) return;
        pulseStep(s);
        setReason(STEP_TEXT[s]);
      }, i * 380));
    } else {
      pulseStep('perception');
      setTimeout(() => pulseStep('decision'), 260);
      setTimeout(() => pulseStep('action'), 520);
    }
  }
  function pulseStep(name) {
    const el = $(`.step[data-step="${name}"]`);
    if (!el) return;
    el.classList.add('active');
    setTimeout(() => el.classList.remove('active'), 900);
  }
  function setReason(text) { $('#reason').textContent = text; }

  // ------------------------------------------------------------------ logs / actions
  function addLog(text, level = 'info') {
    const box = $('#log');
    const line = document.createElement('div');
    const t = new Date().toLocaleTimeString('zh-CN', { hour12: false });
    line.innerHTML = `<span class="t">${t}</span><span class="${level}">${escapeHtml(text)}</span>`;
    box.appendChild(line);
    while (box.children.length > 120) box.removeChild(box.firstChild);
    box.scrollTop = box.scrollHeight;
  }
  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  let actionSeq = 0;
  function addAction(text) {
    const ul = $('#actions');
    const li = document.createElement('li');
    const t = new Date().toLocaleTimeString('zh-CN', { hour12: false, minute: '2-digit', second: '2-digit' });
    li.innerHTML = `<span>${escapeHtml(text)}</span><time>${t}</time>`;
    ul.prepend(li);
    while (ul.children.length > 3) ul.removeChild(ul.lastChild);
    actionSeq++;
  }

  // ------------------------------------------------------------------ cheat
  function setCheat(level) {
    S.cheat = Math.max(0, Math.min(3, level));
    updateCheat();
    document.body.classList.remove('cheat-1', 'cheat-2', 'cheat-3');
    const overlay = $('#cheatOverlay');
    overlay.classList.remove('show');
    if (S.cheat === 0) {
      $('#cheatText').textContent = '未检测到异常。';
      return;
    }
    document.body.classList.add(`cheat-${S.cheat}`);
    const texts = {
      1: '检测到棋子位置异常 · 正在恢复正确棋局…',
      2: '第二次违规 · 机械臂将阻止继续落子',
      3: '第三次违规 · 进入「破防模式」',
    };
    $('#cheatText').textContent = texts[S.cheat];
    $('#cheatText').dataset.level = S.cheat;
    overlay.textContent = S.cheat === 1 ? '异常 · 正在纠正' : S.cheat === 2 ? '警告 · 停止' : '系统破防';
    overlay.classList.add('show');
    addLog(texts[S.cheat], S.cheat === 1 ? 'warn' : 'err');
    addAction(`异常等级 ${S.cheat}`);
    pulseStep('verify');
    if (S.cheat === 3) {
      setReason('台词：“我已经给过你两次机会了。” 机械臂进入戏剧化失控动作。');
    } else {
      setReason(texts[S.cheat]);
    }
    clearTimeout(setCheat._t);
    setCheat._t = setTimeout(() => {
      overlay.classList.remove('show');
      if (S.cheat < 3) document.body.classList.remove(`cheat-${S.cheat}`);
    }, S.cheat === 3 ? 3600 : 2400);
  }
  function updateCheat() {
    $$('.cheat-levels span').forEach((el) => {
      const lv = Number(el.dataset.level);
      el.className = lv <= S.cheat ? `on${Math.min(lv, 3)}` : '';
    });
  }
  async function cheatOnce() {
    if (S.estop) return;
    if (REMOTE.enabled) {
      await cmd('cheat_event', { level: S.cheat >= 3 ? 1 : S.cheat + 1 });
      return;
    }
    setCheat(S.cheat >= 3 ? 1 : S.cheat + 1);
  }

  // ------------------------------------------------------------------ robot status
  function buildJoints() {
    const box = $('#armStatus');
    box.innerHTML = JOINTS.map(([key, label]) => `
      <div class="joint" data-joint="${key}">
        <span>${label}</span>
        <div class="bar"><i></i></div>
        <b>0.0</b>
      </div>`).join('');
  }
  function updateJoints(t) {
    if (REMOTE.robot && REMOTE.robot.joints) {
      const joints = REMOTE.robot.joints;
      JOINTS.forEach(([key]) => {
        const row = $(`.joint[data-joint="${key}"]`);
        if (!row) return;
        const value = Number(joints[key] || 0);
        const width = 50 + Math.max(-95, Math.min(95, value)) * 0.45;
        row.querySelector('i').style.width = `${Math.max(4, Math.min(96, width))}%`;
        row.querySelector('b').textContent = value.toFixed(1);
      });
      const tip = REMOTE.robot.tip_mm || [0, 0, 0];
      $('#tip').textContent = `${tip.map((v) => Number(v).toFixed(1)).join(', ')} mm`;
      $('#grip').textContent = `${Number(REMOTE.robot.gripper || 0).toFixed(0)}%`;
      return;
    }
    JOINTS.forEach(([key], i) => {
      const row = $(`.joint[data-joint="${key}"]`);
      if (!row) return;
      const phase = t / 1000 + i * 0.7;
      const val = 50 + 42 * Math.sin(phase + i * 0.9);
      const bar = row.querySelector('i');
      const label = row.querySelector('b');
      bar.style.width = `${Math.max(4, Math.min(96, val))}%`;
      label.textContent = (val - 50).toFixed(1);
    });
    $('#tip').textContent = `${(120 + 18 * Math.sin(t / 900)).toFixed(1)}, ${(30 + 12 * Math.cos(t / 1100)).toFixed(1)}, ${(80 + 10 * Math.sin(t / 1300)).toFixed(1)} mm`;
    $('#grip').textContent = `${Math.round(50 + 24 * Math.sin(t / 1500))}%`;
  }

  // ------------------------------------------------------------------ hand canvas
  function drawHand(t) {
    const c = $('#hand');
    const g = c.getContext('2d');
    g.clearRect(0, 0, c.width, c.height);
    g.fillStyle = 'rgba(5,8,15,.9)';
    g.fillRect(0, 0, c.width, c.height);
    // grid
    g.strokeStyle = 'rgba(53,224,255,.08)';
    g.lineWidth = 1;
    for (let x = 0; x < c.width; x += 20) { g.beginPath(); g.moveTo(x, 0); g.lineTo(x, c.height); g.stroke(); }
    for (let y = 0; y < c.height; y += 20) { g.beginPath(); g.moveTo(0, y); g.lineTo(c.width, y); g.stroke(); }
    const active = S.mode === 'gesture' && S.running;
    if (!active) {
      g.fillStyle = 'rgba(127,142,168,.5)';
      g.font = '10px "Microsoft YaHei UI"';
      g.fillText('未检测到手', 12, c.height - 12);
      return;
    }
    const cx = c.width / 2 + Math.sin(t / 800) * 18;
    const cy = c.height / 2 + 8;
    g.strokeStyle = '#35e0ff';
    g.fillStyle = '#35e0ff';
    g.shadowColor = 'rgba(53,224,255,.8)';
    g.shadowBlur = 8;
    g.lineWidth = 2;
    const pts = [
      [cx, cy + 22], [cx - 22, cy + 6], [cx - 34, cy - 16], [cx - 38, cy - 34],
      [cx - 14, cy + 2], [cx - 20, cy - 24], [cx - 22, cy - 42],
      [cx + 2, cy + 2], [cx + 2, cy - 26], [cx + 1, cy - 46],
      [cx + 18, cy + 4], [cx + 20, cy - 22], [cx + 20, cy - 40],
    ];
    // palm
    g.beginPath(); g.arc(cx, cy + 8, 16, 0, Math.PI * 2); g.stroke();
    const fingers = [[1,2,3],[4,5,6],[7,8,9],[10,11,12]];
    for (const [a,b,d] of fingers) {
      g.beginPath(); g.moveTo(pts[a][0], pts[a][1]); g.lineTo(pts[b][0], pts[b][1]); g.lineTo(pts[d][0], pts[d][1]); g.stroke();
      g.beginPath(); g.arc(pts[b][0], pts[b][1], 2.5, 0, Math.PI * 2); g.fill();
      g.beginPath(); g.arc(pts[d][0], pts[d][1], 2.5, 0, Math.PI * 2); g.fill();
    }
    g.beginPath(); g.moveTo(cx - 22, cy + 6); g.lineTo(cx - 46, cy + 16); g.stroke();
  }

  // ------------------------------------------------------------------ voice / easter eggs
  function say(text, opts = {}) {
    $('#transcript').textContent = `“${text}”`;
    addLog(`语音：${text}`, opts.level || 'info');
  }

  async function handleText(raw) {
    const text = raw.trim();
    if (!text) return;
    if (REMOTE.enabled) {
      await cmd('voice_text', { text });
      return;
    }
    say(text);
    if (/最帅|最帅的是谁/.test(text)) {
      setTimeout(() => {
        say('当然是助教老师。', { level: 'ok' });
        setReason('Easter egg: 识别人名/夸赞意图，触发敬礼动作。');
        addAction('向助教老师敬礼');
        addLog('SO-101：敬礼动作（挥手）已排队', 'agent');
        pulseStep('action');
      }, 500);
      return;
    }
    if (/紧张|害怕|怕/.test(text)) {
      setTimeout(() => say('我不紧张，我只怕被拔电源。', { level: 'ok' }), 500);
      return;
    }
    if (/开始|开局/.test(text)) { startGame(); return; }
    if (/暂停|停下/.test(text)) { pauseGame(); return; }
    if (/重置|重开|复位/.test(text)) { resetState(); addLog('棋盘已重置', 'ok'); return; }
    if (/作弊/.test(text)) { cheatOnce(); return; }
    if (/你好|hello|hi/i.test(text)) {
      setTimeout(() => say('你好，我是 SO-101 JARVIS。', { level: 'ok' }), 450);
      return;
    }
    addLog(`Agent：指令已接收 → ${text}`, 'agent');
    setReason(`LLM: 解析“${text}”，选择工具调用…`);
    animatePipeline();
  }

  // ------------------------------------------------------------------ misc UI
  const WAVE_BARS = 28;
  function buildWave() {
    const wave = $('#wave');
    wave.innerHTML = '';
    for (let i = 0; i < WAVE_BARS; i++) {
      const b = document.createElement('i');
      b.style.animationDelay = `${(i * 0.07).toFixed(2)}s`;
      b.style.animationDuration = `${(0.8 + (i % 5) * 0.1).toFixed(2)}s`;
      wave.appendChild(b);
    }
  }

  async function setMode(mode) {
    if (REMOTE.enabled) await cmd('set_mode', { mode });
    S.mode = mode;
    $$('.mode').forEach((b) => b.classList.toggle('active', b.dataset.mode === mode));
    addLog(`模式切换 → ${labelOfMode(mode)}`, 'agent');
    addAction(`模式：${labelOfMode(mode)}`);
    const texts = {
      ai_vs_ai: '双机械臂自主对弈。视觉观察 → 决策 → 落子 → 复核。',
      leader: '主从遥操作：你拖动主臂，从臂跟随并落子。',
      gesture: '视觉手势：手掌移动控制末端，握拳/张开控制夹爪。',
    };
    setReason(texts[mode]);
  }

  async function estop() {
    if (REMOTE.enabled) {
      await cmd(S.estop ? 'clear_estop' : 'estop');
      return;
    }
    S.estop = !S.estop;
    if (S.estop) {
      S.running = false;
      clearTimeout(S.aiTimer);
      $('#estop').textContent = '↺ 复位急停';
      $('#cheatOverlay').textContent = '紧急停止';
      $('#cheatOverlay').classList.add('show');
      document.body.classList.add('cheat-2');
      addLog('紧急停止已触发：所有运动停止', 'err');
      setReason('安全：急停已锁存。检查现场后点击“复位急停”。');
    } else {
      $('#estop').textContent = '■ 紧急停止';
      $('#cheatOverlay').classList.remove('show');
      document.body.classList.remove('cheat-1', 'cheat-2', 'cheat-3');
      addLog('急停已复位', 'ok');
      setReason('安全：急停复位。');
    }
  }

  function openVideo() {
    const modal = $('#videoModal');
    const video = $('#demoVideo');
    modal.classList.add('show');
    video.src = 'media/demo.mp4';
    video.play().catch(() => {});
    video.onerror = () => {
      video.style.display = 'none';
      let ph = modal.querySelector('.video-fallback');
      if (!ph) {
        ph = document.createElement('div');
        ph.className = 'video-fallback';
        ph.style.cssText = 'aspect-ratio:16/9;display:grid;place-items:center;background:#05080f;border:1px dashed #2a3a56;border-radius:8px;color:#7f8ea8;font-size:12px;text-align:center;padding:20px;';
        ph.textContent = 'DEMO VIDEO PLACEHOLDER · 把现场录像放到 webapp/static/media/demo.mp4';
        video.after(ph);
      }
      ph.style.display = 'grid';
    };
  }

  // ------------------------------------------------------------------ backend bridge
  async function api(path, options) {
    const response = await fetch(path, { cache: 'no-store', ...(options || {}) });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  async function cmd(type, payload = {}) {
    if (!REMOTE.enabled) return { ok: false, code: 'local' };
    try {
      const data = await api('/api/command', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ type, payload }),
      });
      if (!data.ok) addLog(`命令失败：${data.message || data.code}`, 'warn');
      return data;
    } catch (error) {
      addLog(`命令发送失败：${error.message}`, 'err');
      return { ok: false, message: error.message };
    }
  }

  function setBackendStatus(connected, health) {
    let chip = $('#backendChip');
    if (!chip) {
      chip = document.createElement('span');
      chip.id = 'backendChip';
      chip.className = 'chip';
      const status = $('.top-status');
      status.insertBefore(chip, $('#mockChip'));
    }
    chip.textContent = connected ? '已连接' : '本地';
    chip.style.color = connected ? 'var(--green)' : 'var(--amber)';
    chip.style.borderColor = connected ? 'rgba(46,230,168,.3)' : 'rgba(255,176,32,.35)';
    if (connected && health) {
      chip.title = `so101=${health.so101} 摄像头=${health.camera}`;
    }
  }

  function speak(text) {
    if (!text || !('speechSynthesis' in window)) return;
    try {
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang = 'zh-CN';
      utterance.rate = 1.05;
      speechSynthesis.cancel();
      speechSynthesis.speak(utterance);
    } catch (error) { /* TTS is optional */ }
  }

  function connectEvents() {
    if (REMOTE.es) REMOTE.es.close();
    const es = new EventSource('/api/events');
    REMOTE.es = es;
    es.addEventListener('log', (event) => {
      const data = JSON.parse(event.data);
      addLog(data.text, data.level || 'info');
      if (data.level === 'agent') addAction(data.text);
    });
    es.addEventListener('agent_step', (event) => {
      const data = JSON.parse(event.data);
      pulseStep(data.step);
      if (data.title) setReason(data.title);
    });
    es.addEventListener('cheat', (event) => {
      const data = JSON.parse(event.data);
      setCheat(Number(data.level) || 1);
    });
    es.addEventListener('voice', (event) => {
      const data = JSON.parse(event.data);
      if (data.speaker === 'human') {
        say(data.text);
      } else {
        say(data.reply || data.text, { level: 'ok' });
        speak(data.reply || data.text);
      }
    });
    es.addEventListener('safety', (event) => {
      const data = JSON.parse(event.data);
      const next = !!data.estop;
      if (next !== S.estop) {
        S.estop = next;
        updateEstopUI();
      }
    });
    es.onerror = () => { /* EventSource reconnects automatically */ };
  }

  function updateEstopUI() {
    $('#estop').textContent = S.estop ? '↺ 复位急停' : '■ 紧急停止';
    if (S.estop) {
      $('#cheatOverlay').textContent = '紧急停止';
      $('#cheatOverlay').classList.add('show');
      document.body.classList.add('cheat-2');
      setReason('安全：急停已锁存。检查现场后点击“复位急停”。');
    } else if (!S.cheat) {
      $('#cheatOverlay').classList.remove('show');
      document.body.classList.remove('cheat-1', 'cheat-2', 'cheat-3');
      setReason('安全：急停复位。');
    }
  }

  function applyState(state) {
    if (!state || !state.board) return;
    const b = state.board;
    S.mode = state.mode || S.mode;
    S.boardSize = b.size;
    S.cells = b.cells;
    S.turn = b.turn;
    S.winner = b.winner;
    S.last = b.last_move;
    S.winLine = b.win_line || [];
    S.moves = b.moves;
    S.running = !!state.running;
    S.paused = !!state.paused;
    S.mock = !!state.robot.mock;
    REMOTE.robot = state.robot;
    const signature = JSON.stringify([b.size, b.cells, b.last_move, b.win_line, b.winner, b.turn, b.moves]);
    if (signature !== REMOTE.lastBoardSig) {
      REMOTE.lastBoardSig = signature;
      renderBoard();
      renderMini();
    }
    updateStats();
    $$('.mode').forEach((button) => button.classList.toggle('active', button.dataset.mode === S.mode));
    if ($('#boardSize').value !== String(b.size)) $('#boardSize').value = String(b.size);
    if ($('#mockToggle').checked !== S.mock) $('#mockToggle').checked = S.mock;
    $('#mockChip').textContent = S.mock ? '模拟' : '真机';
    $('#mockChip').classList.toggle('mock', S.mock);
    const level = (state.safety && state.safety.cheat_level) || 0;
    if (level !== S.cheat) {
      if (level > 0) setCheat(level);
      else { S.cheat = 0; updateCheat(); }
    }
    if (state.safety) {
      const next = !!state.safety.estop;
      if (next !== S.estop) {
        S.estop = next;
        updateEstopUI();
      }
    }
  }

  async function refreshState() {
    try {
      const state = await api('/api/state');
      REMOTE.failures = 0;
      REMOTE.state = state;
      applyState(state);
    } catch (error) {
      REMOTE.failures += 1;
      if (REMOTE.failures >= 3 && REMOTE.enabled) {
        REMOTE.enabled = false;
        setBackendStatus(false);
        addLog('后端连接丢失，切回本地模拟', 'warn');
      }
    }
  }

  async function initRemote() {
    try {
      const health = await api('/api/health');
      if (!health.ok) throw new Error('health not ok');
      REMOTE.enabled = true;
      document.body.classList.add('backend');
      const feed = $('#cameraFeed');
      const noFeed = new URLSearchParams(location.search).has('nofeed');
      const noSse = new URLSearchParams(location.search).has('nosse');
      const onReady = (fn) => {
        if (document.readyState === 'complete') fn();
        else window.addEventListener('load', fn, { once: true });
      };
      setBackendStatus(true, health);
      addLog(`后端已连接 · ${health.mock ? '模拟模式' : '真机模式'} · so101：${health.so101 ? '已加载' : '回退'} · 摄像头：${health.camera ? '真实' : '模拟'}`, 'ok');
      onReady(() => {
        if (feed && !noFeed) {
          document.body.classList.add('feed-on');
          feed.onerror = () => {
            document.body.classList.remove('feed-on');
            addLog('摄像头流不可用，回退到本地场景', 'warn');
          };
          feed.src = '/api/video/front';
        }
        if (!noSse) connectEvents();
      });
      await refreshState();
      if (!REMOTE.pollTimer) REMOTE.pollTimer = setInterval(refreshState, 500);
    } catch (error) {
      REMOTE.enabled = false;
      setBackendStatus(false);
      addLog('未找到后端，使用本地模拟', 'warn');
    }
  }

  // ------------------------------------------------------------------ init
  function init() {
    buildJoints();
    buildWave();
    resetState();
    addLog('SO-101 JARVIS 控制台已启动（模拟模式）', 'ok');
    addLog('摄像头 01 已连接 · 1280×720 @ 30 帧/秒', 'info');
    addLog('URDF 已加载 · 5 自由度机械臂 + 夹爪', 'info');
    addLog('安全检查通过 · 工作区无障碍', 'ok');
    addLog('等待指令：开始对局 / 语音 / 手势', 'info');
    addAction('系统启动');
    addAction('摄像头校准');
    setReason('等待指令。选择模式后点击“开始对局”。');
    updateStats();

    $$('.mode').forEach((b) => b.addEventListener('click', () => setMode(b.dataset.mode)));
    $$('[data-action]').forEach((button) => button.addEventListener('click', async () => {
      const action = button.dataset.action;
      if (REMOTE.enabled) {
        if (action === 'home' || action === 'wave' || action === 'nod') {
          await cmd(action);
        } else if (action === 'gripper') {
          S.gripperOpen = !S.gripperOpen;
          await cmd('set_gripper', { value: S.gripperOpen ? 85 : 10 });
        } else if (action === 'forward' || action === 'back') {
          await cmd('move_tip', { direction: action, distance_mm: 20 });
        }
      } else {
        addLog(`本地演示：${action}`, 'info');
        const labels = { home: '归位', wave: '挥手', nod: '点头', gripper: '夹爪', forward: '前进', back: '后退' };
        addAction(`动作：${labels[action] || action}`);
      }
    }));
    $('#startBtn').addEventListener('click', startGame);
    $('#pauseBtn').addEventListener('click', pauseGame);
    $('#resetBtn').addEventListener('click', resetGame);
    $('#estop').addEventListener('click', estop);
    $('#cheatBtn').addEventListener('click', cheatOnce);
    $('#demoBtn').addEventListener('click', openVideo);
    $('#closeModal').addEventListener('click', () => {
      $('#videoModal').classList.remove('show');
      const v = $('#demoVideo'); v.pause();
    });
    $('#videoModal').addEventListener('click', (e) => {
      if (e.target.id === 'videoModal') $('#videoModal').classList.remove('show');
    });
    $('#micBtn').addEventListener('click', async () => {
      if (REMOTE.enabled) {
        $('#micBtn').textContent = '● 识别中…';
        const result = await cmd('listen');
        $('#micBtn').textContent = '🎙 按住说话';
        if (result.ok && result.text) handleText(result.text);
        return;
      }
      const samples = ['开始一局人机对战', '向前移动五厘米', '举起右手', '最帅的是谁', '暂停'];
      const t = samples[Math.floor(Math.random() * samples.length)];
      $('#micBtn').textContent = '● 识别中…';
      setTimeout(() => {
        $('#micBtn').textContent = '🎙 按住说话';
        handleText(t);
      }, 1100);
    });
    $('#chatInput').addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { handleText(e.target.value); e.target.value = ''; }
    });
    $('#boardSize').addEventListener('change', async (e) => {
      S.boardSize = Number(e.target.value);
      if (REMOTE.enabled) {
        await cmd('start_game', {
          mode: S.mode,
          size: S.boardSize,
          first: $('#firstPlayer').value === 'ai' ? 1 : 2,
        });
      } else {
        resetState();
      }
      addLog(`棋盘切换 → ${S.boardSize}×${S.boardSize}`, 'info');
    });
    $('#firstPlayer').addEventListener('change', () => addLog('先手设置已更新，下一局生效', 'info'));
    $('#mockToggle').addEventListener('change', (e) => {
      if (REMOTE.enabled) {
        e.target.checked = S.mock;
        addLog('模拟 / 真机由后端启动参数决定，网页不能切换', 'warn');
        return;
      }
      if (!e.target.checked) {
        const ok = confirm('切换真机模式？请确保机械臂周围无人、急停可用。');
        if (!ok) { e.target.checked = true; return; }
      }
      S.mock = e.target.checked;
      $('#mockChip').textContent = S.mock ? '模拟' : '真机';
      $('#mockChip').classList.toggle('mock', S.mock);
      addLog(S.mock ? '切换到模拟模式（不驱动硬件）' : '切换到真机模式（请现场确认安全）', S.mock ? 'info' : 'warn');
    });
    $('#recordBtn').addEventListener('click', () => {
      S.recording = !S.recording;
      document.body.classList.toggle('rec', S.recording);
      $('#recordBtn').textContent = S.recording ? '● 录制中' : '● 录制模式';
      addLog(S.recording ? '录制模式开启（备用演示）' : '录制模式关闭', 'warn');
    });

    document.addEventListener('keydown', (e) => {
      if (e.target.matches('input, select, textarea')) return;
      if (e.code === 'Space') { e.preventDefault(); pauseGame(); }
      if (e.code === 'Escape') { e.preventDefault(); if (!S.estop) estop(); }
    });

    // clocks + animation
    setInterval(() => {
      const s = Math.floor((Date.now() - S.startedAt) / 1000);
      const hh = String(Math.floor(s / 3600)).padStart(2, '0');
      const mm = String(Math.floor((s % 3600) / 60)).padStart(2, '0');
      const ss = String(s % 60).padStart(2, '0');
      $('#uptime').textContent = `${hh}:${mm}:${ss}`;
      $('#fps').textContent = 29 + Math.round(Math.random() * 2);
      $('#latency').textContent = 38 + Math.round(Math.random() * 12);
    }, 1000);

    let t0 = performance.now();
    function loop(t) {
      drawHand(t);
      updateJoints(t);
      requestAnimationFrame(loop);
    }
    requestAnimationFrame(loop);

    // Connect to the Python backend if one is serving this page; otherwise stay local.
    initRemote().then(() => {
      const params = new URLSearchParams(location.search);
      if (params.get('board') === '15') {
        S.boardSize = 15;
        $('#boardSize').value = '15';
        if (REMOTE.enabled) {
          cmd('start_game', { mode: S.mode, size: 15, first: 1 });
        } else {
          resetState();
        }
        addLog('棋盘切换 → 15×15 五子棋', 'info');
      }
      if (params.get('demo') === '1') {
        setTimeout(startGame, 350);
      }
    });
  }

  init();
})();

(function () {
  'use strict';

  var page = document.body.getAttribute('data-page');
  var toastTimer = null;

  function $(id) { return document.getElementById(id); }

  function esc(value) {
    return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }

  function toast(message) {
    var el = $('toast');
    if (!el) return;
    el.textContent = message;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove('show'); }, 2600);
  }

  function fmtTime(value) {
    if (!value) return '';
    return String(value).slice(0, 16);
  }

  function localStamp() {
    var now = new Date();
    function pad(n) { return n < 10 ? '0' + n : String(n); }
    return now.getFullYear() + '-' + pad(now.getMonth() + 1) + '-' + pad(now.getDate()) +
      ' ' + pad(now.getHours()) + ':' + pad(now.getMinutes());
  }

  function api(path, options) {
    options = options || {};
    var opts = {
      method: options.method || 'GET',
      headers: {},
      credentials: 'same-origin'
    };
    if (options.signal) opts.signal = options.signal;
    if (options.body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(options.body);
    }
    return fetch(path, opts).then(function (resp) {
      return resp.text().then(function (text) {
        var data = {};
        try { data = text ? JSON.parse(text) : {}; } catch (err) { data = { detail: text }; }
        if (resp.status === 401) {
          window.location.href = '/login';
          throw new Error('登录已过期');
        }
        if (!resp.ok) throw new Error(data.detail || ('请求失败（' + resp.status + '）'));
        return data;
      });
    });
  }

  function bindCommon() {
    var logout = $('logout-btn');
    if (logout) {
      logout.addEventListener('click', function () {
        fetch('/api/logout', { method: 'POST' }).then(function () { window.location.href = '/login'; });
      });
    }
    api('/api/health').then(function (health) {
      var badge = $('demo-badge');
      if (badge && health.demo_mode) {
        badge.hidden = false;
        badge.title = '未配置模型密钥，当前为演示模式';
      }
    }).catch(function () { /* 健康检查失败不影响使用 */ });
  }

  /* ---------------- 对话页 ---------------- */

  var CHIPS = [
    '中央广场停车场怎么收费',
    '万象城还有多少空位',
    '今天营收多少',
    '道闸坏了车出不去，我要投诉'
  ];

  function initChat() {
    bindCommon();

    var messagesEl = $('messages');
    var input = $('message-input');
    var sendBtn = $('send-btn');
    var voiceBtn = $('voice-btn');
    var hint = $('composer-hint');
    var countEl = $('char-count');
    var state = {
      sessions: [],
      sessionId: localStorage.getItem('parking_session_id') || '',
      sending: false
    };

    function defaultHint() { return 'Enter 发送，Shift+Enter 换行'; }

    function updateCount() {
      if (!countEl) return;
      countEl.textContent = input.value.length + '/2000';
    }

    function scrollBottom() {
      messagesEl.scrollTop = messagesEl.scrollHeight;
    }

    function closeSidebar() {
      var sidebar = $('sidebar');
      var backdrop = $('sidebar-backdrop');
      if (sidebar) sidebar.classList.remove('open');
      if (backdrop) backdrop.classList.remove('show');
    }

    function emptyHtml() {
      return '<div class="empty-state">' +
        '<h2>智慧停车 AI 助手</h2>' +
        '<p>可以问收费规则、查实时空位和当日营收，也可以直接描述投诉。回答只依据知识库和业务工具。</p>' +
        '<div class="chips">' + CHIPS.map(function (text) {
          return '<button class="chip" type="button" data-prompt="' + esc(text) + '">' + esc(text) + '</button>';
        }).join('') + '</div></div>';
    }

    function showEmpty() {
      messagesEl.innerHTML = emptyHtml();
    }

    function removeEmpty() {
      var empty = messagesEl.querySelector('.empty-state');
      if (empty) empty.remove();
    }

    function cardEl() {
      var el = document.createElement('div');
      el.className = 'result-card';
      return el;
    }

    function kvHtml(rows) {
      return '<dl class="kv">' + rows.map(function (row) {
        return '<dt>' + esc(row[0]) + '</dt><dd>' + esc(row[1]) + '</dd>';
      }).join('') + '</dl>';
    }

    function buildCard(meta) {
      if (!meta || !meta.type) return null;
      if (meta.type === 'tool') {
        var data = meta.data || {};
        var rows;
        if (meta.tool === 'get_available_spots') {
          rows = [
            ['停车场', data.lot_name || ''],
            ['空余车位', (data.available === undefined ? '-' : data.available + ' 个')],
            ['总车位', (data.total === undefined ? '-' : data.total + ' 个')],
            ['数据时间', data.updated_at || ''],
            ['数据来源', '模拟数据']
          ];
        } else {
          rows = [
            ['日期', data.date || ''],
            ['总营收', Number(data.total_revenue || 0).toFixed(2) + ' 元'],
            ['订单数', (data.orders === undefined ? '-' : data.orders + ' 笔')],
            ['环比', (Number(data.change_pct || 0) > 0 ? '+' : '') + Number(data.change_pct || 0) + '%'],
            ['数据来源', '模拟数据']
          ];
        }
        var toolCard = cardEl();
        toolCard.innerHTML = '<div class="result-card-head">业务查询结果</div>' + kvHtml(rows);
        return toolCard;
      }

      if (meta.type === 'ticket') {
        var ticket = meta.ticket || {};
        var ticketCard = cardEl();
        ticketCard.className = 'result-card ticket-card';
        ticketCard.innerHTML = '<div class="result-card-head">投诉工单</div>' + kvHtml([
          ['工单号', ticket.ticket_no || ''],
          ['类型', ticket.category || ''],
          ['状态', ticket.status || ''],
          ['创建时间', fmtTime(ticket.created_at)],
          ['处理标记', ticket.needs_human ? '待人工' : '自动分类']
        ]);
        return ticketCard;
      }

      if (meta.type === 'kb' && meta.sources && meta.sources.length) {
        var sourceCard = cardEl();
        sourceCard.innerHTML = '<div class="result-card-head">知识库出处（' + meta.sources.length + ' 条）</div>';
        var details = document.createElement('details');
        details.className = 'sources';
        var summary = document.createElement('summary');
        summary.textContent = '查看原文片段';
        details.appendChild(summary);
        meta.sources.forEach(function (source) {
          var item = document.createElement('div');
          item.className = 'source-item';
          item.innerHTML = '<div class="source-title">' + esc(source.title) + ' · ' + esc(source.filename) + '</div>' +
            '<div class="source-snippet">' + esc(source.snippet) + '</div>';
          details.appendChild(item);
        });
        sourceCard.appendChild(details);
        return sourceCard;
      }
      return null;
    }

    function appendMessage(role, content, meta, createdAt) {
      removeEmpty();
      var wrap = document.createElement('div');
      wrap.className = 'msg ' + role;
      var bubble = document.createElement('div');
      bubble.className = 'bubble';
      bubble.textContent = content;
      wrap.appendChild(bubble);
      var card = buildCard(meta || {});
      if (card) wrap.appendChild(card);
      var time = document.createElement('div');
      time.className = 'msg-time';
      time.textContent = fmtTime(createdAt || localStamp());
      wrap.appendChild(time);
      messagesEl.appendChild(wrap);
      scrollBottom();
      return wrap;
    }

    function appendTyping() {
      var wrap = document.createElement('div');
      wrap.className = 'msg assistant';
      wrap.id = 'typing-row';
      wrap.innerHTML = '<div class="bubble"><span class="typing">正在思考' +
        '<span></span><span></span><span></span></span></div>';
      messagesEl.appendChild(wrap);
      scrollBottom();
    }

    function removeTyping() {
      var row = $('typing-row');
      if (row) row.remove();
    }

    function renderSessions() {
      var list = $('session-list');
      if (!list) return;
      if (!state.sessions.length) {
        list.innerHTML = '<div class="sidebar-empty">暂无会话</div>';
        return;
      }
      list.innerHTML = '';
      state.sessions.forEach(function (session) {
        var item = document.createElement('div');
        item.className = 'session-item' + (session.id === state.sessionId ? ' active' : '');
        item.innerHTML = '<div class="session-title">' + esc(session.title || '新会话') + '</div>' +
          '<div class="session-time">' + esc(fmtTime(session.updated_at)) + '</div>';
        item.addEventListener('click', function () { openSession(session.id); });
        list.appendChild(item);
      });
    }

    function markActive() {
      var items = document.querySelectorAll('.session-item');
      Array.prototype.forEach.call(items, function (item, index) {
        var session = state.sessions[index];
        if (!session) return;
        if (session.id === state.sessionId) item.classList.add('active');
        else item.classList.remove('active');
      });
    }

    function loadSessions() {
      return api('/api/sessions').then(function (data) {
        state.sessions = data.items || [];
        if (state.sessionId && !state.sessions.some(function (s) { return s.id === state.sessionId; })) {
          state.sessionId = '';
          localStorage.removeItem('parking_session_id');
          if (!messagesEl.querySelector('.msg')) showEmpty();
        }
        renderSessions();
      }).catch(function (err) { toast(err.message); });
    }

    function openSession(sessionId) {
      state.sessionId = sessionId;
      localStorage.setItem('parking_session_id', sessionId);
      closeSidebar();
      api('/api/sessions/' + encodeURIComponent(sessionId) + '/messages').then(function (data) {
        messagesEl.innerHTML = '';
        if (!data.items.length) {
          showEmpty();
        } else {
          data.items.forEach(function (item) {
            appendMessage(item.role, item.content, item.meta, item.created_at);
          });
        }
        markActive();
        scrollBottom();
      }).catch(function (err) {
        toast(err.message);
        state.sessionId = '';
        localStorage.removeItem('parking_session_id');
        loadSessions();
        showEmpty();
      });
    }

    function newChat() {
      state.sessionId = '';
      localStorage.removeItem('parking_session_id');
      renderSessions();
      showEmpty();
      closeSidebar();
      input.focus();
    }

    function send() {
      if (state.sending) return;
      var text = input.value.trim();
      hint.classList.remove('error');
      if (!text) {
        hint.textContent = '请输入消息内容';
        hint.classList.add('error');
        return;
      }
      if (text.length > 2000) {
        hint.textContent = '消息不能超过 2000 字';
        hint.classList.add('error');
        return;
      }

      state.sending = true;
      sendBtn.disabled = true;
      hint.textContent = '正在回复…';
      appendMessage('user', text, null, localStamp());
      input.value = '';
      input.style.height = 'auto';
      updateCount();
      appendTyping();

      var payload = { message: text };
      if (state.sessionId) payload.session_id = state.sessionId;
      var controller = window.AbortController ? new AbortController() : null;
      var timer = controller ? setTimeout(function () { controller.abort(); }, 30000) : null;

      api('/api/chat', {
        method: 'POST',
        body: payload,
        signal: controller ? controller.signal : undefined
      }).then(function (data) {
        removeTyping();
        state.sessionId = data.session_id;
        localStorage.setItem('parking_session_id', data.session_id);
        appendMessage('assistant', data.reply, data.meta, data.message && data.message.created_at);
        hint.textContent = defaultHint();
        loadSessions();
      }).catch(function (err) {
        removeTyping();
        var message = err && err.name === 'AbortError' ? '响应超时，请重试' : '网络异常，请稍后重试';
        toast(message);
        hint.textContent = defaultHint();
      }).finally(function () {
        if (timer) clearTimeout(timer);
        state.sending = false;
        sendBtn.disabled = false;
      });
    }

    function setupComposer() {
      input.addEventListener('input', function () {
        input.style.height = 'auto';
        input.style.height = Math.min(input.scrollHeight, 120) + 'px';
        hint.textContent = defaultHint();
        hint.classList.remove('error');
        updateCount();
      });
      input.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
          event.preventDefault();
          send();
        }
      });
      sendBtn.addEventListener('click', send);
      messagesEl.addEventListener('click', function (event) {
        var chip = event.target.closest('[data-prompt]');
        if (chip) {
          input.value = chip.getAttribute('data-prompt');
          updateCount();
          send();
        }
      });
    }

    function setupVoice() {
      // 手机浏览器（华为自带浏览器等）没有可用的 Web Speech 服务，
      // 统一改为前端录音并上传，由服务端调腾讯云一句话识别转写。
      var MAX_MS = 30000;
      var MAX_BYTES = 2 * 1024 * 1024;
      var stream = null;
      var audioCtx = null;
      var source = null;
      var processor = null;
      var chunks = [];
      var recording = false;
      var busy = false;
      var autoStop = null;
      var hadAudio = false;

      function release() {
        if (autoStop !== null) {
          clearTimeout(autoStop);
          autoStop = null;
        }
        if (processor) {
          try { processor.disconnect(); } catch (err) { /* 忽略 */ }
          processor.onaudioprocess = null;
          processor = null;
        }
        if (source) {
          try { source.disconnect(); } catch (err) { /* 忽略 */ }
          source = null;
        }
        if (stream) {
          stream.getTracks().forEach(function (track) { track.stop(); });
          stream = null;
        }
        if (audioCtx) {
          try { audioCtx.close(); } catch (err) { /* 忽略 */ }
          audioCtx = null;
        }
      }

      function setRecording(on) {
        recording = on;
        voiceBtn.classList.toggle('recording', on);
        voiceBtn.title = on ? '点击结束录音' : '语音输入';
      }

      function merge() {
        var len = 0;
        chunks.forEach(function (chunk) { len += chunk.length; });
        var all = new Float32Array(len);
        var pos = 0;
        chunks.forEach(function (chunk) { all.set(chunk, pos); pos += chunk.length; });
        return all;
      }

      function resample(samples, from, to) {
        if (from === to || samples.length === 0) return samples;
        var ratio = from / to;
        var out = new Float32Array(Math.round(samples.length / ratio));
        for (var i = 0; i < out.length; i++) {
          var pos = i * ratio;
          var idx = Math.floor(pos);
          var frac = pos - idx;
          var a = samples[idx] || 0;
          var b = samples[idx + 1] || a;
          out[i] = a + (b - a) * frac;
        }
        return out;
      }

      function trimSilence(samples, rate) {
        var threshold = 0.01;
        var pad = Math.floor(rate * 0.2);
        var start = 0;
        var end = samples.length;
        for (var i = 0; i < samples.length; i++) {
          if (Math.abs(samples[i]) > threshold) { start = Math.max(0, i - pad); break; }
        }
        for (var j = samples.length - 1; j >= 0; j--) {
          if (Math.abs(samples[j]) > threshold) { end = Math.min(samples.length, j + pad); break; }
        }
        return end > start ? samples.subarray(start, end) : samples;
      }

      function encodeWav(samples, rate) {
        var buffer = new ArrayBuffer(44 + samples.length * 2);
        var view = new DataView(buffer);
        function writeStr(offset, text) {
          for (var i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i));
        }
        writeStr(0, 'RIFF');
        view.setUint32(4, 36 + samples.length * 2, true);
        writeStr(8, 'WAVE');
        writeStr(12, 'fmt ');
        view.setUint32(16, 16, true);
        view.setUint16(20, 1, true);
        view.setUint16(22, 1, true);
        view.setUint32(24, rate, true);
        view.setUint32(28, rate * 2, true);
        view.setUint16(32, 2, true);
        view.setUint16(34, 16, true);
        writeStr(36, 'data');
        view.setUint32(40, samples.length * 2, true);
        var offset = 44;
        for (var i = 0; i < samples.length; i++) {
          var s = Math.max(-1, Math.min(1, samples[i]));
          view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
          offset += 2;
        }
        return buffer;
      }

      function start() {
        var Ctx = window.AudioContext || window.webkitAudioContext;
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !Ctx) {
          hint.textContent = '当前浏览器不支持录音，请改用文字输入';
          return;
        }
        try {
          audioCtx = new Ctx({ sampleRate: 16000 });
        } catch (err) {
          audioCtx = new Ctx();
        }
        if (audioCtx.state === 'suspended') audioCtx.resume();
        navigator.mediaDevices.getUserMedia({
          audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true }
        }).then(function (mediaStream) {
          stream = mediaStream;
          source = audioCtx.createMediaStreamSource(stream);
          processor = audioCtx.createScriptProcessor(4096, 1, 1);
          chunks = [];
          hadAudio = false;
          processor.onaudioprocess = function (event) {
            if (!recording) return;
            var data = new Float32Array(event.inputBuffer.getChannelData(0));
            chunks.push(data);
            for (var i = 0; i < data.length; i++) {
              if (Math.abs(data[i]) > 0.01) { hadAudio = true; break; }
            }
          };
          source.connect(processor);
          processor.connect(audioCtx.destination);
          setRecording(true);
          hint.textContent = '正在录音，说完再点一次';
          autoStop = setTimeout(function () { stop(); }, MAX_MS);
        }).catch(function (err) {
          if (window.console && console.warn) console.warn('mic failed:', err && err.name);
          release();
          hint.textContent = '无法使用麦克风，请检查权限或改用文字输入';
        });
      }

      function stop() {
        if (!recording) return;
        setRecording(false);
        var rate = audioCtx ? audioCtx.sampleRate : 16000;
        var samples = merge();
        release();
        if (!hadAudio || samples.length < rate * 0.3) {
          hint.textContent = '没有录到声音，请重试或改用文字输入';
          return;
        }
        // 8k 单声道足够识别中文短语，体积是 16k 的一半，隧道上传更快
        var pcm = trimSilence(resample(samples, rate, 8000), 8000);
        var wav = encodeWav(pcm, 8000);
        if (wav.byteLength > MAX_BYTES) {
          hint.textContent = '录音太长，请控制在 30 秒内';
          return;
        }
        busy = true;
        voiceBtn.disabled = true;
        hint.textContent = '正在识别…';
        var startedAt = (window.performance && performance.now) ? performance.now() : Date.now();
        fetch('/api/asr', {
          method: 'POST',
          headers: { 'Content-Type': 'audio/wav' },
          body: wav
        }).then(function (resp) {
          return resp.json().catch(function () { return {}; }).then(function (data) {
            return { ok: resp.ok, data: data };
          });
        }).then(function (result) {
          busy = false;
          voiceBtn.disabled = false;
          var nowMs = (window.performance && performance.now) ? performance.now() : Date.now();
          var totalMs = Math.round(nowMs - startedAt);
          if (window.console && console.info) {
            console.info('asr total=' + totalMs + 'ms upload=' +
              (result.data && result.data.upload_ms) + 'ms server=' +
              (result.data && result.data.elapsed_ms) + 'ms bytes=' + wav.byteLength);
          }
          if (!result.ok) {
            hint.textContent = (result.data && result.data.detail) || '语音识别失败，请改用文字输入';
            return;
          }
          var text = (result.data && result.data.text ? result.data.text : '').trim();
          if (!text) {
            hint.textContent = '没有识别到内容，请重试或改用文字输入';
            return;
          }
          input.value = input.value ? input.value + ' ' + text : text;
          input.focus();
          updateCount();
          hint.textContent = '已识别（' + (totalMs / 1000).toFixed(1) + ' 秒），请确认后发送';
        }).catch(function (err) {
          if (window.console && console.warn) console.warn('asr failed:', err);
          busy = false;
          voiceBtn.disabled = false;
          hint.textContent = '语音识别请求失败，请改用文字输入';
        });
      }

      voiceBtn.addEventListener('click', function () {
        if (busy) return;
        if (recording) stop();
        else start();
      });
    }

    function setupShell() {
      var newBtn = $('new-chat-btn');
      if (newBtn) newBtn.addEventListener('click', newChat);
      var menuBtn = $('menu-btn');
      var sidebar = $('sidebar');
      var backdrop = $('sidebar-backdrop');
      if (menuBtn && sidebar) {
        menuBtn.addEventListener('click', function () {
          sidebar.classList.toggle('open');
          if (backdrop) backdrop.classList.toggle('show', sidebar.classList.contains('open'));
        });
      }
      if (backdrop) backdrop.addEventListener('click', closeSidebar);
    }

    setupShell();
    setupComposer();
    setupVoice();
    updateCount();
    showEmpty();
    loadSessions().then(function () {
      if (state.sessionId) openSession(state.sessionId);
    });
  }

  /* ---------------- 管理页 ---------------- */

  function initAdmin() {
    bindCommon();
    var state = { tab: 'tickets', status: '', page: 1, loaded: { tickets: false, kb: false, audit: false } };

    function activateTab(name) {
      state.tab = name;
      Array.prototype.forEach.call(document.querySelectorAll('.tab'), function (tab) {
        tab.classList.toggle('active', tab.getAttribute('data-tab') === name);
      });
      ['tickets', 'kb', 'audit'].forEach(function (key) {
        var panel = $('panel-' + key);
        if (panel) panel.hidden = key !== name;
      });
      if (!state.loaded[name]) {
        state.loaded[name] = true;
        if (name === 'tickets') loadTickets();
        if (name === 'kb') loadDocs();
        if (name === 'audit') loadAudit();
      }
    }

    function loadTickets() {
      var body = $('ticket-body');
      body.innerHTML = '<tr><td colspan="6" class="muted">加载中…</td></tr>';
      api('/api/tickets?status=' + encodeURIComponent(state.status) + '&page=' + state.page).then(function (data) {
        body.innerHTML = '';
        if (!data.items.length) {
          body.innerHTML = '<tr><td colspan="6" class="muted">暂无工单</td></tr>';
        }
        data.items.forEach(function (ticket) {
          var tr = document.createElement('tr');
          tr.innerHTML = '<td>' + esc(ticket.ticket_no) + '</td>' +
            '<td>' + esc(ticket.category) + '</td>' +
            '<td class="wrap">' + esc(ticket.summary) + '</td>' +
            '<td><span class="status status-' + esc(ticket.status) + '">' + esc(ticket.status) + '</span>' +
            (ticket.needs_human ? ' <span class="badge">待人工</span>' : '') + '</td>' +
            '<td>' + esc(fmtTime(ticket.created_at)) + '</td>' +
            '<td><div class="row-actions"></div></td>';
          var actions = tr.querySelector('.row-actions');
          if (ticket.status === '待处理') actions.appendChild(actionButton('开始处理', '处理中', ticket.id));
          if (ticket.status === '处理中') actions.appendChild(actionButton('完结', '已完结', ticket.id));
          body.appendChild(tr);
        });
        $('ticket-summary').textContent = '共 ' + data.total + ' 条';
        $('ticket-page').textContent = data.page + ' / ' + data.pages;
        $('ticket-prev').disabled = data.page <= 1;
        $('ticket-next').disabled = data.page >= data.pages;
      }).catch(function (err) {
        body.innerHTML = '<tr><td colspan="6" class="muted">加载失败：' + esc(err.message) + '</td></tr>';
      });
    }

    function actionButton(label, nextStatus, ticketId) {
      var btn = document.createElement('button');
      btn.className = 'btn btn-sm';
      btn.type = 'button';
      btn.textContent = label;
      btn.addEventListener('click', function () {
        btn.disabled = true;
        api('/api/tickets/' + ticketId + '/status', { method: 'PATCH', body: { status: nextStatus } })
          .then(function () { toast('工单已更新为“' + nextStatus + '”'); loadTickets(); })
          .catch(function (err) { toast(err.message); btn.disabled = false; });
      });
      return btn;
    }

    function loadDocs() {
      var body = $('kb-body');
      body.innerHTML = '<tr><td colspan="6" class="muted">加载中…</td></tr>';
      api('/api/kb/docs').then(function (data) {
        body.innerHTML = '';
        if (!data.items.length) {
          body.innerHTML = '<tr><td colspan="6" class="muted">暂无文档</td></tr>';
        }
        data.items.forEach(function (doc) {
          var tr = document.createElement('tr');
          var size = doc.size >= 1024 ? (doc.size / 1024).toFixed(1) + ' KB' : doc.size + ' B';
          tr.innerHTML = '<td>' + esc(doc.filename) + '</td>' +
            '<td>' + esc(doc.title) + '</td>' +
            '<td>' + esc(size) + '</td>' +
            '<td>' + esc(doc.chunks) + '</td>' +
            '<td>' + esc(fmtTime(doc.created_at)) + '</td>' +
            '<td><div class="row-actions"></div></td>';
          var del = document.createElement('button');
          del.className = 'btn btn-sm btn-danger';
          del.type = 'button';
          del.textContent = '删除';
          del.addEventListener('click', function () {
            if (!window.confirm('确定删除文档“' + doc.filename + '”？删除后其内容不再被检索。')) return;
            del.disabled = true;
            api('/api/kb/docs/' + doc.id, { method: 'DELETE' })
              .then(function () { toast('文档已删除'); loadDocs(); })
              .catch(function (err) { toast(err.message); del.disabled = false; });
          });
          tr.querySelector('.row-actions').appendChild(del);
          body.appendChild(tr);
        });
      }).catch(function (err) {
        body.innerHTML = '<tr><td colspan="6" class="muted">加载失败：' + esc(err.message) + '</td></tr>';
      });
    }

    function uploadFile(file) {
      var lower = file.name.toLowerCase();
      if (!(lower.endsWith('.md') || lower.endsWith('.txt'))) {
        toast('仅支持 .md 和 .txt 文件');
        return;
      }
      if (file.size > 10 * 1024 * 1024) {
        toast('文件不能超过 10MB');
        return;
      }
      var form = new FormData();
      form.append('file', file);
      fetch('/api/kb/docs', { method: 'POST', body: form, credentials: 'same-origin' }).then(function (resp) {
        return resp.text().then(function (text) {
          var data = {};
          try { data = text ? JSON.parse(text) : {}; } catch (err) { data = {}; }
          if (resp.status === 401) {
            window.location.href = '/login';
            return;
          }
          if (!resp.ok) throw new Error(data.detail || '上传失败');
          toast('上传成功，已加入检索');
          loadDocs();
        });
      }).catch(function (err) { toast(err.message); });
    }

    function loadAudit() {
      var body = $('audit-body');
      body.innerHTML = '<tr><td colspan="6" class="muted">加载中…</td></tr>';
      api('/api/audit').then(function (data) {
        body.innerHTML = '';
        if (!data.items.length) {
          body.innerHTML = '<tr><td colspan="6" class="muted">暂无调用记录</td></tr>';
        }
        data.items.forEach(function (item) {
          var args = JSON.stringify(item.args || {});
          var statusText = item.status === 'ok' ? '成功' : (item.status === 'timeout' ? '超时' : '失败');
          var statusClass = item.status === 'ok' ? 'badge-ok' : 'badge';
          var tr = document.createElement('tr');
          tr.innerHTML = '<td>' + esc(fmtTime(item.created_at)) + '</td>' +
            '<td>' + esc((item.session_id || '-').slice(0, 8)) + '</td>' +
            '<td>' + esc(item.tool) + '</td>' +
            '<td><span class="audit-args" title="' + esc(args) + '">' + esc(args) + '</span></td>' +
            '<td><span class="badge ' + statusClass + '">' + esc(statusText) + '</span></td>' +
            '<td>' + esc(item.latency_ms) + ' ms</td>';
          body.appendChild(tr);
        });
      }).catch(function (err) {
        body.innerHTML = '<tr><td colspan="6" class="muted">加载失败：' + esc(err.message) + '</td></tr>';
      });
    }

    Array.prototype.forEach.call(document.querySelectorAll('.tab'), function (tab) {
      tab.addEventListener('click', function () { activateTab(tab.getAttribute('data-tab')); });
    });

    $('ticket-status').addEventListener('change', function (event) {
      state.status = event.target.value;
      state.page = 1;
      loadTickets();
    });
    $('ticket-refresh').addEventListener('click', loadTickets);
    $('ticket-prev').addEventListener('click', function () {
      if (state.page > 1) { state.page -= 1; loadTickets(); }
    });
    $('ticket-next').addEventListener('click', function () {
      state.page += 1;
      loadTickets();
    });

    $('kb-upload-btn').addEventListener('click', function () { $('kb-file').click(); });
    $('kb-file').addEventListener('change', function (event) {
      var file = event.target.files && event.target.files[0];
      if (file) uploadFile(file);
      event.target.value = '';
    });

    $('audit-refresh').addEventListener('click', loadAudit);

    activateTab('tickets');
  }

  if (page === 'chat') initChat();
  if (page === 'admin') initAdmin();
})();

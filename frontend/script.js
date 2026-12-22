const cfg = window.LEGAL_AI_CONFIG;
// Read before the Supabase client starts: it clears these values from the URL.
const authHash = new URLSearchParams(window.location.hash.slice(1));
const arrivedFromResetLink = authHash.get('type') === 'recovery';
const authLinkError = authHash.get('error_description');
const supabaseClient = window.supabase.createClient(cfg.SUPABASE_URL, cfg.SUPABASE_ANON_KEY);

const state = {
  session: null,
  documents: [],
  selectedDocumentId: null,
};

function byId(id) {
  return document.getElementById(id);
}

function escapeHtml(value) {
  if (value === null || value === undefined) return '';
  return String(value)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

function renderMarkdown(text) {
  const html = typeof marked !== 'undefined' ? marked.parse(text || '', { breaks: true }) : `<p>${escapeHtml(text)}</p>`;
  return typeof DOMPurify !== 'undefined' ? DOMPurify.sanitize(html) : escapeHtml(text);
}

function showStatus(id, message, type = 'loading') {
  const el = byId(id);
  if (el) {
    el.textContent = message;
    el.className = `form-status visible ${type}`;
  }
}

function hideStatus(id) {
  const el = byId(id);
  if (el) el.className = 'form-status';
}

// ---------------------------------------------------------------------------
// Auth — Supabase Auth. Every API call below sends the Supabase access token
// as `Authorization: Bearer <token>`; the backend verifies it and Postgres
// row-level security enforces that a user only ever sees their own data.
// ---------------------------------------------------------------------------

async function getAccessToken() {
  const { data } = await supabaseClient.auth.getSession();
  return data.session ? data.session.access_token : null;
}

async function api(path, options = {}) {
  const token = await getAccessToken();
  if (!token) {
    throw new Error('Please sign in first.');
  }
  const headers = {
    ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
    Authorization: `Bearer ${token}`,
    ...(options.headers || {}),
  };
  const response = await fetch(`${cfg.API_BASE_URL}${path}`, { ...options, headers });
  if (!response.ok) {
    const data = await response.json().catch(() => ({ detail: 'Request failed' }));
    throw new Error(data.detail || 'Request failed');
  }
  const contentType = response.headers.get('content-type') || '';
  return contentType.includes('application/json') ? response.json() : response;
}

function updateAuthUI(session) {
  document.querySelectorAll('[data-auth-name]').forEach((el) => {
    el.textContent = session?.user?.email ?? 'Guest';
  });
  document.querySelectorAll('[data-requires-auth]').forEach((el) => {
    el.style.display = session ? '' : 'none';
  });
  document.querySelectorAll('[data-requires-guest]').forEach((el) => {
    el.style.display = session ? 'none' : '';
  });
}

// One popup, four modes. Each lists the other modes the user can switch to.
const AUTH_MODES = {
  signin: { title: 'Sign in to Legal AI', submit: 'Sign In', busy: 'Signing in...', links: ['signup', 'forgot'] },
  signup: { title: 'Create your account', submit: 'Create Account', busy: 'Creating account...', links: ['signin'], hint: 'Use a password of at least 6 characters.' },
  forgot: { title: 'Reset your password', submit: 'Send reset link', busy: 'Sending...', links: ['signin'], hint: "Enter your email and we'll send you a link to choose a new password." },
  reset: { title: 'Choose a new password', submit: 'Save new password', busy: 'Saving...', links: [], hint: 'Use a password of at least 6 characters.' },
};
const AUTH_LINK_TEXT = { signin: 'Back to sign in', signup: 'New here? Create an account', forgot: 'Forgot password?' };
let authMode = 'signin';

function setAuthMode(mode) {
  authMode = mode;
  const { title, submit, hint, links } = AUTH_MODES[mode];
  const needsEmail = mode !== 'reset';
  const needsPassword = mode !== 'forgot';
  byId('auth-title').textContent = title;
  byId('auth-submit').textContent = submit;
  byId('auth-hint').textContent = hint || '';
  byId('auth-email-group').style.display = needsEmail ? '' : 'none';
  byId('auth-email').disabled = !needsEmail;
  byId('auth-password-group').style.display = needsPassword ? '' : 'none';
  byId('auth-password').disabled = !needsPassword;
  byId('auth-password').value = '';
  byId('auth-password').autocomplete = mode === 'signin' ? 'current-password' : 'new-password';
  byId('auth-password-label').textContent = mode === 'reset' ? 'New password' : 'Password';
  byId('auth-links').innerHTML = links.map((m) => `<button type="button" class="auth-link" data-auth-mode="${m}">${AUTH_LINK_TEXT[m]}</button>`).join('');
  hideStatus('auth-status');
}

function authErrorMessage(error) {
  // Supabase's built-in mailer only writes to the project's own team until custom SMTP is set up.
  if (/not authorized/i.test(error.message)) return "We can't send reset emails to this address yet. Please contact the site owner.";
  return error.name === 'AuthRetryableFetchError' || /failed to fetch|load failed|networkerror/i.test(error.message)
    ? "We can't reach the sign-in service. Please check your connection and try again."
    : error.message;
}

async function handleAuthSubmit(event) {
  event.preventDefault();
  const mode = authMode;
  const email = byId('auth-email').value.trim();
  const password = byId('auth-password').value;
  const button = byId('auth-submit');
  button.disabled = true;
  showStatus('auth-status', AUTH_MODES[mode].busy, 'loading');
  try {
    const auth = supabaseClient.auth;
    const { data, error } = await {
      signin: () => auth.signInWithPassword({ email, password }),
      signup: () => auth.signUp({ email, password }),
      forgot: () => auth.resetPasswordForEmail(email, { redirectTo: `${window.location.origin}/` }),
      reset: () => auth.updateUser({ password }),
    }[mode]();
    if (error) throw error;

    if (mode === 'forgot') {
      showStatus('auth-status', 'If that email has an account, a reset link is on its way. Check your spam folder too.', 'success');
    } else if (mode === 'signup' && !data.session) {
      // Email confirmation is switched on in Supabase.
      setAuthMode('signin');
      showStatus('auth-status', 'Account created. Please confirm your email, then sign in.', 'success');
    } else {
      window.location.href = '/dashboard';
    }
  } catch (error) {
    showStatus('auth-status', authErrorMessage(error), 'error');
  } finally {
    button.disabled = false;
  }
}

async function handleSignOut() {
  await supabaseClient.auth.signOut();
  window.location.href = '/';
}

function requireAuthOrRedirect() {
  supabaseClient.auth.getSession().then(({ data }) => {
    if (!data.session) window.location.href = '/?auth=1';
  });
}

function openAuthModal(mode = 'signin') {
  const modal = byId('auth-modal');
  if (!modal) return;
  setAuthMode(mode);
  modal.classList.add('open');
  byId(mode === 'reset' ? 'auth-password' : 'auth-email').focus();
}

function closeAuthModal() {
  byId('auth-modal')?.classList.remove('open');
}

function setupAuthModal() {
  const modal = byId('auth-modal');
  if (!modal) return;
  byId('auth-form').addEventListener('submit', handleAuthSubmit);
  byId('auth-modal-close').addEventListener('click', closeAuthModal);
  byId('auth-links').addEventListener('click', (e) => {
    const link = e.target.closest('[data-auth-mode]');
    if (link) {
      setAuthMode(link.dataset.authMode);
      byId('auth-email').focus();
    }
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeAuthModal();
  });
  document.querySelectorAll('[data-open-auth]').forEach((el) => el.addEventListener('click', () => openAuthModal()));
}

// Ask before anything permanent. Resolves true only if the user confirms.
// With `typeToConfirm`, the button stays off until that exact word is typed.
function confirmDialog({ title, message, confirmLabel, typeToConfirm }) {
  return new Promise((resolve) => {
    const dialog = document.createElement('dialog');
    dialog.className = 'confirm-dialog glass-card-prominent';
    dialog.innerHTML = `
      <form method="dialog">
        <h3>${escapeHtml(title)}</h3>
        <p>${escapeHtml(message)}</p>
        ${typeToConfirm ? `<label class="form-label" for="confirm-word">Type ${escapeHtml(typeToConfirm)} to confirm</label><input class="form-input" id="confirm-word" autocomplete="off" />` : ''}
        <div class="confirm-actions">
          <button class="btn btn-secondary" value="cancel" type="button">Cancel</button>
          <button class="btn btn-danger" value="confirm" type="submit">${escapeHtml(confirmLabel)}</button>
        </div>
      </form>`;
    const confirmButton = dialog.querySelector('[value="confirm"]');
    const cancelButton = dialog.querySelector('[value="cancel"]');
    const word = dialog.querySelector('#confirm-word');
    if (word) {
      confirmButton.disabled = true;
      word.addEventListener('input', () => { confirmButton.disabled = word.value.trim() !== typeToConfirm; });
    }
    cancelButton.addEventListener('click', () => dialog.close('cancel'));
    dialog.addEventListener('close', () => {
      dialog.remove();
      resolve(dialog.returnValue === 'confirm');
    });
    document.body.appendChild(dialog);
    dialog.showModal();
    (word || cancelButton).focus();
  });
}

// ---------------------------------------------------------------------------
// Documents
// ---------------------------------------------------------------------------

async function loadDocuments(selectId) {
  try {
    const data = await api('/api/documents');
    state.documents = data.documents;
    const container = byId('document-list');
    if (container) {
      container.innerHTML = state.documents.length
        ? state.documents.map((doc) => `
            <div class="doc-list-item" data-doc-id="${doc.id}">
              <span>${escapeHtml(doc.filename)}</span>
              <span class="doc-status doc-status-${doc.upload_status}">${escapeHtml(doc.upload_status)}</span>
              <button type="button" class="btn-icon" data-delete-doc="${doc.id}" aria-label="Delete ${escapeHtml(doc.filename)}">✕</button>
            </div>
          `).join('')
        : '<div class="text-muted">No documents uploaded yet.</div>';
    }
    const analysisSelect = byId('analysis-document-select');
    if (analysisSelect) {
      const previous = analysisSelect.value;
      analysisSelect.innerHTML = state.documents.length
        ? state.documents.map((doc) => `<option value="${doc.id}">${escapeHtml(doc.filename)}</option>`).join('')
        : '<option value="">No documents uploaded yet</option>';
      if (state.documents.some((doc) => String(doc.id) === previous)) analysisSelect.value = previous;
    }
    const select = selectId ? byId(selectId) : null;
    if (select) {
      select.innerHTML = '<option value="">No document — ask about Indian law</option>'
        + state.documents.map((doc) => `<option value="${doc.id}">${escapeHtml(doc.filename)}</option>`).join('');
    }
  } catch (error) {
    console.error('Failed to load documents', error);
  }
}

async function pollDocumentReady(documentId, statusId, maxAttempts = 40, intervalMs = 2000) {
  for (let i = 0; i < maxAttempts; i++) {
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
    const data = await api(`/api/documents/${documentId}`);
    const status = data.document.upload_status;
    if (status === 'ready') return data.document;
    if (status === 'error') throw new Error('Document processing failed. Please try uploading again.');
    if (statusId) showStatus(statusId, `Processing document${'.'.repeat((i % 3) + 1)}`, 'loading');
  }
  throw new Error('Document processing timed out. Please refresh and try again.');
}

async function handleUpload(event, statusId, selectId) {
  event.preventDefault();
  const fileInput = event.target.querySelector('input[type="file"]');
  const file = fileInput.files[0];
  if (!file) return;

  const validTypes = ['.pdf', '.docx'];
  const ext = file.name.toLowerCase().slice(file.name.lastIndexOf('.'));
  if (!validTypes.includes(ext)) {
    showStatus(statusId, 'Only PDF and DOCX files are supported', 'error');
    return;
  }
  if (file.size > 10 * 1024 * 1024) {
    showStatus(statusId, 'File is too large — max 10MB', 'error');
    return;
  }

  try {
    showStatus(statusId, `Uploading ${file.name}...`, 'loading');
    const formData = new FormData();
    formData.append('file', file);
    const data = await api('/api/documents/upload', { method: 'POST', body: formData });
    state.selectedDocumentId = data.document.id;

    if (data.document.upload_status === 'processing') {
      await pollDocumentReady(data.document.id, statusId);
    }
    showStatus(statusId, `Ready: ${data.document.filename}`, 'success');
    setTimeout(() => hideStatus(statusId), 3000);
    await loadDocuments(selectId);
    const select = byId(selectId || 'analysis-document-select');
    if (select) {
      select.value = String(data.document.id);
      select.dispatchEvent(new Event('change'));
    }
    fileInput.value = '';
    fileInput.dispatchEvent(new Event('change'));
  } catch (error) {
    showStatus(statusId, error.message, 'error');
  }
}

// Show the chosen file's name in the upload box, and the original prompt when empty.
function bindFileLabel(form) {
  const input = form?.querySelector('input[type="file"]');
  const label = form?.querySelector('.form-file-text');
  if (!input || !label) return;
  const prompt = label.textContent;
  input.addEventListener('change', () => { label.textContent = input.files[0]?.name || prompt; });
}

// Confirm, delete, then refresh the list. Errors appear in place of the button.
async function confirmAndDelete(button, { name, message, path, reload }) {
  const confirmed = await confirmDialog({ title: `Delete ${name}?`, message, confirmLabel: 'Delete' });
  if (!confirmed) return;
  button.disabled = true;
  try {
    await api(path, { method: 'DELETE' });
    await reload();
  } catch (error) {
    button.disabled = false;
    const note = document.createElement('span');
    note.className = 'text-error';
    note.textContent = error.message;
    button.before(note);
    setTimeout(() => note.remove(), 6000);
  }
}

async function deleteAccount() {
  const confirmed = await confirmDialog({
    title: 'Delete your account?',
    message: 'This permanently deletes your documents, chats, generated files and login. It cannot be undone.',
    confirmLabel: 'Delete everything',
    typeToConfirm: 'DELETE',
  });
  if (!confirmed) return;
  const button = byId('delete-account-btn');
  button.disabled = true;
  button.textContent = 'Deleting...';
  try {
    await api('/api/account', { method: 'DELETE' });
    await supabaseClient.auth.signOut({ scope: 'local' });
    window.location.href = '/';
  } catch (error) {
    button.disabled = false;
    button.textContent = 'Delete my account';
    const note = document.createElement('p');
    note.className = 'text-error';
    note.textContent = error.message;
    button.after(note);
    setTimeout(() => note.remove(), 8000);
  }
}

// ---------------------------------------------------------------------------
// Chat (streaming with a non-streaming fallback)
// ---------------------------------------------------------------------------

function appendUserMessage(container, text) {
  if (!container) return;
  const empty = container.querySelector('.chatbot-empty');
  if (empty) empty.remove();
  const div = document.createElement('div');
  div.className = 'chatbot-message chatbot-message-user';
  div.innerHTML = `<div class="chatbot-bubble chatbot-bubble-user"></div>`;
  div.querySelector('.chatbot-bubble').textContent = text;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function appendStreamingMessage(container) {
  if (!container) return { appendToken: () => {}, fail: () => {}, finalize: () => '' };
  const empty = container.querySelector('.chatbot-empty');
  if (empty) empty.remove();
  const div = document.createElement('div');
  div.className = 'chatbot-message chatbot-message-assistant';
  const bubble = document.createElement('div');
  bubble.className = 'chatbot-bubble chatbot-bubble-assistant';
  const textDiv = document.createElement('div');
  textDiv.className = 'chatbot-text chatbot-thinking';
  textDiv.setAttribute('role', 'status');
  textDiv.textContent = 'Thinking…';
  const slowTimer = setTimeout(() => { textDiv.textContent = 'Still working. This can take a little longer when the site is busy…'; }, 6000);
  bubble.appendChild(textDiv);
  div.appendChild(bubble);
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
  let rawText = '';
  function stopThinking() {
    clearTimeout(slowTimer);
    textDiv.removeAttribute('role');
    textDiv.classList.remove('chatbot-thinking');
  }
  return {
    fail(message) {
      this.appendToken(`${rawText ? '\n\n' : ''}Sorry — ${message}`);
      this.finalize();
    },
    appendToken(token) {
      if (!rawText) {
        stopThinking();
        textDiv.classList.add('chatbot-streaming');
      }
      rawText += token;
      textDiv.textContent = rawText;
      container.scrollTop = container.scrollHeight;
    },
    finalize(sources) {
      if (!rawText) this.appendToken('Sorry — no answer came back. Please try again.');
      textDiv.classList.remove('chatbot-streaming');
      textDiv.classList.add('chatbot-markdown');
      textDiv.innerHTML = renderMarkdown(rawText);
      if (sources && sources.length) {
        const sourcesEl = document.createElement('div');
        sourcesEl.className = 'chatbot-sources';
        sourcesEl.innerHTML = '<div class="chatbot-sources-label">Sources</div>' + sources.map((s) => {
          const meta = s.metadata || {};
          const label = meta.section_heading || (meta.page_number ? `Page ${meta.page_number}` : 'Excerpt');
          return `<div class="chatbot-source-chip" title="${escapeHtml(s.text || '')}">${escapeHtml(label)}</div>`;
        }).join('');
        bubble.appendChild(sourcesEl);
      }
      container.scrollTop = container.scrollHeight;
      return rawText;
    },
  };
}

// Saved chats: one per document, plus one for general law questions (no document).
let historyRequest = 0;

async function loadChatHistory(container, documentId) {
  const request = ++historyRequest;
  container.innerHTML = '<div class="chatbot-empty"><p>Loading your chat…</p></div>';
  byId('clear-chat-btn').hidden = true;
  let messages = [];
  let note = 'Ask a question to get started';
  try {
    ({ messages } = await api(chatHistoryPath(documentId)));
  } catch (_) {
    note = "We couldn't load your earlier messages. You can still ask a question.";
  }
  // Ignore this result if another chat was opened, or a question asked, while it loaded.
  if (request !== historyRequest) return;
  container.innerHTML = `<div class="chatbot-empty"><p>${escapeHtml(note)}</p></div>`;
  messages.forEach(({ role, content }) => {
    if (role === 'user') {
      appendUserMessage(container, content);
    } else {
      const answer = appendStreamingMessage(container);
      answer.appendToken(content);
      answer.finalize();
    }
  });
  byId('clear-chat-btn').hidden = !messages.length;
}

function chatHistoryPath(documentId) {
  return documentId ? `/api/chat-history/${documentId}` : '/api/chat-history';
}

function bindClearChat(container, getDocumentId) {
  byId('clear-chat-btn').addEventListener('click', (e) => {
    const documentId = getDocumentId();
    confirmAndDelete(e.currentTarget, {
      name: 'this chat',
      message: 'These questions and answers will be permanently deleted.',
      path: chatHistoryPath(documentId),
      reload: async () => {
        byId('clear-chat-btn').disabled = false;
        await loadChatHistory(container, documentId);
      },
    });
  });
}

async function streamChat(endpoint, body, streaming) {
  const token = await getAccessToken();
  const response = await fetch(`${cfg.API_BASE_URL}${endpoint}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const errData = await response.json().catch(() => ({ detail: 'Request failed' }));
    throw new Error(errData.detail || 'Request failed');
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let sources = [];

  function processLines(text) {
    const lines = text.split('\n');
    const remainder = lines.pop();
    for (const line of lines) {
      if (!line.startsWith('data: ')) continue;
      try {
        const event = JSON.parse(line.slice(6));
        if (event.type === 'token') streaming.appendToken(event.content);
        else if (event.type === 'done') sources = event.sources || [];
      } catch (_) {}
    }
    return remainder;
  }

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    buffer = processLines(buffer);
  }
  if (buffer.trim()) processLines(`${buffer}\n`);
  streaming.finalize(sources);
}

async function handleAsk(event, { messagesId, inputId, documentSelectId, lawOnly = false }) {
  event.preventDefault();
  const input = byId(inputId);
  const question = input.value.trim();
  const sendButton = event.target.querySelector('[type="submit"]');
  if (!question || sendButton.disabled) return;
  input.value = '';
  sendButton.disabled = true;

  historyRequest += 1;
  const container = byId(messagesId);
  appendUserMessage(container, question);

  const documentId = documentSelectId ? byId(documentSelectId)?.value : null;
  const streaming = appendStreamingMessage(container);

  try {
    if (!lawOnly && documentId) {
      await streamChat('/api/chat/stream', { document_id: Number(documentId), question }, streaming);
    } else {
      await streamChat('/api/law/ask/stream', { question }, streaming);
    }
    byId('clear-chat-btn').hidden = false;
  } catch (error) {
    streaming.fail(error.message === 'Failed to fetch' ? "we couldn't reach the server. Please try again." : error.message);
  } finally {
    sendButton.disabled = false;
  }
}

// ---------------------------------------------------------------------------
// Clause extraction & risk analysis
// ---------------------------------------------------------------------------

function selectedAnalysisDocument() {
  const doc = state.documents.find((d) => String(d.id) === byId('analysis-document-select').value);
  if (!doc) byId('analysis-output').innerHTML = '<div class="text-error">Upload a document first.</div>';
  return doc;
}

async function runClause({ id: documentId, filename }, clauseType) {
  const output = byId('analysis-output');
  output.innerHTML = '<div class="text-muted">Analyzing clause...</div>';
  try {
    const data = await api('/api/clauses/extract', {
      method: 'POST',
      body: JSON.stringify({ document_id: documentId, clause_type: clauseType }),
    });
    output.innerHTML = `
      <div class="analysis-result">
        <p class="text-muted">${escapeHtml(filename)}</p>
        ${data.risk_level ? `<div class="analysis-risk analysis-risk-${escapeHtml(data.risk_level.toLowerCase())}">${escapeHtml(data.risk_level)} risk (AI opinion)</div>` : ''}
        ${data.snippet ? `<blockquote>${escapeHtml(data.snippet)}</blockquote>` : ''}
        <div class="chatbot-markdown">${renderMarkdown(data.explanation)}</div>
      </div>`;
  } catch (error) {
    output.innerHTML = `<div class="text-error">${escapeHtml(error.message)}</div>`;
  }
}

async function runRisk({ id: documentId, filename }) {
  const output = byId('analysis-output');
  output.innerHTML = '<div class="text-muted">Analyzing risk...</div>';
  try {
    const data = await api('/api/risk/analyze', {
      method: 'POST',
      body: JSON.stringify({ document_id: documentId }),
    });
    output.innerHTML = `
      <div class="analysis-result">
        <p class="text-muted">${escapeHtml(filename)}</p>
        ${data.risk_score ? `<div class="analysis-score">Risk score: ${data.risk_score}/10 (AI opinion)</div>` : ''}
        ${data.risk_score && data.percent_checked < 100 ? `<p class="analysis-note">This document is long. Only the first ${data.percent_checked}% was checked, so risks later in it are not included.</p>` : ''}
        <p>${escapeHtml(data.summary || '')}</p>
        <ul>${data.findings.map((f) => `<li>${escapeHtml(f)}</li>`).join('')}</ul>
      </div>`;
  } catch (error) {
    output.innerHTML = `<div class="text-error">${escapeHtml(error.message)}</div>`;
  }
}

// ---------------------------------------------------------------------------
// Document generator
// ---------------------------------------------------------------------------

const GENERATOR_COPY = {
  legal_notice: {
    placeholder: 'Example: I paid a ₹50,000 advance to ABC Contractors on 1 March 2026 for renovation work due to finish by 1 April 2026. It is now three weeks overdue and they are not responding to calls. I want to send a formal notice demanding completion within 15 days or a full refund.',
    hint: 'Describe who you’re notifying, what they did or failed to do, and what you’re demanding.',
  },
  complaint_letter: {
    placeholder: 'Example: My mobile phone was stolen from World Trade Park mall on March 24, 2026 at around 10 AM. I was watching a movie and left my phone on the seat during interval. When I returned, it was gone. The phone is an iPhone 16, black color, 128GB. I don’t have the IMEI number. There were no witnesses. I want to file a police complaint for investigation.',
    hint: 'Describe what happened, when, where, and what outcome you want (FIR, refund, resolution).',
  },
  nda: {
    placeholder: 'Example: I’m sharing product designs and pricing with a freelance developer, Priya Verma, before we sign a contract, and want to make sure she doesn’t share or use this information elsewhere.',
    hint: 'Describe what confidential information is being shared, with whom, and for how long it should stay protected.',
  },
  rental_agreement: {
    placeholder: 'Example: Renting a 2BHK flat at 14 MG Road, Pune to Rohan Mehta for ₹22,000/month, ₹44,000 security deposit, 11-month lease starting 1 September 2026, tenant pays electricity and water separately.',
    hint: 'Include property address, monthly rent, deposit, lease dates, and any special terms.',
  },
};

function updateGeneratorCopy(templateType) {
  const copy = GENERATOR_COPY[templateType];
  const textarea = byId('gen-issue');
  const hint = byId('gen-issue-hint');
  if (textarea && copy) textarea.placeholder = copy.placeholder;
  if (hint && copy) hint.textContent = copy.hint;
}

async function handleGenerate(event, forceGenerate = false) {
  event.preventDefault();
  const statusId = 'generator-status';
  try {
    showStatus(statusId, 'Analyzing your request and generating document...', 'loading');
    const payload = {
      template_type: byId('template-type').value,
      name: byId('gen-name').value.trim(),
      address: byId('gen-address').value.trim(),
      issue_description: byId('gen-issue').value.trim(),
      date: byId('gen-date').value,
      force_generate: forceGenerate,
    };
    if (!payload.name || !payload.address || !payload.issue_description || !payload.date) {
      throw new Error('Please fill in all fields');
    }
    const data = await api('/api/generate-document', { method: 'POST', body: JSON.stringify(payload) });

    if (data.status === 'mismatch') {
      showStatus(statusId, `${data.message} Click "Generate Anyway" to proceed regardless.`, 'error');
      byId('generator-force-btn').style.display = '';
      return;
    }
    if (data.status === 'needs_info') {
      showStatus(statusId, data.message, 'error');
      return;
    }

    hideStatus(statusId);
    byId('generator-force-btn').style.display = 'none';
    const preview = byId('generator-preview');
    if (preview) {
      preview.style.display = '';
      preview.querySelector('.generator-preview-text').innerHTML = renderMarkdown(data.preview);
      preview.querySelector('[data-download-url]').dataset.downloadUrl = data.download_url;
    }
    loadGenerated();
  } catch (error) {
    showStatus(statusId, error.message, 'error');
  }
}

const TEMPLATE_NAMES = { legal_notice: 'Legal Notice', complaint_letter: 'Complaint Letter', nda: 'NDA', rental_agreement: 'Rental Agreement' };

async function loadGenerated() {
  const container = byId('generated-list');
  if (!container) return;
  try {
    const { generated_documents: docs } = await api('/api/generated-documents');
    container.innerHTML = docs.length
      ? docs.map((doc) => {
        const name = TEMPLATE_NAMES[doc.template_type] || doc.template_type;
        const created = new Date(doc.created_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' });
        return `
          <div class="doc-list-item">
            <span>${escapeHtml(name)} <span class="text-muted">· ${escapeHtml(created)}</span></span>
            <span class="doc-actions">
              <button type="button" class="btn btn-secondary btn-sm" data-download-generated="${doc.id}">Download</button>
              <button type="button" class="btn-icon" data-delete-generated="${doc.id}" data-name="${escapeHtml(name)}" aria-label="Delete ${escapeHtml(name)} from ${escapeHtml(created)}">✕</button>
            </span>
          </div>`;
      }).join('')
      : '<div class="text-muted">Nothing generated yet.</div>';
  } catch (error) {
    container.innerHTML = `<div class="text-error">${escapeHtml(error.message)}</div>`;
  }
}

async function downloadGenerated(downloadPath) {
  // Open the tab during the click itself; browsers block popups opened after a wait.
  const tab = window.open('', '_blank');
  try {
    const { url } = await api(downloadPath);
    if (tab) tab.location.href = url;
    else window.location.href = url;
  } catch (error) {
    tab?.close();
    showStatus('generator-status', error.message, 'error');
  }
}

// ---------------------------------------------------------------------------
// Bootstrap
// ---------------------------------------------------------------------------

async function bootstrap() {
  const { data } = await supabaseClient.auth.getSession();
  state.session = data.session;
  updateAuthUI(state.session);

  supabaseClient.auth.onAuthStateChange((_event, session) => {
    state.session = session;
    updateAuthUI(session);
  });

  const page = document.body.dataset.page;
  if (['dashboard', 'chat', 'generator'].includes(page)) {
    requireAuthOrRedirect();
  }

  setupAuthModal();
  document.getElementById('nav-logout-btn')?.addEventListener('click', handleSignOut);

  if (page === 'landing') {
    if (arrivedFromResetLink && state.session) {
      openAuthModal('reset');
    } else if (authLinkError) {
      openAuthModal('forgot');
      showStatus('auth-status', `${authLinkError}. Please request a new link.`, 'error');
    } else if (new URLSearchParams(window.location.search).has('auth') && !state.session) {
      openAuthModal();
    }
    const question = byId('landing-question');
    if (state.session) {
      question.readOnly = false;
      question.placeholder = 'Ask any legal question...';
      byId('landing-signin-note').style.display = 'none';
    }
    byId('landing-ask-form').addEventListener('submit', (e) => {
      e.preventDefault();
      if (!state.session) return openAuthModal();
      const text = question.value.trim();
      if (text) window.location.href = `/chat#q=${encodeURIComponent(text)}`;
    });
    question.addEventListener('click', () => { if (!state.session) openAuthModal(); });
    document.querySelectorAll('#landing-suggestions [data-query]').forEach((btn) => {
      btn.addEventListener('click', () => { if (!state.session) openAuthModal(); });
    });
  }

  if (page === 'dashboard') {
    bindFileLabel(byId('upload-form'));
    if (state.session) loadChatHistory(byId('dashboard-chat-messages'), null);
    bindClearChat(byId('dashboard-chat-messages'), () => null);
    // Not awaited: the page must work while a sleeping backend wakes up.
    loadDocuments();
    document.getElementById('upload-form')?.addEventListener('submit', (e) => handleUpload(e, 'upload-status'));
    document.getElementById('dashboard-ask-form')?.addEventListener('submit', (e) =>
      handleAsk(e, { messagesId: 'dashboard-chat-messages', inputId: 'dashboard-question', lawOnly: true }));
    document.getElementById('quick-clause-button')?.addEventListener('click', () => {
      const doc = selectedAnalysisDocument();
      if (doc) runClause(doc, byId('clause-type').value);
    });
    document.getElementById('quick-risk-button')?.addEventListener('click', () => {
      const doc = selectedAnalysisDocument();
      if (doc) runRisk(doc);
    });
    document.getElementById('document-list')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-delete-doc]');
      if (!btn) return;
      const doc = state.documents.find((d) => d.id === Number(btn.dataset.deleteDoc));
      confirmAndDelete(btn, {
        name: doc ? doc.filename : 'this document',
        message: 'The file, its text and its chats will be permanently deleted.',
        path: `/api/documents/${btn.dataset.deleteDoc}`,
        reload: () => loadDocuments(),
      });
    });
    byId('delete-account-btn')?.addEventListener('click', deleteAccount);
  }

  if (page === 'chat') {
    const uploadForm = byId('chat-upload-form');
    bindFileLabel(uploadForm);
    uploadForm.querySelector('input[type="file"]').addEventListener('change', (e) => {
      if (e.target.files.length) uploadForm.requestSubmit();
    });
    // A question typed on the landing page arrives in the URL fragment, which is never sent to a server.
    const carried = new URLSearchParams(window.location.hash.slice(1)).get('q');
    if (carried) {
      byId('chat-question').value = carried;
      history.replaceState(null, '', window.location.pathname);
    }
    const select = byId('chat-document-select');
    const showChat = () => loadChatHistory(byId('chat-messages'), select.value);
    // Not awaited: the page must work while a sleeping backend wakes up. If a question
    // was asked meanwhile, leave that chat on screen.
    loadDocuments('chat-document-select').then(() => {
      if (state.session && historyRequest === 0) showChat();
    });
    select.addEventListener('change', showChat);
    bindClearChat(byId('chat-messages'), () => select.value);
    document.getElementById('chat-ask-form')?.addEventListener('submit', (e) =>
      handleAsk(e, { messagesId: 'chat-messages', inputId: 'chat-question', documentSelectId: 'chat-document-select' }));
    document.getElementById('chat-upload-form')?.addEventListener('submit', (e) => handleUpload(e, 'chat-upload-status', 'chat-document-select'));
  }

  if (page === 'generator') {
    byId('gen-date').valueAsDate = new Date();
    loadGenerated();
    byId('generated-list')?.addEventListener('click', (e) => {
      const download = e.target.closest('[data-download-generated]');
      if (download) downloadGenerated(`/api/download/${download.dataset.downloadGenerated}`);
      const del = e.target.closest('[data-delete-generated]');
      if (del) {
        confirmAndDelete(del, {
          name: `this ${del.dataset.name}`,
          message: 'The PDF will be permanently deleted. Download it first if you need a copy.',
          path: `/api/generated-documents/${del.dataset.deleteGenerated}`,
          reload: loadGenerated,
        });
      }
    });
    document.querySelectorAll('.doc-type-card').forEach((card) => {
      card.addEventListener('click', () => {
        document.querySelectorAll('.doc-type-card').forEach((c) => c.classList.remove('active'));
        card.classList.add('active');
        byId('template-type').value = card.dataset.type;
        updateGeneratorCopy(card.dataset.type);
      });
    });
    updateGeneratorCopy(byId('template-type')?.value || 'complaint_letter');
    document.getElementById('generator-form')?.addEventListener('submit', (e) => handleGenerate(e, false));
    document.getElementById('generator-force-btn')?.addEventListener('click', (e) => handleGenerate(e, true));
    document.querySelector('[data-download-url]')?.addEventListener('click', (e) => {
      downloadGenerated(e.currentTarget.dataset.downloadUrl);
    });
  }

  document.querySelectorAll('.suggestion-chip[data-query], .suggestion-card[data-query]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = byId('dashboard-question') || byId('landing-question') || byId('chat-question');
      if (target) {
        target.value = btn.dataset.query;
        target.focus();
      }
    });
  });

  document.getElementById('nav-mobile-toggle')?.addEventListener('click', () => {
    const open = document.querySelector('.nav-menu').classList.toggle('active');
    byId('nav-mobile-toggle').setAttribute('aria-expanded', String(open));
  });
}

document.addEventListener('DOMContentLoaded', bootstrap);

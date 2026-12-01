const DEFAULT_UNITS = ['HMR', 'HSS', 'HMA', 'HCP', 'UPA IGARASSU', 'UPAE PALMARES', 'UPAE BELO JARDIM', 'UPAE CARUARU', 'UPAE ARCOVERDE', 'TODAS'];

let DATA = { projects: [], history: [] };
let USERS = [];
let PROJECT_RESPONSIBLES = [];
let PROJECT_VIEWED_IDS = [];
let updateOpenedFromKanban = false;
let AUDIT_LATEST = [];
let AUDIT_UNSEEN = {};
let UNITS = DEFAULT_UNITS.slice();
let CURRENT_IS_ADMIN = false;
let CURRENT_USER_ID = null;

let currentProjectId = null;
let updateOpenedFromKanban = false;
// Versão dos arquivos do site; deve ser igual à de api/version.py (um teste confere).
const APP_VERSION = '1.2.0';
const APP_RELEASED = '2026-11-27';
let projectVersionAtOpen = null; // Para controle de concorrência
let activityVersionAtOpen = null; // Versão da atividade aberta para edição
let projectIdAtOpen = null;
let updateTasks = [];
let completedProjectsExpanded = false;

async function loadData() {
  try {
    const [projRes, histRes, usersRes, responsiblesRes, unitsRes, viewsRes] = await Promise.all([
      appApiClient.from('projects').select('*'),
      appApiClient.from('history').select('*'),
      appApiClient.from('profiles').select('id, email, full_name').eq('active', true).order('email'),
      appApiClient.from('project_responsibles').select('project_id, user_id'),
      appApiClient.from('units').select('name').order('name'),
      appApiClient.from('project_views').select('*')
    ]);

    if (projRes.error) throw projRes.error;
    if (histRes.error) throw histRes.error;
    if (usersRes.error) throw usersRes.error;
    if (responsiblesRes.error) throw responsiblesRes.error;
    if (unitsRes.error) throw unitsRes.error;
    if (viewsRes.error) throw viewsRes.error;

    DATA = { projects: projRes.data, history: histRes.data };
    USERS = usersRes.data || [];
    PROJECT_RESPONSIBLES = responsiblesRes.data || [];
    PROJECT_VIEWED_IDS = viewsRes.data || [];
    UNITS = (unitsRes.data || []).map(unit => unit.name);
    DATA.projects.forEach(project => {
      const assignedNames = PROJECT_RESPONSIBLES
        .filter(item => item.project_id === project.id)
        .map(item => {
          const user = USERS.find(candidate => candidate.id === item.user_id);
          return user?.full_name?.trim();
        })
        .filter(Boolean);
      project.responsavel = assignedNames.join(', ');
    });
  } catch(e) {
    console.error('Erro ao carregar dados da API:', e);
    showToast('Erro ao conectar com o banco de dados');
    DATA = { projects: [], history: [] };
    USERS = [];
    PROJECT_RESPONSIBLES = [];
    PROJECT_VIEWED_IDS = [];
    UNITS = DEFAULT_UNITS.slice();
  }
  init();
  if (CURRENT_USER_ID) refreshAuditWidgets();
}

function init() {
  recalculateAll();
  renderDashboard();
  renderUnitOptions();
  renderUnitList();
  filterProjects();
  renderKanban();
}

function recalculateProject(p) {
  const hist = DATA.history.filter(h => h.projeto_id === p.id);
  if (hist.length === 0) {
    p.pct = p.etapa === 'Concluído' ? 1 : Math.max(0, Math.min(1, (Number(p.percentual_conclusao) || 0) / 100));
  } else {
    const progress = hist.reduce((total, activity) => {
      const tasks = Array.isArray(activity.tarefas)
        ? activity.tarefas.filter(task => task && typeof task.texto === 'string' && task.texto.trim())
        : [];
      if (tasks.length) {
        total.completed += tasks.filter(task => task.concluida).length;
        total.units += tasks.length;
      } else {
        total.completed += activity.status_apos === 'Concluído'
          ? 1
          : activity.status_apos === 'Em andamento' ? 0.5 : 0;
        total.units += 1;
      }
      return total;
    }, { completed: 0, units: 0 });
    p.pct = Math.round((progress.completed / progress.units) * 10000) / 10000;
  }
  const today = localTodayStart();
  // Atividades com início e fim também contam para o prazo do projeto.
  const alerts = p.pct >= 1 ? { late: [], soon: [] } : projectActivityAlerts(p.id, today);
  const hasLateActivity = alerts.late.length > 0;
  const hasSoonActivity = alerts.soon.length > 0;
  p.atividades_atrasadas = alerts.late.length;
  p.atividades_atencao = alerts.soon.length;
  p.alerta_atividade = hasLateActivity
    ? { tipo: 'atrasada', ...alerts.late[0] }
    : hasSoonActivity ? { tipo: 'atencao', ...alerts.soon[0] } : null;

  if (!p.inicio || !p.fim) {
    p.dias_restantes = null;
    p.duracao = null;
    if (p.pct >= 1) p.situacao = 'CONCLUÍDO';
    else if (hasLateActivity) p.situacao = 'ATRASADO';
    else if (hasSoonActivity) p.situacao = 'ATENÇÃO';
    else p.situacao = 'PENDENTE CADASTRO';
  } else {
    const fim = new Date(p.fim + 'T00:00:00');
    const ini = new Date(p.inicio + 'T00:00:00');
    p.duracao = Math.round((fim - ini) / 86400000);
    p.dias_restantes = Math.round((fim - today) / 86400000);
    if (p.pct >= 1) p.situacao = 'CONCLUÍDO';
    else if (p.dias_restantes < 0 || hasLateActivity) p.situacao = 'ATRASADO';
    else if (p.dias_restantes <= ATTENTION_DAYS || hasSoonActivity) p.situacao = 'ATENÇÃO';
    else p.situacao = 'NO PRAZO';
  }
}

const ATTENTION_DAYS = 3;

function localTodayStart() {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return today;
}

// Uma atividade está concluída quando foi marcada como "Concluído" ou quando todas as suas tarefas foram feitas.
function isActivityDone(activity) {
  if (activity.status_apos === 'Concluído') return true;
  const tasks = Array.isArray(activity.tarefas)
    ? activity.tarefas.filter(task => task && typeof task.texto === 'string' && task.texto.trim())
    : [];
  return tasks.length > 0 && tasks.every(task => task.concluida);
}

// Situação do prazo de uma atividade. Retorna null quando ela não tem início e fim.
// estado: concluida | atrasada | atencao | andamento | futura
function activityDeadlineState(activity, today = localTodayStart()) {
  if (!activity || !activity.inicio || !activity.fim) return null;
  const ini = new Date(activity.inicio + 'T00:00:00');
  const fim = new Date(activity.fim + 'T00:00:00');
  if (isNaN(ini) || isNaN(fim)) return null;
  const dias = Math.round((fim - today) / 86400000);
  let estado;
  if (isActivityDone(activity)) estado = 'concluida';
  else if (dias < 0) estado = 'atrasada';
  else if (dias <= ATTENTION_DAYS) estado = 'atencao';
  else if (ini <= today) estado = 'andamento';
  else estado = 'futura';
  return { estado, dias_restantes: dias };
}

function projectActivityAlerts(projectId, today = localTodayStart()) {
  const late = [];
  const soon = [];
  DATA.history.forEach(activity => {
    if (activity.projeto_id !== projectId) return;
    const state = activityDeadlineState(activity, today);
    if (!state) return;
    if (state.estado === 'atrasada') late.push({ activity, dias: state.dias_restantes });
    else if (state.estado === 'atencao') soon.push({ activity, dias: state.dias_restantes });
  });
  late.sort((a, b) => a.dias - b.dias);
  soon.sort((a, b) => a.dias - b.dias);
  return { late, soon };
}

function pluralDays(n) { return n + (n === 1 ? ' dia' : ' dias'); }

function activityDeadlineLabel(state) {
  if (!state) return '';
  if (state.estado === 'atrasada') return 'Atraso na atividade · venceu há ' + pluralDays(Math.abs(state.dias_restantes));
  if (state.estado === 'atencao') return state.dias_restantes === 0 ? 'Atividade vence hoje' : 'Atividade vence em ' + pluralDays(state.dias_restantes);
  return '';
}

function shortText(text, max = 60) {
  const value = String(text || '').trim();
  return value.length > max ? value.slice(0, max - 1).trimEnd() + '…' : value;
}

// Texto curto para cartões e alertas, ex.: "Atraso na atividade: «Entregar VMs» (venceu há 3 dias)".
function projectActivityAlertText(project) {
  const alert = project.alerta_atividade;
  if (!alert) return '';
  const name = '«' + shortText(alert.activity.descricao || alert.activity.atualizacao) + '»';
  if (alert.tipo === 'atrasada') return 'Atraso na atividade: ' + name + ' (venceu há ' + pluralDays(Math.abs(alert.dias)) + ')';
  return 'Atividade perto de vencer: ' + name + ' (' + (alert.dias === 0 ? 'vence hoje' : 'vence em ' + pluralDays(alert.dias)) + ')';
}

function recalculateAll() { DATA.projects.forEach(recalculateProject); }

function pctColor(pct) {
  if (pct >= 1) return 'bg-emerald-500';
  if (pct >= 0.5) return 'bg-brand-500';
  if (pct > 0) return 'bg-amber-500';
  return 'bg-slate-300';
}

function situacaoBadge(s) {
  return ({ 'NO PRAZO':'bg-emerald-100 text-emerald-800','ATENÇÃO':'bg-amber-100 text-amber-800','ATRASADO':'bg-red-100 text-red-800','CONCLUÍDO':'bg-blue-100 text-blue-800','PENDENTE CADASTRO':'bg-slate-100 text-slate-600' })[s] || 'bg-slate-100 text-slate-600';
}

function prioridadeBadge(p) {
  return ({ 'Alta':'bg-red-100 text-red-700','Média':'bg-amber-100 text-amber-700','Baixa':'bg-slate-100 text-slate-600' })[p] || 'bg-slate-100 text-slate-600';
}

function statusBadge(s) {
  return ({ 'Concluído':'bg-emerald-100 text-emerald-800','Em andamento':'bg-brand-100 text-brand-800','Em validação':'bg-violet-100 text-violet-800','Em espera':'bg-slate-100 text-slate-600','Não iniciado':'bg-slate-100 text-slate-500','Aguardando terceiro':'bg-orange-100 text-orange-800','Bloqueado':'bg-red-100 text-red-700','No prazo':'bg-emerald-100 text-emerald-800','Atrasado':'bg-red-100 text-red-800','Pausado':'bg-slate-100 text-slate-600' })[s] || 'bg-slate-100 text-slate-600';
}

function frenteFromId(id) {
  if (id.startsWith('PROJ')) return 'Projetos';
  if (id.startsWith('INFRA')) return 'Infraestrutura';
  if (id.startsWith('TREINA')) return 'Treinamentos';
  if (id.startsWith('DESAF')) return 'Desafios';
  return 'Outros';
}

function projectType(project) {
  return project.tipo || frenteFromId(project.id);
}

function projectIdPrefix(type) {
  return ({
    'Projetos': 'PROJ',
    'Infraestrutura': 'INFRA',
    'Treinamentos': 'TREINA',
    'Desafios': 'DESAF',
    'Outros': 'OUTR'
  })[type] || 'OUTR';
}

function nextProjectId(type, excludedProjectId = null) {
  const prefix = projectIdPrefix(type);
  const idPattern = new RegExp('^' + prefix + '-(\\d+)$', 'i');
  const maxSequence = DATA.projects.reduce((max, project) => {
    if (project.id === excludedProjectId) return max;
    const match = String(project.id || '').match(idPattern);
    return match ? Math.max(max, Number(match[1])) : max;
  }, 0);
  return prefix + '-' + String(maxSequence + 1).padStart(2, '0');
}

function updateGeneratedProjectId() {
  const mode = document.getElementById('proj-mode').value;
  const type = document.getElementById('proj-tipo').value;
  if (mode === 'new') {
    document.getElementById('proj-id').value = nextProjectId(type);
  } else if (mode === 'edit') {
    const originalProject = DATA.projects.find(project => project.id === projectIdAtOpen);
    if (!originalProject) return;
    document.getElementById('proj-id').value = type === projectType(originalProject)
      ? originalProject.id
      : nextProjectId(type, originalProject.id);
  }
}

function formatDate(d) {
  if (!d) return '—';
  const [y,m,day] = d.split('-');
  return day + '/' + m + '/' + y;
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[char]);
}

function inlineJsArgument(value) {
  return escapeHtml(JSON.stringify(String(value ?? '')));
}

function badge(className, label) {
  return '<span class="' + className + ' px-2 py-1 rounded-full text-xs font-medium">' + escapeHtml(label) + '</span>';
}

function formatPct(p) { return Math.round((p||0)*100) + '%'; }
function todayISO() { return new Date().toISOString().slice(0,10); }
function showToast(msg) {
  document.getElementById('toast-msg').textContent = msg;
  const t = document.getElementById('toast');
  t.classList.remove('hidden');
  setTimeout(() => t.classList.add('hidden'), 2500);
}

// ========== AUTHENTICATION SYSTEM ==========
let authMode = 'login'; // 'login' or 'signup'

async function checkUserSession() {
  const overlay = document.getElementById('login-overlay');

  if (new URLSearchParams(window.location.search).has('reset_token')) {
    overlay.classList.add('hidden');
    openPasswordModal(true);
    return;
  }

  const { data: { session } } = await appApiClient.auth.getSession();
  if (session) {
    const approved = await checkAdminStatus();
    if (!approved) {
      await appApiClient.auth.signOut();
      CURRENT_USER_ID = null;
      document.getElementById('current-user-name').textContent = '';
      document.getElementById('current-user-name').classList.add('hidden');
      overlay.classList.remove('hidden', 'opacity-0', 'pointer-events-none');
      document.getElementById('pending-users-alert').classList.add('hidden');
      DATA = { projects: [], history: [] };
      USERS = [];
      PROJECT_RESPONSIBLES = [];
      PROJECT_VIEWED_IDS = [];
      CURRENT_USER_ID = null;
      CURRENT_IS_ADMIN = false;
      init();
      showToast(approved === false
        ? 'Cadastro pendente de aprovação pelo administrador.'
        : approved === 'inactive'
          ? 'Esta conta está inativa. Solicite a reativação a um administrador.'
          : 'Não foi possível verificar a aprovação. Tente novamente.');
      return;
    }
    overlay.classList.add('opacity-0', 'pointer-events-none');
    setTimeout(() => overlay.classList.add('hidden'), 300);
    await loadData();
    if (CURRENT_IS_ADMIN) await loadPendingUsers();
  } else {
    overlay.classList.remove('hidden', 'opacity-0', 'pointer-events-none');
    DATA = { projects: [], history: [] };
    USERS = [];
    PROJECT_RESPONSIBLES = [];
    PROJECT_VIEWED_IDS = [];
    CURRENT_IS_ADMIN = false;
    CURRENT_USER_ID = null;
    document.getElementById('pending-users-alert').classList.add('hidden');
    document.getElementById('btn-admin').classList.add('hidden');
    document.getElementById('btn-admin').classList.remove('flex');
    document.getElementById('btn-admin-mobile').classList.add('hidden');
    document.getElementById('mobile-nav-items').classList.replace('grid-cols-7', 'grid-cols-6');
    document.getElementById('current-user-name').textContent = '';
    document.getElementById('current-user-name').classList.add('hidden');
    init();
  }
}

function toggleAuthMode() {
  authMode = authMode === 'login' ? 'signup' : 'login';
  const title = document.getElementById('auth-title');
  const subtitle = document.getElementById('auth-subtitle');
  const submitBtn = document.getElementById('auth-submit');
  const toggleText = document.getElementById('auth-toggle-text');
  const toggleBtn = document.getElementById('auth-toggle-btn');

  if (authMode === 'signup') {
    title.textContent = 'Criar Conta';
    subtitle.textContent = 'Cadastre-se para acessar o sistema';
    submitBtn.textContent = 'Cadastrar';
    toggleText.textContent = 'Já tem conta?';
    toggleBtn.textContent = 'Faça login';
    document.getElementById('forgot-password-btn').classList.add('hidden');
  } else {
    title.textContent = 'Bem-vindo';
    subtitle.textContent = 'Faça login para acessar o Monitoramento de Projetos';
    submitBtn.textContent = 'Entrar';
    toggleText.textContent = 'Não tem conta?';
    toggleBtn.textContent = 'Cadastre-se';
    document.getElementById('forgot-password-btn').classList.remove('hidden');
  }
}

async function handleAuthSubmit(e) {
  e.preventDefault();
  const email = document.getElementById('auth-email').value;
  const password = document.getElementById('auth-password').value;
  const submitBtn = document.getElementById('auth-submit');

  submitBtn.disabled = true;
  submitBtn.textContent = 'Processando...';

  try {
    if (authMode === 'login') {
      const { data, error } = await appApiClient.auth.signInWithPassword({ email, password });
      if (error) throw error;
    } else {
      const { data, error } = await appApiClient.auth.signUp({ email, password });
      if (error) throw error;
      showToast('Cadastro recebido. Confirme o e-mail, se solicitado, e aguarde aprovação do administrador.');
    }
    await checkUserSession();
  } catch (error) {
    showToast(error.message);
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = authMode === 'login' ? 'Entrar' : 'Cadastrar';
  }
}

const RESET_COOLDOWN_SECONDS = 60;
let resetRequestInFlight = false;

// Bloqueia o botão enquanto o pedido está em andamento e por um tempo depois,
// para que cliques repetidos não gerem vários e-mails (só o último link funcionaria).
function startResetCooldown(button, label) {
  let remaining = RESET_COOLDOWN_SECONDS;
  button.disabled = true;
  const tick = () => {
    if (remaining <= 0) {
      button.disabled = false;
      button.textContent = label;
      return;
    }
    button.textContent = 'Reenviar em ' + remaining + 's';
    remaining -= 1;
    setTimeout(tick, 1000);
  };
  tick();
}

async function requestPasswordReset() {
  const button = document.getElementById('forgot-password-btn');
  if (resetRequestInFlight || button.disabled) return;
  const email = document.getElementById('auth-email').value.trim();
  if (!email) return showToast('Informe seu e-mail para receber o link de redefinição');

  const label = button.textContent;
  resetRequestInFlight = true;
  button.disabled = true;
  button.textContent = 'Enviando…';
  showToast('Enviando o link de redefinição. Aguarde, pode levar alguns segundos.');

  try {
    const { error } = await appApiClient.auth.resetPasswordForEmail(email, {
      redirectTo: window.location.origin + window.location.pathname
    });
    if (error) {
      button.disabled = false;
      button.textContent = label;
      return showToast('Erro ao solicitar redefinição: ' + error.message);
    }
    showToast('Se o e-mail estiver cadastrado, você receberá um link para redefinir a senha. Use o link do e-mail mais recente.');
    startResetCooldown(button, label);
  } finally {
    resetRequestInFlight = false;
  }
}

function openPasswordModal(recovery = false) {
  const modal = document.getElementById('password-modal');
  document.getElementById('password-modal-title').textContent = recovery ? 'Definir nova senha' : 'Alterar senha';
  document.getElementById('password-modal-description').textContent = recovery
    ? 'Escolha uma nova senha para sua conta.'
    : 'Use pelo menos 12 caracteres para proteger sua conta.';
  document.getElementById('password-modal-cancel').classList.toggle('hidden', recovery);
  // Pelo link de redefinição não há senha atual; na troca normal ela é obrigatória.
  document.getElementById('current-password-field').classList.toggle('hidden', recovery);
  document.getElementById('current-password').required = !recovery;
  modal.classList.remove('hidden');
  document.getElementById(recovery ? 'new-password' : 'current-password').focus();
}

function closePasswordModal() {
  document.getElementById('password-modal').classList.add('hidden');
  document.getElementById('password-form').reset();
}

async function saveOwnPassword(event) {
  event.preventDefault();
  const recovery = new URLSearchParams(window.location.search).has('reset_token');
  const password = document.getElementById('new-password').value;
  const confirmation = document.getElementById('new-password-confirm').value;
  const currentPassword = document.getElementById('current-password').value;
  if (!recovery && !currentPassword) return showToast('Informe a senha atual.');
  if (password.length < 12) return showToast('A senha deve ter pelo menos 12 caracteres.');
  if (password !== confirmation) return showToast('As senhas não coincidem.');

  const { error } = await appApiClient.auth.updateUser(recovery ? { password } : { password, current_password: currentPassword });
  if (error) return showToast('Erro ao alterar senha: ' + error.message);
  closePasswordModal();
  if (recovery) {
    document.getElementById('login-overlay').classList.remove('hidden', 'opacity-0', 'pointer-events-none');
  }
  showToast('Senha alterada com sucesso.');
}

async function handleLogout() {
  try {
    const { error } = await appApiClient.auth.signOut();
    if (error) throw error;
    showToast('Sessão encerrada com sucesso');
    await checkUserSession();
  } catch (error) {
    showToast('Erro ao sair: ' + error.message);
  }
}

// ========== ADMIN LOGIC ==========
async function checkAdminStatus() {
  const adminButton = document.getElementById('btn-admin');
  const mobileAdminButton = document.getElementById('btn-admin-mobile');
  const mobileNavItems = document.getElementById('mobile-nav-items');
  const userName = document.getElementById('current-user-name');
  CURRENT_IS_ADMIN = false;
  adminButton.classList.add('hidden');
  adminButton.classList.remove('flex');
  mobileAdminButton.classList.add('hidden');
  mobileNavItems.classList.replace('grid-cols-7', 'grid-cols-6');
  userName.textContent = '';
  userName.classList.add('hidden');

  const { data: { user }, error: userError } = await appApiClient.auth.getUser();
  if (userError) {
    console.error('Erro ao identificar usuário:', userError);
    return null;
  }
  if (!user) return null;
  CURRENT_USER_ID = user.id;
  userName.textContent = user.full_name?.trim() || user.email || 'Usuário';
  userName.classList.remove('hidden');

  const { data, error } = await appApiClient
    .from('profiles')
    .select('role, approved, active')
    .eq('id', user.id)
    .maybeSingle();

  if (error) {
    console.error('Erro ao verificar aprovação do perfil:', error);
    return null;
  }

  if (!data || data.approved !== true) return false;
  if (data.active !== true) return 'inactive';

  if (data && data.role === 'admin') {
    CURRENT_IS_ADMIN = true;
    adminButton.classList.remove('hidden');
    adminButton.classList.add('flex');
    mobileAdminButton.classList.remove('hidden');
    mobileAdminButton.classList.add('flex');
    mobileNavItems.classList.replace('grid-cols-6', 'grid-cols-7');
  }
  return true;
}

function openAdminModal() {
  if (!CURRENT_IS_ADMIN) return showToast('Acesso permitido somente a administradores');
  document.getElementById('admin-modal').classList.remove('hidden');
  loadAdminList();
  loadPendingUsers();
  renderUnitList();
}

function closeAdminModal() {
  document.getElementById('admin-modal').classList.add('hidden');
}

async function loadAdminList() {
  const list = document.getElementById('user-list');
  const { data, error } = await appApiClient.functions.invoke('manage-users', { body: { action: 'list' } });
  if (error || !data?.users) {
    console.error('Erro ao carregar usuários:', error || data?.error);
    list.innerHTML = '<tr><td colspan="4" class="px-4 py-3 text-slate-500">Não foi possível carregar. Configure a função manage-users.</td></tr>';
    showToast('Erro ao carregar usuários');
    return;
  }

  list.innerHTML = data.users.map(user => `
    <tr class="hover:bg-slate-50 transition">
      <td class="px-3 py-3"><p class="font-medium text-slate-800">${escapeHtml(user.full_name || 'Sem nome')}</p><p class="text-xs text-slate-500">${escapeHtml(user.email || '')}</p></td>
      <td class="px-3 py-3 text-slate-700">${user.role === 'admin' ? 'Administrador' : 'Usuário'}</td>
      <td class="px-3 py-3"><span class="text-xs ${user.active ? 'text-emerald-700' : user.approved ? 'text-red-700' : 'text-amber-700'}">${user.active ? (user.approved ? 'Ativo' : 'Pendente') : 'Inativo'}</span></td>
      <td class="px-3 py-3"><div class="flex flex-wrap gap-1">
        <button type="button" onclick="openUserEditModal(${inlineJsArgument(user.id)}, ${inlineJsArgument(user.full_name || '')}, ${inlineJsArgument(user.email || '')}, ${inlineJsArgument(user.role)})" class="px-2 py-1 rounded border border-slate-200 text-xs hover:bg-slate-50">Editar</button>
        <button type="button" onclick="sendUserPasswordReset(${inlineJsArgument(user.email || '')}, this)" class="px-2 py-1 rounded border border-slate-200 text-xs hover:bg-slate-50 disabled:opacity-50 disabled:cursor-not-allowed">Enviar acesso</button>
        ${user.id !== CURRENT_USER_ID ? `<button type="button" onclick="setUserActive(${inlineJsArgument(user.id)}, ${!user.active})" class="px-2 py-1 rounded border border-slate-200 text-xs hover:bg-slate-50">${user.active ? 'Inativar' : 'Ativar'}</button><button type="button" onclick="deleteUser(${inlineJsArgument(user.id)}, ${inlineJsArgument(user.email || '')})" class="px-2 py-1 rounded border border-red-200 text-xs text-red-700 hover:bg-red-50">Excluir</button>` : ''}
      </div></td>
    </tr>
  `).join('');
}

function openUserEditModal(userId, fullName, email, role) {
  document.getElementById('edit-user-id').value = userId;
  document.getElementById('edit-user-name').value = fullName;
  document.getElementById('edit-user-email').value = email;
  document.getElementById('edit-user-role').value = role;
  document.getElementById('user-edit-modal').classList.remove('hidden');
}

function closeUserEditModal() {
  document.getElementById('user-edit-modal').classList.add('hidden');
}

async function manageUser(payload, successMessage) {
  if (!CURRENT_IS_ADMIN) return showToast('Gestão de usuários exige um administrador conectado.');
  const { data, error } = await appApiClient.functions.invoke('manage-users', { body: payload });
  if (error || data?.error) {
    let message = data?.error;
    if (!message && error?.context?.json) {
      try {
        const responseBody = await error.context.clone().json();
        message = responseBody?.error || responseBody?.message;
      } catch {
        // The function may return a non-JSON error response.
      }
    }
    message ||= error?.context?.status
      ? `${error.message} (HTTP ${error.context.status})`
      : error?.message || 'Erro inesperado';
    console.error('Erro na gestão de usuários:', error || message);
    return showToast('Não foi possível concluir: ' + message);
  }
  showToast(successMessage);
  await loadAdminList();
  return data;
}

async function createManagedUser(event) {
  event.preventDefault();
  const fullName = document.getElementById('new-user-name').value.trim();
  const email = document.getElementById('new-user-email').value.trim().toLowerCase();
  const role = document.getElementById('new-user-role').value;
  if (!fullName || !email) return showToast('Informe nome e e-mail.');
  const result = await manageUser({ action: 'create', full_name: fullName, email, role }, 'Usuário cadastrado sem envio de e-mail.');
  if (result) document.getElementById('user-create-form').reset();
}

async function saveManagedUser(event) {
  event.preventDefault();
  const userId = document.getElementById('edit-user-id').value;
  const fullName = document.getElementById('edit-user-name').value.trim();
  const email = document.getElementById('edit-user-email').value.trim().toLowerCase();
  const role = document.getElementById('edit-user-role').value;
  const result = await manageUser({ action: 'update', id: userId, full_name: fullName, email, role }, 'Usuário atualizado.');
  if (result) closeUserEditModal();
}

async function setUserActive(userId, active) {
  const verb = active ? 'reativar' : 'inativar';
  if (!confirm(`Confirma ${verb} este usuário?`)) return;
  await manageUser({ action: active ? 'activate' : 'deactivate', id: userId }, active ? 'Usuário reativado.' : 'Usuário inativado.');
}

async function deleteUser(userId, email) {
  if (!confirm(`Excluir permanentemente a conta ${email}? Esta ação não pode ser desfeita.`)) return;
  await manageUser({ action: 'delete', id: userId }, 'Usuário excluído.');
}

const accessSendsInFlight = new Set();
const accessSentAt = new Map();

// O envio do e-mail pode demorar alguns segundos. Sem este bloqueio, cada clique extra
// gerava outro e-mail e invalidava o link do anterior (só o último funciona).
async function sendUserPasswordReset(email, button) {
  const key = String(email).toLowerCase();
  if (accessSendsInFlight.has(key)) return;
  const sentAgo = Math.round((Date.now() - (accessSentAt.get(key) || 0)) / 1000);
  if (sentAgo < RESET_COOLDOWN_SECONDS) {
    return showToast('O link já foi enviado para ' + email + ' há ' + sentAgo + 's. Aguarde 1 minuto antes de reenviar.');
  }
  if (!confirm(`Enviar para ${email} um link para definir ou redefinir a senha?`)) return;

  accessSendsInFlight.add(key);
  const label = button ? button.textContent : '';
  if (button) { button.disabled = true; button.textContent = 'Enviando…'; }
  showToast('Enviando o link para ' + email + '. Aguarde, pode levar alguns segundos.');
  try {
    const result = await manageUser({ action: 'send_access', email }, 'Link enviado para ' + email + '. Peça ao usuário para usar o e-mail mais recente.');
    if (result) accessSentAt.set(key, Date.now());
  } finally {
    accessSendsInFlight.delete(key);
    if (button && button.isConnected) { button.disabled = false; button.textContent = label; }
  }
}

async function loadPendingUsers() {
  if (!CURRENT_IS_ADMIN) return;
  const list = document.getElementById('pending-users-list');
  const empty = document.getElementById('pending-users-empty');
  const alert = document.getElementById('pending-users-alert');
  const alertText = document.getElementById('pending-users-alert-text');
  const { data, error } = await appApiClient
    .from('profiles')
    .select('id, email, full_name')
    .eq('approved', false)
    .eq('active', true)
    .order('email');

  if (error) {
    console.error('Erro ao carregar cadastros pendentes:', error);
    showToast('Erro ao verificar cadastros pendentes');
    return;
  }

  const pending = data || [];
  alert.classList.toggle('hidden', pending.length === 0);
  empty.classList.toggle('hidden', pending.length > 0);
  alertText.textContent = pending.length === 1
    ? 'Há 1 cadastro aguardando aprovação.'
    : `Há ${pending.length} cadastros aguardando aprovação.`;
  list.innerHTML = pending.map(user => `
    <li class="flex flex-col sm:flex-row sm:items-center justify-between gap-2 px-3 py-3">
      <div class="min-w-0">
        <p class="text-sm font-medium text-slate-800">${escapeHtml(user.full_name || 'Sem nome')}</p>
        <p class="text-xs text-slate-500">${escapeHtml(user.email || '')}</p>
      </div>
      <button type="button" onclick="approveUser(${inlineJsArgument(user.id)})" class="shrink-0 rounded-md bg-emerald-700 px-3 py-2 text-sm font-medium text-white hover:bg-emerald-600">Aprovar</button>
    </li>
  `).join('');
}

async function approveUser(userId) {
  if (!CURRENT_IS_ADMIN) return showToast('Aprovação disponível somente para administradores');
  const { data, error } = await appApiClient
    .from('profiles')
    .update({ approved: true })
    .eq('id', userId)
    .eq('approved', false)
    .select('id')
    .maybeSingle();

  if (error) {
    console.error('Erro ao aprovar cadastro:', error);
    return showToast('Erro ao aprovar cadastro: ' + error.message);
  }
  if (!data) return showToast('Cadastro não encontrado ou sem permissão para aprovar.');
  showToast('Cadastro aprovado. O usuário já pode entrar.');
  await loadPendingUsers();
}

function renderUnitOptions(selectedValues = []) {
  const container = document.getElementById('proj-unidades-list');
  const options = Array.from(new Set([...UNITS, ...selectedValues]));
  const selected = new Set(selectedValues);
  container.innerHTML = options.map(unit => `
    <label class="flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm text-slate-700 hover:bg-slate-50">
      <input type="checkbox" name="project-units" value="${escapeHtml(unit)}" class="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500" ${selected.has(unit) ? 'checked' : ''} onchange="handleUnitSelection(event)">
      <span>${escapeHtml(unit)}</span>
    </label>
  `).join('');
}

function selectedUnitNames() {
  return Array.from(document.querySelectorAll('#proj-unidades-list input[name="project-units"]:checked'))
    .map(input => input.value);
}

function handleUnitSelection(event) {
  if (event.target.value !== 'TODAS' && event.target.checked) {
    const allUnits = document.querySelector('#proj-unidades-list input[name="project-units"][value="TODAS"]');
    if (allUnits) allUnits.checked = false;
  } else if (event.target.value === 'TODAS' && event.target.checked) {
    document.querySelectorAll('#proj-unidades-list input[name="project-units"]').forEach(input => {
      if (input.value !== 'TODAS') input.checked = false;
    });
  }
}

function renderUnitList() {
  const list = document.getElementById('unit-list');
  list.innerHTML = UNITS.map(unit => `
    <li class="flex items-center justify-between gap-3 px-3 py-2 text-sm">
      <span class="text-slate-700">${escapeHtml(unit)}</span>
      <button type="button" onclick="editUnit(${inlineJsArgument(unit)})" class="px-2 py-1 text-brand-700 hover:bg-brand-50 rounded" aria-label="Editar ${escapeHtml(unit)}">Editar</button>
    </li>
  `).join('');
}

function editUnit(name) {
  document.getElementById('unit-name').value = name;
  document.getElementById('unit-original-name').value = name;
  document.getElementById('unit-submit').textContent = 'Salvar unidade';
  document.getElementById('unit-cancel').classList.remove('hidden');
  document.getElementById('unit-name').focus();
}

function cancelUnitEdit() {
  document.getElementById('unit-name').value = '';
  document.getElementById('unit-original-name').value = '';
  document.getElementById('unit-submit').textContent = 'Adicionar unidade';
  document.getElementById('unit-cancel').classList.add('hidden');
}

async function saveUnit(event) {
  event.preventDefault();
  if (!CURRENT_IS_ADMIN) return showToast('Somente administradores podem gerenciar unidades');
  const name = document.getElementById('unit-name').value.trim().toUpperCase();
  const originalName = document.getElementById('unit-original-name').value;
  if (!name) return;
  if (UNITS.some(unit => unit.toLowerCase() === name.toLowerCase() && unit !== originalName)) {
    return showToast('Essa unidade já está cadastrada');
  }

  try {
    if (originalName) {
      const { data, error } = await appApiClient.rpc('rename_unit', {
        p_old_name: originalName,
        p_new_name: name
      });
      if (error) throw error;
      if (!data) throw new Error('Unidade não encontrada ou sem permissão de edição.');
      UNITS = UNITS.map(unit => unit === originalName ? name : unit);
      DATA.projects.forEach(project => {
        const projectUnits = (project.unidades || '').split(/[;,/]/).map(unit => unit.trim());
        if (projectUnits.includes(originalName)) {
          project.unidades = projectUnits.map(unit => unit === originalName ? name : unit).filter(Boolean).join(', ');
        }
      });
    } else {
      const { error } = await appApiClient.from('units').insert({ name });
      if (error) throw error;
      UNITS.push(name);
    }
    UNITS.sort((a, b) => a.localeCompare(b, 'pt-BR'));
    cancelUnitEdit();
    renderUnitList();
    renderUnitOptions(selectedUnitNames().map(unit => unit === originalName ? name : unit));
    showToast(originalName ? 'Unidade atualizada' : 'Unidade adicionada');
  } catch (error) {
    console.error('Erro ao salvar unidade:', error);
    showToast('Erro ao salvar unidade: ' + error.message);
  }
}

// Adicionar listener ao carregar a página
document.addEventListener('DOMContentLoaded', () => {
  document.getElementById('auth-form').addEventListener('submit', handleAuthSubmit);
  document.getElementById('password-form').addEventListener('submit', saveOwnPassword);
  document.getElementById('user-create-form').addEventListener('submit', createManagedUser);
  document.getElementById('user-edit-form').addEventListener('submit', saveManagedUser);
  appApiClient?.auth.onAuthStateChange(event => {
    if (event === 'PASSWORD_RECOVERY') openPasswordModal(true);
  });
  document.getElementById('proj-tipo').addEventListener('change', updateGeneratedProjectId);
  checkUserSession();
});

// ========== PROJECTS RENDERING ==========
function renderDashboard() {
  const projects = DATA.projects;
  const total = projects.length;
  const concluidos = projects.filter(p => p.situacao === 'CONCLUÍDO').length;
  const noPrazo = projects.filter(p => p.situacao === 'NO PRAZO').length;
  const atencao = projects.filter(p => p.situacao === 'ATENÇÃO').length;
  const atrasados = projects.filter(p => p.situacao === 'ATRASADO').length;
  const pendente = projects.filter(p => p.situacao === 'PENDENTE CADASTRO').length;
  const mediaPct = total ? projects.reduce((s,p) => s + (p.pct||0), 0) / total : 0;

  const kpis = [
    { label:'Total', value:total, color:'text-slate-800', bg:'bg-white' },
    { label:'Concluídos', value:concluidos, color:'text-emerald-600', bg:'bg-emerald-50' },
    { label:'No Prazo', value:noPrazo, color:'text-brand-600', bg:'bg-brand-50' },
    { label:'Atenção', value:atencao, color:'text-amber-600', bg:'bg-amber-50' },
    { label:'Pend. Cadastro', value:pendente, color:'text-slate-500', bg:'bg-slate-50' },
    { label:'% Médio', value:formatPct(mediaPct), color:'text-violet-600', bg:'bg-violet-50' },
  ];
  document.getElementById('kpi-cards').innerHTML = kpis.map(k =>
    '<div class="' + k.bg + ' rounded-2xl p-4 border border-slate-100 shadow-sm"><p class="text-xs font-medium text-slate-500 mb-1">' + k.label + '</p><p class="text-2xl font-bold ' + k.color + '">' + k.value + '</p></div>'
  ).join('');

  const situacoes = [
    { label:'No Prazo', count:noPrazo, color:'bg-emerald-500' },
    { label:'Atenção', count:atencao, color:'bg-amber-500' },
    { label:'Concluído', count:concluidos, color:'bg-blue-500' },
    { label:'Pendente', count:pendente, color:'bg-slate-400' },
    { label:'Atrasado', count:atrasados, color:'bg-red-500' },
  ];
  document.getElementById('chart-situacao').innerHTML = situacoes.map(s => {
    const pct = total ? (s.count/total*100) : 0;
    return '<div><div class="flex justify-between text-sm mb-1"><span class="text-slate-600">' + s.label + '</span><span class="font-medium text-slate-800">' + s.count + '</span></div><div class="h-2 bg-slate-100 rounded-full overflow-hidden"><div class="h-full ' + s.color + ' progress-bar rounded-full" style="width:' + pct + '%"></div></div></div>';
  }).join('');

  const frentes = ['Projetos','Infraestrutura','Treinamentos','Desafios','Outros'];
  document.getElementById('chart-frente').innerHTML = frentes.map(f => {
    const items = projects.filter(p => projectType(p) === f);
    const avg = items.length ? items.reduce((s,p)=>s+(p.pct||0),0)/items.length : 0;
    return '<div><div class="flex justify-between text-sm mb-1"><span class="text-slate-600">' + f + ' <span class="text-slate-400">(' + items.length + ')</span></span><span class="font-medium">' + formatPct(avg) + '</span></div><div class="h-2.5 bg-slate-100 rounded-full overflow-hidden"><div class="h-full ' + pctColor(avg) + ' progress-bar rounded-full" style="width:' + (avg*100) + '%"></div></div></div>';
  }).join('');

  const exec = projects.filter(p => ['Em andamento','Em validação','Aguardando terceiro'].includes(p.etapa));
  document.getElementById('em-execucao').innerHTML = exec.length ? exec.map(p =>
    '<button onclick="openModal(' + inlineJsArgument(p.id) + ')" class="w-full text-left p-3 rounded-xl hover:bg-slate-50 border border-slate-100 transition"><div class="flex items-center justify-between gap-2"><span class="font-mono text-xs text-brand-600">' + escapeHtml(p.id) + '</span>' + badge(statusBadge(p.etapa), p.etapa || '—') + '</div><p class="text-sm text-slate-700 mt-1 line-clamp-1">' + escapeHtml(p.nome) + '</p><div class="mt-2 h-1.5 bg-slate-100 rounded-full overflow-hidden"><div class="h-full ' + pctColor(p.pct) + ' rounded-full" style="width:' + ((p.pct||0)*100) + '%"></div></div></button>'
  ).join('') : '<p class="text-sm text-slate-400">Nenhum projeto em execução no momento.</p>';

  renderPortfolioAlerts(projects);
  renderProjectNotices();
  renderDashboardChanges();
}

function renderPortfolioAlerts(projects) {
  const alerts = projects.filter(project => project.situacao === 'ATENÇÃO' || project.situacao === 'ATRASADO');
  const overdueCount = alerts.filter(project => project.situacao === 'ATRASADO').length;
  const attentionCount = alerts.length - overdueCount;
  document.getElementById('portfolio-alert-summary').innerHTML =
    '<span class="rounded-full bg-red-100 px-2 py-1 text-xs font-medium text-red-800">' + overdueCount + (overdueCount === 1 ? ' atrasado' : ' atrasados') + '</span>' +
    '<span class="rounded-full bg-amber-100 px-2 py-1 text-xs font-medium text-amber-800">' + attentionCount + ' em atenção</span>';
  document.getElementById('alertas').innerHTML = alerts.length
    ? alerts.map(renderPortfolioAlertCard).join('')
    : '<p class="text-sm text-slate-400">Nenhum projeto atrasado ou em atenção.</p>';
}

function renderPortfolioAlertCard(project) {
  const pendingTasks = DATA.history.reduce((count, update) => {
    if (update.projeto_id !== project.id || !Array.isArray(update.tarefas)) return count;
    return count + update.tarefas.filter(task => !task.concluida).length;
  }, 0);
  const overdue = project.situacao === 'ATRASADO';
  const cardStyle = overdue ? 'border-red-200 bg-red-50/60 hover:border-red-300' : 'border-amber-200 bg-amber-50/60 hover:border-amber-300';
  const deadline = project.dias_restantes === null
    ? 'Sem prazo definido'
    : project.dias_restantes < 0
      ? 'Atrasado há ' + Math.abs(project.dias_restantes) + (Math.abs(project.dias_restantes) === 1 ? ' dia' : ' dias')
      : project.dias_restantes === 0 ? 'Vence hoje' : 'Vence em ' + project.dias_restantes + (project.dias_restantes === 1 ? ' dia' : ' dias');

  return '<button type="button" onclick="openModal(' + inlineJsArgument(project.id) + ')" class="w-full min-w-0 rounded-lg border p-3 text-left transition hover:shadow-sm ' + cardStyle + '">' +
    '<div class="mb-2 flex items-start justify-between gap-2"><span class="rounded bg-white/80 px-2 py-0.5 font-mono text-xs font-semibold text-brand-700">' + escapeHtml(project.id) + '</span>' + badge(situacaoBadge(project.situacao), project.situacao) + '</div>' +
    '<h4 class="mb-2 line-clamp-2 text-sm font-semibold leading-snug text-slate-800">' + escapeHtml(project.nome) + '</h4>' +
    '<div class="mb-2 flex flex-wrap gap-1.5">' + badge('bg-sky-100 text-sky-800', projectType(project)) + badge(prioridadeBadge(project.prioridade), project.prioridade || '—') + badge(statusBadge(project.etapa), project.etapa || '—') + '</div>' +
    (pendingTasks ? '<div class="mb-2 inline-flex items-center gap-1.5 rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-xs font-medium text-amber-800"><svg class="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/></svg>' + pendingTasks + (pendingTasks === 1 ? ' tarefa pendente' : ' tarefas pendentes') + '</div>' : '') +
    '<p class="truncate text-xs text-slate-600"><span class="font-medium text-slate-700">Resp:</span> ' + escapeHtml(project.responsavel || '—') + '</p>' +
    '<p class="mt-1 text-xs font-medium ' + (overdue ? 'text-red-700' : 'text-amber-700') + '">Fim: ' + escapeHtml(formatDate(project.fim)) + ' · ' + escapeHtml(deadline) + '</p>' +
    (project.alerta_atividade ? '<p class="mt-1 text-xs font-medium ' + (project.alerta_atividade.tipo === 'atrasada' ? 'text-red-700' : 'text-amber-700') + '">' + escapeHtml(projectActivityAlertText(project)) + '</p>' : '') +
    '</button>';
}

function isCurrentUserResponsible(projectId) {
  return !!CURRENT_USER_ID && PROJECT_RESPONSIBLES.some(item => item.project_id === projectId && item.user_id === CURRENT_USER_ID);
}

function canEditProject(project) {
  return !!project && (CURRENT_IS_ADMIN || project.created_by === CURRENT_USER_ID || isCurrentUserResponsible(project.id));
}

function renderProjectNotices() {
  const container = document.getElementById('project-notices');
  if (!container) return;
  if (!CURRENT_USER_ID) {
    container.innerHTML = '';
    container.classList.add('hidden');
    return;
  }

  const assignedProjects = DATA.projects.filter(project => isCurrentUserResponsible(project.id));
  const unseenProjects = assignedProjects.filter(project => !PROJECT_VIEWED_IDS.includes(project.id));
  const urgentProjects = assignedProjects.filter(project => project.situacao === 'ATENÇÃO' || project.situacao === 'ATRASADO');
  const unseenNotice = unseenProjects.length
    ? '<section class="rounded-lg border border-sky-300 bg-sky-50 px-4 py-3 text-sky-950"><p class="text-sm font-semibold">Você tem ' + unseenProjects.length + (unseenProjects.length === 1 ? ' projeto em sua responsabilidade.' : ' projetos em sua responsabilidade.') + '</p><div class="mt-2 flex flex-wrap gap-2">' + unseenProjects.map(project => '<button onclick="openModal(' + inlineJsArgument(project.id) + ')" class="rounded-md border border-sky-200 bg-white px-3 py-1.5 text-left text-sm font-medium text-sky-900 hover:bg-sky-100">' + escapeHtml(project.id) + ' · ' + escapeHtml(project.nome) + '</button>').join('') + '</div></section>'
    : '';
  const urgentNotice = urgentProjects.length
    ? '<section class="rounded-lg border-2 ' + (urgentProjects.some(project => project.situacao === 'ATRASADO') ? 'border-red-300 bg-red-50 text-red-950' : 'border-amber-300 bg-amber-50 text-amber-950') + ' px-4 py-3"><p class="text-sm font-bold">' + urgentProjects.length + (urgentProjects.length === 1 ? ' projeto exige atenção.' : ' projetos exigem atenção.') + '</p><div class="mt-2 flex flex-wrap gap-2">' + urgentProjects.map(project => '<button onclick="openModal(' + inlineJsArgument(project.id) + ')" class="rounded-md border ' + (project.situacao === 'ATRASADO' ? 'border-red-200' : 'border-amber-200') + ' bg-white px-3 py-1.5 text-left text-sm font-medium hover:bg-white/70">' + escapeHtml(project.id) + ' · ' + escapeHtml(project.nome) + ' · ' + escapeHtml(project.situacao) + '</button>').join('') + '</div></section>'
    : '';
  const changedProjects = assignedProjects.filter(project => AUDIT_UNSEEN[project.id] > 0);
  const changesNotice = changedProjects.length
    ? '<section class="rounded-lg border border-violet-300 bg-violet-50 px-4 py-3 text-violet-950"><p class="text-sm font-semibold">Novas alterações desde sua última visita.</p><div class="mt-2 flex flex-wrap gap-2">' + changedProjects.map(project => '<button onclick="openModal(' + inlineJsArgument(project.id) + '); showModalTab(\'changes\')" class="rounded-md border border-violet-200 bg-white px-3 py-1.5 text-left text-sm font-medium text-violet-900 hover:bg-violet-100">' + escapeHtml(project.id) + ' · ' + escapeHtml(project.nome) + ' · ' + AUDIT_UNSEEN[project.id] + (AUDIT_UNSEEN[project.id] === 1 ? ' alteração' : ' alterações') + '</button>').join('') + '</div></section>'
    : '';
  container.innerHTML = unseenNotice + changesNotice + urgentNotice;
  container.classList.toggle('hidden', !unseenProjects.length && !urgentProjects.length && !changedProjects.length);
}

async function markProjectViewed(projectId) {
  if (!isCurrentUserResponsible(projectId) || PROJECT_VIEWED_IDS.includes(projectId)) return;
  const { error } = await appApiClient.from('project_views').insert({ project_id: projectId });
  if (error) {
    console.error('Erro ao registrar visualização do projeto:', error);
    return;
  }
  PROJECT_VIEWED_IDS.push(projectId);
  renderProjectNotices();
}

function renderProjectCard(p) {
  const completedCardStyle = p.situacao === 'CONCLUÍDO'
    ? 'bg-emerald-50/60 border-emerald-100 hover:border-emerald-200'
    : 'bg-white border-slate-100 hover:border-brand-200';
  const pendingTasks = DATA.history.reduce((count, update) => {
    if (update.projeto_id !== p.id || !Array.isArray(update.tarefas)) return count;
    return count + update.tarefas.filter(task => !task.concluida).length;
  }, 0);
  const pendingTasksIndicator = pendingTasks
    ? '<div class="mb-3 inline-flex items-center gap-1.5 rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-xs font-medium text-amber-800"><svg class="h-3.5 w-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/></svg>' + pendingTasks + (pendingTasks === 1 ? ' tarefa pendente' : ' tarefas pendentes') + '</div>'
    : '';
  const activityAlertIndicator = p.alerta_atividade
    ? '<div class="mb-3 flex items-start gap-1.5 rounded-md border px-2 py-1 text-xs font-medium ' + (p.alerta_atividade.tipo === 'atrasada' ? 'border-red-200 bg-red-50 text-red-800' : 'border-amber-200 bg-amber-50 text-amber-800') + '">' + escapeHtml(projectActivityAlertText(p)) + '</div>'
    : '';

  return '<button type="button" onclick="openModal(' + inlineJsArgument(p.id) + ')" class="card-hover text-left rounded-2xl border shadow-sm p-5 ' + completedCardStyle + '">' +
  '<div class="flex items-start justify-between gap-2 mb-2"><span class="font-mono text-xs font-semibold text-brand-600 bg-brand-50 px-2 py-0.5 rounded">' + escapeHtml(p.id) + '</span>' + badge(situacaoBadge(p.situacao), p.situacao) + '</div>' +
  '<h3 class="font-semibold text-slate-800 text-sm leading-snug mb-2 line-clamp-2">' + escapeHtml(p.nome) + '</h3>' +
  '<div class="flex flex-wrap gap-1.5 mb-3">' + badge('bg-sky-100 text-sky-800', projectType(p)) + ' ' + badge(prioridadeBadge(p.prioridade), p.prioridade || '—') + ' ' + badge(statusBadge(p.etapa), p.etapa || '—') + '</div>' +
  activityAlertIndicator +
  pendingTasksIndicator +
  '<div class="space-y-1 text-xs text-slate-500 mb-3"><p><span class="font-medium text-slate-600">Resp:</span> ' + escapeHtml(p.responsavel||'—') + '</p><p><span class="font-medium text-slate-600">Unidades:</span> ' + escapeHtml(p.unidades||'—') + '</p><p>' + escapeHtml(formatDate(p.inicio)) + ' → ' + escapeHtml(formatDate(p.fim)) + (p.dias_restantes!==null ? ' · <span class="' + (p.dias_restantes<=3?'text-amber-600 font-medium':'') + '">' + escapeHtml(p.dias_restantes) + 'd</span>' : '') + '</p></div>' +
  '<div class="flex items-center gap-2"><div class="flex-1 h-2 bg-slate-100 rounded-full overflow-hidden"><div class="h-full ' + pctColor(p.pct) + ' progress-bar rounded-full" style="width:' + ((p.pct||0)*100) + '%"></div></div><span class="text-xs font-semibold text-slate-600 w-10 text-right">' + formatPct(p.pct) + '</span></div></button>';
}

function completedProjectsDeck(count) {
  const action = completedProjectsExpanded ? 'Clique para recolher' : 'Clique para visualizar';
  const label = completedProjectsExpanded ? 'Recolher' : 'Mostrar';
  return '<button type="button" id="completed-project-deck" aria-expanded="' + completedProjectsExpanded + '" aria-label="' + label + ' ' + count + (count === 1 ? ' projeto concluído' : ' projetos concluídos') + '" onclick="toggleCompletedProjects()" class="completed-project-deck relative isolate w-full min-h-[220px] overflow-visible rounded-2xl border border-emerald-100 bg-emerald-50/60 p-5 text-left shadow-sm transition hover:-translate-y-0.5 hover:border-emerald-200 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-400 focus-visible:ring-offset-2">' +
    '<div class="flex items-center justify-between"><span class="grid h-9 w-9 place-items-center rounded-xl bg-emerald-100 text-lg text-emerald-700" aria-hidden="true">✓</span><span class="rounded-full bg-emerald-100 px-2.5 py-1 text-[11px] font-semibold text-emerald-700">' + count + (count === 1 ? ' projeto' : ' projetos') + '</span></div>' +
    '<h3 class="mt-5 mb-1 font-semibold text-slate-800">Projetos concluídos</h3>' +
    '<p class="text-xs text-slate-500">Agrupados para manter a lista mais enxuta.</p>' +
    '<span class="mt-6 flex items-center justify-between text-xs font-semibold text-emerald-700"><span>' + action + '</span><span aria-hidden="true">' + (completedProjectsExpanded ? '↑' : '↓') + '</span></span></button>';
}

function renderProjects(list, groupCompleted = false) {
  const container = document.getElementById('project-list');
  if (!list.length) {
    container.innerHTML = '<div class="col-span-full text-center py-12 text-slate-400">Nenhum projeto encontrado.</div>';
    return;
  }
  const completed = groupCompleted ? list.filter(project => project.situacao === 'CONCLUÍDO') : [];
  if (!groupCompleted) {
    container.innerHTML = list.map(renderProjectCard).join('');
    return;
  }

  const active = list.filter(project => project.situacao !== 'CONCLUÍDO');
  container.innerHTML = completedProjectsDeck(completed.length) +
    (completedProjectsExpanded ? completed.map(renderProjectCard).join('') : '') +
    active.map(renderProjectCard).join('');
}

function toggleCompletedProjects() {
  completedProjectsExpanded = !completedProjectsExpanded;
  filterProjects();
}

function filterProjects() {
  const q = (document.getElementById('search').value||'').toLowerCase();
  const sit = document.getElementById('filter-situacao').value;
  if (sit === 'CONCLUÍDO') completedProjectsExpanded = false;
  const pri = document.getElementById('filter-prioridade').value;
  const fre = document.getElementById('filter-frente').value;
  let list = DATA.projects.filter(p => {
    if (sit && p.situacao !== sit) return false;
    if (pri && p.prioridade !== pri) return false;
    if (fre && projectType(p) !== fre) return false;
    if (q) {
      const hay = (p.id + ' ' + p.nome + ' ' + p.responsavel + ' ' + p.escopo).toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
  const completedCount = list.filter(project => project.situacao === 'CONCLUÍDO').length;
  const groupingCompleted = !sit && completedCount > 0;
  const groupedText = groupingCompleted && !completedProjectsExpanded
    ? ' · ' + completedCount + (completedCount === 1 ? ' concluído agrupado' : ' concluídos agrupados')
    : '';
  document.getElementById('filter-count').textContent = 'Mostrando ' + list.length + ' de ' + DATA.projects.length + ' projetos' + groupedText;
  renderProjects(list, groupingCompleted);
}

function openModal(id) {
  currentProjectId = id;
  const p = DATA.projects.find(x => x.id === id);
  if (!p) return;
  markProjectViewed(id);
  const canEdit = canEditProject(p);
  projectVersionAtOpen = p.updated_at; // Guarda a versão para concorrência
  const hist = DATA.history.filter(h => h.projeto_id === id).sort((a,b) => (b.data_evento || b.data || '').localeCompare(a.data_evento || a.data || ''));

  document.getElementById('modal-id').textContent = p.id;
  document.getElementById('modal-nome').textContent = p.nome;
  document.getElementById('modal-edit-project').classList.toggle('hidden', !canEdit);
  document.getElementById('modal-edit-project').classList.toggle('flex', canEdit);
  document.getElementById('modal-delete-project').classList.toggle('hidden', !CURRENT_IS_ADMIN);
  document.getElementById('modal-delete-project').classList.toggle('flex', CURRENT_IS_ADMIN);
  document.getElementById('modal-add-update').classList.toggle('hidden', !canEdit);
  const sitEl = document.getElementById('modal-situacao');
  sitEl.innerHTML = badge(situacaoBadge(p.situacao), p.situacao);

  let histHtml = '';
  if (hist.length) {
// ...existing code...
    hist.forEach(h => {
      const border = h.status_apos === 'Concluído' ? 'border-emerald-500' : 'border-brand-400';
      const dot = h.status_apos === 'Concluído' ? 'bg-emerald-500' : 'bg-brand-400';
      const tasks = Array.isArray(h.tarefas) ? h.tarefas : [];
      const completedTasks = tasks.filter(task => task.concluida).length;
      const tasksHtml = tasks.length
        ? `<div class="mt-2 border-t border-slate-200 pt-2"><p class="text-xs font-medium text-slate-500 mb-1">Tarefas (${completedTasks}/${tasks.length})</p><ul class="space-y-1">${tasks.map(task => `<li class="flex items-start gap-2 text-xs ${task.concluida ? 'text-slate-400 line-through' : 'text-slate-600'}"><span class="shrink-0">${task.concluida ? '✓' : '○'}</span><span>${escapeHtml(task.texto)}</span></li>`).join('')}</ul></div>`
        : '';
      const deadlineState = activityDeadlineState(h);
      const periodHtml = h.inicio && h.fim
        ? `<p class="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-slate-500"><span class="font-medium">Período:</span> ${escapeHtml(formatDate(h.inicio))} → ${escapeHtml(formatDate(h.fim))}${deadlineState && (deadlineState.estado === 'atrasada' || deadlineState.estado === 'atencao') ? ' ' + badge(deadlineState.estado === 'atrasada' ? 'bg-red-100 text-red-800' : 'bg-amber-100 text-amber-800', activityDeadlineLabel(deadlineState)) : ''}</p>`
        : '';
      histHtml += `
        <div class="relative pl-8 group">
          <div class="absolute left-0 top-1.5 w-6 h-6 rounded-full bg-white border-2 ${border} flex items-center justify-center">
            <div class="w-2 h-2 rounded-full ${dot}"></div>
          </div>
          <div class="bg-slate-50 rounded-xl p-3 relative">
            <div class="absolute top-2 right-2 flex opacity-100 md:opacity-0 md:group-hover:opacity-100 transition">
              <button onclick="openUpdateForm(${inlineJsArgument(h.id)})" class="p-1.5 rounded-lg hover:bg-slate-200 text-slate-400" aria-label="Editar atividade" title="Editar atividade">
                <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15.232 5.232l3.536 3.536m-2.036-5.036a2.5 2.5 0 113.536 3.536L6.5 21.036H3v-3.572L16.732 5.232z"/></svg>
              </button>
              <button onclick="deleteUpdate(${inlineJsArgument(h.id)})" class="p-1.5 rounded-lg hover:bg-red-50 text-slate-400 hover:text-red-600" aria-label="Excluir atualização" title="Excluir atualização">
                <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a2 2 0 00-2-2h-4a2 2 0 00-2 2v3M4 7h16"/></svg>
              </button>
            </div>
            <div class="flex flex-wrap items-center gap-2 mb-1">
              <span class="text-xs font-medium text-slate-500">${escapeHtml(formatDate(h.data_evento || h.data))}</span>
              <span class="text-xs text-slate-400">·</span>
              <span class="text-xs font-medium text-slate-700">${escapeHtml(h.autor || 'Sistema')}</span>
              ${badge(statusBadge(h.status_apos), h.status_apos || '—')}
              ${h.relacao ? `<span class="text-xs text-slate-400">${escapeHtml(h.relacao)}</span>` : ''}
            </div>
            <p class="text-sm text-slate-700">${escapeHtml(h.descricao || h.atualizacao || '')}</p>
            ${periodHtml}
            ${h.proxima_acao ? `<p class="text-xs text-brand-600 mt-1.5"><span class="font-medium">Próxima:</span> ${escapeHtml(h.proxima_acao)}</p>` : ''}
            ${tasksHtml}
          </div>
        </div>`;
    });
// ...existing code...

    histHtml += '</div>';
  } else {
    histHtml = '<p class="text-sm text-slate-400">Nenhuma atividade registrada ainda. Clique em "Registrar atividade" para começar.</p>';
  }

  const activityAlertBanner = p.alerta_atividade
    ? '<div class="rounded-xl border px-3 py-2 text-sm font-medium ' + (p.alerta_atividade.tipo === 'atrasada' ? 'border-red-200 bg-red-50 text-red-800' : 'border-amber-200 bg-amber-50 text-amber-800') + '">' + escapeHtml(projectActivityAlertText(p)) + (p.atividades_atrasadas + p.atividades_atencao > 1 ? ' · mais ' + (p.atividades_atrasadas + p.atividades_atencao - 1) + (p.atividades_atrasadas + p.atividades_atencao - 1 === 1 ? ' atividade com prazo crítico' : ' atividades com prazo crítico') : '') + '</div>'
    : '';

  const detailsHtml =
    activityAlertBanner +
    '<div class="grid grid-cols-2 gap-3">' +
    '<div class="bg-slate-50 rounded-xl p-3"><p class="text-xs text-slate-500 mb-0.5">Prioridade</p>' + badge(prioridadeBadge(p.prioridade), p.prioridade||'—') + '</div>' +
    '<div class="bg-slate-50 rounded-xl p-3"><p class="text-xs text-slate-500 mb-0.5">Tipo</p>' + badge('bg-sky-100 text-sky-800', projectType(p)) + '</div>' +
    '<div class="bg-slate-50 rounded-xl p-3"><p class="text-xs text-slate-500 mb-0.5">Etapa atual</p>' + badge(statusBadge(p.etapa), p.etapa||'—') + '</div>' +
    '<div class="bg-slate-50 rounded-xl p-3"><p class="text-xs text-slate-500 mb-0.5">Situação do prazo</p>' + badge(statusBadge(p.status), p.status||'—') + '</div>' +
    '<div class="bg-slate-50 rounded-xl p-3"><p class="text-xs text-slate-500 mb-0.5">Responsável</p><p class="text-sm font-medium text-slate-800">' + escapeHtml(p.responsavel||'—') + '</p></div>' +
    '<div class="bg-slate-50 rounded-xl p-3"><p class="text-xs text-slate-500 mb-0.5">Unidades</p><p class="text-sm font-medium text-slate-800">' + escapeHtml(p.unidades||'—') + '</p></div></div>' +
    '<div><p class="text-xs font-medium text-slate-500 mb-1">Progresso</p><div class="flex items-center gap-3"><div class="flex-1 h-3 bg-slate-100 rounded-full overflow-hidden"><div class="h-full ' + pctColor(p.pct) + ' rounded-full progress-bar" style="width:' + ((p.pct||0)*100) + '%"></div></div><span class="text-lg font-bold text-slate-800">' + formatPct(p.pct) + '</span></div></div>' +
    '<div class="grid grid-cols-3 gap-3 text-center"><div class="bg-slate-50 rounded-xl p-3"><p class="text-xs text-slate-500">Início</p><p class="text-sm font-semibold">' + escapeHtml(formatDate(p.inicio)) + '</p></div><div class="bg-slate-50 rounded-xl p-3"><p class="text-xs text-slate-500">Fim</p><p class="text-sm font-semibold">' + escapeHtml(formatDate(p.fim)) + '</p></div><div class="bg-slate-50 rounded-xl p-3"><p class="text-xs text-slate-500">Restantes</p><p class="text-sm font-semibold ' + (p.dias_restantes!==null && p.dias_restantes<=3 ? 'text-amber-600':'') + '">' + (p.dias_restantes!==null ? escapeHtml(p.dias_restantes)+'d':'—') + '</p></div></div>' +
    (p.escopo ? '<div><p class="text-xs font-medium text-slate-500 mb-1">Escopo / Descrição</p><p class="text-sm text-slate-700 leading-relaxed">' + escapeHtml(p.escopo) + '</p></div>' : '') +
    (p.beneficios ? '<div><p class="text-xs font-medium text-slate-500 mb-1">Benefícios</p><p class="text-sm text-slate-700 leading-relaxed">' + escapeHtml(p.beneficios) + '</p></div>' : '') +
    '<div><p class="text-xs font-medium text-slate-500 mb-3">Atividades do Projeto (' + hist.length + ')</p>' + histHtml + '</div>';

  const canSeeLog = CURRENT_IS_ADMIN || isCurrentUserResponsible(id);
  const unseenCount = AUDIT_UNSEEN[id] || 0;
  const tabButton = (name, label, active, extra = '') =>
    '<button id="modal-tab-btn-' + name + '" onclick="showModalTab(\'' + name + '\')" role="tab" class="px-3 py-2 text-sm font-medium border-b-2 ' +
    (active ? 'border-brand-600 text-brand-600' : 'border-transparent text-slate-500 hover:text-slate-700') + '">' + label + extra + '</button>';
  // Comentários: administrador, criador e responsáveis. Alterações (log): administrador e responsáveis.
  const tabsHtml = canEdit
    ? '<div class="flex gap-1 border-b border-slate-200 -mt-1" role="tablist">' +
      tabButton('details', 'Detalhes', true) + tabButton('comments', 'Comentários', false) +
      (canSeeLog ? tabButton('changes', 'Alterações', false, unseenCount ? ' <span class="ml-1 rounded-full bg-amber-500 px-1.5 text-[10px] font-bold text-white">' + unseenCount + '</span>' : '') : '') + '</div>'
    : '';
  document.getElementById('modal-body').innerHTML = tabsHtml +
    '<div id="modal-tab-details" class="space-y-5">' + detailsHtml + '</div>' +
    '<div id="modal-tab-comments" class="hidden"></div>' +
    '<div id="modal-tab-changes" class="hidden"></div>';

  if (!canEdit) {
    document.querySelectorAll('#modal-body button[onclick^="openUpdateForm"], #modal-body button[onclick^="deleteUpdate"]').forEach(button => button.remove());
  }

  document.getElementById('modal').classList.remove('hidden');
  document.body.style.overflow = 'hidden';
}

function closeModal() {
  document.getElementById('modal').classList.add('hidden');
  document.body.style.overflow = '';
  currentProjectId = null;
}

function openUpdateForm(historyId = null) {
  if (!currentProjectId) return;
  const p = DATA.projects.find(x => x.id === currentProjectId);
  if (!canEditProject(p)) return showToast('Somente o criador, responsáveis ou administradores podem manter este projeto');
  updateTasks = [];
  document.getElementById('upd-projeto-id').value = currentProjectId;
  document.getElementById('upd-projeto-nome').textContent = p.id + ' · ' + p.nome;

  if (historyId) {
    const h = DATA.history.find(x => String(x.id) === String(historyId));
    if (!h) return showToast('Atividade não encontrada');
    document.getElementById('form-update').querySelector('h3').textContent = 'Editar atividade';
    document.getElementById('upd-history-id').value = h.id;
    activityVersionAtOpen = h.updated_at || null;
    document.getElementById('upd-data').value = h.data_evento || h.data || '';
    document.getElementById('upd-inicio').value = h.inicio || '';
    document.getElementById('upd-fim').value = h.fim || '';
    document.getElementById('upd-autor').value = h.autor;
    document.getElementById('upd-texto').value = h.descricao || h.atualizacao || '';
    document.getElementById('upd-proxima').value = h.proxima_acao || '';
    document.getElementById('upd-status').value = h.status_apos;
    document.getElementById('upd-continuacao').checked = !!h.relacao;
    updateTasks = normalizeUpdateTasks(h.tarefas);
  } else {
    document.getElementById('form-update').querySelector('h3').textContent = 'Nova atividade';
    document.getElementById('upd-history-id').value = '';
    activityVersionAtOpen = null;
    document.getElementById('upd-data').value = todayISO();
    document.getElementById('upd-inicio').value = '';
    document.getElementById('upd-fim').value = '';
    const currentUserName = USERS.find(user => user.id === CURRENT_USER_ID)?.full_name?.trim();
    document.getElementById('upd-autor').value = currentUserName || USERS.find(user => user.id === CURRENT_USER_ID)?.email || '';
    document.getElementById('upd-texto').value = '';
    document.getElementById('upd-proxima').value = '';
    document.getElementById('upd-status').value = 'Em andamento';
    document.getElementById('upd-continuacao').checked = false;
  }
  document.getElementById('upd-task-input').value = '';
  syncActivityDateLimits();
  renderUpdateTasks();
  document.getElementById('form-update').classList.remove('hidden');
}

// O fim da atividade não pode ser anterior ao início.
function syncActivityDateLimits() {
  const inicio = document.getElementById('upd-inicio').value;
  document.getElementById('upd-fim').min = inicio || '';
}

document.getElementById('upd-inicio').addEventListener('change', syncActivityDateLimits);

function normalizeUpdateTasks(tasks) {
  if (!Array.isArray(tasks)) return [];
  return tasks
    .filter(task => task && typeof task.texto === 'string' && task.texto.trim())
    .map((task, index) => ({
      id: String(task.id || `legacy-${index}`),
      texto: task.texto.trim(),
      concluida: Boolean(task.concluida)
    }));
}

function renderUpdateTasks() {
  const completed = updateTasks.filter(task => task.concluida).length;
  document.getElementById('upd-task-count').textContent = `${completed} de ${updateTasks.length}`;
  const list = document.getElementById('upd-task-list');
  if (!updateTasks.length) {
    list.innerHTML = '<p class="text-xs text-slate-400 py-2 text-center">Nenhuma tarefa adicionada.</p>';
    return;
  }

  list.innerHTML = updateTasks.map((task, index) => `
    <div class="flex items-start gap-2 rounded-lg border border-slate-200 bg-white px-2.5 py-2">
      <input type="checkbox" class="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-300 text-brand-600 focus:ring-brand-500" ${task.concluida ? 'checked' : ''} onchange="toggleUpdateTask(${index}, this.checked)" aria-label="Marcar tarefa como ${task.concluida ? 'pendente' : 'concluída'}">
      <span class="min-w-0 flex-1 break-words text-sm ${task.concluida ? 'text-slate-400 line-through' : 'text-slate-700'}">${escapeHtml(task.texto)}</span>
      <button type="button" onclick="removeUpdateTask(${index})" class="shrink-0 rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600" aria-label="Remover tarefa: ${escapeHtml(task.texto)}" title="Remover tarefa">
        <svg class="h-4 w-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a2 2 0 00-2-2h-4a2 2 0 00-2 2v3M4 7h16"/></svg>
      </button>
    </div>`).join('');
}

function addUpdateTask() {
  const input = document.getElementById('upd-task-input');
  const texto = input.value.trim();
  if (!texto) {
    input.focus();
    return;
  }
  const id = window.crypto?.randomUUID ? window.crypto.randomUUID() : `task-${Date.now()}-${Math.random().toString(36).slice(2)}`;
  updateTasks.push({ id, texto, concluida: false });
  input.value = '';
  renderUpdateTasks();
  input.focus();
}

document.getElementById('upd-task-input').addEventListener('keydown', event => {
  if (event.key !== 'Enter') return;
  event.preventDefault();
  addUpdateTask();
});

function toggleUpdateTask(index, concluida) {
  if (!updateTasks[index]) return;
  updateTasks[index].concluida = concluida;
  renderUpdateTasks();
}

function removeUpdateTask(index) {
  updateTasks.splice(index, 1);
  renderUpdateTasks();
}

function closeUpdateForm() {
  document.getElementById('form-update').classList.add('hidden');
  updateOpenedFromKanban = false;
}

async function saveUpdate(e) {
  e.preventDefault();
  const fromKanban = updateOpenedFromKanban;
  const pid = document.getElementById('upd-projeto-id').value;
  const hid = document.getElementById('upd-history-id').value;

  const inicio = document.getElementById('upd-inicio').value;
  const fim = document.getElementById('upd-fim').value;
  if (Boolean(inicio) !== Boolean(fim)) {
    showToast('Informe o início e o fim da atividade, ou deixe os dois em branco');
    document.getElementById(inicio ? 'upd-fim' : 'upd-inicio').focus();
    return;
  }
  if (inicio && fim < inicio) {
    showToast('O fim da atividade não pode ser anterior ao início');
    document.getElementById('upd-fim').focus();
    return;
  }

  const item = {
    projeto_id: pid,
    data_evento: document.getElementById('upd-data').value,
    inicio: inicio || null,
    fim: fim || null,
    autor: document.getElementById('upd-autor').value.trim(),
    descricao: document.getElementById('upd-texto').value.trim(),
    proxima_acao: document.getElementById('upd-proxima').value.trim(),
    status_apos: document.getElementById('upd-status').value,
    relacao: document.getElementById('upd-continuacao').checked ? '↳ Continuação' : '',
    tarefas: updateTasks.map(task => ({
      id: task.id,
      texto: task.texto,
      concluida: task.concluida
    }))
  };

  if (!item.descricao) return;

  // Atividade que termina depois do fim do projeto: o prazo do projeto precisa acompanhar.
  const project = DATA.projects.find(x => x.id === pid);
  let projectEndExtended = false;
  if (item.fim && project?.fim && item.fim > project.fim) {
    const extend = confirm(
      'O fim da atividade (' + formatDate(item.fim) + ') é posterior ao fim do projeto (' + formatDate(project.fim) + ').\n\n' +
      'Deseja atualizar o fim do projeto para ' + formatDate(item.fim) + ' e recalcular o prazo?\n\n' +
      'OK: salva a atividade e ajusta o fim do projeto.\n' +
      'Cancelar: volta para você ajustar a data da atividade.'
    );
    if (!extend) {
      showToast('Ajuste o fim da atividade para até ' + formatDate(project.fim) + ' ou aceite a atualização do projeto');
      document.getElementById('upd-fim').focus();
      return;
    }
    item.atualizar_fim_projeto = true;
    projectEndExtended = true;
  }

  try {
    if (hid) {
      const { error } = await appApiClient.from('history').update({ ...item, expected_updated_at: activityVersionAtOpen }).eq('id', hid);
      if (error) throw error;
    } else {
      const { error } = await appApiClient.from('history').insert([item]);
      if (error) throw error;
    }

    showToast(projectEndExtended
      ? 'Atividade salva e fim do projeto atualizado para ' + formatDate(item.fim)
      : hid ? 'Atividade atualizada' : 'Atividade registrada com sucesso');

    await loadData();
    closeUpdateForm();
    if (!fromKanban) openModal(pid);
    renderDashboard();
    filterProjects();
    if (!document.getElementById('view-cronograma').classList.contains('hidden')) renderGantt();
  } catch (err) {
    console.error(err);
    if (err.status === 409) {
      // Outra pessoa alterou a atividade: recarrega os dados para a pessoa ver a versão atual antes de editar de novo.
      alert(err.message);
      await loadData();
      closeUpdateForm();
      if (!fromKanban) openModal(pid);
      return;
    }
    alert('Erro ao salvar atividade: ' + err.message);
  }
}

async function deleteUpdate(historyId) {
  if (!confirm('Tem certeza de que deseja excluir esta atividade?')) return;
  try {
    const { error } = await appApiClient.from('history').delete().eq('id', historyId);
    if (error) throw error;

    showToast('Atividade excluída');
    refreshAuditWidgets();
    await loadData();
    openModal(currentProjectId);
    renderDashboard();
    filterProjects();
    if (!document.getElementById('view-cronograma').classList.contains('hidden')) renderGantt();
  } catch (err) {
    console.error(err);
    alert('Erro ao excluir atividade: ' + err.message);
  }
}

function projectResponsibleIds(projectId) {
  return PROJECT_RESPONSIBLES
    .filter(item => item.project_id === projectId)
    .map(item => item.user_id);
}

function renderResponsibleOptions(selectedIds = [], disabled = !CURRENT_IS_ADMIN) {
  const container = document.getElementById('proj-responsaveis-list');
  if (!USERS.length) {
    container.innerHTML = '<p class="col-span-full text-sm text-slate-400">Nenhum usuário cadastrado.</p>';
    return;
  }

  const selected = new Set(selectedIds);
  container.innerHTML = USERS.map(user => {
    const label = user.full_name?.trim() || 'Nome não informado';
    return `
      <label class="flex items-center gap-2 rounded-lg px-2 py-1.5 text-sm text-slate-700 hover:bg-slate-50">
        <input type="checkbox" name="project-responsibles" value="${escapeHtml(user.id)}" class="h-4 w-4 rounded border-slate-300 text-brand-600 focus:ring-brand-500" ${selected.has(user.id) ? 'checked' : ''} ${disabled ? 'disabled' : ''}>
        <span>${escapeHtml(label)}</span>
      </label>
    `;
  }).join('');
}

function selectedResponsibleIds() {
  return Array.from(document.querySelectorAll('#proj-responsaveis-list input[name="project-responsibles"]:checked'))
    .map(input => input.value);
}

async function saveProjectResponsibles(projectId, selectedIds) {
  const { data: existing, error: selectError } = await appApiClient
    .from('project_responsibles')
    .select('user_id')
    .eq('project_id', projectId);
  if (selectError) throw selectError;

  const existingIds = (existing || []).map(item => item.user_id);
  const inactiveIds = existingIds.filter(userId => !USERS.some(user => user.id === userId));
  const desiredIds = [...new Set([...selectedIds, ...inactiveIds])];
  const toAdd = desiredIds.filter(userId => !existingIds.includes(userId));
  const toRemove = existingIds.filter(userId => !desiredIds.includes(userId));

  if (toAdd.length) {
    const { error } = await appApiClient.from('project_responsibles').insert(
      toAdd.map(user_id => ({ project_id: projectId, user_id }))
    );
    if (error) throw error;
  }

  if (toRemove.length) {
    const { error } = await appApiClient
      .from('project_responsibles')
      .delete()
      .eq('project_id', projectId)
      .in('user_id', toRemove);
    if (error) throw error;
  }
}

function openNewProjectModal() {
  if (!CURRENT_USER_ID) return showToast('Entre no sistema para criar projetos');
  projectIdAtOpen = null;
  document.getElementById('form-project-title').textContent = 'Novo Projeto';
  document.getElementById('proj-mode').value = 'new';
  document.getElementById('proj-nome').value = '';
  document.getElementById('proj-tipo').value = 'Projetos';
  updateGeneratedProjectId();
  document.getElementById('proj-escopo').value = '';
  renderUnitOptions([]);
  const currentUserIsActive = USERS.some(user => user.id === CURRENT_USER_ID);
  renderResponsibleOptions(currentUserIsActive ? [CURRENT_USER_ID] : []);
  document.getElementById('proj-beneficios').value = '';
  document.getElementById('proj-inicio').value = '';
  document.getElementById('proj-fim').value = '';
  document.getElementById('proj-prioridade').value = 'Média';
  document.getElementById('proj-status').value = 'Não iniciado';
  document.getElementById('proj-submit-btn').textContent = 'Criar Projeto';
  document.getElementById('form-project').classList.remove('hidden');
}

function openEditProject() {
  if (!currentProjectId) return;
  const p = DATA.projects.find(x => x.id === currentProjectId);
  if (!p) return;
  if (!canEditProject(p)) return showToast('Somente o criador, responsáveis ou administradores podem editar projetos');
  projectIdAtOpen = p.id;
  document.getElementById('form-project-title').textContent = 'Editar Projeto';
  document.getElementById('proj-mode').value = 'edit';
  document.getElementById('proj-id').value = p.id;
  document.getElementById('proj-id').readOnly = true;
  document.getElementById('proj-nome').value = p.nome || '';
  document.getElementById('proj-tipo').value = projectType(p);
  document.getElementById('proj-escopo').value = p.escopo || '';
  renderUnitOptions((p.unidades || '').split(/[;,/]/).map(unit => unit.trim()).filter(Boolean));
  renderResponsibleOptions(projectResponsibleIds(p.id), !CURRENT_IS_ADMIN);
  document.getElementById('proj-beneficios').value = p.beneficios || '';
  document.getElementById('proj-inicio').value = p.inicio || '';
  document.getElementById('proj-fim').value = p.fim || '';
  document.getElementById('proj-prioridade').value = p.prioridade || 'Média';
  document.getElementById('proj-status').value = p.etapa || 'Não iniciado';
  document.getElementById('proj-submit-btn').textContent = 'Salvar Alterações';
  document.getElementById('form-project').classList.remove('hidden');
}

function closeProjectForm() {
  document.getElementById('form-project').classList.add('hidden');
}

async function saveProject(e) {
  e.preventDefault();
  const mode = document.getElementById('proj-mode').value;
  const originalId = mode === 'edit' ? projectIdAtOpen : null;
  const id = mode === 'new'
    ? nextProjectId(document.getElementById('proj-tipo').value)
    : document.getElementById('proj-id').value.trim().toUpperCase();
  document.getElementById('proj-id').value = id;
  if (!id) return;
  const originalProject = mode === 'edit' ? DATA.projects.find(project => project.id === originalId) : null;
  if (mode === 'new' && !CURRENT_USER_ID) return showToast('Entre no sistema para criar projetos');
  if (mode === 'edit' && !canEditProject(originalProject)) return showToast('Somente o criador, responsáveis ou administradores podem editar projetos');

  const responsibleIds = CURRENT_IS_ADMIN ? selectedResponsibleIds() : mode === 'new' ? [CURRENT_USER_ID] : [];
  if (CURRENT_IS_ADMIN && !responsibleIds.length) return alert('Selecione ao menos um responsável cadastrado.');

  if (mode === 'new' && DATA.projects.some(p => p.id === id)) {
    alert('Já existe um projeto com este ID.');
    return;
  }

  const payload = {
    id,
    nome: document.getElementById('proj-nome').value.trim(),
    tipo: document.getElementById('proj-tipo').value,
    escopo: document.getElementById('proj-escopo').value.trim(),
    unidades: selectedUnitNames().join(', '),
    beneficios: document.getElementById('proj-beneficios').value.trim(),
    responsavel: USERS.filter(user => responsibleIds.includes(user.id)).map(user => user.full_name?.trim()).filter(Boolean).join(', '),
    prioridade: document.getElementById('proj-prioridade').value,
    inicio: document.getElementById('proj-inicio').value || null,
    fim: document.getElementById('proj-fim').value || null,
    etapa: document.getElementById('proj-status').value,
    responsible_ids: responsibleIds,
  };

  try {
    if (mode === 'new') {
      const { error } = await appApiClient.from('projects').insert([payload]);
      if (error) throw error;
      showToast('Projeto criado com sucesso');
    refreshAuditWidgets();
    } else {
      let updateQuery = appApiClient
        .from('projects')
        .update({ ...payload, expected_updated_at: projectVersionAtOpen })
        .eq('id', originalId);
      updateQuery = projectVersionAtOpen == null
        ? updateQuery.is('updated_at', null)
        : updateQuery.eq('updated_at', projectVersionAtOpen);
      const { data, error } = await updateQuery.select('id').maybeSingle();

      if (error) throw error;
      if (!data) {
        const { data: currentProject, error: lookupError } = await appApiClient
          .from('projects')
          .select('updated_at')
          .eq('id', originalId)
          .maybeSingle();
        if (lookupError) throw lookupError;
        if (!currentProject) {
          throw new Error('Projeto não encontrado ou sem permissão de leitura. Verifique as políticas RLS de projects.');
        }
        if (currentProject.updated_at !== projectVersionAtOpen) {
          throw new Error('Este projeto foi alterado desde que você o abriu. Reabra o projeto e tente novamente.');
        }
        throw new Error('A API não atualizou o projeto. Verifique se sua conta tem permissão de administrador.');
      }
      showToast('Projeto atualizado');
    refreshAuditWidgets();
    }

    if (CURRENT_IS_ADMIN) await saveProjectResponsibles(id, responsibleIds);

    if (mode === 'edit' && currentProjectId === originalId) currentProjectId = id;
    await loadData();
    closeProjectForm();
    if (mode === 'edit' && currentProjectId === id) openModal(id);
    else if (mode === 'new') openModal(id);
    renderDashboard();
    filterProjects();
    if (!document.getElementById('view-cronograma').classList.contains('hidden')) renderGantt();
  } catch (err) {
    console.error(err);
    alert('Erro ao salvar projeto: ' + err.message);
  }
}

async function deleteProject() {
  if (!CURRENT_IS_ADMIN || !currentProjectId) return showToast('Somente administradores podem excluir projetos');
  const id = currentProjectId;
  if (!confirm(`Excluir o projeto ${id} e todo o histórico associado?`)) return;

  try {
    const { data, error } = await appApiClient.from('projects').delete().eq('id', id).select('id').maybeSingle();
    if (error) throw error;
    if (!data) throw new Error('Projeto não excluído. Verifique se você é admin e se a política RLS de DELETE foi aplicada.');
    DATA.projects = DATA.projects.filter(project => project.id !== id);
    DATA.history = DATA.history.filter(item => item.projeto_id !== id);
    PROJECT_RESPONSIBLES = PROJECT_RESPONSIBLES.filter(item => item.project_id !== id);
    closeModal();
    recalculateAll();
    renderDashboard();
    filterProjects();
    if (!document.getElementById('view-cronograma').classList.contains('hidden')) renderGantt();
    showToast('Projeto excluído');
    refreshAuditWidgets();
  } catch (error) {
    console.error('Erro ao excluir projeto:', error);
    alert('Erro ao excluir projeto: ' + error.message);
  }
}

// ========== GANTT / CRONOGRAMA ==========
function parseDate(s) {
  if (!s) return null;
  const d = new Date(s + 'T00:00:00');
  return isNaN(d) ? null : d;
}

function daysBetween(a, b) {
  return Math.round((b - a) / 86400000);
}

let ganttExpanded = new Set();

function ganttActivityColor(estado) {
  return ({
    concluida: 'bg-emerald-500',
    atrasada: 'bg-red-500',
    atencao: 'bg-amber-500',
    andamento: 'bg-brand-500',
    futura: 'bg-slate-400'
  })[estado] || 'bg-slate-400';
}

// Atividades com início e fim, em ordem cronológica, agrupadas por projeto.
function datedActivitiesByProject() {
  const map = new Map();
  DATA.history.forEach(activity => {
    if (!activity.inicio || !activity.fim) return;
    if (!map.has(activity.projeto_id)) map.set(activity.projeto_id, []);
    map.get(activity.projeto_id).push(activity);
  });
  map.forEach(list => list.sort((a, b) => a.inicio.localeCompare(b.inicio) || a.fim.localeCompare(b.fim)));
  return map;
}

function toggleGanttProject(projectId) {
  if (ganttExpanded.has(projectId)) ganttExpanded.delete(projectId);
  else ganttExpanded.add(projectId);
  renderGantt();
}

function toggleAllGanttActivities() {
  const ids = Array.from(datedActivitiesByProject().keys()).filter(id => DATA.projects.some(p => p.id === id));
  const allOpen = ids.length > 0 && ids.every(id => ganttExpanded.has(id));
  ganttExpanded = allOpen ? new Set() : new Set(ids);
  renderGantt();
}

function ganttBarColor(p) {
  if (p.situacao === 'CONCLUÍDO') return { fill: 'bg-emerald-500', track: 'bg-emerald-100' };
  if (p.situacao === 'ATRASADO') return { fill: 'bg-red-400', track: 'bg-red-100' };
  if (p.situacao === 'ATENÇÃO') return { fill: 'bg-amber-500', track: 'bg-amber-100' };
  if (p.pct > 0) return { fill: 'bg-brand-500', track: 'bg-brand-100' };
  return { fill: 'bg-slate-400', track: 'bg-slate-200' };
}

function renderGantt() {
  const fre = document.getElementById('gantt-frente')?.value || '';
  const sit = document.getElementById('gantt-situacao')?.value || '';
  let list = DATA.projects.slice();
  if (fre) list = list.filter(p => projectType(p) === fre);
  if (sit) list = list.filter(p => p.situacao === sit);
  list = list.slice().sort((a, b) => (a.inicio || '').localeCompare(b.inicio || '') || a.id.localeCompare(b.id));

  const countEl = document.getElementById('gantt-count');
  const withoutDates = list.filter(project => !project.inicio || !project.fim).length;
  if (countEl) countEl.textContent = list.length + ' projeto(s)' + (withoutDates ? ' · ' + withoutDates + ' sem datas cadastradas' : ' com datas no cronograma');

  const container = document.getElementById('gantt-container');
  if (!container) return;

  if (!list.length) {
    container.innerHTML = '<div class="p-12 text-center text-slate-400 text-sm">Nenhum projeto para exibir.</div>';
    return;
  }

  const activitiesByProject = datedActivitiesByProject();
  const toggleAllBtn = document.getElementById('gantt-toggle-all');
  if (toggleAllBtn) {
    const idsWithActivities = list.filter(p => activitiesByProject.has(p.id)).map(p => p.id);
    toggleAllBtn.classList.toggle('hidden', idsWithActivities.length === 0);
    toggleAllBtn.textContent = idsWithActivities.length && idsWithActivities.every(id => ganttExpanded.has(id))
      ? 'Recolher atividades'
      : 'Expandir atividades';
  }

  // Timeline range (projetos e atividades com datas)
  let minD = null, maxD = null;
  const extendRange = (i, f) => {
    if (i && (!minD || i < minD)) minD = i;
    if (f && (!maxD || f > maxD)) maxD = f;
  };
  list.forEach(p => {
    if (p.inicio && p.fim) extendRange(parseDate(p.inicio), parseDate(p.fim));
    (activitiesByProject.get(p.id) || []).forEach(a => extendRange(parseDate(a.inicio), parseDate(a.fim)));
  });
  if (!minD || !maxD) {
    minD = new Date();
    minD.setHours(0, 0, 0, 0);
    maxD = new Date(minD);
    maxD.setDate(maxD.getDate() + 30);
  }
  // pad a bit
  minD = new Date(minD); minD.setDate(minD.getDate() - 3);
  maxD = new Date(maxD); maxD.setDate(maxD.getDate() + 7);
  const totalDays = Math.max(daysBetween(minD, maxD), 1);

  // Month headers
  const months = [];
  let cur = new Date(minD.getFullYear(), minD.getMonth(), 1);
  const endMonth = new Date(maxD.getFullYear(), maxD.getMonth(), 1);
  while (cur <= endMonth) {
    const next = new Date(cur.getFullYear(), cur.getMonth() + 1, 1);
    const startOff = Math.max(0, daysBetween(minD, cur));
    const endOff = Math.min(totalDays, daysBetween(minD, next));
    const width = endOff - startOff;
    if (width > 0) {
      const labels = ['Jan','Fev','Mar','Abr','Mai','Jun','Jul','Ago','Set','Out','Nov','Dez'];
      months.push({ label: labels[cur.getMonth()] + '/' + String(cur.getFullYear()).slice(2), left: startOff, width });
    }
    cur = next;
  }

  // Today marker
  const today = new Date(); today.setHours(0,0,0,0);
  const todayOff = daysBetween(minD, today);
  const showToday = todayOff >= 0 && todayOff <= totalDays;

  // Day width in px (responsive-ish)
  const dayW = Math.max(4, Math.min(14, Math.floor(900 / totalDays)));
  const chartW = totalDays * dayW;
  const labelW = 200;

  let html = '<div class="min-w-full" style="min-width:' + (labelW + chartW + 24) + 'px">';

  // Header row - months
  html += '<div class="flex border-b border-slate-200 sticky top-0 bg-white z-10">';
  html += '<div class="shrink-0 border-r border-slate-100 px-3 py-2 text-xs font-medium text-slate-500" style="width:' + labelW + 'px">Projeto</div>';
  html += '<div class="relative" style="width:' + chartW + 'px;height:36px">';
  months.forEach(m => {
    html += '<div class="absolute top-0 bottom-0 border-r border-slate-100 flex items-center justify-center text-xs font-medium text-slate-600" style="left:' + (m.left * dayW) + 'px;width:' + (m.width * dayW) + 'px">' + m.label + '</div>';
  });
  html += '</div></div>';

  // Rows
  list.forEach((p, idx) => {
    const ini = parseDate(p.inicio);
    const fim = parseDate(p.fim);
    const hasDates = Boolean(ini && fim);
    const startOff = hasDates ? daysBetween(minD, ini) : 0;
    const dur = hasDates ? Math.max(daysBetween(ini, fim), 1) : 0;
    const left = startOff * dayW;
    const width = Math.max(dur * dayW, dayW);
    const pct = Math.min(Math.max(p.pct || 0, 0), 1);
    const colors = ganttBarColor(p);
    const bg = idx % 2 === 0 ? 'bg-white' : 'bg-slate-50/80';

    html += `<div class="flex border-b border-slate-100 ${bg} hover:bg-brand-50/40 transition cursor-pointer group" onclick="openModal(${inlineJsArgument(p.id)})">`;
    // Label
    html += '<div class="shrink-0 border-r border-slate-100 px-3 py-2.5 flex flex-col justify-center" style="width:' + labelW + 'px">';
    const projectActivities = activitiesByProject.get(p.id) || [];
    const expanded = ganttExpanded.has(p.id);
    html += '<div class="flex items-center gap-1.5">';
    if (projectActivities.length) {
      html += '<button type="button" onclick="event.stopPropagation(); toggleGanttProject(' + inlineJsArgument(p.id) + ')" class="-ml-1 flex h-4 w-4 shrink-0 items-center justify-center rounded text-slate-400 hover:bg-slate-200 hover:text-slate-700" aria-expanded="' + expanded + '" aria-label="' + (expanded ? 'Recolher' : 'Expandir') + ' atividades de ' + escapeHtml(p.id) + '" title="' + projectActivities.length + (projectActivities.length === 1 ? ' atividade com datas' : ' atividades com datas') + '">' +
        '<svg class="h-3 w-3 transition-transform ' + (expanded ? 'rotate-90' : '') + '" fill="none" stroke="currentColor" viewBox="0 0 24 24" aria-hidden="true"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="3" d="M9 5l7 7-7 7"/></svg></button>';
    }
    html += '<span class="font-mono text-[10px] font-semibold text-brand-600">' + escapeHtml(p.id) + '</span>';
    if (p.situacao === 'ATENÇÃO' || p.situacao === 'ATRASADO') {
      html += '<span class="w-1.5 h-1.5 rounded-full ' + (p.situacao === 'ATRASADO' ? 'bg-red-500' : 'bg-amber-500') + '" title="' + escapeHtml(p.alerta_atividade ? projectActivityAlertText(p) : p.situacao) + '"></span>';
    }
    html += '</div>';
    html += '<p class="text-xs text-slate-700 line-clamp-1 leading-tight mt-0.5" title="' + escapeHtml(p.nome) + '">' + escapeHtml(p.nome) + '</p>';
    html += '<p class="text-[10px] text-slate-400 mt-0.5">' + (hasDates ? formatDate(p.inicio) + ' → ' + formatDate(p.fim) : 'Sem datas cadastradas') + ' · ' + formatPct(p.pct) + '</p>';
    html += '</div>';

    // Chart cell
    html += '<div class="relative py-2.5" style="width:' + chartW + 'px;height:56px">';
    // Today line
    if (showToday) {
      html += '<div class="absolute top-0 bottom-0 w-0.5 bg-red-500/70 z-[5]" style="left:' + (todayOff * dayW) + 'px" title="Hoje"></div>';
    }
    // Track (full duration)
    if (hasDates) {
      html += '<div class="absolute top-1/2 -translate-y-1/2 h-5 rounded-md ' + colors.track + ' overflow-hidden" style="left:' + left + 'px;width:' + width + 'px">';
      html += '<div class="h-full ' + colors.fill + ' rounded-md transition-all" style="width:' + (pct * 100) + '%"></div>';
      html += '</div>';
    } else {
      html += '<span class="absolute top-1/2 -translate-y-1/2 text-xs text-slate-400" style="left:8px">Datas pendentes</span>';
    }
    // Com o projeto recolhido, sinaliza no fim de cada atividade com prazo crítico
    if (!expanded) {
      projectActivities.forEach(a => {
        const state = activityDeadlineState(a);
        if (!state || (state.estado !== 'atrasada' && state.estado !== 'atencao')) return;
        const markerLeft = daysBetween(minD, parseDate(a.fim)) * dayW;
        html += '<span class="absolute top-1/2 z-[6] -translate-x-1/2 -translate-y-1/2 h-3 w-3 rotate-45 rounded-[2px] ring-2 ring-white ' + ganttActivityColor(state.estado) + '" style="left:' + markerLeft + 'px" title="' + escapeHtml(shortText(a.descricao, 80) + ' · ' + activityDeadlineLabel(state)) + '"></span>';
      });
    }
    html += '</div></div>';

    // Linhas das atividades (projeto expandido)
    if (expanded) {
      projectActivities.forEach(a => {
        const state = activityDeadlineState(a);
        const aIni = parseDate(a.inicio);
        const aFim = parseDate(a.fim);
        const aLeft = daysBetween(minD, aIni) * dayW;
        const aWidth = Math.max(daysBetween(aIni, aFim) * dayW, dayW);
        const stateLabel = activityDeadlineLabel(state);
        const tooltip = (a.descricao || '') + ' · ' + formatDate(a.inicio) + ' → ' + formatDate(a.fim) + (stateLabel ? ' · ' + stateLabel : state.estado === 'concluida' ? ' · Concluída' : '');
        html += `<div class="flex border-b border-slate-100 bg-slate-50/60 hover:bg-brand-50/40 transition cursor-pointer" onclick="openModal(${inlineJsArgument(p.id)})">`;
        html += '<div class="shrink-0 border-r border-slate-100 py-1.5 pl-8 pr-3 flex flex-col justify-center" style="width:' + labelW + 'px" title="' + escapeHtml(tooltip) + '">';
        html += '<p class="truncate text-[11px] leading-tight text-slate-700">' + escapeHtml(shortText(a.descricao || a.atualizacao, 60)) + '</p>';
        html += '<p class="truncate text-[10px] mt-0.5 ' + (state.estado === 'atrasada' ? 'text-red-600 font-medium' : state.estado === 'atencao' ? 'text-amber-600 font-medium' : 'text-slate-400') + '">' + escapeHtml(formatDate(a.inicio) + ' → ' + formatDate(a.fim) + (stateLabel ? ' · ' + stateLabel : '')) + '</p>';
        html += '</div>';
        html += '<div class="relative" style="width:' + chartW + 'px;height:40px">';
        if (showToday) {
          html += '<div class="absolute top-0 bottom-0 w-0.5 bg-red-500/70 z-[5]" style="left:' + (todayOff * dayW) + 'px" title="Hoje"></div>';
        }
        html += '<div class="absolute top-1/2 -translate-y-1/2 h-3.5 rounded ' + ganttActivityColor(state.estado) + '" style="left:' + aLeft + 'px;width:' + aWidth + 'px" title="' + escapeHtml(tooltip) + '"></div>';
        html += '</div></div>';
      });
    }
  });

  html += '</div>';
  const previousScroll = container.scrollLeft;
  const alreadyRendered = container.dataset.rendered === '1';
  container.innerHTML = html;
  container.dataset.rendered = '1';

  if (alreadyRendered) {
    // Expandir/recolher ou filtrar não deve fazer a barra de rolagem voltar para hoje
    container.scrollLeft = previousScroll;
  } else if (showToday) {
    // Primeira exibição: rola até a linha de hoje
    const scrollTo = Math.max(0, (todayOff * dayW) - 120);
    setTimeout(() => { container.scrollLeft = scrollTo; }, 50);
  }
}

const KANBAN_STATUSES = [
  'Não iniciado', 'Em andamento', 'Em validação', 'Aguardando terceiro',
  'Em espera', 'Bloqueado', 'Concluído',
];

function kanbanFilteredProjects() {
  const query = (document.getElementById('kanban-search')?.value || '').trim().toLowerCase();
  const priority = document.getElementById('kanban-prioridade')?.value || '';
  const onlyMine = !!document.getElementById('kanban-mine')?.checked;
  return DATA.projects.filter(project => {
    if (priority && project.prioridade !== priority) return false;
    if (onlyMine && !(project.created_by === CURRENT_USER_ID || isCurrentUserResponsible(project.id))) return false;
    if (query && ![project.id, project.nome, project.responsavel].some(value => String(value || '').toLowerCase().includes(query))) return false;
    return true;
  });
}

function kanbanCardHtml(project) {
  const editable = canEditProject(project);
  const pendingTasks = DATA.history.reduce((count, update) => update.projeto_id !== project.id || !Array.isArray(update.tarefas)
    ? count : count + update.tarefas.filter(task => !task.concluida).length, 0);
  const owners = (project.responsavel || '').split(',').map(name => name.trim()).filter(Boolean);
  const ownerLabel = owners.length ? owners.join(', ') : 'Sem responsável';
  const ownerAvatars = owners.slice(0, 3).map(name => {
    const words = name.split(/\s+/).filter(Boolean);
    const initials = words.length > 1 ? words[0][0] + words[words.length - 1][0] : (words[0] || '?').slice(0, 2);
    return '<span class="kanban-avatar" title="' + escapeHtml(name) + '">' + escapeHtml(initials.toUpperCase()) + '</span>';
  }).join('') + (owners.length > 3
    ? '<span class="kanban-avatar kanban-avatar-more" title="' + (owners.length - 3) + ' outros responsáveis">+' + (owners.length - 3) + '</span>'
    : '');
  const progress = Math.max(0, Math.min(100, Math.round((Number(project.pct) || 0) * 100)));
  const endDate = project.fim_previsto || project.fim;
  const moveSelect = editable
    ? '<label class="sr-only" for="kanban-move-' + escapeHtml(project.id) + '">Mover ' + escapeHtml(project.id) + ' para</label>' +
      '<select id="kanban-move-' + escapeHtml(project.id) + '" onclick="event.stopPropagation()" onchange="requestKanbanMove(' + inlineJsArgument(project.id) + ', this.value); this.value=\'\'" class="mt-2 w-full rounded-md border border-slate-200 bg-white px-2 py-1 text-xs text-slate-600">' +
      '<option value="">Mover para…</option>' + KANBAN_STATUSES.filter(stage => stage !== project.etapa).map(stage => '<option value="' + escapeHtml(stage) + '">' + escapeHtml(stage) + '</option>').join('') + '</select>'
    : '';
  return '<article class="kanban-card' + (editable ? ' kanban-card-editable' : '') + ' cursor-pointer rounded-xl border border-slate-200 bg-white p-3 shadow-sm hover:border-brand-300" data-project-id="' + escapeHtml(project.id) + '"' +
    (editable ? ' draggable="true" ondragstart="kanbanDragStart(event, ' + inlineJsArgument(project.id) + ')" ondragend="kanbanDragEnd(event)"' : '') +
    ' onclick="openModal(' + inlineJsArgument(project.id) + ')">' +
    '<div class="flex items-center justify-between gap-2"><p class="font-mono text-[11px] text-slate-400">' + escapeHtml(project.id) + '</p>' +
    (editable ? '<span class="kanban-drag-handle" aria-hidden="true" title="Arraste para mover">⠿</span>' : '') + '</div>' +
    '<p class="mt-0.5 text-sm font-medium leading-snug text-slate-800">' + escapeHtml(shortText(project.nome, 90)) + '</p>' +
    '<div class="mt-2 flex flex-wrap gap-1">' + badge(prioridadeBadge(project.prioridade), project.prioridade || '—') +
      badge(situacaoBadge(project.situacao), project.situacao || '—') + '</div>' +
    '<div class="mt-3 flex items-center justify-between gap-2"><div class="kanban-avatars" aria-label="Responsáveis: ' + escapeHtml(ownerLabel) + '">' +
    (ownerAvatars || '<span class="text-xs text-slate-500">' + escapeHtml(ownerLabel) + '</span>') + '</div>' +
    (endDate ? '<span class="text-xs text-slate-500" title="Fim previsto">◷ ' + escapeHtml(formatDate(endDate)) + '</span>' : '') + '</div>' +
    '<div class="mt-3 flex items-center gap-2" aria-label="Conclusão: ' + progress + '%"><div class="kanban-progress-track"><div class="kanban-progress-fill" style="width:' + progress + '%"></div></div><span class="text-[11px] font-medium text-slate-500">' + progress + '%</span></div>' +
    (pendingTasks ? '<p class="mt-2 text-xs font-medium text-amber-700">' + pendingTasks + (pendingTasks === 1 ? ' tarefa pendente' : ' tarefas pendentes') + '</p>' : '') +
    moveSelect + '</article>';
}

function renderKanban() {
  const board = document.getElementById('kanban-board');
  if (!board) return;
  const projects = kanbanFilteredProjects();
  board.innerHTML = KANBAN_STATUSES.map((stage, index) => {
    const cards = projects.filter(project => (KANBAN_STATUSES.includes(project.etapa) ? project.etapa : 'Não iniciado') === stage);
    return '<section class="kanban-column kanban-column-' + index + ' w-72 shrink-0 rounded-2xl bg-slate-100 p-2" data-status="' + escapeHtml(stage) + '" ondragover="kanbanDragOver(event)" ondragenter="kanbanDragEnter(event)" ondragleave="kanbanDragLeave(event)" ondrop="kanbanDrop(event, ' + inlineJsArgument(stage) + ')" aria-label="' + escapeHtml(stage) + '">' +
      '<header class="kanban-column-header flex items-center justify-between px-1 py-1.5">' + badge(statusBadge(stage), stage) + '<span class="kanban-column-count">' + cards.length + '</span></header>' +
      '<div class="kanban-column-cards space-y-2">' + (cards.length ? cards.map(kanbanCardHtml).join('') : '<p class="kanban-empty px-1 py-3 text-center text-xs text-slate-400">Nenhum projeto</p>') + '</div></section>';
  }).join('');
}

function kanbanDragStart(event, projectId) {
  event.dataTransfer.setData('text/plain', projectId);
  event.dataTransfer.effectAllowed = 'move';
  event.currentTarget.classList.add('is-dragging');
  document.getElementById('kanban-board')?.classList.add('is-dragging');
}

function kanbanDragEnd(event) {
  event.currentTarget.classList.remove('is-dragging');
  document.querySelectorAll('.kanban-column.is-drop-target').forEach(column => column.classList.remove('is-drop-target'));
  document.getElementById('kanban-board')?.classList.remove('is-dragging');
}

function kanbanDragOver(event) {
  event.preventDefault();
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
}

function kanbanDragEnter(event) {
  const column = event.currentTarget;
  if (!column.contains(event.relatedTarget)) column.classList.add('is-drop-target');
}

function kanbanDragLeave(event) {
  const column = event.currentTarget;
  if (!column.contains(event.relatedTarget)) column.classList.remove('is-drop-target');
}

function kanbanDrop(event, stage) {
  event.preventDefault();
  event.currentTarget.classList.remove('is-drop-target');
  const projectId = event.dataTransfer.getData('text/plain');
  if (projectId) requestKanbanMove(projectId, stage);
}

function requestKanbanMove(projectId, stage) {
  const project = DATA.projects.find(item => item.id === projectId);
  if (!project || !stage || stage === project.etapa) return;
  if (!canEditProject(project)) return showToast('Somente o criador, responsáveis ou administradores podem mover este projeto');
  currentProjectId = projectId;
  openUpdateForm();
  updateOpenedFromKanban = true;
  document.getElementById('upd-status').value = stage;
  document.getElementById('upd-texto').value = 'Projeto movido no Kanban de "' + project.etapa + '" para "' + stage + '".';
  document.getElementById('upd-texto').focus();
}

function switchView(view) {
  document.getElementById('view-dashboard').classList.toggle('hidden', view !== 'dashboard');
  document.getElementById('view-projects').classList.toggle('hidden', view !== 'projects');
  const kanbanEl = document.getElementById('view-kanban');
  if (kanbanEl) kanbanEl.classList.toggle('hidden', view !== 'kanban');
  const cronEl = document.getElementById('view-cronograma');
  if (cronEl) cronEl.classList.toggle('hidden', view !== 'cronograma');
  const reportEl = document.getElementById('view-relatorio');
  if (reportEl) reportEl.classList.toggle('hidden', view !== 'relatorio');
  const auditEl = document.getElementById('view-alteracoes');
  if (auditEl) auditEl.classList.toggle('hidden', view !== 'alteracoes');
  const kanbanEl = document.getElementById('view-kanban');
  if (kanbanEl) kanbanEl.classList.toggle('hidden', view !== 'kanban');
  document.querySelectorAll('.nav-btn').forEach(b => {
    b.classList.remove('bg-brand-600','text-white');
    b.classList.add('text-slate-300','hover:bg-slate-800');
  });
  const active = document.getElementById('nav-' + view);
  if (active) { active.classList.add('bg-brand-600','text-white'); active.classList.remove('text-slate-300','hover:bg-slate-800'); }
  document.getElementById('mnav-dashboard').classList.toggle('text-brand-600', view==='dashboard');
  document.getElementById('mnav-dashboard').classList.toggle('text-slate-400', view!=='dashboard');
  document.getElementById('mnav-projects').classList.toggle('text-brand-600', view==='projects');
  document.getElementById('mnav-projects').classList.toggle('text-slate-400', view!=='projects');
  const mKanban = document.getElementById('mnav-kanban');
  if (mKanban) {
    mKanban.classList.toggle('text-brand-600', view==='kanban');
    mKanban.classList.toggle('text-slate-400', view!=='kanban');
  }
  const mCron = document.getElementById('mnav-cronograma');
  if (mCron) {
    mCron.classList.toggle('text-brand-600', view==='cronograma');
    mCron.classList.toggle('text-slate-400', view!=='cronograma');
  }
  const mReport = document.getElementById('mnav-relatorio');
  if (mReport) {
    mReport.classList.toggle('text-brand-600', view==='relatorio');
    mReport.classList.toggle('text-slate-400', view!=='relatorio');
  }
  if (view === 'projects') filterProjects();
  if (view === 'kanban') renderKanban();
  if (view === 'cronograma') renderGantt();
  if (view === 'alteracoes') initAuditView();
  if (view === 'kanban') renderKanban();
}

function generateReport() {
  const btn = document.getElementById('btn-generate-report');
  const reportContent = document.getElementById('report-content');
  const reportLoading = document.getElementById('report-loading');
  const reportEmpty = document.getElementById('report-empty');
  const btnDownload = document.getElementById('btn-download-report');
  const btnPrint = document.getElementById('btn-print-report');
  const stats = document.getElementById('report-stats');
  
  btn.disabled = true;
  reportLoading.classList.remove('hidden');
  reportContent.classList.add('hidden');
  reportEmpty.classList.add('hidden');
  stats.classList.add('hidden');
  
  appApiClient.get('/reports/consolidated')
    .then(({ data }) => {
      if (!data || !data.rows || data.rows.length === 0) {
        reportLoading.classList.add('hidden');
        reportEmpty.classList.remove('hidden');
        return;
      }
      
      const reportData = data;
      document.getElementById('report-total-projects').textContent = reportData.total + ' projetos';
      document.getElementById('report-generated-at').textContent = new Date(reportData.generated_at).toLocaleString('pt-BR');
      
      renderReportContent(reportData.rows);
      reportLoading.classList.add('hidden');
      reportContent.classList.remove('hidden');
      stats.classList.remove('hidden');
      btnDownload.classList.remove('hidden');
      btnPrint.classList.remove('hidden');
      btn.disabled = false;
    })
    .catch((e) => {
      console.error('Erro ao gerar relatório:', e);
      reportLoading.classList.add('hidden');
      showToast('Erro ao gerar relatório');
      btn.disabled = false;
    });
}

function downloadReport() {
  const a = document.createElement('a');
  a.href = appApiClient.apiBaseUrl + '/reports/consolidated?format=xlsx';
  a.download = 'relatorio_consolidado_' + todayISO() + '.xlsx';
  a.click();
}

function printReport() {
  document.body.classList.add('printing-report');
  window.addEventListener('afterprint', () => document.body.classList.remove('printing-report'), { once: true });
  window.print();
}

function renderReportContent(projects) {
  const container = document.getElementById('report-content');

  projects.forEach(project => {
    recalculateProject(project);
    if (!project.responsavel) project.responsavel = 'A definir';
  });

  const completed = projects.filter(project => project.etapa === 'Concluído');
  const notStarted = projects.filter(project => project.etapa === 'Não iniciado');
  const underway = projects.filter(project => !['Concluído', 'Não iniciado'].includes(project.etapa));
  const generatedAt = new Date();
  const projectRows = (items, type) => items.map(project => renderReportRow(project, type)).join('');
  const summary = renderReportSummary(projects);
  const attention = renderReportAttention(projects);

  container.innerHTML = `
    <article class="report-page">
      <header class="report-heading">
        <img src="hcp-gestao-logo.png" alt="HCP Gestão" class="report-logo">
        <div>
          <h2>Monitoramento de Projetos</h2>
          <p>HCP · Portfólio de TI e Infraestrutura Hospitalar | Posição em ${escapeHtml(generatedAt.toLocaleDateString('pt-BR'))}</p>
        </div>
      </header>
      <div class="report-metrics">${summary}</div>

      <section class="report-section">
        <h3>1. Projetos em andamento e em espera</h3>
        ${underway.length
          ? `<table class="report-table"><thead><tr><th>Projeto</th><th>Status / avanço</th><th>Responsáveis</th><th>Prazo</th><th>Ponto de acompanhamento</th></tr></thead><tbody>${projectRows(underway, 'follow-up')}</tbody></table>`
          : '<p class="report-empty-note">Nenhum projeto em andamento ou em espera.</p>'}
      </section>

      <section class="report-section">
        <h3>2. Projetos não iniciados</h3>
        ${notStarted.length
          ? `<table class="report-table"><thead><tr><th>Projeto</th><th>Responsáveis</th><th>Prazo / planejamento</th><th>Observação</th></tr></thead><tbody>${projectRows(notStarted, 'planning')}</tbody></table>`
          : '<p class="report-empty-note">Nenhum projeto não iniciado.</p>'}
      </section>
      <p class="report-page-footer">HCP | Monitoramento de Projetos de TI e Infraestrutura · ${escapeHtml(generatedAt.toLocaleDateString('pt-BR'))}</p>
    </article>

    <article class="report-page report-page-continuation">
      <header class="report-heading report-heading-continuation">
        <img src="hcp-gestao-logo.png" alt="HCP Gestão" class="report-logo">
        <div>
          <h2>Monitoramento de Projetos · Continuação</h2>
          <p>Síntese gerencial, pontos de atenção e entregas concluídas</p>
        </div>
      </header>

      <section class="report-section">
        <h3>3. Pontos de atenção gerencial</h3>
        <table class="report-table report-attention-table">
          <thead><tr><th>Prioridade</th><th>Ponto de atenção</th></tr></thead>
          <tbody>${attention}</tbody>
        </table>
      </section>

      <section class="report-section">
        <h3>4. Resumo dos projetos concluídos</h3>
        ${completed.length
          ? `<table class="report-table"><thead><tr><th>Projeto</th><th>Responsáveis</th><th>Conclusão / resultado registrado</th></tr></thead><tbody>${projectRows(completed, 'completed')}</tbody></table>`
          : '<p class="report-empty-note">Nenhum projeto concluído.</p>'}
      </section>
      <p class="report-consistency-note">Os quantitativos do painel refletem os status registrados no sistema. Informações de resultado, responsáveis e próximos passos dependem dos registros disponíveis em cada projeto.</p>
      <p class="report-page-footer">HCP | Monitoramento de Projetos de TI e Infraestrutura · ${escapeHtml(generatedAt.toLocaleDateString('pt-BR'))}</p>
    </article>
  `;
}

function renderReportSummary(projects) {
  const total = projects.length;
  const completed = projects.filter(project => project.etapa === 'Concluído').length;
  const inProgress = projects.filter(project => project.etapa === 'Em andamento').length;
  const pending = total - completed - inProgress;

  return `
    <div class="report-metric"><strong>${total}</strong><span>Total</span></div>
    <div class="report-metric"><strong>${completed}</strong><span>Concluídos</span></div>
    <div class="report-metric"><strong>${inProgress}</strong><span>Em andamento</span></div>
    <div class="report-metric"><strong>${pending}</strong><span>Pendentes</span></div>
  `;
}

function latestProjectHistory(projectId) {
  return DATA.history
    .filter(history => history.projeto_id === projectId)
    .sort((a, b) => new Date(b.data_evento) - new Date(a.data_evento) || (b.id || 0) - (a.id || 0))[0] || null;
}

function renderReportRow(project, type) {
  const history = latestProjectHistory(project.id);
  const name = `${escapeHtml(project.nome)} <span class="report-project-id">${escapeHtml(project.id)}</span>`;
  const responsible = escapeHtml(project.responsavel || 'A definir');
  const deadline = project.fim ? formatDate(project.fim) : 'Sem período definido';
  let cells;

  if (type === 'follow-up') {
    const progress = `${escapeHtml(project.etapa)} · ${formatPct(project.pct)}`;
    const followUp = [history?.relacao ? `Impedimento: ${history.relacao}` : '', history?.proxima_acao || 'Próximo passo não informado.']
      .filter(Boolean).map(escapeHtml).join(' ');
    cells = `<td>${name}</td><td>${progress}</td><td>${responsible}</td><td>${escapeHtml(deadline)}</td><td>${followUp}</td>`;
  } else if (type === 'planning') {
    const planning = project.inicio && project.fim
      ? `${formatDate(project.inicio)} a ${formatDate(project.fim)}`
      : 'Em planejamento';
    const observation = history?.proxima_acao || project.escopo || 'Observação não informada.';
    cells = `<td>${name}</td><td>${responsible}</td><td>${escapeHtml(planning)}</td><td>${escapeHtml(observation)}</td>`;
  } else {
    const result = history?.descricao || project.beneficios || 'Resultado não informado.';
    cells = `<td>${name}</td><td>${responsible}</td><td>${escapeHtml(`${formatPct(project.pct)} · ${result}`)}</td>`;
  }

  return `<tr>${cells}</tr>`;
}

function renderReportAttention(projects) {
  const activeProjects = projects.filter(project => project.etapa !== 'Concluído');
  const overdueProjects = activeProjects
    .filter(project => project.fim && project.fim < todayISO())
    .sort((a, b) => a.fim.localeCompare(b.fim));
  const nearestDeadlines = activeProjects
    .filter(project => project.fim && project.fim >= todayISO())
    .sort((a, b) => a.fim.localeCompare(b.fim))
    .slice(0, 3)
    .map(project => `${project.nome} (${formatDate(project.fim)})`);
  const dependentProjects = activeProjects.filter(project => {
    const history = latestProjectHistory(project.id);
    return ['Em espera', 'Em validação', 'Aguardando terceiro', 'Bloqueado'].includes(project.etapa) || Boolean(history?.relacao);
  });
  const unscheduledProjects = activeProjects.filter(project => !project.inicio || !project.fim);
  const missingNextAction = activeProjects.filter(project => !latestProjectHistory(project.id)?.proxima_acao);
  const attentionRows = [
    ['Prazos próximos', [
      overdueProjects.length ? `Prazos vencidos: ${overdueProjects.map(project => `${project.nome} (${formatDate(project.fim)})`).join('; ')}.` : '',
      nearestDeadlines.length ? `Próximos prazos registrados: ${nearestDeadlines.join('; ')}.` : 'Nenhum prazo futuro informado para os projetos em aberto.'
    ].filter(Boolean).join(' ')],
    ['Validação / dependências', dependentProjects.length ? dependentProjects.map(project => {
      const history = latestProjectHistory(project.id);
      return `${project.nome}: ${history?.relacao || project.etapa}`;
    }).join('; ') : 'Nenhuma dependência ou validação pendente registrada.'],
    ['Projetos sem cronograma', unscheduledProjects.length ? unscheduledProjects.map(project => project.nome).join('; ') : 'Todos os projetos em aberto possuem início e fim cadastrados.'],
    ['Qualidade dos registros', missingNextAction.length ? `Próxima ação não informada em: ${missingNextAction.map(project => project.nome).join('; ')}.` : 'Todos os projetos em aberto possuem próxima ação registrada.']
  ];

  return attentionRows.map(([priority, text]) => `<tr><th scope="row">${escapeHtml(priority)}</th><td>${escapeHtml(text)}</td></tr>`).join('');
}

document.addEventListener('keydown', e => {
  if (e.key === 'Escape') { closeModal(); closeUpdateForm(); closeProjectForm(); }
});


// ========== LOG DE ALTERAÇÕES ==========
// Somente leitura: o servidor não oferece rotas para editar ou apagar registros.
const AUDIT_PAGE_SIZE = 50;
let auditOffset = 0;
let auditViewReady = false;

function auditTzOffset() { return new Date().getTimezoneOffset(); }

function formatDateTime(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '—';
  return date.toLocaleDateString('pt-BR') + ' ' + date.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
}

function auditActionColor(action) {
  if (action === 'project_deleted' || action === 'activity_deleted' || action === 'responsible_removed') return 'bg-red-100 text-red-800';
  if (action === 'project_created' || action === 'activity_created' || action === 'responsible_added') return 'bg-emerald-100 text-emerald-800';
  if (action === 'project_deadline_extended' || action === 'status_changed') return 'bg-amber-100 text-amber-800';
  return 'bg-sky-100 text-sky-800';
}

function auditChangesHtml(entry) {
  const changes = Array.isArray(entry.changes) ? entry.changes : [];
  if (!changes.length) return '';
  return '<ul class="mt-1.5 space-y-0.5 text-xs text-slate-600">' + changes.map(change => {
    const before = change.antes === undefined || change.antes === null || change.antes === '' ? null : String(change.antes);
    const after = change.depois === undefined || change.depois === null || change.depois === '' ? null : String(change.depois);
    const detail = before !== null && after !== null
      ? '<span class="text-slate-400 line-through">' + escapeHtml(shortText(before, 120)) + '</span> → <span class="font-medium text-slate-700">' + escapeHtml(shortText(after, 120)) + '</span>'
      : after !== null ? '<span class="font-medium text-slate-700">' + escapeHtml(shortText(after, 160)) + '</span>'
      : before !== null ? '<span class="text-slate-400 line-through">' + escapeHtml(shortText(before, 160)) + '</span>' : '—';
    return '<li><span class="font-medium">' + escapeHtml(change.campo || '') + ':</span> ' + detail + '</li>';
  }).join('') + '</ul>';
}

function auditEntryHtml(entry, { showProject = true } = {}) {
  const exists = DATA.projects.some(project => project.id === entry.project_id);
  const projectHtml = !showProject ? '' : exists
    ? '<button onclick="openModal(' + inlineJsArgument(entry.project_id) + ')" class="font-mono text-xs text-brand-600 hover:underline">' + escapeHtml(entry.project_id) + '</button><span class="text-xs text-slate-600">' + escapeHtml(shortText(entry.project_name, 70)) + '</span>'
    : '<span class="font-mono text-xs text-slate-500">' + escapeHtml(entry.project_id) + '</span><span class="text-xs text-slate-400">' + escapeHtml(shortText(entry.project_name, 70)) + ' (projeto excluído)</span>';
  return '<div class="py-3"><div class="flex flex-wrap items-center gap-x-2 gap-y-1">' +
    '<span class="text-xs text-slate-400">' + escapeHtml(formatDateTime(entry.created_at)) + '</span>' +
    badge(auditActionColor(entry.action), entry.action_label || entry.action) + projectHtml +
    '<span class="text-xs text-slate-500">· por <span class="font-medium text-slate-700">' + escapeHtml(entry.actor_name || 'Sistema') + '</span></span></div>' +
    (entry.entity_label ? '<p class="mt-1 text-sm text-slate-700">' + escapeHtml(shortText(entry.entity_label, 200)) + '</p>' : '') +
    auditChangesHtml(entry) + '</div>';
}

async function refreshAuditWidgets() {
  try {
    const [latest, unseen] = await Promise.all([
      appApiClient.get('/audit-log/latest?limit=12'),
      appApiClient.get('/audit-log/unseen')
    ]);
    AUDIT_LATEST = latest.data || [];
    AUDIT_UNSEEN = unseen.data || {};
  } catch (error) {
    console.error('Erro ao carregar o log de alterações:', error);
    AUDIT_LATEST = [];
    AUDIT_UNSEEN = {};
  }
  renderDashboardChanges();
  renderProjectNotices();
  renderAuditNavBadge();
}

function renderAuditNavBadge() {
  const badgeEl = document.getElementById('nav-alteracoes-badge');
  if (!badgeEl) return;
  const total = Object.values(AUDIT_UNSEEN).reduce((sum, value) => sum + value, 0);
  badgeEl.textContent = total > 99 ? '99+' : String(total);
  badgeEl.classList.toggle('hidden', !total);
}

function renderDashboardChanges() {
  const card = document.getElementById('dashboard-changes-card');
  if (!card) return;
  card.classList.toggle('hidden', !CURRENT_USER_ID);
  document.getElementById('dashboard-changes').innerHTML = AUDIT_LATEST.length
    ? AUDIT_LATEST.map(entry => auditEntryHtml(entry)).join('')
    : '<p class="py-2 text-sm text-slate-400">Nenhuma alteração registrada ainda nos projetos que você acompanha.</p>';
}

function showModalTab(tab) {
  if (!document.getElementById('modal-tab-btn-' + tab)) return;
  ['details', 'comments', 'changes'].forEach(name => {
    const panel = document.getElementById('modal-tab-' + name);
    const button = document.getElementById('modal-tab-btn-' + name);
    const active = name === tab;
    if (panel) panel.classList.toggle('hidden', !active);
    if (button) {
      button.classList.toggle('border-brand-600', active);
      button.classList.toggle('text-brand-600', active);
      button.classList.toggle('border-transparent', !active);
      button.classList.toggle('text-slate-500', !active);
    }
  });
  if (tab === 'changes') loadProjectChanges(currentProjectId);
  if (tab === 'comments') loadProjectComments(currentProjectId);
}

async function loadProjectChanges(projectId) {
  const container = document.getElementById('modal-tab-changes');
  if (!container || !projectId) return;
  container.innerHTML = '<p class="py-3 text-sm text-slate-400">Carregando alterações…</p>';
  try {
    const params = new URLSearchParams({ project_id: projectId, limit: '100', tz_offset: String(auditTzOffset()) });
    const { data } = await appApiClient.get('/audit-log?' + params);
    if (currentProjectId !== projectId) return;
    const items = data.items || [];
    container.innerHTML = items.length
      ? '<div class="divide-y divide-slate-100">' + items.map(entry => auditEntryHtml(entry, { showProject: false })).join('') + '</div>' +
        (data.total > items.length ? '<p class="pt-3 text-center text-xs text-slate-400">Mostrando as ' + items.length + ' alterações mais recentes de ' + data.total + '.</p>' : '')
      : '<p class="py-3 text-sm text-slate-400">Nenhuma alteração registrada para este projeto desde que o log foi ativado.</p>';
    if (isCurrentUserResponsible(projectId) && AUDIT_UNSEEN[projectId]) {
      await appApiClient.post('/audit-log/seen', { project_id: projectId });
      delete AUDIT_UNSEEN[projectId];
      renderProjectNotices();
      renderAuditNavBadge();
    }
  } catch (error) {
    console.error('Erro ao carregar alterações do projeto:', error);
    container.innerHTML = '<p class="py-3 text-sm text-red-600">Não foi possível carregar as alterações.</p>';
  }
}

async function initAuditView() {
  const subtitle = document.getElementById('audit-subtitle');
  if (subtitle) {
    subtitle.textContent = (CURRENT_IS_ADMIN ? 'Todas as alterações em todos os projetos. ' : 'Alterações nos projetos pelos quais você é responsável. ')
      + 'Histórico somente leitura: nenhum registro pode ser editado ou apagado.';
  }
  if (!auditViewReady) {
    try {
      const { data } = await appApiClient.get('/audit-log/filters');
      const fill = (id, options) => {
        const select = document.getElementById(id);
        select.innerHTML = '<option value="">Todos</option>' + options.map(option => '<option value="' + escapeHtml(option.value) + '">' + escapeHtml(option.label) + '</option>').join('');
      };
      fill('audit-filter-project', (data.projects || []).map(item => ({ value: item.id, label: item.id + ' · ' + shortText(item.name, 50) })));
      fill('audit-filter-actor', (data.actors || []).map(item => ({ value: item.id, label: item.name })));
      fill('audit-filter-action', (data.actions || []).map(item => ({ value: item.value, label: item.label })));
      auditViewReady = true;
    } catch (error) {
      console.error('Erro ao carregar filtros do log:', error);
    }
  }
  loadAuditView(true);
}

function clearAuditFilters() {
  ['audit-filter-project', 'audit-filter-actor', 'audit-filter-action', 'audit-filter-from', 'audit-filter-to']
    .forEach(id => { document.getElementById(id).value = ''; });
  loadAuditView(true);
}

async function loadAuditView(reset) {
  if (reset) auditOffset = 0;
  const list = document.getElementById('audit-list');
  const params = new URLSearchParams({ limit: String(AUDIT_PAGE_SIZE), offset: String(auditOffset), tz_offset: String(auditTzOffset()) });
  [['project_id', 'audit-filter-project'], ['actor_id', 'audit-filter-actor'], ['action', 'audit-filter-action'], ['date_from', 'audit-filter-from'], ['date_to', 'audit-filter-to']]
    .forEach(([key, id]) => { const value = document.getElementById(id).value; if (value) params.set(key, value); });
  if (reset) list.innerHTML = '<p class="py-3 text-sm text-slate-400">Carregando…</p>';
  try {
    const { data } = await appApiClient.get('/audit-log?' + params);
    const items = data.items || [];
    const html = items.map(entry => auditEntryHtml(entry)).join('');
    list.innerHTML = reset ? (html || '<p class="py-3 text-sm text-slate-400">Nenhuma alteração encontrada para os filtros escolhidos.</p>') : list.innerHTML + html;
    auditOffset += items.length;
    document.getElementById('audit-count').textContent = data.total + (data.total === 1 ? ' alteração' : ' alterações') + ' · exibindo ' + auditOffset;
    document.getElementById('audit-more').classList.toggle('hidden', auditOffset >= data.total);
  } catch (error) {
    console.error('Erro ao carregar o log:', error);
    list.innerHTML = '<p class="py-3 text-sm text-red-600">Não foi possível carregar o log de alterações.</p>';
  }
}


// ========== VERSÃO ==========
function formatReleaseDate(value) {
  const parts = String(value || '').split('-');
  return parts.length === 3 ? parts[2] + '/' + parts[1] + '/' + parts[0] : '';
}

async function showAppVersion() {
  let text = 'MonitorProjetos v' + APP_VERSION + ' · ' + formatReleaseDate(APP_RELEASED);
  let mismatch = false;
  try {
    const { data } = await appApiClient.get('/version');
    if (data && data.version && data.version !== APP_VERSION) {
      text += ' · API v' + data.version + ' (versões diferentes: confira os arquivos do servidor)';
      mismatch = true;
    }
  } catch (error) {
    console.warn('Não foi possível consultar a versão da API:', error);
  }
  document.querySelectorAll('.app-version').forEach(element => {
    element.textContent = text;
    element.classList.toggle('text-amber-400', mismatch);
  });
}
showAppVersion();


// ========== COMENTÁRIOS ==========
const COMMENT_MAX_LENGTH = 2000;

function commentHtml(comment) {
  const mine = comment.author_id === CURRENT_USER_ID;
  const actions = (mine ? '<button onclick="startEditComment(' + comment.id + ')" class="text-xs text-brand-600 hover:underline">Editar</button>' : '') +
    (mine || CURRENT_IS_ADMIN ? '<button onclick="deleteComment(' + comment.id + ')" class="text-xs text-red-600 hover:underline">Excluir</button>' : '');
  return '<div class="py-3" id="comment-' + comment.id + '"><div class="flex flex-wrap items-center gap-x-2 gap-y-1">' +
    '<span class="text-sm font-medium text-slate-700">' + escapeHtml(comment.author_name) + '</span>' +
    '<span class="text-xs text-slate-400">' + escapeHtml(formatDateTime(comment.created_at)) + (comment.edited_at ? ' · editado' : '') + '</span>' +
    '<span class="ml-auto flex gap-3">' + actions + '</span></div>' +
    '<p class="comment-body mt-1 whitespace-pre-wrap break-words text-sm text-slate-700">' + escapeHtml(comment.body) + '</p></div>';
}

async function loadProjectComments(projectId) {
  const container = document.getElementById('modal-tab-comments');
  if (!container || !projectId) return;
  container.innerHTML = '<p class="py-3 text-sm text-slate-400">Carregando comentários…</p>';
  try {
    const { data } = await appApiClient.get('/projects/' + encodeURIComponent(projectId) + '/comments');
    if (currentProjectId !== projectId) return;
    container.innerHTML =
      '<div class="mb-3"><label for="comment-input" class="sr-only">Novo comentário</label>' +
      '<textarea id="comment-input" rows="3" maxlength="' + COMMENT_MAX_LENGTH + '" placeholder="Escreva uma observação sobre o projeto…" class="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"></textarea>' +
      '<div class="mt-1 flex items-center justify-between"><span class="text-xs text-slate-400">Visível para administradores, criador e responsáveis do projeto.</span>' +
      '<button id="comment-submit" onclick="submitComment()" class="rounded-lg bg-brand-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-brand-500">Comentar</button></div></div>' +
      '<div id="comment-list" class="divide-y divide-slate-100">' +
      (data.length ? data.map(commentHtml).join('') : '<p class="py-3 text-sm text-slate-400">Nenhum comentário ainda.</p>') + '</div>';
  } catch (error) {
    console.error('Erro ao carregar comentários:', error);
    container.innerHTML = '<p class="py-3 text-sm text-red-600">' + escapeHtml(error.message || 'Não foi possível carregar os comentários.') + '</p>';
  }
}

async function submitComment() {
  const input = document.getElementById('comment-input');
  const button = document.getElementById('comment-submit');
  const body = input.value.trim();
  if (!body) return showToast('Escreva o comentário.');
  button.disabled = true;
  try {
    await appApiClient.post('/projects/' + encodeURIComponent(currentProjectId) + '/comments', { body });
    showToast('Comentário adicionado');
    refreshAuditWidgets();
    await loadProjectComments(currentProjectId);
  } catch (error) {
    showToast(error.message || 'Não foi possível salvar o comentário.');
    button.disabled = false;
  }
}

function startEditComment(id) {
  const row = document.getElementById('comment-' + id);
  if (!row) return;
  const current = row.querySelector('.comment-body').textContent;
  row.querySelector('.comment-body').outerHTML =
    '<div class="mt-1"><textarea id="comment-edit-' + id + '" rows="3" maxlength="' + COMMENT_MAX_LENGTH + '" class="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"></textarea>' +
    '<div class="mt-1 flex justify-end gap-2"><button onclick="loadProjectComments(currentProjectId)" class="rounded-lg border border-slate-200 px-3 py-1 text-xs text-slate-600">Cancelar</button>' +
    '<button onclick="saveEditComment(' + id + ')" class="rounded-lg bg-brand-600 px-3 py-1 text-xs font-medium text-white">Salvar</button></div></div>';
  const field = document.getElementById('comment-edit-' + id);
  field.value = current;
  field.focus();
}

async function saveEditComment(id) {
  const body = document.getElementById('comment-edit-' + id).value.trim();
  if (!body) return showToast('Escreva o comentário.');
  try {
    await appApiClient.put('/comments/' + id, { body });
    showToast('Comentário atualizado');
    refreshAuditWidgets();
    await loadProjectComments(currentProjectId);
  } catch (error) {
    showToast(error.message || 'Não foi possível salvar o comentário.');
  }
}

async function deleteComment(id) {
  if (!confirm('Tem certeza de que deseja excluir este comentário?')) return;
  try {
    await appApiClient.delete('/comments/' + id);
    showToast('Comentário excluído');
    refreshAuditWidgets();
    await loadProjectComments(currentProjectId);
  } catch (error) {
    showToast(error.message || 'Não foi possível excluir o comentário.');
  }
}


// ========== KANBAN ==========
// O status do projeto vem da atividade mais recente. Por isso, mover um cartão abre o formulário de
// nova atividade já com o status de destino: o histórico, o log e as regras de prazo continuam valendo.
const KANBAN_STATUSES = ['Não iniciado', 'Em andamento', 'Em validação', 'Aguardando terceiro', 'Em espera', 'Bloqueado', 'Concluído'];

function kanbanFilteredProjects() {
  const query = (document.getElementById('kanban-search')?.value || '').trim().toLowerCase();
  const priority = document.getElementById('kanban-prioridade')?.value || '';
  const onlyMine = !!document.getElementById('kanban-mine')?.checked;
  return DATA.projects.filter(project => {
    if (priority && project.prioridade !== priority) return false;
    if (onlyMine && !(project.created_by === CURRENT_USER_ID || isCurrentUserResponsible(project.id))) return false;
    if (query && ![project.id, project.nome, project.responsavel].some(value => String(value || '').toLowerCase().includes(query))) return false;
    return true;
  });
}

function kanbanCardHtml(project) {
  const editable = canEditProject(project);
  const pendingTasks = DATA.history.reduce((count, update) => update.projeto_id !== project.id || !Array.isArray(update.tarefas)
    ? count : count + update.tarefas.filter(task => !task.concluida).length, 0);
  const moveSelect = editable
    ? '<label class="sr-only" for="kanban-move-' + escapeHtml(project.id) + '">Mover ' + escapeHtml(project.id) + ' para</label>' +
      '<select id="kanban-move-' + escapeHtml(project.id) + '" onclick="event.stopPropagation()" onchange="requestKanbanMove(' + inlineJsArgument(project.id) + ', this.value); this.value=\'\'" class="mt-2 w-full rounded-md border border-slate-200 bg-white px-2 py-1 text-xs text-slate-600">' +
      '<option value="">Mover para…</option>' + KANBAN_STATUSES.filter(status => status !== project.status).map(status => '<option value="' + escapeHtml(status) + '">' + escapeHtml(status) + '</option>').join('') + '</select>'
    : '';
  return '<div class="kanban-card cursor-pointer rounded-xl border border-slate-200 bg-white p-3 shadow-sm hover:border-brand-300" data-project-id="' + escapeHtml(project.id) + '"' +
    (editable ? ' draggable="true" ondragstart="kanbanDragStart(event, ' + inlineJsArgument(project.id) + ')"' : '') +
    ' onclick="openModal(' + inlineJsArgument(project.id) + ')">' +
    '<p class="font-mono text-[11px] text-slate-400">' + escapeHtml(project.id) + '</p>' +
    '<p class="mt-0.5 text-sm font-medium leading-snug text-slate-800">' + escapeHtml(shortText(project.nome, 90)) + '</p>' +
    '<div class="mt-2 flex flex-wrap gap-1">' + badge(prioridadeBadge(project.prioridade), project.prioridade || '—') + badge(situacaoBadge(project.situacao), project.situacao || '—') + '</div>' +
    '<p class="mt-2 text-xs text-slate-500">' + escapeHtml(shortText(project.responsavel || 'Sem responsável', 40)) + (project.fim ? ' · fim ' + escapeHtml(formatDate(project.fim)) : '') + '</p>' +
    (pendingTasks ? '<p class="mt-1 text-xs font-medium text-amber-700">' + pendingTasks + (pendingTasks === 1 ? ' tarefa pendente' : ' tarefas pendentes') + '</p>' : '') +
    moveSelect + '</div>';
}

function renderKanban() {
  const board = document.getElementById('kanban-board');
  if (!board) return;
  const projects = kanbanFilteredProjects();
  board.innerHTML = KANBAN_STATUSES.map(status => {
    const cards = projects.filter(project => (KANBAN_STATUSES.includes(project.status) ? project.status : 'Não iniciado') === status);
    return '<section class="kanban-column w-72 shrink-0 rounded-2xl bg-slate-100 p-2" data-status="' + escapeHtml(status) + '" ondragover="event.preventDefault()" ondrop="kanbanDrop(event, ' + inlineJsArgument(status) + ')" aria-label="' + escapeHtml(status) + '">' +
      '<header class="flex items-center justify-between px-1 py-1.5">' + badge(statusBadge(status), status) + '<span class="text-xs font-medium text-slate-500">' + cards.length + '</span></header>' +
      '<div class="space-y-2">' + (cards.length ? cards.map(kanbanCardHtml).join('') : '<p class="px-1 py-3 text-center text-xs text-slate-400">Nenhum projeto</p>') + '</div></section>';
  }).join('');
}

function kanbanDragStart(event, projectId) {
  event.dataTransfer.setData('text/plain', projectId);
  event.dataTransfer.effectAllowed = 'move';
}

function kanbanDrop(event, status) {
  event.preventDefault();
  const projectId = event.dataTransfer.getData('text/plain');
  if (projectId) requestKanbanMove(projectId, status);
}

function requestKanbanMove(projectId, status) {
  const project = DATA.projects.find(item => item.id === projectId);
  if (!project || !status || status === project.status) return;
  if (!canEditProject(project)) return showToast('Somente o criador, responsáveis ou administradores podem mover este projeto');
  currentProjectId = projectId;
  openUpdateForm();
  updateOpenedFromKanban = true;
  document.getElementById('upd-status').value = status;
  document.getElementById('upd-texto').value = 'Projeto movido no Kanban de "' + project.status + '" para "' + status + '".';
  document.getElementById('upd-texto').focus();
}

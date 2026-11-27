const API_BASE_URL = window.HCP_API_URL || '/api';
const API_TOKEN_KEY = 'hcp_access_token';

function apiError(message, statusCode) {
  return { message, context: { status: statusCode } };
}

async function apiRequest(path, options = {}) {
  const headers = { Accept: 'application/json', ...(options.headers || {}) };
  const token = localStorage.getItem(API_TOKEN_KEY);
  if (token) headers.Authorization = `Bearer ${token}`;
  if (options.body !== undefined) headers['Content-Type'] = 'application/json';

  let response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body)
    });
  } catch {
    throw new Error('Não foi possível conectar à API. Verifique se o servidor está ativo.');
  }

  const payload = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    const detail = Array.isArray(payload?.detail)
      ? payload.detail.map(item => String(item?.msg || '').replace(/^Value error, /, '')).filter(Boolean).join('; ')
      : payload?.detail;
    const message = detail || payload?.message || `Erro HTTP ${response.status}`;
    const error = new Error(message);
    error.status = response.status;
    throw error;
  }
  return payload;
}

function queryString(filters) {
  const params = new URLSearchParams();
  for (const [key, values] of filters) {
    for (const value of values) params.append(key, value == null ? '' : String(value));
  }
  const serialized = params.toString();
  return serialized ? `?${serialized}` : '';
}

class ApiTableQuery {
  constructor(table) {
    this.table = table;
    this.method = 'GET';
    this.body = undefined;
    this.filters = new Map();
    this.single = false;
  }

  select() { return this; }

  insert(body) {
    this.method = 'POST';
    this.body = body;
    return this;
  }

  update(body) {
    this.method = 'PATCH';
    this.body = body;
    return this;
  }

  delete() {
    this.method = 'DELETE';
    return this;
  }

  order() { return this; }

  eq(key, value) { return this.addFilter(key, value); }
  is(key, value) { return this.addFilter(key, value); }

  in(key, values) {
    for (const value of values) this.addFilter(key, value);
    return this;
  }

  addFilter(key, value) {
    if (!this.filters.has(key)) this.filters.set(key, []);
    this.filters.get(key).push(value);
    return this;
  }

  maybeSingle() {
    this.single = true;
    return this.execute();
  }

  then(resolve, reject) {
    return this.execute().then(resolve, reject);
  }

  async execute() {
    try {
      let path = `/${this.table}`;
      const params = new URLSearchParams();
      for (const [key, values] of this.filters) {
        for (const value of values) params.append(key, value == null ? '' : String(value));
      }
      const id = this.filters.get('id')?.[0];

      if (this.table === 'projects' && ['PATCH', 'DELETE'].includes(this.method)) {
        if (!id) throw new Error('ID do projeto não informado');
        path += `/${encodeURIComponent(id)}`;
        if (this.method === 'PATCH') {
          this.method = 'PUT';
          const expected = this.filters.get('updated_at')?.[0];
          this.body = { ...this.body, ...(expected ? { expected_updated_at: expected } : {}) };
        }
      } else if (this.table === 'history' && this.method === 'PATCH') {
        if (!id) throw new Error('ID do histórico não informado');
        path += `/${encodeURIComponent(id)}`;
        this.method = 'PUT';
      } else if (this.table === 'history' && this.method === 'DELETE') {
        if (!id) throw new Error('ID do histórico não informado');
        path += `/${encodeURIComponent(id)}`;
      } else if (this.table === 'profiles' && this.method === 'PATCH') {
        if (!id) throw new Error('ID do usuário não informado');
        path += `/${encodeURIComponent(id)}`;
      } else if (this.table === 'project_responsibles') {
        path = '/project-responsibles';
        if (this.method === 'DELETE') {
          path += queryString(this.filters);
        } else if (this.method === 'GET') {
          path += queryString(this.filters);
        }
      } else if (this.table === 'project_views') {
        path = '/project-views';
      } else if (this.table === 'profiles' && this.method === 'GET') {
        path += queryString(this.filters);
      }

      if (this.table === 'history' && this.method === 'GET' && this.filters.has('projeto_id')) {
        const historyFilters = new Map([['project_id', this.filters.get('projeto_id')]]);
        path += queryString(historyFilters);
      }

      if (this.method === 'POST' && ['projects', 'history'].includes(this.table) && Array.isArray(this.body)) {
        this.body = this.body[0];
      }
      if (this.table === 'projects' && this.method === 'POST' && Array.isArray(this.body)) this.body = this.body[0];

      const data = await apiRequest(path, { method: this.method, body: this.body });
      const normalized = this.single
        ? Array.isArray(data) ? data[0] || null : data
        : this.method === 'POST' && ['projects', 'history'].includes(this.table) ? [data] : data;
      return { data: normalized, error: null };
    } catch (error) {
      return { data: null, error: apiError(error.message, error.status) };
    }
  }
}

const apiClient = {
  apiBaseUrl: API_BASE_URL,
  async get(path) {
    const data = await apiRequest(path);
    return { data };
  },
  async post(path, body) {
    const data = await apiRequest(path, { method: 'POST', body });
    return { data };
  },
  async put(path, body) {
    const data = await apiRequest(path, { method: 'PUT', body });
    return { data };
  },
  async delete(path) {
    await apiRequest(path, { method: 'DELETE' });
    return { data: null };
  },
  from(table) { return new ApiTableQuery(table); },
  async rpc(name, args) {
    try {
      if (name !== 'rename_unit') throw new Error('Operação não suportada');
      await apiRequest(`/units/${encodeURIComponent(args.p_old_name)}`, {
        method: 'PATCH', body: { name: args.p_new_name }
      });
      return { data: true, error: null };
    } catch (error) {
      return { data: null, error: apiError(error.message, error.status) };
    }
  },
  functions: {
    async invoke(name, options = {}) {
      try {
        if (name !== 'manage-users') throw new Error('Função não encontrada');
        const body = options.body || {};
        const data = body.action === 'list'
          ? await apiRequest('/admin/users')
          : await apiRequest('/admin/users/actions', { method: 'POST', body });
        return { data, error: null };
      } catch (error) {
        return { data: null, error: apiError(error.message, error.status) };
      }
    }
  },
  auth: {
    async getSession() {
      const token = localStorage.getItem(API_TOKEN_KEY);
      return { data: { session: token ? { access_token: token } : null }, error: null };
    },
    async getUser() {
      try {
        return { data: { user: await apiRequest('/auth/me') }, error: null };
      } catch (error) {
        return { data: { user: null }, error: apiError(error.message, error.status) };
      }
    },
    async signInWithPassword(credentials) {
      try {
        const result = await apiRequest('/auth/login', { method: 'POST', body: credentials });
        localStorage.setItem(API_TOKEN_KEY, result.access_token);
        return { data: { user: result.user, session: { access_token: result.access_token } }, error: null };
      } catch (error) {
        return { data: null, error: apiError(error.message, error.status) };
      }
    },
    async signUp(credentials) {
      try {
        const data = await apiRequest('/auth/signup', { method: 'POST', body: credentials });
        return { data: { user: null, session: null, ...data }, error: null };
      } catch (error) {
        return { data: null, error: apiError(error.message, error.status) };
      }
    },
    async signOut() {
      localStorage.removeItem(API_TOKEN_KEY);
      return { error: null };
    },
    async resetPasswordForEmail(email) {
      try {
        const data = await apiRequest('/auth/password-reset', { method: 'POST', body: { email } });
        return { data, error: null };
      } catch (error) {
        return { data: null, error: apiError(error.message, error.status) };
      }
    },
    async updateUser(payload) {
      try {
        const resetToken = new URLSearchParams(window.location.search).get('reset_token');
        const path = resetToken ? '/auth/password-reset/confirm' : '/auth/password';
        const body = resetToken ? { ...payload, token: resetToken } : payload;
        const data = await apiRequest(path, { method: 'POST', body });
        // A troca de senha encerra as demais sessões; o servidor devolve um token novo para esta.
        if (data && data.access_token) localStorage.setItem(API_TOKEN_KEY, data.access_token);
        if (resetToken) history.replaceState(null, '', window.location.pathname);
        return { data, error: null };
      } catch (error) {
        return { data: null, error: apiError(error.message, error.status) };
      }
    },
    onAuthStateChange() {
      return { data: { subscription: { unsubscribe() {} } } };
    }
  }
};

const appApiClient = apiClient;
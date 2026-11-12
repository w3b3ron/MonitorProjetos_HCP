# Guia de continuidade do MonitorProjetos HCP

Este documento é o ponto de partida para agentes de IA e desenvolvedores que vão manter ou ampliar o sistema. Resume arquitetura, regras que não devem ser quebradas, funcionalidades existentes, validação e estado conhecido do trabalho. Leia este guia antes de explorar o restante do repositório; depois abra apenas os arquivos diretamente relacionados à tarefa.

**Atualizado em:** 12/11/2026
**Branch de trabalho:** `sprint/melhorias`
**Versão declarada pelo produto:** `1.1.0` (`2026-11-11`)
**Publicação em produção:** não confirmada por este guia. A branch de sprint não deve ser integrada à `main` nem publicada sem autorização explícita.

## 1. O que é o produto

Aplicação web interna, em português, para acompanhar projetos de TI e infraestrutura hospitalar da HCP. Os usuários autenticados consultam projetos, cronogramas e atividades; administradores mantêm usuários, unidades e responsáveis.

Fluxo de execução:

```text
Navegador -> Nginx (arquivos estáticos e proxy /api) -> FastAPI -> PostgreSQL
```

O caminho de produção depende do ambiente: há configuração para Docker Compose e documentação de instalação Linux sem Docker. O plano da sprint menciona um servidor Windows/IIS para operações de backup; confirme o ambiente real com o responsável antes de executar qualquer publicação ou tarefa agendada.

## 2. Estado do trabalho e limites operacionais

- A branch `sprint/melhorias` reúne as entregas de segurança, autenticação, autorização, estilos locais, CI, testes, concorrência de edição, backup e manual.
- A atividade 13 do plano é validação final e entrega. Ela inclui backup validado, ensaio de atualização/rollback, pacote de publicação e autorização de integração. Não trate commits ou testes locais como publicação em produção.
- O log de alterações foi criado na branch `feature/log-alteracoes` e é incorporado à linha da sprint. Ele só começa a registrar mudanças após a atualização; não há preenchimento retroativo.
- A versão e data declaradas são `APP_VERSION = "1.1.0"` e `APP_RELEASED = "2026-11-11"`. Alterar esses valores significa preparar outra publicação; mantenha frontend e API sincronizados.
- A validação automática recente da branch executou **161 testes**, todos aprovados. O teste de restauração contra um PostgreSQL real no Windows ainda precisa ser feito no servidor: não se deve declarar os backups ativos só porque os scripts passam na análise sintática.
- O histórico local de alterações não é fonte confiável para implantação. Consulte o remoto/branch antes de publicar, faça backup e nunca copie `.env`, dumps, CSVs reais ou credenciais para Git ou pacote.

## 3. Mapa do repositório

| Caminho | Responsabilidade |
| --- | --- |
| `api/main.py` | Aplicação FastAPI, inicialização, cabeçalhos da API e health check. |
| `api/routes.py` | Endpoints HTTP, validação de payload e orquestração das regras da aplicação. |
| `api/models.py` | Modelo relacional SQLAlchemy e tabelas PostgreSQL. |
| `api/database.py` | Conexão, inicialização do schema, migrações incrementais existentes e administrador inicial. |
| `api/security.py` | Hash de senha, JWT, autenticação e autorização de administrador. |
| `api/throttle.py` | Limites de tentativas de login/cadastro por e-mail e IP. |
| `api/audit.py` | Registro, consulta, visibilidade e contadores do log de alterações. |
| `api/version.py` | Versão e data de publicação da API. |
| `api/import_data.py` | Importação de dados CSV; consulte os formatos antes de usar. |
| `js/api-client.js` | Cliente HTTP que mantém a interface compatível com as consultas do frontend. |
| `js/app.js` | Estado e comportamento do frontend: autenticação, telas, projetos, cronograma, atividades, relatório e log. |
| `index.html` | Estrutura da interface e referências aos assets locais. |
| `css/styles.css` | Estilos específicos da aplicação, telas e impressão. |
| `css/tailwind.css` | Tailwind compilado, versionado e servido localmente. |
| `tools/tailwind.input.css`, `tailwind.config.js`, `package.json` | Fonte/configuração para regenerar o CSS compilado. |
| `docker-compose.yml`, `Dockerfile`, `api/Dockerfile`, `docker/nginx.conf` | Deploy com Compose, build e proxy web. |
| `deploy/backup/` | Scripts PowerShell/Bash para backup e teste de restauração. |
| `tests/` | Testes de autenticação, autorização, regras e regressões. |
| `docs/` | Toda a documentação Markdown, manuais PDF e fonte HTML editável. |

### Documentação relacionada

- [README de implantação e uso](README.md)
- [Guia de implementação da API e importação CSV](api_implementation_guide.md)
- [Deploy via Docker Compose](docker_deploy.md)
- [Deploy Linux sem Docker](deploy_sem_docker.md)
- [Backup e restauração](Backup_e_Restauracao.md)
- [Manual principal em PDF](Manual_MonitorProjetos_HCP.pdf)
- [Anexo de novidades da versão 1.1.0 em PDF](Manual_Novidades_v1.1.0.pdf)

Todos os arquivos `.md` mantidos pelo projeto devem ficar em `docs/`. Os links entre esses documentos são relativos à pasta `docs`; caminhos para código, configurações e comandos continuam relativos à raiz do repositório, salvo indicação explícita.

## 4. Modelo de dados e invariantes

Os modelos estão em [api/models.py](../api/models.py).

| Entidade/tabela | Papel |
| --- | --- |
| `users` | Contas, hash de senha, papel, aprovação, estado e versão de sessão. |
| `projects` | Portfólio, status, datas, criador e timestamps de edição. |
| `history` | Atividades de projeto, tarefas JSON, autor, status e período da atividade. |
| `project_responsibles` | Vínculo muitos-para-muitos entre projetos e usuários. |
| `units` | Unidades administradas pela aplicação. |
| `project_views` | Projetos vistos pelo usuário e última leitura do log. |
| `audit_log` | Eventos imutáveis de projeto e atividade; sem FK deliberadamente, para sobreviver à exclusão dos registros de origem. |
| `audit_log_viewers` | Visibilidade histórica do log de um projeto excluído para seus responsáveis. |
| `auth_attempts` | Tentativas recentes de login e cadastro para aplicação de limites. |

Regras de integridade/negócio:

1. As datas de início e fim de uma atividade são informadas juntas ou ambas ficam vazias; o fim não pode preceder o início.
2. Se o fim de uma atividade ultrapassar o prazo do projeto, a pessoa confirma a extensão; a API aplica a extensão na mesma operação.
3. O autor de uma atividade é obtido da conta autenticada. Edições não trocam o autor original.
4. Um projeto pode ser editado pelo criador, por responsável vinculado ou por administrador. As operações de atividade usam a mesma autorização no projeto.
5. A remoção de relações em `project_responsibles` usa chaves compostas; leve isso em conta ao alterar cascatas/importação.
6. O log é append-only pela API. Alterações e respectivos eventos são gravados na mesma transação; não se adiciona rota de edição/exclusão do log.
7. Uma conta comum vê seu próprio perfil completo e somente nome/ID dos outros perfis. Não exponha e-mail, papel ou estado de conta em endpoints públicos a usuários comuns.
8. A troca de senha incrementa `session_version`; tokens com versão anterior deixam de valer. Alterar/resetar senha e desativar conta devem preservar essa invalidação.
9. Edição de projetos e atividades usa `updated_at` + `expected_updated_at`. O cliente deve enviar a versão carregada ao abrir o registro e a API deve recusar gravações obsoletas com HTTP 409.

## 5. Autenticação e configuração

Regras relevantes em [api/security.py](../api/security.py), [api/throttle.py](../api/throttle.py), [api/database.py](../api/database.py) e [docker-compose.yml](../docker-compose.yml):

- Senhas são armazenadas com PBKDF2-HMAC-SHA256 e salt aleatório; nunca registre ou devolva senha em claro.
- JWT usa HS256 e dura 8 horas. `JWT_SECRET_KEY` é obrigatório, sem valor padrão no código, e precisa conter pelo menos 64 caracteres hexadecimais.
- O login bloqueia novas tentativas por 15 minutos depois de 5 falhas por e-mail ou 30 por IP. Cadastro tem limite padrão de 10 pedidos por IP por hora.
- Só confie em `X-Forwarded-For` quando `TRUST_PROXY_HEADERS` estiver habilitado e a API estiver atrás de um proxy confiável configurado para sobrescrever esse cabeçalho.
- A alteração de senha autenticada exige a senha atual e devolve uma nova sessão para o usuário atual; as outras sessões são invalidadas. A redefinição por e-mail usa token com validade e cooldown.
- O bootstrap exige as variáveis do administrador enquanto não existir administrador ativo e aprovado. Depois de criado, mudar `ADMIN_PASSWORD` no ambiente não redefine automaticamente a senha.
- O módulo Python não carrega `.env` automaticamente. Compose injeta variáveis; instalação por `systemd` usa `EnvironmentFile`.
- Não exponha diretamente a porta da API ou PostgreSQL. SMTP só é necessário para recuperação e envio de acesso.

Variáveis operacionais frequentes:

| Variável | Uso |
| --- | --- |
| `DATABASE_URL` | Conexão SQLAlchemy com PostgreSQL. |
| `POSTGRES_PASSWORD` | Senha PostgreSQL no Compose. |
| `JWT_SECRET_KEY` | Chave de assinatura do JWT; segredo aleatório hexadecimal. |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `ADMIN_FULL_NAME` | Bootstrap do primeiro administrador. |
| `APP_PUBLIC_URL` | URL incluída em e-mails de redefinição/acesso. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Envio de e-mail. |
| `APP_BIND_ADDRESS`, `APP_PORT` | Bind da porta web no Compose. |
| `LOGIN_MAX_FAILURES_PER_EMAIL`, `LOGIN_MAX_FAILURES_PER_IP`, `LOGIN_LOCK_MINUTES` | Ajustes dos limites de login. |
| `SIGNUP_MAX_PER_IP_PER_HOUR` | Limite de pedidos de cadastro por IP. |
| `TRUST_PROXY_HEADERS` | Habilita leitura do IP pelo cabeçalho confiável do proxy. |

Use `.env.example` como lista completa dos parâmetros Compose e não grave valores reais nele.

## 6. API e permissões

As rotas são montadas sob `/api` em [api/routes.py](../api/routes.py). A lista abaixo é um mapa de orientação; leia os handlers e testes relacionados antes de alterar contrato.

| Área | Rotas principais |
| --- | --- |
| Autenticação | `POST /auth/signup`, `POST /auth/login`, `GET /auth/me`, `POST /auth/password`, `POST /auth/password-reset`, `POST /auth/password-reset/confirm`. |
| Versão | `GET /version` é pública e informa versão/data da API. |
| Portfólio | `GET/POST /projects`, `PUT/DELETE /projects/{project_id}`. |
| Atividades | `GET /history`, `POST /history`, `PUT/DELETE /history/{history_id}`. |
| Relatório | `GET /reports/consolidated` devolve JSON; `?format=xlsx` baixa planilha. |
| Usuários | `GET /profiles` é restrito por campos conforme papel; aprovação por `PATCH /profiles/{user_id}` e gestão por `/admin/users`. |
| Administração | `/units`, `/project-responsibles`; rotas de alteração exigem administrador. |
| Leituras | `/project-views` e `/audit-log/seen` guardam estado por usuário. |
| Auditoria | `GET /audit-log`, `/audit-log/latest`, `/audit-log/filters`, `/audit-log/unseen`. |
| Saúde | `GET /health` testa conexão ao banco; implementado em `api/main.py`. |

As rotas devolvem status HTTP de autorização/validação (401/403/409/422/428, entre outros); o frontend lê o status pelo cliente compartilhado em `js/api-client.js`. Preserve esse contrato e escreva testes de rota para mudanças.

## 7. Frontend, CSS e relatórios

- O frontend usa HTML, JavaScript sem framework e o cliente em `js/api-client.js`; ele adapta a API REST às operações `.from(...).select()/update()/insert()` usadas em `js/app.js`.
- O frontend não deve depender de CDN. Tailwind, estilos, fontes Inter e imagens são entregues como assets locais.
- Ao introduzir classes utilitárias Tailwind novas no HTML ou em strings dinâmicas, regenere e comite o CSS:

  ```powershell
  npm install
  npm run build:css
  ```

- Nginx define CSP, `X-Frame-Options`, `nosniff`, `Referrer-Policy` e `Permissions-Policy`. O modelo de cabeçalhos para IIS está em `deploy/web.config.cabecalhos.xml`; não invente uma política CSP sem verificar os recursos necessários.
- A interface do relatório tem uma visão executiva formatada para impressão/PDF e um XLSX detalhado. A impressão deve ocultar navegação/controles, manter títulos das tabelas e escapar qualquer dado textual originado do usuário.
- O versionamento visual tem fonte em `api/version.py` e constante sincronizada `APP_VERSION`/`APP_RELEASED` em `js/app.js`; os elementos de rodapé recebem classes `.app-version` e o script consulta `/version` para alertar divergência. O teste de versão verifica sincronização.

## 8. Persistência, schema e migrações

`Base.metadata.create_all()` cria tabelas inexistentes, mas não altera automaticamente tabelas já criadas. `initialize_database()` em `api/database.py` contém migrações incrementais manuais para colunas históricas, por exemplo `projects.created_by`, datas/versão de atividade, `users.session_version` e marcadores de leitura do log. A coluna `history.updated_at` deve ser preenchida e ficar `NOT NULL` para o controle de concorrência.

Antes de qualquer alteração de schema:

1. confira o model e as verificações de `initialize_database()`;
2. defina comportamento para banco vazio e banco já existente, preservando todos os dados;
3. escreva teste em PostgreSQL ou SQLite de teste compatível e considere cenários de atualização e rollback;
4. registre a migração na documentação operacional;
5. nunca execute `docker compose down -v` no banco de produção.

O projeto ainda não usa Alembic. Não assuma que `create_all()` é uma solução suficiente para mudanças futuras; migrações versionadas continuam no backlog técnico.

## 9. Relatório e log de alterações

### Relatório consolidado

- `GET /api/reports/consolidated` retorna data de geração, total e linhas dos projetos.
- `?format=xlsx` gera a planilha detalhada pela API.
- O frontend calcula métricas de progresso segundo as regras existentes de tarefas/atividades e monta a versão executiva para imprimir/salvar como PDF.
- A síntese executiva inclui total, concluídos, em andamento, pendentes, acompanhamento, projetos não iniciados, alertas gerenciais e entregas concluídas.

### Log de alterações

- `api/audit.py` centraliza criação e consultas; rotas correspondentes estão em `api/routes.py`; UI fica em `js/app.js` e `index.html`.
- Eventos registrados incluem criação/edição/exclusão de projeto e atividade, mudança automática de status, extensão de prazo e adição/remoção de responsável.
- Administradores consultam todos os projetos; responsáveis consultam projetos atuais e, após exclusão, apenas registros para os quais há viewer histórico.
- O log não tem CRUD de alteração/exclusão. Gerenciamento de usuário/unidade não é auditado como entidade própria.
- Filtros têm limite/paginação; não remova limites ao ampliar exportação ou consulta.

## 10. Backup, restauração e publicação

Scripts em `deploy/backup/`:

- `backup_banco.ps1` e `backup_banco.sh`: `pg_dump` formato custom, validação do arquivo, limpeza de temporários parciais e retenção padrão de 14 dias.
- `restaurar_teste.ps1` e `restaurar_teste.sh`: restaura em banco de teste com nome exclusivo, compara contagens e remove somente o banco criado pela execução. Não deve apagar banco preexistente.
- A documentação de agendamento e restauração está em [Backup_e_Restauracao.md](Backup_e_Restauracao.md).

Antes de ativar backup no servidor, executar o script correspondente no ambiente real, validar o arquivo, restaurar em banco isolado e registrar o resultado. O script PowerShell é o caminho indicado para Windows; a análise sintática local não substitui teste real com `pg_dump`, `pg_restore`, permissões e credenciais do host.

Processo seguro para publicar:

1. confirme branch e árvore limpa no servidor; preserve configurações locais;
2. faça backup fora da árvore do projeto e prove que pode ser restaurado em instância separada;
3. valide testes e migrações em cópia do banco e banco vazio;
4. só integre branch na `main` após aprovação do responsável;
5. produza pacote com todos os assets e dependências necessários, sem `.env`, dumps, CSVs ou credenciais;
6. faça smoke test após reinício e mantenha cópia da versão anterior;
7. não reverta apenas os arquivos se a versão anterior não for compatível com o schema já migrado.

## 11. Testes e comandos de desenvolvimento

Requisitos de teste em `requirements-dev.txt` incluem dependências de produção, `pytest` e `httpx`. Testes de API usam banco SQLite em memória e configuram uma chave JWT exclusiva de teste em `conftest.py`; a aplicação real continua exigindo segredo no ambiente.

PowerShell a partir da raiz:

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
node --check js\app.js
git --no-pager diff --check
```

Para validar Compose e build:

```powershell
docker compose config
docker compose up --build -d
docker compose ps
```

O workflow [.github/workflows/tests.yml](../.github/workflows/tests.yml) roda a suíte em push e pull request usando Python 3.12. A geração de CSS exige Node/npm; a API não depende de Node.

Os testes cobrem, entre outros:

- limite de tentativas e cadastro (`test_login_throttle.py`);
- JWT obrigatório, senha, reset e invalidação de sessões (`test_jwt_secret.py`, `test_sessions.py`);
- autor de atividade (`test_activity_author.py`);
- perfis e visibilidade (`test_profiles_visibility.py`);
- permissões por rota (`test_permissions.py`);
- cabeçalhos/ausência de CDN (`test_security_headers.py`);
- datas e conflitos nas atividades (`test_activity_dates.py`);
- log (`test_audit_log.py`);
- versão API/frontend (`test_version.py`).

## 12. Próximos itens conhecidos

Itens propostos para backlog futuro, não compromissos de escopo:

- notificações por e-mail de prazos/alterações;
- exportar log de alterações para Excel;
- busca e filtros salvos;
- paginação do portfólio/histórico quando volume justificar;
- leitura por unidade/projeto, após decisão de negócio sobre confidencialidade;
- migrar alterações de schema para Alembic;
- dividir `js/app.js` em módulos;
- retenção/arquivamento do audit log;
- carga por responsável e comentários em atividades.

## 13. Procedimento recomendado para agentes futuros

1. Leia este guia e identifique qual contrato ou fluxo será alterado.
2. Confira só os módulos, rotas, testes e documentação relacionados; busque o uso do símbolo antes de editar.
3. Preserve a branch de sprint e commits anteriores; não troque de branch com alterações locais não entendidas.
4. Para alterações de API, atualize contrato/cliente frontend/testes e documentação correspondente juntos.
5. Para alterações de segurança/autorização, teste visitante, usuário, responsável, criador e administrador conforme aplicável.
6. Para schema, teste banco novo e upgrade de banco existente; nunca use dados reais no teste.
7. Rode o menor teste alvo e depois a suíte completa antes de concluir.
8. Registre limites não validados (ex.: teste que depende do servidor Windows) em vez de afirmar que foram executados.
9. Não faça push/merge para `main`, deploy ou modificações de banco real sem pedido e aprovação explícitos.

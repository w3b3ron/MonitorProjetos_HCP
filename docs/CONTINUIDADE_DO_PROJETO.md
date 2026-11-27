# Continuidade do MonitorProjetos HCP

Guia conciso para desenvolvedores e agentes de IA. Serve como mapa inicial; antes de alterar código, confirme os contratos nos módulos e testes relacionados.

## Estado do código

- A versão `1.2.0` (comentários e Kanban) está na branch `main` desde 27/11/2026; a `1.1.0` estava no commit `200034d` (12/11/2026).
- O deploy em produção não foi verificado neste ambiente. Confirme com a equipe de operação antes de assumir qual commit está no servidor.
- A suíte Python executada antes da integração passou com 161 testes. Os scripts de backup foram testados em Linux/PostgreSQL; o teste real dos scripts PowerShell no servidor Windows continua pendente.
- Não existe migração Alembic. Alterações existentes de schema são incrementais e ficam em `api/database.py`.

## Arquitetura e mapa do código

```text
Navegador -> Nginx (arquivos estáticos e proxy /api) -> FastAPI -> PostgreSQL
```

| Arquivo/pasta | Função |
| --- | --- |
| `api/main.py` | Aplicação FastAPI, ciclo de inicialização, cabeçalhos e health check. |
| `api/routes.py` | Rotas, validação e autorização de operações. |
| `api/models.py` | Modelos SQLAlchemy. |
| `api/database.py` | Conexão, inicialização e alterações incrementais do schema. |
| `api/security.py`, `api/throttle.py` | Senhas, JWT, autorização e limites de tentativas. |
| `api/audit.py` | Registro e consultas do log de alterações. |
| `api/version.py` | Versão/data publicadas pela API. |
| `api/import_data.py` | Importador CSV; formatos em [Importacao_CSV.md](Importacao_CSV.md). |
| `js/api-client.js` | Cliente REST compartilhado pelo frontend. |
| `js/app.js`, `index.html` | Interface, estado, telas e renderização. |
| `css/styles.css`, `css/tailwind.css`, `css/fonts/` | Estilos específicos, Tailwind compilado e fontes locais. |
| `docker-compose.yml`, `docker/nginx.conf`, `deploy/` | Configuração de execução, proxy e scripts operacionais. |
| `tests/`, `.github/workflows/tests.yml` | Testes e execução automática no GitHub Actions. |

## Regras de negócio e segurança que devem ser preservadas

- A API usa PostgreSQL; SQLite serve aos testes, não à implantação.
- O JWT HS256 dura 8 horas. `JWT_SECRET_KEY` é obrigatório e deve ter pelo menos 64 caracteres hexadecimais.
- Senhas são armazenadas com PBKDF2-HMAC-SHA256. Troca/reset de senha e inativação invalidam tokens antigos pela versão da sessão.
- Cinco falhas de login por e-mail ou 30 por IP em 15 minutos bloqueiam novas tentativas; cadastro aceita até 10 solicitações por IP por hora.
- Usuários comuns veem apenas nome/ID dos outros perfis; dados de contato, papel e estado são restritos a administradores.
- Criador, responsável vinculado ou administrador pode manter um projeto; atividades seguem a permissão do projeto. Alterações de responsáveis são administrativas.
- Atividades usam início/fim juntos ou nenhum; fim anterior ao início é inválido. O autor de nova atividade vem da conta autenticada.
- Projetos e atividades usam `updated_at` para concorrência. A API recusa gravação com versão obsoleta; preserve o tratamento de HTTP 409 e 428 no cliente.
- O audit log é somente leitura pela API. Gravação de evento e mudança correspondente precisam permanecer na mesma transação. Não há histórico retroativo.
- Nunca exponha banco/API diretamente nem grave `.env`, dumps, CSVs reais ou credenciais no Git.

## API e funcionalidades

Rotas estão em `api/routes.py`; o prefixo público é `/api`:

- autenticação: `/auth/signup`, `/auth/login`, `/auth/me`, `/auth/password`, `/auth/password-reset`;
- projetos e atividades: `/projects`, `/history`;
- relatórios: `/reports/consolidated` e `?format=xlsx`;
- perfis/administração: `/profiles`, `/admin/users`, `/units`, `/project-responsibles`;
- auditoria: `/audit-log`, `/audit-log/latest`, `/audit-log/filters`, `/audit-log/unseen`, `/audit-log/seen`;
- versão e saúde: `/version` e `/health`.

Mantenha cliente, validação, autorização e testes sincronizados quando alterar rotas. A versão do rodapé em `js/app.js` deve corresponder a `api/version.py`; `tests/test_version.py` verifica essa igualdade.

## Banco e testes

`Base.metadata.create_all()` cria tabelas ausentes, mas não atualiza tabelas existentes. `initialize_database()` implementa os ajustes incrementais atuais. Antes de tocar no schema, verifique o caminho para banco vazio e existente; preserve os dados e ensaie com backup/restauração.

Ambiente de desenvolvimento e comandos a partir da raiz:

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
node --check js\app.js
git --no-pager diff --check
```

Use `.env.example` como referência de configuração; os testes isolam o banco e definem segredo de teste em `conftest.py`. Para classes Tailwind novas, regenere `css/tailwind.css` com `npm install` e `npm run build:css`.

## Operação e documentação

- [Implantação com Docker](docker_deploy.md): primeiro boot, rede e atualização.
- [Implantação Linux sem Docker](deploy_sem_docker.md): API `systemd` e frontend Nginx.
- [Backup e restauração](Backup_e_Restauracao.md): retenção de 14 dias e teste em banco isolado.
- [Manual principal](Manual_MonitorProjetos_HCP.pdf) e [anexo v1.1.0](Manual_Novidades_v1.1.0.pdf) e [anexo v1.2.0](Manual_Novidades_v1.2.0.pdf): instruções para usuários e TI.

Antes de atualizar, faça backup protegido fora do repositório, valide a restauração em banco isolado e siga o procedimento adequado ao ambiente real. Nunca use `docker compose down -v` para atualização.

## Diretrizes para próximas alterações

1. Leia este guia e os testes do fluxo que será alterado; evite explorar ou modificar áreas sem relação com a tarefa.
2. Mudanças de API devem atualizar rotas, cliente, permissões, testes e documentação aplicável em conjunto.
3. Para segurança, cubra os papéis pertinentes (anônimo, usuário, criador, responsável e administrador).
4. Para schema, teste banco novo e atualização de banco existente; registre limitações não verificadas.
5. Rode testes direcionados e a suíte completa antes de concluir. Não faça deploy, altere banco real ou reverta código sem autorização explícita.

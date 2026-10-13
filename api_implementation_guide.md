# Backend e API

A aplicação utiliza FastAPI e PostgreSQL sem serviços externos de autenticação ou banco.

## Componentes

- `models.py`: tabelas SQLAlchemy (`users`, `projects`, `history`, `units`, `project_responsibles` e `project_views`).
- `database.py`: conexão, criação inicial das tabelas e administrador de bootstrap.
- `security.py`: hash PBKDF2 de senhas, tokens JWT e dependências de autorização.
- `routes.py`: autenticação, CRUD, administração e recuperação de senha.
- `import_data.py`: importação idempotente de CSVs exportados das tabelas públicas antigas.

Na inicialização, `Base.metadata.create_all()` cria tabelas ausentes, e `database.py` adiciona `projects.created_by` a bancos existentes. Alterações futuras no schema devem ser entregues como migrações versionadas antes de atualizar um banco em produção.

## Regras de execução

- Configure `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, `ADMIN_EMAIL` e `ADMIN_PASSWORD` em `.env`; use senhas fortes e segredos diferentes.
- Apenas o Nginx publica uma porta. Ele encaminha `/api/` para a API, que não é exposta diretamente.
- A API exige JWT para os dados. Qualquer usuário autenticado pode criar projetos; criadores e responsáveis podem manter seus projetos, enquanto administradores podem manter todos. A leitura dos avisos é registrada por usuário na tabela `project_views`.
- Configure SMTP antes de habilitar recuperação e envio de acesso por e-mail.
- Os dados persistem no volume `postgres_data`; não o remova durante atualizações.

Consulte `README.md` para executar o stack e importar os CSVs.

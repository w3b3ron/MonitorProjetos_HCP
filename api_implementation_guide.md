# Backend e API

A aplicação utiliza FastAPI e PostgreSQL sem serviços externos de autenticação ou banco.

## Componentes

- `models.py`: tabelas SQLAlchemy (`users`, `projects`, `history`, `units`, `project_responsibles` e `project_views`).
- `database.py`: conexão, criação inicial das tabelas e administrador de bootstrap.
- `security.py`: hash PBKDF2 de senhas, tokens JWT e dependências de autorização.
- `routes.py`: autenticação, CRUD, administração e recuperação de senha.
- `import_data.py`: importação de CSVs exportados das tabelas públicas antigas; consulte abaixo os formatos e limites de reexecução.

Na inicialização, `Base.metadata.create_all()` cria tabelas ausentes, e `database.py` adiciona `projects.created_by` a bancos existentes. Alterações futuras no schema devem ser entregues como migrações versionadas antes de atualizar um banco em produção.

## Regras de execução

- Configure `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, `ADMIN_EMAIL` e `ADMIN_PASSWORD` em `.env`; use senhas fortes e segredos diferentes.
- Apenas o Nginx publica uma porta. Ele encaminha `/api/` para a API, que não é exposta diretamente.
- A API exige JWT para os dados. Qualquer usuário autenticado pode criar projetos; criadores e responsáveis podem manter seus projetos, enquanto administradores podem manter todos. A leitura dos avisos é registrada por usuário na tabela `project_views`.
- Configure SMTP antes de habilitar recuperação e envio de acesso por e-mail.
- Os dados persistem no volume `postgres_data`; não o remova durante atualizações.

## Execução sem Docker

O módulo não carrega arquivos `.env` automaticamente: no Compose, as variáveis são fornecidas pelo `docker-compose.yml`; fora dele, configure `DATABASE_URL`, `JWT_SECRET_KEY`, `ADMIN_EMAIL` e `ADMIN_PASSWORD` no ambiente do processo (por exemplo, com `EnvironmentFile` no `systemd`). Use Python 3.11 ou superior, instale `api/requirements.txt` em um ambiente virtual e inicie a partir da raiz do repositório com `uvicorn api.main:app --host 127.0.0.1 --port 8000`. O frontend chama a API no caminho relativo `/api`, portanto o proxy web deve encaminhar esse caminho para a API e servir separadamente os arquivos estáticos. Veja [deploy_sem_docker.md](deploy_sem_docker.md) para um procedimento completo.

O bootstrap cria as tabelas ausentes e as unidades padrão. `ADMIN_EMAIL` e `ADMIN_PASSWORD` são exigidos quando ainda não existe administrador ativo e aprovado; depois que a conta existe, alterar essas variáveis não redefine sua senha. SMTP é opcional, mas redefinição de senha por e-mail depende de `SMTP_HOST` e `APP_PUBLIC_URL`.

## Formato e limites da importação CSV

O importador aceita arquivos UTF-8 (incluindo BOM) com cabeçalho. Arquivos ausentes são ignorados; para uma migração completa, forneça:

| Arquivo | Cabeçalhos usados |
| --- | --- |
| `profiles.csv` | `id` e `email` são necessários; também lê `full_name`, `role`, `approved` e `active`. |
| `projects.csv` | `id` é necessário; também lê `nome`, `tipo`, `escopo`, `unidades`, `beneficios`, `responsavel`, `prioridade`, `status`, `inicio` e `fim`. |
| `history.csv` | `projeto_id` é necessário; também lê `id`, `data_evento`, `inicio`, `fim` (opcionais; só valem juntos e com fim igual ou posterior ao início), `autor`, `descricao`, `proxima_acao`, `status_apos`, `relacao` e `tarefas`. Datas usam `AAAA-MM-DD`; `tarefas`, quando preenchido, deve conter JSON válido. |
| `units.csv` | `name`. |
| `project_responsibles.csv` | `project_id` e `user_id`. |

O importador não deve ser tratado como totalmente idempotente: perfis e projetos são associados por ID (perfis também por e-mail), unidades e vínculos já existentes são ignorados, mas um registro de histórico sem `id` numérico válido recebe um novo ID a cada importação e pode ser duplicado. Ensaie em banco separado, faça backup e não reexecute sobre dados reais sem confirmar previamente os IDs e o efeito esperado. Usuários importados sem hash de senha devem redefinir suas senhas; senhas e sessões antigas não são migradas.

Consulte `README.md` para executar o stack e importar os CSVs.

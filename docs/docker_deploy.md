# Implantação com PostgreSQL próprio

## Arquitetura

O Compose executa os três serviços da aplicação:

- `web`: Nginx serve os arquivos estáticos e encaminha `/api/` para a API.
- `api`: FastAPI autentica usuários e executa as regras de autorização.
- `db`: PostgreSQL persiste usuários, projetos, histórico, unidades e responsáveis.

Somente `web` publica uma porta no host. Banco e API ficam na rede interna do Docker. Não é necessário instalar PostgreSQL separadamente quando o servidor executar este Compose.

## Primeiro boot

Requer Docker Engine e Docker Compose v2. No Windows, use Docker Desktop com WSL 2.

1. Copie `.env.example` para `.env`.
2. Gere dois segredos diferentes com `python -c "import secrets; print(secrets.token_hex(32))"`. Use um em `POSTGRES_PASSWORD` e outro em `JWT_SECRET_KEY`.
3. Preencha `ADMIN_EMAIL` e `ADMIN_PASSWORD`; a senha precisa ter pelo menos 12 caracteres. O administrador será criado quando o banco não tiver nenhum administrador. Mantenha esses valores no `.env`, que não é versionado.
4. Execute `docker compose config` para validar as variáveis.
5. Execute `docker compose up --build -d` e aguarde `docker compose ps` mostrar os serviços saudáveis.
6. Acesse `http://localhost:8080`.

O primeiro start cria as tabelas ausentes e as unidades padrão. A API recusa iniciar com `JWT_SECRET_KEY` fraca ou sem dados para criar o administrador inicial.

## Migração de dados

Exporte do banco anterior CSVs chamados `projects.csv`, `history.csv`, `profiles.csv`, `units.csv` e `project_responsibles.csv`. Crie uma pasta local `migration_data/`, coloque nela os arquivos e execute:

```sh
docker compose cp ./migration_data api:/tmp/
docker compose exec api python -m api.import_data /tmp/migration_data
```

O importador associa perfis/projetos por ID (perfis também por e-mail), ignora unidades e vínculos já existentes e mapeia IDs de usuários por e-mail quando necessário. Ele não é totalmente idempotente: registros de histórico sem `id` numérico podem ser duplicados ao reexecutar a importação. Faça backup e ensaie em uma instância separada antes da virada; valide os cabeçalhos CSV descritos em `api_implementation_guide.md`. Senhas, sessões e tokens do sistema anterior não são transferidos. Configure SMTP, envie redefinições de senha e valide contagens, acessos e vínculos antes de liberar o endereço.

## Rede e HTTPS

Por padrão, a porta `8080` escuta somente em `127.0.0.1`. Em um servidor na nuvem, mantenha esse padrão e configure um proxy reverso no host para encaminhar o domínio HTTPS para `127.0.0.1:8080`. Se precisar acessar diretamente por outra máquina da rede, altere `APP_BIND_ADDRESS` para `0.0.0.0` e limite o acesso no firewall. Não publique as portas do Postgres nem da API.

Configure `APP_PUBLIC_URL` com o endereço HTTPS público e `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` e `SMTP_FROM` para recuperação de senha e envio de acesso. Sem SMTP, essas funções respondem como indisponíveis.

## Atualizações, backup e segurança

- Faça backup do PostgreSQL antes de atualizar imagens ou importar dados; teste restauração em ambiente separado.
- `docker compose down` mantém o volume. **Não execute `docker compose down -v`** em produção: isso apaga o volume `postgres_data` e todo o banco.
- Mantenha Docker, sistema operacional e dependências atualizados. Use TLS, firewall, senhas exclusivas e acesso administrativo mínimo.
- `Base.metadata.create_all()` cria tabelas ausentes, mas não altera tabelas existentes. Mudanças futuras no schema exigem migrações versionadas antes do deploy.
- `.env`, exports CSV e backups contêm informações sensíveis; não os envie ao Git.

Consulte `README.md` para o fluxo de execução e importação.

Este documento cobre exclusivamente a implantação via Docker Compose. Para servidor Linux sem Docker, consulte [deploy_sem_docker.md](deploy_sem_docker.md).
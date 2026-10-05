# Monitor de Projetos HCP

Aplicação web para acompanhamento de projetos, cronogramas, indicadores e histórico de atualizações.

## Arquitetura

- Frontend estático servido pelo Nginx.
- API REST própria em FastAPI.
- PostgreSQL como único banco de dados.
- Docker Compose executa banco, API e frontend; a API e o banco não são publicados diretamente na rede.

Fluxo: `Navegador -> Nginx -> FastAPI -> PostgreSQL`.

## Executar localmente

Requer Docker Engine e Docker Compose v2. No Windows, use Docker Desktop com WSL 2.

1. Copie `.env.example` para `.env`.
2. Gere dois segredos diferentes de 64 caracteres hexadecimais, por exemplo com `python -c "import secrets; print(secrets.token_hex(32))"`, e use-os em `POSTGRES_PASSWORD` e `JWT_SECRET_KEY`.
3. Defina `ADMIN_EMAIL` e `ADMIN_PASSWORD` no `.env`; a senha deve ter pelo menos 12 caracteres. Esse administrador é criado no primeiro boot do banco vazio.
4. Inicie os serviços com `docker compose up --build -d`.
5. Acesse `http://localhost:8080`.

As tabelas e unidades padrão são criadas automaticamente na inicialização da API. Para recuperação de senha por e-mail, configure as variáveis `SMTP_*` e `APP_PUBLIC_URL`; sem SMTP, a recuperação fica indisponível.

## Migrar dados existentes

Faça backup antes da migração. Exporte para CSV as tabelas públicas `projects`, `history`, `profiles`, `units` e `project_responsibles`, usando os nomes de arquivo correspondentes em uma pasta `migration_data/`. Os arquivos `profiles.csv` e `project_responsibles.csv` são necessários para preservar usuários e vínculos.

Com os serviços iniciados, copie e importe os arquivos:

```sh
docker compose cp ./migration_data api:/tmp/
docker compose exec api python -m api.import_data /tmp/migration_data
```

O importador preserva IDs, projetos, histórico, unidades e responsáveis. Senhas, sessões e tokens do sistema antigo não são importados. Configure SMTP e envie links de redefinição de senha aos usuários. Valide contagens e registros antes de liberar o novo endereço.

## Operação

- Configure `APP_BIND_ADDRESS=0.0.0.0` somente quando precisar aceitar conexões da rede; libere a porta no firewall e use HTTPS por um proxy reverso em produção.
- O volume Docker `postgres_data` contém os dados. `docker compose down -v` apaga esse volume e todo o banco.
- `.env`, backups e CSVs de migração não devem ser versionados.
- Consulte [docker_deploy.md](docker_deploy.md) para implantação e cuidados operacionais.

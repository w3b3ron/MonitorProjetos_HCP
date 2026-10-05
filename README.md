# Monitor de Projetos HCP

Aplicação web para acompanhamento de projetos, cronogramas, indicadores e histórico de atualizações.

## Visão geral

Este projeto foi pensado para execução em ambiente interno da instituição, com Docker e PostgreSQL isolados em containers. A API e o banco ficam em rede privada, enquanto o frontend fica acessível pela rede interna conforme a configuração do ambiente.

Fluxo da aplicação:

Navegador -> Nginx -> FastAPI -> PostgreSQL

## Objetivo da implantação inicial

A abordagem recomendada para o primeiro uso é iniciar a aplicação em ambiente limpo, sem importar dados antigos. O sistema deve ser disponibilizado com o usuário administrador inicial, e a equipe responsável deve cadastrar os usuários, unidades, projetos e vínculos manualmente.

Essa prática reduz riscos, evita inconsistências e permite que o ambiente seja validado antes de qualquer migração de dados históricos.

## Arquitetura

- Frontend: servido por Nginx
- API: FastAPI com autenticação e regras de negócio
- Banco de dados: PostgreSQL
- Orquestração: Docker Compose

A API e o banco não são publicados diretamente na rede. O acesso para usuários é feito pela porta do frontend configurada no compose.

## Requisitos

- Docker Engine e Docker Compose v2
- No Windows, use Docker Desktop com WSL 2
- Máquina ou servidor na rede interna da instituição
- Permissão para liberar a porta do sistema no firewall

## Preparação do ambiente

### 1. Criar o arquivo de configuração

Na raiz do projeto, copie o exemplo para `.env`:

```bash
copy .env.example .env
```

### 2. Definir as variáveis necessárias

Edite o arquivo `.env` com valores reais da instituição.

Importante: os dados abaixo representam o primeiro usuário que será criado automaticamente no banco e que terá perfil de administrador. Preencha-os antes da primeira execução do sistema.

Exemplo de configuração:

```env
APP_BIND_ADDRESS=0.0.0.0
APP_PORT=8080
POSTGRES_PASSWORD=REPLACE_WITH_64_HEX_CHARACTERS
JWT_SECRET_KEY=REPLACE_WITH_A_DIFFERENT_64_HEX_CHARACTERS
ADMIN_EMAIL=admin@instituicao.com.br
ADMIN_PASSWORD=SenhaForte@2026
ADMIN_FULL_NAME=Administrador
APP_PUBLIC_URL=http://192.168.10.25:8080
SMTP_HOST=
SMTP_PORT=587
SMTP_USER=
SMTP_PASSWORD=
SMTP_FROM=
```

Campos principais:

- `APP_BIND_ADDRESS`: use `0.0.0.0` para permitir acesso pela rede interna
- `APP_PORT`: porta do frontend, normalmente `8080`
- `POSTGRES_PASSWORD`: senha forte para o PostgreSQL
- `JWT_SECRET_KEY`: segredo forte para autenticação da API
- `ADMIN_EMAIL`: e-mail do primeiro usuário administrador que será criado automaticamente
- `ADMIN_PASSWORD`: senha do primeiro usuário administrador, com pelo menos 12 caracteres
- `ADMIN_FULL_NAME`: nome completo do usuário administrador inicial
- `APP_PUBLIC_URL`: URL interna ou pública do ambiente

Para gerar segredos seguros:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

## Implantação limpa inicial

A implantação inicial deve ocorrer sem dados migrados. Não use a pasta `migration_data` neste primeiro momento.

### 1. Garantir que o banco esteja limpo

Se quiser iniciar do zero, execute:

```bash
docker compose down -v
```

Esse comando remove o volume do PostgreSQL e reinicia o banco em branco.

### 2. Subir os serviços

Na raiz do projeto:

```bash
docker compose config
docker compose up --build -d
```

### 3. Validar os containers

```bash
docker compose ps
```

Os serviços esperados são:

- `db`
- `api`
- `web`

Todos devem ficar em estado saudável.

### 4. Acessar a aplicação

A URL padrão para acesso interno é:

```text
http://IP_DA_MAQUINA:8080
```

Exemplo:

```text
http://192.168.10.25:8080
```

> O ambiente inicial deve abrir sem dados importados. A criação das estruturas básicas do sistema é feita na inicialização da API.

## Usuário administrador inicial

No primeiro boot, o sistema cria automaticamente o usuário administrador com os valores preenchidos em `.env`.

Antes de subir o ambiente pela primeira vez, preencha com os dados do usuário que será o administrador do sistema:

- `ADMIN_EMAIL`
- `ADMIN_PASSWORD`
- `ADMIN_FULL_NAME`

Esses dados são usados para criar o primeiro usuário do sistema com perfil de administrador. Depois disso, esse usuário pode ser usado para criar outros usuários, unidades, projetos e vínculos.

Use as credenciais abaixo para acessar o sistema:

- `ADMIN_EMAIL`
- `ADMIN_PASSWORD`

Esse usuário deve ser usado para:

- criar usuários
- definir unidades
- registrar projetos
- cadastrar responsáveis e vínculos
- validar permissões e fluxos da aplicação

## Disponibilização para uso na rede interna

Para liberar o sistema para os gestores dentro da instituição:

1. Configure `APP_BIND_ADDRESS=0.0.0.0`
2. Libere a porta `8080` no firewall do servidor
3. Garanta que o servidor esteja acessível pela rede interna
4. Teste o acesso via IP interno do servidor
5. Use HTTPS por proxy reverso em produção ou em ambiente com exigência maior de segurança

Importante: não exponha diretamente a porta do PostgreSQL nem da API. O acesso externo e interno deve ocorrer apenas pela interface web.

## Validação antes de liberar para uso

Antes de disponibilizar a aplicação para os gestores, confirme:

- os containers estão saudáveis
- a URL interna está acessível
- o login do administrador funciona
- o painel inicial carrega corretamente
- a autenticação básica está funcionando
- os usuários, unidades e projetos podem ser criados
- as permissões e vínculos estão consistentes

## Migração de dados (apenas quando realmente necessária)

A migração de dados existentes deve ser considerada apenas como etapa posterior, após a validação do ambiente limpo.

Se a instituição decidir importar dados históricos, a pasta `migration_data` deve conter os CSVs com os nomes abaixo:

- `projects.csv`
- `history.csv`
- `profiles.csv`
- `units.csv`
- `project_responsibles.csv`

Após preparar a pasta, execute:

```bash
docker compose cp ./migration_data api:/tmp/
docker compose exec api python -m api.import_data /tmp/migration_data
```

Observações:

- esse processo deve ser realizado com cuidado
- senhas, sessões e tokens antigos não são importados
- é necessário validar usuários, vínculos e permissões antes de liberar o ambiente
- a migração histórica não é a melhor opção para a implantação inicial

## Segurança e boas práticas

- mantenha o `.env` fora do controle de versão
- não compartilhe segredos em mensagens, e-mails ou arquivos públicos
- use senhas fortes para `POSTGRES_PASSWORD` e `JWT_SECRET_KEY`
- libere apenas a porta do frontend no firewall
- não exponha diretamente o PostgreSQL e a API
- use HTTPS por proxy reverso em ambiente externo ou sensível
- faça backups periódicos do banco
- teste restauração em ambiente separado antes de alterar dados em produção

## Backup e manutenção

O volume `postgres_data` armazena os dados do banco. O comando abaixo mantém os dados:

```bash
docker compose down
```

Mas o comando abaixo remove o banco inteiro:

```bash
docker compose down -v
```

Esse último comando deve ser usado apenas quando se deseja reinstalar tudo do zero.

## Recomendação final

Para a implantação inicial da instituição, a melhor prática é:

1. subir o sistema em ambiente limpo
2. usar apenas o usuário administrador inicial
3. cadastrar unidades, usuários, projetos e responsáveis manualmente
4. validar permissões e fluxos
5. liberar o sistema para os gestores
6. considerar migração histórica somente após validação e necessidade real

## Documentação complementar

Consulte [docker_deploy.md](docker_deploy.md) para detalhes de implantação, rede, HTTPS e cuidados operacionais.

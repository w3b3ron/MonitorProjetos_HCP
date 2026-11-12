# Monitor de Projetos HCP

Aplicação web para acompanhamento de projetos, cronogramas, indicadores e atividades dos projetos.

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

As instruções deste README e de `docker_deploy.md` usam Docker Compose. Para um servidor Linux sem Docker, consulte [deploy_sem_docker.md](deploy_sem_docker.md); nesse cenário, a API precisa receber as variáveis de ambiente por `systemd`, e o Nginx deve servir apenas o frontend e encaminhar `/api/` para a API local.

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

## Atividades do projeto

Cada projeto possui uma linha do tempo de atividades com data, autor, descrição, próxima ação, status e tarefas associadas. O usuário pode registrar uma atividade, acompanhar suas tarefas e editar ou excluir registros existentes conforme as permissões do projeto. O servidor define o autor pelo usuário autenticado; ao criar um projeto, o usuário conectado é pré-selecionado como responsável.

### Datas de início e fim nas atividades

Cada atividade pode ter **início** e **fim** (os dois campos juntos, ou nenhum). Quando preenchidas, elas entram no cronograma e no cálculo de prazo do projeto:

- atividade não concluída com fim vencido: o projeto fica **ATRASADO**, com o aviso "Atraso na atividade";
- atividade não concluída que vence em até 3 dias (a mesma regra do projeto): o projeto fica em **ATENÇÃO**;
- a atividade é considerada concluída quando está com status "Concluído" ou quando todas as suas tarefas foram marcadas;
- se o fim da atividade for posterior ao fim do projeto, o sistema pergunta antes de salvar se o fim do projeto deve ser atualizado. Ao aceitar, a atividade é salva e o fim do projeto passa a ser o da atividade; ao recusar, a atividade não é salva e a data precisa ser ajustada;
- no **Cronograma**, a seta ao lado do projeto (ou o botão "Expandir atividades") mostra as atividades como barras coloridas pelo estado; com o projeto recolhido, atividades atrasadas ou perto de vencer aparecem como marcadores.

A coluna é criada automaticamente na primeira inicialização da API (`history.inicio` e `history.fim`), sem apagar dados. Atividades antigas, sem datas, continuam funcionando e não afetam o prazo.

### Proteção contra edição concorrente

Cada atividade tem uma versão (`updated_at`) que o frontend envia ao salvar uma edição. Se outra pessoa já salvou uma versão mais recente, a API responde HTTP 409 e a interface recarrega a atividade em vez de sobrescrever a edição. Registros existentes recebem versão durante a inicialização da API.

## Login, sessões e usuários

- Cinco falhas de login para o mesmo e-mail ou 30 para o mesmo IP em 15 minutos bloqueiam novas tentativas; o cadastro aceita até 10 solicitações por IP por hora.
- Trocar ou redefinir uma senha e desativar uma conta invalida os tokens de sessão existentes. A troca de senha autenticada exige a senha atual; a sessão usada para trocar recebe um token novo.
- A chave JWT não tem valor padrão: a API exige `JWT_SECRET_KEY` com pelo menos 64 caracteres hexadecimais.
- Usuários comuns veem apenas nome e ID dos demais usuários ao selecionar responsáveis. Apenas administradores veem e-mail, papel e estado de todas as contas.

## Relatórios

O relatório de impressão/PDF é uma síntese executiva com indicadores, projetos em andamento, não iniciados, pontos de atenção e entregas concluídas. A exportação XLSX continua disponível em formato consolidado detalhado.

## Estilos locais e cabeçalhos de segurança

- O site não carrega nada da internet: o CSS do Tailwind (`css/tailwind.css`) e a fonte Inter (`css/fonts/`) ficam no próprio servidor.
- Ao usar uma classe Tailwind nova no `index.html` ou nos arquivos de `js/`, gere o CSS de novo com `npm install` e `npm run build:css` (só na máquina de desenvolvimento; o servidor não precisa de Node) e publique o `css/tailwind.css` atualizado.
- Cabeçalhos de segurança (CSP, X-Frame-Options, nosniff): para o IIS, copie o bloco de `deploy/web.config.cabecalhos.xml` para o `web.config` do site; para Nginx, já estão em `docker/nginx.conf`. A API também envia `X-Content-Type-Options`, `X-Frame-Options` e `Cache-Control: no-store`.
- A versão e data de publicação do frontend vêm de `js/app.js` e `api/version.py`. Mantenha os valores iguais; `tests/test_version.py` verifica a consistência.

## Log de alterações

Todo ajuste feito em projetos fica registrado em um log **somente leitura**: criação, edição (com valor anterior e novo de cada campo), exclusão, atividades criadas/editadas/excluídas, responsáveis incluídos/removidos, ajuste automático do fim do projeto e mudança automática de status. Cada registro guarda data/hora, autor e o nome do projeto, e sobrevive à exclusão do projeto ou do usuário.

- **Administrador**: vê tudo, em todos os projetos, na tela **Alterações** (filtros por projeto, usuário, tipo de alteração e período).
- **Responsável pelo projeto**: vê as alterações dos seus projetos (tela **Alterações**, aba **Alterações** dentro do projeto e bloco **Últimas alterações** do dashboard) e recebe o aviso "Novas alterações desde sua última visita".
- Não existe rota para editar ou apagar registros do log; somente o banco de dados permite isso.
- As tabelas `audit_log` e `audit_log_viewers` e a coluna `project_views.changes_seen_at` são criadas automaticamente ao reiniciar a API. O log começa a valer a partir da atualização; não há histórico retroativo.
- Gerenciamento de usuários e unidades não gera registros próprios; só aparecem seus efeitos sobre projetos (responsável removido, unidade renomeada).

## Atualização do servidor

Use este procedimento para publicar uma versão já enviada à branch `main` do Git. Faça primeiro a atualização em homologação e valide os fluxos da aplicação antes de atualizar produção.

### 1. Fazer backup e verificar o servidor

No servidor, entre no diretório do projeto. Confirme que `.env` existe e que não há alterações locais que precisem ser preservadas:

```sh
cd /caminho/da/aplicacao
git status --short
test -f .env
docker compose ps
```

Se o Git mostrar alterações locais, pare e alinhe-as com a equipe antes de continuar. Não copie `.env` para o repositório nem o substitua pela versão do Git.

Crie o backup fora do diretório do repositório para evitar que ele seja enviado ao Git:

```sh
mkdir -p ../hcp-backups
backup_file="../hcp-backups/hcp_monitor_$(date +%Y%m%d_%H%M%S).sql"
docker compose exec -T db pg_dump -U hcp_monitor -d hcp_monitor > "$backup_file"
test -s "$backup_file"
```

Mantenha o backup em local protegido e confirme que o comando terminou sem erro antes de prosseguir.

### 2. Baixar e publicar a versão

Com a branch e a árvore de trabalho do servidor verificadas:

```sh
git pull --ff-only origin main
docker compose config -q
docker compose up -d --build
```

`docker compose up -d --build` recompila as imagens necessárias e mantém o volume `postgres_data`. Não execute `docker compose down -v`: esse comando remove o banco de produção.

### 3. Verificar a aplicação

```sh
docker compose ps
docker compose logs --tail=100 api web
docker compose exec -T api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health').read().decode())"
curl -fsS http://127.0.0.1:8080/ -o /dev/null
```

O endpoint de saúde deve responder sem erro, os containers devem estar saudáveis e a página deve retornar HTTP 200. Se `APP_PORT` for diferente de `8080`, ajuste a URL do `curl` para a porta configurada. Depois, confira login, lista de projetos e atividades no navegador.

Para validar edição e exclusão de atividades, use homologação ou um projeto/registro de teste aprovado pela equipe; não altere registros reais apenas para smoke test.

### 4. Reverter se necessário

Se a nova versão apresentar falha, identifique com a equipe o commit de reversão, aplique-o na branch `main` usando `git revert`, envie a reversão ao remoto e repita os passos de pull e rebuild. Preserve o backup do banco; esta atualização não altera o schema e não requer restauração do banco como parte da reversão do código.

Não restaure um backup diretamente sobre o banco em uso sem um procedimento de recuperação aprovado. Teste a restauração em uma instância separada.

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

Os cabeçalhos esperados e os limites para reexecutar o importador estão descritos em [api_implementation_guide.md](api_implementation_guide.md). Para executar sem Docker, consulte a seção de importação em [deploy_sem_docker.md](deploy_sem_docker.md).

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
Para instalação em servidor Linux sem Docker, consulte [deploy_sem_docker.md](deploy_sem_docker.md).

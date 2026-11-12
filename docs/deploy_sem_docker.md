# Implantação em Linux sem Docker

Este procedimento publica o frontend pelo Nginx e executa a API FastAPI como um serviço `systemd`. O PostgreSQL pode estar instalado no mesmo servidor ou ser um serviço gerenciado. Ele foi escrito para Debian/Ubuntu; adapte os comandos de pacotes e firewall para outras distribuições.

## Arquitetura e requisitos

```text
Navegador -> Nginx (80/443) -> arquivos estáticos
                         -> API Uvicorn (127.0.0.1:8000) -> PostgreSQL
```

- Linux com Python 3.11 ou superior, Git, Nginx e PostgreSQL 15 ou superior (local ou gerenciado).
- A API e o banco não devem ter portas públicas. O Nginx encaminha `/api/` para `127.0.0.1:8000`.
- Configure HTTPS no Nginx ou em um proxy reverso confiável antes de liberar o sistema fora de uma rede controlada.
- Esta implantação não usa `docker-compose.yml`, `APP_BIND_ADDRESS` nem `APP_PORT`.

## Preparar o sistema operacional

Em Debian/Ubuntu, instale as ferramentas necessárias e confirme suas versões:

```sh
sudo apt update
sudo apt install -y git nginx postgresql python3 python3-venv python3-pip rsync
python3 --version
psql --version
```

Use Python 3.11 ou superior e PostgreSQL 15 ou superior. Se os pacotes padrão da distribuição forem mais antigos, instale versões compatíveis seguindo a documentação oficial da distribuição ou use um PostgreSQL gerenciado.

## 1. Preparar o PostgreSQL

Instale o PostgreSQL ou obtenha as credenciais e o endereço de um serviço gerenciado. Para uma instalação local, crie uma função e um banco dedicados:

```sh
sudo -u postgres createuser --pwprompt hcp_monitor
sudo -u postgres createdb --owner=hcp_monitor hcp_monitor
```

Guarde a senha criada. O banco deve aceitar conexão local pela porta 5432; não abra essa porta para a Internet. A aplicação usa recursos específicos do PostgreSQL, incluindo `JSONB`; SQLite não é compatível.

## 2. Instalar o código e as dependências

Crie uma conta de serviço sem login e clone o repositório em um diretório que não seja publicado pelo Nginx:

```sh
sudo useradd --system --home-dir /opt/monitorprojetos-hcp --no-create-home --shell /usr/sbin/nologin hcpmonitor
sudo install -d -o hcpmonitor -g hcpmonitor /opt/monitorprojetos-hcp
sudo -u hcpmonitor git clone https://github.com/w3b3ron/MonitorProjetos_HCP.git /opt/monitorprojetos-hcp
sudo -u hcpmonitor python3 -m venv /opt/monitorprojetos-hcp/.venv
sudo -u hcpmonitor /opt/monitorprojetos-hcp/.venv/bin/pip install -r /opt/monitorprojetos-hcp/api/requirements.txt
```

O pacote `python3-venv` deve corresponder à versão do Python instalada.

## 3. Configurar o ambiente da API

Crie `/etc/monitorprojetos-hcp.env` como arquivo `KEY=value` compatível com `systemd`. A API não carrega `.env` automaticamente. Gere valores diferentes para a senha do banco e para o segredo JWT:

```sh
python3 -c "import secrets; print(secrets.token_hex(32))"
```

Use a primeira saída como senha de `hcp_monitor` no PostgreSQL e a segunda em `JWT_SECRET_KEY`. Como a senha de exemplo é hexadecimal, pode ser usada na URL sem escape:

```env
DATABASE_URL=postgresql+psycopg://hcp_monitor:SENHA_DO_BANCO@127.0.0.1:5432/hcp_monitor
JWT_SECRET_KEY=SEGREDO_HEXADECIMAL_DE_64_CARACTERES
ADMIN_EMAIL=admin@instituicao.com.br
ADMIN_PASSWORD=SenhaInicialUnicaCom12OuMaisCaracteres
ADMIN_FULL_NAME=Administrador
APP_PUBLIC_URL=https://monitor.instituicao.com.br
SMTP_HOST=
SMTP_PORT=587
SMTP_USER=
SMTP_PASSWORD=
SMTP_FROM=
```

Substitua todos os valores de exemplo. Se usar uma senha de banco com caracteres especiais na URL, faça percent-encoding desses caracteres. Proteja o arquivo, por exemplo com proprietário `root`, grupo `hcpmonitor` e modo `640`; não o coloque no repositório.

`JWT_SECRET_KEY` deve conter exatamente pelo menos 64 caracteres hexadecimais. `ADMIN_PASSWORD` precisa ter pelo menos 12 caracteres. Na primeira inicialização, a API cria tabelas ausentes, unidades padrão e um administrador se ainda não existir um administrador ativo e aprovado. Depois do primeiro boot, mudar `ADMIN_PASSWORD` no arquivo de ambiente não redefine a senha já gravada; faça alterações de credencial pela aplicação.

SMTP é opcional para login e uso normal. Sem `SMTP_HOST` e `APP_PUBLIC_URL`, redefinição de senha e envio de e-mail ficam indisponíveis. A aplicação usa TLS explícito para SMTP (normalmente porta 587) e SSL para a porta 465.

## 4. Criar o serviço systemd

Crie `/etc/systemd/system/monitorprojetos-api.service`:

```ini
[Unit]
Description=API do Monitor de Projetos HCP
After=network.target postgresql.service

[Service]
Type=simple
User=hcpmonitor
Group=hcpmonitor
WorkingDirectory=/opt/monitorprojetos-hcp
EnvironmentFile=/etc/monitorprojetos-hcp.env
ExecStart=/opt/monitorprojetos-hcp/.venv/bin/uvicorn api.main:app --host 127.0.0.1 --port 8000 --workers 1
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Se o banco for gerenciado ou não usar o serviço local `postgresql.service`, ajuste a dependência `After`. Ative e confira a API:

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now monitorprojetos-api
sudo systemctl status monitorprojetos-api
sudo journalctl -u monitorprojetos-api -n 100 --no-pager
curl -fsS http://127.0.0.1:8000/health
```

O endpoint de saúde deve retornar `{"status":"ok"}`. Se falhar, verifique primeiro a URL/credenciais do banco e as variáveis obrigatórias.

## 5. Publicar o frontend

Use uma pasta web separada. Não configure o Nginx para servir `/opt/monitorprojetos-hcp`: isso poderia expor código da API e arquivos operacionais.

```sh
sudo install -d -o root -g www-data -m 0755 /var/www/monitorprojetos-hcp
sudo install -d -o root -g www-data -m 0755 /var/www/monitorprojetos-hcp/css /var/www/monitorprojetos-hcp/js
sudo install -m 0644 /opt/monitorprojetos-hcp/index.html /var/www/monitorprojetos-hcp/index.html
sudo install -m 0644 /opt/monitorprojetos-hcp/MonitorProjetos_logo.png /opt/monitorprojetos-hcp/MonitorProjetos_logo_login.png /opt/monitorprojetos-hcp/hcp-gestao-logo.png /var/www/monitorprojetos-hcp/
sudo rsync -a --delete /opt/monitorprojetos-hcp/css/ /var/www/monitorprojetos-hcp/css/
sudo rsync -a --delete /opt/monitorprojetos-hcp/js/ /var/www/monitorprojetos-hcp/js/
```

O `index.html` referencia os assets por caminhos relativos. Mantenha os três PNGs na raiz do diretório web: `MonitorProjetos_logo_login.png` (favicon, ícone de toque e tela de login), `MonitorProjetos_logo.png` (cabeçalho) e `hcp-gestao-logo.png` (rodapés do login e da aplicação).

## 6. Configurar o Nginx

Crie um site Nginx para o domínio da aplicação. No bloco `server`, use o domínio real e configure TLS com o certificado aprovado para o ambiente:

```nginx
server {
    listen 80;
    server_name monitor.instituicao.com.br;
    root /var/www/monitorprojetos-hcp;
    index index.html;

    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

O exemplo atende HTTP para configuração inicial; para produção, redirecione HTTP para HTTPS e configure o certificado TLS no Nginx ou no proxy reverso externo. Valide e recarregue:

```sh
sudo nginx -t
sudo systemctl reload nginx
```

No firewall, permita somente as portas necessárias para web (80/443). Mantenha 8000 e 5432 restritas ao host/rede privada.

## Atualizações e backup

Antes de atualizar código ou iniciar a API contra um banco existente, faça e verifique um backup PostgreSQL. Não use comandos que apaguem ou recriem o banco como parte de uma atualização.

```sh
cd /opt/monitorprojetos-hcp
sudo -u hcpmonitor git pull --ff-only origin main
sudo -u hcpmonitor /opt/monitorprojetos-hcp/.venv/bin/pip install -r /opt/monitorprojetos-hcp/api/requirements.txt
sudo install -m 0644 index.html /var/www/monitorprojetos-hcp/index.html
sudo install -m 0644 MonitorProjetos_logo.png MonitorProjetos_logo_login.png hcp-gestao-logo.png /var/www/monitorprojetos-hcp/
sudo rsync -a --delete css/ /var/www/monitorprojetos-hcp/css/
sudo rsync -a --delete js/ /var/www/monitorprojetos-hcp/js/
sudo systemctl restart monitorprojetos-api
sudo systemctl --no-pager --full status monitorprojetos-api
sudo nginx -t && sudo systemctl reload nginx
```

Confira o endpoint local `/health`, o acesso HTTPS pelo navegador, login, projetos e atividades. O código atual cria tabelas ausentes e inclui uma alteração pontual para `projects.created_by`; não há sistema de migrações versionadas. Mudanças futuras de schema devem ser avaliadas e ensaiadas com backup/restauração antes da produção.

Para importar dados históricos, faça primeiro backup e ensaie em uma instância separada. Os nomes, cabeçalhos e limites de reexecução estão em `api_implementation_guide.md`; a importação não é necessária para uma instalação limpa e não transfere senhas/sessões antigas.

O processo de importação também precisa das variáveis da API. Para não colocar credenciais no histórico do shell, crie `/etc/systemd/system/monitorprojetos-import.service`:

```ini
[Unit]
Description=Importação CSV do Monitor de Projetos
After=postgresql.service

[Service]
Type=oneshot
User=hcpmonitor
Group=hcpmonitor
WorkingDirectory=/opt/monitorprojetos-hcp
EnvironmentFile=/etc/monitorprojetos-hcp.env
ExecStart=/opt/monitorprojetos-hcp/.venv/bin/python -m api.import_data /opt/monitorprojetos-hcp/migration_data
```

Coloque os CSVs em `/opt/monitorprojetos-hcp/migration_data/`, dê acesso de leitura à conta `hcpmonitor` e execute a importação uma única vez após o banco e as tabelas terem sido inicializados:

```sh
sudo systemctl daemon-reload
sudo systemctl start monitorprojetos-import.service
sudo journalctl -u monitorprojetos-import.service -n 100 --no-pager
```

Confira as contagens impressas pelo importador e valide usuários, projetos, atividades e vínculos antes de liberar o sistema.
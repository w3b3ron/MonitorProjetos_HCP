# Backup e restauração do banco

O banco guarda projetos, atividades, usuários e o log de alterações. Sem backup, um disco com defeito ou um erro humano apaga tudo.

## O que cada arquivo faz

| Arquivo | Para quê |
| --- | --- |
| `backup_banco.ps1` / `backup_banco.sh` | Gera o backup (`pg_dump`), confere se o arquivo pode ser lido de volta e apaga os mais antigos que 14 dias. Windows / Linux |
| `restaurar_teste.ps1` / `restaurar_teste.sh` | Restaura em um banco temporário com nome exclusivo, compara as contagens com o banco de origem e remove somente o temporário criado pela execução. Se o nome já estiver ocupado, aborta sem apagar o banco existente |

Como o servidor é Windows (IIS), use os arquivos `.ps1`. Os `.sh` servem para quem rodar em Linux.

## Configuração no servidor (uma vez)

1. Crie a pasta de destino, preferencialmente **em outro disco ou compartilhamento**, por exemplo `D:\Backups\MonitorProjetos`.
2. Copie a pasta `deploy\backup` para o servidor, por exemplo para `C:\MonitorProjetos\backup`.
3. Defina o acesso ao PostgreSQL sem escrever a senha na tarefa: crie o arquivo `%APPDATA%\postgresql\pgpass.conf` da conta que executará a tarefa, com uma linha `localhost:5432:hcp_monitor:USUARIO:SENHA`.
4. Teste manualmente no PowerShell:
   `powershell -ExecutionPolicy Bypass -File C:\MonitorProjetos\backup\backup_banco.ps1 -Destino D:\Backups\MonitorProjetos`
   Deve aparecer "OK" e surgir um arquivo `hcp_monitor_AAAAMMDD_HHMMSS.dump` na pasta, além do `backup.log`.
5. Agende no **Agendador de Tarefas** do Windows: nova tarefa, disparador diário às 02:00, ação "Iniciar um programa" com
   programa `powershell.exe` e argumentos `-ExecutionPolicy Bypass -File C:\MonitorProjetos\backup\backup_banco.ps1 -Destino D:\Backups\MonitorProjetos`.
   Marque "Executar estando o usuário conectado ou não".
6. Se o PostgreSQL não estiver em `C:\Program Files\PostgreSQL\16\bin`, acrescente `-PgBin "caminho\da\pasta\bin"`.

## Como saber se está funcionando

- Todo dia deve existir um arquivo novo na pasta de destino e uma linha "OK" no `backup.log`.
- Uma linha "ERRO" no log significa que o backup daquele dia não foi feito; avise o Paulo.
- Confira o log e o tamanho dos arquivos pelo menos uma vez por semana. Arquivos muito menores que os anteriores merecem atenção.

## Restaurar (teste mensal e em caso de desastre)

**Teste de restauração** (recomendado todo mês; não afeta o sistema):

`powershell -ExecutionPolicy Bypass -File C:\MonitorProjetos\backup\restaurar_teste.ps1 -Arquivo D:\Backups\MonitorProjetos\hcp_monitor_AAAAMMDD_HHMMSS.dump`

O resultado mostra a contagem de cada tabela no banco real e no restaurado. "Restauração conferida" indica que o backup está bom. Diferenças pequenas são normais quando houve uso entre o backup e o teste.

O teste cria um banco temporário com nome exclusivo e não remove bancos existentes para liberar esse nome. Se houver erro durante a restauração, o script remove apenas o banco criado por aquela execução.

**Desastre (banco perdido ou corrompido):**

1. Avise os usuários e pare a API.
2. Crie um banco vazio: `createdb hcp_monitor` (ou apague o banco com problema e crie de novo).
3. Restaure o último backup bom: `pg_restore --no-owner --dbname=hcp_monitor D:\Backups\MonitorProjetos\hcp_monitor_AAAAMMDD_HHMMSS.dump`
4. Inicie a API e confira o login, a lista de projetos e a página Alterações.
5. O que foi feito depois do horário do backup precisa ser refeito pelos usuários.

## Teste realizado em 11/11/2026

Os scripts `.sh` foram executados num PostgreSQL 16 real: backup normal, retenção (apagou só o arquivo `.dump` antigo e preservou outros arquivos), falha com banco inexistente (código de saída 1, sem deixar arquivo parcial), restauração de teste com todas as tabelas conferidas e detecção de diferença de contagem. Os scripts `.ps1` seguem a mesma lógica, mas **não puderam ser executados no ambiente de desenvolvimento (sem Windows)**: faça o passo 4 da configuração e um teste de restauração no servidor antes de considerar o backup ativo.

# Sprint de melhorias — MonitorProjetos HCP

Nov 10, 2026 · @Weber Oscar Do Nascimento

## Resumo

A sprint tem 13 atividades, feitas uma por vez, e só depois de todas elas os arquivos vão para o servidor. Três entregas já estão prontas (uma delas, o log de alterações, ainda não foi para a `main`).

- **Objetivo:** endurecer a segurança, reduzir riscos de operação e fechar pendências do projeto, e então publicar tudo junto com o log de alterações.
- **Como trabalhamos:** cada atividade é implementada, testada e aprovada por você antes da próxima. Uma atividade = um commit, com testes automáticos e, quando houver tela, teste da interface.
- **Onde o código fica:** a sprint usa a branch `sprint/melhorias`, criada a partir do log de alterações. Nada entra na `main` nem no servidor até a atividade 13.
- **Ordem:** da mais crítica para a menos crítica; as atividades 1 a 5 mexem no login e nas permissões, as 6 a 8 na infraestrutura do código, as 9 a 12 em qualidade, backup e documentação.
- **Entrega ao desenvolvedor:** uma única ZIP, com a lista de arquivos e o roteiro de teste, como nas entregas anteriores.

## Já concluído

Três melhorias estão prontas e testadas. As duas primeiras já estão na `main` e no servidor; o log de alterações está na branch `feature/log-alteracoes` e vai para produção na atividade 13.

| Entrega | O que faz | Onde está | Testes |
| --- | --- | --- | --- |
| Datas de início e fim nas atividades | Atividades com período entram no cálculo de atraso e de atenção; fim da atividade além do fim do projeto pede confirmação para estender o projeto; cronograma com atividades expansíveis | `main` (commit dac3a3a), já no servidor | 7 de API e verificações de tela |
| E-mails duplicados de senha | Esqueci a senha e Enviar acesso (admin) deixam de disparar vários e-mails; intervalo de 1 minuto e link do primeiro e-mail continua válido | `main` (commit f0c0237) | 11 de API e verificações de tela |
| Log de alterações dos projetos | Registro somente leitura de projetos, atividades, responsáveis, prazo e status; admin vê tudo, responsável vê os seus; página com filtros, aba no projeto, bloco no dashboard e aviso de novidades | Branch `feature/log-alteracoes` (commit 68db141), aguardando a atividade 13 | 18 de API e 23 verificações de tela |

O log começa a valer na atualização, sem histórico retroativo. Gerenciar usuários e unidades não gera registro próprio; só aparecem seus efeitos nos projetos.

## Atividades da sprint

São 13 atividades na ordem de execução. Esforço: P = até meio dia de trabalho; M = cerca de um dia. A coluna "Servidor" mostra o que o Paulo precisará fazer na entrega final; mudanças no banco são aplicadas sozinhas quando a API reinicia.

| # | Atividade | Entrega e critério de aceite | Prioridade | Esforço | Servidor |
| --- | --- | --- | --- | --- | --- |
| 1 | Proteção contra tentativas de senha | No login: bloqueio de 15 minutos após 5 falhas por e-mail ou 30 falhas por IP. No cadastro: limite de 10 pedidos por IP por hora. Mensagem clara, resposta de login igual para e-mail inexistente e testes para cada limite, expiração e sucesso após o bloqueio | Alta | M | Arquivos da API; nova tabela criada sozinha |
| 2 | Senha atual e encerramento de sessões | "Minha senha" passa a pedir a senha atual. Trocar ou redefinir a senha, desativar ou excluir o usuário invalida as sessões abertas dele. Testes: token antigo recebe 401 após a troca | Alta | M | API e tela; todos precisarão entrar de novo uma vez |
| 3 | Chave JWT obrigatória | A API não sobe sem `JWT_SECRET_KEY` válida e não existe mais chave padrão no código. Teste: inicialização sem chave falha com mensagem explicando o que configurar | Alta | P | Conferir se a variável já está definida no servidor |
| 4 | Autor da atividade definido pelo servidor | O campo autor deixa de ser digitado: o servidor grava o nome de quem está logado, e o campo vira somente leitura na tela. Registros antigos permanecem como estão. Teste: autor enviado por outra pessoa é ignorado | Média | P | API e tela |
| 5 | Lista de usuários restrita | Quem não é administrador deixa de receber e-mail e papel dos outros usuários; continua vendo nome e id para escolher responsáveis e ler o log. Testes por perfil | Média | P | API e tela |
| 6 | Estilos locais e cabeçalhos de segurança | O Tailwind deixa de vir da internet: o CSS fica em arquivo local. Cabeçalhos CSP, X-Frame-Options e nosniff configurados, com modelo de `web.config` para o IIS. Critério: o site abre igual, sem acesso externo | Alta | M | Novo arquivo em `css\`, `index.html` e ajuste do `web.config` pelo Paulo |
| 7 | Dependências separadas e testes automáticos no GitHub | `requirements-dev.txt` para pytest e httpx; produção fica só com o necessário. GitHub Actions roda todos os testes a cada envio e bloqueia código que quebra | Média | P | Nenhum |
| 8 | Testes de permissões e autenticação | Bateria que testa cada rota para visitante, usuário comum, responsável, criador e administrador, além de cadastro, aprovação, login e redefinição. Falhas encontradas são corrigidas aqui | Média | M | Nenhum, salvo correções |
| 9 | Conflito de edição nas atividades | A API exige a versão carregada ao abrir a atividade, serializa atualizações concorrentes e rejeita uma versão antiga com HTTP 409 sem sobrescrever dados. Registros existentes recebem versão na migração; testar duas edições com a mesma versão e a mensagem de recarga na tela | Média | M | API e tela; coluna preenchida/criada na inicialização |
| 10 | Backup automático e restauração testada | Script diário com `pg_dump`, retenção de 14 dias, procedimento escrito e teste de restauração em banco temporário exclusivo, sem apagar banco temporário preexistente. Verificar conteúdo e registrar resultado. O script PowerShell deve ser testado no Windows do servidor antes de agendar a rotina | Alta | M | Paulo agenda a tarefa no servidor, testa restauração e define a pasta de destino |
| 11 | Versão e data visíveis | O rodapé mostra a versão e a data da publicação, vindas da API. Serve para confirmar rapidamente se o servidor está com os arquivos novos | Baixa | P | API e `index.html` |
| 12 | Manual atualizado | PDF com datas nas atividades, regras de atraso e atenção, log de alterações e novas regras de senha e sessão | Média | M | Arquivo em `docs\` (opcional) |
| 13 | Validação final e entrega em produção | Ver a seção "Entrega em produção" | Alta | M | Atualização completa |

Padrões adotados: 5 falhas por e-mail ou 30 por IP bloqueiam o login por 15 minutos; o cadastro aceita até 10 pedidos por IP por hora; as sessões continuam valendo 8 horas; o backup guarda 14 dias.

## Entrega em produção

A atividade 13 só começa quando as 12 anteriores estiverem aprovadas por você. Ela leva a sprint inteira ao servidor de uma vez.

1. **Backup antes de tudo:** o Paulo roda o backup da atividade 10 e confirma que o arquivo foi gerado.
2. **Validação final:** todos os testes automáticos e de tela; subir a API em PostgreSQL limpo e em uma cópia restaurada do banco atual; confirmar migrações e contagens sem perda de dados; testar também a versão anterior da API contra o schema atualizado para validar o rollback antes da publicação.
3. **Integração:** a branch `sprint/melhorias` entra na `main` somente com sua autorização.
4. **Pacote:** uma ZIP reproduzível com todos os arquivos necessários à implantação (incluindo `api\`, dependências de produção, `css\` com fontes locais, `js\`, `index.html`, imagens referenciadas e scripts/configuração de deploy), lista de arquivos novos/substituídos e roteiro de teste. Não incluir `.env`, credenciais, backups nem dados do banco; testar a extração e conferir a lista antes de entregar ao Paulo.
5. **Instruções ao Paulo:** copiar os arquivos, ajustar o `web.config`, confirmar a variável `JWT_SECRET_KEY`, agendar o backup e reiniciar a API. Os usuários devem dar Ctrl+F5 e entrar de novo.
6. **Roteiro de teste no servidor:** entrar, errar a senha 6 vezes, trocar a senha, registrar uma atividade, abrir a aba Alterações, conferir a versão no rodapé e a página Alterações como administrador.
7. **Plano de reversão:** manter os arquivos da versão anterior e o backup verificado. Só voltar os arquivos basta se o teste prévio confirmar que a versão anterior é compatível com o schema atualizado; caso contrário, interromper a reversão automática e seguir um procedimento aprovado de restauração de código e banco a partir do backup.

## Backlog fora da sprint

Itens identificados na análise que ficam para uma próxima sprint, na ordem sugerida.

| Item | Por que esperar |
| --- | --- |
| Notificações por e-mail (resumo diário de prazos e alterações nos projetos do responsável) | Depende do log de alterações em produção e de decidir a frequência |
| Exportar o log de alterações para Excel | Melhor definir com o uso real o que a auditoria precisa |
| Busca por texto e filtros salvos no log e nos projetos | Idem |
| Paginação de projetos e atividades | Só se o volume crescer para milhares de registros |
| Permissão de leitura por unidade ou projeto | Depende de uma decisão de negócio sobre sigilo |
| Migrações de banco com Alembic | Vale quando houver novas mudanças de estrutura frequentes |
| Dividir o `app.js` em arquivos por área | Refatoração sem efeito visível; fazer depois dos testes da atividade 8 |
| Retensão e arquivamento do log | Só após alguns meses de volume real |
| Visão de carga por responsável e comentários nas atividades | Melhorias de uso, a priorizar com os usuários |
